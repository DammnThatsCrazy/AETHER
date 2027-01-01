---
title: Decision & Outcome Intelligence
slug: ai/decision-outcome-intelligence
section: architecture
visibility: I
audience: [architect, dev-senior, ops]
status: beta
since_version: 0.1.0
source_files: [services/api/intelligence/intelligence/decision_models.py, services/api/intelligence/intelligence/ooda_engine.py, services/api/intelligence/intelligence/recommendation_families.py, services/api/intelligence/intelligence/outcome_ledger.py, services/api/intelligence/intelligence/lineage.py, services/api/intelligence/intelligence/routes.py, services/api/intelligence/intelligence/repositories.py, services/api/config/settings.py]
flags: [AETHER_RECOMMENDATIONS_ENABLED, AETHER_DECISION_RECORDS_ENABLED, AETHER_OUTCOME_FEEDBACK_ENABLED, AETHER_PLAYBOOKS_ENABLED, AETHER_RECOMMENDATION_CONFIDENCE_THRESHOLD]
related: [architecture/intelligence-graph, ai/recommendation-families, ai/investigation-workspace, operations/cicd]
canonical_owner: platform@aether
estimated_read_minutes: 6
toc_depth: 3
reviewed_source_commits:
  - {commit: "08d841b66", reason: "Reviewed 33f94fd1a..08d841b66 (agent sessions import, merged from development): settings.py adds the default-off AgentSessionImportConfig, main.py mounts /v1/agent-sessions only with AGENT_SESSION_IMPORT_ENABLED (development only; off in the staging and production flag files), and the route registry and service classification list it as experimental intake. Nothing this document describes changes."}
source_hashes:
  "services/api/config/settings.py": "sha256:d50e7b5b4159cef90baa88c5e55a3dc09c80e347561ed54adde1de9897afb428"
  "services/api/intelligence/intelligence/decision_models.py": "sha256:2009bb35ad702c39966fc04bf37bba675ebf6f60f3031cb00f267d3e6d14c64f"
  "services/api/intelligence/intelligence/lineage.py": "sha256:4f1e4c163e35c4aae9a4bc2365aebb2efff54ecb71754274f06c3de2bba0bd17"
  "services/api/intelligence/intelligence/ooda_engine.py": "sha256:e029e43ee23fe742c4ad33a5023e5b04d66e2003a3b655ab177d4567747b92de"
  "services/api/intelligence/intelligence/outcome_ledger.py": "sha256:dd5db767c304ca1a41d3384f84b56974e49ee96e8f9e750fe3f6fdf1dd19a91a"
  "services/api/intelligence/intelligence/recommendation_families.py": "sha256:1d4ef3823c50ca7cd13617c779fb0c83266dd9d57f1b61e4f819f8c820b5bb6a"
  "services/api/intelligence/intelligence/repositories.py": "sha256:89fc229eeb1b7dd12ced0bc8cc50ab8413277a2ca0e2d8e396b8c088f07c3e07"
  "services/api/intelligence/intelligence/routes.py": "sha256:95e488553dc4ca3a06a3a0becc68522e74a09179d43a2d44b218ccf84c9ec6ed"
---
# Decision & Outcome Intelligence

Aether extends the existing intelligence graph into a graph-native OODA loop: **Observe → Orient → Recommend → Decide → Act → Learn**. This is not a separate decision-engine product or parallel application layer; it is an additive extension of the existing SDK ingestion, profile, intelligence, graph, event, approval, action, and observability patterns.

## OODA loop

1. **Observe**: SDK events, provider connectors, lake ingestion, graph mutations, and event pipelines continue to provide the observed state. Canonical SDK event contracts remain unchanged.
2. **Orient**: Intelligence, Profile360, attribution, fraud, behavioral, population, ML, trust, and economic state outputs are reused as orientation signals.
3. **Recommend**: The intelligence service generates ranked recommendations from deterministic graph rules, existing ML outputs, graph relevance, attribution confidence, economic expected value, risk, freshness, and governance penalties.
4. **Decide**: Decision records capture human/tenant choices. Approval, rejection, deferral, and escalation are explicit records and do not imply autonomous irreversible execution.
5. **Act**: Actions are logged with actor type, integration/system, economic payload, and authorization metadata. Critical or irreversible actions require human approval.
6. **Learn**: Outcomes link back to actions, decisions, recommendations, entities, and graph evidence. Confidence deltas feed future recommendation scoring.

## Recommendation lifecycle

`generated → viewed → decided → outcome_observed → confidence_updated`.
Recommendations include evidence, confidence decomposition, required approval level, policy/governance flags, graph snapshot id, and data freshness. When a recommendation is promoted from a comparison finding, optional `finding_id` and `investigation_id` provenance links are carried onto the decision, planned action/dispatch, and observed outcome records so the full loop remains traceable.

Action dispatch also persists an `action.dispatch` policy decision with the
durable dispatch. A successful record is bound to its dispatch ID, tenant,
authenticated principal, selected action, target, elevation and approval
context, and Journey or Risk association record. Journey360 and Risk360 rejoin
and validate those exact fields, as well as requiring policy evaluation to
precede delivery. For idempotent dispatches, an `authorization_pending`
reservation is claimed atomically before policy persistence. A persistence
failure returns it to the retryable pending state, preserving the dispatch ID;
only the successful claimant can proceed to delivery. This records the application permission decision; it
does not prove event-time authority, connector execution, or an external effect.

## Graph relationships

Additive OODA edges:

- `entity -> HAS_RECOMMENDATION -> recommendation`
- `recommendation -> SUPPORTED_BY -> event/entity/edge/profile signal`
- `recommendation -> SELECTED_BY -> decision`
- `decision -> EXECUTED_AS -> action`
- `action -> PRODUCED -> outcome`
- `outcome -> UPDATES_CONFIDENCE_FOR -> recommendation`

## Governance constraints

- Tenant isolation is enforced at repository filters and record lookups.
- Consent, policy flags, explanation requirements, freshness indicators, and approval levels are embedded in recommendation records.
- Human-in-the-loop approval is preserved for elevated, critical, irreversible, or low-confidence actions.
- Kyber observability uses aggregate health metrics and must not expose tenant-private intelligence across tenants.

Dispatch and graph safeguards are part of this same OODA authority. Graph
neighbours are filtered by the authenticated tenant before result limits are
applied (both `tenantId` and legacy `tenant_id` markers are normalized;
unattributed vertices are not a wildcard). An optional action idempotency key
is reserved before any connector call, and a missing adapter leaves an
auditable queued plan rather than claiming an external effect. Delivered
receipts must contain real provider evidence; simulation-shaped receipts are
not accepted. Journey360 and Risk360 can join a dispatch to canonical worker
delivery evidence, including provider receipts and signature-verified,
receipt-bound callbacks. Tenant-submitted outcome events remain
`caller_asserted`; neither those events nor a provider delivery record changes
the projection's external-effect state from `not_independently_verified`.

## Tenant vs Kyber responsibilities

- **Aether tenant app**: shows recommendation cards, evidence, decision drawer,
  entity recommendations, outcome history, and playbook controls for the current
  tenant. Approval records the authenticated actor and creates a separate
  durable `planned` action; it does not dispatch an external effect. Dispatch
  remains a later explicit operation requiring a configured tenant target and
  the applicable policy/approval checks.
- **Kyber operator console**: shows aggregate system health, volume, approval/rejection rates, outcome capture rate, confidence drift, playbook performance, and stale loops.

## API examples

- `POST /v1/intelligence/recommendations/preview` — read-only recommendation preview; does not persist rows, mutate graph edges, or emit lifecycle events.
- `POST /v1/intelligence/recommendations/generate` — write-scoped persisted generation; persists the recommendation, mutates graph edges, and emits lifecycle events.
- `GET /v1/intelligence/recommendations`
- `GET /v1/intelligence/recommendations/{id}`
- `GET /v1/intelligence/recommendations/{id}/investigation`
- `GET /v1/intelligence/recommendations/{id}/lineage` — the loop as layered stages (below)
- `POST /v1/intelligence/recommendations/{id}/decision`
- `POST /v1/intelligence/actions`
- `POST /v1/intelligence/actions/{id}/outcome`
- `GET /v1/intelligence/outcomes`
- `GET /v1/intelligence/outcome-ledger`
- `GET /v1/intelligence/outcome-ledger/summary`
- `GET /v1/intelligence/outcome-ledger/by-recommendation-type`
- `GET /v1/intelligence/outcome-ledger/by-playbook`
- `GET /v1/intelligence/recommendations/{id}/investigation`
- `GET /v1/profile/{entity_id}/recommendations`
- `GET /v1/profile/{entity_id}/outcomes`
- `GET /v1/profile/{entity_id}/outcome-ledger`
- `GET /v1/intelligence/playbooks`
- `POST /v1/intelligence/playbooks`
- `POST /v1/intelligence/playbooks/{id}/run`

## Lineage: observed apart from inferred

`GET /v1/intelligence/recommendations/{id}/lineage`
(`intelligence/intelligence/lineage.py`, `lineage/v1`, `read`) lays one
recommendation's stored loop out as stages. Each stage has one layer, one
claim and the stages it was derived from (`derived_from`). Stage ids are
unique: an evidence stage is keyed by its `evidence_id` (several findings can
cite one source reference, such as every finding of one AI-efficiency
detector) and keeps its `source_id` as a field; a place several cited events
happened at is one `geographic_context` stage derived from each of them. A reader can so follow an outcome back to
the facts it rests on:

| Layer | Comes from | Claim |
|---|---|---|
| `observed_fact` | `event` evidence | `observed` |
| `resolved_context` | `entity`, `edge`, `policy` evidence; the cited event's stored actor block | `resolved` |
| `geographic_context` | the location facts the cited event was recorded into (`facts_for_observation`: kept across later observations of the same place, superseded ones included, revoked ones never), as `LocationFact` stores them: role, subject type, the place or region it resolved to (name, type, country), jurisdiction, precision, provider and confidence | `resolved` |
| `economic_outcome` | `economic_state` evidence | `observed`, unless the evidence states a more cautious `claim` (an AI-efficiency detector's estimated savings is `inferred`) |
| `behavioral_inference` | `profile_signal`, `ml_prediction`, `attribution_path` evidence; the originating finding | `inferred` |
| `recommendation` | the recommendation | `recommended` |
| `authorized_action` | decisions (`authorized` when approved, else their status), actions and dispatches (`executed` once run or delivered) | as stored |
| `measured_outcome` | outcome observations, with label, value, window and provenance | `measured` |

An inference keeps its claim however many stages cite it: the lineage never
turns a pattern into a fact. `integrity` lists where the stored loop breaks
the order, as `violation`s: `recommendation_without_observed_evidence`,
`evidence_after_recommendation`, `decision_before_recommendation`,
`action_without_approved_decision`, `action_before_decision`,
`outcome_on_unexecuted_action`, `outcome_window_before_action` (judged against
when the action first ran: its earliest dispatch that ran, else its
creation) and
`outcome_without_known_action`; `stale_evidence` is a `warning`. A partial read
cannot prove an absence: when decisions or actions were cut, an outcome whose
action was not read is the warning `outcome_action_unresolved`, and when
dispatches may be unread, an outcome on an action not seen running is the
warning `outcome_action_run_unresolved`, not a violation.
`summary.consistent` is false when any violation exists. Evidence may carry
its own `claim`, which can make its source type's claim more cautious but
never stronger, so an estimate cannot satisfy the observed-evidence check.
Each collection is read up to 100 rows in all (actions across every
decision, dispatches across every kept action: reads stop once the budget is
spent) and at most 25 cited events are resolved, with a probe past each;
`completeness` names what was cut. The route only reads: it adds
no facts and changes no record.

The web app's recommendation investigation (Decision intelligence feed)
shows the lineage under "Lineage: observed to measured": every layer in order,
an empty layer as "Nothing recorded in this layer", each stage with its
claim and how many stages it came from, each order break on the stage it
names, and a partial-read notice when a collection was cut short. A failed
read says the lineage is unavailable rather than showing an empty chain.

## Outcome Ledger

The Outcome Ledger makes the loop commercially legible for tenants. It answers what was recommended, what was decided, what action was taken, what outcome happened, what value was created, whether confidence improved, and which loops are stale, incomplete, or failed. Ledger APIs are read-only and are derived from existing OODA repositories; they do not create a separate product layer.

## Feature flags

Decision and outcome intelligence flags default to disabled so tenants and operators can roll the loop out gradually:

- `AETHER_RECOMMENDATIONS_ENABLED`
- `AETHER_DECISION_RECORDS_ENABLED`
- `AETHER_OUTCOME_FEEDBACK_ENABLED`
- `AETHER_PLAYBOOKS_ENABLED`
- `AETHER_RECOMMENDATION_CONFIDENCE_THRESHOLD`

## Migration notes

The implementation is additive: JSONB-backed repositories auto-create tables in production and share in-memory stores in local/test mode. Existing APIs are not removed. SDK contracts are extended through shared optional types rather than changing canonical event ingestion contracts.

## Expansion surfaces

- **Recommendation families**: `RecommendationFamilyRegistry` routes generation to retention, expansion, fraud review, attribution optimization, journey optimization, agent governance, rewards optimization, and operational failure strategies. Families own detection, scoring, candidate actions, evidence, governance, suppression reasons, and emitted recommendation shape.
- **Outcome ledger**: tenant-scoped aggregations expose value created, value pending, outcome capture rate, confidence deltas, stale loops, incomplete loops, failed loops, and value by recommendation type/playbook/entity.
- **Investigation workspace**: recommendation investigation responses include recommendation details, confidence breakdown, evidence, graph context, related events, attribution path, candidate actions, decision/action/outcome history, governance flags, data freshness, and suppression explanation.
- **Playbooks**: templates convert repeated recommendation loops into governed operational assets with trigger conditions, family mappings, candidate actions, approval thresholds, outcome mappings, ROI aggregation, and stale run detection.
- **Kyber strategic observability**: `/v1/admin/kyber/*` endpoints expose aggregate health, outcome capture, playbook performance, confidence drift, vertical solution signals, and expansion opportunities for internal operators without exposing raw cross-tenant intelligence.
- **Integration actions**: Slack, webhook, CRM task, marketing automation, and ticketing placeholders can be logged as auditable `ActionFeedback` records after required approval checks.

## Rollout and migration notes

Feature flags continue to default disabled. Existing recommendation APIs remain present, but persistence is now behind `write` permission: tenants should call preview for read-only analyst exploration and generate only when they intend to create an auditable graph-native recommendation record. Existing outcome/recommendation mismatch protection, approved-decision action constraints, and elevated/critical approval metadata requirements remain enforced.

## Enterprise packaging and audit exports

Decision records now feed tenant-scoped audit exports and Kyber solution package readiness. Exports preserve actor, approval, selected/rejected action, reason/comment, and timestamp evidence without exposing cross-tenant data. See `docs/operations/AUDIT-EXPORTS.md` and `docs/product/SOLUTION-PACKAGES.md`.

Decision actor identity is derived from the authenticated tenant principal on
the server. The compatibility request field cannot override audit identity.

## Fraud Intelligence Configuration

`FraudIntelligenceConfig` was added to `config/settings.py` alongside the existing intelligence config dataclasses. It follows the same `_env_bool` / `_env_float` / `_env_int` pattern:

| Flag | Default | Purpose |
|------|---------|---------|
| `FEATURE_FRAUD_NETWORKS` | `False` | Enable fraud network clustering service |
| `FEATURE_FLOW_TRACE` | `False` | Enable flow-of-funds BFS traversal |
| `FEATURE_RISK_OVERLAYS` | `False` | Enable Cytoscape risk overlay generation |
| `AETHER_PATTERN_DISCOVERY_ENABLED` | `False` | Enable discovery of unknown patterns, surfaced automatically and reviewable (`docs/architecture/PATTERN-DISCOVERY.md`) |
| `FRAUD_NETWORK_MAX_DEPTH` | `4` | Maximum graph traversal depth for clustering |
| `FLOW_TRACE_MAX_HOPS` | `10` | Maximum BFS hops for flow-of-funds trace |

These flags are independent of the decision/outcome intelligence flags and have no effect on recommendation or playbook behavior.

The [outcome ledger](OUTCOME-LEDGER.md) checks a recommendation against its
observed post-action value only when identity, approval, execution, time
window, measure and currency align. The comparison is descriptive.

To approve an additive claim, carry the same `expected_window` and
`value_aggregation` of `sum` on the selected action. A partial window,
overlapping observations or several executions leave the comparison unknown.
