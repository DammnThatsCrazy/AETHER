---
title: Semantic-Sentiment Operations Runbook
slug: semantic-sentiment/operations-runbook
section: operations
visibility: I
audience: [dev-senior, ops]
status: experimental
since_version: "0.1.0"
source_files:
  - services/api/intelligence/semantic_intelligence/routes.py
  - services/api/alembic/versions/20260702_semantic_sentiment.py
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR semantic routes diff: additive authenticated memory-card and embedding-metadata writes do not change the classification, replay, or queue-lag response steps in this runbook."
canonical_owner: platform-intelligence@aether
estimated_read_minutes: 6
source_hashes:
  "services/api/alembic/versions/20260702_semantic_sentiment.py": "sha256:2d092c70599288b4966360b916e2c2c20a1110829524e828a4126fd9ebd3e426"
  "services/api/intelligence/semantic_intelligence/routes.py": "sha256:7b90740e9968576ceb603350151486b15411860815e3558571f59a9363361c18"
---

# Semantic-Sentiment Operations Runbook

## Model unavailable

1. Check Kyber fleet health at `/v1/kyber/semantic/fleet-health` with operator scope.
2. Confirm active model versions and abstention rate.
3. Keep classification in deterministic fallback or abstain; do not fabricate sentiment.
4. Reprocess bounded tenant/time windows after recovery.

## Memory write refused

`POST /v1/semantic/memory/records` (and cards or embeddings written with a
`purpose`) asks the consent authority at write time. A 403
`subject_consent_missing_for_purpose` means the subject has no current consent
for that purpose; the denied `generate_feature` decision is in
`GET /v1/policy/decisions`. A 503 `consent_authority_unavailable` means the
authority could not be reached and nothing was written; retry once it recovers.
A 422 names the failed exact check (source observations, decision binding or
append-only memory id).

A 403 that starts with `fence_blocked:` (for example
`fence_blocked:electric:feature_generation:deterministic_identity`) means the
tenant raised the subject's data category to a fence that forbids feature
generation (`GET /v1/policy/fences`). This applies to every memory, card and
embedding write, including one that cites an existing decision. The write is
refused before any consent decision is recorded. This is the tenant's choice,
not a fault. The category comes from the subject type: person and profile map
to identity categories, and wallet, account, agent, organization and campaign
map to their own. Cards and embeddings take the type of their source memories.
A 403 `fence_categories_unknown` means the sources could not be resolved while
the tenant has a raise. A 503 `fence_unavailable` means the fence store could
not be read, and nothing was written.

## Observation recorded as abstained by a fence

Classifying an observation is feature generation over the actor's data, and
over the target's when the target is person-like. When the tenant has fenced
that category, the route, the event worker and replay all record the event as a
content-free observation with status `abstained`. Its `abstention_reason` names
the fence (for example `fence_blocked:electric:feature_generation:pseudonymous`).
No sentiment is derived and the observation feeds no rollup. The abstained
counter carries reason `fence_blocked`. `fence_unavailable` means the fence
store could not be read, so the event was not interpreted. Raising the fence to
wrought iron or picket, or clearing it, lets new events through; replay
reinterprets past ones.

## Queue lag or backlog

1. Inspect classified observation count, abstentions, and freshness.
2. Throttle deep analysis before core ingestion.
3. Use `/v1/semantic/reprocess?dry_run=true` to estimate bounded replay scope.

## Cross-tenant safety incident

1. Disable semantic reads for the affected tenant using the feature flag system.
2. Verify observation reads fail across tenant boundaries.
3. Expected access behavior: outside `Environment.LOCAL` an unauthenticated request is refused with 401 (it no longer falls back to a default tenant), a suspended tenant, organization, membership or credential is denied, and the operator endpoints (fleet health) require Kyber operator access.
4. Review audit records and evidence references.
5. Rebuild derived state after invalidating contaminated cache or graph overlays.

## Campaign mapping spike

1. Confirm all semantic observations use canonical `camp_*` IDs.
2. Route ambiguous external campaign references to campaign mapping review.
3. Recompute semantic impact after canonical mapping resolution.

## Confidence collapse or unsupported language surge

1. Inspect abstention reasons and language distribution.
2. Keep unsupported languages abstained.
3. Promote a new model only after evaluation thresholds pass.

## Graph promotion spike

1. Keep promotion disabled until minimum support, confidence, evidence, density budget, and edge cap checks pass.
2. Treat current semantic-sentiment API outputs as temporal overlays, not unconditional edge mutations.

## Migration or replay failure

1. Validate the semantic-sentiment Alembic revision before rollout.
2. Confirm tenant/time indexes and idempotency indexes exist for every Silver and Gold table.
3. Replay only bounded tenant/time windows.
4. Compare replayed semantic observations, entity state, campaign impact, graph overlay, and cascade counts before promotion.

## Cascade appears without enough evidence

1. Confirm at least two tenant-scoped observations support the cascade grouping.
2. Keep causal confidence at `observed_sequence` unless verified exposure/path evidence exists.
3. Do not promote cascade edges to the graph until support count, confidence, evidence, and density-budget checks pass.
