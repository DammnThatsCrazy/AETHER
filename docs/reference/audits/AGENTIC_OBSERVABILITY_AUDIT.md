---
title: Agentic Observability Audit
slug: audits/agentic-observability-audit
section: architecture
visibility: I
audience: [dev-senior, architect]
status: experimental
since_version: 0.1.0
source_files: [services/api/value/x402/, services/api/actions/agent/, services/api/actions/delegation/engine.py, services/api/actions/agentic_observability/, services/api/actions/agent_marketplace/, services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py, services/api/alembic/versions/20261011_agent_delegated_to_namespace.py, services/api/alembic/versions/20261022_execution_approval_decisions.py, services/api/alembic/versions/20261022_risk_poisoning_evidence.py, services/api/alembic/versions/20261023_commerce_intent_authority.py, services/api/alembic/versions/20261023_support_callback_authority.py, services/api/value/commerce/, services/api/value/economic/economic360_contracts.py, services/api/value/economic/operation_linkage.py, services/api/value/economic/journey_operation_evidence.py, services/api/value/economic/economic360_provider.py, services/api/value/economic/ai_aggregation.py, services/api/journeys/communication360/, services/api/journeys/support360/, services/api/intelligence/workflow/workflow360_provider.py, services/api/identity/account360_provider.py, services/api/shared/intelligence_projections/frame_runtime.py, services/api/repositories/repos.py, services/api/intelligence/fraud_networks/risk360_projection.py, services/api/connectors/integrations/providers/payment_rails/models.py, services/api/connectors/integrations/providers/payment_rails/service.py, services/api/connectors/integrations/providers/payment_rails/stripe_onramp.py, services/api/identity/profile/agent.py, services/api/intelligence/risk360/, services/api/ingestion/ingestion/lifecycle_worker.py, services/api/ingestion/silver/projectors/agent_execution_projector.py, services/api/ingestion/silver/projectors/silver_graph_projector.py, services/api/shared/store.py, services/api/workers/runtime/specs.py, packages/sdk/server/src/agent-telemetry.ts, packages/shared/events.ts, packages/shared/contracts/event-registry.json, packages/shared/contracts/intelligence-projection-registry.json, packages/shared/agentic-observability.ts]
reviewed_source_commits:
  - {'commit': '0791c025', 'reason': 'Reviewed the chargeback signal observed_at change: the buyer and product chargeback RiskSignals take the reported adjustment time when present. The chargeback paragraph now notes its use as correlated Social360 contagion evidence.'}
  - {'commit': 'd1173be9', 'reason': 'Reviewed the hard-bounce replay fix: the ingestion worker feeds the Risk360 recipient producer only the canonical silver_comms_facts rows the Silver writer stored or found already stored, so a replayed bounce cites the original fact and a failed write is never assessed. Agentic observability statements are unchanged.'}
  - commit: "d1173be9"
    reason: "Reviewed the slot cap lift: exact, complete Location360 related joins, Support360 participants and conversation history, Commerce360 product risk and directly evidenced Account360 risk now read available with their limit kept as a disclosed limitation; truncated, incomplete or invalid reads stay degraded. The chargeback product risk statement was updated."
  - commit: "fa28339e9"
    reason: "Reviewed fa28339e9 and 9b7d55daa: malformed or padded Agent360 authority identifiers and Workflow360 action join identifiers fail closed; exact Tool evidence is required. Updated the current-state notes below."
  - commit: "9b7d55daa"
    reason: "Reviewed the follow-up exact persisted Tool identity validation and Workflow360 incomplete action-read coverage behavior; partial observations do not establish effects."
  - {'commit': 'b8530123', 'reason': 'Reviewed atomic objective idempotency claims in services/api/actions/agent/runtime_repository.py. Retry and changed-content conflict semantics are unchanged; simultaneous first submissions now create one objective. No change to this document is needed.'}
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - {'commit': '01beec62', 'reason': 'Reviewed 01beec62: Outcome360 accepts entity subjects matching only same-id human (user) outcome rows, and Profile360 value_summary / economic_value_context bind it for entity subjects; this document needs no other change.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Agentic observability statements are unchanged; this document needs no other change.'}
  - {'commit': 'e2e4f6e2', 'reason': 'Reviewed (on top of e2e4f6e2) reported-chargeback payment risk producer for Value360 financial_risk'}
  - {'commit': '90ee04bf', 'reason': 'Reviewed Codex fixes on 90ee04bf: chargeback buyer from the matched purchase, persisted adjustment on replay, conditional decision-id reservation, silver_journey_step_facts storage policy'}
  - {'commit': '3999e7b2', 'reason': 'Support case escalation/reopen Risk360 producer documented under Support360 risk.'}
  - {'commit': '77bd50fc', 'reason': 'Disputed-product payment risk producer documented after the support escalation producer.'}
  - commit: "4aaaeb25"
    reason: "Reviewed the Communications360 hard-bounce Risk360 producer and documented it beside the other provider risk producers."
  - commit: "2db88c7cc"
    reason: "Reviewed 2db88c7cc (Workstream B origin coverage): repositories/repos.py only gains the additive BaseRepository.find_page_desc newest-first keyset read (JSONB-mode tables; explicit-column tables raise NotImplementedError); no repository this doc describes changed behavior, so no body change was required."
source_hashes:
  "packages/sdk/server/src/agent-telemetry.ts": "sha256:0ef49ed28637dd653cd6b8d65d9b5ce9061eadfe70bf1b92efa2b8d98a649f66"
  "packages/shared/agentic-observability.ts": "sha256:8ef735125352c0f8c7c1569746e2abd50bc6d8a76dca02f427cfd97de2ed0e61"
  "packages/shared/contracts/event-registry.json": "sha256:9fa841db8d56027d14890aed133fc65f42368a9819845fc7550cb89c9a4cf3c1"
  "packages/shared/contracts/intelligence-projection-registry.json": "sha256:08b965375acaa58c7ec72b606322cf9fe488a65040b13636a57b231546ba7e97"
  "packages/shared/events.ts": "sha256:6ba388acbb0a41bd135bce874e2b5692b55b15096e4561bfaf94b0c80dc670ec"
  "services/api/actions/agent/": "sha256:fbeb3bd654531673fe4209b4bda7890646467be0ce94fbaa46fb61eeea126d28"
  "services/api/actions/agent_marketplace/": "sha256:121751810ccdb46101f4e4c9f0abc48ba44b3a2f8b3ce9eed13e022aabe0cbf2"
  "services/api/actions/agentic_observability/": "sha256:28b0cc8385abc09b47e6532b587a990e387be3c1dfd669b8965fad9a7eb2a295"
  "services/api/actions/delegation/engine.py": "sha256:5b4face159fb5bd3f9d3e8be5a793d1a8f2f363316cf092b6e5a1593ecc59798"
  "services/api/alembic/versions/20261011_agent_delegated_to_namespace.py": "sha256:446edfe924829cc75d627af169fb12c975f11f2ab13cf17b735ff14a8fed1c10"
  "services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py": "sha256:ab8553556c2c9d6e0e46fe55899132946dcfef9c432b8aed72d394da8e5a3269"
  "services/api/alembic/versions/20261022_execution_approval_decisions.py": "sha256:6f3c2ff0235a78fd144f0b26bb76a36556c23a1bc5a8285e58588608e9fa7fb6"
  "services/api/alembic/versions/20261022_risk_poisoning_evidence.py": "sha256:6ec173f0cf27ea51b0538bf1276e1afc7058e40c882c07bed61de6f44a84bc72"
  "services/api/alembic/versions/20261023_commerce_intent_authority.py": "sha256:81dbf80e8646034fe5f2b51e616ee71c4c758b6a4380b3ee44ff5ce114156e38"
  "services/api/alembic/versions/20261023_support_callback_authority.py": "sha256:33278fd0ba6103d8a3f37c87db66c8209d953555669d72647047674425a1bede"
  "services/api/connectors/integrations/providers/payment_rails/models.py": "sha256:f2d1ff390c71a12585f368c9c8f4790086c299743bf17c2394960a1636e3898a"
  "services/api/connectors/integrations/providers/payment_rails/service.py": "sha256:caae48102a9cf1c53153d04de6107cd233abd5e775dc170f6dc65f8b86b215a3"
  "services/api/connectors/integrations/providers/payment_rails/stripe_onramp.py": "sha256:6af9d03e0ea4d75f956855e0b8c779949a9f301ada8e67270be9139b6bf1fc44"
  "services/api/identity/account360_provider.py": "sha256:1a5b6b82b092fff513b9d9cf1edb9dddbc147b9e93d1cc9f21bb599e414d9812"
  "services/api/identity/profile/agent.py": "sha256:28e8fce8fb1971ee3bf1c0c4869f3013eebe833a33def2f7a09e3b724fc2e5a7"
  "services/api/ingestion/ingestion/lifecycle_worker.py": "sha256:1379b9641e1102039be7dd4e6b380c01ec6892e16333d9c19d4c531370a489a3"
  "services/api/ingestion/silver/projectors/agent_execution_projector.py": "sha256:b4fe68a9c8ea2faa3e4e2c6ad4b3f2e865d0b15dfe2563efd565bdea86fa06ba"
  "services/api/ingestion/silver/projectors/silver_graph_projector.py": "sha256:19298353ed250633350fb16bfed920d930465fb6c837ccdf1cd6f171b2e774e3"
  "services/api/intelligence/fraud_networks/risk360_projection.py": "sha256:4ad7ac91c78b7f66f66e9abd986a723453a721e4868584fa1e349723d6cd306c"
  "services/api/intelligence/risk360/": "sha256:596e35d9a7cdbb9187c137de1f99c4acde4f95aa4a5484ecb704c2a71e2b9d00"
  "services/api/intelligence/workflow/workflow360_provider.py": "sha256:b0f6b3d0c5db8795d6016c4d106af0598699fad8cf8d9ca00e3951756d07fd14"
  "services/api/journeys/communication360/": "sha256:aac144728597e83dd356db6e14ea51b16d6f380aad2722c5dc9a8666f607b766"
  "services/api/journeys/support360/": "sha256:9d1540ed346857dc38d1c505b782f047c1e294eb7540fc9dc770b815fb0f6634"
  "services/api/repositories/repos.py": "sha256:f8487c964200d563bfd258b17742d2f91e1ff779c8db05f8bdcdb558fa7a3ea6"
  "services/api/shared/intelligence_projections/frame_runtime.py": "sha256:e46523b7ab969c57c253905bf5dae7a9d2fe1fb2045ded78f874b63021d6da92"
  "services/api/shared/store.py": "sha256:f35311e40b7ab2c4a8ea90b0e26dd3bd2e4aefc855a0bd7b5efae1a9a6af9f94"
  "services/api/value/commerce/": "sha256:69f2e8d8709e7877d1bab9c06a32933dc1daa3782860e695379618a22fcb19c1"
  "services/api/value/economic/ai_aggregation.py": "sha256:1c9a65985225dc3c25bb5f628610390cde15271dc320c0af6e0a2bbedd98c82f"
  "services/api/value/economic/economic360_contracts.py": "sha256:8a3053f8e23ed369850714d8e77525135dd8f4b2085ead3c89273f741923f4f5"
  "services/api/value/economic/economic360_provider.py": "sha256:e78f5f338bc15084ea11dbaa2b012df10964d9f7fec289cc62dc1eb82a4cb718"
  "services/api/value/economic/journey_operation_evidence.py": "sha256:ffe34b87313cfb50b98b9356f786830a96e741e99d8db957add309f80f53b0ab"
  "services/api/value/economic/operation_linkage.py": "sha256:0f663fa20e86fdeaf99d9f27afebdb603423887458b5bbdd0c3450baecd5b9d4"
  "services/api/value/x402/": "sha256:dfbddb49f02147e1b3a7da0a4a5199fa3e0ef1f32099bbbf2fc1c992aef3af1e"
  "services/api/workers/runtime/specs.py": "sha256:837912206d8908ba1289953500db0d01f21baf03d5e7338655cd4ac36eab7729"
---

# Agentic Observability Audit

> **Dated audit; partly superseded by [ADR-012](../../architecture/decisions/ADR-012-observation-only-everywhere.md).**
> Since this audit, Aether retired every path that acted: the agent execute
> route and its status callback, server-side MCP tool invocation, the backend
> agent lifecycle consumer and mapper, and the x402 commerce control plane.
> Rows below that describe those paths are historical.


> AETHER may observe economic, protocol, trading, communication, and agentic activity.
> AETHER must not execute, originate, sign, custody, settle, or facilitate those actions
> unless a future explicit product scope, legal review, compliance review, and feature flag
> enable it. For now, all `execution_by_aether` fields must be `false`.

## Current-state addendum (2026-10-15)

PR #771 closes the external-agent execution-lineage and graph-recovery gaps
within its defined scope. The SDK contract, backend validation, Silver
projector, and graph projector now carry source-asserted deployment/run,
task/action, trigger, tool, policy, delegation, and outcome references. Agent
360 presents run evidence with source and coverage labels; it does not claim
hidden reasoning or independently verify source assertions. Kyber recovery
pages tenant deployment/Silver sources or platform catalog observations
separately from outbox status, checks missing work by deterministic outbox ID,
and writes only through the graph mutation gateway. Scan reports explicitly
identify `best_effort_non_snapshot` consistency and do not certify graph state.

The default-off xAI catalog observer adds minimal public listing metadata as a
separate `platform`-scoped source. It does not fetch bot configuration or join
public listing slugs to canonical Agents. Tenant admins can explicitly bind a
deployment source namespace/reference to a same-tenant canonical Agent; the
binding is separate from automatic identity merge and fails closed when absent
or ambiguous. A source delegation reference resolves to a same-tenant
canonical grant, and when actor/target bindings resolve, backend-owned grant
status, endpoints, effective/revocation window and supported scope are
evaluated at source event time. The result remains separate from execution
occurrence: action/resource/time are source claims, and without a server-owned
receipt occurrence is unverified. Deployment, payment, settlement, and
delegation identifiers plus `delegatedToNamespace` remain source references.
A new bounded read-only graph state check
compares supported tenant links to source evidence and reports partial,
non-snapshot coverage; it neither repairs nor certifies the whole graph.
Associated x.com posts and x.ai news, private bot contents, server-owned
external execution receipts, and comprehensive snapshot-consistent graph
certification remain follow-on work.

For economic outcomes, optional task/outcome payment-intent and settlement-event
references resolve only against exact same-tenant records with server-owned
x402 provenance and a matching deployment registry agent reference. Public SDK
x402 observations remain source claims and cannot replace server-authoritative
payment state. Linked amount, currency and lifecycle state come from the
authoritative record; the correlation does not establish causality, verify the
source action, or prove settlement finality.
The historical gap matrices below retain their original audit date and should
not be read as a current inventory without this addendum and the linked
source-of-truth documents.

## 360 provider addendum (2026-10-23)

The backend mounts `POST /v1/experience360/frames` and
`GET /v1/experience360/catalog` for the exact 19-surface backend contract in
`docs/reference/source-of-truth/AETHER_360_BACKEND_SINGLE_SOURCE_OF_TRUTH.md`.
The supplemental architectural blueprint is supporting context; it does not
expand that backend catalog. All 19 catalog entries now carry source-aligned
contract metadata and required-slot IDs. This source-alignment marker does not
mean that a provider fills every required slot or meets the complete surface
contract. The registry contains 25 technical projections; 9 are marked
`implemented` and 16 `in_flight`, and all 25 register at startup.

Journey360 and Risk360 associated action requests can include the execution's
tenant-scoped, time-checked recorded delegation decision. The execute endpoint
supplies the request tenant to the delegation engine; older decisions without
recorded tenant scope stay unknown. This does not establish current
authorization, dispatch or external effects.
Associated lifecycle requests cannot predate the Journey intent's occurrence or
the Risk decision's observation and effective time, or their recording time.
Separately, Journey360 and Risk360 can read exact associated dispatch lifecycle
records after an explicit actions-domain policy decision. Journey dispatch joins
require the intent to have occurred and been recorded by dispatch time. Risk dispatch joins
require an exact entity recommendation binding and an approved decision observed,
recorded, and effective no later than the dispatch. Dispatch lifecycle reads alone
do not establish connector execution or external effects. A separate credential-bound
Jira read-back now verifies the requested issue key, project, and title, with exact
tenant, subject, dispatch, policy, receipt, provider-site, and payload bindings.
That producer-to-reader path binds the Journey and Risk actions registry references.
Both slots disclose that other providers, complete producer coverage, freshness,
and independent business outcomes are not established (`disclosedLimitations`);
neither is accepted until a seeded scenario proves it.
Dispatch records now carry an `action.dispatch` policy decision created after
the authenticated principal's tenant `dispatch` permission check. Journey360
and Risk360 require that decision to match the dispatch ID, tenant, principal,
selected action, target, elevation/approval context, association, allowed
result, and dispatch time before treating the dispatch chain as complete.
For Risk360, the authorization evaluation must also be no earlier than the
associated risk decision's recorded, observed, and effective times. These
records establish an application permission decision, not event-time authority,
connector execution, or an external effect.
Risk decision-history validation rejects out-of-scope or future-observed or
future-recorded rows and requires the current approved intervention type to match
the associated action. Invalid decision records do not produce a complete empty
dispatch read. Workflow resource evidence rejects oversized inputs, future
evaluations, incomplete identifiers, and conflicting resolved associations; it
deduplicates replayed evidence without asserting a resource operation occurred.
Agent360 and Execution360 also suppress decision claims when that recorded
scope is absent or mismatched.

Agent360 has tenant-scoped identity, delegation and action-scoped authority
evidence, observed capability reach, and execution/telemetry evidence. Its
bounded capability read counts only exact active invoke grants for the resolved
canonical Agent and tenant; missing, malformed, foreign, or truncated rows keep
coverage partial or unknown. The capability profile reports observed reach
and invoke-grant coverage. A complete grant read includes recorded invoke
action and capability or server resource scopes with delegation evidence;
ambiguous dual-target grants are rejected. The bounded `capability.invoke`
policy history records exact Agent, capability, grant reference, result, and
evaluation time. Those evaluations are not linked to observed tool calls and do
not establish current or historical effective authorization; action and
resource authorities remain unbound. Its
`policy_boundary` section now carries historical, action-scoped server
decisions when observed while keeping effective policy unknown; it does not
expose a standing policy snapshot. The section is `available` when the stored
active scopes and the recorded decisions are read completely and exactly and
every decision's delegation reference resolves (a deny made against the run's
reported grant resolves to that stored grant, state
`asserted_record_does_not_cover_request`); otherwise it stays `degraded`. A
denied request is also observed `agentic` risk on the agent itself, so
`risk_summary` has an exact agent assessment. Its `risk_summary` composes canonical
Risk360 evidence under the product frame's risk-summary binding and does not
compute a local risk score. Agent360's shared `state` section no longer lets an incomplete sibling read cap `risk_summary` (an agent with no observed capability installations has an unknown capability profile, which makes the section `partial`). When the section is `partial` and both the actor identity read and Agent360's own canonical Risk360 read are complete, in scope and tenant-exact, the section claims `risk_summary` as `available` through `slotStates`; in every other case it makes no slot claim and the section state decides the slot as before. Risk360's `evidence` section carries `tenantId` like its other sections, so that nested read can pass Agent360's exact-scope check. Agent360 no longer reads raw `obs_agent_risk_signals`
for this slot. Its provider-level nested Risk360 reader requires exact Agent
identity, a current analytics-consent receipt, evidence lineage, and an
explicit `risk_summary` plus `risk360.read` authorization decision. The Agent
provider exposes its exact canonical identity join only for admitted risk output.
A slot-authorized Social360 read may add consent-gated, evidence-linked
risk-context correlations; social coverage and contagion remain unknown. The frame
runtime now forwards a request-scoped server-derived envelope only after the
exact slot was requested and allowed, the binding targets Risk360, and the
projection declares the required capability. The envelope carries the exact
tenant, surface, subject, slot, consumer, target, capability, and policy result.
An independent actor-granted `risk360.read` authority remains unrepresented.
Agent-specific freshness, historical replay, and causal contagion remain
unknown. Its `spawned_agents` slot (decision 2026-11-24, WO-08) reads, through
Relationship360, the agent's direct children in the persisted agent lineage fold
(agents it delegated tasks to inside its own deployment; tenant intake never
reports a spawn as such) beside outgoing `SPAWNED_SUBAGENT` graph edges, each
entry labelled with its basis (`lineage_delegation` or `graph_spawn_edge`) and
backed by its own evidence claim. A `complete` lineage node gives `available`, or
`empty` when it has no children; a partial fold or a cut page is `degraded` with
the reason; with no lineage node, graph edges alone stay degraded (the ledger has
no completeness watermark) and no edge is `unknown`. Account360's `communications` slot now fans out to
current human members joined through exact `MEMBER_OF` evidence, reading each
member's own policy-checked Profile360 messages; it is available only for a
complete roster with every member read. Delivery completeness, the recipient
spine and freshness remain disclosed limitations. Account360 `value` likewise
reads each member's own policy-checked Value360 value summary and sums the USD
totals only for a complete roster of complete rollups.
Value360's `confidence` slot now carries Economic360 model confidence only when
the score and model type/version are present. It remains model-reported and
uncalibrated for realized value or ROI. Exact run/config lineage and durable
authenticated administrator approval bind scoped model-governance provenance.
A separately identified temporal eligibility evaluation rejoins canonical
credit/conversion/touchpoint samples and its manifest. Approval and temporal
eligibility do not establish calibration, causal credit or independent value.

Execution360 `failures` lists `agent_execution_failed` / `agent_execution_aborted`
events by the same rule as the `source_reported_run_failure` claim, so the
failure inventory never contradicts the claim it supports.
Agent360 reads a canonical Agent's observed capability installations under the
runtime reference its single active tenant-admin deployment binding maps to it;
several active bindings, or a runtime reference that is also bound to another
canonical Agent (a forward or reverse binding scan past its cap counts as
such), leave the
capability profile and behavior unknown.
Execution360 derives server-recorded lifecycle elapsed time from valid,
timezone-aware start and end timestamps and carries the lifecycle evidence
into `latency_cost`. A new bounded join also admits canonical AI invocation
facts only when tenant, action ID, and canonical agent ID match an admitted
execution, preserving invocation evidence and reporting cost by currency only
for known selected costs with a known cost basis. This remains invocation
telemetry, not tool latency or business value; unknown or estimated source
semantics stay explicit. It still lacks a general server-owned external effect
receipt, canonical plan-step evidence, complete input/output capture, and
detailed failures. Its approval-chain join covers current x402 decisions only;
other approval authorities and historical run links remain unknown. For
`workflow_run` subjects it admits stored tenant-scoped AgentExecution references
only when each invocation ID matches a current tenant AI fact with the same
run, action, and agent. This does not establish full workflow step coverage,
completion, or a source telemetry crosswalk.
Execution360 actor attribution now records the authenticated initiating user
separately from the acting agent. A principal resolves to a canonical Human
only through an exact tenant-scoped active `USER_ID` alias and active surviving
identity subject, with both identity evidence references. Missing, conflicting,
or unavailable identity reads remain unknown, and the link does not establish
action authorization or delegation authority.
Its `risk_events` slot now joins bounded canonical RiskSignals and RiskAssessment
snapshots to exact execution IDs admitted by tenant server lifecycle records.
These records provide risk context, not proof that the execution caused a
signal or assessment. Producer coverage, assessment history, and freshness
thresholds remain unknown. The agentic risk-signal
compute/store producer described in Bucket 4 is still missing. Agentic
fraud-network detections are separately persisted to Risk360
only after a unique tenant-owned Agent binding is resolved and its valid,
timezone-aware binding timestamp is no later than the detector observation;
missing, conflicting, malformed, or future timestamps cause omission. This
prevents retrospective attribution but does not establish execution causality
or contagion. Its `tool_calls` slot also joins `CALLED_TOOL`
lifecycle edges only to exact tenant execution records with a canonical agent
binding, validates the tenant-owned Tool vertex, and requires timestamp and
edge-idempotency evidence. An observed edge proves only that AETHER recorded a
tool-call lifecycle fact; graph completeness, tool outcome, action authority,
and external effect remain unknown.

Since ADR-012 retired Aether-authored execution records, Execution360 also
claims `execution_summary`, `latency_cost`, `tool_calls` and `failures` from
observed runs in `silver_agent_execution_facts`. Only facts that carry a source
run reference and whose actor resolved through deployment binding and
delegation to the canonical agent are grouped by run, keyed by canonical agent
and source run id (a run id is source-local, so two agents reporting the same
one stay separate runs). A sub-agent of a validated deployment is keyed by
its scoped id (`<registered agent>/<claimed id>`), so its runs are its own and never
merge with the registered agent's. The claims
(`source_reported_run_state`, `source_reported_run_span`,
`source_reported_run_tool_call`, `source_reported_run_failure`) stay `observed`,
say they are source-reported and not verified by an independent receipt, and
never merge with `server_recorded_*` claims. The span is source-reported
start-to-terminal time, not provider or tool latency.
Approval events (authorization requested, granted or denied, escalations and
human overrides) claim `approval_chain` and task or step events claim
`plan_steps`, both as source-reported. A definitive delegation-scope verdict
(`within_scope` or `out_of_scope`) from the tenant's canonical delegation
record claims `authority_check` as `resolved`; indeterminate verdicts are not
claimed. Context-received, information- and memory-retrieved and grounding
events claim `inputs_outputs` as source-reported metadata only; their content
is never exposed. Risk-signal, guardrail and policy-evaluation events claim
`risk_events` as source-reported, never as Risk360 assessments, and spoofed risk
ids never join. The run-state claim also fills Agent360 `execution_history`. A seeded agentic
journey (`tests/unit/experience360/test_seeded_agentic_journey.py`) drives these
paths through public routes with the staging flag set and fails if they stop
presenting.
With `FEATURE_AGENT_COMMUNICATIONS` on, the run's observed agent ↔ agent
messages add one `agent_communication_observed` claim (`observed`, at most 25
evidence refs; with a `timeRange`, only messages inside it) to `inputs_outputs`, and the run's tool-call messages add one to
`tool_calls`. Communication 360 gets the same claim for `message_inventory` and
`evidence_trace`. The claim records only that the messages were observed:
meaning, authority and authorship are not established, and it never merges
with `server_recorded_*` or source-reported run claims. A seeded journey
(`tests/unit/experience360/test_seeded_agent_communication_journey.py`) checks
that the claims' evidence ids equal those of the agent-communication routes,
and that a caller without the `agent_behavior` permission gets a suppressed
communication view, with no evidence, in every frame.
With `FEATURE_WORK_EVIDENCE` on, Agent 360 and Execution 360 attach the
recorded work attempts (WO-17) under `interactions.workEvidence`, joined only
by exact `agent_ref` (the frame's source agent id or its bound canonical id),
`task_ref` or `trace_id`, with reviewer verdicts from the
case tool ranked above Aether annotations. It needs a `work_evidence` read
authorization (the caller's `analytics` permission); otherwise the view is
`suppressed` and nothing is read. It adds no claim: acceptance is what the
tenant's reviewers said, not an Aether assessment.

Agent 360 adds `trading` (WO-18, ADR-015) behind `FEATURE_TRADING_OBSERVABILITY`:
the agent's reported trading decisions, strategies, desk roles and the
platforms they routed through, read from trading observations that brokers,
exchanges and the tenant's own bots report. Aether records these; it never
places orders, signs or moves funds (ADR-012). Revoked or unauthorized sources
are suppressed, and platform names follow the label grant. Value 360 shows
the same reported trading in its optional `reported_trading` slot, by mode,
with no return computed.

The frame runtime joins available provider output to communication, risk,
economic, and outcome projections. Tenant policy runs before provider reads.
Delegation parties resolve only through exact tenant-scoped canonical entity
rows; a missing or duplicate party binding leaves the authority slot unknown
or conflicted. Event-time delegation evidence remains separate from verified
external execution. All 25 technical providers register at app startup (9
`implemented`, 16 `in_flight`), but registration does not prove required-slot
conformance. Unknown, missing, and degraded states are preserved. Complete
episode-to-payment references, complete source evidence, policy and freshness
behavior, and surface-level golden coverage remain follow-on work across the
19 surfaces; none is claimed by the mounted route or catalog.

The 2026-10-23 provider wave adds three bounded joins without closing their
product surfaces. Episode360 `timeline` resolves only observation IDs persisted
on the tenant's episode records to exact, active semantic Silver observation
rows and preserves evidence. Semantic SDK rows now carry a backend-stamped
source namespace; the EpisodeEngine can persist a typed link when a caller
supplies an explicit semantic authority marker and episode association.
No live semantic-to-episode producer supplies that association yet. Broader
activity/session inventory, policy disposition, and freshness remain unknown.
Campaign360 `signal_sources` resolves exact canonical event IDs referenced
by campaign touchpoints, matching gateway-admitted SDK Bronze observations,
and exact current touchpoint classification revisions. The observation join
requires exact tenant, event ID, type, and event time. The source fact join
requires tenant, touchpoint, revision ID, class, classifier version, and time;
both expose limited metadata and canonical evidence. Campaign membership
is not inferred from labels or event properties. Broader observation producers,
campaign registry source, broader source facts, complete event coverage, and
freshness remain unknown. Memory360
`policy_state` renders exact
tenant-and-subject historical allow decisions with timestamped consent-policy
evidence recorded at memory write time; on a complete, fully policy-joined read
it also evaluates the subject's current consent for each written purpose, while
policy beyond consent stays unevaluated. These joins are bounded slot capabilities
with disclosed limitations, not surface completion or authority to execute
actions.

Signals360 `quality` now exposes separate current site-install signal status
only for an accepted SDK observation with an authenticated server-stamped site
namespace and exact tenant/site installation record. `source_inventory` also
resolves the exact current site registration as a source fact for that namespace;
historical site status and fleet coverage remain unknown. This does not establish
event-time health, fleet health, mobile linkage, or source reliability.
A follow-up provider slice adds partial Signals360 `classification` evidence
for exact tenant SDK event types and families after gateway acceptance and
canonical event registry validation. It does not join tenant source attribution,
semantic model output, policy, or freshness in that slice. Workflow360 resolves human
execution initiators and approval deciders through unique active tenant
USER_ID aliases and joins exact x402 approvals referenced by run-linked
AgentExecutions. Tenant-reported `approval_resolved` decisions are recorded as
observed decisions linked to their exact execution; their deciders resolve
through the tenant's SDK user id, and Workflow360 `approvals` is available when
every referenced decision is observed and resolved (observation only; outcomes
are never read as approvals). Execution360 `approval_chain` claims the same
observed decision for its exact run as an observation, never an authorization.
The writer stores workflow and invocation references only when
a unique tenant-scoped AI invocation has `action_id` equal to the stable
execution ID; Workflow360 rechecks tenant, run, agent, and action equality.
An allowed approvals slot can join the human permission receipt and exact
recorded agent delegation decision to its current matching grant. This is
request-time evidence, not current authorization or historical policy replay.
The actions slot may show a linked execution's recorded executor result and
current approved resource, but does not infer a tool result or resource effect.
Workflow360 accepts action joins only with canonical, unpadded tenant,
execution, event, and Tool identifiers plus matching persisted Tool evidence.
Invalid rows are omitted and make the read incomplete; bounded or
scope-incomplete reads may expose admissible observed rows as degraded partial
coverage, while no admissible rows leaves the section unknown. Agent360 also
rejects malformed or padded capability-grant and policy-decision identifiers.
Allowed Agent360 invoke evaluations now bind to the referenced grant only when
their recorded time falls within its start and end/revocation interval; valid
rows for other agents do not make this agent's scoped history incomplete.
Execution360 now consumes server-owned MCP invocation receipts independently of
lifecycle call edges. Exact execution, agent, principal, tool, resource, grant,
operation-time policy and time bindings gate receipt-backed result claims and
canonical evidence. Incomplete or ambiguous reads fail closed. These results
do not establish general external effects, mutations, historical replay,
freshness or complete producer coverage.

Separate authenticated Agent routes now perform exact MCP tool invocations
under invoke grants and exact resource reads under a resource-read grant
and records an invocation-bound receipt with provider and resource identity,
policy and grant context, timestamps, and result status; successful reads carry
a digest of the provider result. This is evidence of the recorded read attempt
and returned content digest, not a tool mutation or external effect. Workflow360
still reports approved-resource read availability, completeness, and
truncation. It exposes validated run-bound provider receipts separately from
observed action edges; an edge without an exact receipt link retains unknown
execution-receipt authority.
The resources registry reference is bound for the exact observed public HTTPS
MCP resource-read path, not for mutation or general resource-operation claims.
Bounded inventory pagination rejects looping cursors, duplicate requested URIs,
malformed pages and overflow before invocation.
The invocation client accepts JSON and Streamable HTTP SSE replies only when
exactly one JSON-RPC 2.0 response matches the expected request ID. This check
also applies to initialization and resource list/read exchanges; unrelated SSE
messages cannot be mistaken for the provider result. Valid resource-read grants
are checked in the canonical grant set but do not count as invoke-grant coverage.
Workflow definition-to-run linkage, complete actor and step coverage,
workflow-wide approval authority, policy, and freshness remain unknown.
Workflow360 `triggers` now
resolves allowlisted metadata only for exact tenant analytics events named by
run-linked AgentExecution `triggered_by_event_id` references when the event
source reports an available read. It suppresses any supplied rows when the
source reports unavailable or not-read. The output proves the stored reference,
not event causation or complete trigger coverage; temporal requests suppress
this current-state read. Workflow360 `failures` lists the run's failed AI
invocations and failed or timed-out AgentExecutions once both exact-run reads
are complete; external workflow-engine failures remain unknown. Account360 adds bounded member
Risk360 frames only after the `MEMBER_OF` candidate resolves to a live exact
tenant graph-mutation-ledger aggregate and canonical tenant entity, followed by
account-slot and per-member policy checks. Roster completeness, temporal reads,
related-account aggregation, and freshness remain unknown.
Account360 contract evidence now requires the billing authority's explicit
`contract_profile_id`; a generic repository row ID cannot stand in for it.
Obligation execution, history, and freshness remain partial. Tagged Stripe
subscriptions (signed `customer.subscription.*` webhooks) are also account
contracts, bound only by the tenant's exact `metadata.aether_account_id`.
Communications360 reads
exact-subject RiskSignals for mapped recipients and resolved sources under
current analytics consent; the resolved-agent path now also requires an exact
canonical identity and current analytics-consent receipt before reading
RiskSignals. Composite Risk360 output, message-edge transfer, complete identity
coverage, and freshness remain unknown. Journey360's required `communications`
slot now joins only tenant-scoped canonical facts with an exact typed journey
ID; message endpoints and free-text references do not qualify, while message-
spine coverage, completeness, freshness, and historical replay remain unknown.
Journey360 `attribution` now also resolves each recorded conversion and
touchpoint ID through an exact tenant-scoped canonical read. Eligible current
rows with event times no later than the completed run contribute evidence;
missing, conflicting, deleted, or unavailable rows remain unknown. The credit
still records model output, not causal proof or the subject's state at run time.
Risk360's required `policy_flags` slot also exposes exact tenant-and-Agent
`obs_agent_risk_signals` as reported observations with evidence. It states that
policy evaluation is unattested and the model-governance version is absent;
non-Agent and historical requests remain unknown. An exact current read (`asOf`
or an unbounded window) is available with those limits disclosed. A reported
record with an `agent_id` also becomes an observed, unscored agentic
RiskSignal and Agent assessment citing its `obs_agent_risk_signals` record. `anomaly_events` now admits
exact typed-subject Gold alerts with a matching RiskSignal event reference and
can verify one explicitly referenced tenant Bronze SDK event record without
reading payload. A RiskSignal alone remains an assessment input, not an anomaly
finding; detector coverage, cause, event completeness, and freshness are open.
Episode360 `agent_handoffs` is available when an agent episode and a run-linked
AgentExecution share one exact event: the execution's verified
`triggered_by_event_id` is the source event of one of the episode's recorded
semantic observations (`journeys/measurement/episodes/handoff_linker.py`, tried
from both sides, when the execution is recorded and when the agent episode is
written). The authority writer re-checks the agent, that event, and the
delegation grant valid at the execution start, and stores the matched
observation id on the handoff record. Event labels and agent metadata are
never used; complete handoff inventory and current authorization remain
unknown.

The next provider slice adds bounded Communications360 `policy_state`, Risk360
`propagation_paths`, and Value360 `reconciliation` evidence. Communications360
checks current server consent only for exact recipient-entity and purpose pairs
and keeps historical outcomes separate; non-consent policy and durable current
decision evidence remain unavailable. Risk360 exposes consent-gated observed
FOLLOWS paths with relationship evidence, but leaves causal social contagion
unknown. Value360 preserves separate economic and commerce observations and
resolves only explicit settlement-to-payment references within the same order;
it does not match economic rows across sources or calculate reconciled totals.
All three are partial slot paths and do not complete their product surfaces.
Value360 `reconciliation` later drops its build gap (WO-08): each canonical
purchase conversion now carries its commerce order reference and provider
payment ID and is matched to the commerce ledger by those exact IDs with equal
amount, refund and currency, reading each order at its effective revision.
Aggregate computed rows are still not matched, an order with a second
completed payment, an ambiguous revision or a ledger conflict is never
reconciled, and no reconciled
cross-currency totals are calculated. Journey360 `stages` likewise drops its
build gap by reading the tenant's declared stage taxonomy rather than
inferring stages.

A further slice adds partial Profile360 `syndicates` and Commerce360
`availability_price` paths. Profile360 verifies exact current
`MEMBER_OF:<entity>:<population>` ledger edges only for explicitly opted-in,
tenant-owned Syndicates populations and cites the live mutation ID. Historical
membership, roster completeness, and freshness remain unknown. Commerce360
exposes product/offer catalog lifecycle evidence, and the provider snapshot's
price and availability on each offer revision once every live offer reports
them (not a live inventory or pricing feed). Location360 `timezone`
remains unknown because no exact tenant-scoped geographic timezone mapping is
connected; coordinates and place names are not used to infer it. None of these
changes completes a product surface or adds agent execution authority.

The current 2026-10-23 provider wave adds evidence-backed Identity360 source
identifier, namespace, and alias rows; namespace/provider-registry linkage
uses the exact recorded `source_system_id` to resolve allowlisted metadata
from the loaded provider runtime registry, while registry freshness remains
unknown. Social360 now exposes opted-in Syndicates membership only
after an exact tenant `MEMBER_OF` graph-ledger join, with roster completeness,
history, and freshness unknown. Value360 attribution credits now rejoin exact
conversion and campaign-touchpoint records, but historical attribution is not
available and the credit repository read remains unbounded.

Actor metadata in Agent360 and Execution360 now separates the authenticated
initiator from the action driver and carries independent driver scores for
human, agent, system, and unknown. Only an exact canonical server execution actor
claim currently supports an Agent driver score; source-reported telemetry alone
does not. Agent360's typed two-edge delegation view requires one complete,
continuous path with exact records and canonical party evidence. The view does
not establish transitive authority, effective authorization, or permission to
execute. These are partial backend paths and do not complete the 19 surfaces.

The 2026-10-23 provider slice also adds Value360 `ltv` evidence over exact
subject-linked canonical conversions. Only confirmed or adjusted rows with
occurred-at values inside the requested strict window contribute to native
currency subtotals; every row must retain canonical conversion evidence. The
slot never reports a scalar LTV amount because lifetime completeness, outcome
attribution, and freshness are unproved. Missing net values reduce reported
coverage, and absent rows remain empty rather than being treated as zero.

Value360 `web2_value` and `web3_value` now receive partial claims from the
exact order-linked commerce payment path. Web2 claims require a completed
payment with an explicit card, ACH, wire, SEPA, or bank-transfer rail. Web3
claims require a canonical crypto flow or on-chain rail, a complete source or
destination amount/asset/chain leg, and a transaction-hash EvidenceRef whose ID
exactly matches the source hash. Stripe onramp joins only when the verified
session carries an exact order reference and source amount/currency; unknown or
ambiguous PaymentIntent methods remain unclassified. Native values are not
aggregated or normalized, and wallet identity, source coverage, policy, and
freshness remain unknown.

The latest 2026-10-23 slice adds four partial provider joins. Signals360
`campaign_links` follows exact tenant/source-event touchpoints and exposes a
campaign only after a same-tenant canonical campaign lookup. Episode360
`conversion_events` joins only outcome IDs recorded on exact tenant episode
rows and admits registered conversion definitions with canonical evidence.
Workflow360 `outcomes` follows outcome IDs referenced by exact tenant/run AI
invocation facts through `OutcomeTruthStore`, without claiming workflow
causality; a complete exact read of the referenced outcomes is available,
anything less degraded, and historical reads are suppressed. These paths preserve incomplete
coverage and unknown policy/freshness. They do not complete any of the 18
product surfaces or add action authority.

Journey360 `episodes` joins only tenant-scoped EpisodeRecords that explicitly
persist the exact `journey_id`, with record/source evidence. The bounded store
scan cannot establish complete association coverage; legacy or unlinked
records, freshness, policy, and historical replay remain unknown.

The 2026-10-26 Signals360 follow-up joins a capped current Silver semantic
observation read to the exact gateway-accepted SDK event only when tenant,
event ID, backend-stamped source namespace, event type, occurrence time, and
source evidence agree. It exposes status and model identity metadata without
derived labels, actor references, or subject references. Missing, truncated,
inactive, mismatched, and historical semantic reads remain unknown. Model
correctness, consent disposition, producer coverage, source reliability, and
freshness are still unverified; the event-type claim does not borrow semantic
evidence.

Value360 `financial_risk` now composes separate Economic360 and Risk360 claims
only when both carry evidence for the exact same tenant and subject. The risk
claim must be an assessed economic, payment, or transaction dimension; generic
RiskSignals do not qualify. Historical or explicitly ranged reads remain unknown because a
coordinated snapshot is unavailable, and current freshness remains unknown, so
the slot stays degraded. Three required slots remain incomplete: Episode360
touchpoints now resolve only explicitly recorded episode touchpoint IDs, with
legacy records, complete link inventory, policy, freshness, and attribution
links unknown; Risk360 anomaly events have only exact Gold alert and optional
Bronze event evidence, without detector coverage or cause; and Memory360
embedding metadata is available only on a complete exact read (vector existence and provider
inventory stay disclosed unknowns; an incomplete read is degraded). Timing and
generic identifiers are not used to invent these links.
The Value360 risk binding now requests only Risk360's narrow `financial_risk`
section, excluding unrelated findings, poisoning evidence, policy flags, and
social propagation from the composed value slot.
A tenant-reported chargeback on an exact canonical purchase is now the first
production payment-dimension producer for that slot: it is assessed as observed
payment risk on the matched purchase's own buyer (never on a reporter who
resolves to someone else), from the persisted adjustment so replays keep one
signal, scored only as the disputed share of the purchase, and never read as a
fraud finding. Observed approval decision ids are reserved with a conditional
write before any execution link, so one decision id cannot be bound to two
executions under concurrency.

The latest backend slice adds Commerce360 `intent` evidence for
explicit human declarations against exact tenant-owned product/offer records;
views, carts, checkout, and payments are not treated as intent. The slot reads
available in staging (`IG_COMMERCE_LAYER` on) with agent writers, SKU/checkout
intent and freshness disclosed as unread. Support360 `callbacks` reads typed,
idempotent callback schedule/execution events bound to an exact case and
verified provider connection; provider signature, writer identity, source
history, and freshness remain unproved. Communication360 `participants` now
accepts source-authenticated typed role rosters and resolves identities only
through exact tenant/provider/account bindings. The HMAC authenticates the
source but does not independently verify participant identity or role.
Canonical Conversation membership requires the explicit authenticated mapping,
not a provider conversation ID; delegation references remain source claims.
These new paths do not complete all affected surfaces.

The Agent authorship read now requires the author participant's exact canonical
Agent entity, tenant, provider account/conversation scope, a role interval
covering the recorded event, and both canonical fact and trusted provider role
evidence. Loose agent, principal, or actor references do not qualify.
Historical requests keep authorship unknown until participant-role replay is
available; signed provider rosters alone do not establish canonical
Conversation membership or complete authorship. The slot reads available on an Agent frame when every observed agent author binding resolves to an exact tenant delegation (by grant id, or by a unique provider delegation reference in the grant metadata) and that delegation's `communication.author` scope on the thread is decided, allowed or denied, at the binding's event time with no capped read. Author roster completeness, current action authority and freshness stay disclosed limitations; any unknown decision keeps the slot degraded.

For Agent360 and Execution360, the delegation engine now records an explicit
timezone-aware `evaluated_at` on the action/resource-scoped decision log. The
providers use only that exact decision timestamp, keep legacy missing values
unknown, and degrade malformed or after-execution timestamps. This improves
decision-time evidence but does not establish current or standing authority,
historical replay, or additional authority scopes.

## Crypto observation coverage

The agent event contract accepts wallet, rail, exchange, perpetuals, blockchain
and x402 provider IDs. Both ingestion paths project bounded source reports.
The Python observation helpers read selected receipts and account fills via
caller-configured clients. No provider entry enables trading, custody or
automatic settlement. See [the API guide](../BACKEND-API.md#crypto-and-agent-observations)
for the distinction between native record mappings and normalized input.

## Bucket 1 — Correctly observation-only

| File | Notes |
|---|---|
| `services/api/value/x402/control_plane.py` | Orchestrates workflow state (issues challenges, routes to approval, records settlement). Does NOT execute transfers. Naming "control plane" is appropriate: it controls AETHER's internal state machine, not external execution. |
| `services/api/value/x402/settlement.py` | FSM state tracker only. Records `pending→verifying→settled` transitions. No funds moved. |
| `services/api/value/x402/verification.py` | RPC *reads* only (`eth_getTransactionReceipt`, `getTransaction`). Does NOT submit transactions. |
| `services/api/value/x402/lifecycle_mapper.py` | Persists source lifecycle references; on submission it stores an authorization ID only when the tenant-scoped authorization record names the same challenge/intent. It does not authorize or execute a transfer. |
| `services/api/value/x402/approvals.py` | Approval workflow FSM. Routes and records human operator decisions. No autonomous execution. |
| `services/api/value/x402/entitlements.py` | Mints time-bound access tokens after external settlement confirmed. Governance artifact only. |
| `services/api/value/x402/policies.py` | Policy engine: evaluates allow/deny/require_approval. Emits decisions; does not enforce them autonomously. |
| `services/api/value/x402/interceptor.py` | Header parsing only. Observational. |
| `services/api/value/x402/economic_graph.py` | Graph mutations for lifecycle stages. Observational. |
| `services/api/actions/agent/economic.py`, `services/api/identity/profile/agent.py` | Agent economic views and Agent 360 expose evidence-only links from tenant-scoped payment intents to exact-match authorization, execution and settlement-event records. Authorization also requires an exact tenant/challenge/agent match to its authoritative PaymentRequirement. Source lifecycle status remains authoritative. |
| `services/api/value/economic/operation_linkage.py`, `services/api/value/commerce/order_payment_reconciliation.py` | Commerce and agent lifecycle links carry source-owned references only. Exact Stripe order/payment evidence can carry a distinct succeeded refund with an explicit `reverses` relation. The commerce ledger can also preserve an authoritative settled outcome and link it with `settled_by` only to explicit provider/payment IDs, including knowledge-time visibility; no current processor adapter emits this evidence. Neither link carries amounts, infers settlement from payment completion, executes a transfer, or changes the original payment's source status. |
| `services/api/ingestion/ingestion/lifecycle_worker.py` | Only closed-registry server-authoritative x402 topics project agent PaymentIntent/SettlementEvent records to existing graph vertices and registered edges; SDK terminal claims remain excluded. |
| `services/api/actions/agent/lifecycle_mapper.py` | Routes agent events to repositories and graph. Observational. |
| `services/api/actions/agent/worker_bridge.py` (2026-07-10) | Publishes internal objective-step envelopes to AETHER's own Agent Layer Celery broker by task name. Internal work dispatch only — no external execution, no payments, no trades. Hosted modes fail closed when the broker is unreachable. |
| `services/api/actions/agent/worker_routes.py` (2026-07-10) | Worker status callbacks and the stop check workers ask before each outside call (a signed pass per run, or an `agent:run_update` key). Records run state and, while the agent is stopped, ends the run and refuses its result; executes nothing. |
| `services/api/actions/agent/mutation_commit.py` (2026-07-10) | Commits staged graph mutations ONLY after a signed-in person approves the review batch (keys and service credentials are refused since 2026-12-22); GraphWriteValidator + CIS quarantine gate every write. Mutates AETHER's internal graph, never external systems. |
| `services/api/actions/agent/briefings.py`, `services/api/actions/agent/ops_alerts.py` (2026-07-10) | Durable operator briefings and compressed ops alerts generated from internal runtime state. Read/aggregate only. |
| `services/agents/workers/discovery/` | Web crawling, chain monitoring, social listening. All observational. |
| `services/agents/workers/enrichment/` | Entity resolution, profile enrichment, semantic tagging. Data transformation only. |
| `packages/shared/trading-profile.ts` | Aggregated trading/financial profile data model. Observational. |
| `services/api/connectors/external_account_observability/trading.py`, `trading_service.py`, `trading_routes.py` (WO-18) | Reported trading observations (15 kinds, from control and strategy through intent, order, fill, rejection, position and performance) with platform classification. Observation-only: no order placement, signing or fund movement. |
| `docs/reference/source-of-truth/REWARD_NO_CUSTODY_MODEL.md` | Explicit non-execution policy. Correctly defines AETHER as non-custodial. |

## Bucket 2 — Ambiguous: could imply AETHER executes

| File | Issue | Resolution |
|---|---|---|
| `docs/architecture/AGENTIC_COMMERCE_BUILD_SPEC.md` | Phrases like "AETHER settles" or "control plane settles payment" imply execution | Reframe as "externally observed settlement" and "AETHER records settlement" |
| `docs/reference/source-of-truth/EVENT_REGISTRY.md` | Events `x402_payment_submitted`, `x402_payment_settled` could imply AETHER submits/settles | **Partially resolved:** canonical x402 observation events now added in `packages/shared/contracts/event-registry.json` (`x402_payment_required_observed`, `x402_payment_initiated_observed`, `x402_payment_verified_observed`, `x402_payment_failed_observed`, `x402_resource_unlocked_observed`, `x402_settlement_confirmed_observed`). Legacy ambiguous names remain in non-generated section and should be deprecated in a follow-up PR. |
| `packages/shared/events.ts` | Same events in TypeScript union | **Partially resolved:** observation-style events added to the generated section. `x402_signature_observed`, `x402_settlement_observed` present. Legacy `x402_payment_submitted`, `x402_payment_settled` remain in non-generated section. **2026-07-08 update:** 5 sensitive agent trading events (`agent_trade_order_observed`, `agent_trade_fill_observed`, `agent_position_observed`, `agent_portfolio_snapshot_observed`, `agent_performance_snapshot_observed`) now require `financial_activity` consent purpose in `EVENT_CONSENT_PURPOSE`. Their `EVENT_FAMILY` remains `'agent'`. This gates sensitive financial data behind explicit user consent. **2026-07-08 update (derivatives):** 11 derivatives SDK lifecycle events (`trading_account_connected`, `trading_account_disconnected`, `trading_account_authorized`, `trading_account_deauthorized`, `trading_agent_enabled`, `trading_agent_disabled`, `trade_intent_created`, `trade_approval_requested`, `trade_approval_resolved`, `risk_policy_updated`, `human_trade_override_recorded`) added to the generated section with `financial_activity` consent and `financial_7y` retention. All are observation-only; `execution_by_aether` remains false. Web, Android, and iOS SDK event dispatch tables updated. **2026-07-09 update (AI economics):** `ai_invocation_observed` added to the generated section (family `agent`, consent purpose `agent`, retention `standard_90d`) — an observation-only AI execution telemetry event carrying identity/usage/cost/latency/quality metadata and never raw prompt or completion content; `execution_by_aether` semantics are unaffected. Web, Android, and iOS consent maps updated in the same commit. **2026-07-09 update (deployment telemetry):** `AgenticObservationRecord` gains an optional additive `deployment_id`; `graph_mutations.py` gains a flag-gated aggregate deployment projection reusing `EXTERNAL_AGENTIC_ACCOUNT` vertex + `AGENT_LINKED_TO_EXTERNAL_ACCOUNT` edge with `kind="agent_deployment"` (one vertex/edge per deployment, never per event). Observation-only; `execution_by_aether` unchanged. **2026-12-19 update (Workstream E):** `ai_invocation_client_observed` added (family `agent`, `sdkEmitable`): a client app's report of one model call, projected into `ai_client_observations` as declared evidence and never into `ai_execution_facts`; no prompt or completion content. |
| `services/api/value/x402/settlement.py` | `SettlementState.SETTLED` transition could be misread as fund settlement | Resolved beyond comment level: outside local, `_advance` parks settlements in `PENDING` — `SETTLED` is asserted only by reconciliation or explicit operator action, so the recorded state can no longer overstate observed settlement |

## Bucket 3 — Incorrect: AETHER appears to originate/execute

No files in this bucket. The existing x402 and agent infrastructure is correctly observation-only.

## Bucket 4 — Missing: needed for observability

| Gap | What needs building |
|---|---|
| Robinhood-style external agentic account observability | `services/api/connectors/external_account_observability/` — observe account linkage, budgets, permissions, disconnect events |
| Robinhood-style trading observation | `services/api/connectors/external_account_observability/brokerage_models.py` — observe trade intents, orders, fills, rejections, positions, portfolios, performance |
| AgentMail-style inbox observation | `services/api/actions/agent_comm_observability/inbox_models.py` — observe inbox creation, email addresses, threads |
| AgentMail-style message/attachment observation | `services/api/actions/agent_comm_observability/message_models.py` — observe messages, attachments, extractions |
| AgentMail-style entity extraction observation | `services/api/actions/agent_comm_observability/extraction_models.py` — OTP, invoice, receipt, calendar intent, support routing |
| x402 protocol observation (from observer perspective) | `services/api/graph/protocol_observability/` — observe challenges, requirements, signatures, verifications, settlements, resource access as seen by an external observer |
| MCP receipt links and movements | Investigation reads expose explicit links only between visible receipts with a common actor. Unit and role mismatches limit corroboration. Primary-subject net flow excludes repeated or reversed references within the scan. |
| MCP financial intelligence | `/v1/observability/mcp/intelligence` reads scoped receipts and verifies stored payload digests. Cost attribution distinguishes a payer and a payee from other participants. History cursors pin a cutoff and recheck access. Cost summaries cannot reconcile across scans. Fill commission aliases normalize at read time. Excluded amounts retain the field, reason and receipt. Report agreement, dated delegation and observed outcome remain distinct from authorization or settlement. Ten further recipes analyse holdings, liquidation distance, payment phases, profitability, transfers, recorded control, history, unusual activity, a chosen price or provider failure scenario and source coverage. Corrected reports are kept and excluded from totals, also when the correction names another actor or stands on another page. Reported actions are compared with the period, amounts, daily limits and assets of recorded grants. Daily limits count the acting agent's spending outside the query filters too. A budget shared with other agents answers unknown unless this agent alone exceeded it. Scans read the subject's own reports, except control and propagation |
| MCP financial feeds | `/v1/observability/mcp/observations` accepts mapped reports and optionally enriches an existing tenant subject. The receipt endpoint exposes declared reader aliases for public samples to support display hints. No unit is added to stored evidence |
| Connected financial accounts | `/v1/observability/financial-accounts` keeps a read-only key in the credential store and reads 26 kinds of account on demand or hourly (`financial_account_sync`, off by default). A key the provider reports as able to trade or move money is refused. Seven providers do not report it and need the person's confirmation. Consent is checked before every read, gaps stay listed, and erasure removes the key. An operator can record source rights for an account or a feed; once they are withdrawn the provider is not asked, new reports get 403 and stored ones are not replayed. Without recorded rights nothing changes. Reading only: no order, transfer or signature |
| Collectors at the tenant | `/v1/observability/mcp/collector-health` keeps the newest statement of each collector stream: state, times and counts, never rows or error texts. The source inventory shows it as the collector's own word and reads `silent` once it is overdue. It grants nothing and decides nothing. Answers built from stored financial reports pass the rights read gate (`RIGHTS_PROJECTION_READ_ROLLOUT`), decided only on financial sources |
| MCP connection observation | `services/api/actions/agentic_observability/` — observe MCP connections, tool invocations, agent activity |
| Agent risk signals | `services/api/actions/agentic_observability/risk_signals.py` — compute and record risk signals from observed activity |
| Canonical observation envelope | `packages/shared/agentic-observability.ts` — `AgenticObservationEvent` TypeScript type |

## Bucket 5 — Kyber visibility gap

| Gap |
|---|
| No Kyber module for agentic activity (MCP connections, tool invocations, external accounts) |
| No Kyber module for x402 lifecycle from observer perspective (challenges, signatures, resource access) |
| No Kyber module for agent inbox/message/attachment activity |
| No Kyber module for external brokerage account observations |
| No Kyber module for agent risk signals and drift detection |
| Missing: `GET /v1/admin/kyber/agentic-observability/*` routes |

## 2026-10-23 — Canonical evidence and authority joins

The current backend now writes an exact reciprocal link between supported
agent activity/tool/risk compatibility rows and their canonical Bronze event.
Agent360 verifies tenant, agent, evidence table and row ID, Bronze event ID,
schema, type, and timestamp before returning the provenance. It does not infer
links by matching provider names or nearby timestamps. Provider identity and
trust remain unresolved without a Rights `source_id`; freshness remains
unassessed because no source SLA is configured. Historical compatibility rows
without an explicit canonical link therefore remain degraded.

Agent360's required `owner_delegator` slot resolves the configured
`owner_entity_id` through an exact tenant-scoped entity lookup and joins it to
the resolved canonical Agent only when a bounded tenant graph read observes an
exact `OWNS` or `OWNS_AGENT` edge. Claims cite the graph edge, configuration,
and Agent identity evidence. A stored edge does not establish legal or effective
ownership, historical validity, freshness, or action authorization; truncation
and scope uncertainty remain explicit.

Execution360 joins AETHER-owned execution rows to typed x402 approval requests
and decisions by exact tenant, admitted execution ID, lifecycle approval ID,
and stored action/resource references where available. An action or resource
conflict suppresses the linked request and decision evidence. The view retains
the latest decision pointer and supported decision history, but covers x402
commerce only; effective authorization, other approval systems, historical run
replay, and a source freshness timestamp remain unknown. Risk360 can read
typed, tenant-scoped poisoning evidence with lifecycle and restatement history,
and one detector writes them: an SDK event claiming a canonical campaign id
the tenant does not own records `campaign_spoofing` evidence on the resolved
person. Other poisoning types have no detector yet. These additions
close evidence-path pieces; they do not complete Agent360, Execution360,
Risk360, or the full 18-surface contract.

Communications360 response events preserve explicit `In-Reply-To` references
through normalization and the durable Silver payload, then read exact scoped
targets with bounded ambiguity detection. Unique evidence-backed targets must
match tenant/provider/account/thread and not postdate the reply. Invalid or
incomplete reads remain unknown; observed provider-reported reply association
does not establish sender identity, authority, causal outcomes, history
completeness or freshness.

Qualifying Silver facts now produce durable exact provider-thread observations
in the same PostgreSQL transaction. Bounded source-reference reads rejoin each
observation to its exact Silver message before projecting inventory, and
provider/account/thread grouping exposes only observed message composition.
Durable reply metadata supports the same explicit association without a
synthetic communication act. Replay cannot replace stored source/account scope;
read outages and incomplete or ambiguous joins cannot become available-empty
inventory. Explicit signed roster membership separately persists canonical
Conversation and exact provider/account/thread links atomically with participant
roles. Eleven isolated product sections now expose canonical message/thread/
profile paths and explicit episode/journey references; Risk remains limited to
exact agent/source/profile paths. Historical membership, upstream authorship,
full source history, freshness and causal outcomes remain unverified.
Transaction tests use a mocked PostgreSQL connection, not a live DB.

Support360 `sla` now supports a versioned local active elapsed comparison from
complete explicit start/pause/resume/stop context events and an exact registered
timer/policy target. It excludes pauses and retains all sequence event IDs;
reported met/breached/cancelled states do not substitute for the calculation.
Ambiguous, mixed-revision, future, conflicting-target, and incomplete sequences
remain unmeasured. Upstream authenticity, historical applicability, complete
source history, and freshness remain unknown.

Support360's nine owned required slots use isolated `support_<slot_id>` sections
selected by frame policy before secondary reads. Lifecycle events must match
tenant, case, and provider connection; case messages must match provider identity.
The production registry and frame tests preserve structured slot results while
preventing denied sibling reads. Risk remains a separate Risk360 dispatch.
Authenticated persisted ticket/conversation mappings now reach these nine
sections only after exact tenant, case, connection, provider, account, source
subject, and timestamp validation. They expose case context rather than
conversation-exclusive history. Risk mapped-subject routing now validates the
persisted subject, tenant, verified current connection, selected account and
exact case before Risk reads. Requested-subject claims and separate slot policy
are preserved; invalid joins and incomplete signal reads withhold partial
evidence. Historical mapping replay remains unsupported.

Execution360 additionally joins an admitted external Silver telemetry event
to one exact tenant Bronze event when ID, event type, and occurrence time match
the recorded observation envelope. It publishes sanitized ingress provenance
and a Bronze evidence reference, with source identity and external execution
still unknown. Support360's journey context can report an exact episode
relation only if an EpisodeRecord cites the verified case journey-link event
and names the same journey. Live context ingestion now writes that immutable
association when episode production is enabled; replay repairs a failed episode
write. Historical state, population completeness, and freshness are unproven.

A denied delegation check now also becomes observed `agentic` risk on that
execution (subject `execution:<id>`, uncalibrated, `score` null) with a
persisted assessment, so Workflow360 `risk` has an execution-subject producer;
allowed or undecided checks produce nothing.

Execution360's `authority_check` now exposes the delegation-engine outcome
stored in `agent_executions.policy_log.delegation_check` only when it joins to
the same exact tenant-scoped lifecycle record with its action, resource, and
lifecycle evidence. The delegation engine now records a timezone-aware
evaluation timestamp, and the provider accepts it only when it does not
postdate the execution record. Legacy missing timestamps remain unknown; the
recorded decision still does not claim current or standing authority.
Duplicate, malformed, or incomplete joins remain degraded, while x402
approvals and other authority sources remain separate or unknown. The
decision is written by the run-linked execution writer: a bound agent's run
start that names its requested action and resource gets AETHER's own
delegation-engine evaluation, recorded once before the row is created.
If the persisted execution delegation ID and the stored policy decision's
delegation ID conflict, the provider omits that decision and its observed
authority claim, degrades the scope, and leaves the frame action outcome
unknown. This differs from a currently missing grant record, which does not
erase a valid recorded request-time decision.

Support360's required `risk` slot now routes to Risk360 after policy. Risk360
proves the canonical tenant/case pair before reading case-keyed RiskAssessment
and RiskSignal records and includes both risk and support-case evidence. If the
case record is missing, expired, unavailable, or out of tenant scope, risk
reads are suppressed. Case risk-history completeness, signal coverage,
freshness, business outcome, and contagion authority remain unknown.

A support case also has a Risk360 producer: when the tenant's verified
provider reports a `support_case_escalated` or `support_case_reopened`
lifecycle event on the exact case, ingestion assesses one observed,
unscored `operational` RiskSignal (`provider.support_case_lifecycle`) on
`support_case:<id>`, citing the same provider event and verified connection
the case event carries. It records that the case escalated or reopened, never
why, how severe it was, or that anyone acted badly; a risk-store outage never
fails the recorded case event.

A person's network egress also has a Risk360 producer: once a visit's coarse
place is recorded (the tenant enabled network-egress places and the person
consented to location), a ready lookup with a datacenter likelihood above zero
becomes one inferred `geographic` RiskSignal (`geo.enrichment`) on
`entity:<id>`, scored with that likelihood and citing the exact SDK event, and
the person is assessed. Residential or unknown networks produce nothing, no
raw IP is stored, and a risk-store outage never fails ingestion. Location360
`risk` joins that signal and assessment to the place by the same event; the
signal id includes the event, so each place keeps its own signal. An
event a registered agent sent is never the person's place or risk; the
agent's own network place is compared with its deployment's declared
`authorized_execution_countries`. Inside it, or with none declared, nothing is
recorded (an authorized agent in a datacenter is expected); outside it, the
agent gets an inferred `geographic` RiskSignal (`geo.agent_execution_territory`,
unscored) citing the event and the deployment: a possible policy breach, not a
compromise. The event's time is compared with the deployment's
`authorized_operating_window` in the window's own zone; outside it the agent
gets an inferred `agentic` RiskSignal (`agent.operating_window`), since a
backlog or a manual run can explain it. Both signals belong to the canonical
Agent the deployment is bound to in its source namespace, so they reach that
agent's Risk360 view. With the tenant's `agent_execution`
location source enabled, the agent's place is stored as its own
`agent_execution_region` fact. Every analytics event also carries an actor
block, so automation is separated from the person's own activity.

A reported chargeback is also recorded on each persisted catalog product its
purchase named, as observed, unscored `payment` risk on `product:<id>`
(`tenant.reported_chargeback.product`), never as a product defect. Commerce360
product `risk` then reads exact Risk360 records as available, disclosing that
freshness, history and causality are unresolved; truncated or invalid reads
stay degraded. The buyer-side chargeback signal carries the reported
adjustment time as its `observed_at` (never fabricated when absent), which
lets a tenant cite it as source-asserted Social360 contagion evidence over an
observed FOLLOWS path; Social360 and Risk360 `social_contagion` render that
record as correlated, never causal.

A provider-reported hard email bounce on a recipient resolved through a
verified identity binding is observed, unscored `communication` risk on that
recipient entity (`provider.email_hard_bounce`), citing the persisted comms
fact and the binding. It says delivery to that address failed permanently,
never why; soft bounces and SDK-asserted recipients produce nothing.
Communications360 `risk_flags` reads it.

Risk360 `agent_lineage_fanout/6` uses verified principal links. It pools
20 populated hours for stable behavior. A shift of more than three pooled
standard errors returns the comparison to the most recent five hours. Rate
triggers require at least five agents. Activity observed after revocation
can trigger at any fleet size. The assessment identifies the time basis
for denials. After idle hours or low volume, a burst requires five denials
in the open or latest closed hour and a Wilson lower bound of at least
15% with z = 3. An onset requires five denials, a 95% Wilson lower bound
of at least 10% and at least 50 events on each side. The historical rate
must be at most 1%. Later events cannot qualify earlier hours.
When neither hour qualifies alone, two adjacent hours ending in the open
or latest closed hour can meet the burst test together. Each needs at least
15% denials. The buckets cannot establish exactly how close the events were.
Malformed history still falls back to lifetime counts.
The separate shadow review discloses its comparison period, evidence
coverage and observed reasons. Only verified agents count toward denial
spread. Missing context causes abstention. The review cannot create or
remove Risk360 signals or assign a malicious label.
Synthetic replay measures errors on the generated cohorts
only and supplies no tenant calibration.

Risk360 `agent_amplification` reads delegated transfer fan-out. When `POST /v1/flows/transfers` records a transfer carrying both `attributed_agent_id` and `delegation_id`, the agent's transfers under that delegation are read (at most 200; a truncated read assesses nothing). Five or more distinct recipients inside the grant window (from `starts_at`, before `ends_at` and `revoked_at`) become one derived, unscored `agentic` RiskSignal on the Agent, citing the delegation and each transfer. It counts observed fan-out; it does not show abuse, and other amplification paths (messages, tool calls, sub-agents) are not read.

Risk360 `source_trust` reads a recorded reliability evaluation. The provider-runtime bridge records each event's ingestion outcome (accepted, duplicate, or rejected with `ingress_decision_denied`) against the rights-admitted source (`provider-account:<connection>:<account>`) in `source_ingestion_outcomes`, then re-evaluates that source over the last 30 days (at most 1000 outcomes) into `source_reliability_evaluations`: fewer than 3 outcomes is `insufficient_evidence`; a rejected share above 5% is `degraded` and above 25% `unreliable`; a duplicate share above 50% is `degraded`; any open or acknowledged poisoning evidence is `unreliable`. A classified evaluation becomes a derived `data_quality` RiskSignal and assessment on the `source` subject, and Risk360 reads it as a `source_reliability_evaluation` claim citing up to 50 outcome records. It says how the source's deliveries fared at ingestion, not that their content is true; SDK-only sources are not evaluated.

The latest provider pass adds bounded standing-delegation observations to
Agent360 only after exact canonical agent and party evidence; the provider
continues to report effective authorization as unknown. Its communications
read now requires one resolved canonical tenant Agent before admitting
source-asserted inbox/message rows; a positive claim cites identity, inbox,
and message evidence but does not prove provider conversation membership.
Workflow360 has an append-only, authenticated definition authority with a
bounded exact-workflow historical `asOf` read; configured triggers and steps
are separate from observed runs and outcomes. For a current definition, the
backend-stamped registrar reference can resolve through one active tenant
`USER_ID` alias with canonical Human evidence. Historical registrar identity
remains unknown because alias history is unavailable, and the registrar is not
inferred to have initiated or approved any run. An authenticated AgentExecution
can retain a caller-reported definition ID, revision, and digest only after an
exact tenant AI invocation run link and active definition check; Workflow360
revalidates the persisted reference before showing a partial run association.
It does not establish trigger or step execution, causality, complete external
run coverage, or historical replay. Social360 has explicit
trust and transmission assertions backed by exact tenant entity, source
event, graph-path, and risk-signal references. Those assertions are not graph
mutations or causal contagion proof. Risk360 can admit an anomaly alert when
its exact RiskSignal and event evidence exist. Explicit `bronze_sdk_events`
references can now resolve one tenant Bronze record, but no production detector,
complete event coverage, cause, or freshness follows from that admission.
Episode semantic observations now carry a backend-stamped source namespace.
EpisodeEngine's exact-link producer requires an explicitly associated
semantic observation. The live validated-event consumer now produces that
association for classified observations with a supported resolved subject type,
authenticated namespace, aware occurrence time, and evidence. Unsupported inputs
remain unlinked; full timeline coverage, policy, freshness, historical completeness,
and continuity remain unknown. These changes leave the 19 product surfaces partial.

## Bucket 6 — Profile360/graph gap

| Gap |
|---|
| `docs/architecture/PROFILE-360-AGGREGATION.md` has no Agent entity section |
| No Profile360 tabs for: MCP connections, external accounts, inbox activity, x402 interactions, trade intent observations, risk signals |
| Graph schema (`shared/graph/graph.py`) missing 26 observation vertex types |
| Graph schema missing 38 observation edge types |

## Bucket 7 — Source-of-truth drift

| File | Drift |
|---|---|
| `docs/reference/source-of-truth/EVENT_REGISTRY.md` | Missing 47 new observability events across 4 families |
| `docs/reference/source-of-truth/ENTITY_MODEL.md` | Missing 44 new entity types across 4 groups |
| `docs/reference/source-of-truth/SDK_SCOPE.md` | No explicit no-execution rule |
| `docs/reference/BACKEND-API.md` | Missing 30+ observability routes, 7 Kyber admin routes |
| `docs/architecture/ECONOMIC-OBSERVABILITY.md` | Framing does not distinguish "externally observed" from "AETHER-originated" |
| `docs/architecture/PROFILE-360-AGGREGATION.md` | No Agent entity Profile360 sections |

## PR 1 current-state audit and gap matrix (2026-07-03)

| Capability | Current implementation | Current source files | Status | Required action | Target PR | Acceptance test |
|---|---|---|---|---|---|---|
| Router activation | Agentic, protocol, communication, and external-account routers are mounted from `main.py` behind `AGENTIC_*` feature flags. | `services/api/main.py`, `services/api/config/settings.py` | partial | Add capabilities endpoint exposure and deeper per-route disabled-state tests. | PR 1 follow-up | Router mounting and feature-flag tests. |
| Tenant authority | Routes now reject request-body tenant mismatches and use authenticated request tenant for persisted rows. | `services/api/actions/agentic_observability/foundation.py`, observability route modules | partial | Extend the same helper through x402 routes and legacy repositories. | PR 1/2 | Missing/mismatched/cross-tenant tests. |
| Graph tenant naming | Graph-boundary helper adds canonical `tenantId` while preserving legacy `tenant_id` for current graph readers. | `services/api/actions/agentic_observability/foundation.py` | partial | Complete graph-contract migration to one reader-visible canonical property. | PR 5 | Graph contract parity and cross-tenant graph tests. |
| Mutation counts | Agentic routes report built and persisted counts; compatibility `graph_mutations_queued` now equals persisted count. | `services/api/actions/agentic_observability/routes.py`, `schemas.py` | partial | Move all graph writes to durable outbox and update protocol/comm/external responses with the richer schema. | PR 2 | Truthful mutation count tests. |
| Silent graph failures | Shared helper logs structured graph projection failures and returns `failed` status without rejecting accepted observations. | `services/api/actions/agentic_observability/foundation.py` | partial | Store failures durably in outbox/dead-letter tables. | PR 2 | Worker retry/dead-letter tests. |
| Event name validation | Generic agent event endpoint rejects names not present in canonical generated registry. | `services/api/actions/agentic_observability/foundation.py`, `services/api/ingestion/ingestion/generated_registry.py` | partial | Add generated TS/Python/OpenAPI parity checks for all observability event families. | PR 1/3 | Unknown-event and parity tests. |
| No-execution invariant | Existing `Literal[False]` checks are backed by a shared route validator with clearer error text. | `services/api/actions/agentic_observability/foundation.py` | partial | Extend import-boundary/static dependency checks. | PR 8 | Negative route and import-boundary tests. |
| Kyber placeholders | Agentic, inbox, and external-account Kyber endpoints return repository-backed counts/lists instead of placeholder messages or hardcoded empty arrays. | observability route modules | partial | Build full Kyber lineage, replay, reconciliation, and health surfaces. | PR 7 | Non-placeholder route tests. |
| Canonical ingestion | Observability-specific JSONB repositories still accept production writes. | `repositories/agentic_observability_repos.py` | scaffold | Route through Bronze → Silver → canonical_activity → outbox. | PR 2 | Pipeline integration test. |
| Product surfaces | Profile 360, Journey v2, Cluster360, campaign, Noesis, and frontend propagation remain incomplete. | profile/journey/cluster/campaign/noesis/frontend services | missing | Implement propagation and evidence labeling. | PR 6/7 | End-to-end product scenario. |
