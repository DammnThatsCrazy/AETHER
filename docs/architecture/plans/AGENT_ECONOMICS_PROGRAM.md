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
| 1 | Serve every reader from one set of records: the operator of an agent team, a seller to agents, a company that buys agent work, and a wallet or agent platform. |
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
| EC-02 | `rights` records, retention, erasure, withdrawal that cannot be undone by a replay; `intake.py` brings in what Aether already holds, `importer.py` reads a CSV file | Legal review of purposes and retention |
| EC-03 | `accounts.py`: roles on accounts by interval, and the statement each supports; `continuity.py`: who chose an action, and an agent's stated moves; `limits.py`: spending rules and what broke them; `rules.py`: a change that made a rule looser, field by field | |
| EC-04 | `orders.py`: subcontract trees, acceptance, expired authority, cycles, one payment split over several orders, part deliveries | |
| EC-05 | `engine.py`: every line classified; only independent collected money is earned | |
| EC-06 | `transport.py`: NEAR Intents legs, LayerZero packets and Dune rows compared, from a request or a landed run; a payment the network dropped stops counting; `freshness.py`: results that rest on a source that went quiet are out of date | Approved live Dune and RPC access |
| EC-07 | `bills.py`: usage against bills, prepaid credit pools, unallocated cost | |
| EC-08 | `cash.py`: nested caps, commitments, liquid balances, days to depletion per asset, and the same without the largest customer or with compute at half as much again; `earned.py`: the earned cost ratio, a stricter checklist and the first purchase after earning | |
| EC-09 | `engine.py`, `lenses.py`, `platform_view.py`: mandate, actor, organization and group views, read four ways; a seller sees one account that pays for several customers | |
| EC-10 | `store.py`: revisions, snapshots, replay check, purge; migration; `shares.py`: orders two tenants look at together | Privacy and legal review before a customer uses shared orders |
| EC-11 | Agent Economics page, Agent 360, run evidence and Case Evidence panels, record counts on Kyber's agent telemetry page | |
| EC-12 | `study.py`: pre-registration, blinded comparison, intervals, negative controls; `counts.py`: registry steps, jobs per payment and days to reconcile; `methods.py`: what a registry, a chain, a balance and a money-in check would have said; `measures.py`: every measure the study names; `minimum.py`: the least data that keeps the answers | Consenting participants |
| EC-13 | Flag, allowlist, `rehearsal.py` over the controls; `signals.py` and `reviews.py`: patterns to look at, a review of each, and alerts in the notification center | The staging rehearsal and one shadow pilot |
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

`contracts.py` defines twelve kinds: `mandate`, `account_link`, `engagement`,
`line`, `coverage`, `balance`, `commitment`, `route_leg`, `group`, `rights`,
`decision` and `move`.
Each carries its source, its verification grade and whether it is synthetic.
A thirteenth kind, `review`, is written only by Aether when a person opens or
closes a review. A fourteenth, `share`, is a workspace's half of a shared order
agreement, written only through the shared order steps. Nobody can send either
as a record, and no figure reads them.

A line's `operation` names the real-world event. Every report of it (each
stage, webhook and transport leg) shares that id, and it counts once.

## Bringing records in

Three ways: the API, a CSV file, or `POST /intake` over what Aether already
holds. Intake joins only on an exact id and lists what it left out, with the
reason. It keeps the source's grade: a calculated AI price stays an estimate, and
an order payment's payer stays `unknown` until a record says who they are. It
never reports a model cost that the case already reported. A linked wallet or
venue account comes in only for an agent that already has a permission on record.
Intake asks for those agents by id, so it never reads a customer's own wallet. A
wallet counts as proven only with a completed ownership proof. A person starts intake
once; after that the daily worker repeats it for that tenant.

## Time

`at` is when something happened. `recorded_at` is when Aether learned it. The
time machine reads the same cut at two moments of knowledge and names the
records that changed the answer. A withdrawn record leaves every reading,
including past ones.

## Out of date

A source is quiet when it has sent nothing for 35 days, so one that bills monthly is
not quiet between two bills. What rests on it is marked out of date from its last
record, for the scopes and periods it feeds and no others. A result with a marked
period cannot be kept or signed. Reading
it as known on that day gives the last good answer.

## Reviews and alerts

A signal has the same id for as long as the records raise it. A person with write
access starts a review and closes it as explained, records fixed or loss confirmed.
A possible duplicate charge also opens a payment case. The daily worker sends one
alert for each new signal, at most 20 a run and a line about the rest. An alert
names the record, what is missing and the next step. It names no person, agent or
account, and it goes when a record behind it is withdrawn.

## Shared orders

Two tenants can agree to look at named orders together. One offers and gets a code that
works once. The other reads the offer and answers with its own order ids. The first
confirms who answered. Then each sees the other's side of the orders both named: role,
dates, acceptance, units and amounts. No person, account, payment id, cost, margin or
permission is on it, and an order only one side named is not shown to the other.

Each tenant keeps its half of the agreement in its own records. A look needs both halves
to stand at that moment, so no order is copied and either side ends it alone.
The other side's name is read from its own half too, so erasing it there removes it here. It also
closes when its date passes, when one side loses the feature or its right to read its
records, or when its half is deleted. There is no search across tenants. Ending it
does not take back what the other side already saw. The notification center tells each
side when the other answered, confirmed or ended, and a week before the date passes.

## Limits

- A rule change is found by comparing stored versions. A change made and undone between two reports is not seen.
- The comparison of methods reads what happened from the same ledger. It shows what a quick check misses. It does not prove the ledger right.

- Spending rules are compared after the fact. Limit periods are counted from the
  start of the permission, and the provider may use another clock.
- A move shows figures from both sides. It does not show that the move caused a change.
- No record says whether a listed service answered, so that registry step has no count.
- The only view across tenants is a shared order. A group joins organizations inside one tenant.
- A shared order shows what each side recorded. A difference does not say who is right.
- Only aggregates from tenants with a live `aggregate_research` right enter a study.
- The result describes the declared period. It does not predict solvency.
- Independence is declared by a source. One person behind many payers, or sponsor
  money reported only as a sale, is counted as earned until a record says otherwise.
- A bill nobody reported cannot be seen. A period reads `covered` only when a
  source states that its costs are complete.

`python -m intelligence.work_evidence.economics.study controls` runs these cases
from `services/api` and names the ones that are known limits. `... study answer PROTOCOL.json RECORDS.json SUBJECT`
prints every method's answer from records known at the cutoff.

## Open decisions (owner)

| Question | Why it waits |
|---|---|
| Let customers use shared orders | The feature is built and off in production. It needs a privacy and legal review first |

## Background papers

Preprints that informed the plan. None is a standard, and no rule here depends on one.

- [Rischan Mafrur et al. — From Agent Identity to Agent Economy: Measuring the Operational Readiness of ERC-8004 AI Agents](https://arxiv.org/abs/2606.12128): Registration and operation diverge. Ethereum sample.
- [T. J. Barton et al. — Operating-Layer Controls for Onchain Language-Model Agents Under Real Capital](https://arxiv.org/abs/2604.26091): 21-day deployment with user funding and bounded trade policies.
- [Saad Alqithami — Autonomous Agents on Blockchains: Standards, Execution Models, and Trust Boundaries](https://arxiv.org/abs/2601.04583): Survey of integration patterns and trust boundaries.
- [Jay Yu et al. — Paper Agents, Paper Gains: An Empirical Analysis of DeFi Investment Agents](https://arxiv.org/abs/2605.29174): Reported agent branding and proof of autonomy diverge in a selected sample.
- [Tobin South et al. — Authenticated Delegation and Authorized AI Agents](https://arxiv.org/abs/2501.09674): Delegation and accountability via agent credentials.
- [Vladimir Stantchev — Hardening x402: PII-Safe Agentic Payments via Pre-Execution Metadata Filtering](https://arxiv.org/abs/2604.11430): Synthetic evaluation of metadata filtering for x402.
- [Ankit Srivastava et al. — Agentic Commerce Bench: Measuring Fraud Detection for Agents That Spend Money](https://arxiv.org/abs/2609.35886): Benchmark for merchant pricing and fraud detection.
- [Mehul Goenka et al. — TessPay: Verify-then-Pay Infrastructure for Trusted Agentic Commerce](https://arxiv.org/abs/2602.00213): Verify-then-pay architecture and escrow.
- [Xihan Xiong et al. — Can Trustless Agents Be Trusted? An Empirical Study of the ERC-8004 Decentralized AI Agent Ecosystem](https://arxiv.org/abs/2606.26028): Three-chain snapshot through May 13, 2026. Appendix C covers attribution limits.
- [Yulin Liu — A dataset of early blockchain-registered AI agents on Ethereum](https://arxiv.org/abs/2604.22652): Dataset description covering 10,000 Ethereum registrations.
- [Keisuke Suzuki — Internalising the Identity Primitive: Cryptographic Individuality for an Autonomous Agent on a Public Blockchain](https://arxiv.org/abs/2608.02986): Devnet experiment in runtime continuity and identity.
- [Jay Yu et al. — PASS: A Provenanced Access Subaccount System for Blockchain Wallets](https://arxiv.org/abs/2604.22602): Prototype of subaccounts with deposit provenance.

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
