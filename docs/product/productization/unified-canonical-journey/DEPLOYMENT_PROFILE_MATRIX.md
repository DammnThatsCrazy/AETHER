---
title: Deployment Profile Matrix — Unified Canonical Journey
slug: productization/unified-canonical-journey/deployment-profile-matrix
section: operations
visibility: I
audience: [architect, ops, buyer]
status: stable
since_version: 0.1.0
source_files: [services/api/alembic/versions/20260627_canonical_activity.py, services/api/alembic/versions/20260725_ai_referral_attribution.py, services/api/alembic/versions/20261010_economic_operation_journey_refs.py, services/api/journeys/measurement/engine/journey_compiler.py, services/api/journeys/measurement/repositories/activity_repo.py, services/api/journeys/measurement/repositories/journey_step_repo.py]
source_hashes:
  "services/api/alembic/versions/20260627_canonical_activity.py": "sha256:aa34efcf5f337e4430e6727001ee26ca8d657b5d6be9ca7de85b7f151ee668d8"
  "services/api/alembic/versions/20260725_ai_referral_attribution.py": "sha256:09bcc2502136159d1b50a74181c1d06a7eed30c57ffc9c15da6e900776196189"
  "services/api/alembic/versions/20261010_economic_operation_journey_refs.py": "sha256:78479dca594fb9ac8f2ce19f317de933afae3ed1211d8c0c45120c9b023ea87a"
  "services/api/journeys/measurement/engine/journey_compiler.py": "sha256:046332f64607ae9386920c84823ce166f1c180eacb369c0a79a66f337a56b97e"
  "services/api/journeys/measurement/repositories/activity_repo.py": "sha256:9e554dfb4d8f855f3c9a16c228af63c3abcba5f596c2a117094c3d1fde24c6b7"
  "services/api/journeys/measurement/repositories/journey_step_repo.py": "sha256:c5aee1057eba1de4cec8e4495049286881afcc6ce1a4e3dbe560df9b45ad9d50"
---

# Deployment Profile Matrix — Unified Canonical Journey

## Migration

The canonical journey feature requires the `20260627_canonical_activity`
migration. AI/referral source evidence and replay-safe attribution additionally
require `20260725_ai_referral_attribution`. Canonical-envelope surface
attribution (the `canonical_activity.surface` column + partial index) requires
`20260733_canonical_activity_surface`.
The exact-reference economic-operation link requires
`20261010_economic_operation_journey_refs` to add the nullable,
tenant-indexed `canonical_activity.commerce_order_ref` column.
Economic360 reads campaign and profile commerce activity only when the same
tenant-scoped activity row carries the canonical subject key and exact order
reference. Journey reads use the persisted journey-version step references;
episode payment evidence remains unknown until an exact episode-to-order
authority is available.

```bash
cd "services/api"
alembic upgrade head
```

This migration creates:
- `canonical_activity` — unified cross-rail activity ledger
- `journey_steps` — first-class ordered step rows for each compiled journey version

And alters `journey_versions` to add `web3_activity_ids`, `agent_activity_ids`, `x402_activity_ids`, `step_count`.

The AI/referral migration adds source evidence and eligibility columns to
touchpoints, canonical activity, journey steps, credits, and runs; durable
classification revisions and repair jobs; typed journey lineage support; and
the unique-active-run constraint used by atomic attribution completion.

## Environment Requirements

| Requirement | Minimum | Notes |
|---|---|---|
| PostgreSQL | 14+ | For `gen_random_uuid()`, partial indexes, JSONB |
| Python | 3.11+ | `asyncio`, walrus operator, structural pattern matching |
| Node.js | 20+ | Aether/Kyber frontend build |
| `@tanstack/react-virtual` | 3.10+ | Virtualized timeline in Aether UI |
| Read-only chain RPC | EVM and SVM methods used by `RPCGateway` | Register the chain and configure the tenant RPC endpoint/key pair or approved shared endpoint before enabling transaction verification |

## In-Memory Fallback Behavior

Both `ActivityRepository` and `JourneyStepRepository` fall back to an in-memory dict store when no database pool is provided. This is intended for unit testing and local development only. The in-memory step store applies `after`/`before` as UTC instants, the same as the SQL path.

The listed repository/compiler path does not emit a `not_provisioned` quality
status when the pool is missing; it uses the in-memory stores instead. Production
deployment must configure the database pool to avoid non-durable journey state.

## Feature Flag Dependencies

None. The journey compiler v2.0 is always active once the migration is applied. The previous touchpoint-only path is superseded; rollback requires reverting to a prior release tag.

## Ingestion Wiring

The `SilverDispatcher` runs an ordered projector list per event type (multi-projector fan-out, ADR-C3) and calls `project_and_emit()` on each. It is attached to `SDK_EVENTS_VALIDATED` via the `silver_fact_projector` ingestion worker; rows are persisted by `services/api/ingestion/silver/writer.py`, and canonical activity emission is owned by exactly one projector per event (ADR-C4). No additional configuration is required.

## Scaling Considerations

| Dimension | Limit | Notes |
|---|---|---|
| Steps per journey compile | 2 000 | Hard cap via `_MAX_JOURNEY_STEPS` in `journey_compiler.py`; long journeys use windowing |
| Steps per repository page | 200 default | `JourneyStepRepository.list_by_version()` accepts a caller-supplied `limit` |
| `canonical_activity` rows | Unbounded | Partition by `occurred_at` recommended at >100M rows/tenant |
| Rebuild concurrency | Unbounded | Add a semaphore in `rebuild_affected_by_web3_status_change` at scale |
| Source repair batch | Operator-selected | Monitor repair progress and attribution recompute load per tenant |

## Rollout Sequence

1. Deploy backend with both migrations (the schema changes are additive)
2. Canonical activity backfill: run a one-time adapter pass over existing silver fact tables if historical journey coverage is required
3. Use Kyber source-classification health to assess unclassified or old-version touchpoints; run tenant-scoped repair before treating the new dimensions as complete
4. Deploy Aether frontend (journey explorer page activated for all profiles)
5. Deploy Kyber frontend (compiler and source-classification health panels visible to operators)
6. Configure tenant chain RPC and verify controlled SDK observations in the Journey Explorer; collect provider latency, reorg, and correction evidence
7. Chain indexer: configure `/v1/web3/status-change` webhook for ongoing reorg/finality corrections
