---
title: Outcome Ledger
slug: ai/outcome-ledger
section: architecture
visibility: I
audience: [architect, dev-senior, ops, buyer]
status: beta
since_version: 0.1.0
source_files: [services/api/intelligence/intelligence/outcome_ledger.py, services/api/intelligence/intelligence/routes.py, services/api/identity/profile/routes.py]
flags: [AETHER_RECOMMENDATIONS_ENABLED, AETHER_DECISION_RECORDS_ENABLED, AETHER_OUTCOME_FEEDBACK_ENABLED]
related: [ai/decision-outcome-intelligence]
canonical_owner: platform@aether
estimated_read_minutes: 5
toc_depth: 3
source_hashes:
  "services/api/identity/profile/routes.py": "sha256:bc98e315d2b6fb05fdee13f973834b71f99ed6ecf55c74ad30957192e6a795fd"
  "services/api/intelligence/intelligence/outcome_ledger.py": "sha256:dd5db767c304ca1a41d3384f84b56974e49ee96e8f9e750fe3f6fdf1dd19a91a"
  "services/api/intelligence/intelligence/routes.py": "sha256:95e488553dc4ca3a06a3a0becc68522e74a09179d43a2d44b218ccf84c9ec6ed"
---
# Outcome Ledger

The Outcome Ledger turns graph-native OODA records into tenant-visible ROI without creating a separate product layer. It aggregates recommendations, decisions, actions, outcomes, and confidence feedback using tenant-scoped repositories.

## APIs

- `GET /v1/intelligence/outcome-ledger`
- `GET /v1/intelligence/outcome-ledger/summary`
- `GET /v1/intelligence/outcome-ledger/by-recommendation-type`
- `GET /v1/intelligence/outcome-ledger/by-playbook`
- `GET /v1/profile/{entity_id}/outcome-ledger`

For one recommendation's own chain, with each record marked observed,
inferred, authorized or measured, see
`GET /v1/intelligence/recommendations/{id}/lineage` (DECISION-OUTCOME-INTELLIGENCE).

## Calculations

The ledger reports recommendations generated and viewed, decisions recorded, actions logged, outcomes observed, success/failure/neutral rates, expected value, observed value, value by recommendation type, value by playbook, value by entity, confidence deltas, outcome capture rate, stale loops, incomplete loops, and failed loops.

Action and graph evidence remains tenant-safe at the boundary: graph
neighbours are filtered before aggregation limits, and an action dispatch is
reserved idempotently before a connector can be called. A queued plan or a
failed connector is represented as such; the ledger does not turn it into an
observed delivery or fabricate provider evidence. Outcome observations retain
their source provenance: tenant-submitted delivery outcome events are
`caller_asserted`, while provider callback events are eligible for verified
callback evidence only after signature verification and exact receipt/resource
binding. A provider receipt or verified callback still does not establish an
independently verified external effect.

Every collection is read up to a limit (500 by default, the `limit` query
parameter on `GET /v1/intelligence/outcome-ledger`) with a one-row probe past
it. That route returns a `completeness` block: `limit`, `complete`, and a
per-collection `truncated` map. When `complete` is false the totals, rankings
and rates cover only the first `limit` rows of the truncated collections, and
the tenant Value page says so instead of presenting them as the whole ledger.

Outcome observations retain optional finding and investigation provenance when
they originate from a finding-backed loop, while aggregation continues to use
the existing recommendation/action/outcome repositories.

## Governance and rollout

The ledger is read-only and requires tenant `read` permission. It does not mutate graph records or emit lifecycle events. Feature flags remain disabled by default for gradual rollout.


## Value review and EBR inputs

Outcome Ledger metrics now feed tenant Value Review, customer health, expansion scoring, renewal risk scoring, and EBR generation. Commercial claims should reference observed outcomes and distinguish expected, pending, and observed value.

### Comparing observed and expected value

Each item carries `claim_comparison`. An observation must match the subject,
action, tenant, outcome type and currency of an approved, executed action.
The observation window must follow execution and finish by measurement time.
If either action specifies a window, the two declarations must agree.
Multiple observations require `value_aggregation` set to `sum` and the same
`expected_window` on both the proposed and approved actions. The ordered
intervals must cover that window exactly once. Identical outcome IDs replay
once. Conflicting copies invalidate the associated comparison and labels.
The signed difference is observed minus expected. An unknown result includes
a reason and a null difference. This comparison makes no causal claim.
Empty or incomplete value series produce null totals. Rates without a
denominator are also null.
