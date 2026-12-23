#!/usr/bin/env python3
"""
Aether Platform — Production Status Routine

Single repeatable routine that reports how production-ready each platform
area is, verifies the repo's own consistency gates, and lists release and
scale blockers. Designed to run locally and in CI (no secrets, no external
services required).

The 0-5 scorecard below is a HISTORICAL MATURITY INDEX. It blends independent
conditions (built / integrated / verified / productionized / externally
activated) into one scalar and is therefore NON-AUTHORITATIVE for release
eligibility. It is preserved for continuity and comparison only. The
authoritative readiness signal is the multidimensional model in
config/readiness_model.yaml (per-dimension states + per-profile hard-gate
disposition); see scripts/readiness_status.py and docs/operations/readiness/READINESS-MODEL.md.

docs/product/productization/aether_productization_audit.md is the dated narrative
snapshot of the same data; when scores change, update BOTH (the audit doc
review is enforced through its source_files link to this script).

Usage:
    python scripts/production_status.py                 # report (advisory)
    python scripts/production_status.py --strict        # exit 1 if any live
                                                        # consistency check fails
    python scripts/production_status.py --with-tests    # also run pytest suites
    python scripts/production_status.py --json out.json # machine-readable output

Score rubric (0-5):
    0 absent | 1 stub/scaffold | 2 partial/pilot | 3 pre-production
    4 release-ready with minor gaps | 5 production-ready and scale-ready

Exit codes:
    0   report produced; in --strict mode all live checks passed
    1   --strict mode and at least one live consistency check failed

Note: declared release blockers do NOT fail --strict. They are tracked
work, not repo inconsistency. Failing CI on known, documented blockers
would make the gate permanently red and train people to ignore it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LEVELS = {
    0: "absent",
    1: "stub/scaffold",
    2: "partial/pilot",
    3: "pre-production",
    4: "release-ready (minor gaps)",
    5: "production + scale ready",
}


@dataclass
class Blocker:
    severity: str  # release-blocker | scale-blocker | pre-production-blocker
    summary: str
    area: str
    next_step: str


@dataclass
class Area:
    name: str
    score: int
    summary: str
    evidence: list[str] = field(default_factory=list)

    @property
    def level(self) -> str:
        return LEVELS[self.score]


# ---------------------------------------------------------------------------
# Canonical readiness scorecard
# ---------------------------------------------------------------------------
# Scores are evidence-based: every area lists the repo paths that justify
# the score. Do not raise a score without adding evidence; do not describe
# an area as production-ready unless it would survive a customer pointing
# at the evidence paths.

AREAS: list[Area] = [
    Area(
        "backend/API",
        4,
        "65+ FastAPI routers with auth/RBAC middleware, tenant-scoped repositories, "
        "plan-tier gating, rate limits, quotas. POST /v1/batch production-hardened: "
        "per-event consent enforcement, PII scrub (private keys, card numbers, passwords "
        "rejected), Redis-backed idempotency (set_nx, tenant-scoped key), durable Bronze "
        "write before ACK, event bus publish with retry. EventType parity validated "
        "between TypeScript and Python via scripts/validate_event_schema_parity.py. "
        "Local in-memory fallbacks are dev/test only; staging/production require "
        "Postgres/Redis/Neptune/Kafka.",
        [
            "services/api/main.py",
            "services/api/ingestion/ingestion/batch.py",
            "services/api/middleware/middleware.py",
            "scripts/validate_event_schema_parity.py",
        ],
    ),
    Area(
        "SDKs",
        3,
        "Web, React, React Native, iOS, Android and Server SDKs are built, tested, "
        "documented and wired into the dry-run-capable publish workflow, and onboarding "
        "issues site-bound publishable keys to every client SDK. None is published to a "
        "public registry yet and no install has been observed sending a real event, so "
        "the per-platform ladder below (SDK PLATFORM READINESS) stops at L3 everywhere. "
        "Release alignment is enforced by validate_sdk_release_alignment.py.",
        [
            "packages/sdk/web/",
            "packages/sdk/react-native/",
            "packages/sdk/ios/",
            "packages/sdk/android/",
            "packages/sdk/server/",
            "packages/shared/",
            ".github/workflows/publish-sdk.yml",
            "scripts/validate_sdk_release_alignment.py",
        ],
    ),
    Area(
        "identity resolution",
        4,
        "Four-anchor resolution (wallet > anonymous+fingerprint > email hash > user id) "
        "with confidence scoring, merge endpoint with reason + Kafka audit event, and a "
        "admin identity review queue with approve/reject for low-confidence decisions.",
        [
            "services/api/ingestion/sdk/routes.py",
            "services/api/identity/identity/routes.py",
        ],
    ),
    Area(
        "Profile 360",
        5,
        "Canonical profile composition from identity, analytics, consent, graph, and "
        "Gold-tier lake repositories; 15 intelligence sub-resources wired to real "
        "queries with window + tenant filtering; credit data behind hard 'credit' "
        "consent gate enforced at the API route level (HTTP 403 on denial); dedicated "
        "unit test suite covering aggregator dimensions, quality scoring, tenant "
        "isolation, pagination shape, and the consent gate.",
        [
            "services/api/identity/profile/",
            "services/api/identity/profile/routes.py",
            "packages/shared/profile360-contract.ts",
            "tests/unit/test_profile_360.py",
        ],
    ),
    Area(
        "Neptune relationships (H2H/H2A/A2H/A2A)",
        4,
        "All EdgeType values exhaustively mapped to H2H/H2A/A2H/A2A (or EXCLUDED) — "
        "unknown edges fail closed in staging/production (UnknownEdgeTypeError). "
        "GraphWriteValidator enforces 8 required properties (tenant_id, idempotency_key, "
        "actor_kind, actor_id, schema_version, provenance, valid_from, confidence) at "
        "every write boundary; H2A/A2H edges additionally require consent_purpose. "
        "Traversal depth/result limits added to get_layer_subgraph and get_cross_layer_paths. "
        "A2A cycle detection added to BFS. Synthetic replay workload and rebuild validation "
        "scripts added. Release gate enforces all invariants (make graph-release-check). "
        "Gap: staging Neptune not yet provisioned; load baseline not recorded.",
        [
            "services/api/shared/graph/graph.py",
            "services/api/shared/graph/relationship_layers.py",
            "services/api/shared/graph/write_validator.py",
            "services/api/shared/graph/edge_properties.py",
            "scripts/graph_tools/check_graph_release_gate.py",
        ],
    ),
    Area(
        "graph mutation safety",
        4,
        "Agent-originated mutations go through verify -> stage -> review batch -> human "
        "approval -> commit; direct service mutations are tenant-scoped, idempotent "
        "upserts with audit trace. The review->commit seam is real (PR6): "
        "commit_approved_mutations enforces the approval invariant + GraphWriteValidator "
        "+ CIS quarantine, records partial failures per-mutation (loud, never silent), "
        "preserves graph-write errors as failed_commit, and is idempotent; "
        "rollback_mutation VERIFIES the inverse and marks rollback_repair_required (with "
        "a durable repair task) when it cannot fully restore state — never a false clean "
        "undo. Stale agent runs are swept and replayable. All of this is pinned "
        "credentiallessly by tests/chaos. Gap: hosted mode still needs durable storage.",
        [
            "services/agents/README.md",
            "services/api/actions/agent/mutation_commit.py",
            "services/api/actions/agent/runtime_repository.py",
            "services/api/intelligence/intelligence/graph_mutations.py",
            "services/api/value/x402/economic_mutations.py",
            "tests/chaos/test_agent_mutation.py",
            "docs/operations/runbooks/AGENT_RUNTIME_MUTATION_REVIEW_RUNBOOK.md",
        ],
    ),
    Area(
        "graph health / drift detection",
        4,
        "SDK drift detection (schema, stale heartbeat, replay storm, auth, consent) is "
        "implemented with incident tracking. Graph health overlay scoring is now real: "
        "graph_overlay() computes trust/risk/confidence scores from IntelligenceQualityService "
        "(cluster_community_drift, merge_rate, split_rate, orphan_rate) and attaches "
        "IntelligenceScore objects to every returned GraphNode. Overlay dimensions are "
        "populated per overlay type (risk/trust/health/identity/attribution). "
        "ClickHouse-backed CIS health engine wired for production; local mode uses "
        "deterministic baseline + per-tenant jitter.",
        [
            "services/api/ingestion/sdk_drift/routes.py",
            "services/api/governance/data_quality/",
            "services/api/graph/operational_intelligence/",
        ],
    ),
    Area(
        "Kyber (operator console)",
        4,
        "React SPA with live local/staging/production modes, admin-guarded backend "
        "routes (/v1/admin/kyber, fleet, drift, intelligence quality), Playwright E2E "
        "in CI. Operator data never mounted on tenant-facing routers.",
        [
            "apps/kyber-web/",
            ".github/workflows/ci.yml",
            "services/api/intelligence/intelligence/routes.py",
        ],
    ),
    Area(
        "customer frontend (tenant app)",
        5,
        "React SPA with PKCE OIDC auth and a typed, API-only data client. "
        "Full self-serve onboarding flow shipped: 3-step signup "
        "(email+password → OTP → API key reveal), plan selection (P1-P4), SSO "
        "(Google/Apple/Slack/Microsoft), billing portal (Stripe), API key management, "
        "usage dashboard, and implementation checklist (/v1/onboarding/*). "
        "Playwright E2E suite added (5 scenarios covering root redirect, signup form, "
        "OTP verification, login fields, SSO/plan selector); CI-gated via e2e-tenant job.",
        ["apps/aether-web/", "apps/aether-web/src/test/e2e/", "docs/product/PRODUCTIZATION.md"],
    ),
    Area(
        "connectors (BYOK / source)",
        4,
        "14 production-shaped inbound connectors with real API calls credential-gated "
        "behind vault secret flow (Shopify, Stripe, HubSpot, Salesforce, Klaviyo, "
        "PostHog, GA4, Jira, Linear, Zendesk, Intercom, Dune — all real HTTP against "
        "live APIs when secret provided). Sync health tracking (status, last_synced_at, "
        "error_count, last_error_message) recorded per connector per tenant. Kyber "
        "per-tenant health drill-down route added. ConnectorService.sync() now writes "
        "pulled NormalizedEvent records to BronzeRepository('connector_events') — "
        "vault → pull → Bronze ingest path is complete and E2E tested. Minor gap: "
        "no live staging validation with real provider credentials.",
        [
            "services/api/connectors/integrations/connectors/",
            "services/api/tests/test_connector_ingest.py",
            "services/api/tests/test_slack_notify_e2e.py",
            "services/api/repositories/lake.py",
        ],
    ),
    Area(
        "Slack / action notifications",
        4,
        "Slack inbound (webhook parse + auth.test connection check) and outbound "
        "(chat.postMessage + chat.update via Block Kit, circuit breaker, retries) are "
        "fully real. Per-tenant Slack channel mapping by severity (slack_channel_map) "
        "and opt-in controls (operator_review_required, quiet_hours, rate limits) are "
        "implemented. Slack OAuth flow (connect + callback) is wired. Channel-map "
        "routing is E2E tested: channel_for(event_family) and template rendering "
        "validated in test_slack_notify_e2e.py. Minor gap: no live workspace "
        "validation in staging.",
        [
            "services/api/connectors/integrations/connectors/adapters.py",
            "services/api/journeys/notification_intelligence/",
            "services/api/tests/test_slack_notify_e2e.py",
        ],
    ),
    Area(
        "Dune / data-lake feeders",
        4,
        "Bronze→Silver→Gold three-tier lake pipeline is implemented with per-row "
        "SHA-256 provenance, freshness gates, quality scores, tenant-scoped audit, "
        "idempotent Gold materialization, and rollback. 7 admin endpoints gated by "
        "DUNE_BACKEND env var (unset = no-op; set to s3/postgres/clickhouse = live). "
        "AETHER_ENV guard removed; replaced with config-driven DUNE_BACKEND flag. "
        "Staging validation and persistent backend wiring are the remaining gaps.",
        [
            "services/api/connectors/dune_feeder/service.py",
            "services/api/connectors/dune_feeder/routes.py",
            "services/api/connectors/dune_feeder/models.py",
            "apps/kyber-web/src/pages/dune-feeder/dune-feeder-page.tsx",
        ],
    ),
    Area(
        "smart contracts / proofs / rewards",
        4,
        "A6 reward enablement complete: 7-table PostgreSQL schema (campaigns, rules, "
        "decisions, action_payloads, proofs, receipts, audit_log), 37-endpoint tenant API, "
        "RewardPolicyEngine with 12-gate fail-fast evaluation (campaign, rule, consent, "
        "identity, wallet-binding, fraud, attribution, cooldown, cap, budget, idempotency), "
        "5 production rail adapters (recommend_only, manual_approval, manual_export, "
        "tenant_webhook, onchain_claim) + 5 beta stubs, EIP-712 typed-data proof hardening, "
        "oracle signer key blocked in non-local, no-custody model enforced in all routes, "
        "1,500+ line test suite, 5 source-of-truth docs. "
        "Smart contracts: multi-chain (EVM Solidity + Solana/NEAR/Cosmos Rust), oracle-signed "
        "claims, nonce replay protection, budgets, pausability, Hardhat tests. Pre-audit "
        "hardening complete (rotateOracle, amount enforcement, Slither CI). "
        "Delivery runs on a durable outbox with SSRF-checked-before-enqueue, leased "
        "dispatch, and the invariant that an action is never 'delivered' without a "
        "persisted receipt; timeout->retry->dead-letter->operator-redeliver is pinned "
        "credentiallessly by tests/chaos. Deploy/emergency (pause, rotateOracle, "
        "upgrade-authority) documented in the EVM/SVM runbooks pointing at the audit "
        "packages under packages/contracts/smart-contracts/audit and programs/solana/audit. "
        "NO external certification yet — do not deploy to mainnet until external audit complete.",
        [
            "packages/contracts/smart-contracts/contracts/AnalyticsRewards.sol",
            "packages/contracts/smart-contracts/test/AnalyticsRewards.test.js",
            ".github/workflows/smart-contract-analysis.yml",
            "services/api/value/rewards/policy_engine.py",
            "services/api/value/rewards/rails.py",
            "services/api/value/rewards/delivery_outbox.py",
            "services/api/value/rewards/repositories.py",
            "services/api/value/rewards/routes.py",
            "services/api/alembic/versions/20260613_reward_enablement.py",
            "tests/chaos/test_reward_delivery.py",
            "docs/operations/runbooks/REWARD_DELIVERY_RUNBOOK.md",
            "docs/operations/runbooks/EVM_DEPLOY_EMERGENCY_RUNBOOK.md",
            "docs/operations/runbooks/SVM_DEPLOY_EMERGENCY_RUNBOOK.md",
            "docs/reference/source-of-truth/REWARD_ENABLEMENT.md",
            "docs/reference/source-of-truth/REWARD_NO_CUSTODY_MODEL.md",
        ],
    ),
    Area(
        "security / compliance",
        4,
        "API-key + JWT auth (RS256 in production), role + permission RBAC, column- and "
        "query-level tenant isolation with dedicated tests, consent + DSR with audit "
        "export. One control catalog (config/control_catalog.yaml): 24 controls, 19 "
        "implemented, 5 designed only (IR, PR, PT, TM, COST-LEAN-01), assurance levels "
        "derived per control; no control has current evidence yet, and VM-secret-scan's "
        "evidence is invalid (the scanner reports test-fixture false positives on main); "
        "no external certification.",
        [
            "services/api/shared/auth/auth.py",
            "services/api/governance/security/retention.py",
            "services/api/governance/security/retention_worker.py",
            "services/api/ingestion/ingestion/batch.py",
            "tests/unit/test_tenant_isolation.py",
            "scripts/compliance/readiness.py",
            "config/control_catalog.yaml",
            "services/api/tests/security/",
            "scripts/security/secret_scan.py",
        ],
    ),
    Area(
        "agentic_x402_productization",
        3,
        "x402 lifecycle (14 events + legacy normalization) and agent lifecycle "
        "(19 events + legacy normalization): SDK emitters, shared contracts, "
        "tenant-scoped repositories, AgentProfile360Composer and Kyber operator "
        "observability are implemented and tested, with tenant isolation enforced "
        "(all repository reads require explicit tenant_id). "
        "Aether is observation-only (ADR-012): the commerce control plane and the "
        "backend agent lifecycle consumer were retired. Consumers are wired and "
        "unit-tested for authority rules: project_sdk_lifecycle_observation "
        "(validated SDK events; x402 request and intent stages only, recorded as "
        "observed) and project_authoritative_x402_lifecycle (settlement verified "
        "on-chain by the x402 settlement observer, the only live producer). Agent run "
        "state is owned by the Silver AgentExecutionProjector alone. Public-SDK "
        "settlement/terminal x402 claims and agent authority events are deliberately "
        "NOT projected. Not proven end-to-end: no running deployment has exercised "
        "the settlement observer, so on-chain verification against a live RPC and "
        "which mapper-owned tables (payment_intents, settlement_events) populate is "
        "unverified.",
        [
            "packages/shared/events.ts",
            "packages/shared/agent.ts",
            "packages/shared/x402-lifecycle.ts",
            "packages/sdk/web/src/index.ts",
            "services/api/value/x402/lifecycle_mapper.py",
            "services/api/value/x402/settlement_observer.py",
            "services/api/identity/profile/agent.py",
            "services/api/repositories/repos.py",
            "services/api/governance/admin/routes.py",
            "services/api/tests/agentic_x402/",
        ],
    ),
    Area(
        "CI / tests",
        4,
        "8 workflows (consistency, health, SDK validation, e2e, deploy); 731+ core + "
        "152 ML Python tests green; JS coverage thresholds enforced. Python suites "
        "must run separately (conftest module collision is documented). EventType parity "
        "and canonical meter-name checks added to repo-doctor + Makefile. A credentialless "
        "load/chaos/recovery suite (tests/chaos) runs inside `pytest tests/`: provider "
        "rate-limit/timeout, duplicate-webhook storm, out-of-order, worker/consumer "
        "restart, Redis/ClickHouse interruption (mocked), graph write failure, RPC "
        "failure, chain reorg, WebSocket disconnect, cursor drift, reward-delivery "
        "timeout, agent stale run, partial mutation commit, and rollback failure.",
        [".github/workflows/", "tests/", "tests/chaos/", "pyproject.toml",
         "scripts/validate_event_schema_parity.py",
         "scripts/validate_meter_names.py"],
    ),
    Area(
        "measurement / attribution",
        4,
        "Complete measurement pipeline: canonical touchpoint ledger (silver_campaign_touchpoint_facts), "
        "canonical conversion ledger (canonical_conversions) with authority ranking and deduplication, "
        "revenue adjustments (append-only), spend ledger (spend_records) with idempotent upserts, "
        "versioned journey compiler (journey_versions), per-conversion attribution engine delegating to "
        "8 built-in models (last_touch, first_touch, linear, time_decay, position_based, data_driven, "
        "actor_weighted, exposure_aware) + 2 new models (markov, shapley_heuristic). Attribution credits "
        "reconcile to 1.0 (sum(credit_weight) + unattributed = 1.0, tolerance 0.001). "
        "Paid-media connectors: Google Ads, Meta Ads, TikTok Ads, LinkedIn Ads, X Ads, Reddit Ads, "
        "Microsoft Ads. Subscription LTV service computes cohort LTV and propagates acquisition "
        "attribution to renewals. Incrementality experiment system with Z-test significance. "
        "Gold ClickHouse materialization with ReplacingMergeTree, PROJECTION, and bloom-filter indexes. "
        "SLO alerts: attribution run p95 ≤30s, credit reconciliation ≤0.001, connector freshness ≤26h, "
        "Gold lag ≤2h, dashboard API p95 ≤2s. Agent/Web3: actor_weighted model reads agent_id from "
        "touchpoints; x402 settlement conversions tracked with wallet_id. "
        "Gaps: no staging validation with live connector credentials; Markov model requires ≥1000 "
        "converting journeys before training (falls back to position_based); Gold ClickHouse writes "
        "require provisioned ClickHouse instance.",
        [
            "services/api/journeys/measurement/",
            "services/api/journeys/measurement/engine/attribution_engine.py",
            "services/api/journeys/measurement/engine/journey_compiler.py",
            "services/api/journeys/measurement/engine/subscription_ltv.py",
            "services/api/journeys/measurement/engine/algorithmic_attribution.py",
            "services/api/journeys/measurement/connectors/",
            "services/api/journeys/measurement/routes/",
            "services/api/alembic/versions/20260622_measurement_core.py",
            "services/api/alembic/versions/20260622_incrementality.py",
            "services/api/tests/e2e/test_paid_media_ecommerce_flow.py",
            "services/api/tests/e2e/test_b2b_account_flow.py",
            "services/api/tests/e2e/test_privacy_consent_flow.py",
            "services/api/tests/e2e/test_agent_web3_attribution_flow.py",
            "apps/kyber-web/src/pages/measurement/",
            "infra/clickhouse/schemas/008_measurement_gold.sql",
            "infra/observability/grafana/dashboards/measurement-slos.json",
        ],
    ),
    Area(
        "measurement integrity plane",
        4,  # 5 only once it carries production traffic at scale
        "Immutable measurement-results store: every result carries a value_state "
        "(observed/estimated/insufficient_data/not_applicable/missing_inputs/degraded) "
        "so a metric is never a bare 0 on missing/insufficient data — calculators "
        "return (value|None, state). A frozen MeasurementContext with a deterministic "
        "context_hash keys each result; a partial unique index guarantees one active "
        "result per context, and supersession (stamp superseded_by + insert new + "
        "restatement record, atomic under Postgres) is the ONLY sanctioned mutation. "
        "Hand-authored metric registry (MetricDefinition: unit, bounds, min_sample, "
        "allows_probability) validated by a value/value_state contract that rejects "
        "NaN/inf/out-of-bounds/negative counts; Wilson + seeded bootstrap uncertainty. "
        "Read surfaces at /v1/measurement/{definitions,results,results/{id}/explain} "
        "(lineage + sufficiency + uncertainty + restatement chain), tenant-scoped. "
        "attributed credit is never relabeled causal; an index is never a probability "
        "unless allows_probability=True. DDL parity-tested; single alembic head. "
        "Gaps: registry is in-code (no generated metric-registry.json TS twin yet); "
        "Campaign360 calculators do not yet thread MeasurementContext end-to-end; "
        "no production traffic at scale.",
        [
            "services/api/shared/measurement/",
            "services/api/shared/measurement/value_states.py",
            "services/api/shared/measurement/registry.py",
            "services/api/repositories/measurement_results_repo.py",
            "services/api/journeys/measurement/routes/integrity.py",
            "services/api/alembic/versions/20260716_measurement_integrity.py",
            "docs/reference/source-of-truth/MEASUREMENT_INTEGRITY.md",
        ],
    ),
    Area(
        "tenant import engine",
        4,  # 5 only once it carries production traffic at scale
        "Tenant self-serve import pipeline with no fake-success paths: create → "
        "upload (size-capped mid-stream; xlsx/parquet/zip rejected, zip-bomb class "
        "eliminated) → analyze (CSV/JSON/JSONL schema + PII/secret/identifier/"
        "governance detection) → map (source columns → 9 canonical primitives, "
        "structural + governance validation) → validate (dry-run, capped row errors, "
        "governance review gate) → approve → commit. Commit stages every row to "
        "Bronze (BronzeRepository, tagged by commit id) and upserts entity/identifier/"
        "resource vertices + relationship edges into the graph with import_commit_id "
        "lineage, idempotently, on the durable jobs platform (import.commit/replay). "
        "Reversible: rollback revokes exactly the commit's edges + deletes its Bronze "
        "rows (source bytes untouched); replay re-stages under a fresh commit. "
        "TS⇄Python contract parity; direct-SQL BYTEA file store (DDL parity-tested); "
        "tenant-isolated at the repo boundary; per-tenant concurrency cap; Kyber "
        "operator console (/v1/kyber/imports) + IMPORT_FAILURES runbook. "
        "Gaps: Silver import projector deferred; tenant-facing UI is a follow-on; "
        "no production traffic at scale.",
        [
            "services/api/ingestion/imports/",
            "services/api/ingestion/imports/service.py",
            "services/api/ingestion/imports/commit.py",
            "services/api/ingestion/imports/kyber_routes.py",
            "services/api/repositories/import_files.py",
            "packages/shared/imports.ts",
            "docs/reference/source-of-truth/IMPORTS.md",
            "docs/operations/runbooks/IMPORT_FAILURES.md",
        ],
    ),
    Area(
        "campaign intelligence",
        5,
        "Canonical Campaign Registry with deterministic 7-step resolution (confidence 1.00→0.85). "
        "Four new PostgreSQL tables: campaigns (canonical UUID registry), campaign_external_refs "
        "(provider ID → UUID mapping), campaign_aliases (UTM/tracking lookup keys), "
        "campaign_resolution_reviews (ambiguity queue). Registry-aware CampaignMeasurementWriter "
        "used by all 7 paid-media connectors — provider IDs never written directly as campaign_id. "
        "CampaignResolver with tenant isolation, no fuzzy matching, and Mapping Review creation "
        "on ambiguous/unresolved evidence. AcquisitionEvidence SDK contract with UTM capture, "
        "SPA persistence, and backward-compatible deprecated fields. Historical backfill script "
        "(idempotent, dry-run, cursor, JSON audit log). Tenant UI: Campaign Sources, Campaign "
        "Registry, Mapping Review, Measurement Quality, Custom Campaign creation. Kyber operator "
        "UI: fleet health gauges, tenant drill-down, bounded reprocess actions (audited). "
        "Observability: 18 named metrics across registry/resolver/sources/backfill domains; "
        "8 alert rules covering unresolved rate spikes, source freshness SLO, backfill stuck, "
        "mapping review queue high. Release gate script with 20+ checks. Unit, integration, "
        "E2E, and security test suites. 8 docs including ADR, architecture, contract, "
        "migration guide, SDK guide, connector guide, Kyber guide, and operator runbooks.",
        [
            "services/api/journeys/campaign/registry.py",
            "services/api/journeys/campaign/resolver.py",
            "services/api/journeys/campaign/normalization.py",
            "services/api/journeys/campaign/repository.py",
            "services/api/journeys/campaign/routes.py",
            "services/api/journeys/campaign/metrics.py",
            "services/api/journeys/measurement/connectors/writer.py",
            "services/api/alembic/versions/20260627_campaign_registry.py",
            "services/api/tests/unit/test_campaign_registry.py",
            "services/api/tests/integration/test_campaign_registry_api.py",
            "services/api/tests/e2e/test_campaign_registry_e2e.py",
            "services/api/tests/security/test_campaign_registry_security.py",
            "packages/shared/acquisition-evidence.ts",
            "apps/aether-web/src/pages/campaigns/campaign-sources-page.tsx",
            "apps/aether-web/src/pages/campaigns/campaign-registry-page.tsx",
            "apps/aether-web/src/pages/campaigns/mapping-review-page.tsx",
            "apps/aether-web/src/pages/campaigns/campaign-quality-page.tsx",
            "apps/kyber-web/src/pages/measurement/campaign-registry-health-page.tsx",
            "scripts/campaign/backfill_campaign_ids.py",
            "scripts/campaign/check_campaign_release_gate.py",
            "docs/product/campaign/CAMPAIGN_INTELLIGENCE_OVERVIEW.md",
            "docs/product/campaign/ADR_CAMPAIGN_IDENTITY.md",
            "infra/observability/prometheus/alert_rules.yml",
        ],
    ),
    Area(
        "docs",
        4,
        "Authored docs with validated frontmatter and source-linked content-hash "
        "drift gating in repo-doctor, plus generated contract registries under "
        "docs/_generated/. "
        "Readiness claims consolidated into this routine + the productization audit.",
        ["docs/", "scripts/docs_drift.py", "scripts/repo_doctor.py"],
    ),
    Area(
        "deployment / cloud readiness",
        3,
        "Terraform IaC, deploy + infrastructure workflows, docker-compose dev stack, "
        "observability bundle (Prometheus/Grafana/Loki). External prerequisites "
        "remain: provisioned infra, production secrets, trained ML artifacts.",
        [
            "docs/archive/legacy-architecture/aws-deployment/",
            "infra/",
            ".github/workflows/deploy.yml",
            "docs/operations/PRODUCTION-READINESS.md",
        ],
    ),
    Area(
        "scale readiness",
        3,
        "Architecture is scale-shaped (Kafka, ClickHouse, medallion lake, partitioned "
        "S3). Locust harness covers /v1/batch and /sdk/identity/resolve with per-endpoint "
        "thresholds; `make load-smoke` / `scripts/load_smoke.py` runs the local smoke gate; "
        "`make load-baselines` runs staging Locust run (50u/10rps/5m) writing CSV baselines. "
        "docs/operations/LOAD-BASELINES.md documents 5 SLA thresholds and baseline recording procedure. "
        "Gaps: no recorded staging baselines yet; Neptune/identity-merge throughput "
        "unproven at scale.",
        ["tests/load/", "scripts/load_smoke.py", "docs/operations/LOAD-BASELINES.md", "docs/archive/legacy-architecture/data-lake-architecture/"],
    ),
    Area(
        "provider certification plane",
        4,
        "Credentialless certification framework that keeps first-release provider "
        "readiness honest and reviewable with ZERO live calls. A CredentialReadiness "
        "truth model (8 states, ranked so 'at least CREDENTIAL_WAITING' never admits a "
        "DEGRADED/DISABLED off-ramp) plus a ReadinessDimensions record whose validators "
        "REFUSE dishonest combinations — production_ready is never inferred from structure "
        "(requires live_validated AND security_reviewed, plus externally_audited when "
        "required). Each adapter publishes an AdapterCertificationDescriptor; "
        "run_certification executes offline checks (secret redaction, out-of-order, "
        "duplicate, idempotent replay, honest-status). build_capability_matrix resolves "
        "every provider's state FROM SOURCE (never assumed) into a deterministic, "
        "byte-stable matrix. Every first-release provider in the generated matrix "
        "(docs/_generated/adapter-certification-matrix.json lists the domains and count) currently resolves to CREDENTIAL_WAITING — "
        "code-complete + infra-defined + credential-gated, NOT replay/sandbox/live "
        "validated. `make credentialless-certification-strict` fails if any first-release "
        "provider is below CREDENTIAL_WAITING or is SCAFFOLDED. Gap: the plane certifies "
        "readiness, it does not itself confer production; promotion to REPLAY/SANDBOX/"
        "PARTNER_LIVE needs the credential + validation evidence in the promotion guide.",
        [
            "services/api/shared/certification/registry.py",
            "services/api/shared/certification/readiness.py",
            "services/api/shared/certification/descriptor.py",
            "services/api/shared/certification/checks.py",
            "docs/_generated/adapter-certification-matrix.json",
            "scripts/credentialless_certification.py",
            "docs/product/productization/staging-capstone/PROVIDER_CAPABILITY_MATRIX_GUIDE.md",
            "docs/product/productization/staging-capstone/CREDENTIAL_WAITING_PROMOTION_GUIDE.md",
            "tests/chaos/test_certification_readiness.py",
        ],
    ),
    Area(
        "stablecoin intelligence",
        3,
        "Observation-only domain: canonical asset/deployment registry (seeded from "
        "verified x402 contracts), deterministic observation intake, peg valuation "
        "with depeg classification, finality checkpoints with reorg demotion, flow "
        "aggregates, reconciliation. Typed Decimal repos, Alembic-owned tables, "
        "flag-gated routes/projections/graph/Profile360, tested end to end in-memory. "
        "The evm/svm chain observers now resolve to CREDENTIAL_WAITING in the "
        "credentialless certification matrix; credentialless reorg/finality-recovery "
        "behaviour is pinned by tests/chaos. "
        "Not production: live chain finality tracking and price feeds are "
        "credential-gated (CREDENTIAL_WAITING, not live); no staging validation has run. "
        "The domain-stack graph_mutations module is not invoked (the live graph path "
        "is the observer-stack outbox projector); one of the two graph designs has "
        "to be chosen before either is claimed.",
        [
            "services/api/value/stablecoin/",
            "services/api/value/stablecoins/rpc_observer.py",
            "packages/shared/stablecoin.ts",
            "tests/unit/stablecoin/",
            "tests/chaos/test_chain_observers.py",
            "docs/operations/runbooks/STABLECOIN_OBSERVER_RUNBOOK.md",
            "docs/product/productization/economic-interoperability-intelligence/RELEASE_READINESS.md",
        ],
    ),
    Area(
        "derivatives intelligence",
        3,
        "Runtime for the PR1 contract foundation: read-only adapter framework with "
        "deterministic simulator (MOCKED_LOCAL) + conformance suite, bounded "
        "stream sequence tracking with gap detection/recovery, raw intake "
        "(orders, fills, positions) and read-only lists, a cursor-only venue sweep. "
        "Alembic adoption of the PR1 raw-SQL DDL. "
        "A supervised position materializer (derivatives_position_materializer, "
        "off unless AETHER_DERIVATIVES_RUNTIME_ENABLED and the P&L or "
        "reconciliation flag is on) replays stored fills through the position engine "
        "into closed position epochs, Decimal-only P&L snapshots (marked "
        "mark_price_available=false when no mark exists) and venue-position "
        "variances; order/position FSMs classify each intake observation; the "
        "kyber fleet/data-quality/graph-quality routes report counters computed "
        "from durable state. None of it has run against a live venue or in staging. "
        "All four venue adapters (Hyperliquid, dYdX, GMX, Drift) resolve to "
        "CREDENTIAL_WAITING in the credentialless matrix; stream gap/disconnect/"
        "reorder/rate-limit/timeout recovery is pinned by tests/chaos. "
        "Not production: zero PARTNER_LIVE venue adapters (read-only credentials "
        "required); Kafka streams deferred to local transport; no staging validation.",
        [
            "services/api/value/derivatives/",
            "services/api/repositories/typed_repo.py",
            "tests/unit/derivatives/",
            "tests/chaos/test_stream_recovery.py",
            "tests/chaos/test_provider_faults.py",
            "docs/operations/runbooks/DERIVATIVES_STREAM_RUNBOOK.md",
            "docs/reference/source-of-truth/DERIVATIVES_RUNTIME_MODEL.md",
        ],
    ),
    Area(
        "interoperability intelligence",
        3,
        "Protocol-neutral cross-chain message lifecycle (22-state FSM, TS↔Python "
        "parity-tested), GUID-keyed correlation joining evidence in any order, "
        "content-hashed security-policy snapshots, checkpointed scanning with "
        "parent-hash reorg rollback. LayerZero V2 reference adapter is "
        "CREDENTIAL_WAITING (fixture-proven decode; live scanning needs RPC "
        "credentials); all seven first-release providers now resolve to "
        "CREDENTIAL_WAITING in the credentialless matrix (none SCAFFOLDED). "
        "Credentialless reorg/cursor-drift/RPC-failure recovery is pinned by tests/chaos. "
        "Not production: no live provider, no staging validation.",
        [
            "services/api/graph/interop/",
            "packages/shared/interoperability.ts",
            "tests/unit/interop/",
            "tests/chaos/test_chain_observers.py",
            "docs/operations/runbooks/INTEROP_OBSERVER_RUNBOOK.md",
            "docs/product/productization/economic-interoperability-intelligence/ADAPTER_CAPABILITY_MATRIX.md",
        ],
    ),
    Area(
        "payment rail observability",
        3,
        "Five named adapters (Privy, Stripe merchant payment/onramp, Coinbase, MoonPay, Bridge) "
        "with real HMAC webhook verification (per-provider scheme, constant-time), "
        "recursive sensitive-field stripping, status-ordered non-regressing session "
        "upsert, SDK-vs-provider reconciliation, and at-most-once canonical payment_* "
        "emission onto the validated-events bus. A supervised sync worker sweeps open "
        "sessions per cycle: it ages SDK-only sessions into 'stale' (the only producer "
        "of that transition), pulls provider truth for configured polling-capable "
        "providers, and materializes card-linked Gold. Tenant + Kyber routes, "
        "Profile360 integration, and health surfaces are wired and tested. "
        "Not production: all rollout flags default OFF; live provider polling fetch "
        "(_fetch_poll_records) is a documented per-provider seam returning no records "
        "until a verified provider endpoint + credential exists — observability is "
        "webhook-primary + staleness reconciliation + operator/records-driven sync; "
        "no live provider has been validated in staging. All five adapters (Privy, "
        "Stripe onramp, Coinbase, MoonPay, Bridge) resolve to CREDENTIAL_WAITING in the "
        "credentialless matrix; duplicate-webhook-storm dedupe and idempotent worker "
        "restart are pinned by tests/chaos.",
        [
            "services/api/connectors/integrations/providers/payment_rails/",
            "services/api/connectors/integrations/providers/payment_rails/sync_worker.py",
            "docs/reference/source-of-truth/PAYMENT_RAIL_OBSERVABILITY.md",
            "docs/operations/runbooks/PAYMENT_RAILS_RUNBOOK.md",
            "tests/payment_rails/test_sync_worker.py",
            "tests/chaos/test_webhook_idempotency.py",
        ],
    ),
    Area(
        "semantic intelligence",
        2,
        "Semantic/sentiment classification pipeline: deterministic tool-less classifier "
        "(CI/replay default) behind a pluggable provider that FAILS CLOSED — production/"
        "multilingual modes without credentials resolve to DisabledProvider and abstain, "
        "never a keyword fallback masquerading as the model. Durable Silver/Gold fact "
        "store with in-memory fallback, idempotent classify_and_persist shared by route "
        "and worker, eligibility routing (skip/structured/text/quarantine/abstain), "
        "consent fail-closed, dry-run replay over Bronze with pause/resume/cancel, "
        "review queue, and DSR erase/restrict. Reliability surface registered this "
        "cycle: semantic_intelligence service + event_to_semantic_classification "
        "pipeline + rb_semantic_classification_degraded runbook + 3 SLOs (abstention "
        "rate <=0.25, classify p95 <=1s, review queue <=50), with an "
        "aether_semantic_health alert group and a semantic-pipeline Grafana dashboard "
        "pinned to the emitted metric names by tests/unit/test_semantic_observability_assets.py. "
        "Not production: no production model provider validated (deterministic only), "
        "durable store unexercised against real Postgres in staging, replay validated "
        "in-memory only, no live traffic; graph promotion of semantic edges stays gated.",
        [
            "services/api/intelligence/semantic_intelligence/",
            "services/api/intelligence/semantic_intelligence/providers.py",
            "services/api/intelligence/semantic_intelligence/replay.py",
            "services/api/alembic/versions/20260702_semantic_sentiment.py",
            "services/api/alembic/versions/20260732_semantic_replay.py",
            "services/api/governance/reliability/definitions.py",
            "docs/operations/runbooks/semantic-sentiment/semantic-sentiment-operations.md",
            "tests/integration/semantic/",
            "tests/chaos/test_semantic_pipeline.py",
            "tests/unit/test_semantic_observability_assets.py",
            "infra/observability/prometheus/alert_rules.yml",
            "infra/observability/grafana/dashboards/semantic-pipeline.json",
        ],
    ),
    Area(
        "card-linked payment rails",
        2,
        "Card-linked observation plane: a seeded program catalog, an ingestion service "
        "with PII/region/consent gates and idempotent flow upserts, a registered Silver "
        "projector, best-effort graph projection, Kyber + Profile360 read surfaces, and "
        "periodic Gold materialization via the payment-rail sync worker. Wired end-to-end "
        "at runtime this cycle (POST ingest routes + SDK-pipeline hook + graph mirror) "
        "after previously having zero runtime callers. Not production: every rollout flag "
        "defaults OFF, PaymentScan stays catalog/benchmark-only without tenant-authorized "
        "provider evidence, and no live provider data has ever flowed through the plane. "
        "Operator triage documented in the card-linked runbook.",
        [
            "services/api/value/card_linked_payments/",
            "docs/reference/source-of-truth/CARD_LINKED_PAYMENT_RAILS.md",
            "docs/operations/runbooks/CARD_LINKED_RUNBOOK.md",
            "tests/unit/card_linked/test_ingestion_wiring.py",
        ],
    ),
    Area(
        "pattern discovery",
        2,
        "Governed discovery of patterns nobody defined in advance: schema-on-read "
        "extraction (PII digested), segmented and seasonal tenant baselines, 13 "
        "deterministic detectors plus cross-domain/cross-run correlation, ML window "
        "scoring, analyst-calibrated scoring and thresholds, a versioned lifecycle "
        "that surfaces patterns automatically and keeps them reviewable (curation, "
        "optional verdicts), per-viewer what's-new digests and notifications, "
        "pattern subgraphs and a graph overlay, 360 sections and Campaign / "
        "Geographic / Communications / Journey lenses, DSR erasure and consent gates, "
        "promotion into attributed Risk360 signals and governed RiskCluster graph "
        "edges, a scheduled worker and Kyber/Aether surfaces. Migration and indexed "
        "queries are exercised against PostgreSQL in tests. Not production: the "
        "master flag defaults OFF and no detector has been validated on labelled "
        "production data, so precision and recall are unknown.",
        [
            "services/api/intelligence/pattern_discovery/",
            "services/api/alembic/versions/20261114_pattern_discovery_stores.py",
            "docs/architecture/PATTERN-DISCOVERY.md",
            "services/api/tests/pattern_discovery/",
        ],
    ),
    Area(
        "Access Kit (MCP / CLI / API)",
        3,
        "Governed read access for design-partner agents and operators. One closed operation "
        "table drives the CLI, local stdio MCP, hosted Streamable HTTP MCP and the Node client "
        "through the owning tenant routes; tenant and actor come only from the credential. "
        "Named Profile360 reads (search with the identifier in the body, full frame, up to 8 "
        "slots, evidence-only view) return server state verbatim, with per-slot fresh/stale/"
        "unknown verdicts from per-tenant source watermarks and Outcome360 outcomes for exact "
        "human entities. Delegated MCP OAuth uses an exact read allowlist; optional host "
        "self-registration (DCR/CIMD) is limited to a read-only third-party grant. Per-"
        "credential rate limits, audit/usage correlation, daily reconciliation and signed "
        "webhooks are in place, and staging can run the hosted MCP under wake/sleep. "
        "Pre-production: hosted ci / verdict passes, but there is no staging or real-tenant (W3) run, "
        "no published npm package or deployed hosted MCP, and no governed external action.",
        [
            "packages/access-kit/src/access-operations.mjs",
            "packages/access-kit/src/profile360.mjs",
            "packages/access-kit/src/profile360-tools.mjs",
            "packages/access-kit/test/profile360.test.mjs",
            "services/api/shared/freshness/source_watermarks.py",
            "services/api/shared/freshness/slot_freshness.py",
            "services/api/tests/unit/test_profile360_source_freshness.py",
            "services/api/tests/unit/test_profile_resolve_post.py",
            "scripts/release/staging_customer_services.py",
            "docs/architecture/target/mcp-api-cli-access-kit.md",
            "docs/operations/runbooks/ACCESS_KIT_W3_CERTIFICATION.md",
        ],
    ),
]


BLOCKERS: list[Blocker] = [
    Blocker(
        "pre-production-blocker",
        "Access Kit has no real-tenant end-to-end certification (W3)",
        "Access Kit (MCP / CLI / API)",
        "Run docs/operations/runbooks/ACCESS_KIT_W3_CERTIFICATION.md in staging: two synthetic "
        "tenants, ingest to Profile360 over API, CLI, local and hosted MCP, cross-tenant denial "
        "and usage reconciliation, recording request IDs.",
    ),
    Blocker(
        "pre-production-blocker",
        "Hosted Access Kit MCP is not deployed in any environment",
        "Access Kit (MCP / CLI / API)",
        "Follow the ordered staging enablement in docs/operations/STAGING-WAKE-SLEEP.md "
        "(repository, image, enabled flag with digest, live AetherStagingDeploy policy).",
    ),
    Blocker(
        "pre-production-blocker",
        "Pattern discovery detectors have no measured precision/recall on production data",
        "pattern discovery",
        "Run discovery in shadow on a pilot tenant, collect analyst verdicts until each "
        "kind has calibration evidence, and record precision per kind before surfacing "
        "patterns to customers",
    ),
    Blocker(
        "release-blocker",
        "Smart contracts pre-audit hardening done; external certification still required",
        "smart contracts / proofs / rewards",
        "Commission external audit (Trail of Bits / OpenZeppelin / Spearbit / Halborn) "
        "before any mainnet deployment with real funds; run `make audit-prep` first",
    ),
    Blocker(
        "release-blocker",
        "Production infra not provisioned; secrets not configured",
        "deployment / cloud readiness",
        "Provision Terraform stack; run scripts/bootstrap_aws_secrets.py",
    ),
    Blocker(
        "release-blocker",
        "Agent Layer hosted mode requires durable storage (Redis or equivalent)",
        "graph mutation safety",
        "Enable hosted control-plane storage per docs/architecture/AGENT-LAYER-PRODUCTION.md",
    ),
    Blocker(
        "pre-production-blocker",
        "ML model artifacts not trained/published for serving",
        "deployment / cloud readiness",
        "Run training pipelines in services/ml, then `make ml-artifacts` (ML_ARTIFACT_BUCKET + ML_SERVING_URL required)",
    ),
    Blocker(
        "pre-production-blocker",
        "Dune feeder requires DUNE_BACKEND env var; ingest disabled until staging backend provisioned",
        "Dune / data-lake feeders",
        "Set DUNE_BACKEND=s3 or DUNE_BACKEND=postgres in staging/prod to activate feeder (AETHER_ENV guard removed)",
    ),
    Blocker(
        "scale-blocker",
        "No staging load baselines recorded; run `make load-baselines` against staging to record",
        "scale readiness",
        "Run `make load-baselines STAGING_URL=<url>` against staging; commit CSV results and update docs/operations/LOAD-BASELINES.md",
    ),
    Blocker(
        "scale-blocker",
        "Neptune capacity/cost and identity-merge throughput unvalidated",
        "Neptune relationships (H2H/H2A/A2H/A2A)",
        "Provision staging Neptune; replay synthetic merge workload; record limits",
    ),
    Blocker(
        "release-blocker",
        "Economic domains have zero PARTNER_LIVE providers: every first-release "
        "provider in the certification matrix resolves to CREDENTIAL_WAITING (code-complete, infra-defined, "
        "credential-gated), none validated against a live endpoint",
        "provider certification plane",
        "Follow docs/product/productization/staging-capstone/CREDENTIAL_WAITING_PROMOTION_GUIDE.md: "
        "supply per-provider credentials/RPC, replay -> sandbox -> partner_live validate, "
        "capture pilot evidence; `make credentialless-certification-strict` gates the floor",
    ),
    Blocker(
        "pre-production-blocker",
        "Distributed tracing is a seam only: W3C traceparent helpers and "
        "correlation-id propagation exist (shared/observability.py, gated on "
        "AETHER_OTEL_ENABLED), but no OpenTelemetry SDK, spans, or exporter "
        "are integrated — the seam must not be mistaken for observability coverage",
        "observability / tracing",
        "Integrate the OpenTelemetry SDK behind the existing seam (span creation at "
        "ingestion/jobs/outbox hops, OTLP exporter), provision a collector in staging, "
        "and validate trace continuity across enqueue -> worker -> bus",
    ),
    Blocker(
        "pre-production-blocker",
        "The x402 settlement observer and lifecycle consumers are wired but have "
        "never run against a deployment, so on-chain verification against a live "
        "tenant RPC and which mapper-owned tables populate (payment_intents, "
        "settlement_events) is unverified",
        "agentic_x402_productization",
        "Report a real x402 payment through POST /v1/x402/capture in staging with a "
        "tenant RPC credential, and record the settlement verdict and which tables "
        "populate"
    ),
    Blocker(
        "pre-production-blocker",
        "Derivatives materializer is built and flag-gated off by default, but has "
        "never run on venue data, and the entitlement guard (guards.py), usage "
        "meter sink and graph projections (graph_mutations.py) are still not wired",
        "derivatives intelligence",
        "Enable the materializer in staging against a read-only venue credential, "
        "then install the plan-entitlement resolver and metering sink",
    ),
    Blocker(
        "pre-production-blocker",
        "Derivatives market streams run on the local transport; Kafka topics not provisioned",
        "derivatives intelligence",
        "Provision Kafka topics in staging; re-run stream gap/recovery validation against the real transport",
    ),
    Blocker(
        "pre-production-blocker",
        "Gold ClickHouse DDL for economic domains unexecuted (no ClickHouse in CI)",
        "interoperability intelligence",
        "Apply gold_{stablecoin_flows,derivatives_exposure,interop_paths} DDL in staging ClickHouse and validate materialization",
    ),
    Blocker(
        "pre-production-blocker",
        "Payment rail observability has no live provider polling fetch and no live "
        "provider validated in staging; the plane is webhook-primary + staleness "
        "reconciliation + records-driven sync with all rollout flags default OFF",
        "payment rail observability",
        "Supply a verified per-provider polling endpoint + credential, implement "
        "_fetch_poll_records for a configured provider, and validate one provider "
        "end-to-end in staging before enabling AETHER_PAYMENT_RAILS_ENABLED",
    ),
]


# ---------------------------------------------------------------------------
# SDK platform readiness ladder
# ---------------------------------------------------------------------------
# One aggregate "SDKs" score hid that the platforms are at different stages,
# and that none can be installed from a public registry yet. Each platform is
# placed on a cumulative ladder: its level is the highest rung whose evidence
# holds with every rung below it also holding. Rungs L0-L3 and L5 are derived
# from the tree; L4, L6 and L7 are external facts no file can prove, so they
# are declared here and must only be flipped with the evidence named in
# SDK_EXTERNAL_EVIDENCE.

SDK_LADDER = {
    0: "source",
    1: "tested",
    2: "install documented",
    3: "release pipeline",
    4: "published",
    5: "onboarding issues its key",
    6: "first event from an install",
    7: "production at scale",
}

# platform -> (source dir, test glob, install doc, publish job, onboarding sdk id, expected key kind)
SDK_PLATFORMS: dict[str, tuple[str, str, str, str, str, str]] = {
    "web": ("packages/sdk/web/src", "packages/sdk/web/test/*.test.ts",
            "docs/reference/developers/sdk/web/verify-installation.md", "publish-npm", "web", "publishable"),
    "react": ("packages/sdk/web/src/react.tsx", "packages/sdk/web/test/react-*.test.tsx",
              "docs/reference/developers/sdk/react/verify-installation.md", "publish-npm", "react", "publishable"),
    "react-native": ("packages/sdk/react-native/src", "packages/sdk/react-native/src/__tests__/*.test.ts",
                     "docs/reference/SDK-REACT-NATIVE.md", "publish-npm", "react-native", "publishable"),
    "ios": ("packages/sdk/ios/Sources", "packages/sdk/ios/Tests/**/*.swift",
            "docs/reference/developers/sdk/ios/verify-installation.md", "publish-cocoapods", "ios", "publishable"),
    "android": ("packages/sdk/android/src/main", "packages/sdk/android/src/test/**/*.kt",
                "docs/reference/developers/sdk/android/verify-installation.md", "publish-android", "android", "publishable"),
    "server": ("packages/sdk/server/src", "packages/sdk/server/src/*.test.ts",
               "packages/sdk/server/README.md", "publish-npm", "server", "secret"),
}

# External rungs, declared. Flip one only with the named evidence in hand.
SDK_EXTERNAL_EVIDENCE = {
    4: "the package resolves from its public registry at the release version "
       "(npm view / pod trunk info / Maven Central search)",
    6: "first_sdk_event recorded by activation for a tenant using a key minted "
       "for this platform",
    7: "sustained production traffic from this platform within its SLOs",
}
SDK_EXTERNAL_RUNGS: dict[str, dict[int, bool]] = {
    platform: {4: False, 6: False, 7: False} for platform in SDK_PLATFORMS
}


def _onboarding_key_kind(sdk_id: str) -> str | None:
    """The keyKind onboarding gives one SDK, read from onboarding-model.ts."""
    path = ROOT / "apps/aether-web/src/pages/onboarding/onboarding-model.ts"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    m = re.search(r"id: '" + re.escape(sdk_id) + r"',.*?keyKind: '(publishable|secret)'", text, re.S)
    return m.group(1) if m else None


def _publish_job_exists(job: str) -> bool:
    path = ROOT / ".github/workflows/publish-sdk.yml"
    return path.exists() and re.search(rf"^  {re.escape(job)}:\s*$", path.read_text(), re.M) is not None


def sdk_platform_readiness() -> list[dict]:
    """Place every SDK platform on the L0-L7 ladder from tree evidence + declared facts."""
    out: list[dict] = []
    for platform, (src, tests, doc, job, sdk_id, key_kind) in SDK_PLATFORMS.items():
        rungs = {
            0: (ROOT / src).exists(),
            1: any(ROOT.glob(tests)),
            2: (ROOT / doc).exists(),
            3: _publish_job_exists(job),
            4: SDK_EXTERNAL_RUNGS[platform][4],
            5: _onboarding_key_kind(sdk_id) == key_kind,
            6: SDK_EXTERNAL_RUNGS[platform][6],
            7: SDK_EXTERNAL_RUNGS[platform][7],
        }
        level = -1
        for rung in sorted(rungs):
            if not rungs[rung]:
                break
            level = rung
        next_rung = level + 1 if level < 7 else None
        out.append({
            "platform": platform,
            "level": level,
            "level_name": SDK_LADDER.get(level, "none"),
            "rungs": {f"L{k}": v for k, v in rungs.items()},
            "met_above_level": [f"L{k}" for k, v in rungs.items() if v and k > level],
            "next": (
                None if next_rung is None
                else f"L{next_rung} {SDK_LADDER[next_rung]}"
                + (f": {SDK_EXTERNAL_EVIDENCE[next_rung]}" if next_rung in SDK_EXTERNAL_EVIDENCE else "")
            ),
        })
    return out


# ---------------------------------------------------------------------------
# Live consistency checks (run every time; these keep the report honest)
# ---------------------------------------------------------------------------


@dataclass
class LiveCheck:
    name: str
    cmd: list[str]


LIVE_CHECKS: list[LiveCheck] = [
    LiveCheck("Version alignment", ["python", "scripts/bump_version.py", "--check"]),
    LiveCheck("Source-linked docs drift (strict)", ["python", "scripts/docs_drift.py", "--strict"]),
    LiveCheck("Contract / event / consent alignment", ["python", "scripts/validate_contracts.py"]),
    LiveCheck("SDK release alignment", ["python", "scripts/validate_sdk_release_alignment.py"]),
    LiveCheck(
        "Agentic x402 lifecycle consent map",
        ["python", "-m", "pytest", "tests/unit/test_event_registry_agentic_x402.py", "-q", "--tb=short"],
    ),
    LiveCheck(
        "Economic domain registry integrity",
        ["python", "-m", "pytest", "tests/unit/test_event_registry_economic_domains.py", "-q", "--tb=short"],
    ),
    LiveCheck(
        "Credentialless certification (first-release providers >= CREDENTIAL_WAITING)",
        ["python", "scripts/credentialless_certification.py", "--strict"],
    ),
    LiveCheck(
        "Credentialless chaos/recovery suite",
        ["python", "-m", "pytest", "tests/chaos/", "-q", "--tb=short"],
    ),
]


# ---------------------------------------------------------------------------
# Historical reconstruction readiness (contextual truth convergence, C2)
# ---------------------------------------------------------------------------
# "As of" / "known then" answers are only authoritative where every graph write
# is ledgered (enforce), and ledger/projection parity plus the replay digest
# have been verified against a deployed graph. Each condition is read from tree
# evidence; the verification record is written by a staging run, never by hand.

GRAPH_HISTORY_EVIDENCE = "config/release/evidence/graph_history_parity.json"
GATEWAY_MODE_SETTING = "AETHER_MUTATION_GATEWAY_MODE"


def _manifest_gateway_mode(profile: str) -> str:
    path = ROOT / "config/release/feature_flags" / f"{profile}.yaml"
    if not path.exists():
        return "off"
    import yaml

    data = yaml.safe_load(path.read_text()) or {}
    settings = (((data.get("runtime") or {}).get("flags") or {}).get("task_settings")) or {}
    return str(settings.get(GATEWAY_MODE_SETTING) or "off")


def _manifest_auto_enforce(profile: str) -> bool:
    path = ROOT / "config/release/feature_flags" / f"{profile}.yaml"
    if not path.exists():
        return True
    import yaml

    data = yaml.safe_load(path.read_text()) or {}
    settings = (((data.get("runtime") or {}).get("flags") or {}).get("task_settings")) or {}
    return str(settings.get("AETHER_MUTATION_GATEWAY_AUTO_ENFORCE", "true")).lower() not in ("false", "0", "no")


def historical_reconstruction_readiness() -> dict:
    """``historical_reconstruction_ready``: writers migrated, enforce active,
    parity verified, digest verified. Every condition must hold."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from validate_graph_write_paths import scan
    finally:
        sys.path.pop(0)
    direct_writers = sorted(scan())
    modes = {profile: _manifest_gateway_mode(profile) for profile in ("staging", "production")}
    evidence_path = ROOT / GRAPH_HISTORY_EVIDENCE
    evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else {}
    conditions = {
        "writers_migrated": not direct_writers,
        # Enforce is active when the manifest says so, or when production runs
        # shadow with auto-enforcement and parity is verified (each verified
        # tenant is then written through enforce).
        "enforce_active": modes["production"] == "enforce" or (
            modes["production"] == "shadow" and _manifest_auto_enforce("production")
            and evidence.get("parity_verified") is True and evidence.get("digest_verified") is True),
        "parity_verified": evidence.get("parity_verified") is True,
        "digest_verified": evidence.get("digest_verified") is True,
    }
    next_steps = []
    if direct_writers:
        next_steps.append(f"migrate {len(direct_writers)} direct graph writer(s) to the gateway")
    if not (conditions["parity_verified"] and conditions["digest_verified"]):
        next_steps.append(
            f"run the gateway in shadow on staging and record parity + replay digest "
            f"evidence in {GRAPH_HISTORY_EVIDENCE}"
        )
    if not conditions["enforce_active"]:
        next_steps.append("after verified parity, set the production gateway mode to shadow "
                          "(auto-enforce promotes each verified tenant) or to enforce")
    return {
        "historical_reconstruction_ready": all(conditions.values()),
        "conditions": conditions,
        "gateway_modes": modes,
        "direct_writers": direct_writers,
        "evidence": GRAPH_HISTORY_EVIDENCE if evidence else None,
        "next": next_steps,
    }


def _check_agentic_x402_files() -> list[str]:
    """Return list of missing required agentic x402 productization files."""
    required = [
        "packages/shared/x402-lifecycle.ts",
        "packages/sdk/web/src/index.ts",
        "services/api/value/x402/lifecycle_mapper.py",
        "services/api/value/x402/settlement_observer.py",
        "services/api/identity/profile/agent.py",
        "services/api/tests/agentic_x402/test_tenant_isolation.py",
        "services/api/tests/agentic_x402/test_x402_lifecycle_mapper.py",
        "services/api/tests/agentic_x402/test_settlement_observer.py",
    ]
    missing = [p for p in required if not (ROOT / p).exists()]
    return missing

TEST_CHECKS: list[LiveCheck] = [
    LiveCheck("Python tests (core)", ["python", "-m", "pytest", "tests/", "-q", "--tb=short"]),
    LiveCheck(
        "Python tests (ML)",
        ["python", "scripts/run_ml_tests.py"],
    ),
]

# Guardrail artifacts that must exist for the cloud/PR workflow contract.
REQUIRED_ARTIFACTS = [
    ".github/pull_request_template.md",
    ".github/CODEOWNERS",
    "config/environments/.env.example",
    ".github/workflows/ci.yml",
    ".github/workflows/repo-health.yml",
    "scripts/repo_doctor.py",
    "docs/product/productization/aether_productization_audit.md",
]


def _platform_version() -> str:
    text = (ROOT / "pyproject.toml").read_text()
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else "unknown"


def _run_check(check: LiveCheck) -> tuple[bool, str]:
    # A portable "python" argv must run on this gate's own interpreter — the
    # system python's site-packages are exactly what the toolchain gate
    # rejects, and running checks there fails them for the wrong reason.
    argv = list(check.cmd)
    if argv and argv[0] == "python":
        argv[0] = sys.executable
    proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
    output = (proc.stdout + proc.stderr).strip()
    tail = "\n".join(output.splitlines()[-6:]) if output else ""
    return proc.returncode == 0, tail


def main() -> None:
    parser = argparse.ArgumentParser(description="Aether production status routine")
    parser.add_argument(
        "--strict", action="store_true", help="Exit 1 if any live consistency check fails"
    )
    parser.add_argument(
        "--with-tests", action="store_true", help="Also run the Python test suites (slower)"
    )
    parser.add_argument("--json", metavar="PATH", help="Write machine-readable report to PATH")
    args = parser.parse_args()

    version = _platform_version()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    print("=" * 74)
    print(f"AETHER PRODUCTION STATUS — v{version} — {now}")
    print("=" * 74)

    # -- live checks --------------------------------------------------------
    checks = list(LIVE_CHECKS) + (list(TEST_CHECKS) if args.with_tests else [])
    check_results: list[dict] = []
    print("\nLIVE CONSISTENCY CHECKS")
    print("-" * 74)
    for check in checks:
        ok, tail = _run_check(check)
        check_results.append({"name": check.name, "passed": ok, "tail": tail})
        print(f"  [{'PASS' if ok else 'FAIL'}]  {check.name}")
        if not ok and tail:
            for line in tail.splitlines():
                print(f"          {line}")
    if not args.with_tests:
        print("  [SKIP]  Python test suites (pass --with-tests to run)")

    # -- agentic x402 file check --------------------------------------------
    missing_agentic = _check_agentic_x402_files()
    print("\nAGENTIC x402 PRODUCTIZATION FILES")
    print("-" * 74)
    if missing_agentic:
        for p in missing_agentic:
            print(f"  [MISSING]  {p}")
        print("  -> agentic_x402_productization: BLOCKED (required files missing)")
    else:
        print(f"  [PASS]  all {len(missing_agentic) + 8} required agentic x402 files present")

    # -- guardrail artifacts -------------------------------------------------
    missing_artifacts = [p for p in REQUIRED_ARTIFACTS if not (ROOT / p).exists()]
    print("\nGUARDRAIL ARTIFACTS")
    print("-" * 74)
    if missing_artifacts:
        for p in missing_artifacts:
            print(f"  [MISSING]  {p}")
    else:
        print(f"  [PASS]  all {len(REQUIRED_ARTIFACTS)} required artifacts present")

    # -- scorecard -----------------------------------------------------------
    print("\nHISTORICAL MATURITY INDEX  (0 absent .. 5 production+scale ready)")
    print("  NON-AUTHORITATIVE for release eligibility — blends independent")
    print("  conditions into one scalar. Authoritative signal: multidimensional")
    print("  readiness model (make readiness-status / scripts/readiness_status.py).")
    print("-" * 74)
    width = max(len(a.name) for a in AREAS) + 2
    for area in AREAS:
        print(f"  {area.score}/5  {area.name:<{width}} {area.level}")
    overall = round(sum(a.score for a in AREAS) / len(AREAS), 2)
    print("-" * 74)
    print(f"  Historical maturity index: {overall}/5 — non-authoritative; see make readiness-status.")

    # -- SDK platform ladder --------------------------------------------------
    sdk_ladder = sdk_platform_readiness()
    print("\nSDK PLATFORM READINESS  (L0 source .. L7 production at scale; cumulative)")
    print("-" * 74)
    for row in sdk_ladder:
        extra = f"  (also met: {', '.join(row['met_above_level'])})" if row["met_above_level"] else ""
        print(f"  L{row['level']}  {row['platform']:<14} {row['level_name']}{extra}")
        if row["next"]:
            print(f"        next: {row['next']}")

    # -- historical reconstruction -------------------------------------------
    history = historical_reconstruction_readiness()
    print("\nHISTORICAL RECONSTRUCTION  (graph time travel is authoritative only when ready)")
    print("-" * 74)
    for name, met in history["conditions"].items():
        print(f"  [{'PASS' if met else 'OPEN'}]  {name}")
    print(f"  gateway modes: {history['gateway_modes']}")
    print(f"  historical_reconstruction_ready: {history['historical_reconstruction_ready']}")
    blockers = list(BLOCKERS)
    if not history["historical_reconstruction_ready"]:
        blockers.append(Blocker(
            "pre-production-blocker",
            "Graph history is not yet authoritative: 'as of' / 'known then' answers "
            "cannot be guaranteed complete in production.",
            "graph history (temporal 360)",
            "; ".join(history["next"]),
        ))

    # -- blockers -------------------------------------------------------------
    print("\nBLOCKERS")
    print("-" * 74)
    for b in blockers:
        print(f"  [{b.severity}] {b.summary}")
        print(f"      area: {b.area}")
        print(f"      next: {b.next_step}")

    failed = [c for c in check_results if not c["passed"]] + (
        [{"name": f"missing artifact: {p}"} for p in missing_artifacts]
    ) + (
        [{"name": f"missing agentic file: {p}"} for p in missing_agentic]
    )

    print("\n" + "=" * 74)
    if failed:
        print(
            f"RESULT: {len(failed)} live check(s) failed — repo state and report "
            "may disagree. Fix these before trusting the scorecard."
        )
    else:
        print("RESULT: all live checks passed — scorecard is consistent with repo state.")
    print("=" * 74)

    if args.json:
        payload = {
            "version": version,
            "generated_at": now,
            # `overall_score` is retained for backward compatibility but is the
            # non-authoritative historical maturity index. Do not use it to
            # determine release eligibility — use the multidimensional model.
            "overall_score": overall,
            "historical_maturity_index": overall,
            "historical_maturity_index_scale": "0-5",
            "authoritative_release_signal": False,
            "canonical_readiness_model": "config/readiness_model.yaml",
            "canonical_readiness_tooling": "scripts/readiness_status.py",
            "areas": [{**asdict(a), "level": a.level} for a in AREAS],
            "sdk_platform_readiness": sdk_ladder,
            "blockers": [asdict(b) for b in blockers],
            "historical_reconstruction": history,
            "live_checks": check_results,
            "missing_artifacts": missing_artifacts,
        }
        Path(args.json).write_text(json.dumps(payload, indent=2) + "\n")
        print(f"\nJSON report written to {args.json}")

    if args.strict and failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
