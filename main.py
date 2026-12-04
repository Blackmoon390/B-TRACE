"""main.py - Transaction Archaeology: CLI blockchain explorer for a local Ganache chain."""
import sys

from requests.exceptions import RequestException

from analytics import analytics_menu
from blockchain import (GanacheConnection, GanacheConnectionError, banner, clear_screen,
                        describe_rpc_error, pause)
from fund_flow import fund_flow_menu
from graph_analysis import graph_menu
from report_generator import report_menu
from transaction_tracker import fetch_all_transactions, history_menu, transfer_eth_menu
from wallet_explorer import wallet_explorer_menu

MENU = """
==================================================================
   TRANSACTION ARCHAEOLOGY  -  CLI Blockchain Explorer
==================================================================
   [1] Blockchain Connection Status
   [2] Wallet Explorer
   [3] Transfer ETH
   [4] Transaction History
   [5] Fund Flow Investigation
   [6] Wallet Relationship Analysis
   [7] Financial Analytics
   [8] Generate Investigation Report
   [9] Exit
=================================================================="""


def with_txs(func):
    """Adapter: fetch fresh on-chain transactions, then call func(conn, txs)."""
    def runner(conn):
        func(conn, fetch_all_transactions(conn))
    return runner


ACTIONS = {
    "1": lambda c: c.print_status(),
    "2": with_txs(wallet_explorer_menu),
    "3": transfer_eth_menu,
    "4": history_menu,
    "5": with_txs(fund_flow_menu),
    "6": with_txs(graph_menu),
    "7": with_txs(analytics_menu),
    "8": with_txs(report_menu),
}


def main():
    conn = GanacheConnection()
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
            print("\n  Invalid option. Enter a number from 1 to 9.")
            pause()
            continue
        try:
            action(conn)
        except GanacheConnectionError as exc:
            print("\n  [CONNECTION ERROR] %s" % exc)
        except RequestException as exc:
            print("\n  [RPC ERROR] Network problem talking to Ganache: %s" % exc)
        except ValueError as exc:
            print("\n  [RPC ERROR] %s" % describe_rpc_error(exc))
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
