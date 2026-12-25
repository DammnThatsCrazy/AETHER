---
title: Kyber Economic Observability
slug: concepts/kyber-economic-observability
section: operations
visibility: I
audience: [dev-senior, ops]
status: stable
since_version: 0.1.0
source_files: [services/api/value/economic/routes.py, services/api/identity/profile/routes.py, packages/shared/economic-metrics.ts]
related: [concepts/economic-value-framing, concepts/unified-economic-graph]
source_hashes:
  "packages/shared/economic-metrics.ts": "sha256:f91cd055d9a191bda609447574e91fd47fb083e12c69da6b4c170b280ed9f16f"
  "services/api/identity/profile/routes.py": "sha256:122e1599e961168bac567dd6ed0988f90a61bc878190e06c62399fd8222be977"
  "services/api/value/economic/routes.py": "sha256:90e1fb84f6cd23dac89146011c5b72a41a780969576dc7f660cd2b54039a207f"
---

# Aether — Kyber Economic Observability

## Overview

The Kyber operator console surfaces economic observability for platform operators. This gives operators visibility into tenant economic health, data quality, attribution confidence, and system integrity.

## Operator Dashboard Sections

### Economic Flow
- Tenant-level Total Value Observed
- Web2 / Web3 / Agentic / Campaign domain split
- Trend over time windows (24h, 7d, 30d, 90d)

### Data Quality Warnings
- **Mixed Currency** — Aggregations spanning multiple native currencies
- **Stale Prices** — Token prices older than threshold (default: 1 hour)
- **Missing Prices** — Positions without USD conversion
- **Partial Source Coverage** — Not all data connectors active

### Attribution Confidence
- Campaign attribution model in use (first_touch, last_touch, linear, etc.)
- Average attribution confidence score
- Low-confidence attributions flagged for review
- Cross-domain attribution (campaign → Web3 activity)

### Protocol TVL Tracking
- Per-protocol TVL snapshots
- TVL by chain, token, contract
- Derivative / bridge double-counting risk flags

### x402 Settlement Health
- Settlement success rate
- Settlement failure rate
- Average settlement latency
- Abandoned settlements with reasons

### Agent Spend Monitoring
- Agent budget utilization
- Spend anomalies (sudden spikes, budget exhaustion)
- Per-agent ROI / ROAS
- Service dependency concentration

### Tenant Isolation Audit
- Cross-tenant query verification
- Tenant-scoped metric validation
- Isolation breach detection (should always be zero)

## API Endpoints

```
GET /v1/economic/overview                    → Tenant economic overview
GET /v1/economic/warnings                    → Tenant-wide warnings
POST /v1/economic/attribution-runs/{run_id}/model-validation → Record an exact run/config lineage check
GET /v1/profile/{id}/economic                → Economic profile: financials and on-chain asset composition (profile service)
GET /v1/profile/{id}/economic/web2           → TradFi signals; requires `credit` consent, 403 without it (profile service)
GET /v1/profile/{id}/economic/web3           → Asset composition, PNL and trading profile (profile service)
GET /v1/profile/{id}/economic/agentic        → Agentic/x402 spend, service calls, settlement success rate
GET /v1/profile/{id}/economic/campaigns      → Campaign-attributed value
GET /v1/profile/{id}/economic/warnings       → Missing and stale dimensions, behavioral anomalies, measured data contradictions (profile service)
```

The GET routes require `read`; the lineage check requires `write`. It validates
run/config lineage but does not itself approve or calibrate the model. A
separate `POST /v1/economic/attribution-runs/{run_id}/model-approval` requires
tenant-admin permission and records an approval or rejection bound to the exact
validated run and configuration. This is an approval record, not calibration
evidence. `POST /v1/economic/attribution-runs/{run_id}/confidence-evaluation`
requires an authenticated principal and `write` permission. It evaluates only
canonical credit touchpoint temporal eligibility, with bounded samples, an
exact manifest and source rejoins. Its score does not calibrate model confidence
or verify causal attribution. `/economic/agentic`, `/economic/campaigns`
and the two `/v1/economic` routes are served by `services/api/value/economic/routes.py`; the
other four profile routes are served by `services/api/identity/profile/routes.py`. Each URL has
exactly one handler (`tests/unit/test_route_conflicts.py`).

The `/economic/agentic` breakdown is composed live from payment intents and
settlement events (`AgentProfile360EconomicComposer`); it returns an empty
envelope rather than failing when composition errors occur. Spend in each
native currency is converted to USD through the FX seam, never summed 1:1; if
any currency has no rate the USD total is `null` and a `MISSING_PRICE` warning
names it. `service_call_count` is the agent's execution count only; when that
is absent it stays `null` instead of borrowing the payment-intent count.
`window` (`24h`, `7d`, `30d`, `90d`, `1y`; default `lifetime`) keeps only
activity that occurred inside it, and the timeline is ordered by instant, so
timestamps in different offsets sort correctly.

`/economic/campaigns` reports the profile's own contribution: credits on its
eligible conversions in the window, only for the named campaign when
`campaign_id` is given (`attributed_revenue`). With `campaign_id` it also
reports the campaign's revenue across every profile in the same window
(`campaign_attributed_revenue`), the campaign's spend and `roas` (campaign
revenue over campaign spend, `roas_scope: campaign`); without it, spend and
ROAS are `null`. Spend counts only with an evidenced USD rate; otherwise it is
`null` with `UNPRICED_SPEND`, and unpriced credits give `UNPRICED_REVENUE`.
When any profile's credit in the campaign has no USD value, campaign revenue
and `roas` are `null` with `UNPRICED_CAMPAIGN_REVENUE` and the response is
`partial`: a priced subtotal is never stated as the campaign's revenue.

`/v1/economic/overview` follows the same rules for the tenant: spend is summed
in USD only from rows with an evidenced rate, credits with no priced revenue
are not counted as $0, a total missing either is `null` with `UNPRICED_SPEND`
or `UNPRICED_REVENUE` (naming the unpriced native amounts), and a read past
5000 spend records or conversions adds `TRUNCATED`.

## Implementation

- Backend: `services/api/value/economic/routes.py` and `services/api/identity/profile/routes.py`
- Shared types: `packages/shared/economic-metrics.ts`
- Profile360 integration: `packages/shared/profile360-contract.ts`

## Surface Visibility

- `kyber_internal` surface: Full unredacted economic data with warnings and provenance
- `end_user` surface: Tenant-scoped economic data with visibility controls
