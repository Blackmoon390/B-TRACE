"""fund_flow.py - multi-hop, time-ordered tracing of ETH transfers.

Every individual transfer is ON-CHAIN VERIFIED. Linking transfers into a continuing
"flow of funds" is an INFERENCE: ETH is fungible, so the chain cannot prove that the
ETH received in hop N is the same ETH sent in hop N+1. Wallet identities and the
purpose of any payment are never verified here.
"""
from blockchain import PROV_INFERRED, PROV_ONCHAIN, banner, fmt_eth, section
from transaction_tracker import tx_key, value_transfers

MAX_NODES = 400


def _node(addr, edges=None, cycle=False):
    return {"address": addr, "edges": edges or [], "cycle": cycle}


def trace(txs, start, direction="forward", max_depth=4):
    """Build a tree of time-ordered transfers from `start`.

    forward : follow outgoing transfers (where did the ETH go?)
    backward: follow incoming transfers (where did the ETH come from?)
    A hop is only followed if it happens strictly after (forward) or before (backward)
    the previous hop in chain order (block, tx index).
    """
    transfers = value_transfers(txs)
    counter = {"n": 0}
    fwd = direction == "forward"

    def expand(addr, bound, depth, path):
        node = _node(addr)
        if depth >= max_depth or counter["n"] >= MAX_NODES:
            return node
        if fwd:
            cands = [t for t in transfers if t["from"] == addr and tx_key(t) > bound]
        else:
            cands = [t for t in transfers if t["to"] == addr and tx_key(t) < bound]
        cands.sort(key=tx_key)
        for t in cands:
            nxt = t["to"] if fwd else t["from"]
            counter["n"] += 1
            if nxt in path:
                node["edges"].append({"tx": t, "child": _node(nxt, cycle=True)})
            else:
                node["edges"].append({"tx": t, "child": expand(nxt, tx_key(t), depth + 1, path | {nxt})})
        return node

    bound = (-1, -1) if fwd else (10 ** 12, 0)
    return expand(start, bound, 0, {start})


def find_paths(txs, src, dst, max_depth=6, limit=20):
    """All time-ordered transfer chains src -> ... -> dst (each a list of tx dicts)."""
    transfers = sorted(value_transfers(txs), key=tx_key)
    found = []

    def dfs(addr, bound, chain, seen):
        if len(found) >= limit or len(chain) >= max_depth:
            return
        for t in transfers:
            if t["from"] == addr and tx_key(t) > bound and (t["to"] == dst or t["to"] not in seen):
                if t["to"] == dst:
                    found.append(chain + [t])
                else:
                    dfs(t["to"], tx_key(t), chain + [t], seen | {t["to"]})

    dfs(src, (-1, -1), [], {src})
    return found


def tree_chains(node):
    """Flatten a trace tree into root-to-leaf chains of tx dicts."""
    if not node["edges"]:
        return []
    chains = []
    for e in node["edges"]:
        sub = tree_chains(e["child"])
        if sub:
            chains.extend([[e["tx"]] + s for s in sub])
        else:
            chains.append([e["tx"]])
    return chains


def top_chains(txs, limit=5):
    """Longest multi-hop forward chains found anywhere in the ledger (for the report)."""
    seen, chains = set(), []
    for start in sorted({t["from"] for t in value_transfers(txs)}):
        for chain in tree_chains(trace(txs, start, "forward", 6)):
            key = tuple(t["hash"] for t in chain)
            if len(chain) >= 2 and key not in seen:
                seen.add(key)
                chains.append(chain)
    chains.sort(key=lambda c: (-len(c), -sum(t["value"] for t in c)))
    return chains[:limit]


# ------------------------------------------------------------------- printing
def _print_node(conn, node, direction, depth, stats):
    indent = "    " * depth
    fwd = direction == "forward"
    for e in node["edges"]:
        t, child = e["tx"], e["child"]
        stats["hops"] += 1
        stats["hashes"].add(t["hash"])
        pass
        print(indent + "|")
        print(indent + "| %s ETH   [%s]" % (fmt_eth(t["value"]), PROV_ONCHAIN))
        print(indent + "| tx %s" % t["hash"])
        print(indent + "| block %d, %s" % (t["block"], t["time"]))
        print(indent + ("v" if fwd else "^"))
        label = "%s (%s)" % (conn.label(child["address"]), child["address"])
        if child["cycle"]:
            label += "  <-- already in this path (cycle)"
        print(indent + label)
        if not child["cycle"]:
            _print_node(conn, child, direction, depth + 1, stats)


def _print_chain(conn, chain, idx=None):
    if idx is not None:
        print("\n  Path %d (%d hop%s)" % (idx, len(chain), "" if len(chain) == 1 else "s"))
    print("  %s (%s)" % (conn.label(chain[0]["from"]), chain[0]["from"]))
    for t in chain:
        print("      |")
        print("      | %s ETH   [%s]" % (fmt_eth(t["value"]), PROV_ONCHAIN))
        print("      | tx %s" % t["hash"])
        print("      | block %d, %s" % (t["block"], t["time"]))
        print("      v")
        print("  %s (%s)" % (conn.label(t["to"]), t["to"]))


def _disclaimer():
    section("Provenance notes")
    print("  %-18s Each transfer shown above exists in a confirmed Ganache block." % PROV_ONCHAIN)
    print("  %-18s Treating consecutive hops as one continuing flow of funds is based on" % PROV_INFERRED)
    print("  %-18s ordering only; ETH is fungible, so this is not proof of the same funds." % "")
    print("  Wallet ownership/identity and the purpose of payments are NOT verified.")


def fund_flow_menu(conn, txs):
    banner("FUND FLOW INVESTIGATION")
    if not value_transfers(txs):
        print("  No successful ETH transfers on-chain yet. Use [3] Transfer ETH first.")
        return
    print("  [1] Trace forward  (where did a wallet's ETH go?)")
    print("  [2] Trace backward (where did a wallet's ETH come from?)")
    print("  [3] Find transfer paths between two wallets")
    choice = input("  Choice: ").strip()
    if choice not in ("1", "2", "3"):
        print("  Invalid choice.")
        return
    start = conn.resolve_wallet(input("  %s wallet (address or account #): " % ("Source" if choice == "3" else "Start")))
    if not start:
        print("  Invalid wallet.")
        return
    depth_raw = input("  Maximum hops [4]: ").strip() or "4"
    depth = int(depth_raw) if depth_raw.isdigit() and int(depth_raw) > 0 else 4

    if choice == "3":
        dst = conn.resolve_wallet(input("  Destination wallet (address or account #): "))
        if not dst:
            print("  Invalid wallet.")
            return
        paths = find_paths(txs, start, dst, depth)
        section("Paths %s -> %s" % (conn.label(start), conn.label(dst)))
        if not paths:
            print("  No time-ordered on-chain transfer path found within %d hops." % depth)
        for i, p in enumerate(paths, 1):
            _print_chain(conn, p, i)
        if paths:
            _disclaimer()
        return

    direction = "forward" if choice == "1" else "backward"
    tree = trace(txs, start, direction, depth)
    section("%s trace from %s" % (direction.capitalize(), conn.full(start)))
    if not tree["edges"]:
        print("  No %s transfers found for this wallet." % ("outgoing" if direction == "forward" else "incoming"))
        return
    print("\n%s (%s)" % (conn.label(start), start))
    stats = {"hops": 0, "hashes": set()}
    _print_node(conn, tree, direction, 0, stats)
    print("\n  Hops displayed: %d | Distinct transactions: %d" % (stats["hops"], len(stats["hashes"])))
    _disclaimer()
