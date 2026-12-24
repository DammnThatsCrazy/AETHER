---
title: Measuring economic activity across agent teams
slug: plans/agent-economics
section: architecture
visibility: I
audience: [architect, dev-senior, ops, security]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Agent economics: the measurement rules

This is the engineering plan behind the [delivery program](AGENT_ECONOMICS_PROGRAM.md).
It asks three things per job and per period. Who was allowed to do the work?
Which customers paid for an accepted result? After refunds, paid helpers and
every bill, do independent customers cover the cost?

Having a wallet and paying your own way are separate questions. A profitable
task can still stop when a spending grant expires, a hosted key is withdrawn or
prepaid credit runs out. Aether publishes no solvency ranking and never infers
the person behind an address.

## Local experiment

Run at the repository root in the project's Python environment.

```sh
AETHER_ENV=local PYTHONPATH="$PWD/services/api:$PWD" python -m intelligence.work_evidence.economy_demo
AETHER_ENV=local PYTHONPATH="$PWD/services/api:$PWD" python -m pytest -n 0 -q services/api/tests/unit/test_work_evidence_economy.py
```

The [fixture builder](../../../services/api/intelligence/work_evidence/economy_demo.py) feeds the [projection](../../../services/api/intelligence/work_evidence/economy.py). It imports the existing CostRecord contract, uses exact USD cents and returns scenario results only. The experiment itself stores nothing and has no endpoint. It cannot authenticate evidence. Tenant and relationship inputs are assertions in a synthetic cut. A tenant parameter checks consistency only. No private records, live agents or real funds are involved.

* Atlas has two jobs. North's desk uses a Base treasury and an Arbitrum reserve. South's research role uses the same Base account under another mandate. Lee, a human, works in both organizations. The two organizations are in one authorized hypothetical reporting group. No wallets or balances are pooled by matching addresses.
* In each baseline 30-day window, customers pay $120 and $20. Atlas hires Iris for $40. Iris hires Lee for $10. Iris has $20 hosting cost and $10 left after the review fee. Its business depends on Atlas. The group eliminates both contracts, retaining $40 model use, $20 hosting, $10 tools and $10 human costs. A $250 treasury movement, $40 prepaid top-up and an initial $200 seed add zero earned income.
* North's desk has $100 of expense authority, $80 incurred and $10 reserved, leaving $10 of budget. That figure says nothing about spendable cash. Multi-role totals deliberately omit transferable budget headroom.
* Three adjacent 30-day windows start at the stated UTC instant. The rule is experimental. Coverage requires known receipts, known costs, positive costs and independent net receipts at least as large as incurred expenses in every window. A missing bill, uncertain payer or missing history prevents a positive conclusion. Any incomplete period yields unknown for the whole cut. Report partial sums as provisional.
* Service margin includes net related sales and explicit outside-scope supplier receipts. Independent margin excludes both and subtracts incurred expenses including hires outside the selected scope. Internal hires cancel on consolidation. A hire is one matched service line in this experiment. Third-party subcontract work outside the modeled team needs independent payer evidence to count as a sale. Refunds reduce receipts in their posting window and must reference an earlier sale within the cut. Payer stress removes the largest positive net source for the window at unchanged costs. No implied exchange rate, tax, accrual profit or cash forecast.
* Identical operation replay is idempotent. Conflicting IDs, duplicate source lines, wrong bindings, excess refunds and mixed units fail closed. A directed hiring cycle raises a review flag. Distinct IDs for the same real-world action, hidden common ownership, missing invoices falsely marked complete and cross-cut corrections need independent controls before use with real data.

| Scenario | Final independent receipts | Recorded upkeep | Result over 90 days |
|---|---:|---:|---|
| Baseline | $140 | $80 | Covered in all three windows, dependent on the $120 buyer |
| Sponsor replaces largest buyer | $20 | $80 | $60 gap despite unchanged gross inflows |
| Missing hosting bill | $140 | $60 known | Unknown, apparent $80 surplus is incomplete |
| Reciprocal hiring replaces largest buyer | $20 | $80 | $60 gap, review the cycle |
| Largest buyer leaves in window three | $20 | $80 | $60 gap despite $60 cumulative surplus |
| $100 refund in window three | $40 | $80 | $40 gap |
| Largest buyer's independence unknown | $20 established in scenario | $80 | Unknown |

## How the evidence should work in Aether

1. Keep [agent identity](../../../services/api/repositories/repos.py) and [economic views](../../../services/api/actions/agent/economic.py) intact. Add evidence scoped to tenant, principal, deployment, organization, mandate and validity period. Separate roles of beneficial owner, signer, authorized spender, fee sponsor and payout beneficiary. Support many-to-many edges with observed time, effective time, proof source, confidence, expiry, withdrawal and supersession. A new signing address, a rotated session, a shared multisig, a common funder or the same address on another chain never silently merges profiles. Preserve unassigned activity.
2. Join [correlation](../../../services/api/actions/agent_correlation/bindings.py), [lineage](../../../services/api/actions/agent_lineage/engine.py), [marketplace identity](../../../services/api/actions/agent_marketplace/identity_binding.py) and Work Evidence through exact grant, task, attempt and order references. Model the actor that commissioned a task separately from the actor that executed it. Delegating execution, allocating an allowance, paying a contractor and controlling a subsidiary have different consequences. Preserve every depth, including parent caps, expiry and disputes. Do not treat a child grant as a second funded balance.
3. Use [operation links](../../../services/api/value/economic/operation_linkage.py), [adjustments](../../../services/api/value/economic/refund_adjustments.py) and [AI costs](../../../services/api/value/economic/ai_costs.py). Connect an accepted outcome to a separately reconciled payment. Keep promised, billed, collected, returned and usable funds separate. Capture cloud, token, tool, retry, reviewer, gas, bridge, marketplace and maintenance costs including operator-paid infrastructure. Track whoever foots the bill. Reconcile prepaid inventory, consumption and unused credits. Use source-native units per network and asset or audited reporting rates at the event time. Quarantine unsupported valuations.
4. Maintain separate operational and cash views. For cash, reconcile opening plus settled inflows less outflows to closing by asset and account. Subtract locked funds, reserves and due obligations once. Project days to depletion by spendable asset and service credit pool under observed burn, loss of largest payer, sponsor withdrawal and higher compute prices. Report unbounded or unknown explicitly when burn is nonpositive or missing. A balanced budget cannot establish liquidity. Require uninterrupted paid operation, replenishment from attributable earnings, no unobserved household or sponsor bills and no top-up dependence before discussing independent operation.
5. Across organizations, require a shared purpose and authorized scope for every participant. Prefer a scoped order reference and each party's own leg. Cross-tenant views require explicit bilateral rights and revocable disclosure, with no global address lookup. Roles at unrelated customers stay separate. Public chain evidence is insufficient for identity or revenue recognition. Only consented aggregates may enter Olympus research.

## What LayerZero and Dune add

[LayerZero V2](https://github.com/LayerZero-Labs/LayerZero-v2/blob/9c741e7f9790639537b1710a203bcdfd73b0b9ac/packages/layerzero-v2/evm/protocol/contracts/interfaces/ILayerZeroEndpointV2.sol) encodes the sent packet. Verification and delivery events carry origin and receiver fields. Aether's [adapter](../../../services/api/graph/interop/providers/layerzero_v2.py) derives the destination correlation key from the origin tuple, local endpoint ID and receiver. Verify the approved endpoint, network mapping, block hash, log index, confirmations and reorg state before relying on either leg. A delivered message can carry arbitrary data.

[Dune's send model](https://github.com/duneanalytics/spellbook/blob/5adf11e32151bfc1f16c7395b0d8bd1f94ec65dc/dbt_subprojects/daily_spellbook/models/layerzero/layerzero_send.sql) selects chain, transaction, block, trace and endpoint details. It includes a hide hook and lacks a V2 GUID. Recheck availability, version and supported contracts with the provider before use. No partnership or live dataset access is assumed. Use the existing [Dune feeder](../../../services/api/connectors/dune_feeder/scheduler.py) with governed Bronze ingestion and explicit promotion. A second reading of one chain event supplies another index, not independent economic evidence.

The [offline comparator](../../../services/api/intelligence/work_evidence/economy_sources.py) uses synthetic DuneQueryResult rows and decoded V2 sent logs for Base, Ethereum and Arbitrum. Equal source network, transaction hash and block height produce a candidate. Multiple logs remain ambiguous. Neither result changes a dollar amount. Keep the [x402 NEAR Intents route](AGENT_WALLET_EVIDENCE.md) separate. Its deposit and recipient can differ. Only the existing settlement authority can emit terminal commerce facts. No generic cross-protocol join by time or amount.

## Work orders

EC-01 to EC-15 and their status are in the [delivery program](AGENT_ECONOMICS_PROGRAM.md#where-each-work-order-lands).

| ID | Acceptance evidence |
|---|---|
| EC-01 | Running API and worker digests, migration head and cleanup state are reproduced, or the exact blocker is recorded. |
| EC-02 | Isolation and withdrawal tests include exports and derived views. |
| EC-03 | Shared wallets, rotation, expired grants, human and agent roles, undeployed accounts and unknown control stay distinct. |
| EC-04 | Two levels of subcontracting, duplicate delivery, expired delegation, failed work and cycles replay correctly. |
| EC-05 | Refunded, denied and internally recycled value never raises independent receipts. |
| EC-06 | Query version, execution and endpoint are pinned. Multi-packet transactions, provider lag, reorgs, partial routes, replays and missing deliveries are tested. |
| EC-07 | One charge per consumed unit. A missing or unsupported cost suppresses the conclusion. |
| EC-08 | Nested grants, frozen assets, cross-window refunds, sponsor loss, exhausted credits and zero burn. No shared headroom. |
| EC-09 | No duplicate net income across transport legs or internal contracts. A second calculation reproduces every amount and gap. |
| EC-10 | Upgrade and rollback on a disposable database. Reordered events and late withdrawals never bring evidence back. |
| EC-11 | A reviewer can explain a dollar, an expiry and a dispute. A denied tenant sees no row and no total. |
| EC-12 | Cohorts, denominators, intervals, false positives, abstentions and documented bias are published together. |
| EC-13 | Real digests and flags are recorded. No unauthorized join, duplicate amount or unsupported settlement claim on controls. |
| EC-14 | Disablement, deletion, replay and direct-payment parity are verified before any wider use. |
| EC-15 | Review time, discrepancies, adoption and cost are compared after each cohort. |

## Research method

Freeze the first 90 days and predict the next 30. Include failed and inactive
teams. Split by operator and by time, so sibling wallets cannot leak. Compare
against simple balance and inflow baselines at equal precision. Track false
actor merges, reconciled value share, unknown-cost share, task linkage, lag,
overstatement and review time. Include negative controls for self-pay, related
buyers, sybil wallets, off-chain bills, hidden subsidies and replacement keys.
Publish no sensitive row and no cross-tenant score.

On a material wrong link, a rights failure, a duplicate or an unexplained
settlement, follow the [stop and recover steps](AGENT_WALLET_EVIDENCE.md#promotion-and-rollback).
