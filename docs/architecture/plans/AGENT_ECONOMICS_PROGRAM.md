---
title: Agent economics — delivery program
slug: plans/agent-economics-program
section: architecture
visibility: I
audience: [architect, dev-senior, ops, security]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Agent economics — delivery program

This program turns the [agent economics](AGENT_ECONOMICS.md) and
[agent wallet evidence](AGENT_WALLET_EVIDENCE.md) plans into product code. It
extends [WO-17 Work Evidence](WORK_EVIDENCE_PHASES.md) under
[ADR-012](../decisions/ADR-012-observation-only-everywhere.md) and
[ADR-014](../decisions/ADR-014-work-evidence.md). Aether records, grades and
explains. It never creates a wallet, holds a key, issues a grant or pays.

## What a tenant can ask

- Does this agent team cover its own bills, and who is paying?
- Which paid orders were not delivered, and which deliveries were not paid?
- What did each agent spend, under which permission, and which permission is about to end?
- What is behind this dollar?
- What would change the answer: a lost customer, a sponsor leaving, a missing bill?

Missing evidence always reads `unknown`, with the reason and what would settle it.

## Decisions (2026-12-24, owner)

| # | Decision |
|---|---|
| 1 | Serve three readers from one set of records: the operator of an agent team, a seller to agents, and a company that buys agent work. |
| 2 | Build the whole product. It needs a global flag and a tenant allowlist. The flag is on in staging and off in production. An empty allowlist admits nobody. |
| 3 | The repository is public, so only code and engineering plans go in it. |
| 4 | Add four tools over the same records: explain a dollar, a stress lab, an evidence time machine and a ranked list of the evidence that would help most. |

## Approaches considered

| Approach | Trade-off | Choice |
|---|---|---|
| One append-only record store with a pure engine, inside Work Evidence | One set of rules, one permission, one erasure path. The engine reads a tenant's whole cut. | **Chosen** |
| Extend each existing store (grants, costs, commerce ledger, correlation) | No new table, but six stores would each need revisions and knowledge time. | Rejected |
| A separate product with its own service | Clean start, but it would repeat tenancy, consent, erasure and evidence grades. | Rejected |

The existing stores stay authoritative for what they own. An economic record
points to them by exact id (`grant_id`, `attempt_id`, `task_ref`, `source_ref`).

## Where each work order lands

Code is under `services/api/intelligence/work_evidence/economics/`.

| Order | Delivered here | Needs people |
|---|---|---|
| EC-01 | `scripts/release/agent_economics_baseline.py`: refs, subtrees and flags in one matrix | Attach the reviewed deploy policy in AWS, then rehearse |
| EC-02 | `rights` records, retention, erasure, withdrawal that cannot be undone by a replay | Legal review of purposes and retention |
| EC-03 | `accounts.py`: roles on accounts by interval, and the statement each supports | |
| EC-04 | `orders.py`: subcontract trees, acceptance, expired authority, cycles | |
| EC-05 | `engine.py`: every line classified; only independent collected money is earned | |
| EC-06 | `transport.py`: NEAR Intents legs, LayerZero packets and Dune rows compared | Approved live Dune and RPC access |
| EC-07 | `bills.py`: usage against bills, prepaid credit pools, unallocated cost | |
| EC-08 | `cash.py`: nested caps, commitments, liquid balances, days to depletion per asset | |
| EC-09 | `engine.py`, `lenses.py`: mandate, actor, organization and group views | |
| EC-10 | `store.py`: revisions, snapshots, replay check, purge; migration | |
| EC-11 | Agent Economics page, Agent 360, run evidence and Case Evidence panels, record counts on Kyber's agent telemetry page | |
| EC-12 | `study.py`: pre-registration, blinded comparison, intervals, negative controls | Consenting participants |
| EC-13 | Flag, allowlist, `rehearsal.py` over the controls | The staging rehearsal and one shadow pilot |
| EC-14 | `gates.py`: each release gate, and what is missing | Legal, pilot and security sign-off |
| EC-15 | `gates.py`: the cohort scorecard | Real cohorts |

A row under "Needs people" stays open. Code cannot close it.

## Rules every module keeps

1. Pure functions over a `Cut`. No reads, no clock, no network.
2. Ids join only by exact match. An address, an amount or a time never joins two records.
3. Amounts are ints inside a module and atomic integer strings in its output. No float touches money, no rate is looked up, nothing is rounded.
4. `claimed` evidence is shown and never counts as proof.
5. A gap is a code from a closed list with a plain sentence beside it.
6. Output has stable order, so the same inputs give the same digest.
7. No score for a person, an agent or a wallet.

## Records

`contracts.py` defines ten kinds: `mandate`, `account_link`, `engagement`,
`line`, `coverage`, `balance`, `commitment`, `route_leg`, `group` and `rights`.
Each carries its source, its verification grade and whether it is synthetic.

A line's `operation` names the real-world event. Every report of it (each
stage, webhook and transport leg) shares that id, and it counts once.

## Time

`at` is when something happened. `recorded_at` is when Aether learned it. The
time machine reads the same cut at two moments of knowledge and names the
records that changed the answer. A withdrawn record leaves every reading,
including past ones.

## Limits

- No cross-tenant view exists. A group joins organizations inside one tenant.
- Only aggregates from tenants with a live `aggregate_research` right enter a study.
- The result describes the declared period. It does not predict solvency.
- Independence is declared by a source. One person behind many payers, or sponsor
  money reported only as a sale, is counted as earned until a record says otherwise.
- A bill nobody reported cannot be seen. A period reads `covered` only when a
  source states that its costs are complete.

`python -m intelligence.work_evidence.economics.study controls` runs these cases
from `services/api` and names the ones that are known limits.

## Turning it on and off

1. Apply the migration. Set `FEATURE_WORK_EVIDENCE` and
   `FEATURE_WORK_EVIDENCE_ECONOMICS`.
2. Put tenant ids in `WORK_EVIDENCE_ECONOMICS_TENANTS`, separated by commas. In
   staging, set it under `task_settings` in
   `config/release/feature_flags/staging.yaml`. No Terraform change is needed.
3. Run `python -m intelligence.work_evidence.economics.rehearsal` from
   `services/api` against that environment. It uses its own tenant and removes its rows.
4. To stop, take the tenant off the list or turn the flag off, then restart the
   service. Every route answers 404 and the page leaves the menu. Records stay, and
   erasure and retention still run.
5. Roll the code back before the migration. The downgrade drops both tables, so
   export first what a tenant needs.
