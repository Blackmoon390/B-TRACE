"""main.py - Transaction Archaeology: CLI & Web UI blockchain explorer for a local Ganache chain."""
import argparse
import sys

from requests.exceptions import RequestException

from analytics import analytics_menu
from api_client import APIError, RateLimitError
from blockchain import (GANACHE_URL, GanacheConnection, GanacheConnectionError, banner,
                        clear_screen, describe_rpc_error, pause)
from fund_flow import fund_flow_menu
from github_intelligence import GitHubIntelligence
from graph_analysis import graph_menu
from npm_intelligence import NpmRegistryIntelligence
from report_generator import report_menu
from security import SecurityParameters, SecurityValidationError, evaluate_security_posture
from storage import StorageError
from transaction_tracker import fetch_all_transactions, history_menu, transfer_eth_menu
from wallet_explorer import wallet_explorer_menu
from wallet_identity import WalletIdentityRegistry
from web_ui import AppContext, run_web_ui

MENU = """
==================================================================
   TRANSACTION ARCHAEOLOGY  -  CLI Blockchain Explorer
==================================================================
   [1]  Blockchain Connection Status
   [2]  Wallet Explorer
   [3]  Transfer ETH
   [4]  Transaction History
   [5]  Fund Flow Investigation
   [6]  Wallet Relationship Analysis
   [7]  Financial Analytics
   [8]  Generate Investigation Report
   [9]  Exit
   [10] Wallet Identity Registry
   [11] GitHub Repository Intelligence
   [12] npm Package Intelligence
   [13] Launch Web UI (local browser dashboard)
   [14] Security & Quality Parameters Audit
=================================================================="""


def with_txs(func):
    """Adapter: fetch fresh on-chain transactions, then call func(conn, txs)."""
    def runner(conn):
        func(conn, fetch_all_transactions(conn))
    return runner


def wallet_identity_menu(conn):
    registry = WalletIdentityRegistry()
    print("\nWALLET IDENTITY REGISTRY (local data)")
    print("  [1] List records")
    print("  [2] Look up an address")
    print("  [3] Add or update a record")
    choice = input("Select an option: ").strip()

    if choice == "1":
        records = registry.list_wallets()
        if not records:
            print("\n  No wallet identity records found.")
        for record in records:
            _print_wallet_identity(record)
    elif choice == "2":
        address = input("Wallet address: ").strip()
        record = registry.get_wallet(address)
        if record is None:
            print("\n  No record found for that address.")
        else:
            _print_wallet_identity(record)
    elif choice == "3":
        address = input("Wallet address: ").strip()
        organization = input("Organization (optional): ").strip()
        project = input("Project (optional): ").strip()
        label = input("Label (optional): ").strip()
        print("Verification status: verified, unverified, or inferred (blank keeps the current value).")
        status = input("Status: ").strip() or None
        evidence_text = input("Evidence URLs, separated by semicolons (optional): ").strip()
        evidence_urls = [url.strip() for url in evidence_text.split(";") if url.strip()]
        record = registry.register_wallet(
            address,
            organization=organization or None,
            project=project or None,
            label=label or None,
            evidence_urls=evidence_urls,
            verification_status=status,
        )
        print("\n  Wallet identity record saved locally.")
        _print_wallet_identity(record)
    else:
        print("\n  Invalid option.")


def _print_wallet_identity(record):
    print("\n  Address            : %s" % record["address"])
    print("  Organization       : %s" % (record.get("organization") or "-"))
    print("  Project            : %s" % (record.get("project") or "-"))
    print("  Label              : %s" % (record.get("label") or "-"))
    print("  Verification status: %s" % record["verification_status"])
    print("  Evidence URLs      : %s" % (", ".join(record.get("evidence_urls", [])) or "-"))


def github_intelligence_menu(conn):
    client = GitHubIntelligence()
    print("\nGITHUB REPOSITORY INTELLIGENCE")
    print("  [1] Search public repositories")
    print("  [2] Inspect a repository (owner/name)")
    choice = input("Select an option: ").strip()

    if choice == "1":
        query = input("Search query: ").strip()
        repositories = client.search_repositories(query, limit=10)
        if not repositories:
            print("\n  No repositories found.")
            return
        for repository in repositories:
            print("\n  %s" % repository["full_name"])
            print("    %s" % (repository.get("description") or "No description"))
            print("    Stars: %s | Forks: %s | Language: %s" % (
                repository.get("stars"), repository.get("forks"),
                repository.get("language") or "n/a"))
            print("    %s" % repository.get("html_url"))
        return
    if choice == "2":
        full_name = input("Repository (owner/name): ").strip()
        result = client.repository_intelligence(full_name)
        repository = result["repository"]
        maintenance = result["maintenance"]
        print("\n  %s" % repository["full_name"])
        print("  URL                 : %s" % repository.get("html_url"))
        print("  Description         : %s" % (repository.get("description") or "-"))
        print("  Stars / forks       : %s / %s" % (
            repository.get("stars"), repository.get("forks")))
        print("  Language            : %s" % (repository.get("language") or "n/a"))
        print("  Archived            : %s" % repository.get("archived"))
        print("  Latest sampled commit: %s" % (result["latest_commit_at"] or "n/a"))
        print("  Maintenance estimate: %s (%s days since push)" % (
            maintenance["status"], maintenance["days_since_last_push"]))
        print("  Contributors sampled: %d" % len(result["contributors"]))
        print("  Issues sampled      : %d (sample complete: %s)" % (
            result["issues_sample_count"], result["issues_sample_complete"]))
        print("  Note: activity and maintenance are estimates from bounded public API samples.")
        return
    print("\n  Invalid option.")


def npm_intelligence_menu(conn):
    client = NpmRegistryIntelligence()
    print("\nnpm PACKAGE INTELLIGENCE")
    print("  [1] Package metadata")
    print("  [2] Bounded dependency graph (depth 2, up to 50 packages)")
    choice = input("Select an option: ").strip()

    if choice == "1":
        package_name = input("Package name: ").strip()
        package = client.package_metadata(package_name)
        print("\n  %s" % package["name"])
        print("  Description  : %s" % (package.get("description") or "-"))
        print("  Latest version: %s" % (package.get("latest_version") or "n/a"))
        print("  Published    : %s" % (package.get("published_at") or "n/a"))
        print("  Repository   : %s" % (package.get("repository") or "-"))
        print("  Homepage     : %s" % (package.get("homepage") or "-"))
        dependencies = package["dependencies"]
        print("  Dependencies : %d" % len(dependencies))
        for name, version in list(dependencies.items())[:10]:
            print("    %s: %s" % (name, version))
        if len(dependencies) > 10:
            print("    ... and %d more" % (len(dependencies) - 10))
        return
    if choice == "2":
        package_name = input("Package name: ").strip()
        result = client.dependency_graph(package_name, max_depth=2, max_nodes=50)
        graph = result["graph"]
        print("\n  Root package    : %s" % result["root_package"])
        print("  Packages/edges  : %d / %d" % (
            graph.number_of_nodes(), graph.number_of_edges()))
        print("  Graph truncated : %s" % result["truncated"])
        if result["unresolved_packages"]:
            print("  Unresolved      : %s" % ", ".join(result["unresolved_packages"]))
        if result["critical_packages"]:
            print("  Most depended-on packages:")
            for package in result["critical_packages"][:10]:
                print("    %s (used by %d package(s))" % (
                    package["name"], package["dependent_package_count"]))
        return
    print("\n  Invalid option.")


def security_audit_menu(conn):
    params = SecurityParameters()
    banner("SECURITY & QUALITY PARAMETERS AUDIT")
    checks = evaluate_security_posture(params, conn.url)
    for item in checks:
        print("  [%s] %-7s | %-28s | %s" % (
            item["status"], item["id"], item["parameter"], item["configured_value"]
        ))
        print("           %s" % item["detail"])


def web_ui_menu(conn):
    params = SecurityParameters()
    ctx = AppContext(conn=conn, security_params=params)
    run_web_ui(
        host=params.bind_host,
        port=params.port,
        open_browser=True,
        context=ctx,
    )


ACTIONS = {
    "1": lambda c: c.print_status(),
    "2": with_txs(wallet_explorer_menu),
    "3": transfer_eth_menu,
    "4": history_menu,
    "5": with_txs(fund_flow_menu),
    "6": with_txs(graph_menu),
    "7": with_txs(analytics_menu),
    "8": with_txs(report_menu),
    "10": wallet_identity_menu,
    "11": github_intelligence_menu,
    "12": npm_intelligence_menu,
    "13": web_ui_menu,
    "14": security_audit_menu,
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Transaction Archaeology CLI & Web UI")
    parser.add_argument("--web", action="store_true", help="Launch the local Web UI server directly.")
    parser.add_argument("--host", default="127.0.0.1", help="Web UI bind host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8050, help="Web UI port (default: 8050).")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser with --web.")
    parser.add_argument("--rpc", default=GANACHE_URL, help="Ganache JSON-RPC URL.")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    params = SecurityParameters(bind_host=args.host, port=args.port)
    conn = GanacheConnection(url=args.rpc, timeout=params.rpc_timeout_seconds)
    if args.web:
        ctx = AppContext(conn=conn, security_params=params)
        return run_web_ui(
            host=params.bind_host,
            port=params.port,
            open_browser=not args.no_browser,
            context=ctx,
        )

    banner("TRANSACTION ARCHAEOLOGY")
    if conn.connect():
        w3 = conn.w3
        print("  [OK] Connected to Ganache at %s | Chain ID %s | Latest block %s" %
              (conn.url, w3.eth.chain_id, w3.eth.block_number))
    else:
        print("  [!!] Ganache NOT reachable at %s" % conn.url)
        print("       Start Ganache (RPC server on port 7545); the menu will reconnect automatically.")
    pause()

    while True:
        clear_screen()
        print(MENU)
        choice = input("Select an option: ").strip()
        if choice == "9":
            print("\nGoodbye.")
            return 0
        action = ACTIONS.get(choice)
        if action is None:
            print("\n  Invalid option. Select one of the listed menu numbers.")
            pause()
            continue
        try:
            action(conn)
        except GanacheConnectionError as exc:
            print("\n  [CONNECTION ERROR] %s" % exc)
        except SecurityValidationError as exc:
            print("\n  [SECURITY ERROR] %s" % exc)
        except RateLimitError as exc:
            retry_after = (" Retry after: %s." % exc.retry_after) if exc.retry_after else ""
            print("\n  [API RATE LIMIT] %s%s" % (exc, retry_after))
        except APIError as exc:
            print("\n  [API ERROR] %s" % exc)
        except StorageError as exc:
            print("\n  [STORAGE ERROR] %s" % exc)
        except RequestException as exc:
            print("\n  [RPC ERROR] Network problem talking to Ganache: %s" % exc)
        except ValueError as exc:
            print("\n  [INPUT/RPC ERROR] %s" % describe_rpc_error(exc))
        except KeyboardInterrupt:
            print("\n  Cancelled.")
        except Exception as exc:  # keep the menu alive on unexpected errors
            print("\n  [ERROR] %s: %s" % (exc.__class__.__name__, exc))
        pause()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nGoodbye.")
