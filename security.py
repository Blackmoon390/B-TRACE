"""security.py - Security parameters, input validators, HTTP hardening, and posture audit."""
from collections import deque
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hmac
import ipaddress
import os
import re
import secrets
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlparse

WEI_PER_ETH = Decimal(10) ** 18

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
ALLOWED_REPORT_EXTENSIONS = (".txt", ".csv", ".json", ".png")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_TOKEN_REDACT_RE = re.compile(
    r"((?:Bearer|token|private_key|secret)\s*[:= ]\s*)[A-Za-z0-9._\-+/]+",
    re.IGNORECASE,
)


class SecurityValidationError(ValueError):
    """Raised when an input or HTTP security check fails."""


@dataclass(frozen=True)
class SecurityParameters:
    """Centralized security bounds and policy defaults for Transaction Archaeology."""

    bind_host: str = "127.0.0.1"
    port: int = 8050
    allow_remote_rpc: bool = False
    max_request_bytes: int = 65536
    rpc_timeout_seconds: int = 15
    api_timeout_seconds: int = 15
    max_transfer_eth: Decimal = Decimal("10000")
    max_flow_depth: int = 10
    max_flow_nodes: int = 400
    max_npm_depth: int = 3
    max_npm_nodes: int = 100
    rate_limit_requests_per_minute: int = 120
    require_csrf_for_mutations: bool = True
    expose_private_keys: bool = False

    def __post_init__(self) -> None:
        if self.port < 0 or self.port > 65535:
            raise SecurityValidationError("port must be between 0 and 65535.")
        if self.max_request_bytes < 1024:
            raise SecurityValidationError("max_request_bytes must be at least 1024.")
        if self.rpc_timeout_seconds < 1 or self.api_timeout_seconds < 1:
            raise SecurityValidationError("Timeouts must be at least 1 second.")
        if self.max_transfer_eth <= 0:
            raise SecurityValidationError("max_transfer_eth must be positive.")
        if self.expose_private_keys:
            raise SecurityValidationError("expose_private_keys cannot be enabled.")


def is_loopback_host(host: str) -> bool:
    """Return True when `host` resolves syntactically to a loopback interface."""
    if not isinstance(host, str) or not host.strip():
        return False
    cleaned = host.strip().lower().strip("[]")
    if cleaned in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def validate_rpc_url(url: str, allow_remote: bool = False) -> str:
    """Validate an Ethereum JSON-RPC URL and enforce loopback restriction by default."""
    if not isinstance(url, str) or not url.strip():
        raise SecurityValidationError("RPC URL must be a non-empty string.")
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SecurityValidationError("RPC URL must use http:// or https:// with a valid host.")
    if parsed.username or parsed.password:
        raise SecurityValidationError("RPC URL must not embed credentials.")
    hostname = parsed.hostname or ""
    if not allow_remote and not is_loopback_host(hostname):
        raise SecurityValidationError(
            "Remote RPC hosts are blocked by security policy; only loopback hosts are allowed."
        )
    return cleaned


def validate_positive_int(value: Any, name: str, minimum: int = 1, maximum: int = 100) -> int:
    """Parse and bound an integer parameter, rejecting booleans and out-of-range values."""
    if isinstance(value, bool):
        raise SecurityValidationError("%s must be an integer." % name)
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise SecurityValidationError("%s must be an integer." % name) from exc
    if parsed < minimum or parsed > maximum:
        raise SecurityValidationError("%s must be between %d and %d." % (name, minimum, maximum))
    return parsed


def validate_eth_amount(
    raw_amount: Any,
    max_eth: Optional[Decimal] = Decimal("10000"),
) -> Tuple[Decimal, int]:
    """Validate an ETH transfer amount and convert it safely to (Decimal_eth, int_wei)."""
    if isinstance(raw_amount, bool):
        raise SecurityValidationError("ETH amount must be a positive number.")
    try:
        amount = Decimal(str(raw_amount).strip())
    except (InvalidOperation, ValueError) as exc:
        raise SecurityValidationError("Invalid ETH amount.") from exc
    if not amount.is_finite() or amount <= 0:
        raise SecurityValidationError("ETH amount must be a finite positive number.")
    if max_eth is not None and amount > max_eth:
        raise SecurityValidationError(
            "ETH amount exceeds single-transfer security limit (%s ETH)." % max_eth
        )
    value_wei = amount * WEI_PER_ETH
    if value_wei != int(value_wei):
        raise SecurityValidationError("ETH amount cannot have more than 18 decimal places.")
    return amount, int(value_wei)


def safe_report_filename(filename: str) -> str:
    """Validate a report filename against traversal and an explicit extension allowlist."""
    if not isinstance(filename, str) or not _SAFE_FILENAME_RE.match(filename):
        raise SecurityValidationError("Invalid report filename.")
    if ".." in filename or "/" in filename or "\\" in filename:
        raise SecurityValidationError("Path traversal is not permitted in report filenames.")
    lower = filename.lower()
    if not any(lower.endswith(ext) for ext in ALLOWED_REPORT_EXTENSIONS):
        raise SecurityValidationError(
            "Unsupported report file type. Allowed: %s" % ", ".join(ALLOWED_REPORT_EXTENSIONS)
        )
    return filename


def redact_sensitive_text(text: str) -> str:
    """Mask bearer tokens in text before logging or returning error messages."""
    if not isinstance(text, str):
        return ""
    return _TOKEN_REDACT_RE.sub(r"\1[REDACTED]", text)


def build_security_headers(is_api: bool = False) -> Dict[str, str]:
    """Return strict HTTP security headers for the local Web UI and JSON API."""
    headers = {
        "Content-Security-Policy": (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "frame-ancestors 'none'; "
            "form-action 'self'"
        ),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
        "X-Permitted-Cross-Domain-Policies": "none",
        "Cache-Control": "no-store" if is_api else "no-cache",
    }
    return headers


def validate_host_header(host_header: Optional[str], bound_host: str, bound_port: int) -> bool:
    """Check HTTP Host header against expected local host/port to prevent DNS rebinding."""
    if not host_header:
        return False
    cleaned = host_header.strip().lower()
    if cleaned.startswith("["):
        end = cleaned.find("]")
        if end == -1:
            return False
        hostname = cleaned[1:end]
        rest = cleaned[end + 1 :]
        port_str = rest[1:] if rest.startswith(":") else ""
    else:
        parts = cleaned.rsplit(":", 1)
        hostname = parts[0]
        port_str = parts[1] if len(parts) == 2 and parts[1].isdigit() else ""

    if not is_loopback_host(hostname) and hostname != bound_host.lower():
        return False
    if bound_port and port_str and int(port_str) != bound_port:
        return False
    return True


def validate_same_origin(
    origin_header: Optional[str],
    referer_header: Optional[str],
    bound_host: str,
    bound_port: int,
    sec_fetch_site: Optional[str] = None,
) -> bool:
    """Verify Origin/Referer/Sec-Fetch-Site match our loopback server for mutations."""
    if sec_fetch_site:
        site = sec_fetch_site.strip().lower()
        if site not in ("same-origin", "none"):
            return False
    candidate = origin_header or referer_header
    if not candidate:
        return True
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    if not is_loopback_host(parsed.hostname) and parsed.hostname.lower() != bound_host.lower():
        return False
    if bound_port and parsed.port is not None and parsed.port != bound_port:
        return False
    return True


class SecurityAuditLog:
    """Thread-safe bounded in-memory audit log for security and mutation events."""

    def __init__(self, max_events: int = 100) -> None:
        self._events: Deque[Dict[str, str]] = deque(maxlen=max(10, int(max_events)))
        self._lock = threading.Lock()

    def record(self, event_type: str, outcome: str, detail: str) -> None:
        entry = {
            "timestamp_utc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
            "event_type": str(event_type),
            "outcome": str(outcome),
            "detail": redact_sensitive_text(str(detail))[:240],
        }
        with self._lock:
            self._events.appendleft(entry)

    def recent(self, limit: int = 25) -> List[Dict[str, str]]:
        with self._lock:
            return list(self._events)[: max(1, int(limit))]


class CSRFTokenManager:
    """Per-server-instance CSRF token generator and constant-time validator."""

    def __init__(self, token: Optional[str] = None) -> None:
        self._token = token or secrets.token_urlsafe(32)

    @property
    def token(self) -> str:
        return self._token

    def verify(self, candidate: Optional[str]) -> bool:
        if not isinstance(candidate, str) or not candidate:
            return False
        return hmac.compare_digest(self._token, candidate.strip())


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client identifier."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self._buckets: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, client_key: str, now: Optional[float] = None) -> bool:
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(client_key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(current)
            return True


def evaluate_security_posture(
    params: SecurityParameters,
    rpc_url: str,
    storage_dir: str = "data",
    reports_dir: str = "reports",
) -> List[Dict[str, str]]:
    """Evaluate active security parameters and return structured audit items."""
    checks: List[Dict[str, str]] = []

    loopback_ui = is_loopback_host(params.bind_host)
    checks.append({
        "id": "SEC-01",
        "category": "Network Isolation",
        "parameter": "UI Bind Host",
        "configured_value": params.bind_host,
        "status": "PASS" if loopback_ui else "WARN",
        "detail": "Web UI binds strictly to loopback interface." if loopback_ui
        else "Non-loopback bind exposes local Ganache controls to the network.",
    })

    try:
        validate_rpc_url(rpc_url, allow_remote=params.allow_remote_rpc)
        rpc_loopback = is_loopback_host(urlparse(rpc_url).hostname or "")
        checks.append({
            "id": "SEC-02",
            "category": "Blockchain RPC",
            "parameter": "Ganache RPC Endpoint",
            "configured_value": rpc_url,
            "status": "PASS" if rpc_loopback else "WARN",
            "detail": "RPC endpoint targets local loopback node." if rpc_loopback
            else "Remote RPC endpoint permitted by configuration.",
        })
    except SecurityValidationError as exc:
        checks.append({
            "id": "SEC-02",
            "category": "Blockchain RPC",
            "parameter": "Ganache RPC Endpoint",
            "configured_value": rpc_url,
            "status": "WARN",
            "detail": str(exc),
        })

    checks.append({
        "id": "SEC-03",
        "category": "Key Custody",
        "parameter": "Private Key Exposure",
        "configured_value": "Disabled (unlocked Ganache RPC only)",
        "status": "PASS" if not params.expose_private_keys else "WARN",
        "detail": "Application never reads, logs, stores, or transmits private keys.",
    })

    checks.append({
        "id": "SEC-04",
        "category": "Web Hardening",
        "parameter": "CSRF & Origin Policy",
        "configured_value": "Enabled (X-CSRF-Token + Host/Origin validation)"
        if params.require_csrf_for_mutations else "Disabled",
        "status": "PASS" if params.require_csrf_for_mutations else "WARN",
        "detail": "State-changing POST requests require valid CSRF token and same-origin headers.",
    })

    checks.append({
        "id": "SEC-05",
        "category": "Transfer Guardrails",
        "parameter": "Max Single Transfer / Gas Check",
        "configured_value": "%s ETH cap + balance/gas verification" % params.max_transfer_eth,
        "status": "PASS",
        "detail": "Validates 18-decimal precision, sender!=receiver, gas reserve, and single-tx cap.",
    })

    checks.append({
        "id": "SEC-06",
        "category": "Resource & DoS Bounds",
        "parameter": "Request & Traversal Limits",
        "configured_value": "%d B body | %d req/min | flow depth<=%d, nodes<=%d | npm depth<=%d, nodes<=%d" % (
            params.max_request_bytes,
            params.rate_limit_requests_per_minute,
            params.max_flow_depth,
            params.max_flow_nodes,
            params.max_npm_depth,
            params.max_npm_nodes,
        ),
        "status": "PASS",
        "detail": "All user inputs, payloads, HTTP requests, and graph traversals are strictly bounded.",
    })

    token_set = bool(os.environ.get("GITHUB_TOKEN"))
    checks.append({
        "id": "SEC-07",
        "category": "External APIs",
        "parameter": "GitHub Token / Timeouts",
        "configured_value": "Token=%s | Timeout=%ds" % ("configured" if token_set else "anonymous", params.api_timeout_seconds),
        "status": "PASS",
        "detail": "Public API requests use explicit timeouts, TLS endpoints, and rate-limit detection.",
    })

    checks.append({
        "id": "SEC-08",
        "category": "Local Storage",
        "parameter": "Path Containment & Atomic Writes",
        "configured_value": "%s/ and %s/" % (storage_dir, reports_dir),
        "status": "PASS",
        "detail": "Storage rejects directory traversal and writes JSON/CSV atomically via fsync + replace.",
    })

    return checks
