# Transaction Archaeology - CLI Blockchain Explorer

Python 3.9 + Web3.py + NetworkX against a local Ganache chain (http://127.0.0.1:7545).
Real chain data only. No mock transactions. No private keys are ever read or shown
(transfers use Ganache's unlocked accounts).

## Install (Windows CMD)
    cd transaction_archaeology
    py -3.9 -m venv venv
    venv\Scripts\activate
    python -m pip install --upgrade pip
    pip install -r requirements.txt

## Run
1. Start Ganache (Quickstart or a workspace) with RPC server http://127.0.0.1:7545.
2. `python main.py`

Outputs go to the `reports\` folder: transactions.csv, wallet_analysis.csv, wallet_graph.png,
investigation_report.txt (+ investigation_data.json).

## Judge demonstration (about 5 minutes, fresh Ganache)
1. [1] Connection Status  - chain ID, latest block (0 on a fresh chain), 10 accounts.
2. [3] Transfer ETH: 0 -> 1, 10 ETH      (Foundation -> Treasury, labels are only examples)
3. [3] Transfer ETH: 1 -> 2, 6 ETH
4. [3] Transfer ETH: 2 -> 3, 2 ETH
5. [3] Transfer ETH: 0 -> 4, 1 ETH       (side branch)
6. [3] Transfer ETH: 3 -> 1, 0.5 ETH     (creates a cycle)
   Each transfer prints hash, block, gas used, status.
7. [2] Wallet Explorer     - balances, in/out counts, totals.
8. [4] Transaction History - show all, then search wallet 1.
9. [5] Fund Flow: forward trace from 0, depth 4 -> 0->1->2->3 with hashes, cycle flagged.
       Also try backward trace from 3, and path search 0 -> 3.
10. [6] Relationship Analysis - metrics, text graph, adjacency matrix.
11. [7] Analytics: 19.5 ETH total, 5 transfers, 10 ETH largest (if you sent the amounts above).
12. [8] Generate report, then open the files in reports\.
Point out: every transfer is ON-CHAIN VERIFIED; hop chaining and graph paths are INFERRED;
no wallet identity or payment purpose is claimed.
