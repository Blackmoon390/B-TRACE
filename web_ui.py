"""web_ui.py - Hardened local Web UI & JSON API server for Transaction Archaeology."""
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from requests.exceptions import RequestException

from analytics import compute_analytics
from api_client import APIError, RateLimitError, ResourceNotFoundError
from blockchain import (
    GANACHE_URL,
    PROV_INFERRED,
    PROV_ONCHAIN,
    PROV_SOURCE,
    GanacheConnection,
    GanacheConnectionError,
    describe_rpc_error,
    fmt_time,
    wei_to_eth,
)
from fund_flow import find_paths, trace, tree_chains
from github_intelligence import GitHubIntelligence
from graph_analysis import build_graph, export_png, graph_metrics
from npm_intelligence import NpmRegistryIntelligence
from report_generator import OUTPUT_DIR, generate_report
from security import (
    CSRFTokenManager,
    SecurityParameters,
    SecurityValidationError,
    SlidingWindowRateLimiter,
    build_security_headers,
    evaluate_security_posture,
    is_loopback_host,
    redact_sensitive_text,
    safe_report_filename,
    validate_host_header,
    validate_positive_int,
    validate_same_origin,
)
from storage import Storage, StorageError
from transaction_tracker import execute_transfer, fetch_all_transactions
from wallet_explorer import wallet_stats
from wallet_identity import WalletIdentityRegistry

DEFAULT_WEB_DIR = Path(__file__).resolve().parent / "web"

_STATIC_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}


class JSONEncoder(json.JSONEncoder):
    """Serialize Decimal and set values cleanly for JSON API responses."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, set):
            return sorted(obj)
        return super().default(obj)


def _json_dumps(payload: Any) -> bytes:
    return json.dumps(payload, cls=JSONEncoder, ensure_ascii=False).encode("utf-8")


class AppContext:
    """Shared dependencies and security state for the Web UI server."""

    def __init__(
        self,
        conn: Optional[GanacheConnection] = None,
        security_params: Optional[SecurityParameters] = None,
        registry: Optional[WalletIdentityRegistry] = None,
        github_client: Optional[GitHubIntelligence] = None,
        npm_client: Optional[NpmRegistryIntelligence] = None,
        reports_dir: str = OUTPUT_DIR,
        web_dir: Optional[Path] = None,
        storage_dir: str = "data",
    ) -> None:
        self.params = security_params or SecurityParameters()
        self.conn = conn or GanacheConnection(
            url=GANACHE_URL,
            timeout=self.params.rpc_timeout_seconds,
            allow_remote=self.params.allow_remote_rpc,
        )
        self.storage_dir = storage_dir
        self.registry = registry or WalletIdentityRegistry(storage=Storage(storage_dir))
        self.github_client = github_client or GitHubIntelligence(
            timeout=self.params.api_timeout_seconds
        )
        self.npm_client = npm_client or NpmRegistryIntelligence(
            timeout=self.params.api_timeout_seconds
        )
        self.reports_dir = reports_dir
        self.web_dir = Path(web_dir) if web_dir else DEFAULT_WEB_DIR
        self.csrf = CSRFTokenManager()
        self.rate_limiter = SlidingWindowRateLimiter(
            max_requests=self.params.rate_limit_requests_per_minute,
            window_seconds=60,
        )
        self.bound_port = self.params.port


def _serialize_flow_node(conn: GanacheConnection, node: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "address": node["address"],
        "label": conn.label(node["address"]),
        "cycle": bool(node["cycle"]),
        "edges": [
            {
                "tx": {
                    "hash": edge["tx"]["hash"],
                    "from": edge["tx"]["from"],
                    "from_label": conn.label(edge["tx"]["from"]),
                    "to": edge["tx"]["to"],
                    "to_label": conn.label(edge["tx"]["to"]),
                    "value": str(edge["tx"]["value"]),
                    "block": edge["tx"]["block"],
                    "index": edge["tx"]["index"],
                    "time": edge["tx"]["time"],
                    "provenance": edge["tx"]["provenance"],
                },
                "child": _serialize_flow_node(conn, edge["child"]),
            }
            for edge in node["edges"]
        ],
    }


def _cache_stats(conn: GanacheConnection) -> Dict[str, Any]:
    cache = getattr(conn, "_tx_cache", None)
    if cache is None:
        return {"cached_blocks": 0, "latest_cached_block": -1, "cache_hits": 0, "cache_misses": 0}
    return cache.stats()


def _identity_map(registry: WalletIdentityRegistry) -> Dict[str, Dict[str, Any]]:
    mapping: Dict[str, Dict[str, Any]] = {}
    for record in registry.list_wallets():
        addr = str(record.get("address", "")).lower()
        if addr:
            mapping[addr] = record
    return mapping


def _create_handler(ctx: AppContext):
    class TransactionArchaeologyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # pragma: no cover - quiet stdout
            return

        def _send_response(
            self,
            status: int,
            body: bytes,
            content_type: str,
            is_api: bool = True,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            self.send_response(status)
            headers = build_security_headers(is_api=is_api)
            if extra_headers:
                headers.update(extra_headers)
            headers["Content-Type"] = content_type
            headers["Content-Length"] = str(len(body))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_json(self, status: int, payload: Any) -> None:
            self._send_response(status, _json_dumps(payload), "application/json; charset=utf-8", True)

        def _send_error_json(self, status: int, code: str, message: str) -> None:
            self._send_json(
                status,
                {"error": {"code": code, "message": redact_sensitive_text(message)}},
            )

        def _client_key(self) -> str:
            return self.client_address[0] if self.client_address else "local"

        def _verify_request_security(self, require_mutation_checks: bool = False) -> bool:
            host_header = self.headers.get("Host")
            if not validate_host_header(host_header, ctx.params.bind_host, ctx.bound_port):
                self._send_error_json(
                    HTTPStatus.FORBIDDEN,
                    "invalid_host",
                    "Host header rejected by local security policy.",
                )
                return False

            if self.path.startswith("/api/"):
                if not ctx.rate_limiter.allow(self._client_key()):
                    self._send_error_json(
                        HTTPStatus.TOO_MANY_REQUESTS,
                        "rate_limited",
                        "Local API rate limit exceeded. Please wait briefly before retrying.",
                    )
                    return False

            if require_mutation_checks:
                if not validate_same_origin(
                    self.headers.get("Origin"),
                    self.headers.get("Referer"),
                    ctx.params.bind_host,
                    ctx.bound_port,
                ):
                    self._send_error_json(
                        HTTPStatus.FORBIDDEN,
                        "origin_mismatch",
                        "Cross-origin mutation request blocked.",
                    )
                    return False
                if ctx.params.require_csrf_for_mutations:
                    token = self.headers.get("X-CSRF-Token")
                    if not ctx.csrf.verify(token):
                        self._send_error_json(
                            HTTPStatus.FORBIDDEN,
                            "csrf_invalid",
                            "Missing or invalid X-CSRF-Token header.",
                        )
                        return False
            return True

        def _read_json_body(self) -> Dict[str, Any]:
            content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if content_type != "application/json":
                raise SecurityValidationError("Content-Type must be application/json.")
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                return {}
            try:
                length = int(raw_len)
            except ValueError as exc:
                raise SecurityValidationError("Invalid Content-Length header.") from exc
            if length < 0 or length > ctx.params.max_request_bytes:
                raise PayloadTooLargeError(
                    "Request payload exceeds maximum allowed size (%d bytes)."
                    % ctx.params.max_request_bytes
                )
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SecurityValidationError("Request body must be valid UTF-8 JSON.") from exc
            if not isinstance(data, dict):
                raise SecurityValidationError("JSON body must be an object.")
            return data

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            if not self._verify_request_security(require_mutation_checks=False):
                return
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path in _STATIC_ASSETS:
                self._serve_static(*_STATIC_ASSETS[path])
                return

            if path == "/api/reports/download":
                self._handle_report_download(query)
                return

            routes: Dict[str, Callable[[Dict[str, list]], Tuple[int, Any]]] = {
                "/api/session": self._get_session,
                "/api/status": self._get_status,
                "/api/wallets": self._get_wallets,
                "/api/transactions": self._get_transactions,
                "/api/fund-flow": self._get_fund_flow,
                "/api/graph": self._get_graph,
                "/api/analytics": self._get_analytics,
                "/api/reports": self._get_reports,
                "/api/identities": self._get_identities,
                "/api/github/search": self._get_github_search,
                "/api/github/repo": self._get_github_repo,
                "/api/npm/package": self._get_npm_package,
                "/api/npm/graph": self._get_npm_graph,
                "/api/security": self._get_security,
            }
            handler = routes.get(path)
            if handler is None:
                self._send_error_json(HTTPStatus.NOT_FOUND, "not_found", "Endpoint not found.")
                return
            self._dispatch_api(lambda: handler(query))

        def do_POST(self) -> None:
            if not self._verify_request_security(require_mutation_checks=True):
                return
            parsed = urlparse(self.path)
            path = parsed.path

            routes: Dict[str, Callable[[Dict[str, Any]], Tuple[int, Any]]] = {
                "/api/reconnect": self._post_reconnect,
                "/api/transfer": self._post_transfer,
                "/api/graph/png": self._post_graph_png,
                "/api/reports": self._post_reports,
                "/api/identities": self._post_identities,
            }
            handler = routes.get(path)
            if handler is None:
                self._send_error_json(HTTPStatus.NOT_FOUND, "not_found", "Endpoint not found.")
                return

            def runner() -> Tuple[int, Any]:
                body = self._read_json_body()
                return handler(body)

            self._dispatch_api(runner)

        def _dispatch_api(self, fn: Callable[[], Tuple[int, Any]]) -> None:
            try:
                status, payload = fn()
                self._send_json(status, payload)
            except PayloadTooLargeError as exc:
                self._send_error_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "payload_too_large", str(exc))
            except SecurityValidationError as exc:
                status = (
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE
                    if "Content-Type" in str(exc)
                    else HTTPStatus.BAD_REQUEST
                )
                self._send_error_json(status, "validation_error", str(exc))
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "bad_request", describe_rpc_error(exc))
            except GanacheConnectionError as exc:
                self._send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, "ganache_unavailable", str(exc))
            except RateLimitError as exc:
                msg = str(exc) + ((" Retry after: %s." % exc.retry_after) if exc.retry_after else "")
                self._send_error_json(HTTPStatus.TOO_MANY_REQUESTS, "upstream_rate_limit", msg)
            except ResourceNotFoundError as exc:
                self._send_error_json(HTTPStatus.NOT_FOUND, "upstream_not_found", str(exc))
            except APIError as exc:
                self._send_error_json(HTTPStatus.BAD_GATEWAY, "upstream_api_error", str(exc))
            except StorageError as exc:
                self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "storage_error", str(exc))
            except RequestException as exc:
                self._send_error_json(
                    HTTPStatus.BAD_GATEWAY,
                    "rpc_network_error",
                    "Network problem communicating with Ganache: %s" % exc,
                )
            except Exception as exc:
                self._send_error_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    "internal_error",
                    "%s: %s" % (exc.__class__.__name__, exc),
                )

        def _serve_static(self, filename: str, content_type: str) -> None:
            asset_path = (ctx.web_dir / filename).resolve()
            try:
                asset_path.relative_to(ctx.web_dir.resolve())
            except ValueError:
                self._send_error_json(HTTPStatus.FORBIDDEN, "forbidden", "Invalid asset path.")
                return
            if not asset_path.is_file():
                self._send_error_json(HTTPStatus.NOT_FOUND, "missing_asset", "UI asset not found.")
                return
            data = asset_path.read_bytes()
            self._send_response(HTTPStatus.OK, data, content_type, is_api=False)

        def _handle_report_download(self, query: Dict[str, list]) -> None:
            raw_name = (query.get("file") or [""])[0]
            try:
                name = safe_report_filename(raw_name)
            except SecurityValidationError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "invalid_filename", str(exc))
                return
            base = Path(ctx.reports_dir).resolve()
            target = (base / name).resolve()
            try:
                target.relative_to(base)
            except ValueError:
                self._send_error_json(HTTPStatus.FORBIDDEN, "forbidden", "Path traversal denied.")
                return
            if not target.is_file():
                self._send_error_json(HTTPStatus.NOT_FOUND, "not_found", "Report file not found.")
                return
            content_type, _ = mimetypes.guess_type(str(target))
            content_type = content_type or "application/octet-stream"
            if content_type.startswith("text/") or content_type == "application/json":
                content_type += "; charset=utf-8"
            download = (query.get("download") or ["0"])[0] == "1"
            extra = {}
            if download:
                extra["Content-Disposition"] = 'attachment; filename="%s"' % name
            self._send_response(
                HTTPStatus.OK,
                target.read_bytes(),
                content_type,
                is_api=True,
                extra_headers=extra,
            )

        # ---- API GET handlers
        def _get_session(self, _query: Dict[str, list]) -> Tuple[int, Any]:
            connected = ctx.conn.connect()
            return HTTPStatus.OK, {
                "app": "Transaction Archaeology",
                "ganache_connected": connected,
                "rpc_url": ctx.conn.url,
                "csrf_token": ctx.csrf.token,
                "provenance_labels": {
                    "onchain": PROV_ONCHAIN,
                    "source": PROV_SOURCE,
                    "inferred": PROV_INFERRED,
                },
            }

        def _get_status(self, _query: Dict[str, list]) -> Tuple[int, Any]:
            st = ctx.conn.get_status()
            accounts = [
                {
                    "index": a["index"],
                    "label": "Acct#%d" % a["index"],
                    "address": a["address"],
                    "balance_wei": str(a["balance_wei"]),
                    "balance_eth": str(wei_to_eth(a["balance_wei"])),
                }
                for a in st["accounts"]
            ]
            return HTTPStatus.OK, {
                "connected": True,
                "url": st["url"],
                "client": st["client"],
                "chain_id": st["chain_id"],
                "network_id": st["network_id"],
                "latest_block": st["latest_block"],
                "genesis_timestamp": st["genesis_timestamp"],
                "genesis_time": fmt_time(st["genesis_timestamp"]),
                "latest_timestamp": st["latest_timestamp"],
                "latest_time": fmt_time(st["latest_timestamp"]),
                "gas_price_wei": str(st["gas_price_wei"]),
                "accounts": accounts,
                "cache": _cache_stats(ctx.conn),
                "provenance": PROV_ONCHAIN,
            }

        def _get_wallets(self, query: Dict[str, list]) -> Tuple[int, Any]:
            refresh = (query.get("refresh") or ["0"])[0] == "1"
            txs = fetch_all_transactions(ctx.conn, force_refresh=refresh)
            rows = wallet_stats(ctx.conn, txs)
            identities = _identity_map(ctx.registry)
            enriched = []
            for r in rows:
                item = dict(r)
                ident = identities.get(r["address"].lower())
                item["identity"] = ident
                item["provenance"] = PROV_ONCHAIN
                enriched.append(item)
            return HTTPStatus.OK, {"wallets": enriched, "provenance": PROV_ONCHAIN}

        def _get_transactions(self, query: Dict[str, list]) -> Tuple[int, Any]:
            refresh = (query.get("refresh") or ["0"])[0] == "1"
            txs = fetch_all_transactions(ctx.conn, force_refresh=refresh)
            wallet_filter = (query.get("wallet") or [""])[0].strip()
            status_filter = (query.get("status") or ["all"])[0].strip().lower()
            limit = validate_positive_int((query.get("limit") or ["100"])[0], "limit", 1, 500)
            offset = validate_positive_int((query.get("offset") or ["0"])[0], "offset", 0, 100000)

            filtered = txs
            resolved_wallet = None
            if wallet_filter:
                resolved_wallet = ctx.conn.resolve_wallet(wallet_filter)
                if not resolved_wallet:
                    raise ValueError("Invalid wallet address or Ganache account index.")
                filtered = [
                    t
                    for t in filtered
                    if t["from"] == resolved_wallet or (t["to"] and t["to"] == resolved_wallet)
                ]
            if status_filter == "success":
                filtered = [t for t in filtered if t["status"] == 1]
            elif status_filter == "failed":
                filtered = [t for t in filtered if t["status"] != 1]

            total = len(filtered)
            page = []
            for t in filtered[offset : offset + limit]:
                row = dict(t)
                row["from_label"] = ctx.conn.label(t["from"])
                row["to_label"] = ctx.conn.label(t["to"]) if t["to"] else "(none)"
                page.append(row)
            return HTTPStatus.OK, {
                "total": total,
                "offset": offset,
                "limit": limit,
                "wallet_filter": resolved_wallet,
                "cache": _cache_stats(ctx.conn),
                "transactions": page,
            }

        def _get_fund_flow(self, query: Dict[str, list]) -> Tuple[int, Any]:
            mode = (query.get("mode") or ["forward"])[0].strip().lower()
            if mode not in ("forward", "backward", "paths"):
                raise ValueError("mode must be one of: forward, backward, paths.")
            depth = validate_positive_int(
                (query.get("depth") or ["4"])[0],
                "depth",
                1,
                ctx.params.max_flow_depth,
            )
            start_raw = (query.get("start") or [""])[0].strip()
            start = ctx.conn.resolve_wallet(start_raw)
            if not start:
                raise ValueError("Provide a valid start wallet address or account index.")

            txs = fetch_all_transactions(ctx.conn)
            notes = {
                "hop_provenance": PROV_ONCHAIN,
                "chaining_provenance": PROV_INFERRED,
                "disclaimer": (
                    "Each individual transfer exists in a confirmed block, while multi-hop "
                    "chaining is inferred from chain ordering. ETH is fungible."
                ),
            }
            if mode == "paths":
                dst_raw = (query.get("dst") or [""])[0].strip()
                dst = ctx.conn.resolve_wallet(dst_raw)
                if not dst:
                    raise ValueError("Provide a valid destination wallet address or account index.")
                paths = find_paths(txs, start, dst, max_depth=depth, limit=20)
                serialized_paths = [
                    [
                        {
                            "hash": t["hash"],
                            "from": t["from"],
                            "from_label": ctx.conn.label(t["from"]),
                            "to": t["to"],
                            "to_label": ctx.conn.label(t["to"]),
                            "value": str(t["value"]),
                            "block": t["block"],
                            "index": t["index"],
                            "time": t["time"],
                            "provenance": t["provenance"],
                        }
                        for t in chain
                    ]
                    for chain in paths
                ]
                return HTTPStatus.OK, {
                    "mode": "paths",
                    "start": start,
                    "start_label": ctx.conn.label(start),
                    "dst": dst,
                    "dst_label": ctx.conn.label(dst),
                    "depth": depth,
                    "paths": serialized_paths,
                    "notes": notes,
                }

            tree = trace(txs, start, direction=mode, max_depth=depth)
            chains = tree_chains(tree)
            return HTTPStatus.OK, {
                "mode": mode,
                "start": start,
                "start_label": ctx.conn.label(start),
                "depth": depth,
                "chain_count": len(chains),
                "tree": _serialize_flow_node(ctx.conn, tree),
                "notes": notes,
            }

        def _get_graph(self, _query: Dict[str, list]) -> Tuple[int, Any]:
            txs = fetch_all_transactions(ctx.conn)
            accounts = ctx.conn.accounts()
            g = build_graph(txs, accounts)
            gm = graph_metrics(g)

            nodes = [
                {
                    "address": n,
                    "label": ctx.conn.label(n),
                    "incoming": str(gm["wallets"][n]["incoming"]),
                    "outgoing": str(gm["wallets"][n]["outgoing"]),
                    "activity": gm["wallets"][n]["activity"],
                    "connected": gm["wallets"][n]["connected"],
                }
                for n in g.nodes
            ]
            edges = [
                {
                    "from": u,
                    "from_label": ctx.conn.label(u),
                    "to": v,
                    "to_label": ctx.conn.label(v),
                    "weight": str(d["weight"]),
                    "tx_count": d["tx_count"],
                    "tx_hashes": d["tx_hashes"],
                }
                for u, v, d in sorted(g.edges(data=True), key=lambda e: -e[2]["weight"])
            ]
            active_nodes = [n for n in g.nodes if g.degree(n) > 0]
            matrix = None
            if 0 < len(active_nodes) <= 10:
                matrix = {
                    "labels": [ctx.conn.label(n) for n in active_nodes],
                    "rows": [
                        [
                            str(g[u][v]["weight"]) if g.has_edge(u, v) else None
                            for v in active_nodes
                        ]
                        for u in active_nodes
                    ],
                }

            return HTTPStatus.OK, {
                "node_count": gm["node_count"],
                "edge_count": gm["edge_count"],
                "connected_nodes": gm["connected_nodes"],
                "most_active": gm["most_active"],
                "most_active_label": ctx.conn.label(gm["most_active"]) if gm["most_active"] else None,
                "top_incoming": gm["top_incoming"],
                "top_incoming_label": ctx.conn.label(gm["top_incoming"]) if gm["top_incoming"] else None,
                "top_outgoing": gm["top_outgoing"],
                "top_outgoing_label": ctx.conn.label(gm["top_outgoing"]) if gm["top_outgoing"] else None,
                "largest_path": [
                    {"address": n, "label": ctx.conn.label(n)} for n in gm["path"]
                ],
                "largest_path_total": str(gm["path_total"]),
                "nodes": nodes,
                "edges": edges,
                "matrix": matrix,
                "structure_provenance": PROV_ONCHAIN,
                "metrics_provenance": PROV_INFERRED,
            }

        def _get_analytics(self, _query: Dict[str, list]) -> Tuple[int, Any]:
            txs = fetch_all_transactions(ctx.conn)
            ana = compute_analytics(txs)
            per_wallet = []
            for addr, d in sorted(
                ana["per_wallet"].items(), key=lambda kv: -(kv[1]["in"] + kv[1]["out"])
            ):
                per_wallet.append({
                    "address": addr,
                    "label": ctx.conn.label(addr),
                    "in_eth": str(d["in"]),
                    "out_eth": str(d["out"]),
                    "in_count": d["in_n"],
                    "out_count": d["out_n"],
                    "total_txs": d["in_n"] + d["out_n"],
                })
            return HTTPStatus.OK, {
                "total_transactions": ana["total_transactions"],
                "failed_transactions": ana["failed_transactions"],
                "transfer_count": ana["transfer_count"],
                "total_eth": str(ana["total_eth"]),
                "average": str(ana["average"]),
                "total_fees": str(ana["total_fees"]),
                "largest": ana["largest"],
                "per_wallet": per_wallet,
                "provenance": PROV_ONCHAIN,
            }

        def _get_reports(self, _query: Dict[str, list]) -> Tuple[int, Any]:
            base = Path(ctx.reports_dir)
            files = []
            if base.is_dir():
                for entry in sorted(base.iterdir(), key=lambda p: p.name):
                    if entry.is_file():
                        stat = entry.stat()
                        files.append({
                            "name": entry.name,
                            "size_bytes": stat.st_size,
                            "modified_utc": fmt_time(stat.st_mtime),
                        })
            return HTTPStatus.OK, {"reports_dir": str(base), "files": files}

        def _get_identities(self, query: Dict[str, list]) -> Tuple[int, Any]:
            address = (query.get("address") or [""])[0].strip()
            if address:
                record = ctx.registry.get_wallet(address)
                return HTTPStatus.OK, {"records": [record] if record else [], "lookup": address}
            return HTTPStatus.OK, {"records": ctx.registry.list_wallets()}

        def _get_github_search(self, query: Dict[str, list]) -> Tuple[int, Any]:
            q = (query.get("q") or [""])[0].strip()
            limit = validate_positive_int((query.get("limit") or ["10"])[0], "limit", 1, 25)
            items = ctx.github_client.search_repositories(q, limit=limit)
            return HTTPStatus.OK, {"query": q, "repositories": items}

        def _get_github_repo(self, query: Dict[str, list]) -> Tuple[int, Any]:
            name = (query.get("name") or [""])[0].strip()
            return HTTPStatus.OK, ctx.github_client.repository_intelligence(name)

        def _get_npm_package(self, query: Dict[str, list]) -> Tuple[int, Any]:
            name = (query.get("name") or [""])[0].strip()
            return HTTPStatus.OK, ctx.npm_client.package_metadata(name)

        def _get_npm_graph(self, query: Dict[str, list]) -> Tuple[int, Any]:
            name = (query.get("name") or [""])[0].strip()
            depth = validate_positive_int(
                (query.get("depth") or ["2"])[0], "depth", 0, ctx.params.max_npm_depth
            )
            max_nodes = validate_positive_int(
                (query.get("max_nodes") or ["50"])[0],
                "max_nodes",
                1,
                ctx.params.max_npm_nodes,
            )
            result = ctx.npm_client.dependency_graph(name, max_depth=depth, max_nodes=max_nodes)
            g = result["graph"]
            return HTTPStatus.OK, {
                "root_package": result["root_package"],
                "node_count": g.number_of_nodes(),
                "edge_count": g.number_of_edges(),
                "truncated": result["truncated"],
                "max_depth": result["max_depth"],
                "max_nodes": result["max_nodes"],
                "unresolved_packages": result["unresolved_packages"],
                "critical_packages": result["critical_packages"][:25],
                "edges": [
                    {
                        "from": u,
                        "to": v,
                        "requested_version": d.get("requested_version"),
                    }
                    for u, v, d in g.edges(data=True)
                ],
            }

        def _get_security(self, _query: Dict[str, list]) -> Tuple[int, Any]:
            checks = evaluate_security_posture(
                ctx.params,
                ctx.conn.url,
                storage_dir=ctx.storage_dir,
                reports_dir=ctx.reports_dir,
            )
            return HTTPStatus.OK, {
                "parameters": {
                    "bind_host": ctx.params.bind_host,
                    "port": ctx.bound_port,
                    "allow_remote_rpc": ctx.params.allow_remote_rpc,
                    "max_request_bytes": ctx.params.max_request_bytes,
                    "rpc_timeout_seconds": ctx.params.rpc_timeout_seconds,
                    "api_timeout_seconds": ctx.params.api_timeout_seconds,
                    "max_transfer_eth": str(ctx.params.max_transfer_eth),
                    "max_flow_depth": ctx.params.max_flow_depth,
                    "max_flow_nodes": ctx.params.max_flow_nodes,
                    "max_npm_depth": ctx.params.max_npm_depth,
                    "max_npm_nodes": ctx.params.max_npm_nodes,
                    "rate_limit_requests_per_minute": ctx.params.rate_limit_requests_per_minute,
                    "require_csrf_for_mutations": ctx.params.require_csrf_for_mutations,
                    "expose_private_keys": ctx.params.expose_private_keys,
                },
                "checks": checks,
                "cache": _cache_stats(ctx.conn),
            }

        # ---- API POST handlers
        def _post_reconnect(self, body: Dict[str, Any]) -> Tuple[int, Any]:
            if body.get("clear_cache") and getattr(ctx.conn, "_tx_cache", None) is not None:
                ctx.conn._tx_cache.reset()
            ok = ctx.conn.connect()
            return HTTPStatus.OK, {"connected": ok, "url": ctx.conn.url}

        def _post_transfer(self, body: Dict[str, Any]) -> Tuple[int, Any]:
            if body.get("confirm") is not True:
                raise SecurityValidationError(
                    "Explicit transfer confirmation (confirm=true) is required."
                )
            sender = body.get("from", "")
            receiver = body.get("to", "")
            amount = body.get("amount", "")
            receipt = execute_transfer(
                ctx.conn,
                sender,
                receiver,
                amount,
                max_eth=ctx.params.max_transfer_eth,
            )
            return HTTPStatus.CREATED, {"receipt": receipt}

        def _post_graph_png(self, _body: Dict[str, Any]) -> Tuple[int, Any]:
            txs = fetch_all_transactions(ctx.conn)
            g = build_graph(txs, ctx.conn.accounts())
            out = export_png(ctx.conn, g, os.path.join(ctx.reports_dir, "wallet_graph.png"))
            if not out:
                raise ValueError("No ETH transfers on-chain yet to render a graph PNG.")
            return HTTPStatus.CREATED, {
                "filename": os.path.basename(out),
                "path": os.path.abspath(out),
            }

        def _post_reports(self, _body: Dict[str, Any]) -> Tuple[int, Any]:
            txs = fetch_all_transactions(ctx.conn)
            written = generate_report(ctx.conn, txs, out_dir=ctx.reports_dir)
            return HTTPStatus.CREATED, {
                "files": [os.path.basename(p) for p in written],
            }

        def _post_identities(self, body: Dict[str, Any]) -> Tuple[int, Any]:
            address = body.get("address")
            if not isinstance(address, str) or not address.strip():
                raise ValueError("Wallet address is required.")
            evidence_urls = body.get("evidence_urls")
            if isinstance(evidence_urls, str):
                evidence_urls = [u.strip() for u in evidence_urls.split(";") if u.strip()]
            elif evidence_urls is not None and not isinstance(evidence_urls, list):
                raise ValueError("evidence_urls must be a list of URLs or semicolon-delimited string.")

            status = body.get("verification_status")
            if status == "":
                status = None

            record = ctx.registry.register_wallet(
                address=address,
                organization=body.get("organization"),
                project=body.get("project"),
                label=body.get("label"),
                evidence_urls=evidence_urls,
                verification_status=status,
            )
            return HTTPStatus.CREATED, {"record": record}

    return TransactionArchaeologyHandler


class PayloadTooLargeError(SecurityValidationError):
    """Raised when an HTTP request body exceeds max_request_bytes."""


def create_web_server(
    host: str = "127.0.0.1",
    port: int = 8050,
    context: Optional[AppContext] = None,
    allow_non_loopback: bool = False,
) -> Tuple[ThreadingHTTPServer, AppContext]:
    """Create a hardened ThreadingHTTPServer bound to loopback by default."""
    if not allow_non_loopback and not is_loopback_host(host):
        raise SecurityValidationError(
            "Refusing to bind Web UI to non-loopback address %r without explicit override." % host
        )
    ctx = context or AppContext(
        security_params=SecurityParameters(bind_host=host, port=port)
    )
    handler_cls = _create_handler(ctx)
    server = ThreadingHTTPServer((host, port), handler_cls)
    ctx.bound_port = server.server_address[1]
    return server, ctx


def run_web_ui(
    host: str = "127.0.0.1",
    port: int = 8050,
    open_browser: bool = True,
    context: Optional[AppContext] = None,
) -> int:
    """Start the local Web UI server and block until interrupted."""
    server, ctx = create_web_server(host=host, port=port, context=context)
    url = "http://%s:%d/" % (host, ctx.bound_port)
    print("\n  [WEB UI] Transaction Archaeology server listening at %s" % url)
    print("  [SECURITY] Bound to %s | CSRF protection: %s | CSP: strict self" % (
        host, "ON" if ctx.params.require_csrf_for_mutations else "OFF"
    ))
    print("  Press Ctrl+C to stop the Web UI server and return.\n")
    if open_browser:
        import webbrowser

        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Web UI server stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    run_web_ui()
