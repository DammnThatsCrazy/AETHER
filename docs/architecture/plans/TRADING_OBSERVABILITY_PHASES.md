---
title: WO-18 — Trading Observability
slug: plans/trading-observability-phases
section: architecture
visibility: I
audience: [architect, dev-senior, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# WO-18 — Trading Observability

People and their AI agents trade through wallets, aggregators, brokers and
prediction markets. WO-18 makes Aether the **observation record for that
trading**: who decided, which agent acted for whom, which platforms an order
went through, which gates a desk ran, and what came of it, with coverage that
shows its own gaps. Aether never trades, signs or moves funds
([ADR-015](../decisions/ADR-015-trading-observability.md),
[ADR-012](../decisions/ADR-012-observation-only-everywhere.md)). The contract
is [TRADING_OBSERVABILITY](../../reference/source-of-truth/TRADING_OBSERVABILITY.md).

## Steps

| Step | What | Where |
|---|---|---|
| S1 | Platform registry: 94 references (88 names, 27 categories, 103 ID keys, 59 hostnames) generated from the evidence workbook; exact normalizers for chain, address, ID and hostname; a catalog that classifies a step or a route of up to 16 steps as `known`, `unknown` or `ambiguous` | `packages/shared/contracts/trading-platform-registry.json`, `services/api/graph/web3/trading_platforms.py` |
| S2 | Observation model: 15 kinds mapped onto existing canonical events, explicit attribution, per-kind detail rules, exact decimals, execution and secret fields refused | `connectors/external_account_observability/trading.py` |
| S3 | Intake, graph and coverage: single and batch (1–100) intake with idempotent replay (`duplicate` on the same digest, `conflict` otherwise), consent per human, spine projection, graph edges, per-source coverage with numerators and denominators | `trading_service.py`, `trading_graph.py`, `trading_coverage.py`, `trading_routes.py` |
| S3b | Label feeds: the tenant's private Dune label queries (grant, schedule, hourly refresh, rollback, revoke) and the operator Olympus Labs feed with per-tenant grants | `connectors/dune_feeder/platform_labels.py`, `scheduler.py` |
| S4 | Surfaces: Profile "Trading & DeFi" activity, Agent 360 trading decisions, the Trading platforms page (coverage dashboard, label sources, search, Dune setup) | `apps/aether-web/src/features/trading/`, `pages/settings/integrations/trading-platforms.tsx`, `@aether/ui` `TradingActivity` |
| S5 | Access Kit reads: `trading.activity`, `trading.agent`, `trading.coverage`, `trading.platforms`, `trading.classify` (CLI and MCP), kept off delegated OAuth sessions | `packages/access-kit/src/trading-*.mjs` |
| S6 | Fixture journeys: a Solana Phantom → Jupiter → Raydium route with a rejection, an Alpaca paper bracket order with partial fills, a fee and a broker-held stop, and a Hyperliquid testnet perp agent | `services/api/tests/fixtures/trading/`, `tests/unit/test_trading_journeys.py` |
| S7 | Flags on in staging only, storage policies, subject erasure (`trading_observations` in `agentic_observability_records`), registries, docs | `config/release/feature_flags/staging.yaml` |

## Flags

`FEATURE_TRADING_OBSERVABILITY` turns on intake and the reads.
`FEATURE_TRADING_PLATFORM_LABELS` turns on the Dune and Olympus label feeds and
label search. Both default off. Staging turns both on; production stays off.
`AETHER_OLYMPUS_TRADING_PLATFORM_QUERY_IDS` is the operator allowlist for the
shared feed and is empty by default. Intake also needs
`AGENTIC_OBSERVABILITY_ENABLED` and `AGENTIC_EXTERNAL_ACCOUNTS_ENABLED`, which
default on.

## Not in WO-18

- Submitting observations through the Access Kit. The kernel offers reads and
  `/v1/batch` observations only; trading observations go to the REST intake.
- Live provider captures. They run at staging with approval; the journey tests
  use synthetic fixtures in each provider's shape.
- A Value 360 trading slot and the development → staging promotion. Both are
  decided separately.
