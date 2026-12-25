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
  "packages/shared/contracts/intelligence-projection-registry.json": "sha256:08b965375acaa58c7ec72b606322cf9fe488a65040b13636a57b231546ba7e97"
---

# 360 System Blueprint

## Authority and scope

The product catalog in `packages/shared/contracts/intelligence-projection-registry.json`
defines **19 backend 360 surfaces** and **205 required domain slots**. The
technical projection registry has 25 projection implementations and is a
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
writer for `silver_agent_execution_facts`), campaign touchpoints
(`campaign_touchpoints`), Commerce360 product and offer catalog revisions
(`commerce_product_offer_graph`), and journey versions (`journeys`). The catalog
and journey watermarks let Commerce360 `product_offer_summary` and
`catalog_links` and Journey360 `journey_summary` evaluate freshness instead of
reading it as unconfigured. The value slots depend on both economic sources, matching what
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
`unknown` with `freshness_source_timestamp_missing`; a watermark dated more
than 60 seconds after the evaluation instant also leaves it `unknown`
(`freshness_not_evaluated`, with that `sourceAsOf`), never `fresh`. For Silver-fed authorities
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
historical policy replay and producer coverage remain unknown. These are
disclosed limitations of the slot, not a build gap.

Episode360 `timeline` now has a live validated-event semantic producer. Qualifying
classified observations with supported resolved subject types, authenticated
source namespaces, aware occurrence times, and evidence reach tenant/subject-scoped
`semantic_observation_stream` episodes through exact canonical typed links.
Unclassified, untyped, or unsupported observations remain unlinked. Complete
activity/session coverage, policy, freshness, historical completeness, and
continuity remain unknown; these are disclosed limitations of the slot. The
timeline section follows the episode read (available when the episode records
are read completely) instead of being fixed at degraded. Episode subject graph
context uses the ledger replay's completeness watermark: when the replay read
the tenant's whole mutation ledger, observed relationships are complete through
that ledger offset. With the episode engine on in staging, the seeded agentic
journey proves Episode360 `episode_summary`, `evidence_trace` and `timeline`.

The same ledger completeness watermark now reaches Relationship360 and
Account360. Relationship360 sections report `complete_through_mutation_ledger`
coverage (and read available, or empty when nothing is recorded) when the
replay read the tenant's whole ledger, and Profile360 accepts that coverage on
its nested relationship read. Account360's member roster is complete when the
tenant MEMBER_OF graph scan is not truncated, the whole ledger is read, and
every membership live in the ledger is a verified member; the members and
agents slots then read available, and a slot with a build gap is never lifted.
Account360 `agents` and `relationships` lose their build gaps (roster and
replay completeness are now provable through the ledger).

## Full product catalog and current partial slots

Support360 now routes ticket and conversation subjects through authenticated,
immutable canonical case mappings for all nine isolated Support-owned required
slots. Producer-to-real-registry frame tests preserve slot policy isolation.
Journey context ingestion can produce the exact episode/event relation under
the episode-engine flag. This closes those mapping and producer paths, not
mapped-subject Risk routing or full Support360 completion; upstream history,
freshness, conversation-exclusive membership, and business outcomes remain
unverified.

Each required slot's stated limits are split in the registry. A
`partialImplementationReason` names a **build gap**: something not yet built,
connected or configured, without which the slot cannot render its core claim;
the frame runtime caps that slot at degraded (`slot_partial_implementation`).
`disclosedLimitations` bound evidence the slot does render correctly
(completeness, history, causality, coverage); they are returned on every read
(`slot_disclosed_limitations`) and never cap the slot, whose state then follows
its real data, evidence and policy. Freshness is reported per slot and does not
cap it either.

Disclosures also never stop a frame being `ready`: the frame state counts only
blocking reason codes, so a slot whose only codes are its disclosed limitations
is complete. A slot with no binding or direct provider for the requested subject
kind is `not_applicable` (`slot_not_applicable_to_subject_kind`), not unknown,
and is left out of frame readiness; the generated 360 surface catalog lists,
per surface and subject kind, which slots apply. A slot is judged on its own
bound sections, so its state is the same whether it is read in the full frame
or on its own (`tests/unit/test_experience360_slot_consistency.py` checks every
surface, subject and slot). Value 360 `temporal_context` is bound to Temporal
360 for `entity` subjects, the only kind both serve. Support 360
`support_communications` declares every authority its provider cites
(`support_cases`, `identity`, `episode_facts`, `provider_connections` beside
`communication_facts` and `evidence`).

Slot quality is evaluated from the evidence the slot carries when no caller
supplies it: `adequate` when the slot is available with provenance and
evidence, every claim is evidence-backed and no blocking reason applies
(disclosures and freshness are reported on their own); `partial` when it is
degraded, a claim lacks evidence or a blocking reason applies; `insufficient`
without evidence or provenance; `not_applicable` for empty or inapplicable
slots. No confidence score is invented.

Availability is not permission to act. `POST
/v1/experience360/frames/eligibility` composes the frame through the same
governed path and reports, for each slot an intended action depends on, what an
agent may do with it (`shared/intelligence_projections/action_eligibility.py`):
use it; validate first (quality not established); refresh first (stale or
freshness unknown); use verified inputs only (partial or degraded); stop
(conflicted); do not infer (unknown or missing); do not retry (not applicable);
do not use (suppressed or policy not allowing use). A consequential action is
eligible only when every slot it depends on is usable.

Clients enforce the frame contract on receipt: the web app
(`features/experience-frame/frame-contract.ts`) and the Access Kit
(`src/experience360.mjs`) reject a frame for another surface or subject, with a
slot repeated, unrequested, outside the catalog or missing, with an invalid or
mismatched `generatedAt`/`asOf`, with a slot called fresh from a future source,
`ready` with an unusable required slot, or with content in a withheld slot or a
policy-withheld slot left unsuppressed. Both run the same cases,
`tests/fixtures/experience360/frame-contract-cases.json`, which hold real frames
of every surface and subject (generated and checked by
`services/api/tests/unit/test_experience360_frame_contract_fixture.py`) and one
breach per rule with its exact codes.

Of 205 required slots, 2 carry a build gap and 147 carry only
disclosed limitations. A slot without a build gap is not thereby complete: it
counts as accepted only when a seeded public-route scenario reads it available
with evidence (the WO-08 slot acceptance ledger). The other **18
surfaces** have no build gap today. Choice360 has two: no source records that a
tracked agent replaced one option with another, or that a request was fulfilled.

| Surface | Required | Build gaps | Slots with a build gap | Disclosure only |
|---|---:|---:|---|---:|
| Agent360 | 11 | 0 | none | 6 |
| Execution360 | 11 | 0 | none | 7 |
| Episode360 | 11 | 0 | none | 7 |
| Profile360 | 13 | 0 | none | 9 |
| Identity360 | 10 | 0 | none | 2 |
| Journey360 | 11 | 0 | none | 9 |
| Communications360 | 11 | 0 | none | 8 |
| Risk360 | 12 | 0 | none | 12 |
| Value360 | 11 | 0 | none | 11 |
| Social360 | 10 | 0 | none | 7 |
| Campaign360 | 11 | 0 | none | 6 |
| Signals360 | 10 | 0 | none | 10 |
| Account360 | 11 | 0 | none | 9 |
| Location360 | 11 | 0 | none | 8 |
| Workflow360 | 11 | 0 | none | 8 |
| Memory360 | 10 | 0 | none | 4 |
| Commerce360 | 11 | 0 | none | 7 |
| Support360 | 10 | 0 | none | 10 |
| Choice360 | 9 | 2 | `replaced`, `fulfilled` | 7 |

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
unsupported or unknown; the slot discloses these limits rather than carrying a
build gap. Support360 `sla` now joins an operator-registered source policy revision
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
