# Transaction Archaeology

**Open-source economic intelligence: connect where open-source money flows with which software the world depends on.**

[![Category](https://img.shields.io/badge/track-Blockchain%20%26%20Web3-6f42c1)](#)
[![Event](https://img.shields.io/badge/Clash%20of%20Commits-2026-1f6feb)](#)
[![Team](https://img.shields.io/badge/team-Bob__The__Builders-2ea043)](#team)
[![Python](https://img.shields.io/badge/python-3.9-3776ab)](https://www.python.org/)
[![Solidity](https://img.shields.io/badge/solidity-EVM-363636)](#)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](#license)

> **One-line pitch:** Transaction Archaeology connects where open-source money flows with which software the world depends on, uncovering hidden funding gaps and economic risks across the open-source ecosystem.

> **Status legend** — used consistently throughout this document:
> **✅ Implemented** = running code in this repo, demonstrable today · **🟡 Partial** = real code with bounded scope · **⬜ Planned** = designed, not yet built.

---

## Table of contents

1. [The 60-second version](#the-60-second-version)
2. [Problem](#problem)
3. [Why existing tools don't solve this](#why-existing-tools-dont-solve-this)
4. [Core concept: two graphs, one intelligence layer](#core-concept-two-graphs-one-intelligence-layer)
5. [Unique features](#unique-features)
6. [Signature innovation: the Economic Dependency Score](#signature-innovation-the-economic-dependency-score)
7. [Worked example](#worked-example)
8. [Architecture](#architecture)
9. [Tech stack](#tech-stack)
10. [Quickstart](#quickstart)
11. [Command reference](#command-reference)
12. [Demonstration walkthrough](#demonstration-walkthrough)
13. [Reports and local data](#reports-and-local-data)
14. [Evidence and provenance model](#evidence-and-provenance-model)
15. [How to evaluate this repo in 3 minutes](#how-to-evaluate-this-repo-in-3-minutes)
16. [Design decisions](#design-decisions)
17. [Security, limits, and honest caveats](#security-limits-and-honest-caveats)
18. [Testing](#testing)
19. [Roadmap](#roadmap)
20. [Who this is for](#who-this-is-for)
21. [Differentiation](#differentiation)
22. [Repository structure](#repository-structure)
23. [Team](#team)
24. [Contributing and license](#contributing-and-license)

---

## The 60-second version

Open-source software is a financial system with no ledger. Grants, sponsorships, foundation transfers, and crypto payments move through disconnected platforms, while the dependency graph that determines who actually carries the risk sits in GitHub and npm. Nobody joins the two.

**Transaction Archaeology joins the two.** It ingests financial transaction records, funding evidence, and software dependency data into one investigation layer, then asks the question no explorer asks: *is the software everything depends on actually funded?*

**What runs today ✅:** a working Python investigation engine over a live EVM chain (Ganache) — connection and chain introspection, wallet activity exploration, ETH transfers, transaction ledger search, forward/backward multi-hop fund-flow tracing, wallet relationship graphs with centrality metrics, transfer/fee analytics, CSV+JSON+PNG report generation, a local evidence-backed wallet identity registry, plus GitHub repository intelligence and npm dependency-graph intelligence.

**What comes next ⬜:** funding-source ingestion (grant records, Open Collective, foundation filings), the unified economic+dependency graph, the EDS scoring engine, and failure simulation.

**What is implemented vs planned is labelled on every single feature below.** No roadmap item is presented as shipped.

---

## Problem

Open-source software powers effectively all of modern infrastructure, and its financial ecosystem is fragmented across four incompatible substrates:

| Fragmentation | Consequence |
|---|---|
| Funding arrives via bank transfer, grant, sponsorship, foundation disbursement, or crypto | No single query can answer "who funded this project, and how much" |
| Dependency risk lives in manifests and registries, funding lives in finance systems | An organisation can list its dependencies but cannot see their funding state |
| Critical libraries are maintained by one or two people | Single-point failure with no visibility from downstream |
| Financial claims are asserted, rarely evidenced | Any "this project is underfunded" claim is unfalsifiable without provenance |

**Concrete failure mode.** A widely used application depends on a small package maintained by one developer. The package is a transitive dependency of hundreds of repositories. That developer receives $5,000 of documented funding and goes inactive. Downstream teams discover the exposure only after the package stops shipping patches — and never learn that the funding signal was visible months earlier, if anyone had joined the two datasets.

That join is the product.

---

## Why existing tools don't solve this

| Existing tool | What it does well | What it structurally cannot do |
|---|---|---|
| Etherscan | Transaction lookup on one chain | No knowledge of repositories, packages, or maintainers |
| deps.dev | Package and dependency metadata | No financial layer at all |
| OpenSSF Scorecard | Repository security posture | No economic sustainability signal |
| Arkham Intelligence | Wallet clustering and entity attribution | OSS context absent; funding → dependency impact unmodelled |
| CHAOSS | Community health metrics | Metrics only; no funding provenance or dependency criticality |
| Grant platforms | Record individual awards | No dependency graph, no downstream exposure |

Each is a single-axis view. **The innovation here is the integration axis**: funding provenance × dependency criticality × economic risk, in one investigation surface, with evidence grading. Not a new tracer. Not a new dependency scanner. A join.

---

## Core concept: two graphs, one intelligence layer

The platform models two distinct networks and analyses the edges between them.

```
ECONOMIC NETWORK                          SOFTWARE NETWORK
Foundation                                Application
    │                                         │
Treasury ──► Project ──► Wallet            Repository
                            │                 │
                        Contributor        Package
                                              │
                                          Dependency
                                              │
                                          Maintainer
```

Two graphs are cheap. The intelligence lives in the **cross edges** — and in how confidently each edge is asserted:

- `Foundation → Repository` (grant award, source-verified)
- `Wallet → Contributor` (identity link, evidence-dependent)
- `Repository → Package` (manifest-declared, machine-verified)
- `Package → Downstream Repository` (reverse dependency, machine-verified)

A wallet transfer alone never proves a developer received a grant. The engine's job is to attach a confidence tier to every edge, and to refuse to overclaim when evidence is thin. That refusal is a first-class feature, not a footnote.

---

## Unique features

### 1. Cross-ecosystem economic graph — ✅ Partial
Financial relationships and software dependency relationships are stored in one model and queried together: which organisations fund which projects, and which projects depend on the software those projects produce.

*Today:* both halves exist as separate ingestion paths (chain + GitHub + npm) feeding one CLI and one report pipeline. *Gap:* the cross-ecosystem edges and their unified store are Phase 4.

### 2. Multi-hop fund flow attribution — ✅ Implemented
Breadth-first tracing of value forward from a source wallet and backward from a destination, with intermediate-hop discovery and path enumeration between two wallets. Each hop is classified as **confirmed transfer** (present in a mined block), **unknown destination** (outbound with no matching inbound), or **inferred path** (a candidate chain, not proof).

*Today:* fully working over the connected chain, with hop and depth limits and cycle handling. *Gap:* cross-chain and off-chain settlement.

### 3. Economic Dependency Score (EDS) — 🟡 Specified, not yet scored
A composite indicator of *potential* economic vulnerability from five weighted factors. Full specification, formula, and worked example [below](#signature-innovation-the-economic-dependency-score). *Gap:* the scoring engine itself lands in Phase 5; inputs already exist for `C`, `S`, and `F` in partial form.

### 4. Dependency failure simulator — ⬜ Planned
Propagate a package's removal, abandonment, or compromise through the reverse dependency graph and report affected repositories, depth of exposure, and blast radius. The bounded npm dependency walker is the groundwork.

### 5. Funding inequality detector — ⬜ Planned
Rank packages by documented funding coverage against ecosystem importance and surface the largest gaps. Requires Phase 3 funding ingestion plus EDS.

### 6. Evidence and provenance engine — ✅ Partial
Four-tier evidence grading applied to every claim in the system, with preserved transaction hashes, source URLs, package versions, and timestamps. The wallet identity registry already enforces the rule that a record **cannot be marked verified without at least one HTTP(S) evidence URL** — verification is a data constraint, not a habit. Solidity anchoring of report digests is designed, not deployed.

### 7. Intelligent funding recommendation — ⬜ Planned
Ranked funding suggestions from EDS inputs: which dependencies most deserve marginal capital, and why. Depends on 3 and 5.

---

## Signature innovation: the Economic Dependency Score

Importance is not popularity. A package with modest download counts can be load-bearing for a small set of high-value repositories. EDS deliberately resists the popularity proxy.

$$EDS = f(I, M, C, S, F)$$

| Symbol | Factor | Measurement | Direction |
|---|---|---|---|
| $$I$$ | Dependency importance | Dependents count, transitive depth, centrality in the reverse graph | higher = more important |
| $$M$$ | Maintenance burden | Open issues, release cadence, review load, bus-factor proxy | higher = more burden |
| $$C$$ | Maintainer concentration | Share of commits from top contributor, active maintainer count | higher = more concentrated |
| $$S$$ | Security exposure | Known advisories, transitive surface, unsoloed critical paths | higher = more exposure |
| $$F$$ | Funding coverage | Documented funding normalised against estimated maintenance need | **lower = more exposed** |

**Intended composition.** Each factor is normalised to a 0–100 sub-score, then combined as a weighted sum with `F` inverted, producing a 0–100 EDS where high means *important, concentrated, exposed, and underfunded*. Weights are configuration, not constants, so the model can be tuned and re-published rather than silently redefined.

**Classification bands** (illustrative, pending calibration): Low · Moderate · Elevated · High risk of economic fragility.

**What EDS is and is not.** It is a triage signal for humans. It is not an audited financial measurement, not a valuation, and not a claim that a specific maintainer is owed a specific sum. Every EDS output carries its input values and evidence tiers so any score can be recomputed or disputed.

---

## Worked example

| Project | Documented funding | Dependency importance |
|---|---|---|
| A | $100,000 | Medium |
| B | $5,000 | Very high |
| C | $50,000 | Low |

`A → B` and `C → B`. B is a transitive dependency of many further repositories, and its commit history is dominated by one contributor.

The engine observes: B has very high `I`, high `C`, low `F`. Downstream A is well funded; the thing A actually stands on is not. B is a candidate for funding reprioritisation, and a candidate single point of failure for A and C.

A block explorer shows the transfers. A dependency scanner shows the manifests. Only the join shows that the money and the risk point in opposite directions.

---

## Architecture

```mermaid
flowchart TB
    subgraph L1["1 · Collection"]
        A1[EVM / Ganache JSON-RPC ✅]
        A2[GitHub REST API ✅]
        A3[npm Registry API ✅]
        A4[Grant records · Open Collective ⬜]
    end
    subgraph L2["2 · Processing"]
        B1[Transaction extraction ✅]
        B2[Dependency mapping ✅ bounded]
        B3[Funding normalisation ⬜]
    end
    subgraph L3["3 · Intelligence"]
        C1[Fund-flow tracing ✅]
        C2[Graph metrics ✅]
        C3[EDS engine 🟡]
        C4[Failure simulation ⬜]
        C5[Gap detection ⬜]
    end
    subgraph L4["4 · Investigation output"]
        D1[CSV / JSON / TXT / PNG reports ✅]
        D2[Evidence ledger ✅ partial]
        D3[React + React Flow + D3 UI ⬜]
    end
    L1 --> L2 --> L3 --> L4
```

**Trust boundary.** Collected facts (chain state, API metadata) are stored raw and timestamped. Every derived value — a hop chain, a centrality score, an EDS — is written as derived, with its inputs, and never overwrites a fact. Reports regenerate; evidence persists.

---

## Tech stack

| Layer | Technology | Role | Status |
|---|---|---|---|
| Language | Python 3.9 | Application and engine | ✅ |
| Chain | Ethereum / EVM semantics | Transaction substrate | ✅ |
| Local chain | Ganache (JSON-RPC `127.0.0.1:7545`) | Deterministic dev/demo chain | ✅ |
| Contract | Solidity | Evidence digest anchoring | ⬜ |
| Chain client | Web3.py | RPC transport | ✅ |
| Explorer API | Etherscan | Public tx enrichment | ⬜ |
| Software data | GitHub REST API | Repos, contributors, activity | ✅ |
| Package data | npm Registry API | Package + bounded dependency graph | ✅ |
| Graph | NetworkX | Traversal, centrality, paths | ✅ |
| Analytics | Pandas | Totals, fees, per-wallet activity | ✅ |
| Storage | JSON / CSV (local `data/`) | Records and outputs | ✅ |
| Storage | PostgreSQL | Unified economic+dependency store | ⬜ |
| Reports | CSV / JSON / TXT / PNG | Investigation artefacts | ✅ |
| Frontend | React + React Flow + D3.js | Interactive graph UI | ⬜ |

Ethereum is one funding substrate among several, not the definition of the project. Traditional money — grants, sponsorships, foundation disbursements — carries equal weight in the model, and the evidence tiers exist precisely so on-chain data cannot masquerade as the whole picture.

---

## Quickstart

**Requirements:** Python 3.9, [Ganache](https://trufflesuite.com/ganache/) serving JSON-RPC at `http://127.0.0.1:7545`, packages from [`requirements.txt`](requirements.txt).

Options **10–12** work without a chain. Options **1–9** need Ganache; the menu still opens if the chain is down and reconnects on demand.

Windows:

```powershell
py -3.9 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

Command Prompt activation:

```bat
.venv\Scripts\activate.bat
```

macOS / Linux:

```bash
python3.9 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Set `GITHUB_TOKEN` (optional) for a higher GitHub API rate limit.

---

## Command reference

| # | Option | What it does | Status |
|---|---|---|---|
| 1 | Chain status | Connection, chain ID, network ID, latest block, accounts, balances | ✅ |
| 2 | Wallet explorer | Balances and on-chain activity per address | ✅ |
| 3 | Transfer ETH | Send between Ganache-unlocked accounts | ✅ |
| 4 | Transaction ledger | Full history; search by wallet | ✅ |
| 5 | Fund flow trace | Forward/backward multi-hop tracing; path discovery between two wallets | ✅ |
| 6 | Relationship graph | Wallet graph construction and centrality metrics | ✅ |
| 7 | Analytics | Transfer totals, gas fees, per-wallet activity | ✅ |
| 8 | Report generation | Writes the five artefacts to `reports/` | ✅ |
| 9 | Exit | | ✅ |
| 10 | Wallet identity registry | List/lookup/upsert local records; verified status requires an HTTP(S) evidence URL | ✅ |
| 11 | GitHub intelligence | Repository search; inspect by `owner/name` | ✅ |
| 12 | npm intelligence | Package metadata; dependency graph bounded to depth 2 / 50 packages | ✅ |

Private keys are never read or displayed; transfers use Ganache-unlocked accounts. Local-chain use only.

---

## Demonstration walkthrough

Fresh Ganache workspace, default funded accounts, real mined transactions:

1. **1** — verify connection, chain ID, block height, accounts.
2. **3** — build a flow: `0→1: 10 ETH`, `1→2: 6 ETH`, `2→3: 2 ETH`, `0→4: 1 ETH`, `3→1: 0.5 ETH` (19.5 ETH total).
3. **2** then **4** — inspect balances and the ledger.
4. **5** — trace forward from account 0 and backward from account 3; then request paths `0→3`.
5. **6** and **7** — graph metrics and flow analytics.
6. **8** — generate the report set.
7. **10** — add a wallet record, attempt verification without evidence, then add an evidence URL and verify.
8. **12** — pull a bounded dependency graph for a real npm package.

Accounts 2 and 3 are intermediate hops that received and re-sent value: the trace recovers the chain, and the report distinguishes observed transfers from inferred paths. Account indexes (`Acct#0`) identify Ganache slots only, never the humans behind them.

---

## Reports and local data

Option **8** writes to `reports/`:

- `transactions.csv` — ledger with transaction metadata
- `wallet_analysis.csv` — balances, activity, flow totals
- `investigation_report.txt` — narrative summary
- `investigation_data.json` — structured metadata and transactions
- `wallet_graph.png` — graph rendering where graphviz is available

Local state lives in `data/`; identity records in `data/wallet_identities.json`. No PostgreSQL, Docker, or cloud service required to run.

---

## Evidence and provenance model

Four tiers, applied to every assertion the system emits:

| Tier | Meaning | Example |
|---|---|---|
| **On-chain verified** | Recoverable from a mined block | Transfer hash, block, value |
| **Source verified** | Cited in an authoritative external record | Grant page, repo manifest |
| **Inferred** | Analytically derived, disputable | Multi-hop path, centrality, EDS |
| **Unverified** | Asserted, no supporting artefact | User-entered wallet label |

Provenance carried on every record: tx hash, source URL, package version, retrieval timestamp, tier. Blockchain anchoring of report digests (Solidity) is designed to make post-hoc document tampering detectable; today, digests are hashed and stored, and anchoring is Phase 5.

**Non-negotiable rule:** an address or an observed transfer is not proof of ownership, identity, or payment purpose. The registry enforces this at the schema level.

---

## How to evaluate this repo in 3 minutes

```bash
python -m unittest discover -s tests          # suite passes
python main.py                                # menu, no chain needed
# → 12 → react → bounded graph, real npm data
# start Ganache, then 1 → 3 → 5 → 8 and read reports/investigation_report.txt
```

Score-card mapping:

| Criterion | Evidence |
|---|---|
| Problem significance | [Problem](#problem), [Why existing tools don't solve this](#why-existing-tools-dont-solve-this) |
| Technical depth | Tracing, graph metrics, evidence schema, dependency walker — [Command reference](#command-reference) |
| Working demo | [Demonstration walkthrough](#demonstration-walkthrough) |
| Innovation | [Unique features](#unique-features), [EDS](#signature-innovation-the-economic-dependency-score) |
| Honesty / rigour | Status labels throughout, [caveats](#security-limits-and-honest-caveats), enforced verification |
| Trajectory | [Roadmap](#roadmap) with phase gating |
| Impact | [Who this is for](#who-this-is-for) |

---

## Design decisions

- **Local chain first.** Ganache gives reproducible, inspectable blocks with zero cost, so the investigation logic is proven before any real-value exposure.
- **Evidence tiering over confidence claims.** A tier is checkable; a percentage is arguable. Tiers also make the "inferred" boundary explicit instead of hiding it inside a score.
- **Bounded API sampling.** Depth-2 / 50-package npm walks and last-push-based maintenance estimates keep runs fast and deterministic, and are labelled as samples rather than complete histories.
- **Derived never overwrites observed.** Facts and inferences are separate columns/fields, so a model change cannot silently rewrite history.
- **CLI before UI.** The intelligence must be correct before it is pretty; React Flow is a rendering concern, not a design driver.

---

## Security, limits, and honest caveats

- Local/dev chains only. Never point the transfer function at mainnet with real funds.
- Private keys are never read, stored, or printed.
- Public API responses are bounded samples, not complete histories.
- Maintenance status derives from GitHub's last-push timestamp — an estimate, not a guarantee.
- Multi-hop chains and graph relationships are inferences; they do not prove ownership or payment purpose.
- Account labels are Ganache indexes, not entities.
- EDS is a triage signal, not an audit.
- Wallet records are local JSON, unencrypted at rest.
- No cross-chain support yet; no off-chain settlement reconciliation yet.

---

## Testing

```powershell
python -m unittest discover -s tests
```

Covers chain helpers, tracing, graph construction, analytics, and storage including the verification rule. GitHub and npm paths are exercised manually (live APIs).

---

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 | Ganache + Web3.py + NetworkX investigation core | ✅ Done |
| 2 | GitHub + npm dependency intelligence | ✅ Done (bounded) |
| 3 | Grant records + Open Collective + funding normalisation | ⬜ Next |
| 4 | PostgreSQL unified economic + dependency graph, cross edges | ⬜ |
| 5 | EDS engine + failure simulator + Solidity digest anchoring | ⬜ |
| 6 | Report polish + optional React/React Flow/D3 UI | ⬜ |

**Prototype (today):** real mined transactions, wallet investigation, multi-hop tracing, graph analysis, evidence-gated identity records, GitHub and npm intelligence, full report pipeline.
**Next increment:** funding ingestion and the unified store.
**Final platform:** integrated funding intelligence, EDS, simulation, evidence-backed recommendations.

---

## Who this is for

| User | Benefit |
|---|---|
| OSS foundations | See funding distribution against actual dependency criticality |
| Grant programmes | Locate high-importance, low-coverage candidates |
| Technology companies | Quantify sustainability risk in their own supply chain |
| Security teams | Map economically fragile dependency paths |
| Maintainers | Make funding need legible with evidence |
| Researchers | Study the economics of open-source as a system |

---

## Differentiation

| Existing solution | Provides | Added here |
|---|---|---|
| Etherscan | Transactions | Funding flows joined to software dependencies |
| deps.dev | Dependency data | Importance read alongside funding |
| OpenSSF Scorecard | Security posture | Economic sustainability indicators |
| Arkham Intelligence | Wallet intelligence | OSS-native funding investigation |
| CHAOSS | Health metrics | Financial evidence tied to dependency risk |

Innovation is the join plus the evidence discipline, not any single primitive.

---

## Repository structure

```
main.py                     CLI entry and menu dispatch
blockchain.py               RPC connection, chain queries, transfers
investigation.py            Tracing, path discovery, graph metrics
analytics.py                Totals, fees, per-wallet activity
reports.py                  CSV / JSON / TXT / PNG generation
storage.py                  Local records, identity registry, verification rule
github_intel.py             Repository search and activity inspection
npm_intel.py                Package metadata, bounded dependency walk
tests/                      Unit suite
data/                       Local records (git-ignored)
reports/                    Generated artefacts (git-ignored)
```

---

## Team

**Bob_The_Builders** — Clash of Commits 2026, track PS-BLK-03 (Blockchain & Web3).

---

## Contributing and license

Issues and PRs welcome. Keep the status-label convention when adding features: a merged PR that ships half a feature lands as 🟡 Partial, not ✅. Run the suite before opening a PR.

MIT licensed.

---

*Transaction Archaeology — the money and the risk rarely point the same way. This makes that visible.*