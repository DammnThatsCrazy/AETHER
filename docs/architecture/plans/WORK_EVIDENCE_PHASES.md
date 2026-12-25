---
title: WO-17 — Work Evidence (the agent labor market)
slug: plans/work-evidence-phases
section: architecture
visibility: I
audience: [architect, dev-senior, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# WO-17 — Work Evidence (the agent labor market)

Companies now pay AI agents to do work that people used to do, and some will
hire those agents through outside marketplaces. WO-17 makes Aether the
**evidence and accountability record for that work**. For each piece of agent
work it shows:

- who authorized it;
- which agent did it;
- what it cost;
- how the result was checked and who accepted it;
- what business outcome followed.

Each of these is kept and graded on its own evidence.

Aether does not run, approve or pay for the work. Under
[ADR-012](../decisions/ADR-012-observation-only-everywhere.md):

- the tenant's systems and the marketplace execute, approve and pay;
- Aether observes what happened and verifies independent evidence;
- Aether judges, after the fact, whether the work stayed inside the grant
  recorded elsewhere.

[ADR-014](../decisions/ADR-014-work-evidence.md) pins these roles for work
cases.

The first workflow is **commerce payment exceptions**. A tenant's agent
investigates a Shopify order and Stripe payment that do not agree, and a person
on the tenant's team resolves the case in their own tools. The workflow
extends the WO-13 certified Shopify/Stripe chain into a commercial test: did
the evidence save the operator time at the same accuracy?

**AgenC** comes second. It is a source for the same evidence model, showing
work hired from a marketplace and settled on Solana.

## Decisions (2026-12-17)

| # | Decision |
|---|---|
| 1 | All three exception classes, one evidence model: `amount_mismatch`, `missing_reference` (an order without a payment, or a payment without an order), `duplicate_charge`. |
| 2 | Reviewer verdicts arrive by **both** paths: (a) ingested from the tenant's case tool as observed events; (b) recorded in Aether by a named tenant user, as a tenant annotation that Aether never acts on. Each verdict carries its source. |
| 3 | Operator handling time comes from **case-tool timestamps**: observed open, assign, first-touch and resolve events. Active minutes are derived from those events and never estimated. A case with no events reads `unknown`. |
| 4 | Surfaces: Agent 360, Execution 360 and Value 360 slots, plus a new **Case Evidence** page showing the packet, missing facts, contradictions, verdicts, cost and the pilot scorecard. |
| 5 | AgenC: a tenant-scoped **read connector** for tasks, indexed settlements and receipts. It keeps freshness and first-party labels. Recorded fixtures run in CI. Live reads sit behind a flag and run only in a demo tenant. |
| 6 | Solana corroboration reuses the x402 `VerificationEngine` through the tenant's or operator's RPC (`resolve_rpc`, with keys in the credential broker). A receipt that has not been verified stays `claimed`. |
| 7 | Narrow interfaces, each a separate module so tenants can enable them one by one: an OpenTelemetry GenAI span mapper, x402 V2 wire fixtures, an A2A Agent Card adapter, ERC-8004 identity references. |
| 8 | Billing: a `work_evidence.enabled` entitlement with a monthly case allowance. A `work_evidence_case` meter counts cases with an evaluated packet, with a dry-run estimate and a per-tenant cap. Stripe test mode only. |
| 9 | Flags: on in staging, off in production. |
| 10 | Exports: a canonical JSON packet with a SHA-256 digest (reproducible on replay); a signed minimal evidence summary, released only when the tenant authorizes disclosure; a CSV case report and scorecard. |
| 11 | Promotion from development to staging is planned here and executed only with approval. No staging runs happen without approval. |

## How it fits what Aether already is

| Need | Existing authority reused |
|---|---|
| Agent, task, person | WO-13 `agent_correlation`: tasks, correlation tokens, account bindings, mappers (`shopify`, `stripe`, `openai_agents`, `aether_mcp` and others), evidence-graded chains, findings and reviews. |
| Agent identity | `agent_marketplace.identity_binding` maps a source-scoped deployment reference to a canonical Agent. Unmatched providers and wallets stay source references. |
| Delegation and grants | Observed grants (ADR-012 "record authority granted elsewhere"), delegation in Agent 360, `actor_attribution`. |
| Payments and settlement | x402 capture, `settlement_observer`, `VerificationEngine` (USDC on Base and Solana), `resolve_rpc`. |
| Outcomes | Outcome Ledger: tenant-visible outcomes with provenance (`caller_asserted` vs verified). |
| Communication | WO-15 A2A relationship class, Communication 360. |
| Billing pattern | WO-16 entitlement, budget ledger, meter, dry-run estimate. |

## Records

A case binds to exact references. A materially changed scope, resource set,
budget or reviewer policy creates a new **revision**. Attempts bind to a
revision, and reviews bind to an attempt and the digest of that attempt's
artifact.

| Record | Fields | Authority |
|---|---|---|
| `WorkCase` | case_id, class, revision, opened_at, sponsor_ref, requester_ref, provider references (order, payment intent, charge, refund), due_at, rubric_version, cost_cap and currency | Tenant (opened in Aether or observed from the case tool) |
| `ObservedGrant` | grantor, grantee agent, action, resources, audience, parent grant, policy_version, expires_at, revoked_at, checked_at, decision_id, state | Tenant identity and access systems (observed) |
| `WorkAttempt` | case_id and revision, attempt_id, executor agent, deployment and version, started_at, finished_at, idempotency_key, artifact_digest, trace_id, correlation task ref | Trusted executor or connector, ingested through canonical ingestion |
| `EvaluatorResult` | attempt_id, artifact_digest, rubric_version, checks (references, arithmetic, currency, provenance), verdict `pass`, `fail` or `insufficient` | Aether (deterministic, reproducible) |
| `ReviewVerdict` | attempt_id, artifact_digest, reviewer, rubric_version, verdict `accepted`, `returned` or `escalated`, reasons, refs, source `case_tool` or `aether_annotation` | Tenant reviewer |
| `CostRecord` | estimated, incurred and settled amounts, asset or mint and scale, provider or network, tx reference, verification state, at | Commerce authorities |
| `CaseOutcome` | disposition, accepted_result, active operator minutes, measurement window, correction lineage | Tenant case tool (observed) |

Each of these stays visible on its own. Some combinations the model must allow:

- A finalized payment can sit alongside a disputed result.
- A completed attempt can have no payment.
- A replay reproduces the historical decisions and dispatches nothing.

## Evidence packet

`build_packet(case)` links the order, payment, refund and settlement records,
using only exact identifiers from the owning sources. For each class it returns:

- reason codes, for example `amount_differs`, `currency_differs`,
  `no_payment_for_order`, `no_order_for_payment`, `two_charges_one_order`,
  `refund_links_charge`;
- a source reference for every fact;
- `missing` facts;
- `contradictions` (two sources disagree);
- a SHA-256 digest of the canonical packet.

The packet does not decide ambiguous matches. A candidate match without an
exact identifier is listed as a candidate and escalated to the reviewer.

## Scorecard (pilot success gates)

Computed per tenant over a window, with denominators shown:

- eligible cases, attempted, accepted, returned, escalated, reopened, timeouts;
- median active operator minutes against the manual baseline cohort (imported
  historical cases);
- required-evidence coverage, against a target of 95% or more;
- out-of-scope or cross-tenant actions, against a target of 0. These are
  observed actions outside the recorded grant.
- cost per accepted case: model, tool, retry and reviewer cost across all
  attempted cases, divided by accepted cases;
- uncertainty: a Wilson interval on accuracy against the human-adjudicated
  sample.

A cohort below the minimum sample reads `insufficient_evidence`.

## AgenC

The read connector covers the task, settlement and receipt endpoints. For each
task it keeps:

- `source_ref`, freshness and the first-party or operator label;
- task creator, worker agent, signing wallet and payout wallet, as distinct
  roles.

Values are normalized only when the asset or mint and its scale are recognized
(USDC on Solana). Receipts are corroborated through the `VerificationEngine`.
The demo tenant must show three cases: a matched receipt, a missing receipt,
and a paid task with an unknown business outcome. Duplicate events are
deduplicated by a durable key, and records with no signature are labelled
`degraded`.

## Interfaces

| Module | What it does |
|---|---|
| `interfaces/otel_genai.py` | Maps OTLP/JSON GenAI spans: `invoke_agent` → the attempt, `execute_tool` → actions (resource from `aether.resource` when stamped), token usage → a `provider_reported` model cost. Only allowlisted `gen_ai.*` / `aether.*` attributes are kept; prompt, response, instruction and tool-argument content is dropped and counted unless the tenant opts in. |
| `interfaces/x402_v2.py` | Parses V2 `PAYMENT-REQUIRED`, `PAYMENT-SIGNATURE` and `PAYMENT-RESPONSE` (base64 JSON; the chosen `accepted` requirement wins) and the legacy `X-PAYMENT` headers into a payment observation and a settlement cost: `claimed` without a response, `provider_reported` on success, `failed` otherwise. Signatures are never returned. Observation only. |
| `interfaces/a2a.py` | An Agent Card is a `declared` identity claim (`observed` only when the caller verified its signature); a task becomes attempt fields with `a2a:task` / `a2a:context` transport references and digested artifacts (parts only on opt-in). Graph semantics use Aether's A2A relationship class. |
| `interfaces/erc8004.py` | A registration is an external identity reference (`erc8004:eip155:<chain>:<registry>:<agentId>`); feedback is a source-qualified signal (count, clients, mean as reported, `aether_score: null`); validations stay validator claims. |

All four are map-only: `POST /v1/work-evidence/interfaces/{interface}/map`
returns work-evidence-shaped records and stores nothing, so a tenant decides
what to post to the write routes or keep in its own graph.

## Status (2026-12-17)

Phases 1–6 are built on `development-next`: contracts, cases and evidence, the
Case Evidence page, Agent 360 and Execution 360 views (`interactions.workEvidence`,
gated by a `work_evidence` read authorization with `analytics` parity) with
their Agent 360 panel and run section, the seeded journey, AgenC with Solana
corroboration, and the four interface adapters. Value 360 has no native
provider to attach to yet; its work-evidence slot (cost per accepted case)
follows when that provider lands.

Phase 7 review (2026-12-18) fixed: AgenC chain checks now match the reported
transfer authority and destination token account (never the creator or payout
wallet); Agent 360 joins attempts on the source agent id and its bound
canonical id; the scorecard and CSV read reviewer verdicts live, with case-tool
verdicts ranked above annotations and annotations stamped server-side; a
malformed AgenC amount is one invalid task; attempt replays cannot change their
grant, agent, revision or drop actions; replays keep erased people erased;
actions with no grant count against the scope gate; the 360 view keeps the
newest 200 attempts; case `provider_refs` kinds are limited to `order`,
`payment` and `refund`. Phase 8 waits for approval.

## Phases

1. **Contracts:** shared vocabulary JSON, records, ADR-014, flags, entitlement and meter.
2. **Cases and evidence:** case store, packet builder for the three classes,
   evaluator, verdicts by both paths, timing from case-tool events, outcomes.
3. **Surfaces:** Case Evidence page, Agent, Execution and Value 360 slots, the
   three exports, scorecard.
4. **Seeded journey:** extend the WO-13 Shopify/Stripe chain with one case of
   each class. Run it through public routes, with the agent observed doing the
   investigation, a reviewer verdict and a handling time.
5. **AgenC and Solana:** connector, fixtures, corroboration, demo tenant.
6. **Interfaces:** OTel, x402 V2, A2A cards, ERC-8004.
7. **Review and fixes:** code review of the whole stack, bug-fix round,
   docs, disposition. The PR review added seven fixes: a material case change
   drops the stale evaluation; a failed usage delivery is resent on retry;
   artifact fields the evaluator reads are shape-checked at intake; attempt
   replays are compare-and-swap; the payment's currency is checked when the
   order is missing; a settlement replaces only the item it names; an OTel
   batch spanning traces or agents is refused; each attempt's provenance
   comes from its own task's chain; usage delivery is claimed atomically; a
   revision is metered once across months; acceptance counts current-revision
   attempts only; verdicts order by instant; grant recording is atomic.
8. **Staging (with approval):** promotion plan from development to staging,
   then the WO-12 staging pass with one live payment exception.

9. **Agent economics (2026-12-24):** whether agents earn what they spend, from
   the same evidence grades. The scope, decisions and open items are in the
   [delivery program](AGENT_ECONOMICS_PROGRAM.md).

## Acceptance

- The seeded journey proves, for each class: grant observed, attempt observed,
  exact provider records linked, evaluator verdict, reviewer verdict, handling
  minutes and cost, each with its own evidence grade.
- Tests cover tenant isolation, duplicate evidence, out-of-order evidence,
  expired and revoked grants, partial receipts, cross-tenant join attempts,
  replay and overrides.
- An AgenC demo fixture shows a matched receipt, a missing receipt and an
  unknown outcome.
- Packet digests are reproducible on replay.
- The verification disposition passes, and `ci / verdict` is green.
