---
title: "360 System Blueprint"
slug: architecture/target/360-system-blueprint
section: architecture
visibility: P
audience: [dev-senior, architect]
status: experimental
since_version: "0.1.0"
source_files: [packages/shared/contracts/intelligence-projection-registry.json]
reviewed_source_commits:
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Slot counts and the blueprint statements here are unchanged by the added partial reasons; this document needs no other change.'}
source_hashes:
  "packages/shared/contracts/intelligence-projection-registry.json": "sha256:aee334319fb388eb6d562affb2511e67be63be9ca56b73adf20122a685b79c8e"
---

# 360 System Blueprint

## Authority and scope

The product catalog in `packages/shared/contracts/intelligence-projection-registry.json`
defines **18 backend 360 surfaces** and **196 required domain slots**. The
technical projection registry has 24 projection implementations and is a
separate inventory. A product slot may bind to one or more technical
projections; a registered binding does not prove full behavior.

Each 360 assembles governed, tenant-scoped reads from the owning canonical
authority. It exposes evidence, policy disposition, temporal and freshness
limits, and explicit unknown or degraded states. It does not create a parallel
truth store or mutate graph state. Agent and execution views must distinguish
observed activity from event-time authority to act, and attributed value from
independently verified outcomes.

## Accepted subject kinds

A surface accepts only subject kinds that at least one slot binding or direct
provider serves; the validator rejects any other kind. A kind no slot serves
used to pass the frames route and return a frame where every slot was unknown.
Kinds such as Profile 360 `profile`/`cluster`, Location 360 `region`/`place`,
Account 360 `account`/`workspace` and Episode 360 `session` were removed on that
basis and return when a provider serves them. Profile 360's `entity` subject is
the profile id: the canonical entity id identity resolution assigns (found
through `POST /v1/identity/resolve` or `/v1/profile/resolve` with `user_id`), not
the SDK user id; journeys keyed by an SDK user id join to it through the live
resolved `user_id` alias. A seeded Web SDK
journey (`tests/unit/experience360/test_seeded_profile_journey.py`) drives
consent and identify/page/track events through `/v1/batch` with the Web SDK
envelope and pins the Profile, Identity and Journey 360 slots that present.

## Slot freshness from source watermarks

Freshness is measured against per-tenant pipeline watermarks, not against
the age of the newest record: a person with no recent activity is not stale
data. `services/api/shared/freshness/source_watermarks.py` keeps one
watermark per (tenant, canonical authority). The owning writers advance it
monotonically after each successful write: analytics events, delegation
grants (`agent_access`), Silver comms facts, the graph mutation ledger
(`relationship_facts`), location facts, computed economic results
(`economic_facts`), AI execution facts (`ai_execution_facts`), Risk360
assessments, observed agent runs (`execution_facts`, advanced by the Silver
writer for `silver_agent_execution_facts`), and campaign touchpoints
(`campaign_touchpoints`). The value slots depend on both economic sources, matching what
Economic360 reads for entity and Agent subjects; a tenant with no AI execution
facts therefore reads `unknown`, never fresh. A surface's `freshnessPolicy.slots` names each slot's
`maxAgeSeconds` and the watermarked authorities it depends on; the oldest of
those watermarks decides the slot. Profile360 declares twelve slots: sessions,
communications and observed state 1 hour, risk 6 hours, relationships, agent
delegations, value and likely next states 24 hours, and location 7 days. Every
slot on every surface that reads a watermarked authority declares a slot entry
naming those authorities (at the surface default unless tiered), so the
validator-checked catalog, not the provider, decides what a slot's freshness
depends on. Every surface also declares a
`freshnessPolicy.maxAgeSeconds` default by surface type, used by slots without
a slot-specific entry: 900 seconds for Agent360, Execution360, Signals360 and
Communications360, and 86,400 seconds for every other surface. Operators override a threshold with
`EXPERIENCE360_FRESHNESS_MAX_AGE_OVERRIDES` (JSON, per surface and slot).

Current frame reads carry `fresh` or `stale` with `sourceAsOf`, `ageSeconds`
and `maxAgeSeconds`; a stale slot keeps its content and adds
`slot_freshness_stale`. A source no writer has advanced leaves the slot
`unknown` with `freshness_source_timestamp_missing`. For Silver-fed authorities
(`execution_facts`, `campaign_touchpoints`) the read watermark is the later of
the last write and the instant through which the tenant has no unprojected
events: the relay carries the `event_outbox` row id on the bus event, the
Silver fact projector stamps `silver_projected_at` once it has handled the
event, and the tenant is current through its oldest unstamped deliverable row
(or now). An idle tenant therefore stays fresh while its pipeline is healthy,
a backlog or a projection that raised holds it back, and a source never
written stays unknown. Point-in-time reads
(`asOf` set) are not judged against now. A watermark shows that the owning
writer handled data for the tenant; it does not prove upstream completeness.

## Next implementation wave (2026-11-05)

Communications360 now persists provider-thread observations atomically with
qualifying Silver messages and composes bounded provider/account/thread groups.
Exact canonical source-reference reads rejoin Silver fact and message scope
before exposing source-subject inventory. Explicit durable reply references can
produce observed target associations without synthetic acts. Canonical
Conversation membership requires a separate explicit authenticated roster join;
the writer now persists that join atomically with participant roles. Product
slots use eleven isolated namesake sections, including exact canonical message,
thread and profile routing and explicit episode/journey context. Risk remains
restricted to exact agent/source/profile paths. Historical membership, current
actor authority, causal outcomes, upstream completeness and freshness remain
unknown; bounded observations do not establish universal projection completeness.

Execution360 `tool_calls` now separately exposes bounded server-owned MCP
invocation results after exact execution, agent, principal, tool, resource,
grant, operation-time policy and time validation. The receipt path does not
depend on a `CALLED_TOOL` lifecycle edge. Both claim and evidence output retain
the canonical receipt reference; general external effects, mutations, freshness,
historical policy replay and producer coverage remain unknown. The slot and
projection remain partial.

Episode360 `timeline` now has a live validated-event semantic producer. Qualifying
classified observations with supported resolved subject types, authenticated
source namespaces, aware occurrence times, and evidence reach tenant/subject-scoped
`semantic_observation_stream` episodes through exact canonical typed links.
Unclassified, untyped, or unsupported observations remain unlinked. Complete
activity/session coverage, policy, freshness, historical completeness, and
continuity remain unknown; the slot and projection remain partial.

## Full product catalog and current partial slots

Support360 now routes ticket and conversation subjects through authenticated,
immutable canonical case mappings for all nine isolated Support-owned required
slots. Producer-to-real-registry frame tests preserve slot policy isolation.
Journey context ingestion can produce the exact episode/event relation under
the episode-engine flag. This closes those mapping and producer paths, not
mapped-subject Risk routing or full Support360 completion; upstream history,
freshness, conversation-exclusive membership, and business outcomes remain
unverified.

The count below is from required slots with `partialImplementationReason` in
the registry on this branch. The other 56 required slots have no partial flag;
that fact alone is **not** a runtime completion finding. Every surface has at
least one explicitly partial required slot, so **0 of 18 surfaces** meet the
full backend contract today.

| Surface | Required | Explicitly partial | Partial required slots |
|---|---:|---:|---|
| Agent360 | 11 | 6 | capabilities, delegation_chain, evidence_trace, owner_delegator, policy_boundary, risk_summary |
| Execution360 | 11 | 7 | approval_chain, authority_check, evidence_trace, execution_summary, latency_cost, risk_events, tool_calls |
| Episode360 | 11 | 7 | agent_handoffs, attribution_links, communications, conversion_events, risk_flags, timeline, touchpoints |
| Profile360 | 13 | 9 | agent_delegations, communications, likely_next_states, location_temporal, relationships, risk_summary, session_history, syndicates, value_summary |
| Identity360 | 10 | 2 | namespace_map, wallets |
| Journey360 | 11 | 9 | agent_interventions, attribution, communications, conversions, dropoffs, episodes, journey_summary, recommended_actions, stages |
| Communications360 | 11 | 8 | agent_authorship, journey_links, participants, policy_state, profile_links, response_events, risk_flags, thread_summary |
| Risk360 | 12 | 12 | agent_amplification, anomaly_events, audit_history, evidence_trace, financial_contagion, interventions, poisoning_evidence, policy_flags, propagation_paths, risk_summary, social_contagion, source_trust |
| Value360 | 11 | 11 | attribution_credits, confidence, conversion_inventory, evidence_trace, financial_risk, ltv, reconciliation, revenue_events, value_summary, web2_value, web3_value |
| Social360 | 10 | 7 | influence_paths, multi_hop_paths, propagation, risk_edges, social_contagion, syndicates, trust_edges |
| Campaign360 | 11 | 6 | anomalies, cohorts_syndicates, conversions, performance, signal_sources, source_classification |
| Signals360 | 10 | 10 | campaign_links, classification, evidence_trace, freshness, linked_entities, normalization, quality, risk_flags, signal_summary, source_inventory |
| Account360 | 11 | 9 | agents, communications, contracts, journeys, members, profiles, relationships, risk, value |
| Location360 | 11 | 8 | activity_density, campaigns, journeys, normalization, profiles, risk, timezone, value |
| Workflow360 | 11 | 8 | actions, actors, agent_steps, approvals, outcomes, risk, triggers, workflow_summary |
| Memory360 | 10 | 4 | cards, embeddings_meta, memories, policy_state |
| Commerce360 | 11 | 7 | availability_price, cart_checkout, catalog_links, exposures, intent, product_offer_summary, risk |
| Support360 | 10 | 10 | agents, callbacks, case_summary, conversation_history, evidence_trace, journey_links, participants, resolution, risk, sla |

Communications360 response events also expose explicit `In-Reply-To` associations
through bounded exact tenant/provider/account/thread Silver target reads. Only
unique evidence-backed targets no later than the reply are admitted; malformed,
mixed-scope, self-referencing, ambiguous or truncated reads remain unknown. This
provider-reported association does not establish identity, authority, causal
response outcomes, complete history or freshness.

No slots declare unbound canonical authority references after the exact
Profile360 adjudication/evaluation, MCP resource-read and scoped Value governance
bindings. This is authority-path coverage, not complete product implementation
or proof of every claim an authority could support. Profile360 `likely_next_states`
binds `outcome_facts` through policy-authorized v1 churn/retention adjudications
and `model_governance` through exact-artifact evaluations whose sample manifests
and metrics are validated and recomputed by the reader. Universal calibration,
model applicability, current consent and complete coverage remain unproven;
`modelCalibrationVerified` remains false. Journey360 and Risk360 bind the actions authority
through persisted dispatch authorization and credential-bound Jira resource
read-back. The supported verification checks the provider site, requested payload,
tenant, subject, intent, job, receipt and policy decision. Other providers remain
unverified; neither slot is complete, and business outcomes, producer coverage,
historical replay and freshness are not established by resource existence.
Value360 can expose a recorded check of attribution run configuration lineage,
an authenticated run-bound model approval, and a reproducible bounded evaluation
of credit touchpoint temporal eligibility. Temporal eligibility does not
calibrate model-reported confidence or establish causal attribution or correct
credit weights. Its governance reference binds provenance and governed model use
through exact approval and validation evidence, not confidence calibration.
Calibration remains unvalidated. Campaign360
`signal_sources` now binds exact gateway-admitted SDK Bronze observations and
current touchpoint classification revisions to touchpoint-linked canonical
events; broader source-fact producer coverage remains unknown. Agent360 `risk_summary` exposes its exact canonical Agent identity
join before policy-scoped Risk360 and Social360 reads. Social risk-context
correlations require consent and shared risk-signal evidence; causality,
contagion, coverage, and freshness remain unknown.
Signals360 `quality` binds exact tenant/site installation status only when an
accepted SDK observation carries the authenticated server-stamped site
namespace. `source_inventory` also resolves the exact current site registration
as a source fact for that namespace. Event-time status, fleet health, and
source reliability remain unknown. Workflow360 `actions` preserves the exact
tenant Tool vertex evidence for admitted execution-linked call edges. Under
slot policy it may also expose the linked execution's recorded executor result
and an exact current approved resource. Historical server-owned public HTTPS MCP
invocation receipts bind the actions reference for Workflow360 and Agent360
capabilities. Aether stopped invoking MCP tools and reading MCP resources for
agents under ADR-012, so no new receipts are produced; the ones written by the
retired invocation route stay readable. That route required write and dispatch
permissions, an exact running agent execution, an enabled observed tool, and a
current exact invoke grant checked again after MCP initialization, and its
immutable completion receipts bind the principal, tenant, agent, execution, tool,
workflow, policy, grant interval and provider result. Handshake failures do not
prove invocation. Readers reject ambiguous, cross-scope, out-of-window and
out-of-grant evidence. Dedicated resource-read grants and operation-time policy
checks also bind the resources authority through bounded, paginated MCP
`resources/list` and `resources/read` operations and exact immutable receipts.
Agent360 joins these receipts to executions; Workflow360 requires an authorized
run-linked read. Successful content must match its exact URI and digest.
Resource mutation, independent effects, historical replay, freshness and complete
producer coverage remain unknown. Agent360 `capabilities` resolves
observed MCP catalog tool identity only for an exact tenant/provider/server/tool
tuple. For a complete canonical grant read, it also exposes the exact recorded
invoke action and capability or server resource with delegation evidence;
ambiguous grant scopes fail closed. It also exposes bounded persisted
`capability.invoke` evaluations with exact Agent, capability, grant, result,
and time. Those evaluations alone do not bind to observed MCP calls or establish
current effective authority. Separately joined server-owned invocation receipts
prove only the exact supported invocation and provider-reported result, not a
resource operation or independent external effect. Credentialed/private MCP
endpoints, standing authorization, freshness and full producer coverage remain
unsupported or unknown. The slot
remains partial. Support360 `sla` now joins an operator-registered source policy revision
to an exact case timer and target. `active_elapsed_v1` compares explicit complete
start/pause/resume/stop sequences with that target, excluding pauses and retaining
sequence evidence. This is locally measured timer semantics, not an authenticated
upstream breach. Historical applicability, source completeness, and freshness
remain unknown.
Support-owned required slots select isolated `support_<slot_id>` sections after
frame policy, preserving structured bounded observations without reading denied
sibling authorities. Lifecycle scope and case message provider identity are
revalidated. Risk keeps its independent Risk360 binding; ticket/conversation case
joins, upstream history completeness, and independent business outcomes remain
unsupported.
Campaign360 `cohorts_syndicates` can join an explicit campaign population link
to a current exact cluster definition and consent-scoped cluster or cohort
memberships backed by graph-ledger replay. A policy-authorized bounded graph
read exposes current observed FOLLOWS edges between linked members with analytics
consent receipts and relationship evidence. Roster completeness, other predicates,
syndicates, historical membership, and freshness remain unknown. Journey and Risk
can expose an exact caller-associated agent lifecycle request after slot policy.
The request can include its matching, tenant-scoped, time-checked recorded delegation decision;
current authorization, dispatch and external effect remain unverified. Journey360
and Risk360 dispatch reads also require the persisted tenant `action.dispatch`
policy decision for the exact action before dispatch creation. Risk360 also
rejects a permission decision evaluated before the associated risk decision's
recorded, observed, or effective time. These dispatch associations are
caller-supplied links; the permission record is not a canonical producer for
tool results or resource operations. Connector execution, external effect,
independent outcome verification, complete dispatch producer coverage, and
freshness remain unknown. Workflow approval decisions can
carry a recorded human permission check and the matching request-time agent
delegation decision joined to its current grant. Workflow-wide coverage,
historical policy replay, and current authorization remain unknown.
Profile360 `likely_next_states` rechecks the recorded inference decision against
the tenant, actor, model, subject, policy version, and decision time; session
models also require the exact current session identity binding. A current
artifact-reported calibration metric can be shown with unknown dataset and
evaluation scope. Explicit prediction-ID and versioned-label-contract outcome
links may be shown as reported associations after separate outcomes-domain
policy authorization and exact tenant, subject, and prediction-validity-time
checks; they do not establish prediction correctness. Current consent,
historical identity state, independently validated calibration, complete
outcome coverage, and outcome verification remain unproven.
Campaign360 `anomalies` and Location360 `risk` bind bounded exact Risk360
assessment reads, while producer coverage and whole-slot completeness remain
unknown. Their exact
authority names and the limitation of every partial slot live in the registry;
those fields are the implementation checklist, not the table alone.

## Implementation order

1. **Close exact reads already backed by canonical records.** Join by tenant,
   typed subject, stable source ID, and evidence; bound the read and reject
   ambiguity. Journey360 attribution now resolves recorded conversion and
   touchpoint IDs only to eligible current rows, while run-time state, policy,
   freshness, full coverage, and causality remain unknown. Signals360 now
   joins bounded Silver semantic model-output metadata only when the exact
   tenant event, backend-stamped namespace, type, time, and evidence agree;
   derived labels and semantic correctness remain unknown.
2. **Build missing owning producers and immutable history.** Agent action and
   resource entitlement receipts, workflow-wide approval/action evidence,
   support episode association, campaign source facts, installation health,
   risk propagation observations, and value calibration must be written by
   their canonical owners before their 360 slots can claim coverage.
3. **Apply cross-cutting proof per slot.** Resolve actor identity and delegation
   at event time, evaluate applicable consent and policy with receipts, expose
   source watermarks and bounded population completeness, and substantiate
   outcome claims independently. Keep unsupported historical or causal claims
   explicitly unknown.
4. **Verify each full surface contract.** Exercise tenant isolation, missing
   source, contradictory evidence, temporal replay, policy denial, redaction,
   pagination, and freshness cases before clearing a partial flag. Reconcile
   the product catalog, provider output, and generated contract together.

The checked-in backend source of truth is
`docs/reference/source-of-truth/AETHER_360_BACKEND_SINGLE_SOURCE_OF_TRUTH.md`.
The supplemental architectural buildout blueprint is under
`docs/archive/360-blueprint/`. This page tracks backend delivery; it does not
claim that all original blueprint capabilities are implemented.
