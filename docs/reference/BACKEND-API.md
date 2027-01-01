---
title: Aether Backend API — Endpoint Specification
slug: api/backend-reference
section: reference
visibility: P
audience: [dev-junior, dev-senior, architect]
status: stable
since_version: 0.1.0
source_files: [services/api/tenancy/, services/api/alembic/versions/20261011_agent_delegated_to_namespace.py, services/api/ingestion/, services/api/identity/, services/api/graph/, services/api/journeys/, services/api/intelligence/, services/api/value/, services/api/actions/, services/api/governance/, services/api/workers/, services/api/connectors/, services/api/replay/, services/api/billing/]
canonical_owner: backend@aether
estimated_read_minutes: 60
toc_depth: 3
reviewed_source_commits:
  - {'commit': '0791c025', 'reason': 'Reviewed the social contagion producer fixes: chargeback RiskSignals take observed_at from the reported adjustment time, provider-runtime envelopes stamp provenance.source_trust with their credential class, and promoted FOLLOWS edges carry the latest source observation time. The contagion endpoint row, the social records row and the chargeback paragraph were updated.'}
  - {'commit': '461c56f9', 'reason': 'Reviewed the person vertex change: identity resolution ensures the ENTITY vertex of each resolved canonical person (identity_resolved marker) through the mutation gateway, and POST /v1/entities marks tenant registrations (tenant_registered, registration_source tenant_api); neither overwrites the other.'}
  - {'commit': 'd1173be9', 'reason': 'Reviewed the hard-bounce replay fix: the ingestion worker feeds the Risk360 recipient producer only the canonical silver_comms_facts rows the Silver writer stored or found already stored, so a replayed bounce cites the original fact and a failed write is never assessed. The Risk360 producers paragraph names the renamed hook.'}
  - {'commit': 'd1173be9', 'reason': 'Reviewed the slot cap lift: exact, complete Location360 related joins, Support360 participants and conversation history, Commerce360 product risk and directly evidenced Account360 risk now read available with their limit kept as a disclosed limitation; truncated, incomplete or invalid reads stay degraded. The commerce product risk and Location360 paragraphs were updated.'}
  - {'commit': 'c607780c', 'reason': "Reviewed c607780c (new services/api/journeys/measurement/connectors/ad_accounts.py account-identity/credential-probe module + its tests). It adds no HTTP surface — the doc's /v1/* endpoint tables are unaffected — so no body change was required."}
  - {'commit': '41e8356b', 'reason': "Reviewed 41e8356b (additive /v1/campaign-sources overview/ad-options/connect/test/account/disable/enable endpoints in services/api/journeys/campaign/routes.py, orchestrated by new ad_source_links.py). This spec's Campaign Management Service section documents the /v1/campaigns CRUD surface and does not enumerate the /v1/campaign-sources registry router (covered in docs/reference/api/CAMPAIGN_360_API.md), so the additions are additive to routes this doc does not describe; no body change was required."}
  - {'commit': 'cef18ae4', 'reason': "Reviewed cef18ae4 (new services/api/tenancy/rights_authority canonical package: rights resolver/decision core, generalization gateway, revocation & impact pipeline, durable rights repositories). It adds no HTTP surface on this lane — all seams are library/package-level, fail-closed, and tenant-scoped — so the doc's /v1/* endpoint tables are unaffected; no body change was required."}
  - {'commit': '1f98cb83', 'reason': 'Reviewed 1f98cb83 (rights_authority __init__ surface + additive /v1/rights router for decisions/effective, decisions/{id}, revocations). The router is deliberately NOT wired into main.py (mounting is a later integration phase, matching the unmounted services/api/governance/dsr_propagation precedent), so no live endpoint documented by this spec changed; no body change was required.'}
  - {'commit': '2697ddda', 'reason': "Reviewed 2697ddda (security hardening of the unmounted rights router: actor derived from the authenticated principal instead of client input, /revocations moved from 'read' to the established 'write' scope, ownership-guard documented). All changes are internal to the not-yet-mounted router; no live endpoint documented by this spec changed; no body change was required."}
  - {'commit': 'd8a88e2b', 'reason': 'Reviewed d8a88e2b (docstring-only dispositions on the unmounted rights router: why the durable decision store is a tenant-scoped ledger with tenant (not actor) as the ownership boundary for GET /decisions/{id}, and why read-scoped POST /decisions/effective durably records its section-17 audit outcome while /revocations requires write). No behavior change and no live endpoint documented by this spec changed; no body change was required.'}
  - {'commit': '4cbc67eb', 'reason': "Reviewed 4cbc67eb (services/api/tenancy/rights_authority production seams: server consent evaluator + resolver seam, spine-envelope rights-ref producers, rollout modes, retention + training-manifest adapters). All are library/package-level and additive, and no endpoint was live yet at this commit, so the doc's /v1/* tables were unaffected; no body change was required at this commit."}
  - {'commit': '33dfedb4', 'reason': 'Reviewed 33dfedb4 — the /v1/rights surface is now MOUNTED in main.py (always mounted beside /v1/dsr); the routes carry the rollout-OFF 503 gate and require scalar source/purpose/destination matching RightsDecisionRequest; the durable repositories accept dict-or-model rows. This commit makes /v1/rights live and supersedes the earlier not-wired-into-main.py review notes. Body change: the Rights Authority section below documents the three endpoints and their rollout-gated 503 posture.'}
  - {'commit': '69185729', 'reason': 'Reviewed 69185729 (model-runtime adapter constructor hardening: explicit empty api_key/model/base_url values now override ambient environment values, preserving the documented precedence and fail-closed unconfigured-provider behavior). This is transport configuration behavior with no endpoint or response-shape change; the model-runtime endpoint tables remain accurate.'}
  - {'commit': '0efa07cb', 'reason': 'Reviewed the comparison watchlist client-sync change: watchlist upserts and deletes now carry durable mutation occurrences so retries remain idempotent while A-to-B-to-A and delete/recreate transitions produce distinct feed events. The endpoint inventory remains the same; the client-sync contract note below records the revision semantics.'}
  - {'commit': 'fcfe08b7b', 'reason': 'Reviewed V1/V2 SDK batch observation-envelope parity. Both storage branches preserve the flat normalized event contract and add the same optional Envelope-B projection only when adoption is enabled; no route or response schema changed.'}
  - {'commit': 'af851e21c', 'reason': 'Reviewed CSV import graph-ledger durability and retry recovery. The API surface is unchanged; this reference now records the behavior of the canonical import commit endpoint.'}
  - {'commit': '40af67902', 'reason': 'Reviewed accepted-observation consent receipt references in the batch response and audit metadata. Only durable receipt IDs used for admitted observations are returned; no authorization or billing receipt is fabricated.'}
  - {'commit': 'b8530123', 'reason': 'Reviewed atomic objective idempotency claims in services/api/actions/agent/runtime_repository.py. Retry and changed-content conflict semantics are unchanged; simultaneous first submissions now create one objective. No change to this document is needed.'}
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; the freshness behavior is documented here.'}
  - {'commit': 'fea42ee5', 'reason': 'Reviewed fea42ee5: POST /v1/profile/resolve (identifier in the body, same read authority as GET) and its read-semantic, delegated-MCP and Access Kit capability registration in the middleware; the POST resolve route is documented here.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ce7513cd', 'reason': 'Reviewed ce7513cd: the staging wake-plan job installs PyYAML before the Access Kit MCP helper, and Profile360 economic freshness advances at the computed-results processing boundary (including unchanged re-materializations). No behavior described here changes; this document needs no other change.'}
  - {'commit': '101c57aa', 'reason': 'Default API and CDN hosts moved from the unowned aether.network to api.olympuslabsml.com and cdn.olympuslabsml.com, and the Access Kit package to @olympuslabs/aether-access-kit; any old host in this doc was updated in the same change, behavior otherwise unchanged.'}
  - {'commit': '2676ca17', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': 'f74f8919', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. No route was added or removed; the comms webhook contract change is documented in COMMS_GENERIC_WEBHOOK.md; this document needs no other change.'}
  - {'commit': 'e2e4f6e2', 'reason': 'Reviewed (on top of e2e4f6e2) reported-chargeback payment risk producer for Value360 financial_risk'}
  - {'commit': '90ee04bf', 'reason': 'Reviewed Codex fixes on 90ee04bf: chargeback buyer from the matched purchase, persisted adjustment on replay, conditional decision-id reservation, silver_journey_step_facts storage policy'}
  - {'commit': '3999e7b2', 'reason': 'Support case escalation/reopen Risk360 producer documented next to the chargeback producer.'}
  - {'commit': '77bd50fc', 'reason': 'Disputed-product payment risk producer on catalog products documented next to the chargeback producer.'}
  - {'commit': '4aaaeb25', 'reason': "Reviewed the Communications360 hard-bounce risk producer (signal_from_recipient_hard_bounce, assess_recipients_for_silver_results, ingestion worker hook); documented it in the Risk360 producers paragraph."}
  - {'commit': 'b25c33c3', 'reason': "Reviewed the network-egress location producer fix (graph/geo/location_producers.py): the repeat cache now marks a place only after it is stored. Documented under Geo."}
  - {'commit': 'd26eceb1', 'reason': 'Reviewed the v1.1 Workstream A fixes under services/api/journeys (spend idempotency grain, ad connector currency and cursor rules, campaign keyset pagination, graph structural edges, vendor-only agent labels). Route inventory and contracts listed here are unchanged; behavior detail lives in CAMPAIGN_360_API.md and CAMPAIGN_CONNECTORS.md.'}
source_hashes:
  "services/api/actions/": "sha256:932b4fb97b673e9ddec087e6e3b5549fab5a447fb5eac5810caf74f6947e695f"
  "services/api/alembic/versions/20261011_agent_delegated_to_namespace.py": "sha256:446edfe924829cc75d627af169fb12c975f11f2ab13cf17b735ff14a8fed1c10"
  "services/api/billing/": "sha256:986847be37a3dac7e4d453b9ea81920d647ce1f29b1bf49e7539d6a9597c57f4"
  "services/api/connectors/": "sha256:9181eb64fef8c960bbffb1dd3b37d569d1fa58b94e06cecc621bb278fa16ee23"
  "services/api/governance/": "sha256:12b95a287648568ea64e6398ed0076835601e17e81a22226e36520a208153dc7"
  "services/api/graph/": "sha256:ec89db416b6b450e84846fa110ad17ea76425ed1166e97e5189c2bdfb03fccd5"
  "services/api/identity/": "sha256:4a29d8eda5c3c21ed932c29961d22655f7cef29a7cb9f0558a6786c114854d5f"
  "services/api/ingestion/": "sha256:034ec52918b6b002423f1bc82675e8865bcb78d03b5829105dd3e1127ea4a806"
  "services/api/intelligence/": "sha256:bc3d3b4ab47029d57ad8171580f8201f89c925bb7ced7810ed93a7fa87814c9d"
  "services/api/journeys/": "sha256:f3d2ac96c17572790b3cd78f8c67bdaad9a780f6e99c784fa9b56d9ac11557de"
  "services/api/replay/": "sha256:4b0c52c2af533b644f146864bd01e4ab175540cb41a3f1393c8765a48780cb8e"
  "services/api/tenancy/": "sha256:5e0f535c3096a7d0e03e2c579cd85d32f997f8ee59d639dbcf94217db3df90f7"
  "services/api/value/": "sha256:c45ed412cdacd2e87f2d00f6c1cca04188303dcd419eaf0e0d6bed6c6fb3158d"
  "services/api/workers/": "sha256:39785b07692a998e69c046e092b81ccfaeb6c2ef7c988e85ee19adea7dc84820"
---
# Aether Backend API v0.1.0-alpha.0 — Endpoint Specification

## Overview

The thin-client architecture requires the backend to handle all processing that was previously done client-side. This document specifies all backend endpoints.

## Authentication

All endpoints require an API key passed as:
- Header: `Authorization: Bearer <api-key>`
- Or query parameter: `?apiKey=<api-key>`

Kyber routes take a workforce session cookie instead, or the platform agent's
`X-Kyber-Agent-Key`. See
[Kyber Access Control](source-of-truth/KYBER_ACCESS_CONTROL.md).

Public paths (`/`, `/health`, `/v1/health`, `/v1/metrics`, `/docs`,
`/openapi.json`, `/redoc`) bypass authentication and rate limiting.
`/v1/status/history` is public too; it bypasses API-key auth and the plan
limits but applies its own per-client-IP limit (see below).

## Public Status History

`GET /v1/status/history?days=90` — unauthenticated, read-only feed behind the
public status page's 90-day uptime bars (`VITE_STATUS_HISTORY_URL` in
`apps/public-site`; parsed by `apps/public-site/src/site/status.ts`). Implemented in
`services/api/ingestion/gateway/routes.py` and
`services/api/ingestion/gateway/status_history.py`.

| Query | Default | Rule |
|---|---|---|
| `days` | `90` | Integer 1–90; anything else returns `422`. The window is the `days` UTC dates ending today. |

```json
{
  "generated_at": "2026-09-27T12:00:00+00:00",
  "window_days": 90,
  "start_date": "2026-06-30",
  "end_date": "2026-09-27",
  "components": [
    {
      "name": "api",
      "days": [
        { "date": "2026-09-25", "status": "outage", "uptime_pct": 99.65 },
        { "date": "2026-09-27", "status": "operational", "uptime_pct": 100.0 }
      ]
    },
    { "name": "ingestion", "days": [] }
  ],
  "incidents": []
}
```

- **Components**: `api` (the `/v1/health` top-level status) plus every
  component `/v1/health` reports (`services/api/ingestion/gateway/component_status.py`),
  always listed in that order, each with only the days that have data.
- **Samples**: each API process folds its own `/v1/health` verdict into the
  `status_component_daily` table (one row per UTC day and component holding
  `ok` / `degraded` / `down` / `unknown` sample counts) at most once every
  `STATUS_HISTORY_SAMPLE_INTERVAL_SECONDS` (default 300). The write runs as a
  background task after the liveness response and cannot fail it. The
  `STATUS_HISTORY_RECORDING_ENABLED=false` setting stops recording.
- **Scoring**: `unknown` samples are unobserved and excluded.
  `uptime_pct = (ok + degraded) / (ok + degraded + down)`, rounded *down* to two
  decimals, so a day with any `down` sample never shows 100%. `status` is the
  worst observed sample (`outage` > `degraded` > `operational`).
- **Missing days are omitted**, never reported as 0% or 100%; the page renders
  them as "no data". A period when no API process is serving records no
  samples, so it counts neither for nor against a day's uptime. The feed
  reports what the platform observed about itself. It is not an external
  probe.
- **Public data only**: date, status and uptime per component. No tenant data,
  hostnames, dependency names, error text or sample counts. `incidents` is
  always `[]`, because this feed does not publish incidents.
- **Caching and limits**: `Cache-Control: public, max-age=300,
  stale-while-revalidate=600`, a 60-second in-process response cache, and 60
  requests per minute per client IP (the right-most `X-Forwarded-For` hop,
  which the load balancer appends) before `429` with `Retry-After`. CORS uses
  the same `CORS_ORIGINS` allowlist as every other endpoint.
- **Errors**: when the rollups cannot be read the route returns a generic
  `503` problem body with `Cache-Control: no-store`.

## Plans, Rate Limits & Quotas

Aether uses seven plan tiers: four self-serve (Alpha–Delta) and three
contract (Epsilon, Omicron, Omega). The legacy `FREE`/`PRO`/`ENTERPRISE`
tiers are retained only for backward-compatible key validation and are
mapped to plans automatically (FREE→Alpha, PRO→Beta, ENTERPRISE→Delta).

| Plan     | Display Name | Burst RPM  | Monthly Quota  | Member Cap | Services |
|----------|-------------|------------|----------------|------------|----------|
| Alpha    | Alpha       | 100        | 3,000,000      | 2          | 11       |
| Beta     | Beta        | 500        | 9,000,000      | 3          | 22       |
| Gamma    | Gamma       | 2,000      | 18,000,000     | 5          | 33       |
| Delta    | Delta       | 10,000     | 50,000,000     | 10         | 38       |
| Epsilon  | Epsilon     | Unlimited  | Custom         | Custom     | 41       |
| Omicron  | Omicron     | Unlimited  | Custom         | Custom     | 41       |
| Omega    | Omega       | Unlimited  | Custom         | Custom     | 41       |

**Burst RPM** is enforced per-tenant on a sliding minute window. All API
keys belonging to one tenant share a single RPM pool.

**Monthly quota** is a single pooled counter across all services. It
never blocks: requests beyond the quota are flagged as overage and
metered per-service for billing (see `OverageCalculator`).

**Feature gating** rejects requests for services outside the tenant's
plan with HTTP 403 and a structured `required_plan` upgrade message.

### Platform-wide routes require a platform operator

Every customer owner holds role `admin`, which passes every
`require_permission(...)` check, so the `admin` permission does not separate a
customer from the people who run the platform. The route registry
(`config/route_registry.yaml`) marks every route with an `admin` path segment
and every `/v1/diagnostics/**` route `platform_operator_required`. Exceptions:
public paths (the Stripe webhook), `/kyber` routes (which keep the narrower
Kyber operator gate), and the tenant's own SDK routes `POST
/v1/diagnostics/sdk/heartbeat`, `GET /v1/diagnostics/sdk/health`, `GET
/v1/diagnostics/sdk/health/{sdk_id}` and `GET /v1/diagnostics/sdk/silent`. Only
an admin of a tenant in `PLATFORM_OPERATOR_TENANT_IDS` (plus, in staging, the
first-admin bootstrap tenant) or a Kyber operator passes; members and viewers of
an operator tenant, like everyone else, get `403
ROUTE_POLICY_PLATFORM_OPERATOR_REQUIRED` when the registry is enforced.

Handlers that act on another tenant or on process-global state also check for a
platform operator themselves, so the rule holds when the registry only
observes: tenant create/read/update, admin API-key mint/list/revoke, tenant
deactivation and deletion, the tenant list, the cross-tenant delivery job list, the overage
cycle, `PUT /v1/fraud/config`, `POST /v1/web3/seed`, `GET
/v1/lake/quality/{domain}`, `POST /v1/onchain/listener/configure`, `POST
/v1/x402/graph/snapshot`, `GET /v1/cis/health/global`, the global asset-registry
writers (`POST /v1/assets/*` except `canonicalize`, `POST /v1/admin/assets/*`
apply and register), `POST /v1/valuation/observe`, and the process-wide
diagnostics (errors, report, health, circuit breakers, error resolve/suppress,
observability metrics). Admin billing routes,
SDK drift analysis, the SDK fleet read and CIS tenant governance accept another
tenant's id only from a platform operator. A tenant manages its own account
through `/v1/me/*`, `/v1/account/*` and `/v1/billing/*`.

### Listing tenants

`GET /v1/admin/tenants?limit=&offset=&plan=&status=` returns
`{"tenants": [...], "total": n}` to a platform operator, newest first. `limit`
is 1 to 200 and defaults to 25.

### Administrative tenant cleanup

`DELETE /v1/admin/tenants/{tenant_id}` is a fail-closed destructive operation.
It revokes the tenant's API keys and verifies they left the auth cache, then
runs the same erasure as a customer's own deletion, without the 30-day window
(`docs/reference/source-of-truth/ACCOUNT_LIFECYCLE.md`). A `200` carries
`cleanup_complete: true`, each store's result, and `kept`: every table whose rows
a retention rule keeps, with the count and the reason. If any store fails, the
response is an error; repeat the call to resume. The Stripe subscription is
cancelled first. The deactivation endpoint uses the same credential invalidation
order but retains data for recovery.

### Response Headers

Every successful response carries:

| Header                | Description                                      |
|-----------------------|--------------------------------------------------|
| `X-RateLimit-Limit`   | Burst RPM limit for the tenant's plan            |
| `X-RateLimit-Remaining` | RPM tokens remaining in the current minute     |
| `X-RateLimit-Reset`   | Unix timestamp when the burst window resets      |
| `X-Quota-Limit`       | Plan's monthly request quota                     |
| `X-Quota-Used`        | Requests consumed in the current billing period  |
| `X-Quota-Remaining`   | Requests remaining before overage starts         |
| `X-Quota-Reset`       | ISO 8601 timestamp of next billing period start  |
| `X-Quota-Overage`     | Present (`true`) only when the tenant is in overage |
| `X-Access-Tier`       | Plan-specific access tier label for the matched service |
| `X-Aether-Audit-Event-ID` | Present on attributed Access Kit reads when the audit record is persisted |
| `X-Aether-Usage-Event-ID` | Present on attributed Access Kit reads when the usage event is persisted |

### Error Envelopes

| Status | `error` Code               | Source layer        |
|--------|----------------------------|---------------------|
| 401    | `unauthorized`             | Auth                |
| 403    | `service_not_available`    | Feature gate        |
| 429    | `rate_limit_exceeded`      | Burst RPM           |

`upgrade_url` is `POST /v1/billing/checkout` with `{"plan_tier": upgrade_plan_tier}`, which
starts a Stripe Checkout session. Only self-serve tiers (Beta, Gamma, Delta) get a link: a
429 on Delta, or a 403 whose required plan is a contract tier (Epsilon and above), carries
no upgrade fields.

Example 429:
```json
{
  "error": "rate_limit_exceeded",
  "message": "Burst rate limit exceeded. Limit: 500 RPM.",
  "retry_after_seconds": 12,
  "plan_tier": "beta",
  "upgrade_url": "/v1/billing/checkout",
  "upgrade_method": "POST",
  "upgrade_plan_tier": "gamma"
}
```

Example 403:
```json
{
  "error": "service_not_available",
  "message": "The Autonomy service requires Gamma or higher.",
  "current_plan": "alpha",
  "required_plan": "gamma",
  "upgrade_url": "/v1/billing/checkout",
  "upgrade_method": "POST",
  "upgrade_plan_tier": "gamma",
  "service": "Autonomy",
  "endpoint": "/v1/agent/tasks"
}
```

## Customer-Facing Sign-Up, Auth, and Self-Service

This section separates unauthenticated signup/auth flows from tenant-scoped
self-service APIs. The public endpoints below intentionally bypass API-key auth
so prospective customers can register without one. The Stripe webhook is also
HTTP-unauthenticated but verifies a Stripe-signed payload. Operators should
ensure IP-rate-limiting is active on these paths and alert on
signature-verification failures.

### Public signup/auth/webhook endpoints (no API key required)

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/tenants` | POST | Public tenant sign-up (programmatic / legacy path) |
| `/v1/auth/register` | POST | Email sign-up step 1 — send OTP to the supplied email (20 requests per minute per client IP; 5 codes per address per 15 minutes) |
| `/v1/auth/verify-email` | POST | Email sign-up step 2 — verify OTP, create tenant + first API key (20 requests per minute per client IP; 5 wrong codes per address per 15 minutes, then `429` even for the right code) |
| `/v1/auth/resend-verification` | POST | Resend the OTP if the first email was lost (same IP and per-address limits as `register`) |
| `/v1/auth/login` | POST | Email + password → API key (creates a new key per login). Throttled: 10 attempts per minute per client IP; 5 failed attempts per 15 minutes per address from one client IP (so one caller cannot lock the account holder out); and 25 failed attempts per 15 minutes per address from anywhere. A successful login clears both failure counts; over any limit answers `429`, and `errors[0].limiter` names which limit refused the request. A user with two-step verification on gets `{mfa_required: true, mfa_challenge}` and no credential; `/v1/auth/mfa/verify` finishes the sign-in |
| `/v1/auth/mfa/verify` | POST | Second step for a user with two-step verification. Body: `challenge` (from the first step, 5 minutes, single use) and `code` (current authenticator code, or one unused recovery code). A replayed code is refused; five wrong codes end the challenge. Challenges live in the shared cache, so any API process can finish them. Overlapping requests are serialized per user: only one request can spend a challenge, and a recovery code or authenticator time step is consumed exactly once (a request that cannot take the per-user lock within 3 seconds answers `503`). Answers the same session (or legacy key) as the first step would have. Every first factor fails closed: if the user record cannot be read to check for two-step, sign-in answers `503` instead of issuing a credential |
| `/v1/auth/sso/callback` | POST | Auth0 JWT → session (API key with human sessions off unless `session_required: true`, which refuses before token validation or membership side effects). The Access Kit CLI uses Auth0 Device Authorization and this guard. An unlinked sign-in first links a verified email to its existing user, joins a `PLATFORM_OPERATOR_EMAILS` address to the operator tenant as owner, or accepts a pending organization invitation; otherwise, only when `SSO_SELF_SIGNUP_ENABLED` is on (the staging profile turns it on), a new tenant is provisioned. A first-time sign-up is first answered `{signup_verification_required: true, email}` and a 6-digit code (10 minutes, bound to the Auth0 `sub`) is emailed; the same token sent again with `signup_code` creates the tenant (`SSO_SIGNUP_EMAIL_CODE_REQUIRED`, default on). Returning users and invitations are never asked. Two-step verification applies as for `/v1/auth/login`. A rejected token returns 400 and logs the reason (see [Access Control](../architecture/ACCESS-CONTROL.md#staging-sign-in-internal-only)) |
| `/v1/auth/sso/providers` | GET | List configured SSO providers (no auth), including whether revocable human-session auth is enabled |
| `/v1/auth/recover` | POST | Recover lost API key via signed email |
| `/v1/billing/plans` | GET | Public plan catalog for signup and upgrade discovery |
| `/v1/admin/billing/stripe/webhook` | POST | Stripe-signed webhook (subscription, invoice, and delayed Checkout payment events; delayed activation is fulfilled only after async payment success) |

Delayed Checkout events preserve the billing lifecycle even when delivery order
is not ideal: `checkout.session.async_payment_failed` upserts the customer and
subscription mapping before recording `past_due`, so an early failure is not
lost when the billing-account row does not yet exist. For delayed success,
subscription events remain authoritative for `plan_tier`; the validated tier
requested by Checkout is used only for an interim activation notification.

### Staging operator first-admin bootstrap (not a customer signup path)

The pilot staging task may enable two token-protected bootstrap routes before
an Aether API key exists. They are disabled outside staging and when the
Terraform pilot overlay has not explicitly enabled them. Both require
`X-Aether-First-Admin-Bootstrap-Token`; neither accepts ordinary API-key auth.
The approved operator email is configured server-side and is never caller
selectable.

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/auth/bootstrap/first-admin` | GET | Return only whether the durable claim exists and whether the supplied `X-Aether-First-Admin-Candidate-Key` matches its stored hash; never returns the key or hash. |
| `/v1/auth/bootstrap/first-admin` | POST | Create the staging tenant/admin using `{name, plan_tier, api_key}`. The caller generates and stores the candidate key before the request. The route stores only its hash and echoes the same candidate only to the token-authorized caller; an identical retry is idempotent, while a different key or request conflicts. |

This operational endpoint is not part of customer registration. Keep the
bootstrap token in Secrets Manager and the candidate API key in the protected
GitHub repository secret; neither belongs in source, Terraform state, logs,
or workflow artifacts.

### Self-service caller endpoints (`/v1/me/*`, API key required)

The "me" surface lets a customer manage their own API keys without admin
intervention. Every endpoint scopes to the caller's API key tenant; no
permission gate beyond authentication.

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/me` | GET | Caller profile + plan summary and server-owned graph scope |
| `/v1/me/api-keys` | GET | List caller's API keys (paginated; honours `limit` + `cursor`) |
| `/v1/me/api-keys` | POST | Create a new API key (self-service). Body: `name`; optional `permissions` + `platform`; and `key_class` (`secret`, the default, or `publishable`) with `site_ids` required when the class is publishable |
| `/v1/me/api-keys/{key_id}` | PATCH | Rename an existing API key |
| `/v1/me/api-keys/{key_id}` | DELETE | Revoke an API key |
| `/v1/me/account` | DELETE | Self-service account deletion (GDPR Article 17). Needs a sign-in from the last 15 minutes; an API key is refused. Access ends at once and everything is erased after 30 days |
| `/v1/me/mfa` | GET | Two-step verification status for the signed-in user: `enabled`, `method` (`totp`), `enrolled_at`, `recovery_codes_remaining`. Requires a signed-in user session; API keys get `403` |
| `/v1/me/mfa/enroll` | POST | Start authenticator enrolment: returns `secret` and an `otpauth_uri` for a QR code. Nothing changes until it is confirmed (15 minutes). This and the other three `/v1/me/mfa` POSTs change only the caller's own record, so from a signed-in user session they need `read`, not `write`: a view-only member can turn two-step on and off and replace recovery codes. Other credentials still need `write` |
| `/v1/me/mfa/enroll/confirm` | POST | Body `code` from the authenticator. Turns two-step on and returns 10 recovery codes once; the secret is stored encrypted (`BYOK_ENCRYPTION_KEY`) and only hashes of the recovery codes are kept |
| `/v1/me/mfa/disable` | POST | Body `code` (current code or a recovery code). Turns two-step off. Enrolment confirm, disable and recovery-code replacement take the same per-user lock as `/v1/auth/mfa/verify` and re-read the user inside it (`503` if it is busy) |
| `/v1/me/mfa/recovery-codes` | POST | Body `code`. Replaces every recovery code and returns the new set once |
| `/v1/me/sessions` | GET | The signed-in person's own sessions (`limit` ≤ 100, `offset`), without token hashes. A credential with no user (an API key) lists the tenant's |
| `/v1/me/sessions/{session_id}` | DELETE | Revoke one of your own sessions; a teammate's or another tenant's reads as `404`. From a signed-in user session it needs `read`, so viewers can sign out their own devices (`aether auth logout`) |
| `/v1/me/sessions/revoke-others` | POST | Revoke your other active sessions, never a teammate's. Needs a human session; `read` is enough |

When a member cannot do this themselves (a lost authenticator and recovery
codes, or a lost device), an owner or admin can act for them. Both routes
refuse the organization owner and the caller's own membership (`409`), need
the owner or admin organization role (`403` otherwise), and write an audit
event:

| Path | Method | Description |
|---|---|---|
| `/v1/account/organization/members/{member_id}/two-step/reset` | POST | Turn the member's two-step verification off (secret, recovery codes and any pending enrolment cleared) so they sign in with their first factor and set it up again. `400` if it is already off. Audit event `organization.member.two_step_reset`. Their sessions are left alone |
| `/v1/account/organization/members/{member_id}/sessions/revoke` | POST | Revoke every active session the member holds in this workspace, however much session history they have, and return `revoked_count`. Audit event `organization.member.sessions_revoked` |

`GET /v1/me` includes `graph_scope` with `tenant_id`, `workspace_id`,
`environment_id`, and `scope_model`. In the current
`single_workspace_tenant_v1` model, the workspace is the authenticated tenant
and `environment_id` is the logical graph environment `production`. These
coordinates are server authority: client input, URL state, tenant-record
metadata, and `AETHER_ENV` cannot override them. Multi-workspace selection is
not exposed by this model.

The Access Kit CLI, MCP adapters, and Node client use this tenant API rather
than owning a second authorization or graph path. Attributed reads of account
context, sessions, entities, the observed capability catalog, and owned
continuations, plus continuation creates, are written to the
existing audit ledger and the non-billable `access_interaction` usage
dimension. The API returns durable audit and usage IDs in
`X-Aether-Audit-Event-ID` and `X-Aether-Usage-Event-ID`; the
`X-Aether-Access-Surface` request label is limited to `cli`, `mcp_stdio`,
`mcp_http`, and `access_sdk`; it does not grant permission or choose a tenant.
The package's operation list describes adapter support, not a tenant grant.

The API acts as the Access Kit kernel for calls carrying that label. Each
capability has a class: `query` (reads), `observe` (`POST /v1/batch`),
`write` (the caller's own continuations) and `auth` (the caller's own
sessions). No `act` capability (changing something in the world, such as
sending a message or pausing a campaign) is offered yet. A labelled call to a
route that is not a named capability, or to one classed `act`, answers 403
`ACCESS_KIT_CAPABILITY_UNAVAILABLE`. Each interaction record carries
`protocol` (`cli`, `mcp`, `sdk`) and `interaction_class` beside the
capability. Observations and the agent behavior reads are audited but kept out
of the per-credential operation cap, which applies to every caller of a capped
route; observations are metered by ingestion, not twice.

`/v1/capability-declarations` records the tenant's asserted capability identity for
comparison with the observed catalog. Tool declarations join by the exact tenant,
provider, server and tool tuple. MCP resource declarations include the exact
`resource_uri` and join to the matching observed resource ID; URI path and opaque
identifier case is significant. The digest compares only the fields the declaration
actually asserts and does not verify publisher identity.

### Contact & enterprise inquiries (`/v1/contact/*`)

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/v1/contact/enterprise` | POST | API key | Submit an enterprise inquiry. Persists the inquiry as the durable record (source of truth), then best-effort emails `ENTERPRISE_INQUIRY_EMAIL`. A persistence failure fails the request (never a fake success); an email-delivery failure is non-fatal and the inquiry is retained with a `status` marker. Inquiry PII (name/email/company/message) is written only to the database, never to application logs. |
| `/v1/contact/lead` | POST | Public | Accept a public lead-capture submission (the unified site's contact form, plus the waitlist, early-access and demo-request forms). Persists the lead as a durable row, then best-effort emails `LEAD_NOTIFICATION_EMAIL` (default `team@olympuslabsml.com`). Accepted `lead_type` values: contact topics `pilot`, `product`, `developer`, `security`, `proof`, `research`, and `waitlist`, `early-access`, `demo-request`. The contact form sends its extra field as `use_case` and its organization as `company`. Optional fields: `name`, `company`, `role`, `use_case`, `message`, `source`. Rate-limited by IP. |

### Self-service billing (`/v1/billing/*`)

`/v1/billing/plans` is public for signup and upgrade discovery. The remaining
self-service billing endpoints require an authenticated tenant API key and scope
all returned data to the caller's tenant. Checkout and portal creation remain
Stripe-mediated: they create real Stripe sessions when Stripe billing is enabled
and fully configured, return mocked URLs only in local mock mode, and fail closed
when configuration is incomplete outside local development.

The tenant-facing payment-status endpoint and the Kyber provider-readiness
surface use the provider-safe billing abstraction. That abstraction defaults to
`internal_only` and supports `stripe`, `manual_invoice`, and
`enterprise_contract` behind explicit external-billing flags; no provider secrets
are returned in customer or operator responses.

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/v1/billing/plans` | GET | Public | Plan catalog for self-service signup and upgrades |
| `/v1/billing/checkout` | POST | API key | Create a Stripe Checkout session for `{plan_tier: alpha\|beta\|gamma\|delta, billing_interval?: monthly\|annual}` (default monthly; annual needs the tier's yearly price, otherwise 400), or a local mocked URL in local mock mode |
| `/v1/billing/capability` | GET | API key | Secret-free provider readiness: `status`, `enabled`, `missing` settings when degraded, and `annual_plans` (tiers with a yearly price) |
| `/v1/billing/portal` | POST | API key | Create a Stripe Billing Portal session, or a local mocked URL in local mock mode |
| `/v1/billing/invoices` | GET | API key | List invoices for the caller's tenant |
| `/v1/billing/invoices/{invoice_id}` | GET | API key | Get one invoice's full payload for the caller's tenant |
| `/v1/billing/plan` | GET | API key | Caller-safe contract profile and enabled billing modules |
| `/v1/billing/entitlements` | GET | API key | Caller-safe tenant entitlements |
| `/v1/billing/usage` | GET | API key | Caller tenant usage events for a requested or current billing window |
| `/v1/billing/usage/summary` | GET | API key | Caller tenant usage dimensions, including non-billable visibility meters |
| `/v1/billing/usage/access-reconciliation` | GET | API key (`admin`) | Read-only comparison of the caller tenant's Access Kit audit rows against its non-billable usage events for a requested or current billing window; reports unmatched request IDs, billable events seen, and truncation |
| `/v1/billing/invoice-previews` | GET | API key | Caller-safe invoice previews with internal pricing notes removed |
| `/v1/billing/value-created` | GET | API key | Caller-safe value-created events for value-based billing review; optional `start`/`end` window, `truncated` flags a bounded read |
| `/v1/billing/payment-status` | GET | API key | Caller-safe payment status and active provider mode |

### Kyber revenue-operations billing (`/v1/admin/kyber/revops/*`, admin permission required)

These operator endpoints expose revenue-operations state without returning
billing-provider secrets or customer-hidden pricing rationale. Provider readiness
endpoints are safe to run in internal/offline mode and summarize external billing
configuration only as booleans, provider mode, invoice export mode, and product
mapping status.

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/admin/kyber/revops/overview` | GET | Revenue-operations summary, including billing-model mix |
| `/v1/admin/kyber/revops/contracts` | GET | List tenant contract profiles |
| `/v1/admin/kyber/revops/contracts/{tenant_id}` | GET/POST/PATCH | Read, create, or update one tenant contract profile |
| `/v1/admin/kyber/revops/entitlements/{tenant_id}` | GET/POST | List or create tenant entitlements |
| `/v1/admin/kyber/revops/entitlements/{entitlement_id}` | PATCH | Update one tenant entitlement |
| `/v1/admin/kyber/revops/usage` | GET | List all metered usage events |
| `/v1/admin/kyber/revops/usage/{tenant_id}` | GET | List one tenant's metered usage events for a requested or current billing window |
| `/v1/admin/kyber/revops/metering-events` | POST | Record a metered usage event |
| `/v1/admin/kyber/revops/invoice-previews` | GET | List invoice previews |
| `/v1/admin/kyber/revops/invoice-previews/{tenant_id}/generate` | POST | Generate an invoice preview for a billing window |
| `/v1/admin/kyber/revops/invoice-previews/{invoice_preview_id}` | PATCH | Move an invoice preview through `draft`, `review_ready`, `approved`, or `exported` |
| `/v1/admin/kyber/revops/value-created` | GET | List value-created events |
| `/v1/admin/kyber/revops/revenue-leakage` | GET | List or recalculate revenue leakage signals |
| `/v1/admin/kyber/revops/expansion-billing-opportunities` | GET | List expansion billing opportunities |
| `/v1/admin/kyber/revops/provider-status` | GET | Provider mode, health, sync flags, invoice export mode, and mapping status without secrets |
| `/v1/admin/kyber/revops/product-mappings` | GET | Product/price mapping catalog and mapping completeness without secrets |

### Admin tenant lifecycle (platform operator required)

Deactivation and hard deletion revoke every active credential owned by the
tenant, including durable API-key rows and contained `public_ingest_identifier`
records created by the registration path. Deactivation marks durable API keys
revoked before evicting their Redis entries or marking the tenant inactive; the
validator also refuses to rehydrate a revoked row after a cache miss. Hard
deletion revokes those identifiers before removing the tenant row; deactivation
performs the same revocation even when the tenant is already inactive. Both
responses report the number of API keys and public-ingest identifiers revoked so
operators can verify cleanup.

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/admin/tenants/{tenant_id}/deactivate` | POST | Soft-deactivate tenant (suspends new requests; preserves data) |
| `/v1/admin/tenants/{tenant_id}` | DELETE | Hard-delete tenant (GDPR; cascading) |
| `/v1/admin/tenants/{tenant_id}/deletion/cancel` | POST | Restore a workspace within 30 days of its own deletion request. Body: `{ "reason": "..." }`. Platform operator only |
| `/v1/admin/api-keys/{key_id}` | DELETE | Revoke one tenant API key (platform operator). The cached key is dropped with the row, so it stops working at once; an unknown key is a 404 |

### SDK utilities (`/sdk/*`, API key required)

| Endpoint | Method | Purpose |
|---|---|---|
| `/sdk/identity/resolve` | POST | Compatibility endpoint for SDK journey resume. It ignores unverified wallet, email, and fingerprint claims when selecting an existing identity; those signals must arrive through source-authorized ingestion. A consented first-seen app user ID may establish an app-scoped alias. |

### SDK distribution (`/v1/sdk/sites/*`, API key required)

Registers the properties a tenant installs the SDK on, serves the install
snippet for each, and mints the publishable key bound to a site. Reads are open
to any authenticated member of the tenant; every write requires the `write`
permission, because a site is a credential boundary rather than a preference:
a publishable key travels in page HTML or an app binary, so the site is the
only thing confining it to one property.

A publishable key reaches `POST /v1/batch`, `/v1/track`, `/v1/ingest*`,
`GET /v1/config/sdk/manifest` (its only read, and nothing else under
`/v1/config`), the two journey-handoff POSTs, the two device-integrity POSTs
(`/sdk/device-integrity/challenge` and `/verify`), the visitor's consent
receipt for its own device (`POST /v1/consent/records` for explicit SDK
choices or a canonical receipt),
and three native SDK POSTs:
`/v1/diagnostics/sdk/heartbeat`, `/v1/attribution/deferred/resolve` and
`/v1/attribution/apple-ads/resolve`. Every request except the manifest read
must declare a site it is bound to in `X-Aether-Site`
(`ROUTE_POLICY_SITE_UNDECLARED` / `ROUTE_POLICY_SITE_MISMATCH` otherwise).
A consent receipt sent with a publishable key must carry an `anonymous_id` and
name no other subject: a `user_id` / `subject_id` that differs from it is
refused with 403 `publishable_key_consent_device_scope_only` (not rewritten,
because the receipt's integrity hash covers the subject). The key ships in page
HTML and app binaries, so it may speak for a device, never grant consent for a
person. Consent naming a person is recorded with a secret key or server-side.
The device's receipt still covers that device's identified events: when a person
has no receipt of their own, consent evaluation uses the receipt recorded for the
same anonymous id with no subject, and a person's own receipt (an explicit
denial included) always wins. Consent reads and identity lookups need a secret
key.

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/sdk/sites` | GET | List the tenant's sites (`limit`, `include_revoked`) |
| `/v1/sdk/sites` | POST | Register a site: `name`, `platform` (`web` default, `ios`, `android`, `react_native`), `origins[]` for web or `app_ids[]` (bundle ID / package name) for native, `environment`, optional `app_group` (the tenant's sites for one product, e.g. its iOS app and its website; journey handoff tokens bind to it) |
| `/v1/sdk/sites/{site_id}` | GET | One site plus the keys bound to it and whether it is installable |
| `/v1/sdk/sites/{site_id}` | PATCH | Rename, re-scope origins (web) or app ids (native), change environment or `app_group` (empty string removes it), or revoke |
| `/v1/sdk/sites/{site_id}` | DELETE | Remove the site; refused with 409 while a publishable key is still bound to it |
| `/v1/sdk/sites/{site_id}/install` | GET | The install page: snippet with a placeholder key, bound keys, loader URL, and the first-signal expectation |
| `/v1/sdk/sites/{site_id}/keys` | POST | Mint a publishable key bound to this site; the only response that returns the raw key, and for a web site a pasteable snippet (`snippet` is null for native sites, which configure the key and site id in code) |
| `/v1/sdk/sites/{site_id}/heartbeat` | GET | The install verifier: whether the pasted snippet actually came up, and what it reported |
| `/v1/sdk/sites/{site_id}/live` | GET | The cheap liveness read for a polling dashboard (`live`, `state`, `last_signal`, `age_seconds`) |

Origins are normalized on write (bare hosts read as `https`, wildcards refused,
default ports stripped); a non-`https` origin is rejected off localhost. A web
site declares only origins and a native site only app ids, since native apps
send no `Origin`. App ids must be reverse-DNS (`com.example.app`), keep their
case and refuse wildcards; they scope the key, they do not authenticate the app.
Revoking a site stops it being handed out for new installs but does not
invalidate keys already bound to it — those are revoked separately through
`/v1/me/api-keys/{key_id}`.

#### Verifying that an install came up

An install that delivers nothing looks exactly like an install that was never
pasted, so the loader reports its own milestones — `sdk_loaded` when the bundle
ran, `sdk_initialized` when the SDK accepted its config, `sdk_init_failed` when
it did not — and these ride the ordinary `/v1/batch` contract as `core`-family
events. Nothing is reported through a separate "did you install it" endpoint:
the verifier reads back accepted ingestion, so it cannot call an install healthy
on evidence ingestion itself rejected.

`/heartbeat` answers from those signals alone. `state` is one of `loaded` (the
loader ran, the SDK did not come up), `live` (both ran), `failed`, or
`awaiting_first_signal` — the last being a site with no signals at all, which is
the absence the endpoint exists to make legible rather than a status to invent.
`reason` and `warnings` are reported from `sdk_init_failed` only while the
failure is still current: a later success clears them, because a site reported
broken forever is a site nobody reads. The response also carries
`compatibility_tier` and `drift_status` (`current` / `behind` / `ahead` /
`unknown`) for the version the loader reported against the shipped one, so a
cache serving an unexpected bundle is distinguishable from a healthy install.
`age_seconds` is reported rather than thresholded: these are one-shot install
signals, not heartbeats, and an install from months ago is still a correct one.

A signal is attributed to the site the *request* authenticated as, not the one
its body claims. The body's `siteId` is written by the caller, and a publishable
key is public in page HTML, so a signal naming any other site is refused and
counted as `sdk_install_signal_site_mismatch_total` rather than projected —
without that, a key copied off one page could report install state for another
of the tenant's sites. Requests authenticating with a secret key declare no site
and are not confined; those credentials are tenant-wide already.

Site installs never send heartbeats, so they are not fleet members and do not
appear in `/v1/diagnostics/sdk/fleet` or the silent-SDK detector. A verifier
read is per-site and expects its first signal within 60 seconds of the snippet
being pasted.

## Billing Endpoints

### Admin billing operations

These endpoints are operator/admin surfaces and are not part of tenant
self-service billing. The overage cycle also runs from the backend lifespan cron.

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/v1/admin/billing/overage-cycle` | POST | Platform operator | Trigger the monthly overage invoice cycle |

### Kyber revenue-operations billing (`/v1/admin/kyber/revops/*`, admin permission required)

These operator endpoints expose revenue-operations state without returning
billing-provider secrets or customer-hidden pricing rationale. Provider readiness
endpoints are safe to run in internal/offline mode and summarize external billing
configuration only as booleans, provider mode, invoice export mode, and product
mapping status.

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/admin/kyber/revops/overview` | GET | Revenue-operations summary, including billing-model mix |
| `/v1/admin/kyber/revops/contracts` | GET | List tenant contract profiles |
| `/v1/admin/kyber/revops/contracts/{tenant_id}` | GET/POST/PATCH | Read, create, or update one tenant contract profile |
| `/v1/admin/kyber/revops/entitlements/{tenant_id}` | GET/POST | List or create tenant entitlements |
| `/v1/admin/kyber/revops/entitlements/{entitlement_id}` | PATCH | Update one tenant entitlement |
| `/v1/admin/kyber/revops/usage` | GET | List all metered usage events |
| `/v1/admin/kyber/revops/usage/{tenant_id}` | GET | List one tenant's metered usage events for a requested or current billing window |
| `/v1/admin/kyber/revops/metering-events` | POST | Record a metered usage event |
| `/v1/admin/kyber/revops/invoice-previews` | GET | List invoice previews |
| `/v1/admin/kyber/revops/invoice-previews/{tenant_id}/generate` | POST | Generate an invoice preview for a billing window |
| `/v1/admin/kyber/revops/invoice-previews/{invoice_preview_id}` | PATCH | Move an invoice preview through `draft`, `review_ready`, `approved`, or `exported` |
| `/v1/admin/kyber/revops/value-created` | GET | List value-created events |
| `/v1/admin/kyber/revops/revenue-leakage` | GET | List or recalculate revenue leakage signals |
| `/v1/admin/kyber/revops/expansion-billing-opportunities` | GET | List expansion billing opportunities |
| `/v1/admin/kyber/revops/provider-status` | GET | Provider mode, health, sync flags, invoice export mode, and mapping status without secrets |
| `/v1/admin/kyber/revops/product-mappings` | GET | Product/price mapping catalog and mapping completeness without secrets |


The following admin tenant billing endpoints require the `billing` permission
and, like every `/v1/admin` route, a platform operator.

### GET /v1/admin/tenants/{tenant_id}/billing

Returns the current plan, monthly usage, overage line items, and
projected period total. Pricing reflects the active `PRICING_OPTION`
(`A` Market Entry, `B` Ideal/Fair, `C` Premium). Default: `B`.

```json
{
  "tenant_id": "acme-corp",
  "plan": {
    "plan_id": "beta",
    "display_name": "Beta",
    "monthly_quota": 9000000,
    "burst_rpm": 500,
    "member_cap": 3,
    "service_count": 19,
    "subscription_fee": "829",
    "pricing_option": "B"
  },
  "usage": {
    "billing_period": "2026-04",
    "total_requests": 118000,
    "included_quota": 100000,
    "remaining": 0,
    "overage_requests": 18000
  },
  "overage": {
    "line_items": [
      {
        "service_name": "Unification",
        "endpoint_pattern": "/v1/identity/*",
        "overage_requests": 4500,
        "price_per_1k": "1.00",
        "pricing_option": "B",
        "line_total": "4.50"
      }
    ],
    "total": "6.04"
  },
  "projected_period_total": "835.04"
}
```

### GET /v1/admin/tenants/{tenant_id}/billing/usage

Returns a per-service usage breakdown for the current billing period
including total requests, remaining included requests, and per-service
overage counts.

## Activation (self-serve onboarding, flag-gated)

Mounted at `/v1/activation` only when `AETHER_ACTIVATION_ENABLED=true` (default
OFF; on in staging, off in production). Drives a new tenant from plan selection to first proven value; additive to
the CS-driven onboarding subsystem. Tenant scope comes from the authenticated API
key. GETs require `read`; state-changing POSTs require `write`. Full behavior:
`docs/reference/source-of-truth/ACTIVATION.md`.
The one exception is `GET /v1/activation/readiness`, which is mounted in every
environment.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET`  | `/v1/activation/status` | read | Current activation record + derived billing state, and `first_sdk_event`: the first event an installed SDK sent, excluding dashboard test events (null until one arrives). |
| `POST` | `/v1/activation/select-plan` | write | Body `{ "plan_tier": "alpha".."omega" }`. Records the tier; does not start checkout. |
| `POST` | `/v1/activation/sdk-selection` | write | Body `{ "platforms": ["web", …] }`. |
| `POST` | `/v1/activation/create-sdk-keys` | write | Body `{ "count": 1, "label": "…" }`. Returns raw key(s) **once**. Keys carry the tenant's billed plan, not the plan selected here. |
| `POST` | `/v1/activation/test-event` | write | Sends a canonical event (SDK envelope stamped) through `/v1/batch`; per-event `accepted \| duplicate \| rejected`. Without `anonymous_id`, the synthetic test visitor's consent receipt is recorded (`source: activation_test_event`). |
| `GET`  | `/v1/activation/first-value` | read | `{ "state", "ready", "evidence" }` from real Bronze rows written by any tenant ingestion path (SDK and site-key events, connector syncs, imports). SDK keys are not a prerequisite. |
| `POST` | `/v1/activation/complete` | write | `409` unless state is `first_value_ready`. |
| `GET`  | `/v1/activation/readiness` | read | One readiness chain, the single contract the frontend reads. Ordered `stages` (`credentials`, `sdk_installed`, `sdk_healthy`, `first_event`, `silver_projected`, `identity`, `graph`), each `ready \| waiting \| blocked \| degraded \| unknown` with evidence and one `blocking_reason`. `apps` has one entry per installed SDK (platform, version, status, last heartbeat). `surfaces` has one state per product 360 surface: `not_configured`, `configured_not_observed`, `observed_not_projected`, `partial`, `ready` or `degraded`, plus missing required slots and the `unmeasured_authorities` it could not check. A source that fails adds `source_unavailable:<source>` to `blocking_reasons`; the response still returns. It also returns the launch-check view the frontend reads (`checks`, `ready`, `blocking`): checks the chain measures (`api_key_issued`, `sdk_or_connector_configured`, `events_received`, `bronze_write_verified`, `identity_resolution_verified`, `graph_projection_verified`, `profile360_verified`) are decided by evidence and marked `source: measured`; every other check comes from the recorded launch snapshot. With `FEATURE_TENANT_SURFACES` on, a `tenant_surfaces` block (WO-15) lists confirmed and proposed surfaces, the mapping and policy versions, the backfill `state` (`current`, `running`, `not_current` or `unknown`) and `blockers`. Each blocker has a `code` (`surface_awaiting_confirmation`, `backfill_not_current`, `no_surfaces_registered`, `backfill_status_unavailable`, `registry_unreadable`) and a `next_action`, and is also listed in `blocking_reasons` as `tenant_surfaces:<code>`. The block never changes `stages` or `overall`. Mounted whatever `AETHER_ACTIVATION_ENABLED` says. |

### Intent-driven activation (WS-3)

Additive endpoints (same `/v1/activation` mount gate) that turn customer goals
into recommended connect steps. A tenant selects `ActivationIntent` tokens
(`grow_revenue`, `run_advertising`, … — full vocabulary in the `/intents`
picker); the `/plan` read derives, per recommended experience category, each
integration's next connect step from REAL tenant connector rows — the same
config store `/v1/tenant-integrations` and the Settings connect surface read,
never a fabricated step. Connect actions delegate to `connector_service` (the
runtime behind `PUT /v1/integrations/connectors/{type}`), so credentials flow
through the credential service and enablement through the consent policy.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET`  | `/v1/activation/intents` | read | Intent picker: every goal + its recommended experience categories + the canonical category order/labels. |
| `POST` | `/v1/activation/intents` | write | Body `{ "intents": ["grow_revenue", …] }`. Validated tokens (unknown → `400`), stored in canonical order, replace-on-reselect. |
| `GET`  | `/v1/activation/plan` | read | Recommended connect plan per experience; `needs_selection` until intents are saved. Each integration carries `connection_state` + `next_action` derived from tenant rows. |
| `POST` | `/v1/activation/connect-action` | write | Body `{ "family", "action", "name"?, "credential"?, "since"? }`. Actions: `create_tenant_integration \| configure_credential \| enable_connection \| first_sync`. A failed initial sync returns honest `ok:false` + `sync_failed`; unknown family/action → `400`. |

## Command Center (read-only tenant aggregate, flag-gated)

Mounted at `/v1/command-center` only when `AETHER_COMMAND_CENTER_ENABLED=true`
(default OFF). A read-only aggregator that composes nine existing tenant-scoped
reads in-process into one envelope-per-section view; it owns no state and adds
no table. Each section carries the underlying sub-service payload verbatim plus
an honest state (`live | no_data | not_configured | unavailable | error`) — a
failed or timed-out read degrades to `unavailable`/`error` with `data=null`, and
an empty tenant degrades to `no_data`, never a fabricated value. Tenant scope
comes from the authenticated API key. It forwards only `tenant_id` downstream and
imports no operator-only service, so no operator field can leak into a tenant view.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `/v1/command-center` | read | Aggregated view. Sections: `activation`, `value_strip`, `ops_feed`, `graph_snapshot`, `campaign_movement`, `data_confidence`, `integration_health`, `outcomes`, `next_best_actions`. |

## Event Ingestion

### POST /v1/events

Receives batched raw events from the Web SDK.

**Request:**
```json
{
  "batch": [
    {
      "id": "uuid-v4",
      "type": "track|screen|identify|conversion|wallet|transaction|consent",
      "event": "button_clicked",
      "timestamp": "2026-03-05T12:00:00.000Z",
      "sessionId": "uuid-v4",
      "anonymousId": "uuid-v4",
      "userId": "user-123",
      "properties": { "buttonId": "cta-hero" },
      "context": {
        "library": { "name": "@aether/sdk", "version": "8.7.1" },
        "fingerprint": { "id": "sha256-hash" },
        "locale": "en-US",
        "timezone": "America/New_York"
      }
    }
  ],
  "sentAt": "2026-03-05T12:00:05.000Z"
}
```

**Response:** `200 OK`
```json
{ "success": true, "accepted": 10 }
```

### POST /v1/batch

Receives batched raw events from iOS and Android SDKs. Same schema as `/v1/events`.

Omitting `consents` leaves the event and server consent checks in effect.
Sending `"consents": []` denies every event that requires a purpose, even
when its capture snapshot includes all grants. Consent updates still pass
the purpose check.

**Backend Processing (applies to both endpoints):**
- IP enrichment via MaxMind GeoLite2 (country, region, city, ASN, VPN/proxy detection)
- Identity resolution (deterministic + probabilistic cross-device matching)
- Device info derived from User-Agent headers
- Traffic source classification from UTM/referrer data
- Funnel step matching against server definitions
- ML scoring (intent prediction, bot detection)
- Heatmap grid building from coordinate events
- Rage click and dead click detection

The deprecated server-to-server aliases `POST /v1/ingest/events` and
`POST /v1/ingest/events/batch` are converged (WS-B2) onto this same canonical
spine — validation, consent, scrub, Bronze-durable write, idempotency, and
publish semantics match `/v1/batch`, and the aliases now require the same
`write` permission. They take the same dispatch as `/v1/batch`
(`ingest_sdk_batch`), so when the transactional path is selected for a tenant
an alias also writes typed Bronze plus outbox and never publishes in-request.
`INGESTION_V2_ENABLED` defaults on for `staging` and `production`. An SDK
heartbeat whose `manifest_status` is not `healthy` (forbidden, expired,
signature_invalid, unavailable) is never scored `healthy`; it is at most
`degraded`. Setting `AETHER_KILL_DEPRECATED_INGEST_ALIASES=true`
retires them with HTTP 410 (routes stay mounted; their bodies return the
retired error and direct callers to `/v1/batch`).

**Server-credential events:** a canonical event the registry marks
`sdkEmitable: false` is rejected with `event_not_sdk_emittable`, with one
exception. `ai_invocation_observed` (model usage, cost and latency, never
prompt or completion content) is accepted from a server-held credential (a
secret or tenant API key, a service credential or a signed-in session), so a
tenant's backend or agent runtime can report it. A publishable key or public
ingest identifier still gets `event_not_sdk_emittable`. The AI execution fact
projector takes the tenant from the authenticated context and rejects a
payload whose `tenant_id` names another tenant. With
`AETHER_AI_EXECUTION_FACTS_ENABLED` (on in staging) the event becomes an AI
execution fact that Workflow360, Execution360 and Value360 read.

**Optional observation envelope:** when `AETHER_OBSERVATION_ENVELOPE_ENABLED`
is on, both the V1 event-bus path and V2 transactional Bronze/outbox path add
the SDK adapter's `observation_envelope` to the persisted event. When
`AETHER_UNIVERSAL_INGRESS_GATEWAY_ENABLED` is also on, that projection is
validated and stamped through the existing gateway. The change is additive and
default-off; envelope construction or gateway rejection degrades to the
accepted flat event and records the corresponding metric. With the same setting,
financial and agent reports, social imports, messaging events and payment-rail
events carry the envelope too, built on the server; a failed build keeps the flat
event (`server_observation_envelope_failed_total`). Downstream consumers
must continue treating the flat event as the compatibility surface during this
adoption phase.

Each batch response echoes the middleware `requestId`. When the advisory
metering hook succeeds, it also returns the actual `usageEventId` and
`usageEvidenceId`; these fields may be absent when metering is unavailable or
no accepted event was billable. The request ID is passed to the existing
metering authority as correlation metadata. After intake completes, the route
records an `ingestion.batch` event in the existing tenant Audit Ledger and
returns its actual `auditEventId` when persisted. When present, the
`consentReceiptIds` response array contains only the real tenant-scoped receipt
IDs used to admit accepted observations. For an event with multiple required
purposes, this includes each distinct receipt used. A denial for any required
purpose rejects the whole event and contributes no receipt IDs. The audit row links those references
to the batch ID, outcome counts, available usage references, and authenticated
request correlation. Because the observation may already be durable, audit
persistence is best-effort and a missing `auditEventId` means no durable audit
ID was returned; the server does not fabricate one.

When authoritative consent allows an observation and provides a durable
tenant-scoped consent receipt, validation preserves that actual receipt ID and
purpose in the normalized event. With Envelope-B enabled, the ID is also
present in its privacy block; when the universal ingress gateway is enabled,
that projection is validated and stamped by the gateway. Denied or unreceipted
consent receives no invented reference. These fields provide consent evidence,
not a general authorization-decision or billing receipt. The ordinary `WRITE`
permission check still has no durable decision ID, and billing/payment receipts
remain owned by their existing flows.

---

### GET /v1/config

Returns SDK initialization configuration. Called once on `init()`.

**Query Parameters:**
- `apiKey` (required)
- `platform` (optional): `web|ios|android|react-native`

**Response:**
```json
{
  "featureFlags": {
    "dark-mode": true,
    "upload-limit": 50,
    "new-checkout": { "enabled": true, "variant": "treatment" }
  },
  "funnels": [
    {
      "id": "onboarding",
      "steps": ["signup_started", "email_verified", "profile_completed"]
    }
  ],
  "surveys": [
    {
      "id": "nps-q1",
      "type": "nps",
      "trigger": { "event": "purchase_completed", "delay": 5000 },
      "questions": [
        { "id": "q1", "text": "How likely are you to recommend us?", "type": "rating", "min": 0, "max": 10 }
      ]
    }
  ],
  "settings": {
    "batchSize": 10,
    "flushInterval": 5000,
    "samplingRate": 1.0
  }
}
```

---

## Ledger Chain Verification (integrity)

Operator-gated read surface over the append-only hash chains that Bronze
(`bronze_sdk_events`) and the transactional outbox (`event_outbox`) carry
(`prev_hash`/`integrity_hash`, per tenant). A scheduled `ledger_chain_verifier`
worker (supervised, **gated off by default** via
`LEDGER_CHAIN_VERIFIER_ENABLED`) re-walks each tenant's chain with
`shared/integrity/hash_chain.verify_chain` and records a P1
`ledger_chain_integrity` operator alert on any break.

### GET /v1/security/ledger/chain-verification

**Permission**: operator (mounted under the sensitive `/v1/security` prefix);
`tenant_id` must match the authenticated tenant.

- No query params → dashboard aggregate: counts of tenants **verified** vs.
  with **verification_failures**, plus failing-tenant detail.
- `?tenant_id=<id>` → a live verification of that tenant's chain (does not page;
  the scheduled worker is the alerting authority).

**Response 200**: `{ "verified": <int>, "verification_failures": <int>, "failing_tenants": [...] }` (aggregate) or a single-tenant `ChainVerifierResult` (`verified`, `rows_scanned`, `chains_verified`, `broken_record_ids`, `break_location`).

---

## Integration policy recommendations

With V2 consent and discovery enabled, the maintenance scan and
`POST /v1/integrations/connectors/discovery/scan` create tenant-scoped draft
policies for recognized connectors. Only catalog identities for the ingestion
connector qualify for provider-based discovery. The `webhook` adapter and
`webhook.ingestion.connector` both produce detections and a single policy under
`generic_webhook` for the tenant. Use `GET /v1/integrations/connectors/manifests`
to review recommendations. Scans preserve existing policies. Approval requires a
separate admin action and processing still requires all applicable subject grants.

A verified connection whose provider identity is not an ingestion connector, such
as a payment rail, is reported as `manifest_required` without a draft, because a
provider's connector policy must not cover its other products.

## Source operations (Kyber operator)

All routes are under `/v1/admin/kyber/connectors` and refuse tenants. They are always mounted, also while
the connector switches are off. With operator authorization enforced, `/sources*` needs
`kyber.reconciled_control.read`, reading rules and keys needs `kyber.policy.read`, and adding or closing
one needs `kyber.source_authority.manage` with a fresh step-up.

| Method | Path | Description |
|---|---|---|
| GET | `/sources` | The source inventory of `tenant_id`, or of the sources Olympus runs for itself without one |
| GET | `/sources?as_of=` | The last daily snapshot kept at or before that moment (time zone required), with `taken_at`. `404` when none was kept. Snapshots leave out labels |
| GET | `/sources/snapshots` | When snapshots of this scope were kept, and whether the daily worker is on |
| GET | `/sources/operations` | `recovery` (replay and repair jobs, event outbox, provider syncs, agent graph), `corrections` (and how many graph series still show a replaced report), `withdrawals` (clean-up after withdrawn rights) and `impact` (semantic facts and graph records on the newest events of each source). A part that cannot be read is `unavailable`. Changes nothing |
| GET | `/sources/reconciliation` | `tenant_id`, `hours` (1 to 744, default 24). Delivered evidence against stored semantic facts. Read only |
| GET | `/source-authority/rules` | Rules that apply to `tenant_id`, global ones included; optional `domain` |
| POST | `/source-authority/rules` | Add a rule: `domain`, `source_precedence`, `conflict_strategy` (`precedence`, `latest`, `hold`), optional times, `tenant_id` and `environment_id`. Recorded in the audit ledger |
| POST | `/source-authority/rules/{rule_id}/close` | End a rule now. `tenant_id` must name the rule's own scope |
| GET | `/source-authority/equivalence-keys` | Keys that apply to `tenant_id`, global ones included; optional `domain` |
| POST | `/source-authority/equivalence-keys` | Add a key that says which statements are about one occurrence: `domain`, `key_components`, `candidate_types`, `equivalence_window` (such as `PT10M`), `semantic_dedupe_policy`, optional times, `tenant_id` and `environment_id`. Recorded in the audit ledger |
| POST | `/source-authority/equivalence-keys/{key_id}/close` | End a key now. Answers for earlier times keep using it |

`GET /sources/operations` reads the newest 500 rows per part; `complete` is
false when there are more. Graph records count only events whose graph write
named its source event in the mutation ledger, so the number is a lower bound.

## Consent Policy Decisions and Data-Boundary Fences

Tenant-scoped surface over the consent policy engine
(`services/api/governance/policy/`). Every data category in
`packages/shared/contracts/signal-use-matrix.json` sits behind a fence derived
from its flags: `vault`, `electric`, `wrought_iron`, or `picket`, from most to
least protective. A tenant may raise a category's fence, for all its surfaces
or for one `tenant_surface_id`. It can never lower one below that floor. The
engine applies the effective fence on every decision that names a fenced use
(`view`, `identity_link`, `graph_projection`, `model_training`; `model_inference`
is enforced by the ML inference gate and `feature_generation` by the memory-plane
writes and the ML feature store). Model:
[Data boundaries](../architecture/blueprints/universal-governance-assurance/data-boundaries.md).

### GET /v1/policy/decisions

**Permission**: authenticated tenant. Lists the tenant's consent policy
decisions, including `use`, `fence`, `fence_floor`, and `denied_reason`
(`missing_consent:*`, `signal_use_denied:<use>`, `fence_blocked:<fence>:<use>`,
or `fence_unavailable`).

### GET /v1/policy/fences

**Permission**: `read`. Returns one row per data category:
`{data_category, floor, effective_fence, permitted_uses, overrides[]}`.
`effective_fence` shows tenant-wide raises. Raises for a single surface are
listed in `overrides`.

### GET /v1/policy/posture

**Permission**: `read`. The calling tenant's privacy posture, built from the
governing registries:

- `data_boundaries`: the same rows as `GET /v1/policy/fences`;
- `revocation`: `{readable, any_revocation}`. This says whether any fence
  raise, erasure, consent withdrawal or deletion has advanced the tenant's
  revocation epoch.
  `readable: false` means the state could not be read; it is never guessed;
- `purposes`: purpose, data categories, opt-in, retention days, erasure scope
  and behavior on revocation, from the consent registry;
- `subprocessors`: from `config/privacy_processing.yaml`. Region and transfer
  mechanism read `unconfirmed` until the owner confirms them;
- `frameworks`: each framework's state from `compliance_posture`
  (`not_pursued`, `pre_positioning`, `mechanisms_in_place_not_assessed`);
- `deployment`: the running profile's declared region beside the process's
  effective data and email regions, with any `drift`;
- `erasure_journal`: `configured`, or `not_configured` when no object store
  holds the offsite erasure journal;
- `audit_archive`: whether a write-once (object-locked) copy of the audit ledger
  is kept: `configured`, `disabled` (a store exists but `AUDIT_ARCHIVE_ENABLED=0`),
  or `not_configured` when `STORAGE_AUDIT_ARCHIVE_BUCKET` is unset;
- `subprocessor_changes`, `change_notice`, `security_contact`, `privacy_contact`,
  `automated_decisions`, `impact_assessments` and `breach_notification`, from
  `config/privacy_processing.yaml`;
- `policy_precedence`, `roles`, `open_items`, and the disclaimers.

It never states a certification. The same tenant-independent content renders
as the trust pack (`npm run compliance:trust-pack`).

### PUT /v1/policy/fences/{data_category}

**Permission**: `consent:manage` (admins hold every permission). Body:
`{ "fence": "vault"|"electric"|"wrought_iron"|"picket", "tenant_surface_id"?: str, "reason"?: str }`.
Raises the category's fence. **400** for an unknown category or fence, or for a
fence looser than the floor. The raise is stored first and then the tenant's
revocation epoch advances; if the epoch cannot be advanced, the raise is undone
and the request fails, so no export built before it stays downloadable. Every attempt, allowed or refused, writes a
`data_boundary.fence_raise` audit-ledger event.

### DELETE /v1/policy/fences/{data_category}

**Permission**: `consent:manage`. Optional `?tenant_surface_id=`. Removes the
tenant's raise. The category returns to its floor, never below. Writes a
`data_boundary.fence_clear` audit-ledger event. **Response 200**:
`{ "cleared": <bool>, "floor": <fence> }`.

### GET /v1/policy/viewer-rules

**Permission**: `read`. The tenant's per-viewer rules, one row per data category
that has one: `{data_category, full_permission, others_see, reason, set_by, set_at, your_view}`.
`your_view` is what the caller sees.

### PUT /v1/policy/viewer-rules/{data_category}

**Permission**: `consent:manage`, plus `write`, which the route policy requires
of every write. Body:
`{ "full_permission": str, "others_see": "redacted"|"existence"|"none", "reason"?: str }`.
A caller of the tenant that holds `full_permission` sees the fenced Profile360
section of that category in full (admins always do). Every other caller of the
tenant sees:

- `redacted`: the same items with every value replaced by `[redacted]`. Only
  `entity_id`, `tenant_id`, `kind`, `window`, `computed_at` and
  `materialized_at` are kept, so dates such as `first_seen` are masked too. An
  item keeps its own field names, but a nested map or list becomes a single
  `[redacted]`, because its keys can be data (protocol names, for example). The
  summary becomes `{view, data_category, count}`. On the trading profile, the
  `activity` added with trading observability follows the same view: masked
  when `redacted`, left out for `existence`, `none` and a withheld section. The
  standalone on-chain reads (`/v1/profile/{id}/trading-activity`,
  `/agent/trading`, `/trading-reconciliation`) have no redacted form: unless the
  caller has the full view, they return `state: "withheld"` with the
  `denied_reason`, as they do when an `onchain` fence is raised;
- `existence`: no items, and a summary that says only whether there are any
  (`present`);
- `none`: the section is withheld, with `denied_reason: "viewer_not_permitted"`.

A viewer rule only narrows what a fence already lets through; it never shows a
section a fence withholds. If the rules cannot be read, everyone but admins
gets `none`. **400** for an unknown category or a malformed permission; **422**
for an `others_see` value outside the three views. Every attempt writes a
`data_boundary.viewer_rule_set` audit-ledger event.
The rule applies to every authenticated caller of the tenant, whatever the
credential: a signed-in member, an API key or a service credential without
`full_permission` gets the restricted view. Only background work with no
request (workers, exports built outside a request) sees the section as the
fence allows.

### DELETE /v1/policy/viewer-rules/{data_category}

**Permission**: `consent:manage`. Removes the rule; every viewer then sees the
section as the fence allows. Writes a `data_boundary.viewer_rule_clear` event.
**Response 200**: `{ "cleared": <bool> }`.

**Where fences are enforced.** Consent policy decisions that name a fenced use.
Identity resolution: identifiers in a category raised against `identity_link`
are never linked. ML inference: `POST /v1/ml/predict` and `/v1/ml/predict/batch`
answer **403** (`inference_denied:fence_blocked:<fence>:model_inference:<category>`)
when the tenant raised a category the model reads (its registry
`inference_data_categories`) to `electric` or `vault`, even when consent
enforcement is evidence-only. A model the registry marks `fail_closed_required`
answers **403** on missing consent whatever the caller or a flag says
(`policy_precedence` in `config/governance_domains.yaml`). Feature generation: `POST /v1/semantic/observations`
(and the event worker and replay) records a fenced event as a content-free
`abstained` observation whose `abstention_reason` names the fence. Semantic memory, context-card
and embedding writes answer **403** `fence_blocked:<fence>:feature_generation:<category>`
for a subject whose category is fenced. Categories come from the subject type;
cards and embeddings inherit it from their source memories.
`GET /v1/ml/features/{entity_id}` answers **403** `features_denied:...`. It uses
the requested model's categories, or every model's when no `model_id` is given. Profile360 sections: withheld with `summary.withheld`. The
model-training data gate: records in a raised category are quarantined. A
raise takes effect at once in the API process that set it, and in other
processes within 5 seconds.

---

## Transaction & Chain Endpoints

### POST /v1/tx/enrich

Classifies and enriches raw blockchain transaction data.

**Request:**
```json
{
  "txHash": "0xabc123...",
  "chainId": 1,
  "vm": "evm",
  "from": "0x1234...",
  "to": "0x5678...",
  "value": "1500000000000000000",
  "input": "0xa9059cbb000000...",
  "gasUsed": "21000",
  "gasPrice": "30000000000"
}
```

**Response:**
```json
{
  "txHash": "0xabc123...",
  "classification": {
    "type": "swap",
    "protocol": "Uniswap V3",
    "defiCategory": "dex",
    "methodName": "exactInputSingle"
  },
  "gasAnalytics": {
    "gasCostETH": "0.00063000",
    "gasCostUSD": 1.89
  },
  "walletLabels": {
    "from": { "label": "User Wallet", "type": "hot_wallet", "risk": "low" },
    "to": { "label": "Uniswap V3 Router", "type": "smart_contract", "risk": "low" }
  }
}
```

### GET /v1/chains/{chainId}

Returns chain metadata on demand.

**Response:**
```json
{
  "chainId": 1,
  "name": "Ethereum Mainnet",
  "vm": "evm",
  "nativeCurrency": { "name": "Ether", "symbol": "ETH", "decimals": 18 },
  "blockExplorer": "https://etherscan.io",
  "testnet": false
}
```

### GET /v1/protocols/{address}

Identifies a smart contract / protocol by address.

**Query Parameters:** `chainId` (required)

**Response:**
```json
{
  "address": "0x7a250d5630B4cF539739dF2C5dAcb4c659F2488D",
  "name": "Uniswap V2 Router",
  "protocol": "uniswap",
  "category": "dex",
  "version": "v2",
  "verified": true
}
```

---

## ML & Classification

### POST /v1/predict

ML inference endpoint (replaces client-side edge-ml).

**Request:**
```json
{
  "type": "intent|bot|session_score|identity|journey|churn|ltv|anomaly|attribution",
  "signals": {
    "scrollDepth": 0.75,
    "timeOnPage": 45,
    "clickCount": 12,
    "formInteractions": 3,
    "pagesViewed": 5,
    "sessionDuration": 180
  }
}
```

**Response:**
```json
{
  "type": "intent",
  "prediction": {
    "primaryIntent": "purchase",
    "confidence": 0.87,
    "signals": ["high_scroll_depth", "form_interaction", "product_views"]
  }
}
```

### POST /v1/classify-source

Classifies a traffic source from raw attribution data.

**Request:**
```json
{
  "referrer": "https://google.com/search?q=aether",
  "utmSource": "google",
  "utmMedium": "cpc",
  "utmCampaign": "brand-q1",
  "clickIds": { "gclid": "abc123" },
  "landingPage": "https://app.aether.io/pricing"
}
```

**Response:**
```json
{
  "channel": "paid_search",
  "source": "google",
  "medium": "cpc",
  "campaign": "brand-q1",
  "attribution": {
    "model": "last_click",
    "touchpoints": [
      { "source": "google", "medium": "cpc", "timestamp": "2026-03-05T11:55:00Z" }
    ]
  }
}
```

### Canonical Traffic Source Classification

SDKs ship raw referrer, UTM, click-ID, landing, user-agent, and optional
`aether_ref` evidence. The server-side `SourceClassifier` classifies that
evidence before the existing Silver touchpoint, campaign resolver, journey
compiler, and attribution engine consume it. Clients must not infer an AI
provider, actor, verification level, or canonical campaign.

**Classification Priority Chain:**

| Priority | Signal | Confidence | Example |
|----------|--------|------------|---------|
| 1 | Declared AI agent / crawler user agent | 0.3–0.98 (see below) | `GPTBot` → crawler discovery, attribution-ineligible |
| 2 | Verified referral link | 1.0 | controlled agent placement → verified provider/product evidence |
| 3 | Click IDs | 1.0 | `gclid=abc` → google / cpc / Paid Search |
| 4 | UTM params | 0.95 | `utm_source=newsletter` → newsletter / email / Email |
| 5 | Referrer domain | up to 0.96 | `chatgpt.com` → OpenAI / ChatGPT / AI Referral |
| 6 | No signals | 0.5 | → (direct) / (none) / Direct |

**Declared agent verification.** A user-agent only declares an agent. The
classifier grades it by what the ingestion server verified
(`journeys/traffic/agent_verification.py`, provider ranges in
`journeys/traffic/agent_provider_ranges.json`, refreshed by
`scripts/refresh_agent_provider_ranges.py`):

| Evidence | `proof_level` | `verification_level` | Confidence |
|---|---|---|---|
| Payload user-agent only | `declared` | `user_agent_claim` | 0.5 |
| Real request header | `declared` | `user_agent_header` | 0.7 |
| Header, client IP outside the provider's published range | `declared` | `user_agent_ip_mismatch` | 0.3 |
| Header, client IP inside the provider's published range | `platform_verified` | `provider_ip_range` | 0.95–0.98 |

The raw IP is used only for the range check and is never stored.

**Visiting agents.** `GET /v1/analytics/visiting-agents` (`read`; `days`
1–365, default 30; `limit` 1–200) reports the agents and crawlers that reached
the tenant's surfaces: `{since, totals: {agent, machine, other}, agents: [{actor_type,
provider, product, touchpoints, visitors, proof_level, first_seen, last_seen,
sources}], truncated}`, with the strongest `proof_level` per provider/product.
Non-agent traffic is `other`, never verified human. See
`docs/reference/source-of-truth/AI_AGENT_REFERRAL_ATTRIBUTION.md`.

**Web Bot Auth.** A request carrying an RFC 9421 HTTP Message Signature tagged
`web-bot-auth` is verified on `/v1/batch` and verified-link redirects against
the reviewed key snapshot `journeys/traffic/web_bot_auth_directories.json`
(refreshed by `scripts/refresh_web_bot_auth_directories.py`; no request-time
key fetch). A verified signature outranks any user-agent claim and classifies
the touchpoint as `platform_verified` / `web_bot_auth` (confidence 0.99), even
for a normal browser user-agent. A signer with no keys in the snapshot is
self-declared automation (`machine`, unverified); invalid, expired or replayed
signatures prove nothing and are kept only as evidence.

**Server-forwarded request evidence.** Server SDK events may carry
`context.requestEvidence` (from `captureRequestEvidence` /
`capture_request_evidence`): what the customer's server saw on the incoming
request. Ingestion verifies it (provider IP ranges, Web Bot Auth at the
forwarded `receivedAt`), stores only the verdicts under
`server_context.forwarded_request`, and always removes the raw IP and headers.
Forwarded evidence is graded one step below Aether's own observation
(`provider_ip_range_forwarded` → `server_observed`; `web_bot_auth_forwarded` →
`platform_verified`), and Aether's own observation of a request wins.

**Agent protocol identity (MCP / A2A).** Server SDK events may carry
`context.agentProtocol` (from `captureMcpClientIdentity` /
`captureA2aCallerIdentity`). Ingestion grades it into
`server_context.agent_protocol` and removes the raw block: an MCP OAuth client
or A2A caller authenticated by the tenant's server is `server_observed`
(`mcp_oauth_client` 0.85, `a2a_authenticated` 0.8,
`a2a_authenticated_signed_card` 0.9); MCP `clientInfo` or an Agent Card alone is
`declared` (0.6). Tokens are never accepted; the OAuth subject arrives as a
SHA-256 hash.

**Mobile automation evidence.** The iOS and Android SDKs send
`context.device.automation.{testHarness, emulator}`. `testHarness: true`
classifies the touchpoint as `machine` (evidence `actor:mobile_test_harness`);
`emulator` is recorded as evidence only. Accessibility state is never collected.

**Mobile device integrity.** `POST /sdk/device-integrity/challenge`
(`{platform, anonymousId}`) issues a single-use challenge;
`POST /sdk/device-integrity/verify` checks an App Attest attestation (iOS,
offline against the pinned Apple root) or a Play Integrity token (Android,
decoded through Google with the configured service account) and returns
`{verdict, integrityToken, expiresAt}`. Both accept the mobile SDK's ingest
credential and are off unless `AETHER_DEVICE_INTEGRITY_ENABLED`. Events carry
the token as `context.device.integrity.token`; ingestion verifies it (tenant,
anonymous id, expiry), records `server_context.device_integrity` and removes the
token. A `failed` verdict classifies the touchpoint as `machine`.

**Actor evidence.** `actor_type` is set only from evidence: a declared actor,
an `agentId`, a verified agent user-agent, or the web SDK's
`context.device.automation.webdriver` flag (→ `machine`, evidence
`actor:webdriver_flag`). With no evidence, `actor_type` is `unknown` — never
`human`. `actor_detection_total{actor_type,proof_level,verification_level}`
measures the split.

**Supported Click IDs (12):** `gclid`, `msclkid`, `fbclid`, `ttclid`, `twclid`, `li_fat_id`, `rdt_cid`, `scid`, `dclid`, `epik`, `irclickid`, `aff_id`

**Channel Categories:** Paid Search, Paid Social, Organic Search, Organic Social,
Email, Display, Affiliate, Partner, Referral, AI Referral, Agent Referral,
AI Crawler, Machine Referral, Video, Audio, SMS, Push, Direct, Other

Canonical touchpoints preserve `source`, `medium`, and `channel` and add
`source_class`, `referral_mediation_type`, `ai_provider`, `ai_product`,
`actor_type`, `journey_role`, `evidence_confidence`, `verification_level`,
`source_classifier_version`, `attribution_eligible`, and optional verified-link
lineage. Raw referrer query strings, fragments, and referral tokens are not
stored in Bronze or Silver.

**Verified referral link routes:**

| Method | Path | Access |
|---|---|---|
| `POST` | `/v1/referral-links` | admin/editor/service or `referral_links:write` |
| `GET` | `/v1/referral-links` | admin/editor/service or referral-link read/write permission |
| `POST` | `/v1/referral-links/{id}/revoke` | admin/editor/service or `referral_links:write` |

The create response discloses the opaque token once. Only its SHA-256 digest is
persisted, and replayed source events do not increment link usage twice.

**Kyber source-classification routes:**

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/kyber/measurement/source-classification/health` | Inspect tenant-scoped classifier coverage and exclusions |
| `POST` | `/v1/kyber/measurement/source-classification/reclassify` | Enqueue bounded historical repair through the existing durable jobs platform |

The repair operation appends touchpoint revisions, creates new journey and
attribution versions, and restates affected measurement windows. It never
edits completed attribution history in place.

**Tenant referral-performance rollup:**

`GET /v1/attribution/referral-performance` returns economic performance from
the tenant's active attribution runs, grouped by source class, referral
mediation, AI provider/product, actor, journey role, and verification level.
Optional `start_at` (inclusive), `end_at` (exclusive), `campaign_id`,
`ai_provider`, `ai_product`, `referral_mediation_type`, and `source_class`
filters constrain the rollup; `limit` is bounded to 1–1000. The response
includes the applied filters, grouped rows, and attributed conversion, gross
revenue, net revenue, and contribution-value totals. It does not recompute or
mutate attribution history. Credit revenue is in the conversion's normalized
currency (USD: native amount × the conversion's recorded `exchange_rate`); a
conversion whose currency has no known FX rate is attributed with null revenue
and excluded from the revenue totals rather than counted 1:1.

**Tenant Markov attribution:**

`POST /v1/attribution/markov/train` trains the tenant's Markov removal-effect
model from its own current journey versions (at most 50,000), each reduced to
channels as one path. A version that records a canonical conversion is a
converting path built from `conversion_channel_sequence`, the sequence ending
at its first conversion (column added by
`20261213_journey_conversion_channel_sequence`), so activity after a purchase
never trains as part of the path to it; a converted version without that
sequence (compiled earlier, or with unorderable times) is left out and counted
as `unbounded_converting_journeys`. Other versions are non-converting paths
over their full `channel_sequence`. A path longer than 64 channel states is
left out and counted as `overlong_journeys`, never truncated. It persists one record per tenant
(`attribution_markov_models`) with a `state` of `trained`, `insufficient_data`
(fewer than 1,000 converting journeys) or `source_truncated` (the read passed
the bound), an exact `model_version` (`markov-` plus a hash of the training
paths), the journey counts and the normalized removal effect per channel.

`POST /v1/attribution/runs` with `model_type: "markov"` uses that record: the
run records its `model_version` and training counts in the model snapshot, and
the run and each credit carry `model_confidence`, the share of credited
touchpoints whose channel the trained chain covers (training coverage, not
calibrated accuracy). A tenant without a trained record is refused with
`markov_model_not_trained` before a run is created; a conversion none of whose
channels the chain covers fails the run with
`markov_model_covers_no_conversion_channel` rather than silently using the
position-based fallback. Automatic conversion attribution keeps its default
model.

**Legacy SourceInfo response shape remains compatible:**
```json
{
  "source": "google",
  "medium": "cpc",
  "traffic_type": "Paid Search",
  "confidence": 1.0,
  "referrer_domain": "google.com",
  "click_ids": { "gclid": "abc123" }
}
```

### GET /v1/wallet-label/{address}

Returns risk assessment and label for a wallet address.

**Query Parameters:** `chainId` (optional)

**Response:**
```json
{
  "address": "0x1234...",
  "label": "Binance Hot Wallet",
  "type": "exchange",
  "risk": "low",
  "tags": ["cex", "high_volume", "verified"],
  "firstSeen": "2020-01-15",
  "transactionCount": 1500000
}
```

---

## Rewards (A6: Attribution-Verified Reward Enablement)

Aether **verifies reward eligibility** and **produces reward action payloads**. Tenants execute rewards through their own configured rails. Aether does not hold, transfer, or distribute rewards. See `docs/reference/source-of-truth/REWARD_NO_CUSTODY_MODEL.md`.

### POST /v1/rewards/evaluate

Evaluate a single event for reward eligibility. Returns an eligibility decision and, if eligible, a reward action payload for the tenant's configured rail.

**Request:**
```json
{
  "event_type": "conversion",
  "tenant_id": "tenant_acme",
  "user_id": "user_123",
  "wallet_address": "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266",
  "properties": { "channel": "organic", "value": 49.99 },
  "attribution_result_id": "attr_abc",
  "fraud_decision_id": "fraud_xyz",
  "consent_snapshot_id": "cs_001",
  "idempotency_key": "evt_session_123_conversion"
}
```

**Response:**
```json
{
  "data": {
    "eligible": true,
    "decision": "eligible",
    "decision_reason": "All gates passed",
    "execution_mode": "recommend_only",
    "rail": "recommend_only",
    "campaign_id": "camp_uuid",
    "rule_id": "rule_uuid",
    "decision_id": "dec_uuid",
    "action_payload": {
      "rail": "recommend_only",
      "status": "ready",
      "reward_amount": 25.0,
      "reward_unit": "USD",
      "campaign_id": "camp_uuid",
      "rule_id": "rule_uuid",
      "decision_id": "dec_uuid"
    }
  }
}
```

Decision values: `eligible` | `ineligible` | `needs_review` | `blocked_fraud` | `blocked_consent` | `blocked_identity` | `blocked_wallet_binding` | `blocked_cooldown` | `blocked_cap` | `blocked_budget` | `pending_approval`.

### POST /v1/rewards/evaluate/batch

Evaluate up to 50 events in a single request. Returns an array of decision results with count.

**Request:** Array of evaluate request objects (max 50). Returns HTTP 422 if over limit.

### GET /v1/rewards/decisions

List eligibility decisions for the authenticated tenant. Supports `?decision=eligible&limit=50&offset=0` filters.

### GET /v1/rewards/decisions/{id}

Get a single eligibility decision by ID.

### POST /v1/rewards/campaigns

Create a reward campaign. Campaigns define the scope, attribution model, and budget policy for reward eligibility evaluation.

For `onchain_claim` campaigns, supply `contract_address` and `chain_id` explicitly. Outside `local`/`test` both are **required** on the campaign — the registry gate no longer falls back to `EVM_CHAIN_ID` / `EVM_CONTRACT_ADDRESS`, and the Anvil default contract is rejected — so a campaign missing them is refused (HTTP 422) before any decision is persisted (env fallbacks remain only in local/test). The gate also checks the tenant's active `reward_signer` address against the contract registry's verified `oracle_signer_address`: after a signer rotation that the contract has not been re-verified for, proof generation is refused (HTTP 409) with instruction to re-register the contract, rather than emitting a proof the on-chain contract would reject.

**Request:**
```json
{
  "name": "Q2 Conversion Campaign",
  "description": "Reward verified conversions from organic channels",
  "default_rail": "recommend_only",
  "default_execution_mode": "recommend_only",
  "attribution_model": "last_touch",
  "budget_policy": { "observational_limit_usd": 10000 }
}
```

### GET /v1/rewards/campaigns

List campaigns for the authenticated tenant.

### GET /v1/rewards/campaigns/{id}

Get a single campaign.

### PATCH /v1/rewards/campaigns/{id}

Update campaign fields. Supports updating name, description, status, budget_policy, attribution_model.

### POST /v1/rewards/campaigns/{id}/pause

Pause a campaign. Paused campaigns produce `ineligible` decisions.

### POST /v1/rewards/campaigns/{id}/resume

Resume a paused campaign.

### POST /v1/rewards/campaigns/{id}/archive

Archive a campaign. Archived campaigns cannot be resumed.

### POST /v1/rewards/campaigns/{id}/rules

Add a reward rule to a campaign. Rules define eligibility criteria, reward metadata, and delivery rail.

**Request:**
```json
{
  "name": "Organic Conversion Reward",
  "event_types": ["conversion"],
  "min_attribution_weight": 0.3,
  "max_fraud_score": 40.0,
  "reward_amount": 25.0,
  "reward_unit": "USD",
  "execution_mode": "recommend_only",
  "rail": "recommend_only",
  "cooldown_seconds": 86400,
  "max_per_user": 1,
  "priority": 0
}
```

### GET /v1/rewards/campaigns/{id}/rules

List rules for a campaign.

### GET /v1/rewards/rules/{id}

Get a single rule.

### PATCH /v1/rewards/rules/{id}

Update a rule. Supports updating thresholds, reward amount, execution_mode, rail, cooldown.

### POST /v1/rewards/rules/{id}/enable

Enable a disabled rule.

### POST /v1/rewards/rules/{id}/disable

Disable an active rule without deleting it.

### GET /v1/rewards/actions

List reward action payloads. Supports `?status=pending_approval&limit=50` filters.

### GET /v1/rewards/actions/{id}

Get a single action payload.

### POST /v1/rewards/actions/{id}/approve

Approve a `pending_approval` action. Transitions status to `approved`. Used with the `manual_approval` rail.

### POST /v1/rewards/actions/{id}/reject

Reject a `pending_approval` action. Transitions status to `rejected`.

### POST /v1/rewards/actions/{id}/deliver

Trigger delivery of a ready action payload (for manual or webhook rails).

### POST /v1/rewards/actions/{id}/cancel

Cancel a pending or ready action.

### GET /v1/rewards/proofs

List on-chain claim proofs for the authenticated tenant.

### GET /v1/rewards/proofs/{id}

Get a single proof including signature, message_hash, nonce, expiry, and proof_format.

### POST /v1/rewards/proofs/{id}/revoke

Revoke a proof before it is used. Records revocation reason in audit log.

### POST /v1/rewards/proofs/verify

Verify a proof server-side. Checks signature, expiry, and chain_id. Does not mark as used.

**Request:**
```json
{
  "proof_id": "proof_uuid",
  "user": "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266",
  "signature": "0x...",
  "message_hash": "0x...",
  "chain_id": 1
}
```

### POST /v1/rewards/receipts

Record an execution receipt after a tenant has executed a reward. Aether stores the receipt for audit and attribution credit.

**Request:**
```json
{
  "decision_id": "dec_uuid",
  "rail": "onchain_claim",
  "execution_mode": "onchain_claim",
  "external_execution_id": "tx_abc",
  "tx_hash": "0x...",
  "chain_id": 1,
  "status": "confirmed",
  "receipt_payload": {}
}
```

### GET /v1/rewards/receipts

List execution receipts for the authenticated tenant.

### GET /v1/rewards/receipts/{id}

Get a single execution receipt.

### POST /v1/rewards/rails

Configure a reward delivery rail for the authenticated tenant.

**Request:**
```json
{
  "rail": "tenant_webhook",
  "enabled": true,
  "config": { "timeout_ms": 5000 },
  "webhook_url": "https://example.com/aether-reward",
  "secret_ref": "vault://rewards/webhook-secret"
}
```

Rails (see `docs/_generated/reward-rail-matrix.json` for the canonical tiers):
- Production: `recommend_only` | `manual_approval` | `manual_export` | `tenant_webhook` | `onchain_claim` | `internal_credit`.
- Sandbox: `stripe_credit` (Stripe test mode; live key external). Explicit beta: `x402_credit` (sandbox-only).
- Intentionally unsupported (configuring is refused, HTTP 422): `loyalty_points` | `coupon`.
`internal_credit` / `stripe_credit` / `x402_credit` deliver through the same durable outbox as `tenant_webhook`.

For `tenant_webhook`, a submitted `signing_secret` is **dual-written into the
credential authority** (provider `tenant_webhook`, slot `webhook_signing_secret`)
and replaced by a `secret_ref` before the config is persisted — plaintext never
reaches the stored row, the durable outbox job, an audit record, or any
response. The secret is resolved at the narrow send site with active+previous
rotation overlap. For other rails, secret material under `config` (e.g.
`api_key`) is **write-only**: responses and audit state return `<redacted>` plus
a `has_<key>` marker and a short non-reversible fingerprint — never the value.

### GET /v1/rewards/rails

List configured rails for the authenticated tenant (secrets redacted).

### GET /v1/rewards/rails/{id}

Get a single rail configuration.

### PATCH /v1/rewards/rails/{id}

Update a rail configuration. A rotated `tenant_webhook` `signing_secret`
submitted here is dual-written into the credential authority and replaced by a
`secret_ref` before persistence — identical handling to create, so a PATCH can
never reintroduce plaintext into the stored row.

### POST /v1/rewards/rails/{id}/verify

Trigger verification of a rail configuration (e.g., send a test webhook, verify contract address).

### POST /v1/rewards/rails/{id}/disable

Disable a rail without deleting its configuration.

### POST /v1/rewards/contracts

Register a smart contract for `onchain_claim` proof generation. A verified registry entry is required before any onchain proof can be issued in non-local environments.

Re-registering an existing `(tenant_id, chain_id, contract_address)` updates `oracle_signer_address`, `allowed_campaign_ids`, and `contract_name` and resets `verification_status` to `pending` — a new operator verification is required before proof generation resumes.

`oracle_signer_address` is **required** — set it to the Ethereum address derived from the tenant's `reward_signer` credential (`Account.from_key(key).address`). The `/verify` endpoint rejects registrations where this field does not match the tenant's resolved reward signer.

**Request:**
```json
{
  "chain_id": 1,
  "contract_address": "0xYourContract",
  "contract_name": "AetherRewardEnabler",
  "oracle_signer_address": "0xOracleAddress",
  "vm_type": "evm",
  "allowed_campaign_ids": ["camp_abc"]
}
```

### GET /v1/rewards/contracts

List all registered contracts for the authenticated tenant.

### GET /v1/rewards/contracts/{id}

Get a single registered contract by ID.

### POST /v1/rewards/contracts/{id}/verify

**Requires `rewards:admin` (Aether operator only).** Tenants cannot self-verify — an operator must confirm contract ownership before approving. Validates that `oracle_signer_address` matches the tenant's **resolved reward signer** (`services/api/value/rewards/signing.py`, credential-authority backed) — returns 422 if they diverge, 422 if no signer resolves, and 503 if `eth_account` is unavailable (fail-closed; never passes unverified). After successful verification the contract satisfies the registry gate in `POST /v1/rewards/evaluate` for `onchain_claim` rails.

### Kyber operator reward pages (`/v1/admin/kyber`, `require_kyber_operator`)

Read-only operator surfaces consumed by the Kyber UI (fail-closed: non-operator
requests are rejected). All are GET-only and never mutate reward state:

- `GET /v1/admin/kyber/rewards/health` — operator reward-subsystem health summary.
- `GET /v1/admin/kyber/tenants/{tenant_id}/campaigns` — a tenant's campaigns.
- `GET /v1/admin/kyber/tenants/{tenant_id}/decisions` — a tenant's eligibility decisions.
- `GET /v1/admin/kyber/tenants/{tenant_id}/actions` — a tenant's action payloads.
- `GET /v1/admin/kyber/tenants/{tenant_id}/audit` — a tenant's reward audit entries.

---

## Identity Resolution

Identity resolution is served by `/v1/identity/*` (`services/api/identity/identity/routes.py`); pending merge review is `/v1/admin/identity/review-queue`.

**Removed:** the whole `/v1/resolution/*` surface (`GET /v1/resolution/cluster/{user_id}`, `POST /v1/resolution/pending/{id}/approve`, `POST /v1/resolution/batch`, `GET /v1/resolution/pending`, `POST /v1/resolution/pending/{id}/reject`, `GET /v1/resolution/audit/{decision_id}` and `GET`/`PUT /v1/resolution/config`). It was backed by an engine and event consumer that were never registered, so it never returned data; the last three routes answered 503 and now, like the rest, answer 404 (403 `ROUTE_POLICY_UNKNOWN_ROUTE` where route-registry enforcement is on). The Aether profile page shows the canonical identity panel (`GET /v1/identity/profiles/{id}/identity/explanation`) instead of the cluster read.

---

## Intelligence Graph Endpoints (Feature-Flagged)

Three service groups are available when Intelligence Graph feature flags are enabled. All endpoints below return `403 FEATURE_DISABLED` unless the corresponding env var is set to `true`.

> **Required env vars:** `IG_COMMERCE_LAYER=true`, `IG_ONCHAIN_LAYER=true`, `IG_X402_LAYER=true`

### Commerce Service (L3a)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/commerce/intents` | Record an explicit declaration against an exact tenant-owned product or offer; requires `commerce:write` and an authenticated human principal; immutable/idempotent revisions retain actor, effective/observed time, and evidence |
| POST | `/v1/commerce/payments` | Record payment + create `PAYS` edge in graph |
| POST | `/v1/commerce/hires` | Record agent hire + create `HIRED` edge |
| GET | `/v1/commerce/fees/report` | Fee elimination report over the caller's tenant's payments only |
| GET | `/v1/commerce/reconciliation/order-payments` | Tenant-scoped order/payment evidence plus an evidence-only `operationLink`; accepts optional exact `commerce_order_ref`, optional timezone-qualified `as_of`, and requires `commerce:read` |
| GET | `/v1/commerce/agent/{id}/spend` | Agent spend history from the caller's tenant's payments only |
| GET | `/v1/commerce/agents/{id}/economics` | Full economic profile: budget usage, delegation policy, economic identity, and evidence-only operation links across exact-matched intent, authorization, execution, and settlement records |
| GET | `/v1/commerce/revenue/{service_id}` | Service revenue over a time window (settled payments attributed to service) |
| GET | `/v1/commerce/cluster/{id}/spend` | Cluster spend analytics: settled volume and unique agents |
| GET | `/v1/commerce/treasury` | Treasury balance, preferred rails, and spend runway estimate (`commerce:admin`) |
| GET | `/v1/commerce/facilitators/performance` | Per-facilitator performance matrix: volume, success rate, transaction count |

`operationLink` references the provider-owned order and payment records, records
the exact shared order-reference basis, and reports linked/partial/conflict/
unresolved. It has no amount or independent payment status. Multiple completed
payments and mismatched evidence remain conflicts; processor completion is not
a claim of payout settlement. If a verified source outcome is supplied to the
ledger, the link can include its separate settlement record and `settled_by`
relation only for exact provider/payment references. No current processor
adapter emits that evidence. When `as_of` is supplied it must include an
explicit timezone and reconstructs which order revisions, payment, refund and
settlement observations Aether had recorded by that knowledge-time cutoff.

The agent economics response includes `economic_operation_links`. Each link
references its tenant-scoped `PaymentIntent` and `SettlementEvent` rows only
when tenant, agent and stored `intent_id` all match. It includes authorization
records only when the tenant-scoped authorization challenge and its
`PaymentRequirement` identify the same tenant, challenge, agent requester, and
authorization ID. Execution records must match the tenant, agent, and execution
ID carried by the intent. Missing or mismatched records remain unlinked.
Lifecycle status remains with each source record. The same evidence links are
included in the existing Agent 360 `x402_flows` projection; server-authoritative
x402 events also materialize existing PaymentIntent and SettlementEvent graph
vertices/edges through the graph mutation gateway.
Record references preserve source `occurred_at`, source `valid_at` where
available, and first-persistence `observed_at` where the repository exposes it.
This provides temporal lineage, but it does not itself provide historical
as-of reconstruction for agent intents. The commerce ledger retains each
distinct order revision, payment, refund and settlement observation, including
stale revisions without allowing them to replace the current source view.
Agent reversal links are emitted only when a settlement source supplies the
exact `reverses_settlement_event_id` reference.

### On-Chain Service (L0)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/onchain/actions` | Record a tenant-scoped on-chain action through the graph gateway; provide a stable `action_id` or `tx_hash` |
| GET | `/v1/onchain/actions/{agent_id}` | List the authenticated tenant's agent actions; returns unavailable rather than a truncated result above the current read cap |
| GET | `/v1/onchain/contracts/{address}` | Contract metadata and call count in the authenticated tenant; optional `chain_id` disambiguates an address on multiple chains, which otherwise returns a conflict |
| POST | `/v1/onchain/listener/configure` | Configure chain event listener |
| GET | `/v1/onchain/rpc/health` | RPC gateway health check |

The recorder derives an action ID from tenant, chain, and transaction hash when
`action_id` is omitted. Its schema has no log index, so multiple actions in one
transaction need distinct stable caller-supplied IDs. A rejected gateway intent
stops publication and returns an error; earlier intents may already have been
applied because the action's graph mutations do not share a transaction.

### x402 Service (L3b)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/x402/capture` | Ingest an x402 exchange a tenant's server observed; when the report carries a payment proof, verify it on-chain and return `settlement.state` (`settled` / `failed` / `pending` / `not_observable`). A pending payment is checked again for three days; no second report is needed |
| GET | `/v1/x402/graph` | Economic graph snapshot |
| GET | `/v1/x402/agent/{id}` | Agent x402 history |
| POST | `/v1/x402/graph/snapshot` | Trigger graph snapshot rebuild |

Aether is observation-only for x402 (ADR-012): it issues no 402 challenge,
approves no spend and grants no entitlement. The capture route's settlement
observer is the only authoritative producer of x402 settlement facts; a
`pending` verdict records nothing terminal, and reporting the same payment
again re-checks the chain. The former commerce control plane
(`/v1/approvals`, `/v1/entitlements`, the challenge middleware and its
diagnostics) was retired; its historical records stay readable through the
diagnostics and intelligence reads below and through Agent 360.

### Agent Extensions (added to /v1/agent/)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/agent/register` | Register agent in the Intelligence Graph |
| POST | `/v1/ml/model-governance/profile-evaluations` | Authenticated tenant-admin evaluation of an exact model artifact over closed prediction horizons and canonical adjudicated outcomes. Records dataset manifest, sample references, split, window, policy provenance and computed accuracy, Brier score and calibration error; not a calibration certification. |
| GET | `/v1/ml/model-governance/profile-evaluations/{evaluation_id}` | Tenant-admin read of the exact persisted Profile evaluation. |
| POST | `/v1/economic/attribution-runs/{run_id}/model-approval` | Authenticated tenant-admin approval or rejection bound to the completed run, model config and lineage decision. Does not establish calibration or attribution correctness. |
| POST | `/v1/agents` | Declare a tenant-owned agent (model, tools, resource URIs, constraints, owner). A declaration only: Aether never runs, admits or gates the agent (ADR-012) |
| GET / PATCH | `/v1/agents/{agent_id}` | Read or update a declared agent |
| GET | `/v1/agents/{agent_id}/executions` | Historical execution rows written before ADR-012; observed runs now arrive through `POST /v1/batch` |
| GET | `/v1/agents/{agent_id}/executions/{execution_id}` | One historical execution row |
| GET | `/v1/agent/runs/{run_id}/stop-check` | The job's own run pass, or a worker key (`agent:run_update`). `{stop, reason}`: whether the worker executing this run must halt, because the agent is stopped or the run has ended |
| POST | `/v1/agent/tasks/{id}/lifecycle` | Update task lifecycle state |
| POST | `/v1/agent/tasks/{id}/decision` | Record an agent decision |
| POST | `/v1/agent/tasks/{id}/feedback` | Submit feedback on task outcome |
| GET | `/v1/agent/{id}/graph` | Agent's graph neighborhood within the caller's tenant (404 unless the agent's vertex belongs to it) |
| GET | `/v1/agent/{id}/trust` | Agent trust score + history (404 unless the agent's vertex belongs to the caller's tenant) |
| POST | `/v1/agent/{id}/a2h` | Record agent-to-human interaction (notification, recommendation, delivery, escalation) |

The Silver ingestion worker supplies the server-owned Profile adjudication
policy version. The durable outcome recorder rechecks persisted prediction
inference-policy evidence and exact tenant, subject, event, contract and time
bindings; caller-supplied adjudication state cannot establish an observed claim.
Persisted evaluation reads decode metric and sample-reference JSONB together.

### Diagnostics Service (Platform Operators Only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/diagnostics/health` | Quick health check (healthy/degraded/critical) |
| GET | `/v1/diagnostics/errors` | List tracked errors with filters; `suppressed` says whether alerts for it are off |
| GET | `/v1/diagnostics/report` | Full diagnostics report with breakdowns |
| POST | `/v1/diagnostics/errors/{fingerprint}/resolve` | Mark error as resolved |
| POST | `/v1/diagnostics/errors/{fingerprint}/suppress` | Suppress alerts for known error |
| GET | `/v1/diagnostics/circuit-breakers` | List all circuit breaker states |
| GET | `/v1/diagnostics/commerce/verification-failures` | Recent payment verification failures with reason and tx_hash (`commerce:read`) |
| GET | `/v1/diagnostics/commerce/settlement-timeouts` | Settlements stuck in pending/verifying beyond timeout (`commerce:read`) |
| GET | `/v1/diagnostics/commerce/approval-expirations` | Approval requests expired without a decision (`commerce:read`) |
| GET | `/v1/diagnostics/commerce/duplicate-payments` | Potential duplicate payment attempts within a time window (`commerce:read`) |
| GET | `/v1/diagnostics/commerce/reconciliation-drift` | Payment intents with no corresponding settlement event (`commerce:read`) |

All diagnostics endpoints require a platform operator; general diagnostics also
require the `admin` permission and commerce diagnostics `commerce:read`. Only
the tenant's own SDK heartbeat, health and silent-SDK routes are open to tenants.

**x402 environment & credential-only verification.** Every observed settlement
check carries a credential `environment` (`sandbox` | `live`) resolved
server-side from the tenant's x402 capability activation state — never from the
client. Verification resolves the tenant's own RPC endpoint+key pair from the
credential authority (atomic `{url, api_key, auth_mode}`); a deployed
environment with no configured pair yields the `verification_unavailable`
verdict (fail-closed), which the capture route reports as `pending`.
USDC is checked on Solana and the EVM networks in
[Stablecoin rails](../architecture/STABLECOIN-RAILS.md); a report that leaves out
its network is `not_observable`.
Provision RPC/facilitator credentials via the credential API (providers
`rpc_evm_base` / `rpc_svm_mainnet` / … slot `rpc_endpoint_pair`; facilitator
providers slot `facilitator_api_key`).

**Query Parameters (GET /errors):**
- `service` (optional) — filter by service name
- `category` (optional) — filter by error category
- `severity` (optional) — filter by severity level
- `resolved` (optional) — filter by resolution status

### Provider Gateway (BYOK)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/providers/keys` | Store or update an encrypted BYOK API key |
| GET | `/v1/providers/keys` | List tenant's stored BYOK keys (masked) |
| DELETE | `/v1/providers/keys/{provider}` | Remove a BYOK key for a provider |
| GET | `/v1/providers/usage` | Provider usage statistics with optional category/provider filters |
| GET | `/v1/providers/usage/summary` | Tenant-wide usage summary across all providers |
| GET | `/v1/providers/health` | All providers with health status, circuit breaker states, last_successful_sync, error_count, and staleness_label (live/recent/stale) |
| GET | `/v1/providers/categories` | List all provider categories and supported provider names |

The `/v1/providers` routes stay mounted when the provider gateway is off or did not start; they then answer 503 `provider_gateway_not_initialised` rather than failing.
| POST | `/v1/providers/test` | Test a provider call (verifies BYOK key works) |

**Permissions:**
- Key management endpoints (`POST/GET/DELETE /keys`) require `admin` permission
- Usage endpoints (`GET /usage`, `GET /usage/summary`) require `billing` permission
- Health and categories endpoints require `admin` permission
- Test endpoint requires `admin` permission

---

### Capability Discovery Service

```
GET /v1/capabilities
```

Returns which Profile360 sub-resources, provider integrations, consent purposes,
and feature flags are active for the calling tenant. Designed for SDK integration-time
discovery — callers can determine available capabilities without trial-and-error.

| Field | Description |
|---|---|
| `profile_sub_resources` | List of available Profile360 sub-resource names (e.g. `social`, `financial`, `attribution`) |
| `providers` | Configured providers with `status`, `last_successful_sync`, `error_count`, `staleness_label`, `circuit_breaker` |
| `consent_purposes_granted` | Consent purposes the tenant has enabled |
| `consent_purposes_all` | Full list of supported consent purposes |
| `feature_flags` | Active flag values: `suggestions_enabled`, `connectors_enabled`, `data_quality_enabled`, `pattern_discovery_enabled`, etc. |
| `evaluated_at` | ISO-8601 timestamp of the capability snapshot |

**Permissions:** `read` (any authenticated tenant call)
**No feature flag required** — always available once auth passes.

**Provider Categories:**
- `blockchain_rpc` — QuickNode, Alchemy, Infura, Custom RPC
- `block_explorer` — Etherscan, Moralis
- `social_api` — Twitter, Reddit
- `analytics_data` — Dune Analytics

**Priority Chain (every provider call):**
1. Tenant BYOK key → 2. System default provider → 3. Fallback provider(s) → 4. ServiceUnavailableError

Feature flag: `PROVIDER_GATEWAY_ENABLED=false` (default). Zero impact until activated.

### Capability Activation Lifecycle

Persisted, machine-enforced per-(tenant, provider, environment, capability)
lifecycle along the canonical `CredentialReadiness` ladder
(`packages/shared/contracts/readiness-vocabulary.json`). Every transition
records actor, reason, evidence references, and the credential version it is
bound to; promotions are fail-closed (no rung skipping, evidence must resolve,
credential slot must be ACTIVE, entitlement must approve).

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/capabilities/activation` | Current lifecycle state of every capability for the tenant (`read`) |
| GET | `/v1/capabilities/activation/{provider}/{capability}?environment=` | Current state + full promotion/demotion history (`read`) |
| POST | `/v1/capabilities/activation/{provider}/{capability}/promote` | Promote toward `target_state` with `evidence_refs` (`admin`; 400 on illegal/unproven moves) |
| POST | `/v1/capabilities/activation/{provider}/{capability}/suspend` | Reversible suspension (`admin`) |
| POST | `/v1/capabilities/activation/{provider}/{capability}/resume` | Resume to the interrupted certified level (`admin`) |
| GET | `/v1/kyber/capabilities/activation` | Cross-tenant current states (Kyber operator) |
| POST | `/v1/kyber/capabilities/activation/{tenant_id}/{provider}/{capability}/suspend` | Audited operator emergency suspend (kill switch) |

---

### Data Lake Service (v8.5.0)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/lake/ingest` | Ingest provider data into Bronze tier (batch, source-tagged) |
| POST | `/v1/lake/rollback` | Roll back the authenticated tenant's records by source_tag across specified tiers; refuses over 10,000 matching rows before deleting |
| GET | `/v1/lake/audit/{domain}/{source_tag}` | Query the authenticated tenant's Bronze records for a source_tag. A governed read under `RIGHTS_PROJECTION_READ_ROLLOUT` |
| POST | `/v1/lake/materialize` | Write Gold metric/feature/highlight |
| GET | `/v1/lake/gold/{domain}/{entity_id}` | Query Gold metrics for an entity. A governed read under `RIGHTS_PROJECTION_READ_ROLLOUT` |
| GET | `/v1/lake/quality/{domain}` | Run data quality checks on a domain's Bronze tier |
| POST | `/v1/lake/promote` | Promote a source_tag's Silver records into Gold (`admin`) |
| GET | `/v1/lake/status` | Record counts per domain per tier |

**Domains:** `market`, `onchain`, `social`, `identity`, `governance`, `tradfi`

**Required fields for ingest:** `domain`, `source`, `source_tag`, `records[]`

**Permissions:** `write` for ingest/materialize, tenant-scoped `read` for queries/audit, tenant-scoped `admin` for rollback/quality

---

### Intelligence Service (v8.5.0)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/intelligence/wallet/{address}/risk` | Composite wallet risk score (trust scorer + graph + features); features are materialized, stored and cached per tenant from that tenant's lake rows |
| GET | `/v1/intelligence/protocol/{id}/analytics` | Protocol-level analytics from Gold tier |
| GET | `/v1/intelligence/entity/{id}/cluster` | Identity cluster via graph relationships |
| GET | `/v1/intelligence/alerts` | Anomaly alerts from Gold tier |
| GET | `/v1/intelligence/wallet/{address}/profile` | Full wallet intelligence profile |
| GET | `/v1/intelligence/recommendations/{id}/lineage` | `read`. One recommendation's loop as stages in eight layers (observed fact, resolved context, geographic context, economic outcome, behavioral inference, recommendation, authorized action, measured outcome), each with its claim and `derived_from` parents; `integrity` lists order breaks (for example an outcome measured on an action that never ran, or a recommendation resting only on inferences). Each collection is bounded to 100 records in all, not per parent; `completeness` names what was cut. See DECISION-OUTCOME-INTELLIGENCE |
| GET | `/v1/intelligence/agent-intelligence?window=30d` | Runs of the workspace's agents, with their success, escalation and override rates. A rate is null without runs, and cost per outcome is null without a success. `truncated` when older runs in the window were not counted. A window that is not a number of days is `400` |
| GET | `/v1/intelligence/commerce/lifecycle/{challenge_id}` | Full payment lifecycle trace: requirement → policy → approval → settlement → entitlement (`x402:read`) |

**Permissions:** `read` for intelligence endpoints; `x402:read` for commerce lifecycle trace.

---

### Analytics Service Event Store

Reads the tenant analytics event store that the `stream-worker` role's
`analytics_event_recorder` projector fills from validated SDK events
(`POST /v1/batch` → `SDK_EVENTS_VALIDATED`). Every read is scoped to the
authenticated tenant.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/analytics/events/query` | Filter processed events by `event_type`, `user_id`, `canonical_entity_id`, `session_id`, and `start_date` / `end_date` (ISO-8601 date or datetime bounds on the event's occurrence time, inclusive; an unparseable bound returns 422). A canonical entity filter follows identity-observation assignments and merge lineage, including anonymous events resolved after capture. `limit` 1–200 (default 50). Non-empty results are cached for up to 5 minutes, but new event or identity ownership writes retire the tenant's cached results. |
| GET | `/v1/analytics/events/{event_id}` | One processed event by its SDK event id |
| GET | `/v1/analytics/dashboard/summary` | Last 24h, computed from the store: `total_events`, `total_sessions`, `unique_users` (distinct `user_id`, else `anonymous_id`), `top_event_types` (up to 10 `{event_type, count}`) |
| POST | `/v1/analytics/graphql` | Field-selected reads (introspection disabled; up to 50 rows). `events` reads the event store (variables `event_type`, `session_id`, `user_id`). `sessions` reads the per-session rollups the projector maintains, most recently active first (variables `session_id`, `user_id`, `anonymous_id`; fields `session_id`, `user_id`, `anonymous_id`, `first_seen_at`, `last_seen_at`, `duration` in seconds, `event_count`, `page_views` (`page` and `screen` events), `last_event_type`). Device attributes are not offered because SDK `context` is never stored. `campaigns` reads the tenant's campaigns. |

Recorded events carry identifiers, event type/family, canonical UTC
`occurred_at` / `received_at`, schema version and a scalar, PII-filtered
`properties` subset; SDK `context` is never stored.

**Data subject request deadlines.** Every `POST /v1/consent/dsr` stores a
`deadline` and a `deadline_basis`, set by the optional `jurisdiction`:

- `GDPR` and `UK_GDPR`: one calendar month (Art. 12(3)), extendable once by two
  months;
- `CCPA` and `CPRA`: 45 days, extendable once by 45 days;
- `LGPD`: 15 days for access requests and one month otherwise, with no
  extension.

An absent or unknown jurisdiction gets the shortest general deadline, one
calendar month. `GET /v1/consent/dsr` adds `overdue` and `days_remaining` to
each row; `?overdue=true` lists only the late ones. Requests stored before
deadlines existed show `overdue: null`. A request whose erasure attempt failed stays on
the clock while it is retried; only `completed` and `rejected` stop it.

Two routes need `consent:manage`:

- `POST /v1/consent/dsr/{dsr_id}/close` with `{outcome: "completed" | "rejected", note}`
  closes a request that is answered outside the erasure pipeline. An erasure is
  marked completed only by its erasure job, which also stamps `completed_at`.
- `POST /v1/consent/dsr/{dsr_id}/extend` with `{reason}` extends the deadline
  once, before it passes, where the law allows. It answers **400** otherwise.

Another tenant's request answers **404**.

An erasure request is also written to the erasure journal in object storage
before it is stored, so a database restore can replay it
(`python -m governance.consent.erasure_journal --since <time>`). Where an object
store is configured, a failed journal write fails the request; where none is,
the request proceeds and the posture reports `erasure_journal: not_configured`.

A `POST /v1/consent/dsr` erasure (`request_type: "erasure"`, `user_id`, and
optionally the subject's SDK `anonymous_id`) removes the subject's events and
analytics session rollups in the requesting tenant through the durable
`consent.erasure` job. Its `analytics_events` propagation step reports the
erased row counts; if dropping the query cache fails after the rows are
deleted, the retry keeps those counts instead of reporting zero. The same job
tombstones the subject's measurement touchpoints, conversions and canonical
activity, including anything recorded only under the request's `anonymous_id`
(`activities_tombstoned` counts toward the measurement receipt), before
rebuilding their journeys, so the rebuilt journey no longer contains the
erased activity. The analytics projector skips any queued or redelivered event
that an erasure submitted at or after its receipt covers, so broker retries
cannot write erased events back; activity received after the request is
recorded normally. The check reads per-identifier erasure markers that the DSR
submission records before it stores the request, so every stored erasure
request has its markers (keyed by a digest of tenant and identifier, holding only the
latest submission time; advanced atomically, never rewound), so it costs one
keyed query per event. Erasure requests submitted before markers existed are
backfilled once per deployment before the first fenced write. Deleting a
tenant removes its markers but first writes a retained tenant-level fence
(tenant digest and time only), so an event still queued or redelivered for a
deleted tenant is never projected.

The same job executes every other DSR propagation component: identity aliases,
subjects and graph edges; Profile 360 snapshots; Gold feature rows; ML
training/model assessments; the prediction cache; export and audit-export
artifacts; tenant view caches; replay envelopes; connector-derived identities;
derivatives P&L snapshots; Silver facts; the hash-chained Bronze tier; and
the domain-module stores (agentic observability, cross-domain accounts and RWA
holdings, agent correlation observations, and intelligence findings such as
risk assessments, recommendations and hypotheses naming the subject); and
per-subject app state (Noesis conversations the subject started or that name
them, reward rows naming them, their display preferences). Two
legal-retention audit stores, the recommendation-execution log
(`consent_audit_log`) and identity decision evidence, keep their rows with the
subject's references replaced by a keyed, tenant-scoped pseudonym
(`audit_subject_pseudonyms`). New Noesis conversations record the
`principal_id` that started them.
Bronze rows are erased by chain-preserving tombstone. Reward eligibility
decisions are retained under legal retention (`skipped_legal_hold`). No step
is left `pending`, so the request's `overall` becomes `completed`, or
`requires_manual_review` when an indexed offline ML artifact embeds the
subject. See `docs/reference/privacy/dsr-erasure-coverage.md`.

---

### Analytics Service Commerce KPI

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/analytics/commerce/kpi` | Commerce KPI summary: spend rate, approval latency, settlement degradation, entitlement reuse rate (`commerce:read`) |

**Query Parameters:** `period` — `"7d"`, `"30d"`, `"90d"`, `"all"` (default: `"30d"`)

---

### Identity Service (v8.9.0)

Core identity resolution and entity management endpoints.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/identity/resolve` | Resolve cross-device/cross-wallet identity from a set of signals — returns canonical entity_id + confidence. The route is disabled by default (`IDENTITY_RESOLUTION_ENABLED=false`; staging tasks set it on) and, when disabled, returns `200` with `decision: blocked` and `blocked_reason: identity_resolution_disabled` and is blocked unless the server finds an identity-link consent receipt for the authenticated tenant and request `anonymous_id`; a caller-supplied consent snapshot is not authorization. A `user_id` sent with a matching `anonymous_id` may merge deterministically (`authenticated_user_binding`) when auto-merge is enabled; otherwise it is a review candidate when manual review is enabled, or blocked |
| GET | `/v1/identity/entities/{entity_id}` | Get full entity record with all linked identifiers. The entity, alias, graph and audit reads, `/conflicts` and the legacy `/profiles/{user_id}` reads require the `read` permission |
| GET | `/v1/identity/entities/{entity_id}/aliases` | List all aliases (wallets, emails, devices, sessions) for an entity |
| GET | `/v1/identity/entities/{entity_id}/graph` | Entity subgraph (neighbors, edges, relationship types) |
| GET | `/v1/identity/entities/{entity_id}/audit` | Full audit trail for this entity — merges, splits, signal additions |
| POST | `/v1/identity/verification/wallet/challenges` | Issue a wallet proof challenge bound to current consent and tenant/site namespace (`write`) |
| POST | `/v1/identity/verification/wallet/challenges/{challenge_id}/verify` | Verify and atomically consume the wallet proof challenge (`write`) |
| GET | `/v1/identity/entities/{canonical_entity_id}/evidence` | List verification evidence bound to an entity; response is redacted (`read`) |
| POST | `/v1/identity/evidence/{evidence_id}/replay` | Retry resolution from active, unexpired durable evidence; internal resolver errors remain retryable and legacy wallet records may require a fresh proof (`write`) |
| POST | `/v1/identity/evidence/{evidence_id}/revoke` | Revoke verification evidence and remove its proof-derived verified alias when no unexpired active proof remains (`write`) |
| GET | `/v1/identity/conflicts` | List entities with unresolved identity conflicts (`read`) |
| POST | `/v1/identity/merge` | Merge two entities into a single canonical entity (`admin`) |
| POST | `/v1/identity/split` | Split a merged entity back into its source components (`admin`) |
| POST | `/v1/identity/recompute` | Trigger a full confidence recomputation for one or all entities (`admin`) |
| GET | `/v1/identity/health` | Identity resolution subsystem health — DB ping, total entities, open conflicts, queue depth |
| POST | `/v1/identity/suppress` | Suppress an identifier hash — revokes matching aliases and blocks future resolution (`write`) |
| DELETE | `/v1/identity/suppress/{suppression_id}` | Revoke an active suppression rule (`write`) |
| GET | `/v1/identity/suppressions` | List active suppression rules for the authenticated tenant (`read`) |
| GET | `/v1/identity/profiles/{user_id}` | Get the caller's tenant's stored profile for a user/entity (404 for another tenant's) |
| PUT | `/v1/identity/profiles/{user_id}` | Upsert profile record for a user/entity |
| GET | `/v1/identity/profiles/{user_id}/graph` | Profile-scoped graph view (bounded to 50 neighbors); only neighbours tagged with the caller's tenant |

**Permissions:** `read` for GET queries; `write` for resolve/profiles/wallet proof; `admin` for merge/split/recompute/conflicts.

#### Wallet ownership proof

Both wallet verification routes also require `identity_continuity.resolution_enabled`.
Create a challenge with `POST /v1/identity/verification/wallet/challenges` and
`{ "anonymous_id", "wallet_address", "chain_namespace", "tenant_app_key?" }`.
`tenant_app_key`, when supplied, is an SDK site ID selector. Tenant-wide secret
credentials may select only an active site registered to that tenant; a
site-bound credential may select only one of its bound sites. The resulting
identity namespace matches ingestion (`site:<site_id>`); without an app
selector, a tenant-wide credential uses `tenant:<tenant_id>`. The response data
contains `{ "challenge_id", "wallet_address", "chain_namespace", "message",
"expires_at" }`. Verify with
`POST /v1/identity/verification/wallet/challenges/{challenge_id}/verify` and
`{ "challenge_id", "anonymous_id", "wallet_address", "chain_namespace",
"signature", "tenant_app_key?" }`. The selected app scope must match the
challenge. The server re-evaluates consent for that exact anonymous subject
before verification.

Supported signatures are EVM `eip155:*` EIP-191 `personal_sign` and Solana
Ed25519 over the exact UTF-8 message (standard Base64 signature). The consumed
proof is chain-scoped and replayed through the existing resolver for the
consented anonymous subject. It proves key control for the challenge only; it
does not authorize a transaction or establish exclusive custody. Sui
transaction verification is a separate execution-evidence path, and Sui wallet
signature formats are not accepted here.

`GET /v1/identity/entities/{canonical_entity_id}/evidence` lists redacted
evidence for an entity. `POST /v1/identity/evidence/{evidence_id}/replay`
retries resolution using the durable evidence record and requires `write`.
Its response includes `evidence_id`, `status`, `decision`,
`canonical_entity_id`, and `error_code`; a canonical ID is returned only for
accepted `create`, `link`, or `merge` decisions. Public errors use stable codes:
`evidence_replay_failed`, `verification_evidence_expired`, and
`wallet_evidence_reverification_required`. A concurrent retry returns
`in_progress` without starting a second resolver run. The endpoint is
unavailable while identity resolution is disabled, and expired or malformed
evidence is marked expired without replay; after the transition, the
proof-derived verified alias is removed only if no other unexpired active
proof remains. Issuance, retry, revocation, and alias cleanup are serialized
per tenant and identifier. Replay claims have a renewable lease and fencing
token, so a stale claim left by a crashed worker can be reclaimed without
allowing the old worker to overwrite the retry. Detailed resolver and
repository exceptions remain in server logs. Resolver `internal_error`
outcomes mark the replay job failed so a later request can retry; previously
completed jobs with that recorded reason can also be reclaimed. For legacy
wallet evidence without an encrypted subject, a previously completed replay
returns its cached outcome only when its summary has no `internal_error`
reason. Otherwise the endpoint returns `reverification_required` and a fresh
wallet proof is required. Revocation
never sends revoked proof through the affirmative replay path. When no
unexpired active proof remains for the identifier, its verified alias is
revoked; another active proof preserves the alias. Revocation does not
automatically reverse an earlier entity merge, which requires the explicit
identity split workflow. If alias cleanup fails, the revoke request reports
failure and can be retried after repository access recovers.

---

### Identity Service — SIWX Session Binding

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/identity/siwx/bind` | Bind a SIWX wallet session to an identity (identity evidence only; `write`) |
| GET | `/v1/identity/siwx/status/{session_id}` | Check SIWX session binding status |
| DELETE | `/v1/identity/siwx/{session_id}` | Revoke a SIWX session binding (`write`) |
| POST | `/v1/identity/staging-proof-scenarios` | Staging only (mounted and served only when `AETHER_ENV=staging`). Records one identity-continuity scenario result for the calling tenant (`admin` permission, own tenant only; route policy marks both proof routes sensitive and audited) |
| GET | `/v1/identity/staging-proof-capture` | Staging only. Reads the calling tenant's recorded scenario evidence and identity runtime state for the proof pack (`admin` permission). Answers `503` unless `AETHER_DEPLOYMENT_ID` is set; delivery sets it to the running backend image digest |

SIWX (Sign-In With X) session bindings record which identity a wallet session belongs to. Aether no longer issues payment challenges or entitlements (ADR-012), so a binding is identity evidence only; it grants no access.

---

### Profile 360 Service (v8.5.0)

Holistic user/entity omniview — composes data from all Aether subsystems into one canonical profile view. Does not duplicate data; aggregates from identity, analytics, consent, graph, intelligence, and lake subsystems.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/profile/{user_id}` | Full holistic profile (identity + identifiers + consent + timeline + graph + intelligence + lake + provenance) |
| GET | `/v1/profile/{user_id}/timeline` | Paginated event timeline with optional `event_type` filter. Each event carries its `actor` block (`shared.activity.actor`: performer, principal, beneficiary, execution identity, `automation` of `human`, `automated`, `assisted` or `unknown`, and any client claim under `sourceReported`); `actors` counts the returned events by class, with older rows as `not_recorded`. `automation=` keeps one class (`400` for any other value), matched in the event query before `limit`, so a page of agent events never hides the person's |
| GET | `/v1/profile/{user_id}/graph` | Graph relationships (bounded to 50 neighbors) |
| GET | `/v1/profile/{user_id}/intelligence` | Risk scores + Gold-tier features + model outputs |
| GET | `/v1/profile/{user_id}/identifiers` | All linked wallets, emails, devices, sessions, social handles |
| GET | `/v1/profile/{user_id}/provenance` | Source attribution across identity, onchain, social data |
| GET | `/v1/profile/resolve` | Resolve any identifier to canonical profile_id (query params: `wallet`, `email`, `device`, `session`, `social`, `customer`, `user_id`). An SDK `user_id` or `customer` resolves first through identity resolution's tenant-scoped `user_id` alias and returns the canonical entity id with `canonical_entity_id` and `resolution_source: identity_resolution`; `customer` then falls back to the legacy graph, `user_id` answers 404 |
| POST | `/v1/profile/resolve` | Same resolution with exactly one identifier in the JSON body (`wallet`, `email`, `device`, `session`, `social`, `customer` or `user_id`), so the identifier never appears in a URL; a read (`read` permission), on the delegated-MCP read allowlist |
| GET | `/v1/profile/{user_id}/lake/{domain}` | Domain-specific Gold data (identity, market, onchain, social) |
| GET | `/v1/profile/{user_id}/campaigns` | Campaign attribution derived from analytics event stream |
| GET | `/v1/profile/{user_id}/tier` | Entity tier (Whale/Shark/Dolphin/Fish/Shrimp) + percentile rank |
| GET | `/v1/profile/{user_id}/asset-composition` | On-chain portfolio composition by asset category |
| GET | `/v1/profile/{user_id}/pnl` | Realized + unrealized PNL, TVL delta. 404 unless the entity row or a wallet linked to it belongs to the caller's tenant; realized PNL reads only the addresses that tenant linked to the entity, and is `null` with `data_confidence: "unavailable"` when the tenant linked no wallet to it |
| GET | `/v1/profile/{user_id}/trading-profile` | On-chain trading behavior (pairs, protocol loyalty, gas) |
| GET | `/v1/profile/{user_id}/location-history` | City-level location history with classification |
| GET | `/v1/profile/{user_id}/temporal-heatmap` | Weekday × hour activity from the profile's session rollups, windowed on activity time, in each session's device zone and in UTC, with the zone's source, confidence and coverage (see PROFILE-360-AGGREGATION). Only the person's own events count: events a validated agent performed are left out and reported as `excluded_automated_events` / `excluded_automated_sessions`. The summary's `timezone`, `timezone_state` and `timezone_reason` come from the shared resolution below |
| GET | `/v1/profile/{user_id}/timezone` | The person's timezone now (`identity.profile.subject_timezone`): `state` `known`, `conflicted` or `unknown`, `zone`, `source` (`device_reported` or `residence_place`), `confidence`, `effective_from`, `last_observed_at`, `freshness`, every candidate and a `reason`. Device zones are weighed by the person's own event volume; a residence place's asserted zone is used alone or as a cross-check, never a network place. When the session or SDK-id read hit its bound, a zone that would be known is `unknown` with reason `device_evidence_truncated` (the left-out evidence could contradict it) and the sample's zone as `provisional_zone`; a conflict found in the sample stays `conflicted` |
| GET | `/v1/profile/{user_id}/routine` | Established local routine slots (weekday or weekend, local hour) active in at least three weeks of the baseline, and whether the last 14 days stayed in them (`change`: `consistent`, `shifted` or `no_recent_activity`). `state: insufficient_history` with fewer baseline weeks; `unavailable` when sessions cannot be read. Agent-performed events are left out |
| GET | `/v1/profile/{user_id}/social-intelligence` | Cross-platform social aggregation |
| GET | `/v1/profile/{user_id}/journey-economics` | Per-journey ROAS, CPA, LTV, retarget score |
| GET | `/v1/profile/{user_id}/device-performance` | Conversion rate per device type |
| GET | `/v1/profile/{user_id}/funnel` | Staged conversion funnel (Impression→Swap→LP) |
| GET | `/v1/profile/{user_id}/time-to-convert` | Median time between funnel stage transitions |
| GET | `/v1/profile/{user_id}/retarget-recommendations` | Analyst-review retargeting recommendations |
| GET | `/v1/profile/{user_id}/web2` | TradFi + credit signals (requires `credit` consent) |
| GET | `/v1/profile/{user_id}/protocol-metrics` | Protocol TVL/volume/fees (DAO/DEX entities) |
| GET | `/v1/profile/{user_id}/governance-activity` | Governance proposals + votes (DAO entities) |

**Query params:** `include_timeline`, `include_graph`, `include_intelligence`, `include_lake` (all default true), `timeline_limit` (1–500). Intelligence extension endpoints also accept `?window=30d|60d|90d|lifetime`.

**Permissions:** `read` for all profile endpoints

---

### Economic Value Service (v8.9.0)

Unified economic observability across Web2, Web3, agentic (x402), and campaign rails. Entity-scoped breakdowns plus tenant-level rollups. The agentic breakdown is composed from `PaymentIntentRepository` and `SettlementEventRepository` via `AgentProfile360EconomicComposer` (spend by currency normalized to USD, service call counts, settlement reliability) and degrades to an empty response on composer errors.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/profile/{entity_id}/economic` | Economic profile: financials (PNL) and on-chain asset composition (served by the profile service) |
| GET | `/v1/profile/{entity_id}/economic/web2` | TradFi signals; `403` without `credit` consent (profile service) |
| GET | `/v1/profile/{entity_id}/economic/web3` | Asset composition, PNL and trading profile (profile service) |
| GET | `/v1/profile/{entity_id}/economic/agentic` | Agentic / x402 spend (FX-converted per currency; `null` USD total plus a `MISSING_PRICE` warning when a currency is unpriced), service calls (executions only), settlement success rate |
| GET | `/v1/profile/{entity_id}/economic/campaigns` | Campaign-attributed economic value |
| GET | `/v1/profile/{entity_id}/economic/warnings` | Missing and stale dimensions, behavioral anomalies (`behavioral_anomaly`) and measured data contradictions (`data_contradiction`) for the entity (profile service) |
| GET | `/v1/economic/overview` | Tenant economic overview (Total Value Observed, domain split) |
| GET | `/v1/economic/warnings` | Tenant-wide economic data-quality warnings |
| POST | `/v1/economic/attribution-runs/{run_id}/model-validation` | Record a tenant-scoped check of a completed run's configuration lineage against the current model configuration; requires `write` |
| POST | `/v1/economic/attribution-runs/{run_id}/model-approval` | Record an append-only approval or rejection with authenticated actor and admin authorization evidence for the exact completed run, configuration and lineage decision; requires `admin`. Approval is not calibration. |
| POST | `/v1/economic/attribution-runs/{run_id}/confidence-evaluation` | Persist a bounded, reproducible evaluation of canonical credit touchpoint temporal eligibility for an exact completed run and validated configuration; requires an authenticated principal and `write`. This does not calibrate confidence or validate causal credit weights. |

**Query params:** entity endpoints accept `?window=realtime|24h|7d|30d|90d|lifetime` (default `lifetime`; tenant overview defaults to `30d`).

**Permissions:** `read` for economic reads; `write` for model-lineage checks and temporal eligibility evaluations; `admin` for run-bound model approval. These records do not calibrate confidence, prove historic configuration immutability, or validate realized value.

---

### Intelligence Projection Plane (v8.12.0)

A **360** is an intelligence projection over canonical Aether truth — never a
competing system of record. The plane is a fail-isolated `ProviderRegistry` of
`IntelligenceProjectionProvider`s over the shared
`ProjectionRequest`/`ProjectionContext`/`ProjectionResult` contracts (TS +
Python). Nine 360s are implemented native providers (`outcome360`,
`economic360`, `infrastructure360`, `communication360`, `risk360`, `fraud360`,
`temporal360`, `population360`, `geographic360`); the rest are `in_flight`.
`implementationState` is repo metadata, **not** readiness. `infrastructure360`
was the first projection to expose a classified public route, and
Communications360 response-event evidence includes bounded provider-reported
reply associations for explicit `In-Reply-To` references, resolved to a unique
evidence-backed Silver target in the exact tenant/provider/account/thread scope
and no later than the reply. Incomplete or invalid reads remain unknown. This
adds no endpoint and establishes neither identity/authority nor causal response
outcomes, complete message history or freshness.

The Silver writer also persists an exact provider-thread observation in the same
database transaction; it carries the recipient's canonical `profile_id` only
when identity resolution recorded it on the fact, which Communication360
`profile_links` resolves with an exact claim. Communication360 composes bounded provider/account/thread
message groups and resolves source-subject inventories through exact canonical
source references and Silver fact rejoins. Durable Silver replies require no
synthetic act to expose the same bounded reply association. Incomplete or
ambiguous inventory reads are withheld; upstream completeness remains unknown.
Explicit authenticated webhook roster membership separately joins canonical
Conversations to provider/account/thread scope atomically with participant
roles. External thread IDs are never canonical Conversation aliases. All eleven
Communications360 product slots use isolated namesake sections, with exact
message/thread/profile routing and explicit episode/journey references. Risk
supports only exact agent/source/profile authority paths. Historical membership,
freshness, upstream authorship and causal outcomes remain unsupported. No new
endpoint or migration is added.

`communication360` follows the same read-only route template (every route a GET,
tenant-scoped from the authenticated tenant, capability-gated on
`infrastructure360.read` / `communication360.read`); `risk360` and `fraud360`
expose the same pattern behind their convergence flags (below):


| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/infrastructure/{subject_kind}/{subject_id}` | Run the infrastructure360 projection for the requesting tenant (summary / state / deployments / evidence / findings sections; `subject_kind` ∈ `deployment` \| `infrastructure`) |
| GET | `/v1/infrastructure/health` | Plane probe: provider registered + contract-compatible (`availability()` only) |
| GET | `/v1/communication360/{subject_kind}/{subject_id}` | **Not mounted in `main.py` today.** Run the communication360 projection for the requesting tenant (information-fidelity / knowledge / authority / resolution engines over the comms canonical facts; read-only) |
| GET | `/v1/communication360/health` | **Not mounted in `main.py` today.** Plane probe: provider registered + contract-compatible (`availability()` only) |

**Permissions:** `read` + the projection's `infrastructure360.read` / `communication360.read`
capability key (fail-closed). The infrastructure360 provider reads the
`infrastructure_facts` / `infrastructure_state` / `deployments` authorities; the
communication360 provider reads the `communication360_facts` store over the comms
silver path and the ratified information / knowledge / participant authorities.
Both projections are `graphMutationPolicy: read_only` — there is no write path.

`risk360` and `fraud360` expose the same classified read-only projection surface
pattern — each is an `implemented` native provider with
`legacyBindings.migrationMode: converged` (repo metadata, **not** readiness),
`graphMutationPolicy: read_only`, and `ownsCanonicalTruth: false`. The routes are
wired in `main.py` behind the convergence flags `AETHER_RISK360_ENABLED` /
`AETHER_FRAUD360_ENABLED` (both default OFF — when a flag is off the router is
not mounted, so the surface answers 404). Each
mirrors the infrastructure360 surface pattern (every route a GET, tenant-scoped,
no write path) under its own prefix, capability-gated on `risk360.read` /
`fraud360.read`:

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/risk360/{subject_kind}/{subject_id}` | Run the risk360 projection for the requesting tenant (`subject_kind` ∈ `agent` \| `cluster` \| `contagion_path` \| `entity` \| `population` \| `relationship` \| `source` \| `support_case`); 404 for an unserved kind, 503 when the provider is unregistered |
| GET | `/v1/risk360/health` | Plane probe: risk360 provider registered + contract-compatible (`availability()` only) |
| GET | `/v1/fraud360/{subject_kind}/{subject_id}` | Run the fraud360 projection for the requesting tenant (`subject_kind` ∈ `entity` \| `relationship` \| `agent`); 404 for an unserved kind, 503 when the provider is unregistered |
| GET | `/v1/fraud360/health` | Plane probe: fraud360 provider registered + contract-compatible (`availability()` only) |

#### Product Experience 360 frames

The product catalog contains 19 distinct 360 surfaces. The shared frame route
composes their declared slots from tenant-scoped projection and direct surface
providers; it does not create a separate truth store or write graph state.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/experience360/frames` | Compose a product 360 frame; tenant scope comes from authenticated request state and policy runs before provider reads. Optional `validAt` (zoned ISO-8601) asks what held in the world at that instant, alongside `asOf` / `timeRange` (what Aether knew); providers without valid-time support ignore it. Profile 360's `state` section includes a `canonical_activity` dimension counted from `semantic_facts` (by action, source type and object kind; bounded by `asOf`), and a `source_standing` dimension that says how many values on the subject's ten newest objects are reported, corroborated or disputed, without the values |
| POST | `/v1/experience360/frames?explain=true` | Governed explanation with slot states, usage guidance, reasons, provider lineage and permitted evidence. Allowed frames include `scope.measurementContextHash` for the normalized read scope. Omits raw section content. |
| POST | `/v1/experience360/frames/eligibility` | The same governed frame request plus `action`, `consequential` (default true; it can only make a known action stricter: an action its preset calls consequential, such as `schedule_outreach`, stays consequential even when the request says false, and the response notes `consequential_source: action_preset`) and optional `actionSlotIds`. Consequential presets retain every catalog-required slot even on narrow reads and require a current compatible subject. Returns, per slot, what an agent may do with it (`use`, `validate_first`, `refresh_first`, `verified_inputs_only`, `stop`, `do_not_infer`, `do_not_retry`, `do_not_use`), the worst as `verdict`, `blockingSlots`, and `eligible`: a consequential action is eligible only when every slot it depends on is usable (available with adequate quality and fresh, or empty with no blocking reason: an empty read of a partly implemented slot is `do_not_infer`); an investigation may always read. Optional `actor` (`kind` `human` or `agent`, `entityId`, `principalEntityId`) names who would act. The response's `requirements` lists the action's own prerequisites, checked at evaluation time (`shared.intelligence_projections.action_requirements`): `schedule_outreach` needs a known timezone, `marketing` consent and, for an agent, a current delegation from the named principal covering the action on this subject (its resource named in the subject's own namespace, `agent:agent-2` for an `agent` subject, never `entity:agent-2`); `retention_intervention` needs the person's own events at zero over 30 days on a complete read (a session counts by its last person event, so one that began before the window cannot hide recent activity; events of validated or merely claimed agents are not the person's), consent and the delegation; `adjust_spend` needs the delegation and comparable campaign coverage with priced revenue in the same currency for two adjacent completed periods of equal duration. Calendar dates use the request timezone and include the entire end date. The prior period ends at the instant the requested period starts; `evaluate_behavioral_drift` an established routine. Consent counts under the subject id and each SDK user id that verifiably resolves to it, each decided by the consent receipt authority (so an expired or revoked receipt, or a recorded GPC/DNT signal, is a refusal; a legacy record's refusal also counts): met when the authority grants under one and nothing refuses under any; an identity read that fails or is cut short is unmet. A consequential action with an unmet prerequisite is not eligible; a lookup that fails is unmet. The prerequisites are read only when the frame read itself was allowed: for a suppressed frame, a frame whose policy is not `allowed`, or a slot that is `do_not_use`, `requirements` is `{"evaluated": false, "reason": "frame_read_not_allowed", "met": false}` and nothing about the subject is read. Like the frame read, it is read-semantic: `read` permission suffices |
| GET | `/v1/experience360/catalog` | Return all catalogued surfaces and technical-provider registration state, plus `records`: the Entity / Agent and Relationship Records, each with its route, Access Kit capability and the surfaces and slots it composes per subject kind |

Frame slots carry a freshness verdict when the surface declares
`freshnessPolicy.slots` (Profile360 today). On a current read, a slot is
`fresh` or `stale` against the tenant's source watermarks, with `sourceAsOf`,
`ageSeconds` and `maxAgeSeconds`; a stale slot keeps its content and adds the
reason `slot_freshness_stale`. A source with no watermark reads `unknown`, and
so does one dated more than 60 seconds after the evaluation instant (clock
skew): its age cannot be known, so it is never reported `fresh`.
Point-in-time reads (`asOf`) are not evaluated. Thresholds are overridable with
`EXPERIENCE360_FRESHNESS_MAX_AGE_OVERRIDES`.

The following authority writes feed partial 360 projections. They use the
authenticated tenant and actor rather than caller-supplied identity:

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/workflows/definitions` | Register an immutable Workflow360 definition revision with typed trigger and step configuration; write authorization required |
| GET | `/v1/workflows/definitions/{workflow_id}` | Read the latest exact-tenant revision; incomplete or unavailable authority reads return 503 |
| POST | `/v1/social360/evidence/trust-edges` | Record an operator trust assertion against exact canonical entity and event evidence; admin permission required |
| POST | `/v1/social360/evidence/contagion` | Record source-asserted transmission evidence against an exact observed path and linked risk signals. The cited source observation must be a Bronze row with ingress rights and a non-empty `provenance.source_trust`; provider-runtime envelopes now stamp it with their credential class (`VERIFIED_WEBHOOK` for signed webhooks), the same value the gateway records. Path edges must carry timezone-aware `observed_at` in chronological order no later than the record's `observed_at`, and each risk signal must be on a path entity with a parseable `observed_at`; write permission required |
| POST | `/v1/social360/records` | Tenant social records (`identity`, `connection`, `interaction`, `content`, `community_membership`, `metric`) for one `platform` into the Social Silver plane (Bronze then the validated-events topic); provenance is stamped `tenant_imported` / `imported_source`, and a nested `records` array in `fields` is dropped so every projected record passes the same checks; an identity binds to a canonical person only from a server-held credential or a valid tenant webhook signature and only to an entity in the tenant registry; a `follow` connection whose two identities are bound to canonical people (a bare account id is read as `<platform>:<id>`, the same canonical social identity the Silver projector stores) is promoted to a governed `FOLLOWS` graph edge through relationship promotion (registry floor, idempotent; needs `AETHER_SOCIAL360_ENABLED`, on in staging), and the response reports `follows_promoted`; the promoted edge carries `observed_at`, the latest timezone-aware source observation time among its supporting follows (distinct from `valid_from`, the promotion time), which contagion evidence uses to check path chronology; write permission required |

Workflow definitions do not certify run execution. Social assertions do not
mutate graph relationships or prove contagion. Their frame reads retain
source, policy, evidence, completeness, and freshness limitations.
A slot whose bound projection section is `missing`, `unknown`, `unavailable`,
`stale` or `degraded` always carries a reason: `bound_projection_section_<state>`
plus the section's own warnings.
Workflow360 frame reads may select a historical definition only for an exact
workflow ID and point-in-time `asOf` anchor from a complete bounded revision
history. The HTTP definition route above returns the latest revision.

The current definition frame summary includes the backend-stamped
`registeredByActorRef` and reports `registrarIdentityState`,
`registrarIdentityReason`, `registeredByCanonicalHumanEntityId`, and
`registrarIdentityEvidenceRefs`. The canonical Human ID is present only when
one active tenant `USER_ID` alias and identity evidence resolve the registrar.
Historical `asOf` frames leave that identity unknown; registration does not
identify a workflow run initiator or approver.

Execution rows written by the former `POST /v1/agents/{agent_id}/execute`
route (retired by ADR-012) may carry a caller-reported association with
`workflow_definition_id`, `workflow_definition_revision`, and
`workflow_definition_digest`, accepted at the time only with a same-tenant AI
invocation run link, a complete bounded as-of definition read, matching active
revision/digest, and an Agent step. Workflow360 run frames revalidate those
historical records and show a degraded `workflow_summary` with the definition
record and execution evidence. Trigger, step, and external-effect execution
remain unknown; historical run-definition replay is unavailable.

With the approval slot policy allowed, Workflow360 can also join an approved
execution's recorded human permission check and agent delegation decision to
the matching current tenant grant and exact agent, action, resource, and amount.
The join does not establish current authorization or external execution.

Workflow360 actions may additionally show the linked execution's recorded
executor result and an exact current resource named by its approved request,
after the actions slot is allowed. Tool results and resource operations remain
unknown. Resource evidence excludes oversized reads, incomplete identifiers,
future evaluations, and conflicting resolved associations; repeated identical
evidence is deduplicated.

The same endpoint accepts one `journey_action_reference` or
`risk_action_reference`. The server validates the exact tenant, current journey
intent or approved risk decision, action, and resource before recording the
caller association on the lifecycle request. Slot-authorized Journey360 and
Risk360 reads can show the recorded request with evidence; it does not prove
dispatch or an external effect. Journey360 and Risk360 dispatch reads also
require the persisted tenant `action.dispatch` policy decision for the exact
dispatch, actor, selected action, target, elevation/approval context, and
association; this records the application permission and approved-decision
checks, not event-time authority, connector execution, or an external effect.
For execution-bound x402 approvals, the decision also records the authenticated
human's request-time `commerce:approve` check.

An idempotent dispatch replay must supply the same association reference and
match the persisted tenant, action, canonical action decision, selected action,
and recommendation tuple. The replay uses the original stored association rather
than asserting that its Journey intent or Risk decision is still current.
Before authorization persistence, the reservation is `authorization_pending`.
An atomic `authorizing` claim serializes retries of that reservation; policy
evaluation or policy/audit persistence failures restore the pending state without
calling the connector. A successful retry retains the original dispatch identity.
Completed dispatches replay without another connector call.

Journey360 and Risk360 dispatch reads also join bounded delivery evidence along
the canonical `action_dispatches` → deterministic `DeliveryIntent` →
`DeliveryJob` → `ProviderReceipt` → external-resource-link chain. Connector
delivery is reported only when the exact tenant, dispatch, job, receipt,
provider, external ID, and temporal links agree. Missing provider evidence is
reported as unknown; ambiguous, malformed, cross-tenant, or incomplete reads
fail closed. The intelligence dispatch receipt endpoint and its receipts do
not substitute for this worker evidence chain.

The tenant-facing `/v1/delivery/outcomes/ingest` endpoint records
`producer_provenance: caller_asserted` and clears caller-supplied signature
authority. Such events are not treated as verified callbacks by the projection
reader. Callback events enter the verified evidence set only after signature
verification and exact binding to the tenant, provider receipt, and external
resource. Connector receipts and verified callbacks alone leave `externalEffect`
as `not_independently_verified`. Separately, Jira delivery can produce a durable,
credential-bound issue read-back matching the requested key, project, and title.
The reader requires exact tenant, subject, dispatch, policy, receipt, provider-site,
payload-digest, and temporal bindings before reporting
`provider_resource_readback_verified`. Other providers remain unsupported for
this verification; issue existence does not prove a business outcome or complete
execution coverage.

Communication360 Agent authorship requires an exact tenant-owned canonical
Agent author binding with provider scope, event-time role validity, and trusted
source evidence. Historical authorship remains unknown until participant-role
replay is available, and provider conversation scope does not establish
canonical Conversation membership. The slot reads available on an Agent frame when every observed agent author binding resolves to an exact tenant delegation (by grant id, or by a unique provider delegation reference in the grant metadata) and that delegation's `communication.author` scope on the thread is decided, allowed or denied, at the binding's event time with no capped read. Author roster completeness, current action authority and freshness stay disclosed limitations; any unknown decision keeps the slot degraded.

Frame responses retain slot state, evidence/provenance, freshness, quality,
policy, and actor/authority metadata where canonical sources support them.
Unsupported subject/provider paths and unavailable evidence remain explicit
`unknown`, `missing`, or `degraded` states; the route does not imply that every
catalog slot is complete. The 18-entry product catalog is crosswalked to the
checked-in `docs/reference/source-of-truth/AETHER_360_BACKEND_SINGLE_SOURCE_OF_TRUTH.md`;
that file is the backend acceptance contract, while the supplemental
architectural blueprint provides context without expanding the 19-surface
scope. All 19 contracts now have source-aligned metadata and required-slot IDs.
Source alignment does not certify provider conformance or runtime completion.
The registry contains 25 technical projections; 9 are marked `implemented` and
16 remain `in_flight`. All 25 register at application startup, and registration
does not promote implementation status.

The current provider paths add bounded evidence to required surface slots
without claiming surface completion. Account360's `members` slot treats
tenant-scoped `MEMBER_OF` graph edges as candidates, requires exact live
graph-mutation-ledger evidence, and joins the exact tenant member entity; the
bounded scans do not establish complete roster coverage or freshness.
Account360 contract evidence requires an explicit `contract_profile_id` from
the exact tenant and account billing record; a generic repository `id` is not
treated as contract identity. Contract obligation, history, and freshness
coverage remain partial.
Account360 `contracts` also reads billing-provider subscriptions
(`account_subscription_contracts`): a signature-verified Stripe
`customer.subscription.created|updated|deleted` event on the tenant's
payment-rails webhook endpoint becomes one contract record per subscription
(`stripe:<subscription id>`) with typed terms only (status, billing model and
period, product and price references, currency, start, end and renewal dates;
no amounts). It is bound to an account only when the subscription's
`metadata.aether_account_id` names an existing `account` or `organization`
entity in the same tenant; untagged subscriptions stay unbound and never reach
Account360. A newer Stripe event replaces an older one; a redelivery never
regresses it. Distinct events with the same one-second `created` resolve by
lifecycle order (deleted, then updated, then created), then a terminal status,
then event id, so any delivery order converges. The ordering check and the write are one compare-and-set on the stored row, so of two overlapping webhooks for the same subscription an older one can never land last; a delivery that keeps losing that race fails so the provider retries it. Subscription events never become funding sessions. A complete,
timestamped, untruncated contract read is available, with the freshness SLA
disclosed (`account_contract_freshness_sla_unconfigured`).
Account360's `profiles` slot follows
tenant-scoped `MEMBER_OF` edges to exact entity-registry members and requests
each member's Profile360 frame under that member's own policy; denied profile
slots are omitted. Its `journeys` slot reads each current human member's
Profile360 `journey_participation` the same way. Either slot is available only
when the member roster is complete through the graph mutation ledger and every
member's frame was read (no fan-out truncation, reader failure or policy
withholding, and for `journeys` no member whose own journey read was capped or
partial); otherwise it stays degraded. A profile freshness SLA, and for
`journeys` historical membership and direct account journey ownership, stay
disclosed limitations.
Profile360's required `risk_summary` slot reuses Risk360 assessment and evidence
only for exact tenant, subject-kind, and subject-ID matches on entity and Agent
subjects. Its freshness stays unknown until the Risk360 source reports a
timestamp, so the slot stays degraded while the other required Profile slots remain independently
evaluated.
Profile360's required `value_summary` slot reuses Economic360 summary and
evidence only for exact tenant, subject-kind, and subject-ID matches on
canonical entity and Agent subjects, and binds Outcome360 for entity subjects
(same-id human outcome rows only). With the durable outcome-truth store enabled
(staging), Outcome360 reads the subject's rows through the bounded subject index
(at most 500, truncation degrades the section; a subject with no index entry,
such as one whose outcomes predate the index, is indexed once from a tenant scan),
so a reconciled order for the
exact entity presents the slot available; without outcome rows it stays
degraded or empty.
Profile360's required `relationships` slot reads exact entity-subject graph
ledger evidence through Relationship360 after slot policy evaluation. Profile
aliases, account-member relationships, graph completeness, and Profile-specific
freshness are not inferred, so that slot remains degraded or unknown.
Profile360's required `location_temporal` slot reuses Geographic360 location
evidence and timeline only for an exact tenant entity subject. Recorded
timestamps and validity bounds are preserved without claiming a continuous
physical trajectory; profile alias resolution, cross-surface completeness,
historical point-in-time reconstruction, and Profile-specific freshness remain
unknown, so the slot stays degraded.
Profile360 `session_history` joins each resolved, tenant-scoped source identity
carrying a session identifier to its exact `analytics_sessions` rollup and the
identity-owned analytics events for that session. When every resolved session
has both, and no read is capped, mismatched or unavailable, the slot is
available; session roster and event-timeline completeness stay disclosed
limits. Any missing rollup, missing events, foreign-entity event or capped read
keeps it degraded.
Profile360 `communications` reads the Silver message spine by the exact profile
entity and keeps only recipient-side messages bound to a verified
`comms_provider_identities` record with a recorded consent receipt for that
binding. When every returned message joins that way and the read is not
truncated, the slot is available, with the recipient-only spine disclosed;
a skipped sender-side, unbound or unconsented message, or a truncated read,
keeps it degraded.
The prediction writer resolves each input event under the exact canonical
entity. When one is missing there, it also reads events recorded under the SDK
user ids that currently resolve to that entity. A crosswalk that is unavailable
or truncated never widens the lookup, and an event stamped to another entity
never counts. A predicted state written `stage:<stage_id>` must name a stage in
the tenant's current journey stage definition, and that definition version is
cited as `journey_stage_definitions` evidence. Other state codes are unchanged.
Profile360 `likely_next_states` rechecks the recorded inference decision and,
for session models, the exact current identity binding before returning a
prediction. It reads outcome truth only through the exact tenant, prediction
ID, and `profile-outcome-labels.v1` contract. A unique same-subject fact whose
observed time and any recorded achieved time fall within the prediction
validity interval and no later than the request anchor is returned under
`reportedOutcomeAssociations` with its evidence references. This read requires an independent outcomes-domain
policy decision; permission for the Profile slot alone does not authorize it.
The association is reported evidence, not an evaluation of predicted-state
success or correctness; ambiguous, invalid, future, and truncated reads do not
return linked facts and report incomplete coverage. This
read does not re-evaluate current consent or establish historical identity,
model calibration, complete outcome coverage, or outcome verification.
Separately, `profile-state-adjudication.v1` supports policy-authorized canonical
churn/retention adjudications and exact-artifact evaluations over closed prediction
horizons. The provider validates the evaluator, sample contract, final state and
source-event evidence and recomputes evaluation metrics from the admitted sample
manifest before exposing them. These paths bind the slot's `outcome_facts` and
`model_governance` references; `modelCalibrationVerified` remains false and
applicability remains unknown.
Agent360's `evidence_trace` joins agentic compatibility rows to canonical
Bronze only when tenant, agent, source-row ID, event ID, schema version, event
type, and timestamp match exactly. Historical rows without the reciprocal link
remain unresolved; Rights source identity, source trust, and a freshness SLA
remain unknown.
Agent360's required `owner_delegator` slot resolves a configured
`owner_entity_id` through the bounded tenant-scoped canonical entity lookup and
joins it to the resolved canonical Agent only when the tenant graph contains an
exact `OWNS` or `OWNS_AGENT` edge. The 2,000-edge scan reports truncation and
scope uncertainty. Claims cite graph-edge, configuration, and identity
evidence; a stored edge does not establish legal or effective ownership,
historical validity, freshness, or action authorization.
`POST /v1/agents` stamps the edge's `idempotency_key` (the claim's evidence
id) itself, so the join works in every mutation-gateway mode, including the
default `off`.
Account360's required `communications` slot fans out to the account's
current human members: each member joined through exact observed `MEMBER_OF`
graph evidence has their own Profile360 `communications` read under their own
policy, and every message must cite exactly one canonical comms fact. The slot
is available only when the member roster is complete and every member's read
succeeds; otherwise it is degraded with the reason. Delivery completeness, the
recipient spine and a freshness SLA remain disclosed limitations.
Account360's required `value` slot reads each current human member's own
Value360 `value_summary` under that member's policy: the Economic360 summary
must be bound to that exact member with a USD total and its value evidence. The
slot is available, with the members' USD sum, only when the roster is complete
and every member's rollup is complete; these are members' own observed order
values, not account-attributed revenue.
Journey360's required `communications` slot now consumes Communication360
evidence and interactions only for tenant-scoped canonical facts whose typed
`journey_id` or `journey_ids` contains the exact requested journey ID. Message
endpoints and free-text mentions do not qualify. Message-spine coverage,
completeness, freshness evaluation, and historical replay remain unknown, so
the slot stays partial.
Value360 `revenue_events` now has a production writer: a tenant's `order_refunded`
or `chargeback_observed` event that names an order (its commerce reference, else
its order id) records a negative `revenue_adjustments` row on the canonical
purchase conversion for that same order, found by the exact deduplication key
the conversion projector stores (`value/economic/refund_adjustments.py`, called
from the Silver dispatcher after the revenue projection). An event that names
no order, has no canonical purchase, or reports another currency writes
nothing; amounts are never converted. The row is an adjustment observation, not
recognized revenue.
A stored chargeback also has a Risk360 producer: `assess_reported_chargeback`
resolves the buyer from the matched purchase itself, never from the reporter: a
provider-confirmed purchase names its canonical entity, and an SDK-reported
purchase names the SDK user whose single canonical entity is the buyer (none or
several resolve nothing). A report whose `userId` belongs to anyone else
assesses no one. The writer assesses the persisted adjustment row, so a
replayed report reuses its original `adjustment_id` (the adjustment repository
returns the row first stored under the idempotency key). It assesses one
observed `payment` RiskSignal
(`tenant.reported_chargeback`) on `entity:<id>`, with evidence
`store://revenue_adjustments/<adjustment_id>`. Its score is the measured disputed
share of that purchase (disputed amount over purchase gross value, capped at 1),
or `None` when either amount is unknown; it records a disputed payment, never a
fraud finding. Both chargeback signals take their `observed_at` from the
adjustment's reported `occurred_at` (timezone-aware; an unparseable or missing
time leaves it unset, never fabricated), so Social360 contagion evidence can
order them against the FOLLOWS path. That assessed payment dimension is what
Value360's `financial_risk` slot joins. Refunds are not risk.
The same stored chargeback is also observed `payment` risk on each catalog
product the purchase named (`assess_disputed_products`): only ids in the
purchase's `product_ids` that resolve to the tenant's persisted catalog product
are assessed (at most 20), each with one unscored RiskSignal
(`tenant.reported_chargeback.product`) on `product:<id>` citing the adjustment
and the purchase. It says a payment for an order containing the product was
disputed, never a product defect. Commerce360's product `risk` reads these
records; an exact, untruncated read is available, with unresolved freshness,
history and causality kept as the slot's disclosed limitation, while invalid
or truncated reads stay degraded.
A support lifecycle event `support_case_escalated` or `support_case_reopened`
ingested through `/v1/support/cases/ingest` on a verified provider connection
also assesses one observed, unscored `operational` RiskSignal
(`provider.support_case_lifecycle`) on `support_case:<case_id>`, citing the
same provider event and connection; this is what Support360's `risk` slot
reads. Other lifecycle events produce no risk, and a risk outage never fails
the case ingest.
A provider `email_bounced` webhook with `bounce_type` `hard`, once persisted as
a `silver_comms_facts` row whose recipient resolved through a verified
provider identity binding, is assessed after ingestion
(`assess_recipients_for_persisted_comms_facts`, fed only the canonical rows
the Silver writer stored or found already stored, so a replay cites the
original fact and a failed write is never assessed) as one observed, unscored
`communication` RiskSignal (`provider.email_hard_bounce`) on
`entity:<recipient_entity_id>`, citing the fact and the binding. Soft bounces
and SDK-asserted recipients produce nothing; a risk outage never fails
ingestion. This is what Communications360's `risk_flags` slot reads.
Value360's `confidence` slot receives Economic360 attribution evidence only
when both a model confidence score and model type/version lineage are present.
The score is identified as model-reported, with calibration and application to
realized value or ROI unvalidated; model-governance calibration evidence remains
unbound.
Value360's `financial_risk` slot now requires one direct Economic360 fact claim
and one assessed Risk360 economic, payment, or transaction dimension claim for
the same tenant and exact subject. Generic RiskSignals do not satisfy the risk
side. The join is current-read only; historical or explicitly ranged requests remain
unknown because the latest risk assessment cannot prove a coordinated
snapshot. Current results remain degraded while source freshness timestamps
and complete source coverage are unknown.
The Value360 binding requests only Risk360's `financial_risk` section, which
contains evidence-backed scored financial dimensions and their assessment
lineage; general findings, poisoning evidence, policy flags, and social
propagation are not forwarded into the slot.
Execution360's `approval_chain` joins x402 approval requests and decisions to
admitted execution IDs and exact lifecycle approval references. Stored action or
resource conflicts degrade the slot and suppress the affected request and linked
decision evidence. The join covers x402 commerce only; effective authorization,
other approval authorities, historical linkage, and source freshness timestamps
remain unknown.
Execution360 also records the authenticated initiating principal separately
from the acting agent. It resolves a principal to a canonical Human only through
an exact tenant-scoped active `USER_ID` alias and active surviving identity
subject, retaining both evidence references. Missing or ambiguous identity
evidence stays unknown; this identity link does not establish action
authorization or delegation authority.
Execution360's `authority_check` also surfaces a recorded delegation-engine
decision only when `policy_log.delegation_check` joins to the same tenant-owned
execution row and the exact requested action and resource are present. The
claim cites lifecycle evidence for that row. An exact persisted evaluation
timestamp is exposed when present; legacy missing timestamps remain unknown.
Conflicting persisted execution and policy delegation references suppress the
decision and degrade the authority scope. Current or standing authority, other
authority sources, and a source freshness timestamp remain unknown.
Execution360's required `latency_cost` slot now joins canonical AI invocation
facts only when tenant, execution `action_id`, and canonical Agent match an
admitted execution. Invocation latency and evidence are preserved; known
selected costs are grouped by currency, and amounts with unknown or invalid
cost basis are not exposed. The read is bounded and does not supply total
execution, provider, or tool cost; temporal replay, other cost authorities, and
a source freshness timestamp remain unavailable. Server lifecycle duration stays
separate from invocation latency.
Risk360's `poisoning_evidence` reads versioned tenant-scoped detector records
for the exact subject, including lifecycle and evidence references. It exposes
metadata only and does not independently verify source poisoning; detector
coverage, population completeness, source identity, and freshness remain
unknown.
`POST /v1/intelligence/risk-interventions` records an operator's intervention
decision (`proposed`, `approved`, `rejected` or `withdrawn`) for an exact
subject. It requires a persisted Risk360 assessment with findings for that
subject and cites it; the actor is the authenticated principal; approving or
rejecting needs `admin`; `idempotency_key` makes retries return the same record
(the label is compared after trimming, as it is stored)
(`replayed: true`) and a changed body under the same key is a 409. Risk360's
`interventions` and `audit_history` read these records. A frame read without
`asOf` (an unbounded window) reads current intervention and poisoning records;
bounded ranges and compare/relative reads remain unsupported for them.
Risk360's required `policy_flags` slot reads exact tenant-and-Agent
`obs_agent_risk_signals` records as reported observations with evidence. It
does not present them as evaluated decisions: policy evaluation is unattested,
the model-governance policy version is absent, and non-Agent, historical, and
complete-coverage behavior remains unknown. An exact current read (`asOf` or an
unbounded window) is available with those limits disclosed. `POST
/v1/observability/agent/risk-signals` with an `agent_id` also records an
observed, unscored agentic RiskSignal (`tenant.reported_agent_risk`) and an
Agent RiskAssessment; producer failure is metered and never fails the write. `anomaly_events` admits exact
typed-subject Gold alerts with an explicit RiskSignal event reference and,
for `bronze_sdk_events`, a bounded tenant event-record join. It returns
metadata and evidence references without payload; detector coverage, cause,
severity, complete event coverage, and freshness remain unknown.
Campaign360's `anomalies` slot includes exact campaign-scoped targeting-leakage
findings with their targeting-observation and eligibility-snapshot evidence;
it separately reads bounded canonical Risk360 assessments for the exact tenant
and campaign subject, preserving assessment claim state and evidence. When both
exact reads complete (neither capped, no finding outside the period without a
timestamp, no assessment missing time or evidence) and at least one records an
output, the slot reads `available`; campaign risk producer coverage, source
anomalies and the freshness SLA stay disclosed `limitations`. An empty pair of
complete reads stays partial: it is not an all-clear. History and policy remain
unknown.
Campaign360 `cohorts_syndicates` can return bounded current FOLLOWS edges
between verified members of an explicitly linked population after slot policy
and analytics consent for both endpoints. The result preserves graph and
relationship evidence; complete topology, other predicates and history remain
unknown. When every explicit link, its membership read and its relationship
read resolve without a cap or failure, the slot reads `available` with broader
cohort and syndicate membership left as unknown dimensions.
Location360's `risk` slot now also reads bounded canonical RiskAssessments for
the exact typed subject only when timestamped event evidence cites the exact
location source observation. It keeps RiskSignals separate; cause, producer
coverage, history, policy, and freshness remain unknown. Journey360's `stages`
slot exposes only explicit `journey_role` markers from the exact current journey
version's steps, with stage taxonomy and completeness unknown. Location360's
`normalization` slot exposes canonical location-fact source/evidence links and
recorded transformation lineage: a network-egress fact records its normalizer
version (`network_egress_location_fact.v1`), the location authority's
validation version, the raw SDK event reference and its materialization time,
so complete lineage reads available (the bound section carries the same state);
facts missing any lineage field stay degraded. Location360's
`activity_density` slot reads Gold `temporal_heatmap` rows that a recorded
network-egress place writes: one row per person, canonical location fact, UTC
weekday and UTC hour, naming the exact `location_id` and the counted SDK
events (a redelivered event is not counted twice). Each observation is counted
in one atomic Gold upsert, so concurrent observations in a bin never overwrite
each other's count or cited events. Counts are recorded place
observations, not raw event volume; a complete read where every bin names
the exact location fact reads available, otherwise degraded. When the same
network lookup names the place's IANA zone, each observation is also counted
in a place-local weekday and hour bin (converted at its own instant, so
daylight saving applies per event; never the device's zone). The slot returns
those as `localPoints` with `localTimeBasis: place_timezone_at_event_time`
(empty and `null` when no zone was named), and the profile's Gold fallback
heatmap takes `peak_hour_local`, `timezone` and `timezone_source:
place_network_lookup` from them. The Geographic360 summary names its primary's
`primary_perspective`. Risk360's
`poisoning_evidence` slot gains a producer: when an SDK event claims a
well-formed canonical campaign id the tenant does not own, campaign
resolution rejects it and the ownership detector records `campaign_spoofing`
evidence (inferred, medium confidence) on the person the event's SDK user
resolves to, citing the event; a redelivered event keeps the first version.
Risk360's `financial_contagion` slot gains a producer: when a flow-of-funds
trace (`POST /v1/flow-trace/trace`, behind `FEATURE_FLOW_TRACE`) finds a
closed transfer cycle (a path that ends by revisiting one of its nodes, cut to
that cycle so a feeder prefix such as X in X→A→B→A is not assessed), each
entity on the cycle and the cycle path itself
(`contagion_path`) get a derived `transaction` RiskSignal citing the cycle's
exact transfers, scored by the measured return ratio (amount returned to the
origin over amount sent, same asset only), and a persisted assessment. The
path names its transfers, so a parallel one is not confused with them; a path stored
without those names is skipped when an edge has more than one. A contagion-path
frame without `asOf` (an unbounded window) is now read as the current state;
bounded, as-of, compare and relative reads stay unknown. The `/v1/flow-trace`
prefix is now classified in the route registry, so enabling the flag no
longer fails startup.
These bindings preserve partial or unknown states and do not promote the technical
providers' `in_flight` registry status.

Additional partial paths expose Identity360 `devices_sessions` identifier-type
metadata from exact tenant-scoped source-identity records, with per-observation
evidence references and no raw values or hashes. The slot now also joins the
canonical analytics session rollup through the SDK user ids identity resolution
assigns to the person, and is available only when the alias, session and
source-identity reads are all complete; no separate device registry exists. Execution360
`risk_events` joins bounded canonical RiskSignals and RiskAssessment snapshots
to exact execution subject IDs admitted from tenant server lifecycle records.
Producer and snapshot history coverage, causality, and freshness remain
unknown. Social360 `propagation` returns bounded tenant-scoped FOLLOWS paths
only after endpoint consent, predicate eligibility, path timing, and evidence
checks; it includes no component measurements and does not establish contagion
or full path completeness. An exact, untruncated read whose every path is valid,
certified for propagation analysis and in source-time order is available, with
the missing component measurements kept as the slot's disclosed limitation;
conflicted order, missing edge times, truncation, an invalid path, or any
edge, endpoint or scope the graph path reader had to skip (its reason codes)
keep it degraded. Episode360 `communications` binds only communication
facts carrying the exact episode ID; the complete message spine and conversation
membership are not joined. These additions remain partial provider paths and do
not complete their respective 360 surfaces.

Social360 `risk_edges` reads current `SHARES_RISK_CONTEXT_WITH` edges inferred
from shared devices. After the Silver writer stores identity sightings with a
device id (`login_succeeded`, `signup_completed`, `sso_observed`,
`identity_verified`, `device_registered`), two people resolved from distinct
SDK users on that device are promoted as an undirected edge, provided their
sightings come from at least two independent `context.surface` values (persisted
on `silver_identity_evidence_facts.surface` since revision
`20261212_silver_identity_evidence_surface`; earlier rows carry none and do not
count). Each person
then receives an `identity` RiskSignal (source `shared_device_context`) citing
that edge's own sighting event ids; when the edge already exists, the signals
keep citing the evidence persisted on it, and their `observed_at` is the edge's
own observation time (later sightings do not advance it); they are left
unchanged when that edge or its time cannot be read. With analytics consent for both endpoints,
the slot is available as correlated context. Policy, freshness, trust,
propagation, contagion and causality stay disclosed as unestablished.

Execution360 `tool_calls` also exposes bounded historical server-owned MCP
invocation receipts (written before ADR-012 retired Aether-side invocation)
independently of `CALLED_TOOL` lifecycle edges. Receipt-backed results
require exact execution, agent, initiating principal, tool, resource, grant,
operation-time policy and timestamp validation. Canonical receipt evidence is
included in interactions and evidence; lifecycle observations remain separate.
External effects, mutations, historical replay, freshness and full producer
coverage remain unknown.

Since ADR-012 retired Aether-authored execution records, Execution360 also
claims `execution_summary`, `latency_cost`, `tool_calls` and `failures` from
observed runs in `silver_agent_execution_facts`. Only facts that carry a source
run reference and whose actor resolved through deployment binding and
delegation to the canonical agent are grouped by run. The claims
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

The 2026-10-23 provider wave adds Episode360 `timeline` resolution for exact
episode-recorded observation IDs against tenant-scoped active semantic Silver
rows, Campaign360 `signal_sources` joins from exact touchpoint references to
tenant-scoped canonical event metadata, and Memory360 `policy_state` evidence
for historical write-time allow decisions. The joins preserve evidence and
unknown or partial states. Semantic SDK rows now carry a backend-stamped
source namespace. When an EpisodeEngine caller explicitly supplies a semantic
Silver observation ID and authority marker, the engine attempts an exact
tenant, namespace, status, timestamp, and event-evidence link after persisting
the episode. The live validated-event consumer now supplies this association for
qualifying classified observations with a supported resolved subject type,
authenticated source namespace, aware occurrence time, and evidence, grouped in
tenant/subject-scoped `semantic_observation_stream` episodes. Full activity and
session coverage, historical completeness, continuity, policy, and freshness
remain unresolved; Campaign360 now joins exact gateway-admitted SDK Bronze observations
when tenant, event ID, type, and event time match the touchpoint-linked
canonical event. Exact current touchpoint classification revisions join by
tenant, touchpoint, revision ID, class, classifier version, and time. Campaign
registry source, broader source producers, event completeness, and freshness
remain unknown. Memory360 `policy_state` evaluates the subject's current consent
for each purpose its memories were written under (through the consent
authority), but only on a complete, fully policy-joined memory read whose
memories all stamped their purposes; it is then `available`, lists
`currentConsent` per purpose and names memories whose purposes lack current
consent in `memoriesWithoutCurrentConsent`. Policy beyond consent is not
evaluated, and a failed evaluation keeps it degraded. Its record
producer stamps explicitly required purposes from the verified write-time
decision, and exact reads suppress a stamped record if that decision no longer
matches. The Memory360 memory item and historical policy decision now expose
the verified write-time purpose list; legacy unstamped purposes remain unknown.
These provider
changes add no HTTP routes and do not complete any surface.

Spend imports can attest coverage. `POST /v1/spend/imports` takes an optional `coverage` list of `{campaign_id, covered_from, covered_through}` (timezone-aware, `covered_from` inclusive, `covered_through` exclusive): the importer declares the ledger holds that campaign's complete spend across every platform for the window. It is recorded in `spend_coverage_attestations` only when every record in the request landed (otherwise the response's `coverage.state` is `rejected_incomplete_import`). Campaign360 `performance` reads spend as complete only inside merged attestations, each capped at its own `attested_at` (the read pages through a campaign's attestations newest first, up to 5,000, so recently attested windows are never hidden behind older ones; a missing attestation can only leave spend incomplete); an open request window is the campaign lifetime (start date to end date or now, UTC days; the registry's `start_at`/`end_at` are read as those days). Every totaled spend row must also lie inside that window; a row past it keeps spend partial (`campaign_spend_rows_extend_beyond_attested_window`). With complete spend it reports `totalsByCurrency` and, when attributed gross revenue shares the one currency, a derived `roas` claim; ROI stays unknown. Attributed revenue requires each active credit's run completion to be no earlier than its conversion's last adjustment. The slot binds Campaign360's own `performance` section (state `available` only when the attributed outcome is measured and spend is complete, `degraded` when either is partial), so unrelated Economic360 aggregates no longer cap it; Economic360 claims carry only Economic360's own slot ids and are rejected if requested for Campaign360 `performance`.

Campaign and canonical person subjects now receive tenant-side computed commerce value (`value/economic/commerce_value_producer.py`): when a commerce activity names an order, or a ledger order, payment or refund lands for it, the producer reads the exact order references admitted to that campaign or person (the same reader Economic360 uses) and persists `measurement.gross_value`, `measurement.refunds` and `measurement.net_value` through the idempotent computed-results writer. Each order counts once, at its effective revision (revisions that agree, else the latest source revision), and each refund once by its ledger adjustment ID. It writes only complete, all-USD reads, and no total when the ledger flags a conflict, an order's effective revision is ambiguous, one refund ID carries divergent amounts, or an adjustment is not a refund (the only kind the ledger records); then any earlier totals for the subject are superseded by unavailable results, so a past amount never reads as current; concurrent recomputes for one subject each claim a recompute ticket before reading, and a pass that sees a later pass started recomputes after writing, so totals from older evidence never supersede newer ones; a data-subject erasure deletes a person's computed results, active and superseded (component `subject_computed_results`); journey economics still come only from the operator gold backfill. Economic360 keeps the three as separate measures: gross is its `gross_value` metric, refunds and net their own metrics, and only net value counts toward the subject's value total, so none of them reads as campaign spend. Value360 `value_summary` and `evidence_trace` no longer carry a build gap.
Risk360 assessments now also come from two producers: an SDK event whose device attestation failed, is emulated or carries a forged token is assessed on subject `event:<event_id>`; and when a deployment agent's own execution facts persist, the agent behavior pass (snapshot, drift, behavior-model RiskSignals) runs for that agent (gated by `AETHER_AGENT_BEHAVIOR_JOBS_ENABLED`, on in staging); an agent whose behavior yields no signals gets no assessment. When that runtime agent reference is exactly bound to a canonical Agent (every active tenant-admin binding of the reference names one canonical Agent, and that Agent has no other bound reference; a binding scan in either direction that reaches its cap fails closed), the same signals are also assessed under the canonical Agent (`intelligence/risk360/agent_crosswalk.py`). Each copy keeps the runtime signal's evidence, cites the binding as a `relationship` reference from `agent_deployment_identity_bindings`, and names its source signal. Agent 360 `risk_summary` and the agent-scoped Risk 360 slots read that assessment, and a reference bound two ways is never crosswalked. Signals360 `risk_flags` is available for a complete exact read of usable signal records.

Signals360 `evidence_trace` traces each stored behavioral-engine signal to the
analytics events it read: the engines record those event ids, and Signals360
finds each one among the exact tenant's recorded events for the same canonical
entity (a bounded read of the 1,000 most recent). It emits typed `event`
evidence refs and one claim per traced signal. The slot is available only when
the signal read is complete and every signal is traced; a signal that declares
no source events (translator signals, identity and source-shadow engines) or an
event that is not found leaves it degraded with the reason.

Signals360 `freshness` says whether each engine signal still reflects the
person's recorded events: a signal is `current` when no analytics event was
recorded for the exact entity in the tenant after it was computed, and
`behind` otherwise, with its age against the surface's 900-second threshold and
one claim per evaluated signal. Translator signals have no computation time
against the event record, so a subject with them stays degraded.
Identified people's activity now forms episodes: each canonical activity
naming a person (`profile_id`), a session and a source event joins that
person's `activity_session` episode for the session (a new session closes the
previous one; anonymous activity forms none), and the reference linker links it
to the touchpoint and current journey its event produced (every episode an event produced is linked, such as a session episode and a semantic stream from the same event). The episode records
its one `session_id`; the `(person, session)` index and the episode's own id are both derived from an unambiguous encoding of the ids, and an indexed episode is reused only when it is that person's episode for that session. Each activity is merged into the episode with one atomic update, so concurrent activity for the same session keeps every event. So Episode360 reports its participant (the person) and
session inventories as complete with an exact claim. When a journey
version compiles, the linker records a per-version link scan; Journey360
`episodes` is complete for the current version only when that scan covered
every touchpoint; a stored touchpoint list that cannot be decoded records no
scan, so completeness stays unknown.
Payment-rail webhooks (`POST /v1/integrations/webhooks/payment-rails/{provider}/{endpoint_id}`)
and provider controls are mounted in staging; see
`docs/operations/PAYMENT-RAILS-ACTIVATION.md` for the credential gate.
Episode360 `touchpoints` now resolves only explicitly recorded
`journey_touchpoint_ids` from tenant-scoped episode rows to canonical
tenant-scoped touchpoint records with evidence. An episode writer now records exact cross-domain links (`journeys/measurement/episodes/reference_linker.py`): when an episode is built from a source event, the touchpoint whose `source_event_id` is that same event is linked, and the one current journey version that records that touchpoint is linked as the episode's `journey_id` (zero or several candidates link nothing). The link is attempted from both sides, at episode write and at journey compilation, through a tenant-scoped source-event index; no subject, time, label or attribution join is used. Legacy references, complete
link inventory, policy, freshness, and attribution links remain unknown.
Journey360 `episodes` also joins only tenant-scoped EpisodeRecords that
explicitly persist the exact `journey_id`, with record/source evidence. Legacy
or unlinked records, association completeness, store freshness, policy, and
historical replay remain unknown; a missing link does not establish absence.
Journey360 `dropoffs` is fed by the client's own lifecycle events: the Silver
`JourneyLifecycleProjector` writes `journey_started` .. `journey_checkpoint`
to `silver_journey_step_facts` and the adapter turns each row into a web2
canonical activity of the same type, so the compiler sees the step. After a
version compiles, each explicit `journey_abandoned` step on it is recorded as
that version's dropoff fact (`EpisodeJourneyAuthorityWriter.record_journey_dropoff`,
which re-reads the current version and step; at most 100 per version). The
cause, permanence and absence of later activity are not inferred.
Risk360 `anomaly_events` remains partial: an exact Gold alert with matching
RiskSignal evidence can resolve one explicitly referenced Bronze SDK record,
but generic signals and assessment dimensions are not typed anomaly events or
automatic detector output. Memory360 `memories` and `cards` read the explicit
records a tenant writes through `POST /v1/semantic/memory/records` and
`POST /v1/semantic/memory/cards`. A write that names a `purpose`
(`analytics`, `personalization` or `agent`) asks the consent authority whether
the subject currently consents to it; AETHER records and persists its
`generate_feature` decision (`resource_type` `semantic_memory`,
`semantic_context_card` or `semantic_embedding`) and the write cites it. A
denied decision refuses the write (403) and an unreachable authority fails
closed (503); a memory cannot cite a caller-supplied decision, while a card or
embedding names exactly one of `purpose` or an existing `policy_decision_ref`.
Memory360 `embeddings_meta` is available when every reported metadata row on an
untruncated page joins its cards and write-time consent decision; vector
existence, provider inventory and freshness stay disclosed limitations, and an
incomplete read stays degraded. These gaps need tenant-scoped source records with evidence and policy/freshness
semantics before providers can connect them.

WO-08 slot work (seeded public-route proofs in `tests/unit/experience360/`):
Memory360 `decay` returns each active observation's recency weight recomputed
with the Gold reducer's own decay function, only when the Gold row's reducer
version and half-life match the running reducer; `conflicts` returns the
reducer's material stance split as conflict objects naming the observations on
each side (no split reads empty); `source_links` joins each observation's
source event to its unique same-tenant Bronze row by event id, type and time.
Execution360 `failures` lists `agent_execution_failed` / `agent_execution_aborted`
events by the same rule as the `source_reported_run_failure` claim, so the
inventory never contradicts the claim. Agent360 reads a canonical Agent's
capability profile (observed MCP installations and reach) under the runtime
reference its one active tenant-admin deployment binding maps to it, since
installations are observed under the reference the deployment reports; several
active bindings leave the profile unknown rather than picking one. Profile360's identity state section
evaluates each identity and canonical entity record's own timestamp against
the contract freshness policy (24 hours); a stale or untimestamped record keeps
the section degraded, and historical reads are not evaluated. Location360's
related slots (`activity_density`, `journeys`, `campaigns`, `profiles`, `value`,
`risk`) render in their own sections citing only their own authorities, so the
shared location state section, and with it `place_summary`, `geo_hierarchy`
and `evidence_trace`, is no longer rejected for citing authorities a slot does
not declare. An exact, complete join reads available and still carries its limit
reason as a disclosed limitation; only truncated, incomplete or invalid reads
stay degraded. Location360 `risk` joins signals and assessments: a part whose
read failed (authority error, invalid or out-of-scope records) or was
truncated keeps the join degraded under that part's own reason, even when the
other part matched; only a successful read that found nothing citing the
observation counts as clean. This applies to Location360's related slots (each emitting a
`geographic.related.<slot>` claim routed to that slot), Support360
`participants` and `conversation_history`, Commerce360 product `risk` and
Account360 `risk` on a directly evidenced account assessment or any member's
evidenced Risk360 assessment (a member whose risk read failed keeps it
degraded; a member Risk360 holds no assessment for is a disclosed
`account_member_risk_not_assessed` gap). Location360 `campaigns`
skips organic touchpoints, whose `campaign_id` is unset until a canonical
campaign resolves; a blank or malformed campaign id still reads invalid.
Location360 `journeys` reads the entity's own current journey versions and
those of the SDK user ids identity resolution currently resolves to that exact
entity (journeys compile per SDK user id); a partial alias read keeps the join
degraded (`journey_profile_alias_read_partial`). The journey compiler now
records each version's ordered, unique source event ids (`event_ids`).
Location360 `value` joins economic facts citing the exact source observation
and canonical purchases (`canonical_conversions`) whose own source event is
that observation, read under the entity and the SDK user ids currently
resolved to it (conversions carry the SDK user id); a purchase made elsewhere
is not value recorded at the place. A partial alias read
(`canonical_conversion_alias_read_partial`), a failed purchase read or a row
outside the profile it was read under keeps the slot degraded or unknown. The
slot cites the conversion id, never the amount, which stays with Economic360.
A recorded network-egress place on a datacenter network (datacenter
likelihood above zero) becomes the person's inferred `geographic` RiskSignal
and RiskAssessment citing the exact SDK event, so Location360 `risk` joins it;
residential networks produce nothing, and neither does an event an agent sent
for the person (its datacenter is the agent's infrastructure). The signal id includes that event, so a
second place on the same network class never replaces the first place's signal. A registered
agent's own network place is instead compared with its deployment's declared
territory (`authorized_execution_countries`, carried on the server-validated
deployment marker): inside it, or with no territory declared, nothing is
recorded; outside it, the agent (never its principal) gets an inferred
`geographic` RiskSignal (`geo.agent_execution_territory`, `score: null`)
citing the event and the deployment. An SDK deployment claim alone is never
judged. The event's time is likewise compared with the deployment's
`authorized_operating_window`, read in the window's own zone: outside it the
agent gets an inferred `agentic` RiskSignal (`agent.operating_window`). Both
agent signals are recorded under the canonical Agent entity the deployment is
bound to (one active binding in its source namespace), which is where
Agent360 reads risk; an unbound deployment's are recorded under its source
reference, and a reference bound two ways records nothing rather than guess. When
the tenant enables the `agent_execution` location source, the agent's network
place is also stored as an `agent_execution_region` location fact keyed by the
canonical Agent its deployment is bound to (the same resolution as the risk
signals, so one reference in two namespaces is two agents), admitted on the deployment registration rather than any person's
consent.

Execution360's evidence section now reads unique same-tenant Bronze records
for admitted external Silver telemetry event IDs. It rechecks event type and
time against the stored observation envelope and returns sanitized ingress
provenance with the Bronze evidence reference. Source identity, external
execution receipts, complete coverage, historical replay, and freshness remain
unknown. Support360's case journey slot can also join an EpisodeRecord that
both names the exact journey and cites the verified case journey-link event;
shared journey ID alone is insufficient. This is a partial current-store read
with no live producer of that episode relation and no population guarantee.
Neither addition creates an HTTP route or completes a 360 surface.

Signals360 `quality` now exposes a separate exact tenant/site installation
status when an accepted SDK event carries the authenticated server-stamped site
namespace. `source_inventory` also joins the exact current tenant site registry
record as a source fact, without claiming historical site status or fleet
coverage. It preserves installation evidence while leaving event-time and
fleet health, mobile installation linkage, and freshness unknown.
Signals360 reads an exact SDK event written by either intake path: the V1
`provider_record_id` row, or the `/v1/batch` V2 typed row addressed by its
exact SDK `event_id` (a row whose own record id conflicts is rejected). Before
this, events accepted through the V2 path were never found. Staging now turns
on `AETHER_OBSERVATION_ENVELOPE_ENABLED` and
`AETHER_UNIVERSAL_INGRESS_GATEWAY_ENABLED`, so accepted SDK events carry a
gateway-stamped Envelope-B. A fully verified normalization lineage is
`available`; `quality` is `available` only when the gateway validation and the
authenticated site's install signal are both joined, and `degraded` with the
gateway dimension alone. Semantic correctness, producer coverage, source
reliability and freshness stay disclosed as unknown.
A follow-up slice adds partial Signals360 `classification` evidence for exact
gateway-accepted SDK event types and registry families; source attribution,
semantic classification, policy, and freshness remain unknown. Workflow360 now
resolves execution initiator and approval decider identities only through
unique active tenant USER_ID aliases, and joins exact x402 approval records
referenced by admitted run-linked AgentExecutions. AgentExecution stores the
workflow run and invocation references only when a unique tenant-scoped AI
invocation has `action_id` equal to the stable execution ID; the provider checks
the exact tenant, run, action, and agent links before admitting a step.
Tenant agents now get run-linked AgentExecutions from a canonical writer
(`actions/agent/run_linked_execution_writer.py`, fed by the Silver dispatcher
and the AI-invocation projector): lifecycle events with explicit `runId` and
`workflowRunId`, an agent from exactly one active explicit identity binding,
invocations whose `action_id` equals the execution id, a trigger only when it
resolves to exactly one tenant event, and a workflow definition only for the
revision in force at start; conflicting rows are never overwritten, and a status or invocation-link update keeps the approval, policy and reasoning evidence the execution already carries; a start that arrives after a failure keeps the reported failure reason and its source event. Each update is a conditional write that a concurrent writer's newer row makes fail, and the writer then re-reads, so concurrent lifecycle and invocation-link updates never overwrite an accepted terminal status or its failure evidence. A tool call
inside such an execution writes one CALLED_TOOL edge through the graph mutation
gateway. When the start event names the `action` and `resource` the run
requests (and an optional string `amount`), the writer evaluates AETHER's own
delegation engine for that canonical Agent before the row is first written and
records the decision in `policy_log.delegation_check` (allowed, matched grant
and scope, reason, `evaluated_at`) with the request in `input_snapshot`; later
lifecycle events keep that decision and never re-evaluate it, and an engine
failure leaves it unrecorded rather than a deny. Before this, nothing wrote
`policy_log.delegation_check`, so Execution360 `authority_check` and the
Workflow360 approval rejoin had no decision to read. A denied decision is
observed risk on that one execution: the writer emits an `agentic` RiskSignal
(`signal_from_delegation_denial`, claim state `observed`, `score` null) on
subject `execution:<id>` and persists its assessment
(`assess_execution_delegation_denial`), which Workflow360 `risk` joins through
the run's linked executions; it records that the request was outside the
delegation, not that the action ran or that the agent acted maliciously.
The same observation is assessed on the canonical Agent (subject
`agent:<id>`) for Agent360 `risk_summary`, and Agent360 `policy_boundary` is
available on a complete exact read whose decision references all resolve.
Approvals are observation only (ADR-012): Aether never approves anything, and
an execution's outcome is never read as an approval. A tenant's server reports
a person's decision as an `approval_resolved` event with `properties.runId`
(the exact execution), `approvalId`, `decisionId`, `decision`
(`approve`/`reject`/`escalate`/`revoke`), `decidedBy` (the tenant's SDK user id)
and `decidedAt`. The Silver worker records it as an observed decision
(`observed_approval_decisions`, basis `source_reported_approval_decision`) and
links it to that execution only when the execution exists for the tenant and
carries no other approval; a decision id reused for another execution is
rejected. The decision id is reserved for one execution and approval with a
conditional store write before any execution is linked, so concurrent reports
reusing it cannot both link (a store without conditional writes links nothing). Workflow360 `approvals` reads those decisions alongside x402
commerce decisions and is `available` when every run-linked execution was read,
every referenced decision was observed and every decider resolved to one
canonical person (a source-reported decider resolves through its SDK user id;
an x402 decision also needs its recorded `commerce:approve` permission check).
Each record carries `evidenceBasis`; a source-reported decision shows
`approverPermissionCheck.state = not_applicable_source_reported`, and
workflow-wide approval authority stays `unknown`. Execution360 `approval_chain`
joins the same observed decision to the exact run that names it (an observed
`source_reported_approval_decision` claim with no x402 request and
`authorizedExecutionDecision = false`); a decision whose tenant, run, approval,
basis, action or timestamp disagrees with the run's reference is `degraded` and
not claimed. Workflow360 `workflow_summary`, `triggers`, `actors`, `agent_steps` and
`actions` are available on complete exact reads. Workflow
definition-to-run linkage, complete actor and step coverage, workflow-wide
approval authority, policy, and freshness remain unknown. Workflow360 `triggers` exposes allowlisted
event metadata only for exact tenant analytics events referenced by admitted
run-linked AgentExecutions; event rows returned with an unavailable or unread
source state are suppressed. The stored reference does not prove event
causality or complete trigger coverage. Episode360 `agent_handoffs` is available when an agent episode and a run-linked
AgentExecution share one exact event: the execution's verified
`triggered_by_event_id` is the source event of one of the episode's recorded
semantic observations (`journeys/measurement/episodes/handoff_linker.py`, tried
from both sides, when the execution is recorded and when the agent episode is
written). The authority writer re-checks the agent, that event, and the
delegation grant valid at the execution start, and stores the matched
observation id on the handoff record. Event labels and agent metadata are
never used; complete handoff inventory and current authorization remain
unknown. The frame route preserves these slot limitations and adds
no new endpoint.

The next provider slice adds three partial required-slot paths without new
routes or surface completion. Communications360 `policy_state` evaluates the
canonical current-consent authority only for exact tenant, recipient-entity,
and purpose pairs supported by communication identity and evidence; historical
write-time outcomes remain separate, while non-consent policy, durable current
decision evidence, complete recipient coverage, and freshness remain unknown.
Each decided pair (allowed with the authority's receipt, or denied) is claimed
for the slot. The recipient binding and consent lineage the comms webhook
resolves reach Silver because its payload carries a server-only
`connector_ingress` marker into the projector envelope.
Communications360 `risk_flags` also requires an exact canonical Agent identity
and a current analytics-consent receipt before reading that Agent's RiskSignals;
missing, ambiguous, malformed, receipt-less, or denied decisions block the
read, and consent-authority errors degrade the slot. Message-edge transfer,
complete coverage, composite Risk360 output, and freshness remain unknown.
Risk360 `propagation_paths` exposes bounded current FOLLOWS graph paths only
after analytics consent, endpoint, tenant, relationship-evidence, and observed-
time checks; the evidence records path context and does not establish risk
propagation or social contagion. `social_contagion` remains unknown because a
causal detector/evidence authority is not connected. Value360 `reconciliation`
keeps subject economic records and exact order-linked commerce facts separate,
and resolves settlement-to-payment references only through an explicit
provider payment ID and the same commerce order. Cross-source economic matching,
non-USD commerce normalization, reconciled totals, amount equality, and
settlement finality remain unavailable.

Profile360 `syndicates` verifies bounded exact tenant/entity membership
candidates against tenant-owned populations explicitly opted in to Syndicates,
then checks the exact current `MEMBER_OF` graph-ledger aggregate. Positive
claims cite the live edge-add mutation ID. When every candidate verifies and
the scan is not capped, the slot is available with roster completeness and
freshness disclosed as unknown; a capped scan or an unrecognized membership
state keeps it degraded. Historical or bounded reads return unknown.
Commerce360
`availability_price` exposes lifecycle and provenance for exact product/offer
catalog revisions. Provider product syncs carry each variant's price, currency,
`available` flag and stock onto its offer revision; when every live offer
reports price, currency and `availableForSale` the slot is available, with
per-offer terms and an `offer_terms` claim each. Replaying a revision stored
before these terms existed fills only the terms it never carried; its other
fields never change. It is the provider snapshot at
the revision's `observedAt`, not live inventory. Location360 `timezone` reads only explicit source
assertions recorded for the exact canonical location fact. When the server's
IP lookup that located a network-egress place also names that place's IANA
zone (`server_context.time_zone`, from MaxMind `location.time_zone`), the zone
is asserted for the place (provider `network_geo.<provider>`), effective from
the event time and citing the event. A repeat of a zone that source already
asserts openly for the place is not recorded again, so continued activity
never fills the place's bounded (100) assertion read. The device's own zone
(`context.timezone`) is never asserted for the place, because behind a VPN or
proxy the device and the egress place are in different zones. Configured or
inferred zones, coordinates and place labels are never used to derive one,
and a missing or invalid zone records nothing.

The current 2026-10-23 provider wave adds partial Identity360
`identifier_inventory`, `namespace_map`, and `aliases` rows with record-level
evidence. `namespace_map` resolves only the exact recorded `source_system_id`
against the loaded provider runtime registry, returning allowlisted metadata;
registry freshness remains unknown. Identity360 `wallets` is available on a
complete exact read of the person's `entity_wallets` links (current control and
ownership stay unknown). Social360's `syndicates` slot now binds
explicitly opted-in membership to an exact tenant entity and current
`MEMBER_OF` graph mutation ledger edge; roster completeness, historical
membership, and freshness remain unknown. Verified, uncapped membership is
available with those limits disclosed; a capped scan or a membership-read
reason keeps it degraded. Value360's `attribution_credits` slot now rejoins each credit's
conversion and touchpoint IDs to tenant-scoped canonical records and checks
campaign consistency. Historical attribution remains unavailable, touchpoint
lookups are capped, and the underlying credit query remains unbounded.

Agent360 and Execution360 actor metadata now includes typed actor and
represented-subject IDs, authority edge IDs, independent driver scores,
confidence, and explanation. Agent-driven attribution requires an exact
canonical server execution actor claim; authenticated initiators and
source-reported actor telemetry alone do not establish the action driver.
Agent360 also exposes a typed two-edge delegation observation only for one
complete, continuous path with exact records and canonical party evidence.
It does not infer transitive authority or an effective authorization decision.
The Agent360 capability profile also exposes exact recorded invoke action and
resource scopes with delegation evidence on a complete grant read. Ambiguous
dual-target grants are rejected. It also exposes bounded persisted
`capability.invoke` evaluations linked to exact tenant, Agent, capability, grant,
result, and evaluation time. These records describe prior policy evaluations,
not current authorization or actual tool invocations. Aether no longer invokes
MCP tools or reads MCP resources for an agent (ADR-012); MCP completion receipts
written by the former invocation endpoints stay readable as history.
Agent360 capabilities and Workflow360 actions admit those receipts only with
exact tenant, agent, execution, tool, grant, policy and workflow scope and valid
invocation timing. Failed initialization cannot become a tool invocation claim;
observations and executor callbacks cannot produce these receipts. Historical
resource-read receipts were bound to the configured `resource_uris` allowlist,
exact observed resource identity, a distinct active `read_resource` grant, and
MCP `resources/list` followed by `resources/read`. Registration still persists
that allowlist as part of the agent declaration; updates advance the agent
policy version. Only attempted reads with exact requested-URI contents report
successful resource-read evidence. Ambiguous receipts fail closed. Resource mutations,
standing authorization, independent external effects and complete producer
coverage remain unknown. Neither surface nor
the full 19-surface contract is complete.
The `resources` registry reference is bound for this exact observed read path,
not for general resource operations. Resource inventory pagination is bounded;
repeated cursors, duplicate matching URIs and malformed or overflowing listings
fail closed before the read.
Valid resource-read grants remain separate from invoke-grant coverage.

Journey360 and Risk360 can also include an associated agent execution's
recorded delegation decision when its tenant, grant reference, status and decision time
match the execution record. The former execute endpoint recorded the request
tenant it gave the delegation engine; records without it stay unknown.
Associated lifecycle requests must not predate the Journey intent's occurrence
or the Risk decision's observation and effective time, or their recording time.
Agent360 and Execution360 likewise suppress recorded decision claims without
matching tenant scope.
The decision describes that request-time check;
current authorization, worker dispatch and external effects remain unverified.
Separately authorized Journey360 dispatch evidence requires the associated intent
to have occurred and been recorded by dispatch time. This recorded lifecycle
state does not establish an external effect or complete dispatch coverage.
Risk360 can separately read associated dispatch lifecycle records after an
actions-domain policy decision. The join requires an exact entity recommendation
and an approved intervention observed, recorded, and effective by dispatch time.
It also requires the persisted tenant action-dispatch policy decision to be
allowed for this exact dispatch, tenant, authenticated principal, selected
action, target, elevation/approval context, and association record, with policy
evaluation no later than the recorded dispatch attempt (or creation for older
records without an attempt timestamp). Future or reversed dispatch times fail closed.
The Risk decision must also be recorded, observed, and effective by the
authorization evaluation time.
Current-decision validation rejects out-of-scope or future-observed or recorded
history, and invalid decisions cannot yield a complete empty dispatch read.
The persisted dispatch check records the tenant dispatch permission and approved
decision gate; it does not establish event-time authority, connector execution,
or an external effect.

The latest provider slice adds Agent360 `risk_summary`, Execution360
`risk_events`, and Value360 `ltv` evidence without adding routes. Agent360 no
longer reads raw `obs_agent_risk_signals`; its canonical Risk360 reader checks
exact canonical Agent scope, current analytics consent with a receipt, and
Risk360 claim/evidence scope and exposes the exact canonical Agent identity
join only for admitted risk output. A slot-authorized Social360 read may add
consent-gated, evidence-linked risk-context correlations involving that Agent;
it does not establish contagion or causality. The
product frame's separate Risk360 binding is
subject to the normal slot gate. The frame runtime passes a request-scoped
authorization envelope to Agent360 only when `risk_summary` was requested and
allowed, bound to Risk360, and the projection declares `risk360.read`. The
envelope binds the exact tenant, subject, slot, consumer, target, capability,
and evaluated policy decision. An independent actor-granted `risk360.read`
authority is not yet represented. Agent-specific freshness, historical replay,
and contagion remain unknown. Agent360's shared `state` section no longer lets an incomplete sibling read cap `risk_summary` (an agent with no observed capability installations has an unknown capability profile, which makes the section `partial`). When the section is `partial` and both the actor identity read and Agent360's own canonical Risk360 read are complete, in scope and tenant-exact, the section claims `risk_summary` as `available` through `slotStates`; in every other case it makes no slot claim and the section state decides the slot as before. Risk360's `evidence` section carries `tenantId` like its other sections, so that nested read can pass Agent360's exact-scope check.
Execution360's `risk_events` now also reads bounded RiskAssessment snapshots
through exact tenant/execution subject lookups alongside canonical RiskSignals.
History and producer coverage, freshness, and causality remain unknown.
Value360's `ltv`
slot reports only evidenced confirmed/adjusted canonical conversion net-value
observations by native currency and occurred-at scope. The scalar LTV amount
stays null because lifetime completeness, outcome attribution, and freshness
are unproved; missing net values degrade coverage and absent rows do not mean
zero. A complete exact read with every net value known is available (lifetime
completeness stays disclosed). Paid commerce orders become canonical
`purchase` conversions for the one canonical person whose activity names the
order (`commerce_conversion_producer`, no new routes); the Silver conversion
projector keys an SDK purchase event by its `commerceOrderRef` when present so
the client report and the ledger conversion are one canonical row; payment
events keep their payment identity, so two payments for one order stay two
conversions, and the merge moves `profile_id` to the winning source. A
ledger `amount_conflict` (a completed payment whose amount or currency differs
from the order) never confirms a purchase, refunds count once per
`(provider, adjustmentId)`, and concurrent passes for one person claim a
recompute ticket so a pass that read pre-refund evidence and wrote last is
followed by a fresh pass. When the ledger stops confirming an order it
confirmed earlier, the producer marks its own row `unconfirmed`, deactivates
its attribution runs, and marks the outcome-truth rows it wrote `superseded`;
reconfirmation restores eligibility through the winning-source merge. A
privacy tombstone is terminal in that merge: however often a winning record is
replayed, the row keeps `conversion_status = 'privacy_tombstoned'`, stays
attribution-ineligible and keeps its erased identity fields empty. A
campaign-scoped purchase outcome is kept only while the order names exactly one
canonical campaign; each pass supersedes the conversion's rows for every other
campaign the order names, so an order that becomes ambiguous leaves no stale
campaign outcome.
Attribution and the campaign conversion join read a canonical profile's
touchpoints under its canonical id and under every SDK user id verified to
resolve to that entity alone (`TouchpointRepository.list_by_canonical_profile`,
`canonical_profiles_for_campaign`); an unavailable, truncated, or ambiguous
crosswalk is never widened.

Value360 `web2_value` and `web3_value` now classify exact order-linked completed
payment facts without computing totals. Web2 requires an explicit supported
card, ACH, wire, SEPA, or bank-transfer rail. Web3 requires an explicit crypto
flow or on-chain rail, complete native amount/asset/chain evidence, and an
exact transaction-hash EvidenceRef. Stripe PaymentIntent methods remain
unclassified when the source method list is ambiguous; Stripe crypto-onramp
joins require an exact order reference plus valid source amount and currency.
Wallet identity, non-USD normalization, coverage, policy, and freshness remain
unknown.

The same 2026-10-23 projection wave binds Social360 `influence_paths` to a
bounded `influence` section. It joins tenant-scoped directed FOLLOWS paths to
persisted per-hop RelationshipFidelity measurements only when all vector
evidence IDs match the exact graph edge's relationship-fact evidence; path
completeness, freshness, actual influence, trust, and causal contagion remain
unknown. Since 2026-12-10 the measurements have a producer: `POST
/v1/social360/records` measures each promoted FOLLOWS edge on its own follow
evidence; an existing edge is measured only when its one live edge carries a
single evidence ref and an observation time, using that stored time (and this
record's platform only when the stored ref is this record), and is skipped
otherwise, since per-observation times are not stored on the edge, through the relationship-fidelity coordinator (30-day
window; persisted when `AETHER_RELATIONSHIP_FIDELITY_MODE` is not `off`, which
staging sets to `shadow`), and a complete read whose every hop is measured is
`available`, with completeness and freshness disclosed. Workflow360 `triggers` resolves allowlisted event metadata only for
exact tenant events referenced by run-linked AgentExecutions. That stored
reference does not prove event causation or complete trigger coverage. The
changes add no HTTP routes and leave both projections partial. Execution360
also accepts `workflow_run` subjects for exact tenant-scoped AgentExecution
references whose stored invocation IDs match AI facts with the same run,
action, and agent. It does not prove workflow-wide step coverage or completion,
and source telemetry remains unlinked without a canonical run crosswalk.

The latest provider slice adds four partial joins and no HTTP routes.
Signals360 `campaign_links` exposes an event/observation link only after an
exact tenant/source-event campaign touchpoint resolves to a canonical campaign
for the same tenant. Episode360 `conversion_events` follows exact outcome IDs
stored on tenant episode records and admits only registered conversion
definitions with canonical evidence; when every referenced outcome resolves
with lineage the section is available. Paid commerce orders now reach the session episode that placed them (`journeys/measurement/episodes/conversion_linker.py`): the SDK order event carries its `sessionId` through `silver_revenue_facts.session_id` onto canonical activity, so the buyer's session episode records it; the commerce conversion producer then writes the same observed purchase as an episode-scoped outcome (`conversion:<id>:episode:<episode_id>`, registered `purchase_conversion`) only for the episodes the source-event index holds for the order's own source events (every episode an event produced), and records it on the episode with one atomic update, so a concurrent session write keeps both the outcome link and that write's evidence. Active attribution credits for that conversion are linked as `episode_attribution_link` records from both sides (when the outcome is written and when an attribution run completes), and the authority writer re-validates every hop. Episode360 `conversion_events` and `attribution_links` are then available for that episode; provider-only orders with no SDK session link nothing. The buyer's journey records the same purchase: the journey is compiled under the SDK user id while the conversion belongs to the canonical person, so the compiler adds a canonical-person conversion only when the SDK user resolves to exactly that person and the conversion's evidence names one of this journey's own canonical activity rows (`journey_compiler._with_canonical_person_conversions`). The commerce conversion producer rebuilds those SDK-user journeys before queueing attribution, the attribution engine finds the journey by exact `conversion_ids` containment on current versions when the person has no journey of its own (one match only), and every new current version that records conversions re-queues attribution against itself (`attribution_jobs.queue_journey_reattribution`, trigger `journey_version_changed`), so Journey360 `conversions` and `attribution` read the active run for the current version. Episode360 risk signals are available
for a complete read (not truncated, no invalid or cross-tenant records) and
degraded otherwise. Workflow360 `outcomes` follows exact
outcome IDs from tenant/run AI invocation facts through the canonical outcome
store and describes reference association without claiming workflow causality.
When every referenced outcome resolves exactly (a complete read with no invalid
rows), the section is available; otherwise it stays degraded. It cites the
outcome store under its registered `outcome_facts` authority (it cited an
unregistered `outcome_truth`, so the frame runtime rejected every joined
outcome). Workflow360 `evidence_trace` is available when the run's AI
invocation facts and its canonical AgentExecutions are both present and each
was read completely by exact `workflow_run_id` (no rejected cross-tenant or
cross-run rows); workflow event lineage stays disclosed as unknown. Otherwise
it stays degraded. Workflow360 `failures` is available under the same two
complete exact-run reads: it lists the failed AI invocations and failed or
timed-out canonical AgentExecutions (possibly none) with a
`workflow_run_observed_failures` claim, cites `ai_execution_facts` and
`agent_executions`, and discloses failures in external workflow engines as
unknown; with either read incomplete it stays degraded.
Identity360 `namespace_map` resolves the exact recorded `source_system_id`
to allowlisted provider runtime metadata, and SDK-origin identities through
their own namespace: `site:<id>` only against the tenant's SDK site registry
row and `tenant:<id>` only for the same tenant. A fully resolved map is
available (registry freshness stays reported, never capping).
Identity360 `policy_redactions` uses the frame runtime's own per-slot policy
decision and is available only for an evaluated, timed `allowed` decision.
Incomplete source coverage and historical behavior stay unknown.

### Support case lifecycle evidence ingress

`POST /v1/support/cases/ingest` accepts one allow-listed lifecycle event under
the authenticated tenant and requires `write` permission. The caller must name
an exact tenant-owned, verified provider connection. The request includes the
connection ID, source case ID, source event ID, event type, and timezone-aware
occurrence time; arbitrary payload, title, description, and message-body fields
are rejected. `support_case_created` must establish a case before later events.
The response reports the accepted lifecycle state as an observed source claim;
it does not assert that the support system's account, customer, or resolution
semantics have been independently verified. Missing verified connection is
403; missing case or invalid lifecycle transition is 409. Support360 reads the
resulting tenant-scoped case and event evidence as a partial provider path.
For canonical support-case subjects, Support360 exposes `resolutionState` as
observed only when the applied resolved/closed event's occurrence time matches
the authoritative case timestamp and both exact provider-event and connection
evidence are present. The slot remains degraded because business outcome facts,
complete case history, and a source freshness timestamp are unavailable.
For canonical cases, Support360 also reads communication metadata only through
the exact tenant, provider connection, and source case key on the canonical
case. It suppresses message bodies and unresolved participant IDs, preserves
case/connection/lifecycle/fact evidence, and reports current-store read
completeness separately from unknown source-history completeness and freshness.
The `risk` frame slot now routes to Risk360 after slot policy. Risk360 proves
the exact tenant-owned case before reading case-keyed RiskAssessment and
RiskSignal records and preserves both risk and case evidence. Missing, expired,
or ambiguous case identity suppresses the risk reads. Risk history, signal
coverage, freshness, business outcome, and case contagion remain unknown.
Callback, SLA timer, journey-link, and agent-assignment records have bounded
case-scoped joins; their upstream authorship, history completeness, and
freshness remain unknown.

The nine Support-owned required frame slots select distinct `support_<slot_id>`
sections before reads. A permitted resolution slot does not fetch denied sibling
authorities. Lifecycle scope must match the tenant, case, and connection;
case-linked communications must additionally match the provider identity.
Risk remains independently policy-gated through Risk360.

`POST /v1/support/cases/subjects/ingest` requires tenant `write` permission and
an authenticated principal. Its `connection_id` and typed `binding` name an
existing canonical case, matching source case, provider account and source
subject, explicit `ticket` or `conversation` kind, source event, and aware
occurrence time. The connection must be verified and the account selected.
The response returns a generated canonical `subject_id`; exact immutable replay
returns the original mapping, while conflicts return 409. All nine Support-owned
frame slots now route these subjects through the validated persisted case join.
Mapped conversations expose case context, not conversation-exclusive messages.
The separately policy-gated Risk slot also accepts these persisted ticket and
conversation subjects. Risk360 rechecks the exact mapping, current verified
connection, selected account and canonical case before reading case-keyed risk.
Claims remain bound to the requested subject. Invalid mappings suppress all
Risk reads and join evidence; incomplete signal reads expose no partial signal
evidence. Historical mapped reads, freshness, source-history completeness and
business outcomes remain unverified.

The caller must send one of `support_case_created`, `support_case_updated`,
`support_case_escalated`, `support_case_resolved`, `support_case_reopened`, or
`support_case_closed`. The source case and event identifiers remain scoped to
the verified connection; they are not canonical customer or account identity.

`POST /v1/support/cases/callbacks/ingest` records one typed callback schedule
or lifecycle event for an exact canonical support case. It requires tenant
`write` permission, a verified provider connection bound to the case, a
connection-scoped callback ID, an idempotent source event ID, and timezone-aware
timestamps. The lifecycle is limited to scheduled, rescheduled, attempted,
completed, failed, and cancelled; stale events are retained without regressing
current state. The endpoint does not verify a provider signature or establish
writer actor identity. Support360 reads bounded case callback/event evidence;
source-history completeness and freshness remain unknown.

`POST /v1/support/cases/{case_id}/sla/contracts` lets a tenant ADMIN register
one immutable source SLA policy revision and target duration for a canonical
case on a verified provider connection. Support360 binds it to a source timer
only when the tenant, case, connection, provider, source SLA and policy IDs,
policy version, timer kind, and target duration agree. The response and frame
carry the contract ID and evidence. New contracts select `active_elapsed_v1`;
legacy contracts without a method version remain source-reported-only. An explicit
`support_sla_timer_stopped` event completes a reproducible start/pause/resume/stop
sequence. Support360 compares active elapsed time with the registered target,
excluding pauses and retaining all sequence event IDs. Incomplete reads, mixed
policy revisions, ambiguous ordering, target conflicts, and future timestamps
suppress measurement. Reported met/breached/cancelled events are not measured
results. Registration and this local calculation do not establish upstream
authenticity, historical applicability, complete source history, or freshness.


---

### Exploration Fabric — Sessions & Operations (v8.12.0)

The Exploration Fabric (`/v1/explore`) is the context-preserving
query/filter/presentation workbench over every analytical surface. Its
validate/query/facets/views/links endpoints and the per-surface adapter model
are documented in `docs/reference/source-of-truth/EXPLORATION_FABRIC.md`; this section
covers the **sessions + operations and immutable result snapshots** surface,
added over the S1 projection
engine. An `ExplorationSession` persists one tenant-scoped exploration —
surface, seed `ExplorationContextV1`, op history, and current context — and
every submitted filter stays accounted for (no silent drops). Flag-gated inside
every handler via `AETHER_EXPLORATION_ENABLED` (default OFF): when the flag is
off the surface answers 404, indistinguishable from an unmounted route.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/explore/sessions` | Create a session from a seed `ExplorationContextV1` (optional client-supplied `session_id`); returns the persisted `ExplorationSession` |
| GET | `/v1/explore/sessions` | List the tenant's sessions (`limit` ≤ 500, `offset` pagination) |
| GET | `/v1/explore/sessions/{session_id}` | Load one session (404 when absent) |
| DELETE | `/v1/explore/sessions/{session_id}` | Delete one session (404 when absent) |
| POST | `/v1/explore/sessions/{session_id}/operations` | Apply one operation to the session; returns `{result, session}` — `result` carries the post-op context, op status (`applied` \| `rejected` \| `degraded`), and, for projection surfaces, the S1 engine composition summary |
| GET | `/v1/explore/snapshots` | List tenant-owned immutable exploration result snapshots (metadata only; `limit` ≤ 500, `offset` pagination) |
| POST | `/v1/explore/snapshots` | Execute the canonical exploration query for a context and capture its result, digest, truth, completeness, applicability, and freshness watermark; requires `write` |
| GET | `/v1/explore/snapshots/{snapshot_id}` | Retrieve one captured result; tenant mismatch and missing ids fail closed |
| POST | `/v1/explore/snapshots/{snapshot_id}/compare` | Re-run the saved context against current graph/surface data and return deterministic graph node/edge changes (or an opaque digest change for non-graph data) |

Snapshot ids are immutable within a tenant; concurrent reuse is rejected
instead of replacing historical evidence. The graph preview returned by the
Data Exchange import adapter carries source-file checksums, mapping version,
per-file row/mapping/error counts, and a fail-closed `rights_context` marked
`not_evaluated`/`activation_allowed: false`; previewing never authorizes a
commit or activation.

**Operation vocabulary:** `OPEN` \| `PIVOT` \| `EXPAND` \| `COLLAPSE` \|
`FILTER_ADD` \| `FILTER_REMOVE` \| `LENS_ADD` \| `TIME_TRAVEL` \| `DRILL_DOWN`
\| `RESET` \| `SAVE` \| `LOAD`. Operations are PURE context transforms over the
session's `current_context` (which may carry a lens set / engine temporal
mode); `SAVE`/`LOAD` are session-repository operations handled by the service
layer.

**Permissions:** `write` for create/delete/apply-operation, `read` for
list/load — both behind the feature flag. All session ids are
tenant-qualified: a caller can only reach its own tenant's sessions.

---

### Population Intelligence Service (v8.5.0)

Macro-to-micro group intelligence. Supports segments, cohorts, clusters, communities, batches, archetypes, anomaly groups, lookalike groups, risk groups, and lifecycle groups.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/population/summary` | Population overview: total groups, type distribution, top groups |
| GET | `/v1/population/groups` | List all groups with optional `population_type` filter |
| GET | `/v1/population/trends` | Group creation over time |
| POST | `/v1/population/groups` | Create a new group (segment, cohort, cluster, community, etc.) |
| GET | `/v1/population/groups/{id}` | Group details with member count |
| GET | `/v1/population/groups/{id}/members` | Paginated members with `min_confidence` filter (404 for a group outside the caller's tenant) |
| POST | `/v1/population/groups/{id}/members` | Add members with basis, confidence, reason, source_tag |
| GET | `/v1/population/groups/{id}/intelligence` | Group intelligence summary (basis distribution, `avg_confidence` over scored members only, `scored_member_count`; `avg_confidence` is null when no member is scored) |
| POST | `/v1/population/groups/{id}/qualify` | Evaluate the group's typed definition (semantic fact, graph, metric, attribution, population-ref and tenant-surface predicates; all/any/not, depth ≤ 8, ≤ 64 predicates). A `tenant_surface` predicate (WO-15) lists 1–8 `tenant_surface_ids` with `match` `any` (active on one) or `all` (active on each). It reads the observed activity in the resolver's per-entity surface index, with merged surfaces followed; the identity gate's policy reservations are never read as activity. `all` over more than one surface is unknown unless every pair is allowed for `aggregate_metric`. It is also unknown when the feature is off or a surface is not in the registry for up to 1000 `entity_ids`. Three-valued verdict per entity: `included`, `excluded` (with failure reasons) or `unknown` (an unknown verdict changes nothing). A population-ref predicate looks up each candidate's membership directly, so a large referenced population cannot make a member read as absent; applying the verdicts reads the group's own membership the same way, per candidate. `dry_run` (default true) only explains and needs `read`; otherwise members are added and removed through the governor and `write` is required. A definition that references its own group is rejected. |
| GET | `/v1/population/compare` | Compare two groups: overlap, unique counts (`group_a`, `group_b` query params) |
| GET | `/v1/population/entity/{id}/memberships` | All groups an entity belongs to (enriched with names/types) |
| GET | `/v1/population/entity/{id}/explain/{pop_id}` | Explain why an entity is in a specific group |

**Group types:** `segment`, `cohort`, `cluster`, `community`, `batch`, `archetype`, `anomaly`, `lookalike`, `risk`, `lifecycle`

**Membership basis:** `rule`, `graph`, `ml_model`, `similarity`, `manual`, `inferred`

**Permissions:** `write` for create/add members, `read` for queries

---

### Expectation Engine Service (v8.5.0)

Negative-space intelligence: what should have happened but did not. Detects absence, contradiction, and source silence across macro/meso/micro levels.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/expectations/summary` | Population-wide expected vs actual summary |
| GET | `/v1/expectations/contradictions` | Top contradictions across the population |
| GET | `/v1/expectations/silence` | Source silence vs real behavior change (explicitly separated) |
| GET | `/v1/expectations/group/{pop_id}` | Group expectation view |
| GET | `/v1/expectations/group/{pop_id}/gaps` | Missing expected behaviors for a group |
| GET | `/v1/expectations/entity/{id}` | Full expectation scan for an entity (runs all detectors) |
| GET | `/v1/expectations/entity/{id}/signals` | Signals filtered by `signal_type` |
| GET | `/v1/expectations/entity/{id}/explain` | Why this entity is unusual — top signals with explanations |
| POST | `/v1/expectations/scan/{id}` | Trigger full expectation scan for an entity |
| GET | `/v1/expectations/signal/{id}` | Signal detail with full provenance |

**Signal types (ranked by business priority):** `identity_contradiction`, `relationship_contradiction`, `broken_sequence`, `missing_expected_action`, `missing_expected_edge`, `peer_deviation`, `self_deviation`, `cohort_anomaly`, `source_silence`, `temporal_contradiction`, `model_contradiction`, `graph_contradiction`

**Every signal includes:** `expected`, `observed`, `baseline_source`, `confidence`, `explanation`, `is_source_silence`, `severity`, `source_tag`

**Permissions:** `read` for queries, `write` for triggering scans

Signals belong to the tenant whose scan produced them. Entity, group and `/signal/{id}` reads return only the caller's tenant's signals; another tenant's signal id answers 404.

---

### Behavioral Continuity & Friction Service (v8.6.0)

Derived signals from data Aether already collects. 10 signal families detecting intent residue, wallet friction, identity deltas, sequence scars, source shadow, and more.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/behavioral/entity/{id}` | Full behavioral scan (all 10 engines) |
| GET | `/v1/behavioral/entity/{id}/signals` | Persisted signals filtered by `family` |
| POST | `/v1/behavioral/scan/{id}` | Trigger full behavioral scan; each stored observation records the analytics event ids its engine read, and the observations feed Signals360 `signal_summary` and `evidence_trace`, and the computed families become derived Risk360 signals and a persisted assessment for that entity (`risk_assessment` in the response) |
| GET | `/v1/behavioral/summary` | Population behavioral signal distribution |
| GET | `/v1/behavioral/registry` | Signal definitions and output contracts |

**Signal families:** `intent_residue`, `wallet_friction`, `identity_delta`, `pre_post_continuity`, `sequence_scar`, `source_shadow`, `reward_near_miss`, `social_chain_lag`, `cex_dex_transition`, `behavioral_twin`

**Permissions:** `read` for queries, `write` for triggering scans

Persisted signals are read only within the caller's tenant.

---

### RWA Intelligence Graph Service (v8.6.0)

Tokenized real-world asset observation, analysis, and scoring. Aether does NOT issue RWAs — this is intelligence only.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/rwa/assets` | Register an RWA asset as intelligence object |
| GET | `/v1/rwa/assets` | List assets with `asset_class` and `chain` filters |
| GET | `/v1/rwa/assets/{id}` | Full asset details |
| POST | `/v1/rwa/policies` | Register compliance/transfer-restriction policy |
| GET | `/v1/rwa/assets/{id}/policies` | Policies for an asset |
| POST | `/v1/rwa/simulate-transfer` | Simulate transfer policy check (whitelist, jurisdiction, holder cap, lockup, accreditation) |
| POST | `/v1/rwa/cashflows` | Record cashflow event (coupon, dividend, redemption, NAV update, attestation, etc.) |
| GET | `/v1/rwa/assets/{id}/cashflows` | Cashflow history filtered by `cashflow_type` |
| GET | `/v1/rwa/exposure/{entity_id}` | RWA exposure for wallet/entity (direct + inferred + concentration) |
| GET | `/v1/rwa/assets/{id}/reserve-credibility` | Reserve credibility score (attestation cadence + NAV freshness) |
| GET | `/v1/rwa/assets/{id}/redemption-pressure` | Redemption pressure score |
| POST | `/v1/rwa/holders` | Register holder record |
| GET | `/v1/rwa/assets/{id}/holders` | Asset holder list |

**Asset classes:** `tokenized_treasury`, `money_market_fund`, `private_credit`, `fund_interest`, `structured_credit`, `tokenized_deposit`, `real_estate`, `invoice_receivable`, `trade_finance`, `commodity`, `carbon_credit`, `tokenized_equity`, `tokenized_etf`

**Policy types:** `whitelist`, `accreditation`, `jurisdiction`, `lockup`, `holder_cap`, `secondary_transfer`, `aml_kyc`

**Permissions:** `write` for asset/policy/cashflow/holder creation, `read` for queries

Asset, policy, cashflow, exposure and holder rows belong to the tenant that wrote them. An asset id outside the caller's tenant answers 404 on every `/v1/rwa/assets/{id}` read, on `POST /v1/rwa/simulate-transfer`, and on `POST /v1/rwa/policies`, `/cashflows` and `/holders`. `GET /v1/rwa/exposure/{entity_id}` counts only the caller's holder records.

---

All intelligence outputs are sourced from persisted lake data, graph relationships, and ML model scoring. No mock or synthetic data is returned.

---

### Web3 Coverage Service (v8.7.0)

Registry-first Web3 intelligence system with canonical chain/protocol/app/domain/token registries, contract classification, migration tracking, and graph-native coverage spine.

**Chain Registry**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/chains` | Register a chain |
| `GET` | `/v1/web3/chains` | List chains (filter: `vm_family`) |
| `GET` | `/v1/web3/chains/{chain_id}` | Get chain details |

**Protocol Registry**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/protocols` | Register a protocol |
| `GET` | `/v1/web3/protocols` | List protocols (filter: `family`, `chain`, search: `q`) |
| `GET` | `/v1/web3/protocols/{protocol_id}` | Get protocol details |

**Contract Registry**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/contracts` | Register a contract instance |
| `GET` | `/v1/web3/contracts/{chain_id}/{address}` | Get contract details |
| `GET` | `/v1/web3/contracts/unclassified` | List unclassified contracts |
| `POST` | `/v1/web3/contracts/{chain_id}/{address}/reclassify` | Reclassify a contract |

**Token Registry**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/tokens` | Register a token |
| `GET` | `/v1/web3/tokens` | List tokens (filter: `chain_id`, `stablecoins`) |

**App / Domain Registry**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/apps` | Register an app/dApp |
| `GET` | `/v1/web3/apps` | List apps |
| `POST` | `/v1/web3/domains` | Register a frontend domain |
| `GET` | `/v1/web3/domains/{domain}` | Get domain attribution |

**Governance Registry**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/governance/spaces` | Register a governance space |
| `GET` | `/v1/web3/governance/spaces` | List governance spaces |

**Classification**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/classify/contract` | Classify a contract address |
| `POST` | `/v1/web3/classify/method` | Map method selector to canonical action |
| `POST` | `/v1/web3/classify/domain` | Attribute a frontend domain |
| `POST` | `/v1/web3/classify/observation` | Classify a full Web3 observation; optional graph writes use the authenticated tenant scope |

**Observation Ingestion**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/observations/batch` | Bulk ingest Web3 observations (up to 500/batch); graph writes use the authenticated tenant scope |

**SDK Transaction Verification**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/transactions/verify` | Verify an already stored tenant SDK transaction using registered-chain, read-only EVM/Solana RPC or Sui GraphQL evidence |
| `GET` | `/v1/web3/transactions/{chain_id}/{transaction_hash}/verification` | Read the tenant-scoped verification record |

Verification requires an existing matching row in `silver_web3_transaction_facts`
and a registered chain. The server resolves the VM family from that chain.
The POST requires `write` and accepts `chain_id` and `transaction_hash`; GET
requires `read` and uses the registered chain ID. EVM verifies the RPC chain
ID, transaction sender/hash, receipt, and the server-set confirmation threshold;
SVM verification requests finalized transaction data and checks a registered
genesis hash when configured. Sui verification uses a fixed read-only GraphQL
transaction query, requires a `sui:<network>` chain namespace, and checks the
registered chain identifier, digest, observed sender and execution result. The
result records execution status separately and does not establish payment
settlement. The verification route refreshes Journey
activity only after RPC evidence is obtained; a missing transaction remains
pending and a chain mismatch does not update canonical activity.

When graph construction is requested for an observation, the service requires
the authenticated tenant's `write` permission and sends vertex and edge
mutations through the canonical Graph Mutation Gateway. The single-observation,
batch-ingestion, and migration-detection routes enforce `write` before they
write observations or graph state; registry mutation routes enforce `write`,
and registry seeding requires `admin`. Web3 graph object IDs are
tenant-qualified; transaction hashes provide source-event identity when present.

**Migration Tracking**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/web3/migrations` | Record a protocol migration |
| `GET` | `/v1/web3/migrations/{protocol_id}` | List migrations for a protocol |
| `POST` | `/v1/web3/migrations/detect` | Detect if a new contract is a migration |

**Coverage & Administration**

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/v1/web3/coverage/status` | Aggregated coverage status across all registries |
| `GET` | `/v1/web3/coverage/health` | Quick health check (seeded/unseeded) |
| `POST` | `/v1/web3/seed` | Seed registries with initial data (admin) |

---

### Cross-Domain TradFi/Web2 Intelligence Service (v8.7.0)

Unified cross-domain business, TradFi, and Web intelligence graph with financial accounts, instruments, trade lifecycle, compliance, and identity fusion.

**Institutions**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/crossdomain/institutions` | Register an institution |
| `GET` | `/v1/crossdomain/institutions` | List institutions (filter: `institution_type`, search: `q`) |
| `GET` | `/v1/crossdomain/institutions/{institution_id}` | Get institution details |

**Accounts**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/crossdomain/accounts` | Register a financial account |
| `GET` | `/v1/crossdomain/accounts` | List accounts (filter: `owner`, `institution`, `account_type`) |
| `GET` | `/v1/crossdomain/accounts/{account_id}` | Get account details |
| `GET` | `/v1/crossdomain/accounts/{account_id}/positions` | List account positions |

**Instruments**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/crossdomain/instruments` | Register a market instrument |
| `GET` | `/v1/crossdomain/instruments` | List instruments (filter: `instrument_type`, `issuer`, search: `q`) |
| `GET` | `/v1/crossdomain/instruments/{instrument_id}` | Get instrument details |
| `GET` | `/v1/crossdomain/instruments/symbol/{symbol}` | Get instrument by ticker symbol |

**Positions / Orders / Executions / Balances / Cash**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/crossdomain/positions` | Record a position snapshot |
| `GET` | `/v1/crossdomain/positions/instrument/{instrument_id}` | List positions by instrument |
| `POST` | `/v1/crossdomain/orders` | Record a trade order |
| `GET` | `/v1/crossdomain/orders/{account_id}` | List orders by account |
| `POST` | `/v1/crossdomain/executions` | Record a trade execution |
| `GET` | `/v1/crossdomain/executions/order/{order_id}` | List executions by order |
| `GET` | `/v1/crossdomain/executions/account/{account_id}` | List executions by account |
| `POST` | `/v1/crossdomain/balances` | Record a balance snapshot |
| `GET` | `/v1/crossdomain/balances/{account_id}/latest` | Get latest balance |
| `POST` | `/v1/crossdomain/cash-movements` | Record a cash movement |
| `GET` | `/v1/crossdomain/cash-movements/{account_id}` | List cash movements |

**Compliance / Business Events**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/crossdomain/compliance/actions` | Record a compliance action |
| `GET` | `/v1/crossdomain/compliance/actions/{entity_id}` | List compliance actions for entity |
| `POST` | `/v1/crossdomain/events` | Record a business application event |
| `GET` | `/v1/crossdomain/events/entity/{entity_id}` | List events by entity |
| `GET` | `/v1/crossdomain/events/instrument/{instrument_id}` | List events by instrument |

**Cross-Domain Identity Links**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/crossdomain/links` | Create a cross-domain identity link |
| `GET` | `/v1/crossdomain/links/{entity_id}` | List identity links for entity |
| `GET` | `/v1/crossdomain/links/high-confidence` | List high-confidence cross-domain links |

**Fusion / Intelligence**

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/v1/crossdomain/fusion/exposure/{entity_id}` | Cross-domain exposure graph |
| `GET` | `/v1/crossdomain/fusion/profile/{entity_id}` | Unified cross-domain profile |
| `GET` | `/v1/crossdomain/coverage/status` | Coverage status across registries |
| `GET` | `/v1/crossdomain/coverage/health` | Quick health check |

---

### Event Replay Service (v8.8.0)

Replay Bronze-tier events back through the pipeline and ingest individual `EventPipelineEnvelope` records.

#### POST /v1/events/replay

Submit a new event replay job sourced from a Bronze-tier `sourceTag`. Returns immediately with status `queued`.

**Permissions:** `write`

**Request:**
```json
{
  "tenantId": "acme-corp",
  "sourceTag": "onchain-2026-03",
  "fromTime": "2026-03-01T00:00:00Z",
  "toTime": "2026-03-31T23:59:59Z",
  "eventTypes": ["wallet.transfer", "wallet.swap"],
  "dryRun": false
}
```

**Response:** `200 OK`
```json
{
  "id": "job-uuid-v4",
  "tenantId": "acme-corp",
  "sourceTag": "onchain-2026-03",
  "fromTime": "2026-03-01T00:00:00Z",
  "toTime": "2026-03-31T23:59:59Z",
  "eventTypes": ["wallet.transfer", "wallet.swap"],
  "dryRun": false,
  "status": "queued",
  "cursor": null,
  "submittedAt": "2026-05-17T10:00:00.000Z",
  "completedAt": null,
  "totalReplayed": 0
}
```

**`status` values:** `queued` | `running` | `completed` | `failed` | `cancelled`

#### GET /v1/events/replay

List all replay jobs for the authenticated tenant.

**Permissions:** `read`

**Query Parameters:**
- `tenantId` (required)
- `limit` (optional, default: 50, max: 500)

**Response:** `200 OK` — array of `ReplayJobResponse` objects (same shape as POST response above).

#### GET /v1/events/replay/{job_id}

Get the current status and progress of a specific replay job.

**Permissions:** `read`

**Query Parameters:** `tenantId` (required)

**Response:** `200 OK` — single `ReplayJobResponse` object.

#### POST /v1/events/replay/{job_id}/cancel

Cancel a queued or running replay job. Sets `status` to `cancelled` and records `completedAt`.

**Permissions:** `write`

**Query Parameters:** `tenantId` (required)

**Response:** `200 OK` — updated `ReplayJobResponse` with `status: "cancelled"`.

#### POST /v1/events/ingest

Ingest a single `EventPipelineEnvelope` (used by the replay feed to re-introduce events into the processing pipeline). Enforces tenant isolation before accepting. The envelope is stored per tenant (row id `{tenantId}:{id}`), so two tenants can ingest the same envelope id without touching each other's envelope.

**Permissions:** `write`

**Request:** Full `EventPipelineEnvelope` object:
```json
{
  "id": "evt-uuid-v4",
  "type": "entity.updated",
  "tenantId": "acme-corp",
  "orgId": "org-1",
  "occurredAt": "2026-03-15T08:30:00Z",
  "ingestedAt": "2026-03-15T08:30:01Z",
  "schemaVersion": "1.0.0",
  "source": "replay-feed",
  "subject": { "id": "entity-123", "kind": "wallet" },
  "correlationId": "corr-abc",
  "causationId": null,
  "replayable": true,
  "payload": {}
}
```

**Response:** `200 OK`
```json
{ "ingested": true, "id": "evt-uuid-v4" }
```

### Operator ingestion replay (`/v1/kyber/ingest/replay/*`, WS-B4, v8.12.0)

Kyber-operator re-delivery of a tenant's durable Bronze SDK events through the
universal ingestion gateway, preserving original event times — distinct from
the tenant-facing `/v1/events/replay` service above. The router is mounted in
`main.py` and every route requires `require_kyber_operator`.

| Method | Path | Description |
|---|---|---|
| POST | `/v1/kyber/ingest/replay/events` | Submit a replay scan for one tenant's Bronze SDK events (`tenant_id` required; optional `event_types`, `families`, `occurred_from`, `occurred_to`, `limit`, `replay_run_id`). Occurrence bounds require timezone offsets and are compared in UTC; malformed or reversed bounds fail validation, and bounded runs exclude events with unknown original times. `dry_run` defaults to `true` — previews rows scanned / would-replay / gateway-rejected / skipped / erased with zero publishes. Rows of a subject whose erasure was requested after they arrived are never replayed (`erased`), judged by their original receipt time; replayed payloads carry `original_received_at` so the projection worker's erasure check uses it too. Rows whose consent or source rights were withdrawn are `refused`. A real run (`dry_run=false`) is refused with HTTP 403 until `AETHER_INGESTION_REPLAY_ENABLED=true`. With a database it returns a durable job that queues deliveries in the event outbox; the relay publishes them at least once. Repeating a `replay_run_id` returns the same job. A preview stops at 10,000 rows and says so. Without a database (local development) the run stays in the request with a process-local journal. Reusing a `replay_run_id` with another scope returns 409 and leaves that run as it is, a failed one included. |
| GET | `/v1/kyber/ingest/replay/runs/{job_id}` | Progress of one hosted run (`tenant_id` query required): counts, failed event ids and outcome, no event content. `partial` when rows `failed` or were `unreadable`. |
| GET | `/v1/kyber/ingest/replay/status` | Gate state: `enabled` (the `AETHER_INGESTION_REPLAY_ENABLED` kill switch), the `source_service` label replayed events carry (`ingestion.replay`), and `dry_run_default`. |

### Operator ingestion observability & SDK version tiers (WS-E, v8.12.0)

Three additive operator/health surfaces mounted in `main.py` / the gateway /
the sdk_config router. They mirror the replay route's adoption posture: the
routers stay mounted so gateway discovery sees them, but while the flags are
OFF no instrumentation runs and the surfaces report `enabled: false` / empty
bodies rather than erroring, so the Kyber UI renders the feature as
not-enabled.

**Observability routes** (flag `AETHER_INGESTION_OBSERVABILITY_ENABLED`,
default OFF; router mounted in `main.py`; every route requires
`require_kyber_operator`):

| Method | Path | Description |
|---|---|---|
| GET | `/v1/kyber/ingest/observability` | Status + instrumentation: `enabled`, `recorded_at`, and `instrumentation.monitored_stages` (`RECEIVED` / `VALIDATED` / `BRONZE` from the API process, `NORMALIZED` / `PROJECTIONS` from the worker functions) with `declared_unmonitored` completing the funnel ladder for the control plane to render. |
| GET | `/v1/kyber/ingest/observability/funnel` | Per-stage ingestion funnel telemetry: `rollup` (`received` / `accepted` / `duplicates` / `rejected` / `degraded`) plus per-stage buckets carrying the disposition split (`accepted` / `duplicate` / `rejected` / `degraded` / `observed`); stages marked `monitored: false` complete the ladder but are not instrumented in this slice. |
| GET | `/v1/kyber/ingest/observability/traces/{event_id}` | Observation Inspector — one observation's `RAW → … → METRICS/FINDINGS` stage trace. `event_id` is the client event id (the same id returned by `/v1/batch`); optional `tenant_id` query scopes the lookup. Returns `{"trace": {...}}`, or `{"trace": null}` when the ledger has no record for that key (flag OFF returns `null` — no instrumentation ran). |
| GET | `/v1/kyber/ingest/observability/traces` | Recent observation traces for inspector browse (`{"traces": [...]}`, `limit` bounded 1–200, default 50; flag OFF returns `{"traces": []}`). |

**Funnel health summary** — `GET /v1/health/pipeline` (gateway). Always
200-shaped, mirroring the gateway health conventions; a disabled pipeline
reports `enabled: false` with zeroed counters rather than erroring:

```json
{
  "probe": "ingestion-pipeline",
  "status": "disabled",
  "enabled": false,
  "timestamp": "...",
  "pipeline": { "received": 0, "accepted": 0, "duplicates": 0, "rejected": 0, "degraded": 0 },
  "stages": []
}
```

`status` is `disabled` while the observability flag is OFF; otherwise
`healthy` (no rejected/degraded rollup) or `degraded` (any rejected/degraded
stage), and `enabled` reflects the same flag.

**SDK version-compatibility tiers** — `GET /v1/config/sdk/versions`
(sdk_config router). Returns the capability-manifest block:
`schema_version`, `enabled` / `mode`, `blocked_after_date`, `tiers[]` (each
band: `id`, `status`, `label`, `min_version`, `max_version_exclusive`,
`deprecated_after`, `blocked_after`, `capabilities`, `note`), and the
`unclassified` band. The tier table is **static, non-secret policy data and is
always served** — reading it never depends on the flag. Only the `/v1/batch` /
`/v1/ingest/events[/batch]` ingress consultation is flag-gated
(`AETHER_SDK_VERSION_COMPAT_ENABLED`, default OFF; `AETHER_SDK_VERSION_COMPAT_MODE`
= `off` | `shadow` | `warn` | `enforce`). When enabled the ingress attaches an
additive `normalized["sdk_tier"]` advisory (mode / tier / label / capabilities
/ `blocked_after` / source) — metadata only, never a rejection — except in
`enforce` mode, which rejects events from SDK bands past their
`blocked_after` date.

---

### Governance Service (v8.8.0)

Policy decision evaluation and audit trail for `GovernanceDecision` records.

#### POST /v1/governance/decisions/evaluate

Evaluate a policy decision for the given principal, action, and resource. The decision is stored for audit purposes and returned immediately.

**Permissions:** `write`

**Request:**
```json
{
  "tenantId": "acme-corp",
  "principal": { "id": "user-123", "kind": "individual" },
  "action": "transfer.approve",
  "resource": { "id": "asset-456", "kind": "rwa_asset" },
  "context": { "jurisdiction": "US", "amount": 50000 },
  "policyIds": ["policy-kyc-us", "policy-aml-threshold"]
}
```

**Response:** `200 OK`
```json
{
  "id": "decision-uuid-v4",
  "tenantId": "acme-corp",
  "principal": { "id": "user-123", "kind": "individual" },
  "action": "transfer.approve",
  "resource": { "id": "asset-456", "kind": "rwa_asset" },
  "allowed": true,
  "policies": ["policy-kyc-us", "policy-aml-threshold"],
  "obligations": null,
  "explanation": {
    "summary": "Policies evaluated: policy-kyc-us, policy-aml-threshold",
    "features": null,
    "evidence": [],
    "lineageEventIds": null,
    "policyIds": ["policy-kyc-us", "policy-aml-threshold"]
  },
  "evaluatedAt": "2026-05-17T10:00:00.000Z"
}
```

To force a deny, include `"deny": true` in `context`.

#### GET /v1/governance/decisions

List governance decisions for the authenticated tenant with optional filters.

**Permissions:** `read`

**Query Parameters:**
- `tenantId` (required)
- `principal_id` (optional) — filter by principal entity ID
- `allowed` (optional, boolean) — filter by outcome
- `limit` (optional, default: 50, max: 500)

**Response:** `200 OK` — array of `GovernanceDecision` objects.

#### GET /v1/governance/decisions/{decision_id}

Retrieve a specific governance decision by ID.

**Permissions:** `read`

**Query Parameters:** `tenantId` (required)

**Response:** `200 OK` — single `GovernanceDecision` object.

#### GET /v1/governance/audit

Return the full audit trail of governance decisions for the authenticated tenant. Ordered by `evaluatedAt` descending.

**Permissions:** `read`

**Query Parameters:**
- `tenantId` (required)
- `principal_id` (optional) — filter by principal entity ID
- `limit` (optional, default: 100, max: 500)

**Response:** `200 OK` — array of `GovernanceDecision` objects (same shape as above).

---

### Investigations Service (v8.8.0)

Case management for `InvestigationCase` records, including evidence and annotation workflows.

These are the tenant's own routes. A Kyber operator uses
`/v1/kyber/tenants/{tenant_id}/investigations`, `/fraud-networks` and
`/flow-traces`, which require an open purpose-bound scope on that tenant and
record the operator as the author. Every answer there is `{"data": …}` in the
standard envelope.

**`status` values:** `open` | `triage` | `active` | `escalated` | `closed`

#### POST /v1/investigations

Create a new investigation case. Initial status is always `open`.

**Permissions:** `write`

**Request:**
```json
{
  "tenantId": "acme-corp",
  "title": "Suspicious wallet cluster — March 2026",
  "subjects": [
    { "id": "wallet-0x1234", "kind": "wallet" },
    { "id": "wallet-0x5678", "kind": "wallet" }
  ],
  "createdBy": "analyst-user-id"
}
```

**Response:** `200 OK`
```json
{
  "id": "case-uuid-v4",
  "tenantId": "acme-corp",
  "title": "Suspicious wallet cluster — March 2026",
  "status": "open",
  "subjects": [
    { "id": "wallet-0x1234", "kind": "wallet" },
    { "id": "wallet-0x5678", "kind": "wallet" }
  ],
  "graphStateId": null,
  "evidence": [],
  "annotations": [],
  "createdBy": "analyst-user-id",
  "createdAt": "2026-05-17T10:00:00.000Z",
  "updatedAt": "2026-05-17T10:00:00.000Z"
}
```

#### GET /v1/investigations

List investigation cases for the authenticated tenant, optionally filtered by status.

**Permissions:** `read`

**Query Parameters:**
- `tenantId` (required)
- `status` (optional) — filter by case status
- `limit` (optional, default: 50, max: 500)

**Response:** `200 OK` — array of `InvestigationCase` objects.

#### GET /v1/investigations/{case_id}

Retrieve a single investigation case by ID.

**Permissions:** `read`

**Query Parameters:** `tenantId` (required)

**Response:** `200 OK` — single `InvestigationCase` object (same shape as POST response above).

#### PATCH /v1/investigations/{case_id}/status

Transition an investigation case to a new status. Any → any transitions are permitted for MVP.

**Permissions:** `write`

**Request:**
```json
{
  "tenantId": "acme-corp",
  "status": "active",
  "reason": "Escalated after graph traversal confirmed link to known fraud ring"
}
```

**Response:** `200 OK` — updated `InvestigationCase` object with new `status` and `updatedAt`.

#### POST /v1/investigations/{case_id}/evidence

Append one or more `EvidenceRef` entries to an investigation case.

**Permissions:** `write`

**Request:**
```json
{
  "tenantId": "acme-corp",
  "evidence": [
    {
      "id": "ev-uuid-1",
      "type": "transaction",
      "source": "onchain-indexer",
      "observedAt": "2026-03-15T08:00:00Z",
      "confidence": 0.95,
      "uri": "https://etherscan.io/tx/0xabc..."
    }
  ]
}
```

**`EvidenceRef.type` values:** `event` | `entity` | `relationship` | `document` | `transaction` | `model_output` | `annotation`

**Response:** `200 OK` — updated `InvestigationCase` with the new evidence appended to `evidence[]`.

#### POST /v1/investigations/{case_id}/annotations

Add a new annotation to an investigation case.

**Permissions:** `write`

**Request:**
```json
{
  "tenantId": "acme-corp",
  "authorId": "analyst-user-id",
  "body": "Confirmed entity cluster overlaps with the March 2026 RWA fraud pattern.",
  "entityRefs": [{ "id": "wallet-0x1234", "kind": "wallet" }],
  "evidenceRefs": [{ "id": "ev-uuid-1", "type": "transaction", "source": "onchain-indexer" }]
}
```

**Response:** `200 OK` — updated `InvestigationCase` with the new annotation appended to `annotations[]`.

**`InvestigationAnnotation` shape:**
```json
{
  "id": "annotation-uuid-v4",
  "authorId": "analyst-user-id",
  "body": "Confirmed entity cluster overlaps with the March 2026 RWA fraud pattern.",
  "entityRefs": [{ "id": "wallet-0x1234", "kind": "wallet" }],
  "evidenceRefs": [{ "id": "ev-uuid-1", "type": "transaction", "source": "onchain-indexer" }],
  "createdAt": "2026-05-17T10:05:00.000Z"
}
```

---

### Realtime WebSocket — Channel Protocol (v8.8.0)

**`WS /v1/realtime/ws/subscribe`**

Multi-channel WebSocket endpoint implementing the full `RealtimeSubscribeMessage` contract from `packages/shared/operational-intelligence.ts`. Authentication is enforced via the upstream middleware; `read` permission is required.

#### Connection

Connect with no query parameters. The server does **not** send a hello frame — the client must send a `subscribe` message to begin receiving events.

#### Client → Server Messages

**Subscribe**
```json
{
  "action": "subscribe",
  "requestId": "req-uuid-1",
  "tenantId": "acme-corp",
  "channels": ["entity.profile", "investigation.workspace", "governance.audit"],
  "filters": {
    "entityIds": ["wallet-0x1234"],
    "investigationIds": ["case-uuid-v4"]
  },
  "cursor": "1747476000000:42"
}
```

- `requestId` — caller-generated; echoed back in the `ack`.
- `channels` — one or more `RealtimeChannel` values (see list below).
- `filters` — optional; narrows events delivered on subscribed channels.
- `cursor` — optional; opaque cursor from a previous session for forward-compat resume (server accepts and acks; replay is deferred).

**Unsubscribe**
```json
{
  "action": "unsubscribe",
  "requestId": "req-uuid-2",
  "channels": ["governance.audit"]
}
```

#### Server → Client Messages

**Ack** (sent immediately after each `subscribe` or on validation failure)
```json
{
  "action": "ack",
  "requestId": "req-uuid-1",
  "accepted": true,
  "cursor": "1747476000000:42"
}
```

On failure:
```json
{
  "action": "ack",
  "requestId": "req-uuid-1",
  "accepted": false,
  "error": {
    "code": "forbidden",
    "message": "tenantId mismatch",
    "requestId": "req-uuid-1"
  }
}
```

**Event** (one frame per qualifying event)
```json
{
  "action": "event",
  "channel": "entity.profile",
  "cursor": "1747476300000:1",
  "event": {
    "id": "evt-uuid-v4",
    "type": "entity.updated",
    "tenantId": "acme-corp",
    "occurredAt": "2026-05-17T10:05:00Z",
    "ingestedAt": "2026-05-17T10:05:00.050Z",
    "schemaVersion": "1.0.0",
    "source": "intelligence-engine",
    "subject": { "id": "wallet-0x1234", "kind": "wallet" },
    "replayable": true,
    "payload": {}
  }
}
```

**Heartbeat** (sent every ~15 seconds when no event is available)
```json
{
  "action": "heartbeat",
  "serverTime": "2026-05-17T10:05:15.000Z"
}
```

#### Cursor Format

Cursors are monotonic strings in the format `<wall-clock-ms>:<sequence>` (e.g. `"1747476000000:42"`). Pass the last received cursor in a subsequent `subscribe` message to signal resume intent. Server-side replay is deferred; the cursor is accepted and echoed in the ack for forward compatibility.

#### Available Channels

| Channel | Description |
|---------|-------------|
| `tenant.events` | All events for the tenant |
| `tenant.graph` | Graph mutation events |
| `tenant.alerts` | Anomaly and risk alerts |
| `entity.profile` | Entity profile updates |
| `entity.relationships` | Relationship change events |
| `journey.timeline` | Journey state and timeline updates |
| `cluster.membership` | Cluster membership changes |
| `investigation.workspace` | Investigation case updates |
| `governance.audit` | Governance decision evaluations |
| `agent.coordination` | Agent coordination events |
| `web3.wallets` | Web3 wallet events |

#### Close Codes

| Code | Reason |
|------|--------|
| `4401` | Unauthenticated — no tenant context on the connection |
| `4403` | Forbidden — tenant lacks `read` permission |

### Campaign Management Service (v8.8.0)

Multi-channel campaign management with attribution and touchpoint tracking.

`GET /v1/campaigns/{id}/overview` includes [Web3 campaign metrics](api/WEB3_CAMPAIGN_REPORTING.md).
The last eligible click determines attribution separately for a wallet connection
and a transfer. A later click can change the credited campaign while the same
wallet remains connected. A network switch moves an active wallet to the
new chain for subsequent hash-only submissions. The profile wallet history
records this observation as `switched`. Earlier connection state can support
an in-window transfer without increasing the window’s connection count.
`GET /v1/automation/overview` includes the tenant-wide wallet rollup for callers
with `campaign:read`. The profile wallets endpoint uses the same permission
for campaign links and keeps historical ownership proof separate from activity.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/campaigns` | List the tenant's canonical registry campaigns (legacy JSONB rows are no longer read; `python -m journeys.campaign.legacy_migration`, which the deploy-time migration task runs after `alembic upgrade head`, moves them into the registry and fails the task unless every row is verified) |
| POST | `/v1/campaigns` | Create a canonical Custom Campaign (`origin: custom`) in the campaign registry; UTM parameters are kept in its properties |
| GET | `/v1/campaigns/{id}` | Get canonical registry campaign details |
| PATCH | `/v1/campaigns/{id}` | Update name, status, end date or budget |
| DELETE | `/v1/campaigns/{id}` | Archive a registry campaign (touchpoints, conversions and credits keep referencing it) |
| GET | `/v1/campaigns/{id}/attribution` | Multi-touch attribution with optional active run pin, date bounds in `tz`, requested and contributing runs, allocation check and explicit read state |
| GET | `/v1/campaigns/web3-policy` | The approved on-chain actions and their last check |
| PUT, DELETE | `/v1/campaigns/web3-policy` | `admin`. Replace or remove them. 409 when somebody else saved first |
| GET | `/v1/campaigns/{id}/web3` | Verified on-chain results alone, with `time_start`, `time_end` and `tz` |
| GET | `/v1/campaigns/{id}/web3/finance` | Also needs `read`. What those wallets did in the next `followup_days` (1–180), for people who agreed to `financial_activity` |
| GET | `/v1/campaigns/{id}/attribution/conversions` | Conversions credited to the campaign, cursor-paged by `(occurred_at, conversion_id)`; cursor bound to campaign, model, window and data snapshot (403 `ATTRIBUTION_CURSOR_DENIED`, 409 `ATTRIBUTION_CURSOR_STALE`) |
| GET | `/v1/campaigns/{id}/attribution/conversions/{conversion_id}` | Explain one conversion: every credit on its active run, this campaign's share, the unattributed weight, provider-scoped agent proof and gaps; 404 `not_attributed_to_campaign` |
| GET | `/v1/campaigns/{id}/attribution/coverage` | Spend, ROAS, conversion and proof coverage using Campaign 360's spend-completeness rules; ROAS is withheld, never zero, when spend is incomplete or models disagree |
| POST | `/v1/campaigns/{id}/graph` | With `"view": "attribution_v1"`, the layered (H2H/H2A/A2H/A2A) attribution graph for a conversion; without `view`, the unchanged population graph. See `docs/reference/api/CAMPAIGN_360_API.md` |
| POST | `/v1/campaigns/{id}/touchpoints` | Record a campaign touchpoint (publishes `aether.campaign.touchpoint.recorded`) |
| GET | `/v1/campaigns/{id}/journeys` | List current journey versions that include steps from this campaign (keyset-paginated by `started_at`) |

**Permissions:** `campaign:manage` for create/update/delete, `campaign:read` for queries (the list, `GET /v1/campaigns`, needs only `read`)

---

### Canonical Journey API (v8.12.0)

Unified cross-rail journey compilation — Web2, Web3, agent, x402, and campaign activity interleaved in a single deterministic timeline.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/journeys` | List current journey versions for the tenant (filterable by `profile_id`, `journey_state`) |
| GET | `/v1/journeys/{id}` | Get the current journey version for a journey |
| GET | `/v1/journeys/{id}/versions` | List all versions of a journey, newest first |
| GET | `/v1/journeys/{id}/steps` | Paginated journey steps (filterable by `family`, `status`, `session_id`, `wallet_id`, `chain_id`, `campaign_id`) |
| GET | `/v1/journeys/{id}/economic-operations` | Exact-reference commerce operation links carried by journey-step evidence (requires `commerce:read`); optional timezone-qualified `as_of`; no copied amounts or inferred joins |
| GET | `/v1/journeys/{id}/steps/{step_id}` | Single step with full activity detail |
| GET | `/v1/journeys/{id}/transitions` | Transition type summary between steps |
| GET | `/v1/journeys/{id}/explain` | Identity evidence and confidence explanation |
| POST | `/v1/journeys/{id}/rebuild` | Trigger a manual journey recompile |
| PUT | `/v1/journeys/stage-definitions` | Declare the tenant's journey stage taxonomy (write): 1–20 stages, each with a slug `stage_id`, a `name`, and `activity_types` and/or typed `journey_roles` (each listed in at most one stage). Each call stores a new immutable version and makes it current; Journey360 `stages` maps journey steps to it (when a role marker on the step inventory cannot be typed and a stage is role-matched, unreached stages read as unknown rather than not reached). A version row is created only if absent and the current pointer moves by compare-and-set, so overlapping declarations never share or rewrite a version. Version ids already taken above the current pointer (a declaration interrupted after writing its version row) are skipped, so an orphaned version never blocks later declarations; `409` if the pointer keeps moving after five attempts |
| GET | `/v1/journeys/stage-definitions/current` | The tenant's current stage definition version (404 when none is declared) |
| GET | `/v1/profiles/{profile_id}/unified-journey` | Current journey for a profile (Profile360 integration) |
| POST | `/v1/web3/status-change` | Receive a Web3 tx status update from the chain indexer; updates `canonical_activity` and triggers journey rebuilds |

**Permissions:** `read` for GET endpoints; `write` required for `/v1/web3/status-change`, `/v1/journeys/{id}/rebuild` and `PUT /v1/journeys/stage-definitions`

---

### Entity Intelligence Service (v8.8.0)

Deep entity profiling — aggregates identity, graph, temporal, financial, and behavioral dimensions into a unified entity profile.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/entities/profile` | Build a full multi-dimensional entity profile (identity, device, geo, wallet, behavior dimensions) |
| POST | `/v1/entities/timeline/query` | Query temporal event timeline for an entity with filters and pagination |
| POST | `/v1/entities/relationships/query` | Query graph relationships for an entity (H2H, H2A, A2H, A2A layers) |

**Permissions:** `read`

Entity profile, timeline, and relationship reads validate the requested anchor
against the authenticated tenant and filter neighbours before counts or result
limits. Both canonical `tenantId` and legacy `tenant_id` markers are accepted;
missing ownership and foreign-tagged edges are omitted.

---

### Entities CRUD Service (v8.8.0)

Core entity management — create, resolve, and manage entity records and cluster membership.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/entities` | Create a new entity record; its graph vertex is marked `tenant_registered` (`registration_source: tenant_api`), distinct from the `identity_resolved` marker identity resolution sets on a person it resolved, which never requires registration |
| GET | `/v1/entities` | List tenant entities with optional filters; an explicit `offset` (0–100000) enables durable entity-ID ordering and `next_offset`, with `limit` 1–500 |
| GET | `/v1/entities/{id}` | Get entity details |
| GET | `/v1/entities/{id}/neighborhood` | Read a tenant-authorized one-hop graph projection (up to 50 neighbors and 100 edges); returns a bounded node/edge shape and truncation flags, with graph-family metering |
| PATCH | `/v1/entities/{id}` | Update entity fields |
| POST | `/v1/entities/{id}/identifiers` | Add identifiers (email, phone, wallet, device) to an entity |
| DELETE | `/v1/entities/{id}/identifiers/{cluster_id}` | Remove an identifier from an entity |
| GET | `/v1/entities/{id}/identifiers` | List all identifiers linked to an entity |
| POST | `/v1/entities/{id}/membership` | Add an entity to a population group |

**Permissions:** `write` for mutations, `read` for queries

An entity id belongs to the first tenant that creates it: creating or updating
an id another tenant already holds answers `409 Conflict` without naming the
owner, and leaves that tenant's record unchanged. Delegation ids behave the
same way.

---

### Operational Intelligence / Graph Service (v8.8.0)

Graph traversal, overlay, and analytics over the unified profile-selected intelligence graph.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/graph/traverse` | BFS traversal from a root vertex with depth and edge-type filters |
| POST | `/v1/graph/path` | Shortest-path query between two vertices |
| POST | `/v1/graph/temporal` | Temporal BFS — traverse graph edges within a time window |
| POST | `/v1/graph/overlay` | Fetch all vertices filtered by type, tenant, and optional property predicates |
| POST | `/v1/graph/filter` | Filter vertices by risk level, relationship type, or custom property |
| GET | `/v1/graph/contracts` | List active smart-contract vertices in the graph |

**Permissions:** `read`. Uses the profile-selected durable graph backend (PostgreSQL for
staging/production; Neptune only where a deployment enables it); local uses the
local graph backend.

---

### Delegation Service (v8.8.0)

Human → Agent delegation records — tracks what each agent is authorized to do and on whose behalf.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/delegations` | Record a new delegation grant (grantor, grantee, scope, optional time bounds) |
| GET | `/v1/delegations` | List delegation records; filter by `grantor`, `grantee`, `active` |
| GET | `/v1/delegations/{id}` | Get delegation details |
| POST | `/v1/delegations/{id}/revoke` | Revoke a delegation (publishes `aether.delegation.revoked`) |
| POST | `/v1/delegations/validate` | Validate whether a delegation in the caller's tenant is currently active and in-scope |

**Permissions:** `write` for grants/revoke/validate, `read` for queries

A limit in `scope` counts only what was spent under its own grant. Optional scope keys:

| Key | Meaning |
|---|---|
| `limit_currency`, `exchange_rates` | The currency of the limits, and what one unit of another currency is worth in it, for example `"USD"` with `{"EUR": "1.10"}`. Aether never looks up a rate: an amount without one is not converted |
| `budget_ref` | One person's grants to several agents that name the same budget share its limits |
| `exclusive` | `true` states that the agent works for this person alone |

A grant also takes `on_behalf_of_entity_id` (the party the work is for, when that is not
the person who gave the grant) and `purpose`.

---

### Flows Service (v8.8.0)

Value-flow primitives — asset transfers between entities, wallet links, and asset registry. Writes graph edges (`TRANSFERRED`, `OWNS`) and publishes flow events.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/flows/transfers` | Record an asset transfer between two entities (projects `TRANSFERRED` edge to graph). A transfer with both `attributed_agent_id` and `delegation_id` re-checks that agent's delegated fan-out: five or more distinct recipients under the delegation's grant window become a Risk360 `agent_amplification` signal |
| GET | `/v1/flows/transfers` | List transfers for an entity (`entity_id` query param required) |
| POST | `/v1/flows/wallets` | Link a wallet address to an owner entity (projects `OWNS` edge to graph) |
| GET | `/v1/flows/wallets` | List wallets linked to an entity (`entity_id` query param required) |
| POST | `/v1/flows/assets` | Register a new trackable asset |
| GET | `/v1/flows/assets/{asset_id}` | Get asset details |

**Permissions:** `write` for record/link/register, `read` for list/get

---

### Behavior Service (v8.8.0)

Read-side behavioral profile output computed by the `BehaviorScorer` Profile 360 worker. Snapshots are written by the worker; this service exposes them for query.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/behavior/{entity_id}` | Latest behavior snapshot for an entity (session patterns, anomaly flags, risk signals) |
| GET | `/v1/behavior/{entity_id}/history` | Historical behavior snapshots; `window` (e.g. `7d`) and `limit` query params |

**Permissions:** `read`

---

## Relationship Intelligence Service (v8.12.0)

Read-only relationship-fidelity surface over the Social360 / relationship spine,
mounted at `/v1/relationships/{source_entity_id}/{target_entity_id}/*`. Every
route is flag-gated (`AETHER_SOCIAL360_ENABLED`, default OFF) and, when the flag
is ON, consent-gated for the read subject (the source entity). In the OFF state
each route returns the same content-free `feature_disabled` degraded envelope the
Social360 projection adapter uses; a consent-denied read returns a content-free
`403`. Absent data is never a zero vector — every envelope keeps unavailable
dimensions `null` and reports `available` / `degraded` state. Tenant scope comes
from the authenticated API key; the routes require the `read` permission and
never fabricate a fidelity or influence figure.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `/v1/relationships/{source}/{target}/fidelity` | read | Latest persisted fidelity-vector surface for the directed pair. Degrades `no_persisted_fidelity_run` when no run exists (fidelity unknown, never 0). |
| `GET` | `/v1/relationships/{source}/{target}/explain` | read | Honest explain basis: registered predicate semantics + latest fidelity + degraded sections. |
| `GET` | `/v1/relationships/{source}/{target}/influence` | read | Nine-way influence-propagation decomposition (optional `as_of`). Skeleton read: without caller-supplied path edges it honestly reports `insufficient_data` — never a synthesized influence figure. |

Relationship refs and fidelity runs persist on the Computation Substrate (one run
slot per relationship); see `docs/reference/source-of-truth/COMPUTATION_SUBSTRATE.md`.

## Agent Interface (AX)

What agent tools did in this workspace, read from the tamper-evident audit
ledger's `access.interaction` rows (one per Access Kit MCP, CLI or server SDK
call). No new store and no inference. `admin` permission, as for audit trails.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `/v1/agent-interface/activity` | admin | Groups interactions by calling client and protocol (counts by outcome, first and last seen, actors, capabilities read) and lists recent calls with `request_id`, `audit_event_id` and whether the row carries an integrity hash. Filters: `outcome`, `protocol`, `client`, `capability`, `since`, `limit` (default 100, ≤ 500) and `cursor` (an opaque `next_cursor` from the previous page; an invalid one is `422`). Pages newest first by keyset, scanning at most 5,000 rows per request; `summary_scope` is `page`, so the grouped counts cover only the returned page, and `truncated` is true whenever `next_cursor` is set. A sparse filter can return an empty page with a `next_cursor`. `client_reported` is the calling tool's own User-Agent, forwarded by the hosted MCP as `x-aether-access-client`; it is evidence of what the client claims, never identity. Each recent row also carries the agent name registry's provider, product, surface, relay, per-field states and `mapping_version`. |

## Records (C5)

Read-only records composed from governed 360 frames. Every slot goes through the
same frame runtime and central policy evaluator as `POST /v1/360/frames`, with
purpose `record`. Records copy slots and never fill them: an unavailable slot
stays unavailable, with its limitations. A surface that fails or does not apply
to the subject marks only its own section `unavailable`. Not flag-gated; `read`
permission.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `/v1/profile/{entity_id}/record` | read | Entity Record. `subject_kind=entity` (default) or `agent`. Sections by surface (identity, value, risk; for agents also delegation, lineage, execution). `activity.split` separates `direct`, `delegated` and `downstream` activity, keeping the acting agent and on whose behalf (`actor_entity_id`, `through_agent_id`, `acting_for`). An entity's own direct activity lives in its identity and journeys. The id may contain `/`, so deployment-scoped agent ids (`orch/worker`) reach the Agent Record. Access Kit capability `records.entity.read` (CLI `aether records entity`, MCP `record_entity_get`). |
| `GET` | `/v1/relationships/{a}/{b}/record` | read | Relationship Record for a directed pair (subject `a::b`): graph and relationship basis, delegation grants in both directions with `verified` (grantor-asserted), lineage attribution, influence and risk sections. `communications` is `not_available`. `422` when `a == b`. Access Kit capability `records.relationship.read` (CLI `aether records relationship`, MCP `record_relationship_get`). |

---

## Error Responses

All endpoints return standard error format:

```json
{
  "error": {
    "code": "INVALID_API_KEY",
    "message": "The provided API key is invalid or expired",
    "status": 401
  }
}
```

Common error codes:
- `400` — `INVALID_REQUEST` — Malformed request body
- `400` — `FEATURE_DISABLED` — Intelligence Graph feature flag not enabled
- `401` — `INVALID_API_KEY` — Missing or invalid API key
- `403` — `FORBIDDEN` — API key lacks required permissions
- `404` — `NOT_FOUND` — Resource not found
- `429` — `RATE_LIMITED` — Too many requests
- `403` — `EXTRACTION_BLOCKED` — Extraction defense triggered (canary or risk score)
- `500` — `INTERNAL_ERROR` — Server error
- `503` — `CIRCUIT_OPEN` — Circuit breaker is open for the requested operation

---

## Model Extraction Defense (v8.3.1)

The extraction defense layer protects ML inference endpoints against model extraction and knowledge distillation attacks. Enabled via `ENABLE_EXTRACTION_DEFENSE=true`.

### Middleware Behavior

When enabled, all `/v1/predict/*` (ML serving API) and `/v1/ml/predict` (backend gateway) requests pass through the defense middleware:

1. **Rate limiting** — dual-axis sliding window (per-API-key + per-IP) with minute/hour/day windows. Exceeding limits returns `429`.
2. **Canary detection** — secret-seed trap inputs detect systematic input-space exploration. Triggers cooldown (`403`).
3. **Pattern analysis** — detects feature sweeps, similarity clustering, uniform probing, bot-like timing.
4. **Risk scoring** — EMA-smoothed score in `[0, 1]` drives response degradation across four tiers.

### Response Perturbation

Responses are modified based on the client's risk tier:

| Tier | Risk Score | Noise Multiplier | Effect |
|------|-----------|-------------------|--------|
| Normal | 0.0 – 0.3 | 1x | Minimal noise, near-original outputs |
| Elevated | 0.3 – 0.6 | 3x | Moderate noise added to probabilities |
| High | 0.6 – 0.8 | 8x | Aggressive noise, top-k clipping |
| Critical | 0.8 – 1.0 | 15x | Maximum degradation, may block |

### Defense Monitoring Endpoints (ML Serving API)

#### `GET /v1/defense/status`

Returns defense layer configuration and state.

```json
{
  "enabled": true,
  "output_noise": true,
  "watermark": true,
  "query_analysis": true,
  "canary_count": 50,
  "tracked_clients": 12
}
```

#### `GET /v1/defense/metrics`

Returns operational metrics snapshot including request counts, block reasons, risk tier distribution, and recent canary triggers.

#### `GET /v1/defense/risk-scores`

Returns current EMA risk scores for all tracked API keys.

#### `GET /v1/defense/canary-triggers`

Returns the last 50 canary detection events with API key (masked), IP, canary ID, and timestamp.

### Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `ENABLE_EXTRACTION_DEFENSE` | `false` | Master switch |
| `ENABLE_OUTPUT_NOISE` | `true` | Enable output perturbation |
| `ENABLE_WATERMARK` | `true` | Enable probabilistic watermarking |
| `ENABLE_QUERY_ANALYSIS` | `true` | Enable pattern detection and risk scoring |
| `WATERMARK_SECRET_KEY` | (default) | Secret for watermark generation (change in production) |
| `CANARY_SECRET_SEED` | (default) | Seed for canary input generation (change in production) |

## Notification Intelligence Service (v8.8.0)

Event-driven multi-channel operator notification pipeline. Ingests intelligence signals from Kafka (anomaly detection, CIS quarantine, agent escalation, ML extraction, governance, commerce approvals), routes them to Slack/Discord/Telegram/Webhook + mobile push (APNs/FCM), and surfaces an operator review queue with RBAC-gated approve/suppress/escalate/annotate actions. Mobile push delivery carries only a redacted projection (decision-log D11) built at notification creation: `push_title`/`push_body`/`push_summary` with amounts and PII replaced by `[redacted]`, plus a routing-only `push_deep_link_class` — raw payload never ships on a push.

### Intelligence Notifications

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/notifications/intelligence` | Emit a new intelligence notification |
| GET | `/v1/notifications/intelligence` | List notifications (filter: `state`, `severity`, `source_topic`) |
| GET | `/v1/notifications/intelligence/{id}` | Get single notification with audit trail |
| GET | `/v1/notifications/intelligence/{id}/audit` | Full append-only audit log |
| PATCH | `/v1/notifications/intelligence/{id}/approve` | Operator approve (propagates to graph) |
| PATCH | `/v1/notifications/intelligence/{id}/suppress` | Operator suppress |
| PATCH | `/v1/notifications/intelligence/{id}/escalate` | Operator escalate (404 for a notification outside `tenantId`) |
| PATCH | `/v1/notifications/intelligence/{id}/annotate` | Add annotation |
| POST | `/v1/notifications/intelligence/{id}/replay` | Re-deliver to all active channels |
| GET | `/v1/notifications/coverage` | Producer-coverage report (honest states; never "healthy" without a declared baseline) |

### Tenant Configuration

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/notifications/config` | Get tenant notification config |
| PUT | `/v1/notifications/config` | Update config (Slack token stored via vault) |

Config carries delivery preferences alongside channel wiring: `quiet_hours` (`{start, end, timezone}`), `timezone` (delivery timezone), `digest` (`{enabled, frequency: daily|weekly, send_time, day}`) and `quiet_hours_exemptions` (`{severities, channels}`) are optional and updated via the same `PUT /v1/notifications/config` surface. On that PUT an omitted field keeps its saved value; an explicit `null` for `quiet_hours`, `digest` or `quiet_hours_exemptions` clears it. A non-IANA `timezone`, an unreadable digest or an unknown exemption is refused with `422` rather than stored and ignored.

Quiet hours are enforced at dispatch time: the delivery worker reads the tenant's current config just before it sends a notification job, a first send or a replay (`payload.source` of `notification` or `notification-replay`). The window is a daily local wall-clock range (`HH:MM`; an end not after the start crosses midnight) in `quiet_hours.timezone`, else `timezone`, else `UTC`, resolved DST-safely through `shared/temporal`. A job inside the window goes back to the queue as `queued` with `next_attempt_at` at the window's end and its attempt count unchanged; nothing is dropped. `P0` notifications and `webhook` deliveries pass through, and so do the severities and channels the tenant lists in `quiet_hours_exemptions` (the two defaults are a floor that cannot be removed). The digest holds `P3` and `info` notifications to a person until the first send time at or after the job was queued (`day`, default Monday, for weekly), in the same zone, then sends them; the same exemptions apply. When quiet hours and the digest both hold a job it waits for the later. A window or digest that cannot be read, or a config that cannot be loaded, holds nothing and is logged. Every gated job records `delivery_decision` (`outcome` held or sent, `reason`, `until`, `zone`, the quiet-hours and digest verdicts, `decided_at`). Other delivery sources (suggestions, rewards) are not gated.

At job creation the policy engine's channel types for the severity are intersected with the tenant's configured channels: a `slack`, `discord`, `telegram` or `webhook` channel gets a job only for the severities the policy routes to its type (P3 and info to Slack only, P2 to Slack and Discord, P0/P1 to all four), and the channel's own filters must also pass; the in-app `notification` channel is not routed by the policy. The notification stores `delivery_routing` (policy channels, selected channels, each suppressed channel with `policy_excludes_channel_for_severity` or `channel_filter`, and an outcome of `queued`, `suppressed`, `already_queued` or `failed`); the delivery intent carries the same record in `metadata.routing`. Duplicate and rate-limited notifications are not stored and are counted in `aether_notifications_suppressed_total{reason}`.

### Inbox & Notification Center

Tenant-scoped notification inbox for the operator console. Reads and archives are idempotent; archived notifications drop out of the unread count.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/notifications/inbox` | List inbox notifications (filters: `unread`, `include_archived`, `limit`, `offset`) |
| GET | `/v1/notifications/inbox/unread-count` | Unread count for the tenant (`{unread: n}`) |
| POST | `/v1/notifications/inbox/read-all` | Mark all notifications read (`{read: n}`) |
| POST | `/v1/notifications/inbox/{notification_id}/read` | Mark a single notification read |
| POST | `/v1/notifications/inbox/{notification_id}/archive` | Archive a notification |

`GET /v1/notifications/inbox` excludes archived rows by default; pass `include_archived=true` to include them.

The tenant shares its inbox. A row with a `recipient_id` is private to that signed-in person: nobody else, and no API key or connected agent, can list, count, read or archive it. The mobile projections show shared rows only.

---

## Geo: places and location policy (`/v1/geo/*`)

Served from the governed location facts the location authority writes (C3,
[LOCATION-FACTS.md](../architecture/LOCATION-FACTS.md)). The old "not
provisioned" stub is retired. Counts are distinct subjects. A place below the
minimum group size reads `suppressed`, never zero, and its members are never
listed. The threshold has a floor per role (network egress 5, commerce 10,
residence or declared address 20). It rises with tenant size, by about 0.1% of
the tenant's located subjects, up to 25. A tenant may raise it but never lower it.

A network-egress place is remembered as already seen (and skipped for an hour)
only after it is stored. An event that arrives before its person resolves, or
is refused, does not hide the same place on that person's next event.

Every geography surface returns a `location_basis` block (`source`,
`selection`, `roles`, `roles_known`, `roles_mixed`, `perspectives`,
`current_presence_asserted: false`, `authoritative_surface: geographic360`),
built by `graph.geo.location_basis`; two figures are comparable only when
their bases match. Cluster geography (`GET /v1/clusters/{cluster_id}/geography`,
optional `role` or `perspective`) counts each member once, at the place
Geographic360 would show as its primary (`canonical_role_priority_then_observation_time`),
or its latest fact of the requested role. The graph `geography` overlay, the
exploration `geo` view and the entity-intelligence `geographic` dimension
declare `source: graph_node_property` with unknown roles; the profile's
location history declares the Gold rollup it reads.

| Method | Path | Notes |
|---|---|---|
| GET | `/v1/geo/summary?level=&geo_id=&window=&role=&basis=&perspective=` | `read`. A bounded `window` uses positive whole days such as `30d`. Omit it or use `lifetime` for all history. `regional_baseline.observed_history` reports observed-presence shares in four equal parts, the prior three shares' mean and variance and the latest change. It is absent or null for current, unbounded, suppressed or truncated data. `association_evidence.infrastructure_jurisdictions` requires jurisdiction and infrastructure on the same fact. `current_authority_coverage` reports suppressed jurisdiction policy and active registered deployment groups only on complete current reads. Explicit hierarchy supports `continent`, `subregion` and `admin_subregion` alongside the existing levels. Suppressed aggregates separate jurisdiction, execution, network and observed presence. The original levels are `global`, `country`, `state`, `metro` or `city` (a metro area is its own level, never a city); `geo_id` (a `geo:` place id) is required below `global`. `basis` is `current` (default: active associations last recorded in the window) or `observed_in_window` (also superseded ones). Returns `entity_count` (distinct subjects with a location association, or `suppressed`), `measure`, `basis`, `roles`, `roles_mixed`, `current_presence_asserted: false`, `subjects_in_multiple_children`, `children` (only buckets at or above `k`, each with `geo_level`), `conversion_rate` and `anomaly_flags` as `null` with `unavailable_metrics`, `suppression {k, suppressed_buckets}`, `truncated` and `source: location_facts`. `perspective` (`residential`, `observed_presence`, `network`, `commercial`, `organizational` or `agent_execution`) counts only that kind of where; with `role`, the role must belong to it. `perspective_subject_counts` gives distinct subjects per perspective in scope (one subject can be in several; small ones read `suppressed`), and `location_basis` declares the source, selection (`every_association` or `single_role_filter`), roles and perspectives counted. |
| GET | `/v1/geo/entities?level=&geo_id=&window=&role=&basis=&limit=&offset=` | `read`. Subjects with a location association in one place, each keyed by `subject_type` and `entity_id` with `association_roles` and `last_recorded_at`. `total` is `suppressed` and the list is empty when the place is below `k`. |
| GET | `/v1/geo/policy` | `read`. The tenant's location policy: `enabled_sources` (default none; `agent_execution` writes only agent subjects), `fine_detail_enabled` (default false) and `suppression_k` raises, plus the available sources, role floors, graph precision (country / region / city) and the consent purpose (`location`). |
| PUT | `/v1/geo/policy` | `consent:manage`. Replaces the policy. Unknown sources or roles are rejected. |
| POST | `/v1/geo/declared` | `write`. Body `{entity_id, country, region?, city?, observed_at?}`. Records a declared address at country / region / city only. Recorded only when the tenant enabled `declared_address` and the subject holds a granted `location` consent; the response gives `recorded` and `reason`. |

## Tenant surfaces (`/v1/tenant-surfaces/*`, WO-15)

Mounted only when `FEATURE_TENANT_SURFACES` is on (on in staging; off in
production until the WO-15 staging pass).

A tenant surface says **where** activity happened: a web storefront, a mobile
app, an API or MCP server, or an offline import. It never decides **who**.
Linking identities, building journeys, aggregating, exporting or training
across two surfaces stays `blocked` until the tenant allows that pair for that
operation. A pair is never implied through a third surface, and a `test`
surface never pairs with a `live` one.

The registry is stored as tenant configuration (`tenant_surface_registries`,
one row per tenant). Saves use compare-and-set on `revision`, so a stale editor
gets `400` and reloads. An identifier claimed by another tenant (indexed in
`tenant_surface_identifier_claims`) or by two of the tenant's own surfaces over
overlapping dates is rejected. A save reserves each new identifier claim
create-only before it writes the registry, so two tenants racing for one
identifier cannot both win; the loser gets `400` and nothing of its save is
kept. The first save of a tenant's registry is create-only too. When the
registry write then loses its compare-and-set, the claims that save reserved
are released, except any the stored registry of the same tenant now holds (a
concurrent save that won adopted it); the winning save also re-asserts its
claims after it writes. Each claim records `asserted_revision`, the revision
of the newest save that created or adopted it; re-asserting only ever raises
it, so an older save finishing late cannot lower it. Claims the new registry no longer
holds are dropped last, by a conditional delete that skips any claim a newer
save adopted meanwhile, so a save that re-adds a just-retired identifier keeps
its claim.

`mapping_version` and `policy_version` are content hashes, so an assignment
or policy result cites exactly the configuration that produced it. Contract:
`packages/shared/contracts/tenant-surface-registry.json`.

| Method | Path | Notes |
|---|---|---|
| GET | `/v1/tenant-surfaces` | `read`. Returns:<ul><li>the surfaces: `tenant_surface_id`, name, kind, environment, state (`proposed`, `confirmed`, `merged` or `retired`) and dated identifiers;</li><li>the pair allowances;</li><li>`revision`, `mapping_version` and `policy_version`;</li><li>the vocabulary.</li></ul> |
| POST | `/v1/tenant-surfaces/proposals` | `admin`. Body `{identifier_type, value, kind, environment?, display_name?}`. Proposes a surface for an observed identifier. An existing claimant wins, and no duplicate is created. Traffic matched to a proposed surface is assigned `proposed` and never dropped. |
| POST | `/v1/tenant-surfaces/{id}/confirm` | `admin`. Confirms a proposed surface, optionally renaming it. |
| POST | `/v1/tenant-surfaces/{id}/rename` | `admin`. |
| POST | `/v1/tenant-surfaces/{id}/identifiers` | `admin`. Body `{identifier_type, value, effective_from?, effective_to?}`. Timestamps need a timezone. |
| POST | `/v1/tenant-surfaces/{id}/merge` | `admin`. Body `{into}`. Moves the identifiers and pair allowances into the target. The source is kept as `merged`. |
| POST | `/v1/tenant-surfaces/{id}/retire` | `admin`. Stops assignment to the surface, drops its pairs and releases its identifier claims. |
| PUT | `/v1/tenant-surfaces/policy/pairs` | `admin`. Body `{surfaces: [s1, s2], operations}`. Operations are `identity_link`, `journey`, `aggregate_metric`, `export` and `model_use`. An empty list removes the pair. |
| GET | `/v1/tenant-surfaces/policy/check?s1=&s2=&operation=` | `read`. `allowed` or `blocked`, with `policy_version`. |
| POST | `/v1/tenant-surfaces/assign` | `read`. A dry run. Body `{identifiers: {type: value}, environment?, at?}`. Returns the `context.tenant_surface` an observation would get: `id`, `status` (`resolved`, `proposed`, `unresolved`, `conflicting` or `unknown`), the matched `rule` and `mapping_version`, plus any conflicting `candidates`. Precedence: provider source account, then app ID, then SDK key, then page host. A request origin is never used. |
| GET | `/v1/tenant-surfaces/{id}/events` | `read`. Population scope "events on S": the count of events whose effective assignment is this surface (`resolved` or `proposed`), optionally within `start`/`end`. Surfaces merged into it, directly or through a chain of merges, are counted with it and listed in `includes_merged`. `count` is exact up to `limit` (default 1000, max 10000); above it `truncated` is true. An unknown surface is 404. |

**Assignment at SDK ingestion.** With the flag on, `/v1/batch` (and its
aliases) and `/v2/batch` add `context.tenant_surface` (`id`, `status`, `rule`,
`mapping_version`) to every accepted event. The field reaches Bronze and the
validated-event topic. Raw values stay as they are. The identifiers read are:

- `sdk_key`: the site bound to the publishable key (`X-Aether-Site`). A secret
  key has no site, so it contributes nothing.
- `page_host`: the host of `context.page.url`.

Each ingestion process caches the registry per tenant for 60 seconds. A save
through these routes clears that process's cache entry; other processes pick
up the change within the TTL. When the registry cannot be read, nothing is
stamped and `tenant_surface_registry_unreadable_total` is incremented, so an
event stays unassigned rather than being assigned wrongly. With the flag off,
events carry no `tenant_surface` and the registry is never read.

**Assignment on the other intake paths (step 2g).** The same contract and
cache stamp two more paths. Each reads the registry once per call.

- Provider pull and webhook records, in the provider bridge, add
  `context.tenant_surface` to the Bronze and outbox payload. They use
  `provider_source_account`, which is the discovered account record's
  `shop_domain` when the record has one and belongs to the tenant. Otherwise it
  is the provider-side account id. The environment is the source account's
  realm (`live` or `test`, from the event or payload context), so a test-mode
  event never lands on a live surface. Analytics rows built from these events
  carry the stamp as SDK events do.
- Agent correlation observations (the WO-13 records) store a `tenant_surface`
  on their `agent_correlation_observations` row. The value comes from the
  account bound for the observation's provider family, whether verified or
  declared, and the binding's realm is the surface environment. A family with
  no bound account, such as Aether MCP task registrations, is `unknown`.

Mobile apps are already covered by the SDK path, because their publishable key
is bound to a site (`X-Aether-Site`). Some paths carry none of the contract's
identifiers and are not stamped:

- agent observability reports (`/v1/observability/agent/events`);
- x402 payment rail observations;
- offline imports.

Metrics carry a `path` label (`sdk`, `provider` or `correlation`).

**Auto-proposal.** When a batch arrives on a bound site key that no surface has
ever held, ingestion proposes a surface for it: state `proposed`, environment
`live`, and kind `mobile_app` for an iOS, Android, React Native or Flutter key,
otherwise `web_storefront`. The tenant then only confirms, renames or merges it.

- A page host is client-reported, so it never creates a surface.
- A retired or merged surface keeps its identifiers, so a retired key is not
  proposed again.
- Each process tries a key once.
- A failed proposal (for example, the key is claimed by another tenant)
  never fails ingestion. It is counted in
  `tenant_surface_proposal_failed_total`, and a later batch tries again.

Events in the batch that triggered the proposal stay `unresolved`. The backfill
job corrects them.

**Backfill and corrections.** `POST /v1/tenant-surfaces/backfill` (`admin`)
enqueues the internal `tenant_surfaces.backfill` job. It re-assigns the
tenant's stored SDK events across full retention under the current
`mapping_version`. There is one job per mapping version, so a repeat request
returns the same job.

`GET /v1/tenant-surfaces/backfill` (`read`) returns:

- the checkpoint: cursor, counts and state;
- the current `mapping_version`;
- `current`, which is true when the checkpoint is complete for that version.

How the job runs:

- It reads Bronze in keyset pages and checkpoints after every page in
  `tenant_surface_backfills`, so a retry resumes where it stopped.
- When the registry changes, the next run starts again from the beginning
  under the new version.
- It recovers identifiers from the stored payload, the same way ingestion read
  them: the bound site from `context.identity_namespace` and the page host.
- It never creates proposals.
- Payloads externalized by compaction are counted, not read.

Bronze stays immutable. When the current registry assigns an event
differently from its effective assignment, the job writes a correction to
`tenant_surface_assignment_corrections`: one row per event, with `current`
and up to 20 earlier values in `history`. Each history entry carries its
`recorded_at` transaction time and its source (`ingestion` or `correction`).
An event's effective assignment is its correction when one exists, otherwise
its ingestion stamp. An unstamped event the registry still cannot place gets
no row.
The job also points the event's analytics row at the corrected surface
(`tenant_surface_source: correction`) and refreshes the tenant's analytics
query cache, so scope filters need no join. A correction to "no surface" writes
`tenant_surface_id: null` explicitly. When a correction already stands but its
analytics row was never updated (the sync failed), the next run rewrites the
row and counts it under `counts.resynced`. When the job corrects an event
whose analytics row is not written yet, the analytics recorder applies the
standing correction as it writes the row (the correction is stored before the
job syncs, and the row before the recorder reads the correction, so whichever
runs second sees the other). Bronze and the correction history are never
changed.

The identity resolver reads the same stamp. Two identities on surfaces the
tenant has not allowed for `identity_link` stay separate, and the decision
records the `cross_surface_restricted` reason code and a `tenant_surface`
evidence block. The check and the surface record are one atomic
compare-and-set per candidate, so concurrent events on mutually blocked
surfaces cannot both join one entity. The resolver also holds a join lease on
every candidate it checks until its merge commits, so other resolutions
cannot add surfaces to any of them in between; a candidate held past the wait,
or merged meanwhile, is dropped as restricted. A `restore_pre_merge_entity`
split clears the restored entity's merge mark. IDENTITY-RESOLUTION describes
the rule.

Projections read an event's effective assignment: its correction when one
exists, otherwise its ingestion stamp. Analytics rows keep the stamp as
`tenant_surface_id` and `tenant_surface_status`, so a projection never reads
Bronze. With the feature on, Profile 360:

- adds a `tenant_surface_activity` dimension to `state`, counting the window's
  events per surface, with `unplaced_events`, `corrected_events` and
  `sample_truncated`. It is `unknown` when no event is placed and `degraded`
  when corrections cannot be read;
- adds `tenantSurfaceId` and `tenantSurfaceStatus` to each `timeline`
  observation.

Episode 360 adds, to each `timeline` episode, the ordered `tenantSurfaces` its
events were on and its `surfaceTransitions` (`from`, `to`, `atEventId`,
`journey`). A transition between a pair the tenant has not allowed for
`journey` is `blocked`, and the episode is marked `crossSurfaceRestricted`;
consumers must not present it as one journey. The episode keeps its recorded
observations. Events with no placed surface are skipped, merged surfaces
count as their target, and the section carries `tenantSurfacePolicyVersion`.
When assignments cannot be read, these fields are null with
`tenantSurfaceReason`.

Relationship 360 `timeline` entries name the observation behind each ledger
mutation (`sourceEventId`, when the ledger row records one) and, with the
feature on, cite its effective `tenantSurfaceId` and `tenantSurfaceStatus`.

Risk 360 `evidence` entries of type `event` cite the same effective
`tenantSurfaceId` and `tenantSurfaceStatus`. Other evidence types are left as
they are.

The WO-13 agent timeline (`/v1/observability/agent/correlation/timeline`, and
the Profile and Agent 360 timeline sections) adds `tenant_surface_id` and
`tenant_surface_status` to each observation and candidate row whose
correlation record was stored with a surface (see step 2g above). The finding
observations built from those rows repeat it in `basis.tenant_surface_id`.
Correlation records keep the surface assigned when they were first stored.

Profile, Episode, Relationship and Risk 360 surface fields, and the WO-13 row
fields, are absent while the feature is off.

## Agent communication (`/v1/agent-communications/*`, WO-15)

Mounted only when `FEATURE_AGENT_COMMUNICATIONS` is on (on in staging; off in
production until the WO-15 staging pass). Observation only: Aether records what agents send to
each other, to tools and through shared resources. It never blocks, relays or
answers a message.

Every message becomes one contract observation
(`shared/agent_communication/contracts.py`, contract `1.0.0`). Capture records
source evidence only:

* **Decode state comes from the payload's shape, not from the reporter.**
  Visible text and JSON are `decoded`. A numeric array is `vector`, `opaque`,
  reason `vector_without_decoder`. Base64-like, hex-like or binary bytes are
  `binary`, `opaque`, reason `unknown_encoding`. A reporter may refine visible
  text to `code` or `math`, or mark the bytes `encrypted`; nothing else it says
  changes the state.
* **A missing body is `not_captured`** with reason `payload_not_supplied`.
* **An oversize body** (over `AGENT_COMMUNICATIONS_MAX_PAYLOAD_BYTES`, default
  256 KiB) keeps its fingerprint but not its bytes, and is recorded
  `not_captured` with reason `outside_capture_coverage`.
* **Every stored observation carries the payload's structural fingerprint:**
  shape, length, entropy and a recurrence hash.

Sender and recipients are resolved through the deployment crosswalk (an exact,
tenant-admin-explicit, two-way binding). The result is one of:

* `resolved`, with `canonical_agent_entity_id` and `binding_ids`;
* `unresolved`, with no guess;
* `not_agent`, for `tool:<name>` recipients;
* `lookup_failed`, when the crosswalk could not be read.

An observation that carries `surface_identifiers` is assigned a tenant surface
on path `agent_communication` when `FEATURE_TENANT_SURFACES` is on.

Metadata and bodies are stored apart:

* `agent_communication_observations` holds the metadata. The first write wins
  per observation id; a repeat is reported as `duplicate`. When a retry
  carries the same body (same `payload_digest`) for a row whose body write was
  lost, the body is stored again and counted in `bodies_restored`.
* `agent_communication_payloads` holds the bodies. How long they are kept is
  the deployment's `AGENT_COMMUNICATIONS_RETENTION_PRESET`: `metadata_only`
  (bodies are never stored), `bodies_7d`, `bodies_30d` (default) or
  `bodies_90d`.
* `agent_communication_interpretations` holds labelled interpretations from
  structural analysis, with the review verdicts people gave them.
* `agent_communication_analyses` holds the latest structural analysis per
  tenant.

All are erased by the `agent_communication_records` DSR component.

Visible natural-language text gets a detected `language` and
`language_confidence` at ingest (script, then a weighted stopword profile).
Too little evidence leaves both unset rather than defaulting. The same text is
checked for covert-text signals while the body is in hand (invisible and
Unicode tag characters, mixed-script words, high-entropy tokens); only the
counts are kept on the row as `covert_signals`, even under `metadata_only`.
No word from the body is stored there.

Structural analysis (`POST .../analysis`) reads the newest 5,000 stored
observations and never opens a body. It produces:

* **payload clusters**: byte-identical payloads (same fingerprint recurrence
  hash) sent by two or more senders or in two or more runs, opaque ones
  included;
* **dark channels**: sender → recipient pairs with three or more messages,
  none decodable (observed, not interpreted);
* **swarms**: `declared_tree` from the run tree (`run_id` / `parent_run_id`
  and delegations), and `inferred` across run trees from payload clusters,
  lockstep timing (within 1 s, three or more times; each message is compared
  with at most 64 neighbours and a pair keeps at most 25 sample refs) or a
  shared resource. A payload cluster, or the agents on one shared resource,
  pairs at most 32 of its senders with each other and links every further
  sender to one of them, so membership stays complete while the pair count
  stays linear; a cluster's refs and lineage are held once. A timing hit cites
  both messages, so the lineage holds an observation of each participant. An
  inferred swarm always names its signals and is a `swarm_inference`
  interpretation, confidence at most 0.6;
* **covert-text** interpretations from the ingest-time signals, confidence at
  most 0.6;
* **language-mix** alerts: runs with more than one detected language;
* **contact assessments**: activity, authority and coverage kept apart for
  each sender → recipient pair. The roster in force is the run's declared
  tree. A message inside a run to an agent outside that tree is
  `off_roster`, authority `denied`, cited with `roster_evidence_ref`
  (`declared_tree:<root run>`) and `initiation_evidence_ref`. Without a run,
  authority is `unknown`. Off-roster contacts increment
  `agent_communication_off_roster_contacts_total` (alert
  `AgentCommunicationOffRosterContact`, severity `info`); nothing is blocked.

Every interpretation is labelled `layer: interpretation`, names its method and
cites the observations it rests on. `evidence_refs` is a display sample of at
most 25; `lineage_refs` lists every observation the interpretation depends on.
A declared swarm's `lineage_refs` are every observation in its run tree. The
analysis record's `cited_observation_ids` is the union of all lineage, and
erasing an observation removes every interpretation whose lineage holds it. A reviewer gives a verdict (`correct`,
`wrong` or `partly`). The next analysis scales that method's confidence by
(correct + ½·partly + 1) / (reviews + 1), keeping the uncalibrated value in
`detail`. A re-analysis never drops a review.

Each stored observation also projects durable graph relationships. Messages
between two resolved canonical Agents give `MESSAGED`, or `DELEGATED_TO` when
the message carries a delegation id. Tool calls give `AGENT_USED_TOOL_OBS`.
Shared-resource writes and reads give `WROTE_RESOURCE` / `READ_RESOURCE`. Each
relationship is one edge per pair, never one per message, and unresolved ends
get none. That holds whatever the mutation gateway's rollout mode: before
writing, the projector claims each edge's idempotency key in
`agent_communication_graph_edges` (atomic insert-if-absent). Only the winning
claim writes the edge, and a failed write releases it for the next message. A
pending claim older than five minutes is treated as abandoned; taking it over
is a conditional update on the exact stale claim read, so of two workers that
saw it only one persists the edge. The ingest
summary reports `edges_existing` and `already_projected` (see
[INTELLIGENCE-GRAPH](../architecture/INTELLIGENCE-GRAPH.md#agent-communication-edges-wo-15)).

In the 360 frames, agent communication is added to the `interactions`
section under `agentToAgent`. It is metadata only; bodies and translations
open only through the audited render route. With `FEATURE_AGENT_COMMUNICATIONS`
off the view is `disabled` and nothing is read, and a failed read is
`unavailable`, never empty. Execution 360 honours the request's `timeRange`:
only the run's messages inside it are shown and cited (an undated message is
left out and marks the view degraded), and an `asOf` or unsatisfiable window
attaches none. The view is read only when the frame runtime
derived an `agent_communication` read authorization for that projection, which
needs the `agent_behavior` permission on the same tenant. Without it the view is
`suppressed`, with no evidence and no claims, and no communication row is
read.

A frame shows only `available` sections, so a view that cites evidence lifts
an `empty`, `missing` or `unknown` target section to the view's state, and a
result with no target section gets one. A `degraded` section stays degraded.
Communication 360 also carries the view in `message_inventory` and
`evidence_trace`. Each view adds one `agent_communication_observed` claim
(`observed`, up to 25 evidence refs) naming the slots it fills: Communication
360 `message_inventory` and `evidence_trace`, and Execution 360
`inputs_outputs` (every step) and `tool_calls` (tool-call steps only). The
claim says what was observed, never meaning, authority or authorship.

* **Agent 360** and **Communication 360** (agent subject): the Agent's peer
  contacts, with messages sent and received per peer, channels, decode states,
  first and last contact, up to five evidence refs and the contact assessment
  from the latest analysis. Also the agent's channels, languages, tool calls and
  the swarms it belongs to. Rows join only through the crosswalk's canonical
  Agent id, which is stored on each row as `sender_agent_entity_id` and
  `recipient_agent_entity_ids`. An unresolved runtime ref never joins.
  Received messages are found within the newest 2,000 observations, and
  `truncated` says when that bound was reached. A historical `timeRange` is
  `unknown`, because only the current read is projected.
* **Execution 360** (`execution` or `workflow_run` subject): the run's
  messages and tool calls by exact `run_id`, in event-time order.
* **Communication 360** (`message` subject, the observation id): source
  evidence metadata, the resolution, whether a body is stored, the cached
  translation languages and the labelled interpretations with their review
  state. `layers.decoded_content` points at the render route.

In aether-web, Agent 360 has an "Agent communication" panel with peers and a
swarm graph (declared trees solid, inferred swarms dashed), and the run evidence
panel lists the run's agent messages. Message detail shows metadata first.
"Show original" and "Show translation" are explicit actions that call the
audited render route. "Translate" spends model budget. A refusal (no
`agent_payload`, no stored body, budget exhausted) is explained, not hidden.

Relationship 360 shows the five communication edges as registered predicates
`AGENT_MESSAGED`, `AGENT_DELEGATED_TO`, `AGENT_WROTE_RESOURCE`,
`AGENT_READ_RESOURCE` and `AGENT_CALLED_TOOL` (family `AGENTIC`, layer A2A).

| Method | Path | Permission and behaviour |
|---|---|---|
| POST | `/v1/agent-communications/observations` | `write`. Body `{reports: [...]}` (1–500). Each report has `observation_id`, `occurred_at` (with a timezone), `sender`, `recipients`, `channel` and `transport`. Optional: `recipient_scope` (default `direct` for one recipient, `group` for more); `run_id`, `parent_run_id`, `delegation_id`, `task_id`; one of `payload_text`, `payload_json` or `payload_base64`; `payload_kind`, `encrypted`; `declared_runtime` / `declared_model` with `declared_source` (validated, but every reported declaration is stored as `runtime_self_report`: a caller cannot claim a stronger source); `resource_ref`, `resource_revision` and `resource_operation` (`write` or `read`; all three required for `shared_resource`); `surface_identifiers`, `environment`. Unknown fields reject the report. Covers MCP and Access Kit reports, an A2A gateway tap and shared-resource reads and writes. Returns `stored`, `duplicate`, `rejected` (`{index, reason}`) and `graph` (per stored observation: `status`, `edges`, `skipped_recipients`). |
| POST | `/v1/agent-communications/otel` | `write`. OpenTelemetry GenAI spans, as an OTLP/JSON `resourceSpans` body or `{spans: [...]}`. An `invoke_agent` span is a direct message to `gen_ai.agent.id`. An `execute_tool` span is a tool call to `tool:<gen_ai.tool.name>`. The sender is the nearest ancestor span in the same batch and the same trace that names an agent; parent lookups are keyed by trace id and span id, because span ids are unique only within a trace. A span without such an ancestor is rejected, not guessed. `run_id` is the trace id. Content is taken only from `gen_ai.input.messages` or `gen_ai.tool.call.arguments` when present. The runtime and model are `runtime_self_report` (`reported_unverified`). Other operations are ignored. |
| POST | `/v1/agent-communications/a2a` | `write`. Body `{envelope, sender, recipient, occurred_at}` with one A2A JSON-RPC `message/send` or `message/stream`. The id is `a2a:<messageId>`, `contextId` becomes `run_id` and `taskId` becomes `task_id`. Text parts are the body. |
| GET | `/v1/agent-communications/observations?run_id=&sender=&channel=&transport=&limit=&offset=` | `agent_behavior`. Newest first by event time (`occurred_at`), not by when the row was stored, on every backend. Caller's tenant only. Returns metadata, fingerprint, resolution and tenant surface, never the body. |
| GET | `/v1/agent-communications/observations/{observation_id}` | `agent_behavior`. One observation, 404 when unknown. |
| GET | `/v1/agent-communications/observations/{observation_id}/payload` | `agent_payload`. The captured body as `payload_base64`, plus `payload_text` for decoded text, labelled `layer: source_evidence`. Every attempt is written to the security audit ledger (`agent_payload_open`) before anything is returned: `allowed`, `blocked` (missing permission, then 403) or `failed` (no body, then 404). A failed audit write fails the open. |
| GET | `/v1/agent-communications/observations/{observation_id}/render?target_language=` | `agent_payload`, audited as `render`. Returns three separate layers. `source_evidence` has the digest, kind, decode state, reason, fingerprint and language, never the bytes. `decoded_content` has the deterministic `decoder_chain` (`base64`, `hex`, `url` (escapes decode to raw bytes, so binary content reaches the next step intact), `gzip` (every member of a multi-member stream, under one shared size cap; trailing bytes that are not a gzip member stop the decode), `deflate`, `jwt_unverified`), `extracted_from` (`mcp_jsonrpc`, `a2a_task` or `otel_genai_span` envelopes), `text`, its detected language and `language_mix`, and `stop_reason` when nothing decodes. It also has the cached `translation` for `target_language` when one exists; render never calls a model. Showing a cached translation records this observation among the translation's `observation_ids` (an atomic set union, so concurrent uses all survive), so erasing this observation's subject also erases the translation. `interpretation` holds labelled interpretations. |
| GET | `/v1/agent-communications/agents/{agent_entity_id}/contacts?limit=` | `agent_behavior`. The Agent 360 view for one canonical Agent: peers, channels, decode states, languages, tool calls, contact assessments and swarms (the same object as `interactions.agentToAgent`). Each peer's `evidenceRefs` (up to 5) are newest first by event time across both directions, so the first is the message behind `lastAt`. `disabled`, `unknown`, `missing`, `degraded` or `available`; never a body. |
| GET | `/v1/agent-communications/runs/{run_id}?limit=` | `agent_behavior`. The Execution 360 view: the run's messages and tool calls by exact `run_id`, in event-time order. |
| GET | `/v1/agent-communications/observations/{observation_id}/detail` | `agent_behavior`. The Communication 360 message view: source evidence metadata, resolution, `bodyStored`, cached translation languages and labelled interpretations. 404 for an unknown or another tenant's id. Never the body. |
| POST | `/v1/agent-communications/analysis` | `agent_behavior`. Runs structural analysis over the newest 5,000 observations, stores the interpretations and replaces the tenant's snapshot. Returns `analysis_run_id`, `swarms`, `dark_channels`, `language_mix`, `contacts`, `stats`, `interpretation_ids`, `cited_observation_ids`, `truncated` and `interpretations_saved`. |
| GET | `/v1/agent-communications/analysis` | `agent_behavior`. The latest snapshot; 404 before the first run. |
| GET | `/v1/agent-communications/interpretations?method=&review_state=&limit=` | `agent_behavior`. Interpretations by confidence. `method` is one of the contract's interpretation methods; `review_state` is `unreviewed`, `correct`, `wrong` or `partly`. |
| POST | `/v1/agent-communications/interpretations/{interpretation_id}/review` | `agent_behavior`. Body `{verdict, note?}` with `verdict` `correct`, `wrong` or `partly`. Appends a review (reviewer, time, note) and sets `review_state`. 404 for another tenant's or an unknown id; 422 for another verdict. |
| POST | `/v1/agent-communications/retention/apply` | `admin`. Deletes bodies older than the retention preset allows, with every cached translation of the same digest, and marks each row `payload_stored: false`, `payload_retention: expired_by_preset`. Honours active legal holds: a hold on `agent_communication_payloads`, or a tenant-wide hold, keeps the body and leaves the row marked as holding it; a hold on `agent_communication_translations` keeps the cached translations. A subject-scoped hold covers every row that names the subject anywhere. Translations are shared by payload digest, so a translation hold covering any observation with that digest (or in the translation's lineage) keeps the translations for all of them. A row whose body expired while its translations were held is marked `translations_pending: true`; every sweep revisits those rows and deletes the translations once no hold covers them. Returns `preset`, `cutoff`, `scanned`, `bodies_deleted`, `translations_deleted`, `bodies_held`, `translations_held`, `legal_holds` (the ids of the holds that kept something) and `complete`. Takes `cursor` and `translation_cursor` (both default 0); an incomplete run returns both, to resume the body pass and the held-translation pass, and a complete
one returns `cursor: null` and `translation_cursor: null`. |
| POST | `/v1/agent-communications/observations/{observation_id}/translate` | `agent_payload`, audited as `translate`. Body `{target_language}` (BCP-47). A literal translation of the decoded text through the model runtime with `AGENT_COMMUNICATIONS_TRANSLATION_MODEL`. It is cached once per (payload digest, target language) and shared by every authorized viewer (`cached: true` on a hit). It is labelled `decoded_content`, `method: translation_model` and `model_version`. It is `uncertain` when the source language was not detected with confidence 0.6 or more. Each call needs the tenant's model entitlement and reserves, meters (`model_runtime_token_usage`, purpose `agent_communication_translation`) and settles the token budget. Errors are `{code}`: 503 `translation_not_configured` or `model_invocation_failed`, 403 `model_not_entitled`, 429 `model_token_budget_exceeded`, 409 `nothing_decoded`. |

The Access Kit (CLI and MCP) names seven of these routes as query capabilities, all metadata `GET`s: `GET /observations` (`communications.observations.list`), `GET /observations/{observation_id}` (`communications.observation.read`), `GET /observations/{observation_id}/detail` (`communications.message.read`), `GET /agents/{agent_entity_id}/contacts` (`communications.contacts.read`), `GET /runs/{run_id}` (`communications.run.read`), `GET /analysis` (`communications.analysis.read`) and `GET /interpretations` (`communications.interpretations.list`). They count against the per-credential Access Kit cap, are audited as Access Kit interactions and are valid for delegated MCP OAuth tokens. The body routes (`/payload`, `/render`, `/translate`), ingest, analysis runs, interpretation review and retention are refused with `403 ACCESS_KIT_CAPABILITY_UNAVAILABLE` when the call is marked as coming from the CLI or MCP.

## AI visibility (`/v1/ai-visibility/*`, WO-16)

Measures how answer engines describe and recommend the caller's tenant, why,
and which fixes would change it (plan:
[AI_VISIBILITY_PHASES](../architecture/plans/AI_VISIBILITY_PHASES.md)). Probe
runs are measurement probes under
[ADR-013](../architecture/decisions/ADR-013-measurement-probes.md): Aether asks
licensed engine and SERP APIs as itself, entitled (`ai_visibility.enabled`),
capped and metered. Nothing here publishes, sends or edits anything outside
Aether; fixes are drafts.

Mounted when `FEATURE_AI_VISIBILITY` is on. Live runs also need
`FEATURE_AI_VISIBILITY_PROBES`, scheduled runs `FEATURE_AI_VISIBILITY_SCHEDULER`
and harness runs `FEATURE_AI_VISIBILITY_HARNESS`. All four are on in staging
and off in production. `GET /v1/capabilities` reports `ai_visibility_enabled`
and `ai_visibility_probes_enabled`. The vocabulary (engines, intents, mention
kinds, crawlers, gap and fix kinds, sources) is
`packages/shared/contracts/ai-visibility-vocabulary.json`.

Caps (environment): `AI_VISIBILITY_MONTHLY_ANSWER_CAP` (5000),
`AI_VISIBILITY_MONTHLY_SPEND_CAP_USD` (250), `AI_VISIBILITY_RUN_ANSWER_CAP`
(2000). A run reserves its estimated answers and spend in a per-tenant monthly
ledger when it is admitted (an atomic compare-and-set), so runs started together
cannot both spend what is left; the unused part is released when the run
finishes, and a crashed run keeps its reservation. A timeout or dropped
connection fails only that answer (`engine_transport_error`, retryable); the
rest of the run and its spend are kept. A run whose question set was edited
after admission is refused at execution (`question_set_changed`) and its
reservation returned. Usage events: `ai_visibility_probe_answer`, `ai_visibility_serp_lookup`
(Google AI Overviews), `ai_visibility_source_lookup` (each paid call of an
Aether-funded source pull), `ai_visibility_harness_run`.

Storage: nine `ai_visibility_*` tables (question sets, facts, probe runs,
answers, site checks, sources, fixes, harness runs, budget ledger), all erased by the
`ai_visibility_records` DSR component. Row ids are scoped to the tenant, so
two tenants can hold the same source, site or fact. Mined questions need a
consent receipt and are redacted before storage; erasing a subject removes
their questions and every answer that copied one, drops the entries of stored run summaries
(`nobody_recommended`, gained / lost / moved) that quote them, and replaces the quoted text of fixes
drafted from them with `[erased]` while keeping each fix's state and history. Source secrets live in the credential broker
and are never returned.

| Method | Path | Permission and behaviour |
|---|---|---|
| GET | `/v1/ai-visibility/vocabulary` | `analytics`. The contract version and vocabulary |
| GET | `/v1/ai-visibility/overview?set_id=&days=` | `analytics`. Visibility 360: `question_sets` (scores, share of voice, changes since the last run), `sources_cited`, `claims`, `site`, `referrals`, `agents`, `gaps`, `fixes`, each `{state: available\|no_data, data}`, and `readiness` (engines, sources, entitlement, monthly budget) |
| GET | `/v1/ai-visibility/question-sets`, `.../{set_id}` | `analytics` |
| POST | `/v1/ai-visibility/question-sets` | `write`. Name, category, brands (one `own`), questions, engines, repeats, cadence, glossary. Duplicate engines or countries plan one cell each; repeated samples use `repeats`. A question can name at most 30 countries. `/generate` never adds the same question twice, even when regenerated comparisons and their variants overlap. With no questions, best-X / vs / alternatives / pricing questions are generated. 409 if the name exists |
| PUT | `/v1/ai-visibility/question-sets/{set_id}` | `write`. Replace at `expected_revision` (409 on a stale revision) |
| POST | `/v1/ai-visibility/question-sets/{set_id}/generate` | `write`. Adds comparison questions and buyer-plain / industry-jargon variants |
| POST | `/v1/ai-visibility/question-sets/{set_id}/mine` | `write`. Buyer questions from `sources` (sales calls, tickets, Reddit, forums, People Also Ask, Search Console). A source without a consent receipt is refused; text is redacted |
| POST | `/v1/ai-visibility/question-sets/tenant-zero` | `admin`. Installs Aether's own question set and facts (optional `engines`). Existing facts are kept; 409 if the set exists |
| GET, PUT | `/v1/ai-visibility/facts` | `analytics` / `write`. The tenant's facts (prices, features, identity) that answers are checked against. Fact patterns are tenant regexes, so only a bounded subset is accepted: at most 10 patterns and 10 wrong patterns per fact, 200 characters, three repeats and eight alternative paths each; no repeat inside a repeat (finite or not), no alternation inside a repeat, no repeated `.`, no lazy repeats, backreferences or lookarounds. Others are refused 422 `fact_pattern_unsafe`. Repeats are compiled possessive (they never give characters back), and matching scans at most 20,000 characters in 500-character windows |
| POST | `/v1/ai-visibility/runs/estimate` | `analytics`. Dry run: plan, answers, cost and budget left. Sends nothing. The plan's size is counted before it is built; a plan over the per-run answer cap is refused with 409 `run_answer_cap_exceeded` (with `answers` and `cap`) |
| POST | `/v1/ai-visibility/runs` | `write` and `FEATURE_AI_VISIBILITY_PROBES`. Admits a run and executes it in the background. Refusals: 403 `not_entitled`, 409 `run_answer_cap_exceeded` / `monthly_answer_cap_exceeded` / `monthly_spend_cap_exceeded`, 422 `unknown_engine`, `engine_not_configured`, `fixture_engine_not_allowed`, `empty_plan`. A refused run is stored as `refused` |
| GET | `/v1/ai-visibility/runs?set_id=`, `.../{run_id}`, `.../{run_id}/answers?engine=` | `analytics` |
| POST, GET | `/v1/ai-visibility/site-checks` | `write` / `analytics`. Crawler access (robots.txt, edge blocks), no-JS content, canonical / noindex / dead / redirected URLs, sitemap, llms.txt, machine-readable pricing. Only the tenant's own brand domains. A crawler blocked only for training (robots.txt or at the edge) is an `info` finding, not a gap. robots.txt wildcards are matched in linear time; robots / googlebot `<meta>` tags are read whatever their attribute order. Each check settles shipped site fixes for that host, but only fixes whose evidence it collected: a page fix needs that page fetched and answering (a dead-URL fix only needs the fetch), an edge-block fix needs that crawler probed |
| POST | `/v1/ai-visibility/third-party/check` | `write`. Freshness of listing pages (G2, Capterra, GitHub and others). The latest result per URL is kept, so a stale listing becomes a `third_party_outdated` gap in `/gaps` and the overview, and a later check settles its shipped correction request |
| POST | `/v1/ai-visibility/claims/trace?run_id=` | `write`. Traces wrong claims to the pages that carry them. The traced pages are stored on each answer that cited them and in the run's claim summary, so the overview shows them and `/gaps` offers a correction request per third-party page |
| GET | `/v1/ai-visibility/sources` | `analytics`. Connection status per source, no secrets |
| POST, DELETE | `/v1/ai-visibility/sources/{source}/connect`, `/v1/ai-visibility/sources/{source}` | `admin`. Tests the credential before storing it in the broker. Sources: Search Console, Bing Webmaster, GA4, PostHog, Ahrefs, Semrush, DataForSEO, SerpAPI (read-only). PostHog only dials PostHog Cloud (`us.posthog.com`, `eu.posthog.com`, `app.posthog.com` over https, no path or port); any other host is refused with `posthog_host_not_allowed`. Google service accounts only exchange tokens with Google's token endpoint; a key file naming another `token_uri` is refused (`service_account_token_uri_not_allowed`) |
| POST | `/v1/ai-visibility/sources/{source}/pull` | `write`. Stores a snapshot. Pulls of Aether-funded sources (SerpAPI, DataForSEO) need `FEATURE_AI_VISIBILITY_PROBES` and the entitlement, count each call as an answer against the caps (reserved before any call, 403 / 409 like a run) and meter `ai_visibility_source_lookup`. Per-call cost: `AI_VISIBILITY_COST_SERPAPI_USD` (0.015), `AI_VISIBILITY_COST_DATAFORSEO_USD` (0.02) |
| GET | `/v1/ai-visibility/referrals?days=` | `analytics`. AI-referred visitors from first-party touchpoints (overall visitors are distinct people across engines; each engine row keeps its own distinct counts). Conversions and revenue come from `canonical_conversions` recorded for each referred person (profile or cluster) after their first AI arrival, credited to that arrival's engine (looked up under the raw profile id, the cluster, and the canonical entity the SDK user id resolves to, where commerce-producer purchases are keyed); touchpoint-flagged conversions count only for people with no canonical conversion, and a foreign-currency conversion without a recorded rate (including legacy rows marked unpriced) adds no revenue (`conversion_sources` gives both counts, unpriced FX conversions and whether the visitor list was capped at 2000). Also crawler and agent visits, and GA4 / PostHog snapshots |
| GET | `/v1/ai-visibility/gaps?set_id=` | `analytics`. Gaps from the latest run (the overview scores every set's latest run together, so wrong-claim and cited-page gaps are kept with several sets) and from each agent and task's latest harness run (a later certified run supersedes an earlier failure; two tasks failing the same step are separate gaps), priced by impact. Answer analysis credits a recommendation to the brand it picks ("Segment over Aether" recommends Segment only) and judges each sentence's facts on their own, ignoring clauses about other tracked brands, so a correct statement elsewhere never hides a wrong one |
| POST | `/v1/ai-visibility/fixes` | `write`. Drafts a fix for a gap (model-drafted when the model runtime is available, with a drafting system prompt and purpose `ai_visibility_fix_draft`; else a template) |
| POST | `/v1/ai-visibility/fixes/{fix_id}/transition` | `write`. `draft` → `approved` / `rejected`; `approved` → `shipped` / `rejected` / `draft`; `regressed` → `draft`. `verified` and `regressed` are recorded only by the next finished run, manual or scheduled (422 if requested): a question fix when the brand is (or is no longer) recommended for its question, a fact correction when the run's claims about its fact are all correct (or wrong again; a correction request to a third-party page is never settled by engine answers). Site fixes are settled by the next site check of their host (the finding is gone, or back; a crawler access fix is matched on its own crawler, so another crawler's block neither hides nor revives it; an edge-block fix is settled only when that crawler was probed on the fix's own page), agent-install fixes by the agent's next harness run that reaches the failed step, and correction requests to a third-party page (stale listings and pages traced as the source of a wrong claim) by the next listing check of that page |
| GET | `/v1/ai-visibility/fixes?state=` | `analytics` |
| POST, GET | `/v1/ai-visibility/harness/runs` | `write` and `FEATURE_AI_VISIBILITY_HARNESS` / `analytics`. Coding-agent certification from a recorded transcript, a docs probe or the deterministic agent. `certified` needs every step through `real_task` and `verify` to pass (a failed `recommend` is reported in `failures` but does not block `certified` or `docs_ready`); each saved run records one `ai_visibility_harness_run` usage event keyed by its `run_id`; the deterministic agent only checks the docs steps, so it reports `docs_ready` and `missing_steps` but never certifies |
| POST | `/v1/ai-visibility/schedule/run-due` | `admin`. Runs the caller's due question sets now. One scheduled run per set and cadence period; a period whose run was refused (no entitlement, engine not configured, cap reached) is retried once the cause is fixed, atomically across schedulers. Runs admitted earlier but never claimed (for example after a restart) are executed first and listed in `resumed`; the background scheduler does the same |

## Work evidence (`/v1/work-evidence/*`, WO-17)

The evidence and accountability record for agent work on the tenant's commerce
payment exceptions (plan:
[WORK_EVIDENCE_PHASES](../architecture/plans/WORK_EVIDENCE_PHASES.md); roles:
[ADR-014](../architecture/decisions/ADR-014-work-evidence.md)). The tenant's
systems execute, approve and pay; Aether records what they report, checks it
against the tenant's own order and payment ledger, and judges scope after the
fact. Grants are recorded, never issued. Nothing here runs an agent, approves a
result, pays, or writes to a tenant system.

Mounted when `FEATURE_WORK_EVIDENCE` is on. Marketplace reads also need
`FEATURE_WORK_EVIDENCE_MARKETPLACE`, and chain checks through the tenant's or
operator's RPC need `FEATURE_WORK_EVIDENCE_CHAIN_CHECKS`. All three are on in
staging and off in production. `GET /v1/capabilities` reports
`work_evidence_enabled` and `work_evidence_marketplace_enabled`. The vocabulary
(exception classes, reason codes, evaluator, scope and review verdicts, verdict
sources, cost grades) is `packages/shared/contracts/work-evidence-vocabulary.json`.

Evaluating a case needs the tenant's `work_evidence.enabled` entitlement and is
metered once per case revision (`work_evidence_case`, source type
`work_evidence_case`), within a monthly allowance (`WORK_EVIDENCE_MONTHLY_CASES`,
500); re-evaluating the same revision is free, in any later month too (a
revision is reserved once, in the month it was first evaluated). If the usage event fails to
reach billing, a retry of the same revision resends it without counting the
revision again; one request at a time holds the delivery (a compare-and-swap
claim with a five-minute lease), so overlapping evaluations bill a revision
once. A material change to
a case drops its stored evaluation, so the scorecard and CSV never show one
revision's result against another. Handling time comes only from
case-tool timestamps (events from any other source are never timed) and is `unknown` without them; a case with an open
interval (reopened and not yet paused or resolved) reports its partial total
with `timing_status: open` and is left out of the baseline comparison until it closes. A cost without a verified
receipt is graded `claimed`. In cost totals a settlement naming a
`source_ref` replaces only the incurred items with that `source_ref`; one
naming none settles its whole group (case, attempt, kind and asset). A refund links a charge (`refund_links_charge`) only when both name the same
provider and payment id. The
evaluator checks a claimed currency against the order's, or the payment's
when the order is the missing reference. The case's packet is the one built for its latest attempt on the current revision; its facts are ordered by time, then provider-qualified identity, so the digest does not depend on ledger order. The export is canonical JSON with a SHA-256 digest
anyone can recompute; a signed summary (HMAC, `WORK_EVIDENCE_SIGNING_KEY`) is
made only when an admin authorizes it for a named audience and purpose
(`signing_unavailable` without a key). Like the scorecard, it reports
acceptance only from attempts on the current revision. Assessment, exports and
scope totals read a case's whole attempt, verdict, event and cost history
(paged, never cut off at a page limit).

Storage: nine `work_evidence_*` tables (cases, grants, attempts, verdicts, case
events, costs, disclosures, marketplace tasks, case meter). The
`work_evidence_records` DSR component replaces a subject's references
(sponsor, requester, reviewer, actor, grantor, authorizer, and a marketplace
task's creator, signing, payout and payer wallets) with `[erased]` and
drops a verdict's note; the case record stays countable. A later replay of a
case, grant or AgenC task keeps those fields `[erased]`. Each scrub is a
compare-and-swap that advances `row_version`, so a writer holding the
pre-erasure row cannot restore it and a concurrent revision is kept. The
subject's user id is also matched as `user:<id>`, the form annotating reviewers
and disclosure authorizers are recorded in. A legal hold for the
subject on any table the component rewrites skips it. Tenant offboarding
deletes every table.

Review verdicts: a case's reviewer decision is the newest `case_tool` verdict
(ordered by instant) for its latest attempt on the current revision; attempts
on a superseded revision are counted as `superseded_attempts`, not as current
acceptance, though their actions still count against the scope gates (over every eligible case, even one with no current-revision attempt yet); an `aether_annotation` counts only when the case tool
recorded none, and rows say which (`review_source`). The scorecard and CSV read
verdicts as recorded now, so a review that arrives after evaluation counts.
Their scope totals are likewise recomputed from the attempts and grants as
recorded now, so actions a replayed attempt adds after evaluation still count.
For a revision with work recorded (evaluated or not) they also follow its
latest current attempt and the case-tool events as recorded now: an attempt
recorded after evaluation, or before the revision's first evaluation, is
counted and replaces any judged one (its review is read; the evaluator verdict, evidence
class and packet digest are left empty, its evidence counts as required but
not present, and `needs_evaluation` is set until the case is re-evaluated; the
coverage gate is not met while any attempted case awaits evaluation,
`denominators.awaiting_evaluation`), and handling time, status and reopenings are
recomputed, so a reopening leaves the minutes comparison until resolved or
closed again (a pause after reopening does not complete it).
Scope: an action taken with no recorded grant is a `no_grant` violation and
counts toward `out_of_scope_actions` (and the zero out-of-scope gate).

| Method | Path | Permission and behaviour |
|---|---|---|
| GET | `/v1/work-evidence/vocabulary` | `analytics`. Contract version and vocabulary |
| GET | `/v1/work-evidence/cases?limit=`, `.../cases/{case_id}` | `analytics`. Cases as recorded, newest first |
| GET | `/v1/work-evidence/cases/{case_id}/evidence` | `analytics`. Case Evidence: `packet` (graded facts, reason codes, missing evidence, contradictions, coverage, difference, digest), per-attempt `evaluation` (current revision only; each attempt is judged against the correlation chain of its own `task_ref`, and an attempt with none has no observed provenance) with its `packet_digest`, and `scope`, `verdicts`, `timing`, `costs`. Computed now; writes nothing |
| GET | `/v1/work-evidence/cases/{case_id}/export` | `analytics`. Canonical JSON export with digest |
| GET | `/v1/work-evidence/report.csv` | `analytics`. One spreadsheet-safe row per case, with `review_verdict` and `review_source` as recorded now |
| GET | `/v1/work-evidence/outcomes?by=&campaign_id=&since=&until=&as_of=` | `analytics`. Accepted and failed cases, their cost and their orders by `harness`, `model`, `agent` or `campaign`. Each case is in one group and each order counts once. Groups are compared only on the same class of case, with at least 20 decided in each. With `as_of`, orders are read as the ledger knew them then; campaign credits are always today's |
| GET | `/v1/work-evidence/scorecard?since=&until=` | `analytics`. Pilot gates (operator minutes ≥30% below baseline, evidence coverage ≥95%, zero out-of-scope or cross-tenant actions), cost per accepted case (spend on every eligible case, so a case revised before a current attempt keeps its costs), accuracy interval, with denominators; `insufficient_evidence` below the minimum sample. The window filters the tenant's whole case history (paged, never capped before filtering), and the CSV export reads every case |
| POST | `/v1/work-evidence/cases/{case_id}/evaluate/estimate` | `analytics`. Whether evaluating would meter (`would_meter`, and a `reason` when not: `no_attempts`, `already_metered`, `monthly_case_allowance_exceeded`), the month's usage and allowance |
| POST | `/v1/work-evidence/cases` | `write`. Open a case or a new revision (`case_id`, `exception_class`, `commerce_order_ref`, `opened_at`). `provider_refs` kinds are `order`, `payment` or `refund` (a charge or payment intent id is a `payment`); another kind is refused |
| POST | `/v1/work-evidence/cases/{case_id}/events` | `write`. Case-tool timestamps (1–200 events) |
| POST | `/v1/work-evidence/grants` | `write`. A grant observed in the tenant's identity system (`grant_conflict` on a changed replay). The first report is insert-if-absent and a revocation is compare-and-swap, so a stale report never undoes a recorded revocation (`grant_contended` 409 if the swap keeps losing a race) |
| POST | `/v1/work-evidence/attempts` | `write`. An agent attempt and its actions from a trusted executor or connector. A replay of the same attempt may fill empty fields and add actions; changing its artifact, case, agent, case revision, grant, deployment, task or trace, or dropping a recorded action, is `attempt_conflict`, as is a replay whose merged record would not be a valid attempt (e.g. a later start with the earlier finish kept); concurrent replays are compare-and-swap, so a report that lost the race is re-checked against the one that won. The artifact fields the evaluator reads (`refs`, `reason_codes`, `exception_class`, `currency`, `difference`) are shape-checked; a malformed artifact is refused at intake |
| POST | `/v1/work-evidence/verdicts` | `write`. A verdict observed in the case tool (`accepted`, `returned`, `escalated`) |
| POST | `/v1/work-evidence/costs` | `write`. A reported cost (`incurred` or `settled`); `asset` is a currency symbol (upper-cased) or a mint / token address (kept as given, since addresses are case-sensitive) |
| POST | `/v1/work-evidence/cases/{case_id}/evaluate` | `write`. Assess and store; `not_entitled`, `no_attempts`, `monthly_case_allowance_exceeded` |
| GET | `/v1/work-evidence/marketplace/tasks?limit=` | `analytics`; needs `FEATURE_WORK_EVIDENCE_MARKETPLACE`. Stored AgenC tasks: `source_ref`, label, freshness, the four roles (task creator, worker agent, signing wallet, payout wallet), settlement (amount normalized only for USDC on Solana; `degraded` without a signature), receipt grade (`verified`, `provider_reported`, `declared`, `missing`) and verification (`claimed`, `verified`, `failed`), and outcome (`linked` to a commerce order, else `unknown`) |
| POST | `/v1/work-evidence/marketplace/agenc/sync` | `write`; needs `FEATURE_WORK_EVIDENCE_MARKETPLACE`. Body `{wallets, source: fixture\|live}`. Reads only tasks created by the tenant's `wallets` (others are counted, never stored), deduplicated by a durable event key (task, status, the whole settlement and the source's `updated_at`, so a corrected mint, payer or destination account is re-checked, not dropped as a duplicate); a task is identified per cluster (`agenc:<mainnet|devnet>:task:<id>`), so the same id on two clusters is two tasks. `live` reads the operator's AgenC indexer (`AGENC_API_BASE`) and is limited to `WORK_EVIDENCE_AGENC_DEMO_TENANTS` (`live_reads_demo_only`). Settlements are checked on Solana through the tenant's or operator's RPC only with `FEATURE_WORK_EVIDENCE_CHAIN_CHECKS`; the check matches the transfer authority (`settlement.payer`, e.g. the escrow PDA) and destination token account (`settlement.destination_token_account`) the source reports, and a settlement reporting neither stays `claimed` (`transfer_accounts_unreported`); a verified receipt notes that the token account's owner is as reported. An unreachable RPC leaves the receipt `claimed` for the next sync. A task with a malformed amount counts as `invalid`. A snapshot older (by the source's `updated_at`) than the stored task counts as `stale` and is not stored; each store is a compare-and-swap (`task_contended` 409 under sustained contention). Read-only: Aether never posts, claims, approves or pays a task |
| GET | `/v1/work-evidence/agents/{agent_ref}/attempts`, `.../runs/{run_id}/attempts` | `analytics`. The Agent 360 / Execution 360 view: attempts joined by exact `agent_ref`, given as the runtime id or as `agent:<id>` (both are matched) (or the run's `task_ref` / `trace_id`), the newest 200 by start time (`truncated` when more exist; `scanCapped` when over 5,000 were matched), each with its case, state, action count, artifact digest and the case tool's verdict (an observed verdict outranks an annotation), plus a `tally` and `acceptedShare` of reviewed attempts. `empty` when none |
| POST | `/v1/work-evidence/interfaces/{interface}/map` | `analytics`. Body `{record, include_content}`. Maps one external record into work-evidence shape and stores nothing: `otel_genai` (OpenTelemetry GenAI spans → attempt with its `trace_id`, tool actions, `calls` (one per model call: requested and returned model, provider, response ID, end reason, tokens), token cost with totals `by_operation` and the cached and reasoning `parts` of the input and output (each model call counts once, by span ID and response ID; an agent span is a summary used only when no call reports that token kind, and a kind nobody reports is `null`); prompt, response and tool-argument content dropped and counted unless `include_content`, which returns it with structured OTLP `arrayValue` / `kvlistValue` attributes decoded to JSON; one batch is one attempt, so spans from more than one trace or invoking more than one agent are `unreadable_record`), `x402_v2` (V2 `PAYMENT-REQUIRED` / `PAYMENT-SIGNATURE` / `PAYMENT-RESPONSE` and legacy `X-PAYMENT` headers → a payment observation and a settlement cost `claimed`, `provider_reported` or `failed`; signatures never returned), `a2a_agent_card` (Agent Card → `declared` identity claim; task → attempt fields with `a2a:task` / `a2a:context` transport refs and digested artifacts), `erc8004` (registration → `erc8004:eip155:<chain>:<registry>:<agentId>` external reference; feedback → a source-qualified signal with `aether_score: null`, whose `agent_ref` is the identity registration's reference and whose `source` is the reputation registry). `unknown_interface` 404, `unreadable_record` 422 |
| POST | `/v1/work-evidence/verdicts/annotate` | `admin` and a named user. The caller's own verdict, kept as an `aether_annotation` attributed to them, stamped with the server's time (a caller `at` or `verdict_id` is ignored) |
| POST | `/v1/work-evidence/cases/{case_id}/disclosures` | `admin` and a named user. Authorize and sign a minimal summary for one audience and purpose |

### Agent economics (`/v1/work-evidence/economics/*`)

Whether an agent team earns what it spends, worked out from records the tenant
reports. Needs `FEATURE_WORK_EVIDENCE_ECONOMICS` and the tenant's id on
`WORK_EVIDENCE_ECONOMICS_TENANTS`. Without either, every route answers 404. An
empty list admits nobody. Nothing here pays, signs a transaction, blocks or revokes.

Reads need `analytics` and share one window: `start`, `periods`, `days`, `unit`,
`decimals`, `known_at` (what was known then) and `sample` (a synthetic scenario).
A scope is `mandate/{id}`, `actor/{id}`, `org/{id}` or `group/{id}`. Amounts are
whole numbers of the smallest unit, sent as strings. Only final money from a payer
recorded as independent counts as earned. A gap gives `unknown` with its reason.
A tenant that recorded a right to reconcile and ended it gets 403 `rights_ended`
on every reading, including one for an earlier `known_at` and a kept result.

| Method | Path | Authorization and behavior |
|---|---|---|
| GET | `/v1/work-evidence/economics/reference` | `analytics`. Record kinds, gap codes, samples and what each payment standard can and cannot show |
| GET | `/v1/work-evidence/economics/overview` | `analytics`. Every scope by period: money by source, costs by kind, the answer and its gaps. A hire is the buyer's expense when it is billed and the supplier's income when it is paid. A group is read only when a provider reported or verified its record. An actor split by organization is named `actor/<actor> @ <organization>`, with spaces |
| GET | `/v1/work-evidence/economics/lenses/{operator\|seller\|buyer\|platform}?scope=` | `analytics`. One scope for a team that runs agents, a seller, a buyer, or a wallet platform. `operator` has the earned cost ratio and a stricter checklist. `platform` names permissions that ended and are still open on an account |
| GET | `/v1/work-evidence/economics/explain?operation=` | `analytics`. The trail behind one amount: authority, account, order, payer, reports, refunds and who chose it |
| GET | `/v1/work-evidence/economics/next-evidence?scope=` | `analytics`. The missing records that would settle the most, each with what every answer would lead to |
| POST | `/v1/work-evidence/economics/stress` | `analytics`. Up to 10 changes (`lose_payer`, `sponsor_leaves`, `cost_change`, `receipts_change`, `supplier_change`). Stores nothing |
| GET | `/v1/work-evidence/economics/compare?scope=&then=` | `analytics`. The answer as known then and now, and the records that changed it |
| GET | `/v1/work-evidence/economics/{orders\|money\|accounts\|signals}` | `analytics`. Orders and subcontracts; limits and what broke them, balances, credits and bills; roles on each account and agent moves; patterns for a person to review. An order's `net` is null when a part refund of a payment for several orders does not say which order it was for. Every read has `freshness`: `out_of_date` when a source it rests on went quiet, since when, and for which periods. `signals` includes looser spending rules, the review of each signal, and `settled` reviews whose signal is gone. The seller view lists `shared_payers`: one account that paid for several customers |
| POST | `/v1/work-evidence/economics/reviews`, `.../reviews/close` | `write` and a named user. Start a review of a `signal_id` the records raise now, or close it with an `outcome`: `explained`, `records_fixed` or `loss_confirmed`. Sending the same one again changes nothing. A possible duplicate charge also opens a payment case |
| GET | `/v1/work-evidence/economics/shares`, `.../shares/{share_id}` | `analytics`. Agreements to look at orders with another tenant, and both sides of the orders that both named. The second answers 409 `share_not_open` unless both halves stand now, both tenants have the feature, and both may still read their own records |
| POST | `/v1/work-evidence/economics/shares`, `.../shares/read`, `.../shares/answer`, `.../shares/confirm` | `admin` and a named user. Offer `orders` (shared reference to own order) for a one-time code that lasts 7 days, read what a code offers, answer it with your own orders, and confirm who answered. Nothing shows before the last step. Every code that cannot be used gets the same 404 |
| POST | `/v1/work-evidence/economics/shares/end` | `write` and a named user. Either side, alone and at once. The notification center tells a workspace when the other side answered, confirmed or ended, and a week before the date passes. It names no company |
| GET | `/v1/work-evidence/economics/methods?scope=` | `analytics`. What a registry, a chain, a balance and a money-in check would have said about the last period, next to this ledger, and the study measures |
| GET | `/v1/work-evidence/economics/minimum-data` | `analytics`. Leaves out one group of fields at a time and counts the answers kept, lost and wrong. Also with names replaced by tokens, and after withdrawals. Reads up to 60 permissions |
| GET | `/v1/work-evidence/economics/counts` | `analytics`. Registry steps, jobs per payment, accepted work with no address and days to reconcile, each with its total |
| GET | `/v1/work-evidence/economics/agents/{agent_ref}`, `.../tasks/{task_ref}`, `.../cases/{case_id}` | `analytics`. The records that name this exact agent, task or case |
| GET | `/v1/work-evidence/economics/records`, `.../export`, `.../export.csv` | `analytics`. Records as reported, and exports with their digests |
| POST | `/v1/work-evidence/economics/records` | `write`. Report up to 500 records. The same record again changes nothing. A changed one needs `correction_reason` and becomes a new revision; without it the answer is `record_conflict`. A reason can also restore an earlier value |
| POST | `/v1/work-evidence/economics/records/csv` | `write`. The same records from a CSV file of one kind, up to 500 rows. `dry_run` is on by default. One unreadable row stores nothing |
| POST | `/v1/work-evidence/economics/intake` | `write`. Turns grants, attempts, case costs, AI calls, order payments, x402 receipts and the linked accounts of agents that have a permission on record into records, on exact ids only. `dry_run` is on by default. Each skipped source has a reason. `restated` counts stored costs that a newer figure replaces, such as an AI call that a case cost now reports or a cost corrected to zero: they become estimates, which never count as spending. A record you withdrew, or one older than the retention you set, does not come in again; a permission still in force does. When a source changes what it says, your own additions stay, except a split or a rate given for the old amount. A record they no longer fit is skipped as `needs_review`. After the first stored run, the daily worker repeats it. `doubted` counts stored payments that their source no longer confirms: they become claims, which are never counted as earned |
| POST | `/v1/work-evidence/economics/records/withdraw` | `write`. Empty a record in every revision, and every kept result that used it. A replay cannot restore it |
| GET, POST | `/v1/work-evidence/economics/snapshots` | `analytics` to list, `write` to keep a result (entitled, metered once). If a record behind it is taken out meanwhile, nothing is kept or metered, and the answer is `409 records_changed`. A result that is out of date is not kept: `409 out_of_date` |
| GET | `/v1/work-evidence/economics/snapshots/{snapshot_id}` | `analytics`. Works the kept result out again: `matches`, `differs` or `cannot_rebuild` |
| POST | `/v1/work-evidence/economics/export/signed` | `admin` and a named user. Signed totals for an organization or group, for one reader and purpose. No person or customer is named. An out of date result is refused |
| GET | `/v1/work-evidence/economics/casebook`, `.../casebook/{shared-wallet\|cross-chain}` | `analytics`. Two worked examples |
| POST | `/v1/work-evidence/economics/sources/compare` | `analytics`. LayerZero packets against Dune rows, sent as `dune` or named by `source_tag` from a run this tenant already landed. Stores nothing |
| GET, POST | `/v1/work-evidence/economics/pilot`, `.../pilot/{gates\|scorecard}` | `analytics`. Study questions, controls and release gates. Approves nothing |
| GET | `/v1/work-evidence/economics/diagnostics` | `analytics`. Counts and codes only, with reporting delay, quiet sources and how many kept results still match. Kyber reads this one for an open tenant |

## Agent work and choices

Reads over agents' own events. They observe and never act, and a missing record is
answered as `unknown`, `partial` or `ambiguous`. An answer with gaps has `owners`:
who can close each gap (`agent_team`, `workspace_admin`, `source_owner`, `caller`,
`time` or `aether`) and the next step.

| Method | Path | Permission and answer |
|---|---|---|
| GET | `/v1/agent/agents/work?by=&ref=&version=&before=` | `agent:manage`. The runs behind one `run`, `task`, `action`, `event`, `object`, `payment`, `agent`, `model` or `person`, by exact reference. A payment is found only where the agent's task or outcome event named it. With `next_before` in the answer older records are unread, also when `runs` is empty (`partial`). Somebody who may not read people gets `withheld` instead of names and cannot look up a person |
| GET | `/v1/agent/agents/work/events/{event_id}/made-from` | `agent:manage`. Everything stored that was made from one event, each `current`, `waiting`, `deleted` or `sealed`. The tables are listed in `config/agent_derived_records.yaml` |
| GET | `/v1/choice360/patterns/{about}` | `agent:manage`; needs `CHOICE360_ENABLED`. `selection`, `instructions`, `corrections`, `dependencies`, `commitments` or `assignments` (how many people the agents worked for, and which agents they share) |
| POST | `/v1/observability/agent/correlation/tasks/hand-off` | `write`. Passes a registered task to an agent in another client (`correlation_token`, `to_platform`, `to_agent_ref`, `kind`: `continue`, `fork` or `delegate`). Each task keeps its own person and grant |
| GET, PUT | `/v1/observed-models/{namespace}` | `read`, `write`. What a model's own list said about `id` at a moment (`at`), and a workspace's private list. A private list is never sent anywhere, and `complete: true` closes the models it leaves out |
| POST | `/v1/social360/propagation/relationship` | `analytics` and `derivatives:read`, with the propagation switch and entitlement. Two members before, during and after their relationship, over periods of the same length. What began after `window_end` is left out |
| GET | `/v1/social360/content/{content_id}` | `analytics`. The versions of one post, and which version each view, click or share met. Accounts are counted, never named |
| POST | `/v1/experiments/{experiment_id}/analyze` | Compares the groups of a test that somebody else ran. The people sent are read once and not kept. `claim` says whether the difference may be called an effect of the test, and if not, why. A test's own `statistical_significance_threshold` counts when it is stricter than 0.05; `significance_threshold` in the answer is the one used. A test that assigned whole groups needs a `group` on every assignment |

## Trading observability (WO-18)

Reported trading done elsewhere, by people and the agents acting for them
(plan: [TRADING_OBSERVABILITY_PHASES](../architecture/plans/TRADING_OBSERVABILITY_PHASES.md);
contract: [TRADING_OBSERVABILITY](source-of-truth/TRADING_OBSERVABILITY.md);
decision: [ADR-015](../architecture/decisions/ADR-015-trading-observability.md)).
Aether never trades, signs, protects orders or moves funds; every observation
carries `execution_by_aether: false` and intake refuses execution and secret
fields. Amounts and results are as reported.

Mounted when `FEATURE_TRADING_OBSERVABILITY` is on; intake also needs
`AGENTIC_OBSERVABILITY_ENABLED` and `AGENTIC_EXTERNAL_ACCOUNTS_ENABLED`. Label
routes need `FEATURE_TRADING_PLATFORM_LABELS`. Both flags are on in staging and
off in production. `GET /v1/capabilities` reports
`trading_observability_enabled` and `trading_platform_labels_enabled`. Each
human actor or principal needs a `financial_activity` consent receipt (plus
`web3` for web3 activity); agents need none. A report about a subject whose
erasure was submitted at or after its observed time is refused
(`consent_denied`, reason `subject_erased`), so a provider replaying an old
report cannot undo an erasure.

A `review` that names `checklist: "seven_gate"` must report all seven gates
(`authority`, `sell_simulation`, `liquidity`, `concentration`,
`creator_history`, `final_quote`, `freshness`); one left out counts as
`missing`. A missing or unknown creator history lets an approval stand only
with explicit `sizing: "reduced"` (optional `size_fraction` 0–1; null means omitted); it never
waives a failing or timed-out gate. A gate that reports a pass on the wrong
side of its own `threshold` (per its `comparison`, `at_most` or `at_least`)
counts as failing; with `comparison` set, `value` and `threshold` must be
finite decimals or the report is `invalid`. Every reported amount has at most 40 significant
digits within 1E-40..1E+40, or the report is `invalid`. An `order` reports its protection (a broker-held stop with
its `stop_order_id`, an intended stop only, or none); one that says
`protection_required` without a broker-held stop is `inconsistent`. These are
checks of what was reported; Aether runs no gate and protects no order.

| Method | Path | Notes |
|---|---|---|
| POST | `/v1/observability/external-accounts/trading-observations` | `write`. One observation (15 kinds). 201 accepted, 200 duplicate (same digest), 409 conflict, 403 consent denied, 422 invalid (including an `observed_at` offset beyond ±14:00) |
| POST | `/v1/observability/external-accounts/trading-observations/batch` | `write`. `{observations}` with 1–100 items; per-item results and counts |
| GET | `/v1/observability/external-accounts/trading-observations/coverage?days=1..90` | `read`. Per provider: outcome rates and unknown/ambiguous route steps, each with numerator and denominator; data age; label feed states and failed pulls |
| GET | `/v1/profile/{entity_id}/trading-activity` | `read`. Up to 50 reports as actor, owner or principal; state `available`, `empty`, `suppressed` or `unavailable` |
| GET | `/v1/profile/{entity_id}/agent/trading` | `read`. An agent's decisions, strategies, desk roles, principals, route platforms and counts (inconsistent reviews and orders, order protection per mode); Agent 360 composes it as `profile.trading` |
| GET | `/v1/profile/{entity_id}/trading-reconciliation?portfolio_id=&from=&to=` | `read`. Reported orders (per provider, portfolio, order id and mode; newest report wins) reconciled with the same-mode fills naming them over an optional window (ISO-8601 instants with a timezone, both exclusive; 422 otherwise): quantity against filled and fees by asset (summed exactly; an amount stored beyond the bound makes `filled_quantity` null with `amounts_indeterminate` and adds its mode to `fees_incomplete_modes`), the protective stop and its order id (a string), and named issues (`overfilled`, `status_says_filled_but_fills_short`, `fills_complete_but_status_open`, `fills_in_another_mode`, `protection_missing`); fills naming no reported order are `orphan_fills`. Modes never summed; consent rechecked per row; orders with issues first, then newest by reported instant; up to 500 orders |
| GET | `/v1/web3/trading-platforms?q=&limit=` | `read`, labels flag. Visible labels and each source's state |
| POST | `/v1/web3/classify/trading-platform` | `read` (read-semantic POST), labels flag. `{step}` or `{route}` of up to 16 steps; `known`, `unknown` or `ambiguous`; 422 for an invalid step (e.g. a chain that is not a name or numeric ID) |
| PUT | `/v1/web3/trading-platforms/registry` | `write`, labels flag. Tenant registry rows (1–1,000 per call, 10,000 in all); 422 for a row with a wrong-typed column (`aliases`/`hostnames` must be text or a list) |
| GET, PUT | `/v1/integrations/connectors/dune/platform-feed` | `read` / `write`, labels flag. The tenant's private Dune label queries (up to 10; saving needs `authorize_private_labels`) |
| POST | `/v1/integrations/connectors/dune/platform-feed/{refresh,schedule,rollback,revoke}` | `write`, labels flag. Pull now (`grant_inactive` and nothing pulled unless the grant holds); start or stop the hourly schedule; restore a query's previous snapshot (schedule stopped); revoke the grant, which also stops the hourly schedule |
| PUT, POST | `/v1/admin/trading-platforms/olympus-feed`, `.../olympus-feed/refresh`, `.../olympus-feed/grants/{tenant_id}` | Kyber operator. The shared Olympus Labs label feed (allowlisted query ids) and per-tenant grants |

`GET /v1/profile/{id}/trading-profile` adds `activity` (the trading activity
read) when the flag is on. The Access Kit names the six reads (`trading.*`)
and no trading write. The hourly label refresh runs only while both
`FEATURE_TRADING_OBSERVABILITY` and `FEATURE_TRADING_PLATFORM_LABELS` are on,
and a tenant registry at its 10,000-row cap still accepts corrections to
labels it already holds.

## Kyber cross-tenant entities (`/v1/kyber/graph/entities/*`)

Operators holding `kyber.graph.entities.cross_tenant.read` (D3, no tenant scope)
search and open any tenant's entities; every search and view is recorded in
History (the governance audit ledger).

| Method | Path | Purpose |
|---|---|---|
| GET | `/v1/kyber/graph/entities/search?q=&limit=` | Entities whose id or name-like property contains `q`, across every tenant: `{results: [{tenant_id, vertex_id, vertex_type, display, matched_on}], result_count, tenant_count, tenants_searched, scanned, truncated}`. Walks tenants one at a time with tenant-scoped graph reads (never a whole-graph page filtered afterwards), bounded in total; a cut walk reports `truncated` with `scanned`. |
| GET | `/v1/kyber/graph/entities/{tenant_id}/{vertex_id}` | One tenant's entity, its properties and same-tenant neighbours; `found: false` when absent |

## Governed reads (`/v1/governed-reads/*`, WO-09)

Tenant reads over existing authorities. Each needs `read`, takes the tenant from
the credential, passes the WO-01 rights gate for its scope
(`RIGHTS_PROJECTION_READ_ROLLOUT`: `shadow` records the decision beside the read,
`enforce` refuses with `403 rights_restricted` before it), is a named Access Kit
capability (CLI `aether governed ...`, MCP `governed_*`, Node `access.governed.*`;
delegated OAuth included), and returns `{read, state, limitations, ...}`: a part
that cannot be read makes the answer `degraded` with the reason, never an empty
list.

| Method | Path | Returns |
|---|---|---|
| GET | `/v1/governed-reads/sources` | Every SDK app (readiness chain) and provider connection: kind, id, state, last evidence time; `not_healthy` count; readiness `blocking_reasons` |
| GET | `/v1/governed-reads/sources/{connection_id}` | One provider connection and its health report. Credential references and configuration values are never returned (`config_keys` only). `404` for another tenant's connection |
| GET | `/v1/governed-reads/coverage` | Per product 360 surface that is not ready: missing required slots, unmeasured authorities, blocking reason; readiness stages that are not ready |
| GET | `/v1/governed-reads/lineage/agents/{agent_id}` | The agent's lineage node, ancestors and direct children (sub-agents, `orchestrator/child`) from the lineage fold, with its disclosure; `unknown` for an agent outside the fold |
| GET | `/v1/governed-reads/graph/changes?subject_id=&since_offset=&limit=` | Mutation ledger rows for one graph subject: its own node mutations and every edge write or revocation with it at either endpoint (offset, operation, actor kind, times, structural keys such as edge type and endpoints), never fact properties; `next_since_offset` pages forward (`limit` at most 200). Without `agent_behavior`, rows for agent communication edges and `SharedResource` vertices are withheld and `limitations` carries `agent_communication_withheld` |

## Kyber graph history (`/v1/kyber/graph-history/*`)

Operator only (`require_kyber_operator`). Whether each tenant's graph history is
the truth its projection serves. Responses carry digests, counts and states,
never graph payloads. See `docs/architecture/GRAPH-HISTORY.md`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/v1/kyber/graph-history` | Fleet: `{tenants: [{tenant_id, promoted, promoted_at, failed_after_promotion, last_run_at, last_run_passed, consecutive_failures, truncated}], totals: {tenants, promoted, failing, failed_after_promotion}}`, failures after promotion first |
| GET | `/v1/kyber/graph-history/tenants/{tenant_id}` | One tenant: `gateway {global_mode, effective_mode, auto_enforce_on_parity}`, `last_parity`, `promotion`, `checkpoints`, `checkpoint_read_error`, `ready`, `blocking` |
| POST | `/v1/kyber/graph-history/tenants/{tenant_id}/parity` | 202: queue a `graph.history_parity` job for the tenant through the durable jobs platform |

## Kyber ML Admin (v8.9.0)

Operator command center for ML model registry, artifact management, feature contracts, drift monitoring, and readiness gating. All endpoints require `admin` permission.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/admin/kyber/ml/overview` | ML subsystem health summary — registry status, drift alerts, prediction volume, security posture |
| GET | `/v1/admin/kyber/ml/models` | List all registered ML models with version, status, and metadata |
| GET | `/v1/admin/kyber/ml/models/{model_id}` | Full model record — feature contracts, artifact lineage, serving config |
| GET | `/v1/admin/kyber/ml/artifacts` | List all training artifacts across all models |
| GET | `/v1/admin/kyber/ml/artifacts/{model_id}` | Artifacts for a specific model |
| GET | `/v1/admin/kyber/ml/features` | Feature contract registry — schema, validation rules, drift thresholds |
| GET | `/v1/admin/kyber/ml/drift` | Drift report — PSI scores, feature-level alerts, trend window |
| GET | `/v1/admin/kyber/ml/predictions/summary` | Prediction volume, latency, error rate, top model usage |
| GET | `/v1/admin/kyber/ml/security` | ML extraction defense status — watermark state, canary alerts, adversarial risk |
| GET | `/v1/admin/kyber/ml/readiness` | Production readiness gate — registry coverage, drift gates, security gates |
| GET | `/v1/admin/kyber/ml/alerts` | Active ML alert conditions derived from live monitoring state (block rate, freshness, model load) |
| GET | `/v1/admin/kyber/ml/audit` | Promotion and rollback audit trail; reads `promotion_audit.jsonl`, falls back to artifact metadata |
| GET | `/v1/admin/kyber/ml/models/{model_id}/rollback-eligibility` | Check whether a model can be rolled back and to which prior artifact version |
| GET | `/v1/admin/kyber/ml/models/{model_id}/training-history` | Training run history derived from artifact metadata |

---

## Dune Feeder Admin — Scheduled Polling (v8.9.0)

Manage automated Dune query polling schedules per tenant. All endpoints require `admin` permission.

Every ingest (`POST /v1/admin/dune-feeder/ingest`, manual or scheduled) resolves rights for `dune:<source_tag>` in the scope that will own the rows: a tenant's own grant (tenant lake use) for a tenant scope, or an Olympus grant (Olympus baseline use) under the reserved `olympus` scope for a global ingest by a Kyber operator. First use without a grant answers 403 `dune_source_grant_required`; a source already fed in that scope continues as legacy (`unclassified`, tenant-lake-only). Rows carry `owner_scope`, `source_rights` and a matching `license_status`.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/admin/dune-feeder/schedule` | Create a new scheduled Dune query polling config |
| GET | `/v1/admin/dune-feeder/schedule` | List all schedules for the tenant |
| GET | `/v1/admin/dune-feeder/schedule/{schedule_id}` | Get a single schedule config |
| DELETE | `/v1/admin/dune-feeder/schedule/{schedule_id}` | Delete a schedule |
| POST | `/v1/admin/dune-feeder/schedule/{schedule_id}/run` | Trigger an immediate manual run of a schedule |

**Required fields for create:** `query_id`, `query_name`, `source_tag`, `domain`, `cron_expression`

**Domains:** `onchain`, `governance`, `market`, `social`, `identity`, `tradfi`

Run results report `ok`, `skipped` (local mode, or `credential unavailable`), or `error`; an error detail carries only the exception class and, for HTTP failures, the status code.

**Required env var:**

| Env var | Description | Values |
|---------|-------------|--------|
| `DUNE_BACKEND` | Activates the Dune polling scheduler. When unset or empty the worker runs in no-op mode (logs intent, no external API calls). Set in staging/prod. | `s3` \| `postgres` \| `clickhouse` |
| `DUNE_API_KEY` | Platform Dune Analytics API key, used only for platform-owned schedules. Tenant schedules resolve `api_key_ref` from the tenant's credential store and never fall back to this key. | string |

---

## Suggestion Intelligence (v8.10.0)

Proactive AI-driven suggestions for operators and tenants — surfaces actionable insights from graph health, data quality, governance, profile 360, SDK health/drift, and notification patterns. Suggestions have a full lifecycle (created → approved/rejected/executed → outcome), RBAC-gated approve/suppress/execute actions, and a Kyber cross-tenant operator view.

### Tenant Suggestion Routes (`/v1/suggestions`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/suggestions` | List suggestions for the authenticated tenant (filter: `status`, `category`, `severity`) |
| POST | `/v1/suggestions` | Create a suggestion (operator-only) |
| POST | `/v1/suggestions/query` | Advanced query with dimension and category filters |
| GET | `/v1/suggestions/summary` | Summary counts by status, category, and severity |
| GET | `/v1/suggestions/review-queue` | Suggestions awaiting operator review (`pending` status, sorted by priority) |
| GET | `/v1/suggestions/{suggestion_id}` | Get a single suggestion with full context |
| GET | `/v1/suggestions/{suggestion_id}/audit` | Append-only audit log for a suggestion |
| POST | `/v1/suggestions/{suggestion_id}/approve` | Approve a suggestion (requires `suggestions:approve`) |
| POST | `/v1/suggestions/{suggestion_id}/reject` | Reject with reason |
| POST | `/v1/suggestions/{suggestion_id}/suppress` | Suppress (mute) a suggestion type for this tenant |
| POST | `/v1/suggestions/{suggestion_id}/execute` | Execute the suggested action directly |
| POST | `/v1/suggestions/{suggestion_id}/deliver` | Deliver via notification channel |
| POST | `/v1/suggestions/{suggestion_id}/outcome` | Record observed outcome after execution |
| POST | `/v1/suggestions/{suggestion_id}/compensate` | Record a request to reverse an executed, delivered, or failed suggestion (requires `admin`); marks `effect_state` and emits an event, it does not undo anything itself |

Lifecycle guarantees on these routes:

- The reviewer recorded on approve, reject, suppress, and execute is the authenticated principal. A client-supplied `actor_id` is ignored.
- `expires_at` must be an ISO 8601 timestamp. Approve, execute, and deliver on a past-due suggestion move it to `expired` and return 400.
- `POST /v1/suggestions` accepts an optional `idempotency_key` (1-128 characters). The same key from the same principal with the same content returns the original suggestion; the same key with different content returns 409. Without a key every call creates a new suggestion.
- `audience` is `tenant_staff` (default) or `end_user`. End-user suggestions require `consent_subject_id` and are delivered only when the consent owner reports a grant for the purpose; otherwise delivery is held, audited, and `effect_state` is `blocked_consent`.
- `effect_state` reports what is known about the effect: `none`, `pending_receipt`, `confirmed`, `unverified`, `blocked_consent`, `failed`, or `compensation_requested`.
- State transitions are compare-and-set on status. Of two concurrent approvals, one succeeds and the other gets 409 or 400.

### Kyber Admin Routes (`/v1/admin/kyber/suggestions`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/admin/kyber/suggestions` | Cross-tenant suggestion list (filter: `tenant_id`, `status`, `category`) |
| GET | `/v1/admin/kyber/suggestions/summary` | Platform-wide suggestion summary with top-active tenants |
| GET | `/v1/admin/kyber/suggestions/review-queue` | Global review queue across all tenants |
| GET | `/v1/admin/kyber/suggestions/quality` | Suggestion quality report — acceptance rates, suppression rates, outcome tracking |
| GET | `/v1/admin/kyber/suggestions/outcomes` | Outcome ledger — suggestions with confirmed outcomes |

### Tenant Feed Routes (`/v1/aether/suggestions`)

Redacted tenant-safe feed — no internal scoring or suppression metadata exposed.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/aether/suggestions` | List suggestions visible to the tenant (redacted) |
| GET | `/v1/aether/suggestions/{suggestion_id}` | Get a single suggestion (redacted) |
| POST | `/v1/aether/suggestions/{suggestion_id}/feedback` | Submit tenant feedback on a suggestion |

### Required Permissions

- `suggestions:read` — list and view suggestions
- `suggestions:approve` — approve, reject, suppress, execute
- `suggestions:write` — create suggestions (operator-only)

---

### Channel Management (End-User Self-Service)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/notifications/channels` | List connected channels |
| POST | `/v1/notifications/channels` | Register Discord/Telegram/Webhook channel |
| PATCH | `/v1/notifications/channels/{id}` | Update severity filter or name |
| DELETE | `/v1/notifications/channels/{id}` | Remove channel |
| POST | `/v1/notifications/channels/{id}/test` | Send test message; sets `verified_at` on success |
| GET | `/v1/notifications/channels/slack/connect` | Initiate Slack OAuth (returns redirect URL); 503 `slack_client_id_not_configured` when the deployment has no Slack app |
| GET | `/v1/notifications/channels/slack/callback` | Slack OAuth callback; only the tenant and user session that started the flow can complete it, and a Slack workspace already actively connected to another tenant is rejected |

### Webhook Endpoint Configuration

Tenant-managed Access Kit interaction endpoints. Aether signs each delivery
with an HMAC-SHA256 signature in the `X-Aether-Signature` header. New endpoints
remain inactive until a signed test succeeds. Aether generates a secret by
default; an optional bounded custom secret is also accepted. Secrets are
encrypted in the credential authority and shown only in the create or rotate
response. URLs must resolve to public HTTPS addresses; delivery pins validated DNS addresses,
refuses redirects, and uses the durable retry/dead-letter outbox. Payloads
include minimized interaction and audit references, not request bodies, entity
identifiers, or response content.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/notifications/webhooks` | List all registered webhook endpoints for the tenant |
| POST | `/v1/notifications/webhooks` | Register a public HTTPS endpoint for `access.interaction.completed`, `.blocked`, or `.failed`; Aether generates a write-only signing secret |
| DELETE | `/v1/notifications/webhooks/{webhook_id}` | Remove a webhook endpoint |
| POST | `/v1/notifications/webhooks/{webhook_id}/test` | Send a signed test; activates only on success and returns `success`, `status_code`, and `latency_ms` |
| POST | `/v1/notifications/webhooks/{webhook_id}/rotate-secret` | Rotate the write-only secret, pause delivery, and require another successful test |
| GET | `/v1/notifications/webhooks/{webhook_id}/deliveries?limit=50` | Read bounded tenant-scoped delivery status history |

### Interactive Callbacks

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/notifications/slack/callback` | Slack Block Kit action handler (HMAC-verified); acts in the notification's tenant only when the clicking Slack team is an active Slack channel of that tenant — the tenant segment of the action id is ignored |
| POST | `/v1/notifications/telegram/callback` | Telegram inline keyboard handler; acts only on notifications owned by the authenticated caller's tenant; `404` unless `INBOUND_TELEGRAM_CALLBACK_ENABLED` is on (off by default) |

### Required Permissions

- `notifications:approve` — operator approve/suppress/escalate
- `notifications:manage` — config management
- `notifications:channels:write` — channel registration/removal

---

## Runtime reads (`/v1/executions/{id}/explain`, `/v1/devices`, Workstream E)

Two read-only routes, mounted always (a source that is switched off reports
`unavailable`), each needing `read`; full reference:
[EXECUTION_EXPLAIN_API](api/EXECUTION_EXPLAIN_API.md).

| Method | Path | Notes |
|---|---|---|
| GET | `/v1/executions/{action_id}/explain?run=` | One action in one run: model-call attempts in retry order (requested and served model, compute site, status, cost), the agent's creator, owner, operator and parent, the grant, outcome and gaps. Every field graded `observed`, `declared` or `unavailable`. A client's report of a call the server also recorded stays beside it in `client_reported`. `cost_total` is `null` unless every attempt has an observed cost in one currency and none may be missing. 400 without `run`, 404 for another workspace's or an unknown action, 503 when the sources cannot be read |
| PUT | `/v1/observed-models/{namespace}` | `write`. Body `{models: [{id, revision, author, license, task, parents, parent_relation, files: [{name, sha256}]}], complete}`, at most 500. Saves the workspace's own model list. It describes only: no model becomes usable, nothing is downloaded, and no name in it is sent to a public source or shown to another workspace. `complete` closes the models it leaves out; an empty complete list is `422` |
| GET | `/v1/observed-models/{namespace}?id=&at=` | `read`. What was known about one model name on a day: `state` (`matched`, `listed`, `ambiguous`, `removed`, `unknown`), its facts, and the ones that are `unknown` |
| GET | `/v1/devices?start=&end=&cursor=&limit=` | The caller's own installations (revoked included) with roles and last evidence in the window, joined on exact installation ID, and coverage over non-revoked installations (`ratio: null` when unknown). Never device names or push tokens |

Client apps report model calls with `ai_invocation_client_observed`, kept in
`ai_client_observations` as `declared` evidence and never merged into
`ai_execution_facts`. The Access Kit names both reads as query capabilities
(`executions.explain.read`, `devices.list.read`), valid for delegated MCP
OAuth tokens.

## Agent Deployment Evidence and Projection Recovery

Tenant routes require `agent:manage` and always use the authenticated tenant:

- `GET /v1/agent/deployments/marketplace/catalog` — returns bounded public listing labels, URLs, observation status, and graph projection status. The default-off observer does not return bot configuration.
- `GET /v1/agent/deployments/{deployment_id}/runs` — lists bounded run references from that tenant's deployment-filtered Silver facts.
- `GET /v1/agent/deployments/{deployment_id}/runs/{run_id}/explanation` — returns the observed task, trigger, policy, delegation, tool, and outcome evidence for one deployment-scoped run. Evidence is labelled source-asserted and includes coverage gaps; the route does not claim hidden reasoning or independently verified authority.
- `POST /v1/agent/deployments` — accepts optional tenant-declared `marketplace_origin` provenance. When graph projection is enabled, writes are queued for asynchronous projection.
- `PUT /v1/agent/deployments/{deployment_id}/identity-binding` — tenant admin explicitly binds the deployment's source namespace and agent reference to an existing canonical Agent owned by the same tenant. This binding is not automatic identity merge evidence.
- `GET /v1/agent/deployments/{deployment_id}/identity-binding` — returns the binding status (`matched`, `unresolved`, `ambiguous`, or `unavailable`) and provenance without crossing tenant boundaries.

If the Silver query for a run explanation fails, the response sets
`source_status=unavailable` and omits `coverage`; clients must not interpret
that response as evidence that coverage was absent.

Kyber operator routes require admin permission and an explicit tenant scope for reconciliation and repair:

- `POST /v1/admin/kyber/agent-telemetry/graph-projection/drain?tenant_id=...&limit=100` — drains a bounded outbox batch.
- `GET /v1/admin/kyber/agent-telemetry/graph-projection/reconcile?tenant_id=...` — reports source-to-outbox coverage, pending and dead-lettered rows; it does not inspect graph state. The source cursor pages platform catalog observations or tenant deployment/Silver facts; the outbox cursor pages tenant queue status. The response returns `source_next_cursor` and `outbox_next_cursor`; an empty page may still return a cursor. Missing mutations are checked by direct outbox key lookup. `scan_consistency=best_effort_non_snapshot` means cursor exhaustion is not a consistent snapshot guarantee; restart from page one after concurrent writes settle when full coverage is required.
- `POST /v1/admin/kyber/agent-telemetry/graph-projection/repair?tenant_id=...` — re-enqueues missing source mutations and requeues dead letters. Pass the returned `source_next_cursor` as `cursor` and `outbox_next_cursor` as `outbox_cursor` to continue each scan. `replay_persisted=true` explicitly replays persisted queue rows.
- `GET /v1/admin/kyber/agent-telemetry/graph-projection/state-check?tenant_id=...&limit=...` — bounded read-only check of known tenant deployment, Silver, delegation, and economic references against supported graph vertices/edges. Reports `consistent`, `inconsistent`, or `partial`, with missing/extra/mismatched/unresolved/unauthorized findings and truncation/coverage. It is `best_effort_non_snapshot`, does not mutate or drain the outbox, and does not certify all graph contents.

Run-explanation evidence separates `delegation_resolution` (canonical record/party binding), `delegation_authorization` (event-time scope result), and `execution_occurrence`. Canonical grant data may support `within_scope`, `out_of_scope`, or `indeterminate`; action, resource, and event time are source-asserted. Target party binding uses source `delegatedToNamespace` (`delegated_to_namespace` in Silver); missing/invalid namespace remains unresolved and does not fall back to the actor namespace. Without a server-owned external execution receipt, occurrence remains `source_reported` and `verified=false`. A grant match is not proof the reported action occurred.

### Agent spawn lineage

Agent 360's `spawned_agents` slot is read from the lineage fold's direct children (tasks delegated inside the agent's deployment, `basis: lineage_delegation`) beside graph spawn edges (`basis: graph_spawn_edge`); a complete fold is `available` or `empty`. The fold is current state, so on a frame anchored in the past (`asOf`) only children first seen by the anchor are listed, the slot is never complete (`degraded` or `unknown`) and it carries `lineage_fold_not_as_of_anchor`. `agent_subagent_spawned` stays non-emittable by tenant intake.

- `GET /v1/agent/agents/{root_agent_ref}/lineage?max_depth=8` (up to 32) — `agent:manage`. Orchestrator to sub-agent tree from `agent_subagent_spawned` facts with run, tool-call and outcome rollups. Source-reported, tenant-scoped, bounded (`truncated` lists applied bounds); it never identifies a controlling person. The spawn and per-agent activity reads are capped (1,000 spawn facts, 200 facts per agent); when a cap bites, `source_truncation` says so and `source_status` is `incomplete` rather than `empty`.

### High-cardinality principal and agent lineage

All routes need `agent:manage` and the deployment registry flag. Tenant scope comes from the authenticated context, never the path. Lists are cursor-paged (`page_size` up to 500) and bound to the scope that issued the cursor. Every aggregate carries a `disclosure` with `as_of`, `completeness` and truncation reasons. A count the evidence cannot support is `null`, never `0`, and a subject with no materialized lineage reports `completeness: unknown`.

- `GET /v1/agent-lineage/principals/{id}/summary` — materialized counts for one principal: direct, indirect, probabilistic and unresolved agents, instances, runs, depth, verified and inferred links.
- `GET /v1/agent-lineage/principals/{id}/agents` — lineage rows. Filters: `relationship`, `attribution_class`, `active_state`, `lineage_status`, `risk`, `cluster_id`, `deployment_id`, `operator_entity_id`, `authority_status`, `min_depth`, `max_depth`. An unknown filter value is a 400.
- `GET /v1/agent-lineage/principals/{id}/clusters` — derived groupings, largest first, each stating its `bases`. `implies_common_control` is true only for an all-verified, non-weak grouping.
- `GET /v1/agent-lineage/principals/{id}/tree` — one delegation level, each branch collapsed to its descendant count; `parent` expands a branch.
- `GET /v1/agent-lineage/principals/{id}/risk` — Risk360 fan-out assessment. Scale is reported as context and cannot raise the level on its own; `triggered_signals` lists the behavioral evidence. In `agent_lineage_fanout/6`, `policy.authority_failure_basis` distinguishes `twenty_closed_hours`, `five_closed_hours`, a significant change measured over five hours (`recent_shift`), a burst or onset in the open or latest closed hour, a cumulative fallback and unavailable evidence. A complete `activity.decision_hours` array includes the open hour and has either six or 21 entries. Six entries may include zero counts for idle hours. With idle hours or fewer than 50 recent closed events, the basis can be `sparse_open_burst` or `sparse_closed_burst` when at least five denials in that hour give a Wilson lower bound of at least 15% with z = 3. The bases `sparse_open_onset` and `sparse_closed_onset` identify a 95% Wilson lower bound of at least 10% after quiet history. Onset requires five denials and at least 50 events on each side, with a preceding denial rate at or below 1%. If neither hour qualifies alone, `sparse_open_pair` and `sparse_closed_pair` report the combined rate of two consecutive hours ending in the open or latest closed hour. Both hours need at least 15% denials and the combined counts must meet the same burst test.
  - The additive `behavior_review` object reports `version`, `shadow`, `coverage`, `policy_alert`, `baseline`, `recent`, `points`, `threshold`, `reasons` and `additional_review`. It compares the most recent two UTC hours with this principal’s preceding history and uses verified agent counts in `activity.recent_denial_context`. Missing or inconsistent evidence leaves `points` and `additional_review` null. A true recommendation does not publish an alert or change the segment. Points are uncalibrated.
- `GET /v1/agent-lineage/principals/{id}/restatements` — what corrections changed.
- `POST /v1/agent-lineage/principals/{id}/export` — also needs `export` or `admin`. Enqueues the extraction as a job; `GET /v1/agent-lineage/exports/{job_id}` reports it. Each part holds at most 50,000 rows of evidence fields. A part with `rows_remaining: 1` continues with `after` set to its last agent id.
- `GET /v1/agent-lineage/agents/{id}` — Agent360 lineage block: hierarchy, principals, ancestors, counts, effects, outcomes, evidence, and the agent's run count with its five most recent runs. `/counts`, `/descendants` (cursor) and `/ancestors` read parts of it. A sub-agent under a validated deployment has a scoped id such as `orch/worker-7`; the id is a path parameter, so it may contain `/`.
- `GET /v1/agent-lineage/agents/{id}/trail` — the action trail: the agent's runs (newest first, `runs` per page, cursor), each with tool counts and an action sample, then the child runs linked to it, down `depth` levels (default 2, at most 6). Each child carries `hop_strength` (`verified`, `inferred` or `unresolved`) and `path_strength`, the weakest hop from the top. Spawned agents with no linked run are listed as `unlinked_spawned_agents`; cuts are disclosed.
- `GET /v1/agent-lineage/principals/{id}/trail` — the trail of each agent the principal directly owns, one page of agents at a time (`page_size` at most 25).
- `POST /v1/agent-lineage/reconcile` — enqueues the durable `agent_lineage.reconcile` job, which folds new evidence; `full=true` rebuilds and logs restatements. The `agent_lineage_reconcile_sweep` worker runs this hourly per tenant, with a daily full rebuild for facts arriving with old timestamps.
- Deployment `authorized_execution_countries` (`POST`/`PATCH /v1/agent/deployments`) — ISO 3166-1 alpha-2 codes, upper-cased and de-duplicated (at most 250). Empty means no territory declared. Takes effect for events validated after it is set.
- Deployment `authorized_operating_window` (`POST`/`PATCH /v1/agent/deployments`) — `{timezone, ranges: [{days, start, end}]}` with an IANA zone, `mon`..`sun` days and 24-hour `HH:MM` times (at most 14 ranges). A range whose end is at or before its start crosses midnight and belongs to its start day. Absent means execution time is not judged; `PATCH` with an explicit `"authorized_operating_window": null` clears a declared window (omitting the field leaves it).
- Deployment `attestation_public_key` (`POST`/`PATCH /v1/agent/deployments`) — needs `admin` and an authenticated user, and one key per agent. Events signed with its private key are recorded `attested`.
- `PUT /v1/agent-lineage/agents/{id}/adjudication` — also needs `admin` and an authenticated user. Records a verdict (`confirmed_malicious` or `cleared`) with a reason and evidence. The next reconcile applies it.
- `GET /v1/admin/kyber/agent-lineage/tenants/{tenant}/calibration` — `admin` and the Kyber telemetry flag. Precision and recall of candidate fan-out thresholds per label source (`human`, `human_and_automated`, `seeded`). It recommends from the strongest source with at least 50 labels per class and names it in `label_basis`; `calibrated` is true only for a human-labelled fit. Read-only.
- `POST /v1/admin/kyber/agent-lineage/tenants/{tenant}/calibration/automated-labels` — `admin` and the Kyber telemetry flag. Labels every principal whose own evidence is unambiguous (calibration only; never a verdict, never raises risk). Reconcile also does this for changed principals.
- `GET /v1/admin/kyber/agent-lineage/fleet` — Kyber operator. The latest lineage reconcile per tenant (`agent_lineage_fleet_status`): mode, as-of, facts, restatements, `last_ok`, `last_error`, `consecutive_failures`; failing tenants first. `totals` counts tenants, failing, facts applied and restatements.
- `POST /v1/admin/kyber/agent-lineage/tenants/{tenant}/principals/{principal}/investigations` (201), `GET .../tenants/{tenant}/investigations[/{case_id}]`, `POST .../tenants/{tenant}/investigations/{case_id}/hypotheses/{hypothesis_id}/conclusion` — Kyber operator investigation workflow. Opening freezes the investigation read and turns each cluster into a hypothesis (`inferred`, or `verified` when the engine already implies common control). `conclusion` is `dismissed`, `needs_more_evidence` or `confirmed_common_control` (needs `evidence_refs`, recorded `reviewer_asserted`); `422` otherwise or on a closed case. A conclusion never changes the lineage projection.
- `GET /v1/admin/kyber/agent-lineage/tenants/{tenant}/correction` — progress of a large, resumable lineage correction (`applied`, `total`, `state`); null when none was chunked.
- `POST /v1/agent-lineage/bindings` — records a tenant's declaration of a principal link. No evidence class is accepted: declarations are stored `TENANT_DECLARED` and resolve as inferred at most.
- `POST /v1/agent-lineage/bindings/self` — signed-in users only. Takes no entity id: the server resolves the user's verified sign-in email to a canonical entity and records a `DETERMINISTIC_BINDING` claim (`aether_user` namespace), so grants that user makes naming that entity verify. `400` without a session or a verified email, `404` when no entity resolves.
- `GET /v1/admin/kyber/agent-lineage/tenants/{tenant}/principals/{id}/investigation` — `admin` and the Kyber telemetry flag. The operator's first screen in bounded reads, with `/agents`, `/tree` and `/tenants/{tenant}/agents/{id}` for drilldown.

### Agent behavior read models

- `GET /v1/agent/agents/{agent_ref}/behavior` — `agent:manage`, registry flag. Agent360 behavior read model rebuilt from the agent's Silver facts: usual tools and dispositions, features with sample sizes and confidence intervals, capabilities and competencies, preferences (only over observed, permitted alternatives), failure resolution, journey, influence graph (only this agent, the chain of agents that instructed it, the agents below it and what acted on those) and an observability envelope listing what Aether cannot see. It also composes owner-supplied sections: `identity` (recognition state, continuity, non-merge-eligible resolver claims, derived review items, queued `agent_continuity_candidate` reviews, and `continuity_decisions` recording reviewer confirm/reject as `reviewer_asserted` with `merge_performed: false`), `authority` (each value-moving action checked against the agent's recorded grant history, judged by the grant window that applied when the action happened, with one correlated purchase counted once across its lifecycle phases (correlated by `actionId`, or by object within the same decision or task, inside one deployment: the same ID from two deployments is two actions), with limits counted per grant (what was spent under another person's grant uses up nothing here, except between one person's grants that share a `budget_ref`) and daily limits applied to each currency on its own (nothing is converted unless the grant states `limit_currency` and `exchange_rates`; an earlier spend without a currency gives `unknown` when it could decide the result, and so does an earlier report without a deployment that may repeat another one: `prior_spend_action_unclear`) and summing earlier spends ordered and bucketed by their UTC instant rather than timestamp text: `inside`, `outside` or `unknown`. An action that cites a grant is checked against that grant alone (`cited_grant_not_found` when it is not on record for this agent; a grant whose times or amount limits cannot be read gives `unknown` with `grant_window_unreadable` or `<limit>_unreadable`, unless something else already puts the action `outside`); without a citation the best result across the grants is reported. When a grant limits a resource, merchant, protocol, asset or amount the action did not report, the check is `unknown` with `<field>_not_reported`, unless another limit is broken; `unknown` raises no risk signal), `value` (agent-selected/executed/influenced totals per currency, one row per correlated action, `reported` until a rail confirms), `risk` (Risk360 signals, not findings), `trust` (kept separate from reputation) and `market` (per-merchant agent compatibility). Each section reports `available`, `partial` (the 1,000-fact read, a spawned worker's read, the tenant's spawn-edge read (paged, 10 pages of 1,000) or the 25-descendant journey bound was capped) or `unavailable` with a reason. Human approval counts only when the referenced authorization's latest status at the action's time is `granted`. A canonical Agent id is read under the one runtime reference a tenant admin bound to it (`requested_agent_ref`, `agent_ref_basis`), and only from the deployments those bindings name; its authority checks also use the grants made to the canonical Agent; with several bindings, or an unreadable one, `source_status` is `ambiguous_runtime_binding` or `runtime_binding_unreadable` and no sections are returned. Each decision row carries its `scope` (agent, deployment, run) and its human `overrides`. Decision, approval, override and outcome references join only inside one agent, deployment and run, or across an explicit parent run or a delegated, handed-off or returned task (that task only, never the delegator's other tasks); time orders linked facts and never links them. An override's result is matched on its action when it names one, otherwise its decision, task or run, and is `linked`, `open` (nothing final recorded) or `ambiguous` (results disagree in meaning, such as `success` and `denied`). The journey counts a hop as `explicit_handoff` when a redeemed journey handoff is recorded for a journey the agent reported; those are read only for a caller who also holds `read`. Agent refs are source-reported; this is not an identity resolution.
- `POST /v1/agent/agents/{agent_ref}/behavior/snapshots` — `agent:manage`, registry flag. Body `{window_start, window_end}` (ISO-8601; bounds and fact times compare as UTC instants). Reads the agent's facts inside the window itself (paged), computes the behavior snapshot and stores it in `agent_behavior_snapshots` (a rebuildable cache; the same window recomputes to the same row). Returns `{snapshot, recorded, source_truncated}`; a window too large to read whole returns `recorded: false` and stores nothing, so a partial snapshot never overwrites a complete one. `GET /v1/agent/agents/{agent_ref}/behavior/drift` compares the two most recent stored windows and returns `insufficient_windows` until two exist; drift requires interval-separated change.
- `DELETE /v1/agent/agents/{agent_ref}/behavior/snapshots?before=` — a signed-in person with `admin`, registry flag; an API key or connected agent gets `403`. Deletes every stored snapshot of the agent, or with `before` (an ISO-8601 instant) only windows that ended earlier. Returns `{agent_ref, deleted}`. `409` while a legal hold covers the tenant's snapshots. Snapshots are derived, so no evidence is lost.
- `GET /v1/agent/agents/{agent_ref}/behavior/calibration` — registry flag, tenant-scoped. Forward interval coverage over the agent's stored snapshot windows: does window *i*'s interval contain window *i+1*'s observed rate. Needs 20 window pairs per rate before it reports a status; `calibrated` is always `false` because no labelled outcomes are used. Derived and rebuildable, writes nothing.
- Value 360 (`economic360`) adds an `agent_mediated_activity` section: not applicable to non-agent subjects; for a canonical Agent it uses the tenant-admin identity binding, reports totals per currency as `reported` until confirmed, counts one correlated purchase once across its lifecycle phases (initiated, authorized, settled) while separate purchases stay distinct, and is `unknown` without a binding.
- Agent 360's `behavior_*` sections read the same model. When the subject is the canonical Agent, they read it under the one runtime reference a tenant admin bound to that Agent, limited to the deployments those bindings name, and the binding is recorded on each section (`agentRefBasis: tenant_admin_explicit_binding`, `identityResolution: exact_runtime_binding`). If the binding store cannot be read, the sections are `degraded`. If several runtime references are bound to the Agent, they are `unknown`: behavior is not merged across references and none is picked. Each served section lists the Silver agent fact IDs its data cites as `evidence`, so Experience360 frames can show it.
- `GET /v1/agent/agents/principals/{entity_id}/agents` — `agent:manage`, registry flag. Agents acting for one person, linked only by an active recorded delegation grant from that person or a declared beneficiary on the agent's own facts, with usual disposition, decision count and human-agent coupling (approval latency, escalations, overrides). Being listed claims no work: dispositions, decisions, `agent_mediated_actions` (`agent_mediated_actions_basis: applicable_grant`) and coupling count only work that cites one of this person's grants active at the time, or that shares a decision, action or task with such work and names nobody else. Ended grants list nobody but still explain work done under them. What the agent merely says it did for this person is separate, in `declared_beneficiary_actions`. A canonical Agent is read through its admin-made bindings (`runtime_refs`). Never an identity merge (`identity_merge: not_performed`); the activity of at most 25 agents is read (`activity_capped_at`) and at most 100 agents are returned (`agents_capped_at`). `agents_total` counts everyone, returned or not; an agent whose activity was not read has `activity_loaded: false` and null `decisions` and `usual_disposition`, and `source_truncated` is then true, as it is when agents were left out or a fact read was capped.
- `GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}?run=&deployment=` — `agent:manage`, registry flag, and the right to read profiles (`403 people_not_allowed` without it), because the answer names the person. One reconstructed DecisionEnvelope (open or closed, with missing parts listed), its evidence-association attribution, the nine responsibility roles (the instruction source is the parent whose spawn or delegation, recorded by the time of the action, is joined to its parent run or task, taken from the action's first reported phase; `unknown` when several parents are possible), and a counterfactual labelled `counterfactual — not observed` that ranks the whole post-removal choice set (already-permitted options included) and reports `changes_choice`. A decision id reused by several runs returns `state: ambiguous` with the candidate scopes and no envelope; pass `run` (and `deployment`) to choose. A canonical Agent id works as on `/behavior`. Returns 404 when the decision is not the named agent's or belongs to another tenant. When not every fact could be read, a decision that was not found returns `state: unknown` with `reason: agent_behavior_source_truncated` instead; `source_truncated` says so on every answer.
- `POST /v1/agent/agents/{agent_ref}/continuity-reviews/{review_id}/confirm` and `.../reject` — `agent:manage`, registry flag. Records a reviewer decision on one open `agent_continuity_candidate` item that touches this agent's source identities: `confirmed` (the deployments report one logical agent) or `rejected` (distinct agents). Review context only: nothing is merged, bound or relinked, and the response always carries `merge_performed: false` and `authority: "none"`. Decided items leave the queue shown in Agent 360. Repeating the same decision is idempotent, and the opposite decision returns 409, as does a decision on an item that expired unreviewed (see `AETHER_AGENT_CONTINUITY_REVIEW_EXPIRY_DAYS`). Another tenant's item, another agent's item, or an unknown id returns 404. The late-binding approve and merge routes cannot load these items.

### Journey handoff (flag `JOURNEY_HANDOFF_ENABLED`)

- `POST /sdk/journey-handoff` — SDK key (a site-bound publishable key may call it). Issues a single-use handoff token for a journey/session; requires identity-link consent for the anonymous ID. Identifiers are trimmed; blank ones are a 422.
- `POST /sdk/journey-handoff/redeem` — SDK key (a site-bound publishable key may call it). Redeems it from the destination session and returns an `explicit_handoff` link; never merges identities. A token is bound to the issuing site's `app_group` when it has one (so a token minted by the iOS app redeems on the website of the same group), otherwise to the site itself; another app's token answers like an unknown one. Consent is checked for the destination and re-checked for the token's source subject; every failure, including a revoked source, returns the same 404 and leaves the token unspent.
- `GET /sdk/journey-handoff/journeys/{journey_id}` — `read`; not reachable with a publishable key. Handoffs recorded for one journey; an unredeemed token past `expires_at` reads as `expired`.

`GET /v1/journeys/{id}/transitions` now also returns `link_basis` counts (`explicit_handoff` vs `inferred`) for cross-device hops.

A successful redemption also queues the internal `journey.handoff_continuation` job. The rebuilt journey spans both devices: the activity of every anonymous ID linked by redeemed handoffs is compiled into one journey, owned by the root (the source of the oldest handoff). The redeemed end's standalone anonymous journey stops being current. `GET /v1/journeys?profile_id=<anonymous id>` for the root returns it. No identity is merged.

`POST /v1/journeys/{journey_id}/rebuild` rebuilds the journey's own identity type: anonymous, profile or cluster.

`POST /v1/journeys/{journey_id}/action-intents` (write) records a governed, non-executable action recommendation on the journey's current version: `recommendation_id`, `action_key`, `action_type`, `label`, one to twenty `step_ids`, optional `policy_decision_ref` and `occurred_at`. The version, step evidence and actor are server-derived; every cited step must belong to the current version (400 otherwise), a missing or non-current journey is 404, and re-recording the same recommendation and action key on a version with different content is 409. Journey360 `recommended_actions` reads these intents; the intent cannot authorize or dispatch anything.

### Journey activity rebuilds (flag `JOURNEY_ACTIVITY_REBUILD_ENABLED`)

When on, canonical activity emitted by the silver projectors requests a debounced compile of the journey that owns it: profile, then cluster, then anonymous. One compile runs per identity per window (`AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS`, default 30). The queue is process-local and best effort, and a lost flush heals on the next activity. There is no route. Staging turns it on; production keeps it off.

### Apple Ads attribution (flag `AETHER_APPLE_ADS_ATTRIBUTION_ENABLED`)

- `POST /v1/attribution/apple-ads/resolve` — SDK key (a site-bound publishable key may call it, for its own site). Body `{token, anonymous_id, session_id?, install_id?}` (extra fields are a 422). The backend exchanges the AdServices attribution token with Apple (`api-adservices.apple.com`). An attributed answer is recorded server-side as a canonical activity (`app_install_attributed`) and a touchpoint, with `entry_method: ios_apple_ads_attribution` and `proof_level: platform_verified`. Apple's campaign ID is stored as `external_campaign_id` (`campaign_resolution_status: unresolved`). The activity references its touchpoint (`silver_table` / `silver_fact_id`, with an ID derived from the token hash), so the touchpoint is listed in the journey's `touchpoint_ids`, including the profile journey after login, and attribution can credit it. Responses:
  - `{resolved: true, evidence}`;
  - `{resolved: false, status: pending, retry_after_seconds: 5}`: Apple's record is not ready, so retry;
  - `{resolved: false, status}` with `not_attributed`, `invalid`, `unavailable` or `token_already_bound`.

  A token binds to the first anonymous ID that presented it (only its SHA-256 is stored), so it cannot attribute another device. Apple Ads campaigns only. Other ad networks stay Direct / Unknown at user level.

Handoff rows hold both anonymous IDs: they are retained 90 days (`journey_handoff_sweep`, maintenance role) and erased by anonymous ID through the `journey_handoffs` DSR component.

### Fleet hypotheses (flag `FEATURE_FRAUD_NETWORKS`)

- `POST /v1/fraud/fleet-hypotheses/build` — `fraud:evaluate`. Builds an evidence-graded common-operator hypothesis for an orchestrator; with `AETHER_FRAUD360_ENABLED` it also mirrors it into Fraud360 (response `fraud360`).
- `GET /v1/fraud/fleet-hypotheses` and `GET /v1/fraud/fleet-hypotheses/{id}` — `fraud:read`.
- `POST /v1/fraud/fleet-hypotheses/{id}/review` — `fraud:evaluate`. Human `confirm`/`reject` with a reason; the only path to a confirmed status. Written atomically against the record's `revision`, so concurrent reviews are all kept in `review_history`.

### Pattern discovery (flag `AETHER_PATTERN_DISCOVERY_ENABLED`)

Patterns derived from agent communication metadata (the `agent_*` communication kinds) need `agent_behavior` as well as the route's permission. Without it, every route below leaves them out, a call naming one answers `404`, and a run neither reads communication observations nor creates them (coverage `communications.store: not_authorized`).

Discovers patterns nobody defined in advance from raw and semi-structured evidence. Patterns that clear the confidence and novelty bar are `surfaced` to users automatically (no human step); every pattern stays `inferred`, with capped confidence and competing explanations, and stays reviewable through curation (hide / unhide / pin / unpin / rename) and optional verdicts. Only a deliberate promotion writes risk signals or graph edges. Kinds: `sequence`, `shared_attribute_cluster`, `behavioral_cohort`, `temporal_burst`, `lockstep`, `behavioral_outlier`, `novel_motif`, `schema_drift`, `segment_shift`, `agent_spawn_anomaly`, `agent_tool_signature`, `agent_interaction_cluster`, `agent_opaque_exchange`, `agent_new_peer_contact`, `agent_message_fanout`, `agent_shared_resource_chain`, `traffic_anomaly`, `cross_domain`. See `docs/architecture/PATTERN-DISCOVERY.md`.

- `GET /v1/intelligence/patterns` — `read`. Filters `status`, `feed=true` (the visible statuses: surfaced, unresolved, confirmed_valid, confirmed_malicious, promoted; `queue=true` is a deprecated alias), `kind`, `min_confidence`, `limit`, `offset`; pinned first, then priority, severity, confidence.
- `GET /v1/intelligence/patterns/whats-new` — `read`. `scope` (`feed`, `<surface>:<entity key>`, `lens:<lens>:<subject>`), optional `since`. New (surfaced after the caller last looked), changed (new evidence version) and retired patterns with digests; defaults to a 7-day lookback when the caller has never marked the scope seen. Entity scopes are consent-gated.
- `POST /v1/intelligence/patterns/whats-new/seen` — `read`. `{scope, at?}` records the caller's last-seen time for the scope.
- `GET /v1/intelligence/patterns/lenses/{lens}/{subject}` — `read`. `campaign360/<campaign id>`, `geographic360/<country code>`, `communication360/<channel|all>`, `journey360/<profile id>` (consent-gated). Visible patterns concentrated in the subject, grouped by kind, with `new_count` and per-row `is_new` / `is_changed`.
- `POST /v1/intelligence/patterns/graph-overlay` — `read`. `{node_ids: [...]}` (at most 500; bare ids or `kind:id`). Per node, the visible patterns it belongs to, plus the pattern list.
- `GET /v1/intelligence/patterns/{id}/graph` — `read`. The pattern as `{nodes, edges}`: pattern, members, shared attribute values and counterparties, principals, member patterns (at most 300 nodes, `truncated`).
- `POST /v1/intelligence/patterns/{id}/curate` — `write`. `{action: hide|unhide|pin|unpin|rename, title? (rename), reason?}`. Recorded in review history; a hide also counts as noise feedback. Curation persists across re-detection; a hidden pattern resurfaces only when its evidence materially changes.
- `GET /v1/intelligence/patterns/stats` and `GET /v1/intelligence/patterns/runs` — `read`. Counts by status/kind, analyst calibration per kind, suppressed families, baseline health; recent runs with coverage (event store, graph, ML, baseline) and per-detector stats including `threshold_tuning`.
- `POST /v1/intelligence/patterns/runs` — `write`. Body `{window_hours?, max_events?, kinds?, events?, edges?, include_store?}`. Reads the tenant's recent events (truncation reported in `coverage`), the tenant's canonical graph edges for motif discovery (unless `edges` is supplied or `PATTERN_DISCOVERY_GRAPH_MOTIFS_ENABLED=false`), ML window scores when `PATTERN_DISCOVERY_ML_ENABLED`, plus optional inline evidence (rows naming another tenant are rejected). Upserts patterns, correlates with still-active patterns from earlier runs, merges re-detected duplicates, ages open patterns it did not re-observe, and folds the run into the tenant baseline only when its window has advanced at least half a window (`coverage.baseline` reports a skip).
- `POST /v1/intelligence/patterns/extract` — `read`. Schema-on-read preview of one payload: typed attributes (sensitive values hashed), counterparties, message templates, field profile. Nothing is stored.
- `GET /v1/intelligence/patterns/entities/{kind:id}` — `read`. Advisory emerging-pattern context for one entity; withheld (`withheld: true`, `reason_code`) without an affirmative analytics consent receipt.
- `GET /v1/profile/{user_id}/patterns`, `GET /v1/agent/{agent_id}/patterns`, `GET /v1/risk360/{subject_kind}/{subject_id}/patterns` — `read`. Profile 360 / Agent 360 / Risk 360 pattern sections (consent-gated like the entity context; `subject_kind` one of `entity`, `user`, `agent`, `wallet`, `anon`, `session`).
- `GET /v1/intelligence/patterns/{id}` — `read`. Full record with evidence, competing explanations, review history, merged duplicates, cross-domain members and similar patterns.
- `POST /v1/intelligence/patterns/{id}/review` — `write`. `{verdict: valid|malicious|benign|duplicate|unresolved, reason (>=10 chars), duplicate_of?}`. Recorded as analyst feedback that calibrates the kind and, with five or more verdicts, tunes its detector threshold. A `duplicate` verdict merges the pattern into `duplicate_of`.
- `POST /v1/intelligence/patterns/{id}/promote` — `admin`. Only from `confirmed_valid` / `confirmed_malicious` with unchanged evidence. On an already-promoted pattern it makes no second transition and re-runs only incomplete risk or graph projections (`promotion.projection_retries`). Writes `attributed` Risk360 signals for canonical, consented subjects (others reported as `unresolved_subject` / `consent_withheld`) and a governed `RiskCluster` vertex with `MEMBER_OF_CLUSTER` edges for those subjects (`AETHER_PATTERN_RISK_PROMOTION_ENABLED`, `AETHER_PATTERN_GRAPH_PROMOTION_ENABLED`).
- `POST /v1/intelligence/patterns/{id}/deprecate` — `write`. A promoted pattern's graph memberships are soft-revoked; its Risk360 signals remain.
- Kyber operator routes `GET /v1/kyber/patterns/queue` (the surfaced feed unless `status` is given), `GET /v1/kyber/patterns/stats`, `GET /v1/kyber/patterns/whats-new`, `POST /v1/kyber/patterns/whats-new/seen`, `GET /v1/kyber/patterns/{id}`, `GET /v1/kyber/patterns/{id}/graph`, `POST /v1/kyber/patterns/runs`, `POST /v1/kyber/patterns/{id}/review|curate|promote|deprecate` take `tenant_id` as a query parameter and record the operator as `kyber:<actor>` in review history. The tenant must be the one named by the operator's open access scope (403 otherwise).
- Durable job `pattern_discovery.run` (enqueued per tenant by the `pattern_discovery_sweep` worker when `PATTERN_DISCOVERY_SCHEDULER_ENABLED`, default on) runs one pass with the configured window. A pass that surfaces high or critical patterns raises one in-app notification per tenant per day (`AETHER_PATTERN_NOTIFICATIONS_ENABLED`).

## Agentic Observability Layer

> **Invariant: AETHER observes. AETHER does not execute.**
>
> All routes in this section receive inbound observation payloads and record them for
> graph-tracking and intelligence. They never originate, sign, execute, settle, or
> facilitate payments, trades, emails, or other actions. Any payload where
> `execution_by_aether = true` is rejected with **HTTP 422**.
>
> All observation responses return:
> ```json
> { "observation_id": "<uuid>", "received_at": "<ISO8601>", "graph_mutations_queued": <persisted_count>, "tenant_id": "<str>", "graph_mutations_built": <built_count>, "graph_mutations_persisted": <persisted_count>, "graph_projection_status": "persisted|partial|failed|not_applicable" }
> ```

### Feature flags and tenant boundary

Agentic observability routers are mounted only when `AGENTIC_OBSERVABILITY_ENABLED=true` (default true for local compatibility). Subsystems are separately controlled by `AGENTIC_MCP_OBSERVABILITY_ENABLED`, `AGENTIC_EXTERNAL_ACCOUNTS_ENABLED`, `AGENTIC_COMMUNICATION_OBSERVABILITY_ENABLED`, and `AGENTIC_PROTOCOL_OBSERVABILITY_ENABLED`. Authenticated tenant context is authoritative: request-body `tenant_id`/`tenantId` may not override it, and mismatches return HTTP 403.

### Agent sessions

`AGENT_SESSION_IMPORT_ENABLED` (default false; off in staging and production) mounts `/v1/agent-sessions`. A person imports a file that records what one of their agent sessions did, without prompts, code or file contents. `scripts/agent_sessions/recorder.py` writes the file on the machine that ran the session. Both `POST` routes take the file as the raw request body, at most 5 MB and 20,000 events.

| Route | Permission | What it does |
| --- | --- | --- |
| `POST /v1/agent-sessions/inspect` | `write` | Checks the file and returns `digest`, `summary`, the whole `record` and `would`: what importing it would do (`imported`, `replaced`, `unchanged`, `older_than_stored`, `conflict`, `import_blocked` or `too_many_sessions`). Stores nothing |
| `POST /v1/agent-sessions?confirmed_digest=` | `write` | Imports the file whose `digest` was inspected. Returns `result` and `summary` |
| `GET /v1/agent-sessions` | `read` | Lists the caller's sessions, newest import first, without events (`limit` at most 20, `cursor`) |
| `GET /v1/agent-sessions/{session_ref}` | `read` | One session with its `record` and `arrivals` (when each part of the events reached Aether) |
| `GET /v1/agent-sessions/{session_ref}/run?as_of=` | `read` | The session as one ordered run for the Flight Recorder: `lanes`, `marks`, `attempts`, `decisions` and `gaps`, with `trust: reported_not_verified`. `as_of` (a time with an offset) shows only the events that had reached Aether by then; `knowledge` says how many. Writes nothing |
| `DELETE /v1/agent-sessions/{session_ref}` | `write` | Deletes one session (`204`) |

- Only a signed-in person can call these. API keys, service credentials and connected agents get `403 person_required`. Another person's session looks missing (`404`).
- The format is `aether.agent_session/1`; its fixed words are in `shared/agent_sessions/vocabulary.json`. An unlisted field, a value outside the lists, a repeated JSON key or an event out of order refuses the whole file with `422` and `{code, where}`. The optional `instructions` lists the instruction files in the folder where the session started, each with a `name` from that list and the first 32 characters of its SHA-256 `digest`, or null where it could not be read. Their text is never recorded; `summary.instructions` is null when the file does not say. `where` names the field and never repeats its value.
- A later file replaces the stored one only when it starts with exactly the stored events. An earlier file changes nothing. Files that contradict each other get `409 conflict`; a file other than the inspected one gets `409 digest_changed`.
- `summary.after_failure` counts whether the same or another tool was used right after a failed call. It does not claim a retry, because arguments are not recorded. `summary.forks` holds the agent's own reports, which are claims.
- `gaps` lists what the record is missing. `built_in_tools_not_recorded` is always present: which built-in tools were available is not recorded.
- When two files of a session hold the same events, the one that knows of more gaps is the newer one. If each knows of a gap the other lacks, the import is a `conflict`.
- Rows live in `agent_session_records`. The daily retention worker deletes each one 90 days after the session's last event, whenever it was imported, and expired rows are never returned. The `agent_session_records` DSR component erases a person's rows. A legal hold blocks deletion (`409 legal_hold`).
- A person can import a session again after deleting it. After a privacy erasure they cannot (`409 import_blocked`): `agent_session_erasures` keeps the hashed ID of each erased session, with no person, repository or content.
- A person can have 500 saved sessions (`409 too_many_sessions`); replacing a saved one is always allowed. Expired sessions do not count. Removing someone from the organization deletes the sessions they imported, unless a legal hold covers them.
- Recording keeps the name of a connected (MCP) tool only when `vocabulary.json` lists it; any other becomes `other`, because a private tool's name can identify a client. Files made before this rule still import with the names they hold.

### Choice 360

`CHOICE360_ENABLED` (default false; off in staging and production) mounts `/v1/choice360` and offers the `choice360` product surface. It explains one agent decision, and that read stores nothing. The same flag turns on three in-app alerts (below).

`GET /v1/choice360/decisions/{decision_ref}?agent=&run=&as_of=` returns `decision`, `source_truncated`, `arrivals` (when each part of an imported session reached Aether, to choose an `as_of` from; empty for a tracked agent), `trust: reported_not_verified` and how the person is shown: `people`, `people_ceiling`, `group` and `journey`.

| Call | Permission | What it reads |
| --- | --- | --- |
| Without `agent` | a signed-in person | A decision in a session that person imported (`<session_ref>-<seq>`). `as_of` shows only what had reached Aether by then. API keys, service credentials and connected agents get `403 person_required`. Another person's session looks missing (`404`), and so does every session when session import is off |
| With `agent` | `agent:manage` | A tracked agent's decision. `run` settles an id that several runs used; without it the answer is `state: ambiguous` with the candidates. `as_of` is refused (`422 as_of_not_supported`), because an agent's facts do not say when Aether learned them |

- `facts` holds seven separate facts: `available`, `permitted`, `recommended`, `selected`, `attempted`, `replaced` and `fulfilled`. Each has a `state`, its `options` and its `evidence`. None fills in another.
- In an imported session, what the agent chose is its next call before it ends its turn; after that, `selected` is `not_recorded`. A repeat (`path[].repeat`, `fingerprint.retries`) is a call that used the same option after the earlier one had ended. It does not show that the work was the same. `scripts/agent_sessions/trust_check.py` prints decisions beside their raw events, for a person to compare.
- What an agent does after its turn ended, or after a new request, answers nothing from before: in the session run, `decisions[].no_next` says why there is no next step (`stopped` or `new_request`).
- A report never says what the agent switched to. An option has `replaced_by` only when the agent's next call used a tool that the report names. `replaced` names no option when the switch may already have happened before the report. A considered tool is `not_attempted` only when no step of that agent can be missing; otherwise it is `unknown`.
- A stated reason is `contradicted` only when nothing recorded before the report, by any agent of the session, could be what it meant and no steps were lost. Otherwise it is `unproven`.
- A tracked agent's run belongs to the option that it names. One that names none belongs to the chosen option only when just one was chosen; otherwise the gap `executed_option_not_recorded` says so. A completed decision is not evidence that its option ran.
- `asked_by` runs from the person to the agent that decided. When several agents could be the one above, the link between is `unknown`. A caller whose role may not read identities sees that person as `withheld`, and `evidence_count` leaves them out. No setting widens this.
- For a tracked agent, `reason` gives a verdict on a claim to have chosen the cheapest: `contradicted` only when its complete option list held a single option and at most one price was recorded, so there was nothing to compare; otherwise `unproven`. Any other stated reason is `other` and `unproven`; its words are never repeated.
- For a tracked agent, `permission` compares each payment with the recorded grant (`inside`, `outside` with `reasons`, or `unknown`). `result.later` lists acceptance, refunds and reopening (a refund's `amount` and `currency` are null unless both are well formed), and `result.held` is `reopened` when accepted work was reopened. For an imported session `permission` is null and `later` is empty.
- When not every fact was read, a missing decision is `state: unknown`, not `404`.
- `POST /v1/experience360/frames` with `surfaceId: choice360` and subject `decision` (`agent/decision` or `agent/decision/run`, each part percent-encoded) serves tracked decisions only, never an imported session.

`people=groups|work_only|full` chooses how a tracked agent's decision shows the person it was for. It is settled before anything is joined or counted. Without it the answer uses `work_only`, or `groups` when the ceiling is `groups`. More than the tenant allows is `403 people_above_ceiling`. A decision in an imported session takes no setting (`422 people_not_supported`), because only the person it is about can read it.

| Setting | What the answer adds |
| --- | --- |
| `groups` | The person is `withheld`. `group` names the largest segment or cohort that they are in, when it has at least `group_floor` active people. `none_large_enough` covers both a group that is too small and no group; `unknown` means that no person is recorded. Risk, anomaly and other worked-out groups are never named |
| `work_only` | Nothing: what people did around agent work, as before |
| `full` | `journey`: the kinds and times (never the content) of at most 50 events of that person, from one day before the decision to one day after; when there are more, those nearest to the decision, and `truncated` is true. Needs a signed-in person (`403 person_required`). Each read is written to the audit log first (`choice360.people_full_read`); if that fails the answer is `503 people_log_unavailable` |

`journey.state` is `shown` only when the caller may read identities (otherwise `withheld`), the decision cites a grant that this person is known to have made for the agent themselves and that applied then (otherwise `not_linked`), and the person's `agent` and `analytics` consents both hold (otherwise `not_shared`, which never says whether consent was refused, withdrawn or never given).

`GET /v1/choice360/people` returns the tenant's `ceiling` (default `work_only`), `group_floor` (default 5) and `can_change`. `PUT` with `ceiling` and `group_floor` changes them. It needs a signed-in person with `consent:manage`, refuses a floor under 5 and is written to the audit log first (`choice360.people_rule_changed`). If the change is then not saved, a second entry with the outcome `failed` says so and the answer is `503 people_rule_not_saved`. If the rule cannot be read, decisions of tracked agents answer `503 people_rule_unavailable` and frames are `degraded`. A frame follows a `groups` ceiling and never carries a `group` or a `journey`. These settings cover Choice 360 only: other agent and profile routes keep their own permissions.

#### Sealed case files

A case file keeps one tracked decision as it was explained at one moment. The seal shows whether the file was changed later. It does not show that what the agent reported is true.

| Route | What it does | Needs |
| --- | --- | --- |
| `POST /v1/choice360/case-files` | Seals the decision named by `agent`, `decision` and optional `run`. `409 decision_not_settled` when several runs used the ID or not every fact was read. `422 person_in_content` when the person's ID also stands somewhere else in the decision, such as in an option's name. At most 1,000 files per tenant (`409 too_many_case_files`) | `agent:manage` and `write`, signed-in person |
| `GET /v1/choice360/case-files` | 50 files, newest first. `offset` skips that many; `more` says whether there are older ones | `agent:manage` |
| `GET /v1/choice360/case-files/{file_ref}` | One file: `content`, `digest`, `seal`, `person`, and for an admin `releases` with how often each was opened | `agent:manage` |
| `DELETE /v1/choice360/case-files/{file_ref}` | Deletes the file and its releases. `409 legal_hold` when a hold covers the file or one of its releases | `admin`, signed-in person |
| `POST /v1/choice360/case-files/{file_ref}/releases` | Lets the person with one `email` address open it for `days` (default 14, at most 90). `show_person` is off by default and refused above the tenant's ceiling (`403 people_above_ceiling`). At most 20 open releases per file. Aether sends no email | `admin`, signed-in person |
| `DELETE /v1/choice360/case-files/{file_ref}/releases/{release_ref}` | Ends a release | `admin`, signed-in person |
| `GET /v1/choice360/shared/{release_ref}` | The named person reads the file | A signed-in person whose verified address is the named one |

- `content` is the exact sealed JSON. `digest` is its SHA-256, also written to the audit log when the file is sealed. `seal` is `intact`, `changed` (the text, its digest, the time, agent, decision or person beside it, or the audit entry differ, or the file does not point to the entry written for it) or `unchecked` (there is no such audit entry, or it cannot be read). Somebody who can change both the file and the audit log can defeat it.
- The sealed text does not hold the ID of the person the agent worked for, and a decision that has that ID anywhere else is not sealed. Only that ID is looked for: another name or address of the person, typed into an option's name, stays. The text holds a commitment: a hash of a random salt and the person's ID. The ID and salt are beside the text, so an erasure removes them and the seal still checks. An erasure also ends every earlier release of the file, and it counts for a file that is being sealed while it runs. The person who sealed or released a file is named in the audit log only. An erasure does not replace that entry: the audit log is kept as it was written.
- Each opening is written to the owner's audit log before anything is shown (`choice360.case_file_read` inside the tenant, `choice360.case_file_opened` outside). If that fails, the answer is `503 case_file_log_unavailable`. The entry for an outside opening names the release, not the reader's user ID or network address.
- To anybody but the named person, a release does not exist: every such answer is the same `404 not_found`, as it is once the release or its workspace has ended. Outside, a changed file is `409 seal_broken` and an unchecked one `503 seal_unchecked`; neither shows content. There is no download.

#### Ghost Market

Behind the same `CHOICE360_ENABLED`. Both routes only read, and their answers are never added up.

| Route | What it answers | Needs |
| --- | --- | --- |
| `GET /v1/choice360/ghosts` | What the workspace's tracked agents could see and did not use. `option`, `kind` (`passed_over`, `blocked`, `tried`), `agent`, `from`, `to` and `limit` (default 50, at most 500) narrow it | `agent:manage` |
| `GET /v1/choice360/ghosts/sessions` | The same for the caller's own imported sessions | `read`, signed-in person |

- A ghost is an option on a decision's recorded list that was not used in the end: `passed_over`, `blocked` (a rule stopped it; `rule` names it) or `tried` (it failed, or the agent left it for another). It stands beside `winner`, the option that was used last, or null. `reason` is a known category, `other` for an agent's own words, which are never repeated, or null when none is recorded. The order of events decides: a switch counts as choosing the option it went to, and leaving the option it came from. While the agent has not decided, nothing is a ghost; `decisions.not_settled` counts these.
- `options` counts each option's decisions as used and by kind of ghost. `empty_ground` holds the tasks that no recorded option completed, `failed` or without a recorded end (`no_result`), grouped by `missing_capability` where it was recorded and null where it was not. A task that a later run completed, under any agent, is not among them. A refusal of something that is not on the decision's list blocks none of the options that are. A group names at most five options; `options_total` counts them all.
- `window` is what was read: 30 days up to the newest recorded fact unless `from` and `to` say otherwise. A period that starts after the newest fact is empty. At most 20,000 facts are read; past that `source_truncated` is true and `window.start` moves to where reading was complete. A decision or task with a fact older than the window is left out. `from` that is not before `to` is `422 window_invalid`. If the facts cannot be read the answer is `503 facts_unavailable`.
- With `option`, `asked` repeats the option and `agent`, and `asked.state` is `observed`, `not_observed` or, when not everything was read, `unknown`. Another workspace's agents are never read, so `not_observed` does not show that nobody dropped the option.
- In own sessions each ghost is `observed` or `claimed` (only the agent says that it considered the tool), counted apart as `recorded` and `claimed`, with the sessions' `gaps`. The newest sessions are read first, at most 50 and within a fixed amount of work; `more` says that some were left out.
- No answer names a person or an amount. Everything is reported by agents and not verified.

#### Agent Weather

Behind the same `CHOICE360_ENABLED`. Both routes only read, and their answers are never added up. No answer says why a task ended as it did.

| Route | What it answers | Needs |
| --- | --- | --- |
| `GET /v1/choice360/weather` | The providers, models, rules and instructions that the workspace's tracked agents used, and when each version was first used. `kind` (`provider`, `model`, `rule`, `instruction`), `name` and `version` ask for one change; `from` and `to` set the period | `agent:manage` |
| `GET /v1/choice360/weather/sessions` | The program version, models and instruction files of the caller's own imported sessions, with the sessions' `gaps`; `instructions_not_recorded` counts sessions with none on record. At most 200 sessions; `more` says that some were left out | `read`, signed-in person |

- `changes` lists each version first used in the period, newest first, with the version before it or null. Null means that none is on record in the period, not that there was none. A model's name is its version. Instructions are a name (`instructionRef`) with a version or a digest (`instructionVersion`, `instructionDigest`), never their text. When both are reported the version reads `version+digest` (the first 12 characters of the digest), so text edited under the same version is a change. After a cut read, what is first seen near the cut is not listed: it may be older. `now` is what each agent used last; `later_version` is true when another version was first used later, which need not be a newer one, and null when no version is recorded. An option that was only considered, chosen or refused was not used.
- With one change asked for, `front.state` is `observed`, `not_observed` or, when not everything was read, `unknown`. `before` is `no` when its first use is on record (`first_seen`), `yes` when it was in use before the period, and `unknown` near a cut. `exposed` holds the tasks that used it, `not_exposed` the tasks at work in the same time that used something else, and `unknown` the tasks that used it without a recorded version (`version_not_recorded`), name nothing that they used (`nothing_recorded`) or began before what was read (`start_not_read`). The two groups cover the same time, from `compared_from` to `until`, when the next version was first used or the period ends. `exposed.compared` is how many exposed tasks were at work then, and `exposed.ends` counts only those; `exposed.list` holds them all.
- A task ended as `finished`, `recovered` (any step before its end failed, was refused or was left for another tool, and it still finished), `failed`, `stalled` (no recorded end, and nothing for a day before `to` or now) or `open`. What people do with the work after its end does not count. The same rule counts for exposed and other tasks. In `exposed.list`, `problem_with_it` is true only when a step ties the problem to this: a rule by its own refusal, a tool by its failure or a switch away from this version, and a model only where no tool is named.
- A step that leaves out its run or its task belongs to the only one that it can. If it could belong to several, it is left out.
- The period, the limit on facts and the errors are those of Ghost Market. `kind` and `name` go together, and `version` needs both: otherwise `422 change_incomplete`. Without `version` the answer is about the use of that name with no version recorded.
- No answer names a person or an amount. Everything is reported by agents and not verified.

#### Parallel Worlds

Behind the same `CHOICE360_ENABLED`. Past decisions of the workspace's tracked agents, replayed with one recorded rule changed. No real rule changes. An answer says what would have been open, never what the agent would have done.

| Route | What it answers | Needs |
| --- | --- | --- |
| `GET /v1/choice360/worlds` | One replay. `change=rule` takes a rule away (`rule`, and `version` for one version); `permission` allows or refuses an option (`option`, `allowed`); `limit` sets the most that one purchase may cost (`amount`, `currency`); `option` takes an option off every list (`option`). `agent`, `from`, `to` and `limit` (default 50, at most 500) narrow it | `agent:manage` |
| `GET /v1/choice360/worlds/choices` | The rules, options, currencies and agents on record that can be named above | `agent:manage` |
| `POST /v1/choice360/worlds/recipes` | Saves the question and the period, not the answer. `201`; `409 nothing_to_replay` without any fact, `409 too_many_recipes` past 200 | `agent:manage` and `write` |
| `GET /v1/choice360/worlds/recipes`, `GET …/recipes/{recipe_ref}` | The saved questions (`room` is how many more fit, `can_change` whether the caller may save and delete), or one with its answer worked out again; `evidence_changed` is true when the facts are no longer the same | `agent:manage` |
| `DELETE /v1/choice360/worlds/recipes/{recipe_ref}` | Deletes one. `409 legal_hold` under a hold | `agent:manage` and `write` |

- Each decision is replayed on its own. It is `unchanged`, `contestable` (an option would also have been open, or the one used last closed while another stayed open), `narrowed` (fewer options, with the one used last still open), `closed` (nothing left open) or `not_replayable`. `not_about_spending` counts decisions that a limit cannot touch. `counts` holds them all, and `not_replayable` says why: `options_not_recorded` (no list, or a refusal of something that is not on it), `rule_not_recorded` (a refusal without a rule, or without a version when one is asked about) or `price_not_recorded`. A limit lifts only a refusal whose reason code names a spending limit; when the only refusals of an option that the new limit would allow name no reason at all, the decision is `rule_not_recorded`.
- `fork` counts, for each option in the changed decisions, how often it was `used`, would have been `opened` or `shut`, or `stayed` open unused. `decisions` lists the newest changed ones, with the option used last in `used` and earlier ones in `also_used`; `list_complete` is false when the agent did not say that its list was whole.
- `estimate` is `locked` unless it may be shown. It guesses past choices only from those made before the decisions it is tested on, and must be clearly better than always guessing the option used most, on at least `needed` choices (`score` against `baseline`). `reason` is `too_few`, `not_better` or `few_contestable`. Unlocked, it gives `shares` over at least 10 decisions together, never a pick for one: a share adds up how strong the habits are, so an agent that uses an option in 6 of 10 decisions adds 0.6 for it. An option that was never open before is not estimated.
- `causal_claim` is always `counterfactual_estimate`. The period, the limit on facts and the errors are those of Ghost Market. A change without what it needs, or with something it does not take, is `422 change_incomplete`. Imported sessions are not replayed: their files hold no rules.
- A saved question holds no user ID. No answer names a person. Everything is reported by agents and not verified.

#### Patterns

`GET /v1/choice360/patterns/{about}`, behind the same `CHOICE360_ENABLED`, needs `agent:manage`. It reads the workspace's own tracked agents, stores nothing and names no person. `from` and `to` set the period; `option` narrows `selection` only, `agent` that and `assignments`, and `used` keeps the `dependencies` whose name and version hold its words (`?used=glm-5 0711`) without changing the base of any rate.

| `about` | What it answers |
| --- | --- |
| `selection` | How often an option was chosen where the agent had a free choice (`selection`), replaced after a real attempt (`substitution`, with `reasons`, `replaced_by` and `recovered`: somebody else confirmed that the replacement worked after it took over) and fulfilled |
| `instructions` | Standing instructions: their triggers, runs, the grant each run had, and runs after a stop. `repeat` counts new requests, never retries, among people whose thirty days are over. A grant made to the Agent that a runtime reference is bound to counts in the deployment of that binding |
| `corrections` | Sources with a corrected version: work that used, retrieved or could open the old one, and `used_after` the correction |
| `dependencies` | What many tasks share, beside `paths`: hand-offs with evidence on `both_sides` or `one_side`. Sharing is never called a hand-off. `work` lists the 20 newest tasks for each. A model has a `version` only when the agent reported one (`modelRevision` or `modelVersion`) |
| `commitments` | Work agreed with somebody outside: the accepted offer, delivery, acceptance, dispute and settlement, each with its own state. Two accepted offers are a `conflict` |
| `assignments` | How many people the agents worked for. `tasks`, `people`, `agents_total`, `copies` (running copies that the source named) and `messages` are counted apart, so sharing an agent never changes how much work there was, and one message that reached three agents is one. A task that names two people is `ambiguous` and belongs to neither. Each agent is `exclusive` (one person, and a permission in force says `"exclusive": true` in its scope), `several`, `one_seen` or `unknown`, with its periods of activity and the most tasks `at_once`. Sharing an agent is no tie between people, and nothing is written to the graph |

`assignments` lists 50 agents, or with `agent` 50 tasks of that one. The totals are of the whole period on every page. `next` is passed back as `after`, with `from` and `to` as `window` gave them. When the evidence changed in between the answer is `409 evidence_changed`, so a task is never listed twice or skipped.

- Every rate is `{numerator, denominator, withheld, rate, excluded}`. Without a full denominator `rate` is null and `withheld` says why.
- `began_earlier` (in `instructions`, and in `tasks` of `dependencies`) counts work with facts from before the period. It is not new, so it is counted nowhere else.
- `source_truncated` is true when not every fact was read; no rate is shown then. `503 grants_unavailable` when permissions could not be read.

#### Leaderboard, Rewind and Echoes

Behind the same `CHOICE360_ENABLED`. All four routes only read. No answer names, ranks or times a person, and none says why work was taken back.

| Route | What it answers | Needs |
| --- | --- | --- |
| `GET /v1/choice360/leaderboard` | The workspace's tracked agents by the share of accepted work that held, and what each kind of work returned to people (`effort`). `from` and `to` set the period | `agent:manage` |
| `GET /v1/choice360/leaderboard/sessions` | How many of the caller's own imported sessions were asked for something more, and how often. At most 200 sessions; `more` says that some were left out. They are never ranked: a session file does not say whether work was accepted | `read`, signed-in person |
| `GET /v1/choice360/rewind` | The way back from the failure or taking back of the work that one decision (`agent`, `decision`, and `run` where several share the name) was part of | `agent:manage` |
| `GET /v1/choice360/echoes` | Other decisions of the workspace with the same options, refusals and path (`limit` default 20, at most 100) | `agent:manage` |

- Work held when it was accepted and nobody rejected, reopened, reversed, refunded or charged it back within `days` (7) of its first acceptance. While those days run it is `not_over`; the clock ends them, not the next event. A verdict that could belong to several pieces, because it names no run or task or names a run that did none of the work, makes each of them `unclear`. A verdict alone is never a piece of work.
- An agent is `ranked` only with `needed` (20) pieces of accepted work whose days are over, of kinds (`taskType`, or `objectiveType`) that count: those where the others still have 20 pieces beside whoever did most. Otherwise `reason` is `too_few`, `unclear`, `nothing_to_compare` or `nobody_to_rank_with`. `share` is the plain share. `adjusted` compares it with what the other agents' shares for the same kinds would give, by moving its odds, so it stays between 0 and 1; `low` and `high` are a 95 percent range moved the same way. Ranges that overlap, also in a chain, share a `rank`. Work whose kind is not recorded is one kind of its own. `rejected` counts work that was ever rejected; it is not part of the share.
- `effort.kinds` counts, for each kind, the verdicts (`reviews`), `rejected`, `reopened`, `reversed` (with refunds and chargebacks), `corrected` and `asked_again`. A correction and the step marked as corrected count once. `began_earlier` counts the work that ended or came back in the period and is in no other number, because it began, or was accepted, too long before it.
- Rewind is `observed`, `not_taken_back`, `unknown` (`task_not_recorded`, `outcome_not_placed` or `not_read`) or `ambiguous` with the `runs` to choose from. `forks` holds the task's decisions up to that end, newest first; `others` are options that were open and never tried, `tried` those tried before, `refused` those a rule stopped or the agent recorded as not permitted, `unfit` those it recorded as unable to do it. `accepted_later` says when the work was accepted after that end, or null. A task that failed and then finished did not fail. `earliest` is the earliest decision with one of `others`, or null. It does not say that another option would have worked. `complete` is false when the task has facts older than what was read. Without `from` and `to`, a decision older than the usual period is looked for where it began.
- Echoes counts all it found (`total`, `counts`: `held`, `taken_back`, `failed`, `not_over`, `unclear`, `no_verdict`) and lists the newest. A decision without recorded options has none: `unknown`, `options_not_recorded`.
- An unknown decision is `404 decision_not_found`. The period, the limit on facts and the other errors are those of Ghost Market. Everything is reported by agents and not verified.

Three alerts appear in the in-app inbox (`category: agent-choice`). They report and never block, and nothing is published, so no email, phone or webhook delivery can start from one. Each has `evidence`, a `link` to it and `unknown`: what nobody knows.

| Alert | When | Who sees it |
| --- | --- | --- |
| Accepted work reopened | The newest review of a work-evidence case before its case tool reopened it was an acceptance, and the reopening is at most 7 days old. Reviews and events may arrive in either order | The workspace |
| Outside recorded permission | The agent behavior job finds a value-moving action of the last 7 days that is `outside` the grant recorded for it. `unknown` never alerts, nor does an attempt that failed. All reports of one action count once. Needs `AETHER_AGENT_BEHAVIOR_JOBS_ENABLED` | The workspace |
| Same switch again | A person's imported sessions report the same switch (same first tool, same second tool) at least 3 times within 7 days. Only a switch whose report names both tools is counted, and one already named by an alert is not counted again | Only the person who imported the sessions |

An alert appears once, even after it is read or archived. An alert drawn from a session is deleted with that session, whether the person deletes it, it expires, the person leaves the organization or a privacy erasure removes it. If an alert cannot be written, the import, case write or job still succeeds.

### Agent city

`AGENT_CITY_ENABLED` (default false; off in staging and production) mounts `GET /v1/agent-city`, which needs `agent:manage`. It serves the visitor of one made-up company (`make agent-city-seed`) that company's two weeks: `synthetic: true`, `company`, `companies` (each name and the address that signs in to it), `window`, `agents`, `tasks` (`ref`, `agent`, `started_at`, `ended_at`, `state` and `reopened_at`) and `stories`. A task without a recorded end is `no_result`. A story is listed only for its own company, and only where Choice 360 can open its decision.

It reads only the caller's own tenant. Any other tenant gets `404 not_found`, including one whose id matches a city company that the seed did not make. Visitors need `HUMAN_SESSIONS_ENABLED`: the older sign-in hands out a fixed key that cannot read agents.

### Agent correlation

`AGENT_CORRELATION_ENABLED` (default true) mounts the cross-role agent correlation routes under `/v1/observability/agent/correlation`:

- `POST /tasks` registers an agent task and returns a correlation token (requires `AGENT_CORRELATION_TOKEN_KEYS`; otherwise `503`). The optional `delegation_id` (text of at most 256 characters; REST and MCP both refuse anything else) names the recorded grant the task runs under; it is stored as reported, returned on the task's chain, and is what ties a shared agent's task to one person's timeline.
- `POST /observations/{provider}/{kind}` maps one vendor record (`shopify`, `stripe`, `ramp`, `cloudflare`, `openai`, `aether_mcp`, `hyperliquid`, `polymarket`) and returns its link decisions. Hyperliquid fills and Polymarket trades are named by transaction hash (and Hyperliquid order ID) inside the trading wallet (a Polymarket fill identity also names the proxy wallet, so identical fills for several wallets in one batched settlement stay distinct), with that wallet as a `wallet:` actor. A wallet with an active wallet-signature venue account link (evidence re-checked on every read) is a verified account, so a match on it is `DETERMINISTIC_BINDING`; a declared wallet makes a match `TENANT_DECLARED`, not proven. A record the mapper cannot read returns `422`.
- `PUT /account-bindings/{family}` declares the tenant's provider account; when the family has verified provider connections, only one of those accounts is accepted (`422` otherwise).
- `GET /account-bindings` lists each family's effective binding and what backs it (`binding_source`: `verified_connection`, `wallet_proof` for a Hyperliquid or Polymarket wallet-signature proof, or `tenant_declared`).
- `GET /tasks/{task_ref}/chain` and `GET /observations/{observation_id}/chain` return the evidence-graded chain with explicit gaps.
- `GET /timeline?principal_entity_id=…` or `?agent_entity_id=…` returns the WO-13 agent timeline described below (read permission; `422` without a subject).
- `POST /findings` (write permission) opens a WO-13 suspicious-activity finding for `principal_entity_id`; `GET /findings?principal_entity_id=…` and `GET /findings/{finding_id}` read them (read permission; `404` for another tenant's finding). Agent communication observations (`unexplained_opaque_exchange`, `contact_outside_recorded_roster`) need `agent_behavior`, as the communication routes do: without it the communication analysis is not read when a finding is opened, and every finding route (review included) returns findings with those observations and the hypotheses they alone support removed, `source_completeness.agent_communication: not_authorized` and `communication_redacted: true`.
- `POST /findings/{finding_id}/review` records a reviewer's conclusion (`malicious`, `benign`, `needs_more_evidence` or `dismissed`). It needs `admin` and an authenticated user (`403` for an API key); `malicious` and `benign` need at least one evidence reference (`422` otherwise).
- `GET /catalog` lists the mapped providers and roles, with each kind's sandbox certification status from `config/agent_correlation_certification.json`.
- `POST /mcp` is an MCP endpoint (JSON-RPC 2.0) with the `aether_register_task`, `aether_report_tool_call`, `aether_report_outcome`, and `aether_get_task_chain` tools.

Chain observations include their provider-reported `actor_refs` (for example `wallet:<address>`), which name who the provider says acted and never imply key control.

The shared WO-13 agent timeline (`actions/agent_attribution/timeline.py`, read through `GovernedTimelineReads`) builds one evidence-graded timeline for a person across all their agents, or the same rows filtered to one agent. Lineage gives the person's agents. A registered task joins an agent only when its source agent reference is the canonical agent ID, or when the task's `(agent_platform, agent_ref)` pair exactly matches the `(source_namespace, source_agent_ref)` of an active tenant-admin binding (namespaces compared case-insensitively, so a reference reused in another namespace never joins); an agent with no such binding and no tasks is listed as a gap. A person's timeline shows only tasks tied to that person (`actions/agent_attribution/principal_tie.py`); the person an agent *says* it worked for is a declaration and ties nothing. A task is tied when it cites (`delegation_id`) a grant from this person to this agent that was already recorded and active when the task was issued (a grant recorded later with an earlier start proves nothing), or when it cites none, this person is the only one whose grant to the agent was active then, their lineage link is verified and the task names nobody else. A grant made by another agent leaves the person behind it unknown, so it never makes someone the only one. Each shown row says which in `principal_basis`: `cited_grant_made_by_person`, `cited_grant_recorded_by_another` (someone other than the person recorded the grant) or `only_person_with_a_grant`. A task tied to nobody is left out and counted in `unassigned_tasks` with the gap `tasks_not_tied_to_one_person`; a task that belongs to someone else is left out and not counted, so the count never reveals another person's activity. When an agent's grants cannot all be read (an error, or a full 200-row page) no task is tied by them, the gap is `agent_grants_unreadable` and the timeline is `degraded`. Records are held to the same rule: one that an exact link ties to a task not shown to this person is left out, whether it was reached through a shared record or a weak match, and a record whose owner cannot be read is left out and sets `truncated`. An agent's own timeline still shows all its tasks and records.

Each row carries a `link` state:

- `proven`: an independent record joined by an exact reference, correlation token or signed request.
- `reported_corroborated` or `reported_unverified`: an agent-runtime record, depending on whether an independent record links to it by proof.
- `near_in_time_not_linked`: a record joined only by time, listed with the gap reason.
- `candidate`: any other weaker match.

A verdict the engine `rejected` (for example, records carrying different tasks' tokens) is not a candidate and has no row. A record already proven in the task's chain appears once, as proven, and an unlinked record linked to several of the chain's records is listed once, from its strongest link: an object-reference candidate outranks a time-only match.

Wallets on a row are `controlled_by_person` only with an active wallet-signature link bound to the person; otherwise they are `used_in_task`. The link's subject is the one the proof was signed under: the person's entity ID, or an anonymous ID whose active `anonymous_id` alias is deterministic, held by no other entity, and in the identity namespace the proof was issued in. A probabilistic or shared anonymous alias never makes a wallet controlled. Every link's proof is re-checked on each read with the same rule as a verified wallet binding (evidence still active and unexpired, a past or malformed `expires_at` failing, hashing to the address, bound to the link's subject), so a revoked or expired proof is never control while its link row stays active. A person with more source identities than one scan reads has unknown wallet control rather than an incomplete answer. Unreadable bindings, chains or wallet proofs appear as gaps, never as empty results. The builder only reads.

The same timeline is served inside the 360s, each copy with its own `state`. A copy is `degraded` when a binding, chain or wallet-proof read failed or a cap truncated it, `available` when it has rows or gaps to show, `empty` only when every read succeeded and found nothing, and `unknown` (with the reason) when the timeline could not be built. Each copy is its own `agent_timeline` section, and the section state is the timeline state (`actions/agent_attribution/section.py`). Profile 360 serves it for a person entity across their agents, and its frame binds it to the `agent_delegations` slot. Agent 360 serves it filtered to the exact canonical agent; a runtime reference that does not resolve to exactly one canonical agent is `unknown`. Its frame binds it to the `actor_attribution` slot. Both use the `agent_behavior` (`agent:manage`) read authorization, and without it the section is `suppressed`. Profile 360 also needs an exact tenant entity (otherwise `unknown`), and both need external agent telemetry enabled (otherwise `not_applicable`). Both copies are current state: with a time window they are `unknown`. When a copy is `available` or `degraded`, it lists one evidence reference per proven row (`agent_correlation:<observation or task ref>`) and emits one observed `agent_attribution_timeline` claim routed to its slot. Reported, candidate and near-in-time rows are shown but never cited. Experience360 frames therefore show the timeline whenever it is `available`, whatever the state of the sibling sections.

The Access Kit (CLI and MCP, WO-13 decision 4) names exactly four of these routes as query capabilities: `GET /timeline` (`attribution.timeline.read`), `GET /tasks/{task_ref}/chain` (`attribution.task_chain.read`), `GET /findings` (`attribution.findings.list`) and `GET /findings/{finding_id}` (`attribution.finding.read`). They count against the per-credential Access Kit cap, are audited as Access Kit interactions and are valid for delegated MCP OAuth tokens. Every other route here, including opening and reviewing findings, is refused with `403 ACCESS_KIT_CAPABILITY_UNAVAILABLE` when the call is marked as coming from the CLI or MCP.

Origin attribution (Workstream B; `docs/architecture/ORIGIN-ATTRIBUTION.md`) mounts beside these routes under `/v1/observability/agent/origins`, only when agent correlation is enabled, and answers in the standard `APIResponse` envelope:

| Method | Path | Permission | Behavior |
|---|---|---|---|
| `POST` | `/records` | write | Stores one origin record (`initiation`, `run`, `model_invocation`, `application_entry` or `effect`) as a correlation observation. The same `record_id` with the same body is idempotent (`duplicate: true`) and finishes an ingest that failed part-way; a different body is `409`; an invalid record is `422`. An `application_entry` presenting an `X-Aether-Origin-Receipt` value is checked for signature, tenant, audience, expiry, request and bound principal; a genuine receipt on another request is recorded as a replay. |
| `PUT` | `/account-mappings/{mapping_ref}` | admin | Declares which issuer account maps to which person; a human initiation's user is `confirmed` only when its `issuer` and `external_subject` both match the mapping. |
| `GET` | `/account-mappings` | admin | Lists the tenant's account mappings. |
| `DELETE` | `/account-mappings/{mapping_ref}` | admin | Revokes a mapping (audited as `origin.account_mapping.revoked`); `404` when it does not exist. Initiations that named it stop binding a person on the next read. |
| `GET` | `/requests/{request_ref}/explain` | read | One request's origin chain (by request ID, which may contain `/`, entry record ID or receipt ID): `hops`, `effects`, `summary` and `gaps` (`dangling_ref`, `cycle`, `hop_limit`, `read_budget`, `candidates_truncated`), each field with its own state (`confirmed`, `reported`, `candidate`, `conflicting`, `unknown`, `withheld`). At most 64 hops and 2,000 store reads. Records at the same hop that disagree on the user or caller make that field `conflicting`. `404` when nothing in this workspace matches. The user (mapped or claimed) is withheld from non-admins. |
| `GET` | `/coverage` | read | Per-hop state counts for `from`/`to` (default 7 days, at most 31; a bad window is `422`), plus `no_initiation`, `user_unknown`, `child_model_unknown`, `receipts_replayed`, `chains_truncated` and `unknown_labels`; hops a truncated chain never reached count as `unresolved`, not `missing`. Resolves at most 5,000 entries and 250,000 store reads, and sets `sampled` beyond either. `reporting` says whether origins still arrive while agents work: `reporting`, `quiet` (no work either), `silent` (work, and no origin at all), `stopped` or `unknown` (the work could not be read, so its count is null). |

Every allowed, recorded Access Kit call returns an `X-Aether-Origin-Receipt` header (exposed through CORS) bound to the authenticated principal by a keyed fingerprint, and records its receipt ID on the audit row. The Access Kit names the two origin reads as query capabilities, `origins.explain.read` and `origins.coverage.read`, valid for delegated MCP OAuth tokens; recording origins and declaring account mappings are refused for CLI- or MCP-marked calls (`ACCESS_KIT_CAPABILITY_UNAVAILABLE`).

A suspicious-activity finding (`actions/agent_attribution/finding.py`, WO-13 decision 7) composes three existing reads for a person: the lineage investigation read, the shared timeline and the Risk360 signals of a bounded agent set: the timeline's agents first, then lineage agents (authority crossings, revoked, unresolved and active agents, cluster samples), at most 25; a cut set marks `risk_signals` as `partial:agent_cap`. Each observation cites its evidence and is labelled only `unusual` (a Risk360 signal on the agent, an authority-boundary crossing, a revoked agent still active, a shared-infrastructure cluster of two or more agents, a triggered fan-out indicator) or `unexplained` (an unresolved agent, a `reported_unverified` row, a `near_in_time_not_linked` row). Each observation kind carries at least two open competing hypotheses, and the finding lists the proven rows as actions and the timeline's gaps. `verdict` is always `null`, and `source_completeness` names any read that failed rather than treating it as empty. When nothing is observed the result is `nothing_observed`: it is returned, never stored, and says it is not a clearance. Tasks on the person's agents that could not be tied to one person are not in the finding; `unassigned_tasks` counts them, `source_completeness.timeline` is then `partial:unassigned_tasks`, and the `nothing_observed` note names the count. Findings opened now carry `task_ownership_checked: true`. One saved before timelines checked whose task it was may hold another person's work, so every read of it leaves out its actions, gaps, `reported_unverified` and `near_in_time_not_linked` observations and any review reference to them, and sets `task_records_withheld: true` with `source_completeness.timeline` `withheld:saved_before_ownership_check`. Review notes are shown as written. The stored record is unchanged; opening a new finding reads the checked timeline. A review is stored beside the finding (`reviewer_asserted` for `malicious` or `benign`) with `observations_changed: false`; it never edits the observations or hypotheses. Reviews are appended under compare-and-set on `review_revision`, so concurrent reviewers never overwrite each other's conclusions. Findings live in `agent_suspicious_activity_findings` and are erased by the `agent_lineage_projection` DSR plane with the person or any agent they name; erasure reads every page of the tenant's findings before deleting.

Only links with proof-class evidence project to the graph, as `CORRELATED_ACROSS_SOURCES` edges. See `docs/architecture/blueprints/universal-connector-runtime/agent-source-roles.md`.

For agent events the default synchronous path reports mutations built and persisted.
With `AGENTIC_OBS_CANONICAL_SPINE_ENABLED` or an enrolled canary tenant, the
response reports `graph_projection_status="queued"`. The queued count is the
number of outbox rows written. The relay and Silver projection run later.

### Agentic Account / MCP / Tool Observability

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/observability/agent/events` | Observe a generic agent activity event (MCP tool call, activity record, risk signal) |
| POST | `/v1/observability/agent/accounts` | Observe an external agentic account linkage |
| POST | `/v1/observability/agent/tools` | Observe an agent tool invocation |
| GET | `/v1/observability/mcp/observations/{observation_id}` | Inspect a tenant-scoped report, current access, dated delegation context and an optional predecessor |
| POST | `/v1/observability/mcp/intelligence` | Requires `read` and excludes delegated MCP OAuth. Returns bounded evidence for a subject, two subjects, a market or a receipt |
| POST | `/v1/observability/mcp/observations` | Queue a mapped financial feed record from an approved reader |
| POST | `/v1/observability/mcp/collector-health` | `write`. What a collector at the tenant says about itself: up to 50 `streams` with state, `checked_at`, pause and failure counts, plus `expected_every_seconds`. Only the newest statement per stream is kept, at most 1,000 streams. It is shown in the source inventory and decides nothing. 422 for a `checked_at` in the future |
| DELETE | `/v1/observability/mcp/collector-health/{integration_id}` | `write`. Remove the statements of a collector that was taken down. Its reports stay |
| GET | `/v1/observability/financial-accounts` | `read`. Accounts Aether reads for the tenant, the supported providers and `schedule_enabled`. Never a key |
| POST | `/v1/observability/financial-accounts` | `admin`. Connect an account. 422 when the key can trade or move money, 409 when the provider cannot say and `read_only_confirmed` is missing |
| PATCH | `/v1/observability/financial-accounts/{connection_id}` | `admin`. Pause, resume or replace the key. 409 when the new values name another account |
| POST | `/v1/observability/financial-accounts/{connection_id}/sync` | `admin`. Read what is new now. Once the account's recorded rights were withdrawn the provider is not asked and the state is `rights_missing` |
| DELETE | `/v1/observability/financial-accounts/{connection_id}` | `admin`. Delete the stored key and stop reading |
| POST | `/v1/observability/agent/mcp` | Observe an MCP server connection |
| POST | `/v1/observability/agent/risk-signals` | Record an agent risk signal |

Agent events require `tenant_id`, `event_name`, `actor.actor_type`,
`object.object_type` and `action.name`. The server derives provenance. Use
`source.provider` to identify the feed. Both execution flags stay false.

**Event names (agentic family):** `agentic_account_observed`, `agentic_account_connected_observed`, `agentic_account_disconnected_observed`, `agent_budget_observed`, `agent_budget_changed_observed`, `agent_permission_observed`, `agent_mcp_connection_observed`, `agent_tool_observed`, `agent_tool_invocation_observed`, `agent_activity_observed`, `agent_risk_signal_observed`, `agent_notification_observed`

#### Provider-independent MCP feeds

Send `outage` with a provider name for `propagation` to model that provider
failing. Do not combine it with `instrument`, `shock` or `provider`. Delegation
reports carry `authority`, with `inside`, `outside` or `unknown` per agent.
Each scan covers 500 reports that name the subject. Propagation and control
scan every actor's reports.

Intelligence responses include `lineage` between visible receipts with
a shared actor and explicit reference. Reconciliation lists
`unit_mismatches` and `role_mismatches`. Group `flows.net` separates
signed booked movements by provider, network, instrument and unit.
`flows.excluded` identifies receipts omitted from that calculation.
These values reflect bounded authorized evidence. Check gaps before
interpreting a partial page.

The [integration guide and runnable examples](../product/public/developers/mcp-feeds.md) cover
market quotes, custom queries, perpetuals, wallets, payments and arbitrary
numeric feeds. Send one mapped record with tenant write permission to
`POST /v1/observability/mcp/observations`. Both agentic observability and
MCP must be enabled. The endpoint accepts an open provider label and a
stable SHA-256 record ID from the reader. It always uses the durable
outbox, regardless of the legacy agent route rollout. Only an explicit
existing tenant subject can receive a contextual edge. Human links require
`financial_activity` consent. Public samples cannot include subjects.
Mapped participants may include a requester, operator, principal, approver,
wallet, payer or payee. Reports may reference one earlier accepted feed
observation with a shared subject. Changed content under an existing key
returns 409. A reader submits a source correction as a new record with
`supersedes_record_id` set to the earlier record ID. Only the same integration
can replace its own report. Both receipts stay readable, and reads flag the
earlier one as `corrected`. A tenant read checks the participants again and returns 404
when evidence is unavailable. Only dated, consented graph relationships
can yield a delegation match. Action scope remains unchecked.

The intelligence POST is a read with current participant checks. Choose
`footprint`, `relationships`, `wallet`, `trace`, `compare`, `delegation`,
`market`, `gaps`, `outcome`, `cost`, `exposure`, `reconcile`, `portfolio`,
`liquidation`, `lifecycle`, `profitability`, `capital`, `control`, `replay`,
`anomalies`, `propagation` or `completeness`. The last ten add an `analysis`
object with `kind`, `method`, `reports_considered`, named `sections` of rows
that cite their `receipts`, and `excluded` receipts with reasons. Each section
holds up to 50 rows. Replay adds up to 24 graph `frames`. `shock` is a percent
price change from -100 to 1000 for `liquidation` and `propagation`.
`propagation` requires `instrument`. `completeness` without a subject covers
public samples. Scenarios are not forecasts and co-reported actors are not
treated as owners. A private
search requires a subject. Trace and outcome start from a receipt. The
scan considers up to 500 tenant feed records and returns 40 reports by
default, at most 100. For searches other than trace and outcome, pass
`next_cursor` as `cursor` with the same query, even after an empty scan.
`page_cursor` rereads a page. Cursors bind to the tenant and query, expire
after one hour and keep a fixed cutoff. A mismatch returns 422. Each read
checks current permissions. Import order separates scans and event time
orders results within a scan. Cost components and comparisons are
page-specific. Duplicate and reversal checks cover the accessible scan.
Corrections of the scanned records are loaded wherever they are, and
`correction_withheld` marks one that names an inaccessible actor. A daily limit on a
budget that agents share answers `unknown` with `shared_budget_not_read_whole`
unless the agent alone exceeded it. Bridge
crossings leave `from_network` and `to_network` null, with
`direction_not_reported`, unless signed amounts or the payer and payee state the
direction. Explicit traces follow up to 12 receipts. An
`as_of` cutoff checks both observation and receipt times. Read state,
gaps and truncation before interpreting totals. Receipt reads check
the stored payload digest independently of the upstream evidence basis.
Receipt-based market reads match any specified network and currency.
The receipt GET includes `public_sample: true` and the declared `source`
server, tool and integration aliases on public samples. It omits both
fields on private samples. Reader-guide units shown in the browser are
display hints. The returned `metric_units` map remains the submitted one.
Cost components use the payer, revenue uses the payee and savings use the
subject. Missing monetary roles default to the subject. Repeated or
reversed components are checked across accessible filtered receipts before
the display limit. A partial result can still omit earlier activity.
Cost groups retain `omitted` receipt IDs and add `exclusions` entries
with the receipt, original metric and reason codes. Exchange and perpetual
fill aliases `commission` and `fee` are compared as `trading_commission`.
Conflicting aliases in one receipt are excluded. No currency is inferred
from a symbol. Unlinked expenses surface a `missing_event_reference` gap.

#### Crypto and agent observations

Send source reports to `POST /v1/observability/agent/events` with the usual
authenticated write permission. Use a stable integration ID per account and
a distinct provider event ID per record. Supply the existing tenant agent
reference to see its relationships in the graph. For example, a funding
observation carried over MCP can use this body.

```json
{
  "tenant_id": "tenant-a",
  "event_name": "agent_activity_observed",
  "source": {"provider": "privy", "integration_id": "wallet-1", "provider_event_id": "funding-37"},
  "actor": {"actor_type": "agent", "actor_id": "agent-1"},
  "object": {"object_type": "transfer"},
  "action": {"name": "funding", "status": "observed"},
  "economics": {"asset": "USDC", "amount": "12.50", "rail": "wallet", "network": "eip155:8453"},
  "mcp": {"server_name": "wallet-reader"}
}
```

The provider IDs in `packages/shared/agentic-observability.ts` describe
source labels. Entries such as `rail`, `turnkey`, `safe`, `lighter`, and
`jupiter_perps` accept normalized envelopes without provisioning provider
credentials. The Python `aether_agentic.build_crypto_observation` helper also
maps the following record shapes. Authenticate incoming data before mapping
it. Submit the returned envelope with `.to_dict()` to the route above.

| Helper kind | Input record | Economics |
|---|---|---|
| `perpetual_fill` | Hyperliquid, dYdX, OKX, Bybit, Binance or Deribit account fill | Native quantity, price, side and instrument on `agent_trade_fill_observed` |
| `funding` | Privy funding data, Bridge transfer or Circle transfer | Privy destination amount, Bridge source amount or Circle money object |
| `x402_requirement` | One x402 v1 or v2 payment option for `x402`, `coinbase_x402`, `payai` or `thirdweb` | Atomic amount and advertised network. Give each option a distinct ID |
| `erc20_transfer` | EVM Transfer log from Alchemy, QuickNode, Infura or Ankr | Token contract and raw integer amount |
| `spl_transfer` | Parsed Solana transferChecked from Helius, QuickNode or Alchemy | Mint and raw integer amount |

For read-only polling, pass a configured JSON-RPC result callable to
`read_wallet_transfers` for one wallet and transaction hash, or a read-only
CCXT client's bound `fetch_my_trades` to `read_perpetual_fills` for one page
of a perpetual swap market. The caller owns consent, credentials, scheduling,
pagination, and submission. These helpers make no signing or execution calls.
Use decimal strings for fractional values and `amount_atomic` for unscaled
token units. The latter never enters the large-amount risk check.

Optional MCP metadata accepts server name, tool name and protocol version.
Keep URLs, arguments, signatures and secrets out of envelopes. Use
`agent_tool_invocation_observed` for actual tool use. A payment requirement
or trade report does not verify a settlement or authorize an action.

### x402 Protocol Observability

All x402 endpoints observe external x402 protocol interactions. AETHER never signs, submits, or settles x402 payments.

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/observability/x402/interactions` | Observe an x402 interaction (resource request → challenge lifecycle) |
| POST | `/v1/observability/x402/challenges` | Observe an x402 HTTP 402 challenge received by an external agent |
| POST | `/v1/observability/x402/requirements` | Observe an x402 payment requirement record |
| POST | `/v1/observability/x402/signatures` | Observe an externally-signed x402 payment (`signed_by_external=true`, `execution_by_aether=false`) |
| POST | `/v1/observability/x402/verifications` | Observe an x402 payment verification result |
| POST | `/v1/observability/x402/settlements` | Observe an externally-executed x402 settlement (`settlement_by_external=true`, `execution_by_aether=false`) |
| POST | `/v1/observability/x402/resource-access` | Observe an x402 resource access outcome (granted/denied) |

**Event names (x402 observability family):** `x402_resource_request_observed`, `x402_challenge_observed`, `x402_payment_requirement_observed`, `x402_signature_observed`, `x402_verification_observed`, `x402_settlement_observed`, `x402_resource_access_observed`, `x402_resource_access_denied_observed`, `x402_failure_observed`, `x402_replay_risk_observed`, `x402_provider_observed`

### Agent Communication Observability

Observe agent inboxes, messages, attachments, and extracted entities. AETHER never sends or replies to messages.

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/observability/agent-comm/inboxes` | Observe an agent inbox from an external communication provider |
| POST | `/v1/observability/agent-comm/messages` | Observe an inbound or outbound agent message |
| POST | `/v1/observability/agent-comm/attachments` | Observe a message attachment |
| POST | `/v1/observability/agent-comm/extractions` | Observe an extracted entity (OTP, invoice, receipt, calendar intent, support case) |

**Entity types for extractions:** `otp`, `invoice`, `receipt`, `calendar_intent`, `support_case`, `payment_reference`, `amount`, `other`

**Event names (agent-comm family):** `agent_inbox_observed`, `agent_email_address_observed`, `agent_thread_observed`, `agent_message_received_observed`, `agent_message_sent_observed`, `agent_reply_observed`, `agent_attachment_observed`, `agent_attachment_parsed_observed`, `agent_otp_detected_observed`, `agent_invoice_detected_observed`, `agent_receipt_detected_observed`, `agent_calendar_intent_observed`, `agent_support_route_observed`, `agent_semantic_search_observed`, `agent_data_extraction_observed`

### External Account Observability (Robinhood-style)

Observe external brokerage accounts, trade intents, order fills, portfolio snapshots, and budgets. AETHER never places, modifies, or cancels orders.

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/observability/external-accounts` | Observe an external agentic account linkage |
| POST | `/v1/observability/external-accounts/brokerage` | Observe an external brokerage account |
| POST | `/v1/observability/external-accounts/portfolio-snapshots` | Observe a portfolio snapshot |
| POST | `/v1/observability/external-accounts/order-observations` | Observe a trade order (executed externally, `execution_by_aether=false`) |
| POST | `/v1/observability/external-accounts/budget-observations` | Observe an agent budget state |

**Event names (Robinhood-style family):** `agent_strategy_observed`, `agent_trade_intent_observed`, `agent_trade_order_observed`, `agent_trade_fill_observed`, `agent_trade_rejection_observed`, `agent_position_observed`, `agent_portfolio_snapshot_observed`, `agent_performance_snapshot_observed`, `agent_disconnect_observed`

### Kyber Admin — Agentic Observability

Operator-only read routes. Require `admin` permission.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/agentic-observability/overview` | Agentic observability overview across all tenants |
| GET | `/v1/admin/kyber/agentic-observability/agents/{agent_id}` | Single agent observability view |
| GET | `/v1/admin/kyber/agentic-observability/risk` | Risk signals overview |
| GET | `/v1/admin/kyber/agentic-observability/x402` | x402 protocol observability overview |
| GET | `/v1/admin/kyber/agentic-observability/replay` | x402 replay risk signals |
| GET | `/v1/admin/kyber/agentic-observability/inboxes` | Agent inbox observability overview |
| GET | `/v1/admin/kyber/agentic-observability/external-accounts` | External account observability overview |

### No-Execution Invariant

Every observability route enforces `execution_by_aether = false`. Violations return HTTP 422:
```json
{ "detail": "execution_by_aether must be false. AETHER does not execute." }
```

Fields enforced at both the Pydantic model layer (`Literal[False]`) and the route layer (`_check_no_execution()`).

---

## Provider Corpus + Data Lake Routes

### Tenant — Data Rights (`/v1/integrations/data-rights/*`)

Feature-flagged (`AETHER_CONNECTOR_DATA_RIGHTS_ENABLED`). Tenant API key required.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/integrations/data-rights` | List data rights grants for caller's tenant |
| POST | `/v1/integrations/data-rights/grants` | Create a tenant-source grant; `source_relationship` (`personal_account` or `organization_system`) and a matching `raw_data_owner` are required |
| GET | `/v1/integrations/data-rights/grants/{grant_id}` | Get one grant |
| POST | `/v1/integrations/data-rights/grants/{grant_id}/revoke` | Revoke a grant (immediate denial). Also lists the clean-up work the grant leaves behind |
| POST | `/v1/integrations/data-rights/policy-check` | Run a named policy check against a grant |

All permission fields default to false, including tenant-lake, tenant-graph, and tenant-insights uses. A create request must explicitly grant each intended use. `tenant_export_allowed` records that the data may leave in exports (`generated_output_rights.tenant_license.export`) and is accepted only with `raw_data_owner: tenant`; otherwise the request returns 400 `export_requires_tenant_owned_data`. Grant records and append-only create/revoke lifecycle events persist through the canonical tenant-scoped rights repository; tenant grant reads and revocations are scoped in the repository itself. This persistence does not change feature-flag defaults or enable provider ingestion.

Every grant carries a `source_relationship` (legacy rows read `unclassified` and cannot be created). The tenant route accepts only `personal_account` and `organization_system`: any operator relationship (`partner_feed`, `olympus_source`, `public_reference`, `internal_system`) returns 403, the reserved `olympus` scope is refused, and a failed classification (`raw_data_owner` not matching the relationship, a `connector_class` incompatible with it, `personal_account` without a subject and consent basis) returns 400. The relationship is descriptive and can only deny; it never authorizes use.

### Tenant — BYOK Key Rotate / Revoke / Verify (`/v1/providers/keys/*`)

Tenant API key required.

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/providers/keys/{provider}/rotate` | Re-encrypt credential with a new API key |
| POST | `/v1/providers/keys/{provider}/revoke` | Disable credential (retains audit record) |
| POST | `/v1/providers/keys/{provider}/verify` | Return safe key metadata without exposing the raw key |

Responses include `masked_identifier` only (`****{hash_suffix}`). Raw keys are never returned. BYOK credential does not confer lake ingestion rights, Olympus baseline use, model training, or aggregate use — those require a separate `DataRightsGrant`.

### Kyber Admin — Provider Source Catalog (`/v1/admin/kyber/providers/*`)

Feature-flagged (`KYBER_PROVIDER_SOURCE_CATALOG_ENABLED`). Operator permission required.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/providers/catalog` | All 30+ Olympus provider entries |
| GET | `/v1/admin/kyber/providers/overview` | Summary stats by phase and implementation status |
| GET | `/v1/admin/kyber/providers/{provider_id}` | Single provider detail |
| GET | `/v1/admin/kyber/providers/{provider_id}/cost` | Cost profile |
| GET | `/v1/admin/kyber/providers/{provider_id}/rate-limits` | Rate limit profile |
| GET | `/v1/admin/kyber/providers/{provider_id}/provenance` | Provenance status |
| GET | `/v1/admin/kyber/providers/{provider_id}/lake-manifest` | Source manifest |
| POST | `/v1/admin/kyber/providers/{provider_id}/sync` | Trigger sync (credential-gated) |
| POST | `/v1/admin/kyber/providers/{provider_id}/validate-policy` | Validate against policy gates |

### Kyber Admin — Dune Data Lake (`/v1/admin/kyber/dune/*`)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/dune/access-modes` | Three Dune access modes (API, Datashare, Sim) with implementation status |
| GET | `/v1/admin/kyber/dune/chains` | P0/P1/P2 chain extraction plans |
| GET | `/v1/admin/kyber/dune/extraction-products` | 10 extraction product specs |

### Kyber Admin — Lake Observability (`/v1/admin/kyber/lake/*`)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/lake/source-manifests` | All source manifests |
| GET | `/v1/admin/kyber/lake/capacity` | Estimated vs actual capacity by lake layer |
| GET | `/v1/admin/kyber/lake/coverage` | Source coverage by layer |
| GET | `/v1/admin/kyber/lake/quarantine` | Quarantined Bronze records summary |

### Kyber Admin — Feature Intelligence (`/v1/admin/kyber/features/*`)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/features/source-model-matrix` | Provider → ML model mapping |
| GET | `/v1/admin/kyber/features/unique-signal-backlog` | 5 unique cross-source signal feature status |

### Kyber Admin — Anti-Distillation (`/v1/admin/kyber/intelligence/*`)

Operator permission required.

Anti-distillation enforcement on intelligence query endpoints is activated by `AETHER_ANTI_DISTILLATION_ENABLED=true`. When enabled, wallet risk and profile endpoints run pattern detection (rapid diverse-query, honeypot wallet, sequential enumeration) on every request and emit audit events on suspicious activity. Honeypot wallet queries return `403 Forbidden`. Score precision is binned by plan tier (`ALPHA=0.1`, `BETA=0.05`, `GAMMA=0.01`, `DELTA/EPSILON/OMICRON/OMEGA=0.001`).

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/intelligence/anti-distillation` | Suspicious query patterns, alerts, honeypot queries, and score-binning stats |

### Kyber Admin — Data Rights (`/v1/admin/kyber/data-rights/*`)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/admin/kyber/data-rights` | All data rights grants (operator-scoped view) |
| POST | `/v1/admin/kyber/data-rights/grants` | Onboard a `partner_feed`, `olympus_source`, `public_reference` or `internal_system` grant (Kyber operator; any other relationship returns 403, a failed classification 400). `olympus_source` and `internal_system` grants, and every `olympus_provider` grant, use the reserved `olympus` scope (otherwise 400 `olympus_scope_required`); `partner_feed` requires a `contract_id` |

---

## Fraud Intelligence APIs

These endpoints are gated by feature flags (`FEATURE_FRAUD_NETWORKS`, `FEATURE_FLOW_TRACE`, `FEATURE_RISK_OVERLAYS`). Disabled flags return 404.

### Fraud decision review

`POST /v1/fraud/decisions/{decision_id}/review` (`{review_state}`) and
`POST /v1/fraud/decisions/{decision_id}/suppress` (`{suppression_reason}`) need
`fraud:review`. The reviewer recorded is the authenticated caller; a
`reviewed_by` in the body is accepted from older clients and ignored. The review
is the human-review evidence for an automated decision (GDPR Art. 22).

### Fraud Networks (`/v1/fraud/networks/*`)

| Method | Path | Permission | Description |
|--------|------|-----------|-------------|
| POST | `/v1/fraud/networks/build` | `fraud:write` | Build a fraud network from anchor entities |
| GET | `/v1/fraud/networks` | `fraud:read` | List networks for tenant (filter by status) |
| GET | `/v1/fraud/networks/{network_id}` | `fraud:read` | Get network detail |
| GET | `/v1/fraud/networks/{network_id}/graph` | `fraud:read` | Cytoscape-ready graph payload |
| GET | `/v1/fraud/networks/{network_id}/members` | `fraud:read` | Member list with roles and risk scores |
| GET | `/v1/fraud/networks/{network_id}/evidence` | `fraud:read` | Evidence references |
| POST | `/v1/fraud/networks/{network_id}/refresh` | `fraud:write` | Re-run detection pipeline |
| POST | `/v1/fraud/networks/{network_id}/open-investigation` | `fraud:write` | Create investigation case and link network |
| POST | `/v1/fraud/networks/{network_id}/annotate` | `fraud:write` | Add annotation |
| POST | `/v1/fraud/networks/{network_id}/suppress` | `fraud:write` | Suppress network |
| POST | `/v1/fraud/networks/{network_id}/escalate` | `fraud:write` | Escalate network |
| POST | `/v1/fraud/networks/{network_id}/takedown` | `fraud:evaluate` | Close network + invalidate the attribution it produced (re-attribution, retains evidence); returns a `reattribution` summary |

### Flow Trace (`/v1/flow-trace/*`)

| Method | Path | Permission | Description |
|--------|------|-----------|-------------|
| POST | `/v1/flow-trace/trace` | `fraud:write` | Trace every transfer from an anchor entity by its own ID and asset; `partial` and `partial_reasons` say what was not covered |
| GET | `/v1/flow-trace` | `fraud:read` | List traces for tenant |
| GET | `/v1/flow-trace/{trace_id}` | `fraud:read` | Get trace detail |
| GET | `/v1/flow-trace/{trace_id}/paths` | `fraud:read` | All discovered paths with pattern tags |
| GET | `/v1/flow-trace/{trace_id}/sources` | `fraud:read` | Source nodes |
| GET | `/v1/flow-trace/{trace_id}/sinks` | `fraud:read` | Sink nodes |
| GET | `/v1/flow-trace/{trace_id}/cycles` | `fraud:read` | Detected cycle nodes |

### Risk Overlay (`/v1/risk-overlays/*`)

| Method | Path | Permission | Description |
|--------|------|-----------|-------------|
| POST | `/v1/risk-overlays/fraud` | `fraud:write` | Build risk overlay from fraud network |
| POST | `/v1/risk-overlays/flow` | `fraud:write` | Build risk overlay from flow trace |
| GET | `/v1/risk-overlays` | `fraud:read` | List overlay snapshots |
| GET | `/v1/risk-overlays/{overlay_id}` | `fraud:read` | Get overlay snapshot |

A build whose source network or trace does not exist for the caller's tenant
returns 404; no snapshot is stored and no event is published. Scores are never
fabricated: a node, edge or path with no numeric source score carries
`risk_score: null` (and `confidence: null`), a flow node's score averages only
its scored paths, and the overlay reports `overlay_risk_score: null` with
`score_state: "unscored"` when nothing in it is scored (`"scored"` otherwise).
| POST | `/v1/admin/kyber/data-rights/grants/{grant_id}/revoke` | Operator-initiated revocation |


### Delivery Management (`/v1/delivery/*`)

| Method | Path | Permission | Description |
|--------|------|-----------|-------------|
| GET | `/v1/delivery/intents` | `delivery:read` | List DeliveryIntent records for tenant |
| GET | `/v1/delivery/jobs` | `delivery:read` | List DeliveryJob records for tenant |
| GET | `/v1/delivery/jobs/{id}/attempts` | `delivery:read` | List DeliveryAttempt records for job |
| GET | `/v1/delivery/jobs/{id}/receipt` | `delivery:read` | Get ProviderReceipt for job |
| POST | `/v1/delivery/jobs/{id}/replay` | `kyber:operator` | Re-queue dead-letter job (Kyber only) |
| GET | `/v1/delivery/links` | `delivery:read` | List ExternalResourceLink records for tenant |

### Inbound Webhooks (`/v1/notifications/webhooks/*`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/v1/notifications/slack/callback` | Slack signing secret | Slack interactive action callback; written to WebhookInbox before processing |
| POST | `/v1/notifications/webhooks/linear/events` | Linear-Signature HMAC (`DELIVERY_LINEAR_WEBHOOK_SECRET`) | Linear issue/event webhook; persisted to WebhookInbox and processed async |
| POST | `/v1/notifications/webhooks/jira/events` | X-Hub-Signature-256 HMAC (`DELIVERY_JIRA_WEBHOOK_SECRET`) | Jira issue webhook; persisted to WebhookInbox and processed async; `404` unless `INBOUND_JIRA_WEBHOOK_ENABLED` is on (off by default) |
| POST | `/v1/notifications/webhooks/aether/callback` | X-Aether-Signature HMAC (bound delivery channel secret) | Generic signed outcome callback from webhook delivery targets |

The receiving tenant of an inbound outcome is never read from the request: the
routes ignore `X-Aether-Tenant-ID` and `?tenant_id=`, and the inbox processor
derives the tenant from the stored `ExternalResourceLink` the delivery resolves
to, together with that link's receipt and delivery job:

- Linear — the link on `data.id`; where the bound delivery stored an
  organisation, the event's `organizationId` must match it (the issue may since
  have moved to another team); otherwise, where it stored a team, the event's
  team (`data.teamId`) must match. `webhookTimestamp` is required and must be
  within 60 seconds of receipt.
- Jira — the link on the issue key, accepted only when the `issue.self` host is
  the Jira site the bound job created the issue on (issue keys repeat across
  sites). The route answers `404` unless `INBOUND_JIRA_WEBHOOK_ENABLED` is on;
  it is off by default until per-connection secrets exist.
- Aether callback — the link on the body's `delivery_id`; the signature is
  verified with that delivery channel's own secret (a platform-wide secret never
  verifies), and `X-Aether-Timestamp` (unix seconds) is required within 300
  seconds of receipt. A delivery job without a `provider_config.secret_ref` is
  sent unsigned (counted as `delivery_webhook_unsigned_total`), so its callbacks
  never verify.

Receipt time is the inbox row's `received_at`, or its `created_at` for rows
stored before `received_at` was recorded. A callback that matches no stored
delivery, or deliveries in more than one tenant, is dead-lettered as
`unbound_delivery` and never routed; one that fails verification is
dead-lettered as `signature_unverified`. Both count in
`delivery_inbox_dead_lettered_total{provider,reason}`. The delivery
worker records the delivery intent's source on the link as `aether_object_type`
/ `aether_object_id`, and an inbound outcome only changes that object: a
`suggestion` gets its `outcome_state` (through the tenant-checked
`SuggestionRepository.patch`), a `notification` its last external outcome
(`last_external_outcome` / `last_outcome_at` in its `operator_context`; skipped
when it belongs to another tenant), and an `action` delivery records
the outcome event only. Links written before those fields existed fall back to
their legacy `resource_type` / `resource_id` / `notification_id` keys. Ids
carried in the provider payload are never used. Likewise, a confirmed delivery receipt
marks the source suggestion `delivered` only within the delivery job's tenant.

The legacy public connector route `POST /v1/integrations/webhooks/{connector}`
resolves a Shopify delivery's tenant from its shop domain — the
`X-Shopify-Shop-Domain` header, else the body `domain`, which must agree when
both are present — and that domain must match exactly one enabled Shopify
connector binding (stored domains are compared without scheme, trailing slash
or case). That tenant's own secret must then verify the HMAC over the raw body.
Other non-comms
connectors scope the secret lookup by `X-Aether-Tenant-ID` and must verify with
that tenant's own stored secret. Every denial past connector lookup returns the
same generic `400 webhook rejected`, so the response does not reveal whether a
tenant, connector, or secret exists.

Comms provider webhooks (`/v1/integrations/webhooks/comms/*`, ADR-C11) use
server-controlled durable endpoint ids; tenant ownership is resolved from the
`whe_` registry, never a request header:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/v1/integrations/webhooks/comms/{connector}/{endpoint_id}` | Provider-native signature (SendGrid ECDSA / Customer.io HMAC / endpoint id possession) | Normalized comms event receiver; unknown/revoked ids and disabled connectors return a uniform closed denial. `endpoint_secret` providers (Mailchimp, Postmark) authenticate by possession of the resolved id; signing providers require their configured key |
| GET | `/v1/integrations/webhooks/comms/{connector}/{endpoint_id}` | endpoint id possession | Setup validation probe for GET-probing providers (Mailchimp); only connectors declaring `supports_get_validation` answer, others keep the uniform 404 |

## Semantic-Sentiment Intelligence APIs

The semantic-sentiment intelligence plane adds tenant-scoped APIs under `/v1/semantic` for observation creation, observation reads, entity state, entity sentiment, timelines, narrative listing, cascade status, and bounded reprocessing. Kyber operator APIs under `/v1/kyber/semantic` expose fleet health and review queues and require explicit operator scope (the canonical Kyber operator gate, so a customer admin is refused); the route policy classifies by HTTP method, so the declared capability, disclosure and action class of `POST /v1/kyber/semantic/review-queue/{item_id}/resolve` are enforced at the boundary. Review-queue items raised from a source event are idempotent per tenant, queue, subject and event, so a redelivered event does not create a second operator work item. Tenant routes act as the authenticated tenant only: the `x-tenant-id` header is honored in local development alone, `read`/`write` permissions are checked, and a tenant that is not serving is refused.

The APIs return real classified observations from the semantic-sentiment repository, include evidence/model/taxonomy metadata, enforce canonical `camp_*` campaign IDs, and preserve insufficient-data states instead of returning fake zero insights.

Additional semantic-sentiment routes in this iteration include `GET /v1/campaigns/{campaign_id}/semantic-impact`, `GET /v1/campaigns/{campaign_id}/sentiment`, `POST /v1/graph/semantic-overlay`, and `POST /v1/population/semantic-compare`. These routes are tenant-scoped and return bounded overlays or insufficient-data states instead of merging semantic-mediated estimates into ordinary attribution. `POST /v1/graph/semantic-overlay` returns real `edge_overlays` read from durable Gold (`gold_relationship_semantic_state`): each overlay edge is a directed relationship projection (`source_ref` → `target_ref`) carrying relationship, stance, trust, and confidence metadata, restricted to edges touching the requested subject when a `subject_ref`/`subject` filter is given.

Graph reachability is governed, never implied by the routes: the semantic graph projector (`services/api/intelligence/semantic_intelligence/graph_projector.py`, WorkerSpec `semantic_graph_projector` under the `semantic-worker` role) is flag-gated (`SEMANTIC_GRAPH_PROJECTOR_ENABLED`, default OFF) and, per tenant, projects each Gold relationship row as a directed `SEMANTIC_RELATES_TO` edge **through the canonical `GraphMutationGateway`** — never a direct graph write — so the mutation is ledger-recorded in shadow/enforce mode. The pass is idempotent (an edge already present for `(tenant, source, target)` is skipped) and tenant-scoped. `SEMANTIC_RELATES_TO` maps to `RelationshipLayer.EXCLUDED` (a derived analytics overlay, not a human/agent interaction, so enforce-mode validation needs no consent purpose). The overlay route itself never mutates edges.

## Communications Intelligence APIs

The Communications Intelligence plane ingests provider communications through the
generic connector framework and the canonical comms spine. The certified cohort
(ADR-C11) is **Klaviyo, SendGrid, Customer.io, Mailchimp, Postmark, HubSpot,
Iterable, and Braze**; every comms connector is a `BaseConnector` subclass with
`comms.*` data outputs, and catalog manifests are derived from the connector
declarations. All routes are tenant-scoped; operator routes require an explicit
Kyber operator scope and are audited.

Connector setup + synchronization (`/v1/integrations/connectors/*`):

- `PUT /v1/integrations/connectors/{type}` — configure/enable a connector.
  Enabling a communications connector is plan-gated (§20): an over-limit request
  returns `403` with an explicit `upgrade_required` / `quota_reached` reason.
- `POST /v1/integrations/connectors/{type}/sync?since=<ISO8601>` — start a sync;
  `since` selects a historical backfill window, omitted for incremental.
- `GET /v1/integrations/connectors/{type}/sync-runs` — durable sync-run history
  (the customer-visible progress surface; §12.4 fields including cursor movement,
  record counts, and a safe error classification on failure).

Comms webhook endpoint management (tenant-admin; ADR-C11):

- `POST /v1/integrations/connectors/{type}/webhook-endpoints` — mint a durable,
  high-entropy `whe_` endpoint id for a comms connector. The id resolves
  server-side to exactly one (tenant, connector, environment); it is never read
  from an `X-Aether-Tenant-ID` header.
- `GET /v1/integrations/connectors/{type}/webhook-endpoints` — list the tenant's
  comms webhook endpoints.
- `POST /v1/integrations/connectors/{type}/webhook-endpoints/rotate` — rotate
  (revoke + re-mint) an endpoint id.
- `POST /v1/integrations/connectors/{type}/webhook-endpoints/{endpoint_id}/revoke`
  — revoke an endpoint id; revoked ids resolve to a uniform 404.
- Public delivery targets
  `POST /v1/integrations/webhooks/comms/{connector}/{endpoint_id}` (signature
  verification still applies — the endpoint id is routing, not authentication);
  GET-probing providers (e.g. Mailchimp) validate via
  `GET /v1/integrations/webhooks/comms/{connector}/{endpoint_id}`. Comms
  connectors are permanently denied on the legacy header-tenant route (ADR-C11).

Communications tenant surface (`/v1/comms/*`):

- `POST /v1/comms/webhook` — accepts tenant-scoped communication events. A
  typed optional `participant_roster` is accepted only with a configured,
  verified tenant webhook HMAC; the server supplies authoring context and the
  writer requires exact tenant/provider/account identity mappings plus
  source-role evidence. HMAC authenticates the source, not participant identity
  or role. Provider conversation IDs remain source claims until canonical
  Conversation membership and message coverage are joined. The tenant's
  signing secret is read from the credential authority (provider
  `comms_webhook`, active plus in-overlap previous); once one exists every
  delivery must be signed, and an unreadable authority refuses with `503`.
- `POST /v1/comms/webhook-secret` — admin only. Mints or rotates the tenant's
  communications webhook signing secret and returns it once; the previous
  secret keeps verifying for the rotation overlap window.
- `POST /v1/comms/replies` — inbound reply metadata (no bodies). The provider's
  opaque `provider_profile_id` / `provider_recipient_id` are kept so the
  identity bridge resolves the reply's sender exactly; addresses never do.
- `POST /v1/comms/click-tokens` — issues signed per-recipient click tokens
  (tenant-bound, expiring, key-versioned, no raw PII; a supplied
  `recipient_email` is hashed to a tenant-scoped alias) for the sender to
  append to each recipient's links as `?ae=<token>`.
  `POST /v1/comms/click-tokens/tag-links` does the rewriting instead: given one
  message body (`html` and/or `text`), the tenant's own `allowed_hosts`, and up
  to 500 recipients, it returns one copy per recipient (in request order, no
  email echoed) with every link to those hosts tagged, plus the deterministic
  `link_id` for each URL. Each tagged copy also returns its tenant-scoped
  `recipient_alias_id` and `external_message_id`; suppressed recipients come
  back as `status: "suppressed"` with no copy (fail closed). Aether does not
  send the message; `packages/sdk/examples/campaign-sender-python` is the
  reference sender. `POST /v1/comms/click-tokens/verify` returns the
  correlation evidence for one token. At ingestion the token is verified
  against the authenticated tenant and persisted only as a seal bound to that
  event. The Silver dispatcher stamps campaign/message/link lineage on the
  landing touchpoint and, with identity-stitching consent and on the first
  device that opens the link, attributes the visit to the recipient
  (`signed_click`, 0.9) and links the visitor to the recipient's email alias in
  identity resolution. A second device, or a visitor already known as an
  entity different from the known recipient, is recorded as `forwarded_link`
  (0.4) and never reassigned. Visitors are matched by their namespace-scoped
  anonymous or user id, exactly as identity resolution stores them.
- `GET /v1/comms/entitlement` — the tenant's comms plan entitlement, current
  connection usage, and quota state (`allowed` / `quota_approaching` /
  `quota_reached` / `upgrade_required`).
- `GET /v1/comms/suppressions` — the canonical suppression ledger, exposing
  provider-reported vs Aether-enforced state per row. Aether never writes a
  suppression back to the provider (ADR-012).
- `GET /v1/comms/identities/provisional` — provider identities awaiting mapping
  review; `POST /v1/comms/identities/{id}/resolve` maps one to a canonical entity.
- `GET /v1/comms/health` — comms pipeline health plus turnkey activation signals
  (provisional identities, active suppressions, latest sync-run).
- `GET /v1/comms/coverage` — per-provider observation coverage for the tenant:
  identity-bridge mappings (observed/resolved/provisional + resolution rate) and
  active suppressions per registered comms connector, next to each provider's
  declared capabilities. Evidence-grounded — providers nobody has wired yet
  report zero observations, never fabricated completeness.

Communications operator surface (`/v1/comms/admin/*`, Kyber operator scope):

- `GET /v1/comms/admin/sync-runs?tenant_id=…` — sync-run history for a tenant.
- `POST /v1/comms/admin/suppressions/reconcile` — observe-only reconciliation of
  provider-reported suppressions against Aether's canonical set (reports drift;
  never writes back, ADR-012).
- `GET /v1/comms/admin/coverage?tenant_id=…` — per-provider coverage for one
  tenant, or a fleet aggregate across all observed tenants when unscoped.
- Existing audited remediation: `POST /v1/comms/admin/state/rebuild`,
  `/graph/reproject`, `/dsr/erase`. The durable `/dsr/erase` remediation
  propagates across every subject-data plane — measurement/attribution, mobile
  (continuations, installations, client-sync), the semantic-intelligence
  plane (observations, sentiment, Gold aggregate state, review queue), and
  every other `DSR_COMPONENTS` entry (identity, graph, Profile 360, features,
  exports, caches, replay, connectors, financial snapshots, Silver, Bronze, the
  derived agent lineage read model) —
  marking each `dsr_propagation` component with its own receipt.

Provider readiness is truthful: without a credential a provider reports
`credential_missing`, is never marked connected, and the certification harness
reports `credential_turnkey / staging_validation_pending` — never `provider_live`
— until real infrastructure and credentials are supplied.

---

## Integration Catalog Read Model (v8.12.0)

The unified catalog read model
(`services/api/connectors/integrations/connectors/catalog_endpoints.py`)
projects the one-customer catalog — the derived manifests in
`shared/integration_contracts/catalog` (connectors, ad-platforms, payment rails,
credit bureaus) — plus tenant connector records as read-only endpoints. Mounted
inside the connectors gate (`AETHER_CONNECTORS_ENABLED`, default OFF — the same
gate as the ingestion/webhook connector routes). Tenant API key required.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/v1/integration-catalog` | Every connectable manifest as a flat entry (identity key, display name, `experience_category`, readiness state/rank/level, auth, sync, data outputs) in stable experience-grouping order; deferred bureaus (enabled-nowhere) are excluded. |
| GET | `/v1/tenant-integrations` | The tenant's configured connectors with connection facts (`enabled` / `secret_configured` / `sync_status` / `last_synced_at`) plus the manifest's catalog readiness. |
| GET | `/v1/tenant-integrations/sources` | Every source of the tenant in one list, whichever system connected it: native connectors, provider connections, financial accounts, measurement connectors, payment rails, AI visibility sources, label feeds, websites and apps with the SDK, server feeds and collectors the tenant runs itself. Each connection keeps its own entry with accounts, `hosting` (`aether` or `tenant`) and recorded rights. `systems` names each system with `status` `read` or `unavailable`. A collector that reports its health shows it per stream, and reads `silent` once a statement is overdue. |
| GET | `/v1/tenant-integrations/source-authority` | Which source's value stands for one object (`object_kind`, `object_id`, optional `as_of` with time zone and `environment_id`). `standing` is `reported` (one independent upstream), `corroborated` (two or more), `verified` or `disputed`; a disputed answer has no value. A governed read under `RIGHTS_PROJECTION_READ_ROLLOUT` |
| GET | `/v1/tenant-integrations/{integration_id}` | One tenant integration (404 unless the tenant has a stored record for it). |
| GET | `/v1/integration-readiness` | Catalog-level readiness matrix reusing the `CredentialReadiness` ladder + `readiness_rank` (single source). |

### Tenant-contextual joined readiness (`/v1/tenant/integration-readiness`)

The joined *tenant-contextual* readiness graph
(`services/api/graph/readiness_graph/`) is the WS-4
workstream the catalog read model above deferred: it combines the catalog's
provider truth with the tenant's connection record facts under the "Connected
≠ Ready" honesty law.

| GET | `/v1/tenant/integration-readiness` | The joined projection for the calling tenant: every connectable catalog manifest (plus any tenant-configured family the catalog no longer exposes) joined with the tenant's stored connection facts into an evidence-derived `tenant_state` per integration. |
| GET | `/v1/tenant/integration-readiness?experience_category={cat}` | Restrict the projection to one customer experience category (e.g. `advertising_campaigns`). |
| GET | `/v1/tenant/integration-readiness?state={state}` | Restrict to one tenant-contextual state (`available` / `connected` / `ready` / `connection_disabled` / `needs_attention`). |

Item shape and honesty rules:

- `readiness` is ALWAYS the manifest's catalog baseline (`state`/`rank`/`level`) —
  tenant connection evidence can never raise it. An integration that reads
  `connected` may still be `credential_waiting` on the provider axis.
- `connection` carries record facts (`configured`, `connected` — enabled OR
  credential configured OR ever synced — `state`, `enabled`,
  `secret_configured`, `sync_status`, `last_synced_at`, `error_count`,
  `last_error_at`). `connected` is a fact, never a readiness claim.
- `tenant_state` is an evidence-derived connection/attention label, deliberately
  distinct from the `CredentialReadiness` ladder tokens:
  - `available` — no connection record (or a residual record with no fact);
  - `connected` — a connection fact exists and no attention/disabled evidence;
  - `ready` — the ONE claim needing proof on BOTH axes: provider catalog
    `sandbox_validated` or better (rank ≥ 60) AND a currently healthy
    connection. With every connectable manifest at `credential_waiting` today,
    no integration can read `ready` — the honest posture;
  - `connection_disabled` — the tenant turned the connection off;
  - `needs_attention` — at least one concrete signal in `attention_reasons`
    (`provider_off_ramp`, `sync_failed`, `sync_degraded`,
    `credential_missing` — an enabled connection on a credential-bearing
    provider with no configured credential).
- Readiness is never asserted from a parallel token: another tenant's record
  never affects this projection, and the unknown-`state` filter returns an
  error payload rather than fabricating items.

The router is a standalone, cycle-safe module mounted under the same connectors
gate as the catalog read model; it is intentionally absent from the eagerly
imported package surface and wired lazily by the gate next to
`catalog_endpoints.catalog_router`.

---

## Universal Provider Runtime (UPR) APIs (v8.12.0)

The provider-neutral runtime (ADR-009) exposes generic provider-connection
lifecycle, sync, health, and certification surfaces. A provider is a self-contained
plugin (manifest + capability adapters + normalizer + fixtures) registered at
runtime — no core type-union or registry edits. Legacy `BaseConnector` providers
are exposed through a compatibility plugin (`family.ingestion.connector`) that is
byte-identical to the catalog-derived manifest; the legacy `/v1/integrations/connectors/*`
routes are untouched.

**Feature gating (off by default, additive — zero impact until activated):**
- `AETHER_PROVIDER_RUNTIME_ENABLED=false` gates the tenant + public-webhook routers.
- `KYBER_PROVIDER_RUNTIME_HEALTH_ENABLED=false` additionally gates the admin router.
- `importlib.metadata` plugin discovery (the `aether.providers` entry-point group) is off
  unless code builds the registry with `entry_points_enabled=True`; no environment
  variable sets it, and local plugins always register.

**Identity:** a plugin is `family.product.capability` (e.g. `shopify.admin.orders_read`).
Legacy connectors register as `{connector_type}.ingestion.connector`.

Tenant connection lifecycle (`/v1/provider-connections/*`, API key + tenant required):

- `GET /v1/provider-connections/providers` — merged manifest catalog (legacy +
  registered plugins) with counts.
- `GET /v1/provider-connections/providers/{identity_key}` — one provider manifest
  (404 if not installed).
- `POST /v1/provider-connections` — create a connection for an installed provider
  (404 for an uninstalled provider).
- `GET /v1/provider-connections/{connection_id}` — connection record. Cross-tenant
  ids resolve to 404 (ownership enforced server-side).
- `PATCH /v1/provider-connections/{connection_id}` — update display name / config;
  config fields are validated against the provider manifest.
- `DELETE /v1/provider-connections/{connection_id}` — disable the connection
  (transition to `disabled`).
- `POST /v1/provider-connections/{connection_id}/credentials` — store a structured
  credential under a new opaque ref scoped to that connection. Persisted legacy
  tenant/provider refs remain resolvable for existing connections, but new writes
  do not reuse them. Only the `credential_ref` is stored on the connection;
  secrets are never echoed.
- `DELETE /v1/provider-connections/{connection_id}/credentials` — hard-delete
  credential material and clear the connection's reference. Deletion is refused
  while another connection references the same secret; otherwise the response
  reports `credential_deleted: true` for both a newly removed and already absent
  tenant-scoped ref. Secret material is never returned.
- `POST /v1/provider-connections/{connection_id}/test` — live connectivity test
  through the provider's auth adapter. For Stripe charges it reads balance and
  the first charge page; a restricted key needs Balance, Charges and Events
  read, and its account is verified at discovery (`stripe_account_id` when the
  key cannot read the Account object).
- `GET /v1/provider-connections/{connection_id}/accounts` — account discovery.
  For Shopify GraphQL mode (`orders_api` `graphql` or `graphql_app`), the
  server reveals the connection's credential to the adapter in memory (for
  `graphql_app`, a short-lived token is minted from the stored client pair),
  verifies the immutable Shop ID and live/test realm,
  and persists only non-secret account evidence. A domain-only account is not
  sufficient for v2 source-object mapping.
- `POST /v1/provider-connections/{connection_id}/accounts/select` — select an
  account to scope ingestion. A Shopify shop is selectable in every orders mode
  only after discovery recorded its live shop identity (the stored credential is
  used for discovery whenever one exists), and is rejected while another tenant
  holds the same shop selected on a connection that is not revoked, disabled,
  or failed. A successful selection also creates the account's
  `organization_system` data-rights grant (`provider-account:<connection>:<account>`,
  tenant lake, graph, insights and export only) unless one is already active, and
  returns its id as `source_grant_id`; the reserved `olympus` scope never gets one.
  The lookup and creation run under a short per-source claim in the shared cache,
  so overlapping selections create one grant; a selection that cannot take the
  claim within 5 seconds answers `503`.
- `POST /v1/provider-connections/{connection_id}/sync` — trigger a sync run
  (optional `since` for backfill and optional `stream_ids` to select at most 32
  unique, nonblank stream identifiers). An omitted or empty list runs all
  active pull streams. The runtime rejects unknown, inactive, or non-pullable
  stream selections before provider work; streamless legacy plugins reject an
  explicit selection. Provider failure marks the run failed with a safe error
  classification — never a silent empty success. Raw or canonical persistence
  failure also blocks cursor advancement.
- `GET /v1/provider-connections/{connection_id}/sync-runs` — durable sync-run
  history.
- `POST /v1/provider-connections/{connection_id}/confirm` — server-side
  confirmation of a web commerce interaction: reconcile an SDK commerce signal
  against the corresponding canonical `commerce.*` event via the
  idempotency-key lineage (`source_record_id`). Replay-safe (a repeated signal
  is `replay`), and never auto-confirms on a mismatch (`unconfirmed` /
  `not_found`).
- `GET /v1/provider-connections/{connection_id}/health` — provider health report
  (state, readiness, last sync/webhook, rate-limit, error signals).
- `GET /v1/provider-connections/{connection_id}/raw-records` — read raw provider
  records from the Bronze `provider_records` store after checking connection
  ownership. Only records this connection delivered are returned, so another
  account of the same provider never appears. The read is a governed read decided
  on the sources of this connection (see **Enforce** under the rights gates). It
  does not run replay.

Kyber operator surface (`/v1/admin/kyber/provider-connections/*`, operator scope,
fail-closed):

- `GET /v1/admin/kyber/provider-connections/overview` — per-provider connection
  counts by lifecycle state (aggregate only).
- `GET /v1/admin/kyber/provider-connections/system-sources` — System Sources:
  every connection and active grant under the reserved `olympus` scope (state,
  whether a credential is stored, account count, permitted uses), and tenant
  sources aggregated per provider (connections by state, active grants by
  relationship, tenant count). No tenant id, configuration or credential.
- `GET /v1/admin/kyber/provider-connections/providers` — provider list
  (installed plugins + legacy connectors) at the admin surface, distinct from
  the tenant-scoped `/v1/provider-connections/providers`.
- `GET /v1/admin/kyber/provider-connections/health` — registry summary
  (providers loaded, legacy vs native plugin counts).
- `POST /v1/admin/kyber/provider-connections/certify` — run the certification
  harness against an installed plugin; returns the `CertificationReport` (10
  checks). Never upgrades readiness beyond evidence.
- `GET /v1/admin/kyber/provider-connections/tenants/{tenant_id}` — one tenant's
  connections + health (operator drill-down).
- `POST /v1/admin/kyber/provider-connections/decommission/{connector_type}` —
  operator-gated decommission of a legacy connector type (Shopify only in this
  build, via `DECOMMISSIONABLE_CONNECTOR_TYPES`), gated additionally on
  `AETHER_PROVIDER_LEGACY_DECOMMISSION` (route inert when off — a real gate,
  not a no-op claim). Idempotent: a repeat call is a stable `already_retired`
  no-op that preserves the original retirement timestamp; an unknown type is a
  typed 404; a native-only provider (registered but not decommissionable) is a
  400. The retirement ledger is process-local; persistence across restarts is a
  documented follow-on.

**Provider migrations:** config/secret migration
projections (`shared/integration_contracts/migration.py`) are surfaced on the
**tenant** provider-connections surface (NOT under `/v1/admin/kyber/*`), gated
by `AETHER_PROVIDER_MIGRATIONS_ENABLED`:

- `GET /v1/provider-connections/migrations` — list projectable legacy
  connector families (`MigrationProjection`, `ProjectionCandidate`). Built
  families carry their native identity + confidence;
  `requires_manual_mapping` flags families needing a human decision; families
  the tenant has already migrated are excluded.
- `GET /v1/provider-connections/{connection_id}/migrations` — projection of
  one legacy connection onto a native identity, derived from the loaded
  connection (never from request-supplied secrets).
- `POST /v1/provider-connections/{connection_id}/migrations` — apply a
  projection: build the native connection + credential refs from the legacy
  connection's config/secret. Takes a `connection_id` (not a `connector_type`);
  tenant-host validation fails closed.

Public provider webhooks (`/v1/provider-webhooks/*`):

- `POST /v1/provider-webhooks/{identity_key}` — inbound provider webhook delivery.
  **UNAUTHENTICATED by API key** (listed in `PUBLIC_PATH_PREFIXES`); authorization
  is enforced inside the gateway by cryptographic proof the caller holds the
  connection's webhook secret — a signature scheme (e.g. `shopify_hmac`) requires
  a verifying signature, and `endpoint_secret` requires a caller-presented
  per-connection token that constant-time-matches the stored secret. A delivery
  that cannot be proven is DENIED with a closed generic response — there is no
  "no secret ⇒ trust" path. Before verification establishes tenant/connection
  ownership, handled denials emit only a bounded-reason tenantless internal
  metric; the public response does not reveal the reason or routing result,
  and no tenant-scoped denial row or webhook inbox entry is created. A full
  webhook request body is retained only after successful verification,
  connection/account binding, and raw-rights admission. A raw-rights denial
  retains neither the body nor a tenant-scoped raw denial record. After proof,
  later failure evidence may be tenant-scoped metadata only when its own
  raw-rights admission succeeds.

  Headers:
  - `X-Aether-Tenant-ID` — **routing hint only, not an authorization signal**;
    the connection is located by tenant + identity and verified against its own
    secret, connection/account binding, and raw-rights admission before an
    inbox body is persisted.
  - `X-Signature` / `X-Aether-Signature` — provider-native signature (signature schemes).
  - `X-Aether-Webhook-Endpoint-Token` — caller-presented endpoint token
    (`endpoint_secret` schemes).

The provider bridge now commits consent-admitted canonical events to typed
Bronze and the transactional event outbox. Staging and production refuse to
start UPR ingress with the outbox relay disabled. Tenant route records, source
object mappings, and internal replay services do not add cutover, replay, or
graph mutation HTTP endpoints in this branch; those operations remain gated
until authorization, writer fencing, and projection evidence are complete.

---

## Continuation Plane & Client-Sync Feed (v8.12.0)

Cross-device context-handoff and catch-up surfaces from the mobile/continuity
productization program. The design stance is deliberate: a **continuation** is a
durable context-handoff token — a bounded `summary`, `canonical_context`, and
`resource_references` describing where a principal left off — never a whole
graph. The **client-sync** feed carries change rows with ids + a revision only;
clients re-fetch full objects through their normal scoped endpoints, so the
graph is never replicated over the feed.

Both surfaces are flag-gated inside every handler — `AETHER_CONTINUATION_ENABLED`
and `AETHER_CLIENT_SYNC_ENABLED` (default OFF). When off they answer 404,
indistinguishable from an unmounted route. Server identity always overrides the
request body: a client cannot forge `principal_id`, `tenant_id`, or `app_kind`.

### Continuation plane — tenant (`/v1/continuations`)

Scope is `t:{tenant_id}`; the principal is the authenticated user (or the tenant
itself for API-key auth). GETs require `read`, writes `write`. Creating,
updating, or deleting a continuation enqueues a `continuation_changed` sync
event when client-sync is enabled; the feed append is best effort. Create
retries use a stable source-event ID so they can repair a missed append without
duplicating a persisted one.

| Method | Path | Description |
|---|---|---|
| POST | `/v1/continuations` | Create a continuation (optional bounded `idempotency_key` query param). Body: `source_client`, `surface`, `summary`, `canonical_context`, `resource_references`, `sensitivity` (default `standard`), `freshness`, `expires_at`. Returns the row with `state_revision` (0 on create) and `replayed`; keys are principal scoped and changed-content replay returns 409. |
| GET | `/v1/continuations/recent` | Recent continuations for the principal (`limit` 1–100, default 25). Response `{ "continuations": [...] }`. |
| GET | `/v1/continuations/{id}` | One continuation. |
| PATCH | `/v1/continuations/{id}` | Compare-and-swap update. Body is the continuation fields plus the required `expected_state_revision`; a `state_revision` mismatch returns HTTP 409. |
| POST | `/v1/continuations/{id}/handoff` | Mint the backend selection token for a handoff. Body: `mode` (`explicit` \| `query`), `resource_ids`, `saved_view_id`, `query_id`, `as_of`, `expires_at`. The token resolves the same subject set for Noesis exact-handoff and mobile deep-links. |
| DELETE | `/v1/continuations/{id}` | Delete. Response `{ "deleted": true, "id": ... }`. |

### Operator continuation twins (`/v1/kyber/continuations`)

The same durable continuation plane exposed to Kyber operators, scoped to
`o:{operator_id}` and reusing the same `continuations` / `continuation_selections`
tables and the same `client_sync` feed — there is no second continuation store.
The operator identity is always taken from the authenticated Kyber session
(`KyberAccessContext.operator_id`), never from the request body, and every route
is gated by `require_kyber_access(SELF_CAPABILITY)` so only a live, device-bound
workforce session can reach the surface. An operator may only read, update, or
delete their own continuations (the row's `principal_id` must equal the
authenticated `operator_id`; absent and foreign rows both read as 404).

| Method | Path | Description |
|---|---|---|
| GET | `/v1/kyber/continuations/recent` | Recent continuations for the operator (mirror of the tenant shape; `limit` 1–100, default 25). |
| GET | `/v1/kyber/continuations/{id}` | One operator continuation (mirror of the tenant shape). |

The operator router also mirrors the tenant plane's `POST`, `PATCH`
(CAS-guarded via `expected_state_revision`), `POST /{id}/handoff`, and `DELETE`
routes behind the same flag gate and `require_kyber_access(SELF_CAPABILITY)`.

### Client-sync feed — tenant (`/v1/client-sync`)

`AETHER_CLIENT_SYNC_ENABLED` gate; requires `read`. Returns an ordered, gap-free
slice of the durable per-scope change log since `cursor`.

| Method | Path | Description |
|---|---|---|
| GET | `/v1/client-sync` | Query params: `cursor` (opaque; omit to start from the head) and `limit` (1–500, default 200). Response: `{ "events": [SyncEvent...], "cursor", "has_more", "reset" }`. Each `SyncEvent` carries `id`, `scope_key`, `seq`, `change_type`, `resource_kind`, `resource_id`, `revision`, `created_at` — ids + a revision only, never a resource body. |

### Operator client-sync feed (`/v1/kyber/client-sync`)

The operator read-path twin of the tenant feed, reading the SAME
`sync_change_log` / `sync_cursor_counter` — no second feed. Scope is always
`o:{context.operator_id}` from the authenticated session. Gated by
`AETHER_CLIENT_SYNC_ENABLED` and `require_kyber_access(SELF_CAPABILITY)`.

| Method | Path | Description |
|---|---|---|
| GET | `/v1/kyber/client-sync` | Same `cursor` / `limit` contract as the tenant feed, scoped to the authenticated operator. M5 producers emit operator-scoped changes for command receipts, incident updates, Kyber session revocations, and operator continuations. |

### Sync event types

The sync-event type registry (`shared/client_sync/models.py`, drift-guarded by
`tests/contracts/test_sync_event_contract_parity.py`) defines exactly ten
snake_case change types emitted by the feed:

`notification_changed`, `continuation_changed`, `saved_view_changed`,
`conversation_changed`, `watchlist_changed`, `incident_changed`,
`command_receipt_changed`, `preference_changed`, `session_revoked`,
`installation_revoked`.

Producer coverage: notification intelligence (`notification_changed`),
continuation plane (`continuation_changed`), exploration saved views
(`saved_view_changed`), Noesis conversations (`conversation_changed`),
intelligence comparison watchlists (`watchlist_changed`), Kyber ops incidents
and command receipts (`incident_changed`, `command_receipt_changed`), self-service
and Kyber session revocation (`session_revoked`), and mobile installation
revocation (`installation_revoked`).

Watchlist change events use a durable occurrence revision in the form
`{mutation_version}:{content_hash}`. Identical retries preserve the same
`mutation_version` and source-event id, while every changed state increments
the tenant-qualified counter—even when content returns to an earlier value
(A→B→A). Delete and later recreation also receive distinct occurrences, so
feed consumers can refetch the canonical watchlist without losing a transition.

---

## Mobile Gateway (v8.12.0)

Native installation and push-subscription gateway. Flag-gated inside every
handler via `AETHER_MOBILE_ENABLED` (default OFF → 404). Scope is `t:{tenant_id}`;
`app_kind` is forced to `aether`. Only the hash of a push token is stored — never
the raw token. GETs require `read`, writes `write`. Revoking an installation
emits an `installation_revoked` sync event.

| Method | Path | Description |
|---|---|---|
| POST | `/v1/mobile/installations` | Register an installation. Body: `installation_id` (optional), `platform`, `bundle_id`, `environment`, `device_name`, `push_token`, `push_provider`, `app_version`, `distribution_profile`. Response `{ "installation": {...}, "subscription": {...} }`. |
| GET | `/v1/mobile/installations` | List the caller's installations. Response `{ "installations": [...] }`. |
| GET | `/v1/mobile/installations/{id}` | One installation. |
| DELETE | `/v1/mobile/installations/{id}` | Revoke an installation (emits `installation_revoked`). |
| POST | `/v1/mobile/installations/{id}/subscriptions` | Add a push subscription to an installation. Body: `platform`, `provider`, `push_token`, `environment`. 404 if the installation is absent. |
| POST | `/v1/mobile/deep-links/resolve` | Resolve an opaque deep link (body: `installation_id`, `continuation_id`) to a bounded continuation projection. Fail-closed: every failure that could leak a continuation's existence returns the same `{ "resolved": false, "reason": "unresolvable" }`; a restricted continuation owned by the caller returns `{ "resolved": false, "reason": "step_up_required", "requires_step_up": true }` unless the caller holds `step_up`; success returns `{ "resolved": true, "continuation": {...} }`. |
| GET | `/v1/mobile/config` | Typed `MobileConfig` for an installation (`installation_id` query param required; 404 when the installation is absent). |

`GET /v1/mobile/config` returns `{ "app_kind", "environment", "min_version",
"latest_version", "upgrade_policy", "distribution_profile", "feature_flags",
"service_capabilities", "externally_blocked_providers" }`. `upgrade_policy` is
derived from the installation's `app_version`: `required` below the support
floor, `suggested` between floor and latest, `none` at or above latest (unknown
version fails safe to `required`). `distribution_profile` values are snake_case:
iOS `dev` / `testflight` / `app_store`; Android `dev` / `play_internal` /
`managed`. `service_capabilities` is a read-only projection of existing
`settings.py` flags; `externally_blocked_providers` honestly mirrors the
external-blockers report and never claims a blocked provider is live.

**Bounded redacted projections** (M3a, decision-log D12): `GET /v1/mobile/today`
(alert counts + redacted titles + profile peek), `GET /v1/mobile/profile`
(`user_id` query param), `GET /v1/mobile/campaign` (`campaign_id` query param),
`GET /v1/mobile/alerts` (`unread`, `limit`, `offset`), and `GET /v1/mobile/briefing`
(`views_limit`, `conversations_limit`). Each composes owning-service truth
(profile-360, campaign-360, the single canonical notification inbox, the
saved-views store, Noesis) into a bounded, redacted projection and never
re-calculates it. Wire fields are snake_case. All require `read`.

---

## Kyber Workforce Sessions & Step-Up (v8.12.0)

Session inspection, elevation, and revocation for the Kyber workforce plane
(`/v1/kyber/auth/*`). These routes only inspect and end what the identity-plane
sign-in flow produced, plus raise and verify a step-up elevation — there is no
route that mints, extends, or returns a raw session handle.

The session and CSRF cookies are host-only `__Host-` cookies with `HttpOnly`
and `SameSite=Strict`; `Secure` is enabled outside local/development/test
environments. Logout and forced revocation delete them with the same security
attributes used to set them, so browsers accept the tombstones and do not
retain a stale workforce handle.

### GET /v1/kyber/auth/session

The caller's current session state, plus step-up state and a fresh CSRF token.
Requires a live Kyber presence (`require_kyber_presence`). The CSRF token is
returned in the response body **and** set as an HttpOnly cookie; the application
echoes the body value in `X-Kyber-CSRF`, so a cross-site request cannot produce
a matching pair. Response body includes the session fields (`session_id`,
`operator_id`, `device_id`, `status`, `authentication_strength`,
`authentication_methods`, `environment`, `presence_expires_at`,
`authority_expires_at`, `idle_expires_at`, `created_at`, `last_seen_at`,
`rotated_at`, `revoked_at`, `risk_state`), the step-up state (`stepped_up`,
`step_up_expires_at`, `step_up_capability_id`), and
`meta: { "csrf_token", "granted_disclosure" }`.

### GET /v1/kyber/auth/step-up

Google re-authentication step-up, the path for identity-approved sessions (no
bound device). Requires `require_kyber_access(SELF_CAPABILITY)`. Query:
optional `capability`, optional same-origin `next`. Responds with a redirect to
Google carrying `max_age=0` and a `claims` parameter that requests `auth_time`
as essential (Google returns it only when asked). The shared
`GET /v1/kyber/auth/callback` completes it: Google must report an `auth_time`
no older than the transaction (120 s skew) and the same subject as the
session; then a grant is minted (reason `google_reauthentication`), the session
handle rotates, new cookies are set, and the browser is sent to `next` with a
303. A stale sign-in is denied as `step_up_not_fresh`; a different account is
refused and recorded as a failed step-up.

### POST /v1/kyber/auth/step-up/options

Issues an authenticator challenge for the session's bound device. Requires
`require_kyber_access(SELF_CAPABILITY)`; 403 if the session is not device-bound.
Body: optional `capability_id`. Response: `{ "challenge_id", "challenge",
"device_id", "capability_id" }`. The challenge is a single-use, server-issued,
device-bound ECDSA P-256 proof challenge (32 CSPRNG bytes, 120 s TTL).

### POST /v1/kyber/auth/step-up/verify

Verifies a signed assertion and elevates the session. Requires
`require_kyber_access(SELF_CAPABILITY)`. Body: `challenge_id`, `signature`,
optional `capability_id`, `reason`, `ttl_minutes`. The `signature` is a
base64url ECDSA-SHA256 over the issued challenge bytes and may be either the raw
64-byte IEEE P1363 form (`r||s`, as WebCrypto emits) **or** DER; both are
accepted and verified. A successful elevation **rotates the session handle** (the
response sets a new session cookie and a fresh CSRF token), so a handle captured
before the elevation cannot ride it. Response: `{ "grant_id", "capability_id",
"expires_at", "session" }` plus `meta: { "csrf_token" }`. Step-up TTL is clamped
to 1–60 minutes (shortest role-template `step_up_minutes`, default 5); grants
are session- and device-bound, single-purpose when a capability is named, and
consumable.

### Additional session routes

| Method | Path | Description |
|---|---|---|
| GET | `/v1/kyber/auth/sessions` | Every session the caller holds — self only, never another operator's. `meta`: `{ "count", "current_session_id" }`. |
| POST | `/v1/kyber/auth/sessions/{session_id}/revoke` | End a session. Callers may always end their own; ending another operator's requires `kyber.workforce.manage`. Emits a `session_revoked` sync event. |

---

## Kyber Command Receipts — Read (v8.12.0)

Read-only surfaces for the governed command lifecycle at `/v1/kyber/ops/*`. Both
routes require `kyber.audit.read` (AUDIT_READ) at disclosure
`D4_EVENT_EVIDENCE` and read action class. `verification: null` on the describe
payload is a real answer — "not verified" — and must be rendered as such, never
omitted: that is the difference between a question nobody asked and one that is
still open, and the whole point of the `executed_unverified` status.

| Method | Path | Description |
|---|---|---|
| GET | `/v1/kyber/ops/commands` | List commands. Query params: `status` (default `open`), `command_type`, `limit` (1–500, default 100). `status=open` **includes `executed_unverified`** — a command whose postconditions were never confirmed is still an open question. Response `{ "commands": [...], "count", "status_filter" }`. |
| GET | `/v1/kyber/ops/commands/{command_id}` | One command with its execution and its verification. `verification: null` means the postconditions were never confirmed. |

---

## Kyber Mobile Action Digest (v8.12.0)

`GET /v1/kyber/mobile/actions` — a **read-only** action-availability digest for
the authenticated operator, gated by `require_kyber_access(SELF_CAPABILITY)`.
It reports what a governed action *exists for*, which capability that action
would require, and whether step-up is fresh. It performs **no mutations and
dispatches nothing** — the governed command lifecycle stays at
`/v1/kyber/ops/commands/*`, and there is no second command plane.

Everything is composed from the owning services (the exception queue, the open
command list, and session step-up state) and never re-derives their priority,
verification, or correlation logic.

Response shape:

```json
{
  "data": {
    "tiers": { "tier0": [], "tier1": [], "tier2": [], "tier3": [] },
    "counts": { "tier0": 0, "tier1": 0, "tier2": 0, "tier3": 0 },
    "step_up_required": false,
    "step_up": { "fresh": true, "grant_id": null, "expires_at": null },
    "generated_at": "..."
  }
}
```

Tier items carry `kind` (`exception` | `command`), `id`, `title`, `severity`,
`status`, `action_class`, `available_action`, `capability_id`,
`requires_step_up`, `priority_score`, `signal_count`, `last_seen_at`. Tier
vocabulary is presentational: `tier0` = act now (critical exceptions + open
high-impact/fleet-destructive commands), `tier1` = needs action, `tier2` = watch,
`tier3` = informational.

---

## Kyber Mobile Proof Keys (v8.12.0)

Mobile-bound ECDSA P-256 proof-key enrollment for Kyber operators
(`/v1/kyber/mobile/proof-keys/*`). Uses the **same** device-proof store, key
validation, and verify path as the browser-profile mechanism — not a second
proof system. Every route is gated by `require_kyber_access(SELF_CAPABILITY)`.

| Method | Path | Description |
|---|---|---|
| POST | `/v1/kyber/mobile/proof-keys` | Register or re-enroll a proof key. Body: `device_id`, `public_key` (base64url SPKI ECDSA P-256; `algorithm` must be `ES256`, anything else is HTTP 400), optional `label`. Idempotent upsert: re-enrolling a device with a different key replaces the stored key in place; an identical key is a no-op. An absent or foreign `device_id` reads as 404 (never 403). Response is the full record, including the SPKI `public_key`, so the client can confirm the exact key stored. |
| GET | `/v1/kyber/mobile/proof-keys` | List the caller's live registered proof keys. **Redacted** — never returns `public_key`; only `proof_key_id`, `device_id`, `operator_id`, `algorithm`, `created_at`, `last_verified_at`. Response `{ "operator_id", "proof_keys": [...] }`. |
| DELETE | `/v1/kyber/mobile/proof-keys/{proof_key_id}` | Revoke a proof key (sets `revoked_at`; the row stays for forensics). Idempotent; absent and foreign keys both read as 404. Response is the full record. |

The `label` field is accepted on the wire for contract stability but is not
persisted on the `DeviceProofKey` row; it is carried in the re-key audit event
instead.

---

## Model Runtime — Multi-Model Intelligence Harness (v8.12.0)

Operator + tenant surfaces for the provider-neutral multi-model harness
(ADR-008) under `/v1/model-runtime`
(`services/api/intelligence/model_runtime/`). Serves the
generated model registry, per-provider health, tenant entitlements, usage, and
routing traces, plus the tenant model-selection preference.

**Feature-gated (ADR-008 D9).** The entire surface is inert while
`MODEL_RUNTIME_ENABLED=false` (the default): every route returns HTTP 503
`{"status":"disabled","code":"model_runtime_disabled"}` — no data is ever
served and the response shapes leak nothing. The gate is read from
`services/api/intelligence/model_runtime/config.py` (`ModelRuntimeSettings`), not the app
settings module, and any configuration error resolves to OFF; in a non-local
environment, enabling the gate additionally requires a production-safe
credential backend and a real (non-test-only) default provider. The router is
mounted in `main.py` only when the gate is on (lazy import, ImportError-guarded
— the surface costs nothing while disabled).

**Tenant scope is server-authoritative.** The tenant is derived from the
authenticated request state (bound by the auth middleware from the verified
session), and a client can never select tenant scope via headers, body, or
query. The Aether tenant surfaces (`models`, `tenant-default`) require an
authenticated tenant (fail-closed HTTP 400
`{"status":"error","code":"tenant_required"}`). The Kyber operator surfaces
(`registry`, `health`, `usage`) are global — they carry no per-tenant data, so
only `require_operator` is applied (mirroring the repo's
`require_kyber_operator` gate; non-operators receive HTTP 401/403
`operator_required`). The tenant-scoped Kyber surfaces (`entitlements`,
`traces`) are operator-authorized and then resolve their tenant scope from the
Kyber workforce access context when a workforce session is present — a
workforce actor is intentionally tenantless, so `request.state.tenant` is never
bound for it and it must not be rejected for lacking one; a workforce session
whose access context carries no tenant scope fails closed (HTTP 403
`{"status":"error","code":"tenant_scope_required"}`), while a non-workforce
request with no authenticated tenant is rejected as before (HTTP 400
`tenant_required`).

**Credential-free responses.** Health and entitlement reasons pass through a
sanitizer that blanks secret-shaped material (`sk-`, `pk_`, `rk_live_`,
`whsec_`, `AKIA`, `Bearer `, `Authorization:`, `X-Api-Key:`, `password=`,
`secret=`, `key=`, `eyJ`). No route returns credentials or raw
request/response content; trace summaries carry routing-decision fields only.

**Backing stores.** The registry is the generated model catalog
(`shared/model_governance/generated_model_registry.py`). Health is probed by
`RuntimeHealthProbe` over the real provider set (anthropic, openai, kimi,
deepseek, qwen, openai_compatible, plus the local deterministic provider). A
provider without credentials reports `waiting on credentials: set <variables>`
(fail-closed; it never serves) and turns on when the variables are supplied.
Usage and
traces are deterministic, clearly-marked seed data (all-zero usage); a real
metering/trace store plugs in later. The tenant default model is a
non-durable in-memory seed.

| Method | Path | Summary | Notes |
|---|---|---|---|
| GET | `/v1/model-runtime/models` | Tenant model registry + default | Aether `ModelSelectionPanel`. `tenantDefaultModel` comes from a non-durable in-memory seed (`null` for unknown tenants). |
| PUT | `/v1/model-runtime/tenant-default` | Set the tenant default model | Body `{ "modelId" }`; unknown model id → HTTP 400 `unknown_model`; a model the tenant is not entitled to → HTTP 403 `model_not_entitled`; persists to the in-memory seed only; returns 204. |
| GET | `/v1/model-runtime/registry` | Full model catalog | Kyber `ModelRegistryPage`. Global surface — operator-authorized, no per-tenant data, no tenant scope required (workforce operators served). |
| GET | `/v1/model-runtime/health` | Provider health summary | Kyber `ModelRuntimeHealthPage`. Global surface — operator-authorized, no tenant scope required. `status` ∈ `ok` / `degraded` / `unhealthy`; reasons sanitized. |
| GET | `/v1/model-runtime/entitlements` | Per-model entitlement rows | Kyber `EntitlementsPage`. Operator-authorized; tenant scope resolved from the workforce access context when present, else the legacy tenant binding (403 `tenant_scope_required` for a tenantless workforce session). |
| GET | `/v1/model-runtime/usage` | Aggregate + per-model usage | Kyber `UsagePage`. Global surface — operator-authorized, no tenant scope required. Deterministic all-zero seed data (fail-closed) until metering is wired. |
| GET | `/v1/model-runtime/traces` | Routing trace summaries | Kyber `TracesPage`. Operator-authorized; content-free decision summaries only; tenant scope resolved from the workforce access context when present, else the legacy tenant binding. |

All routes share the `tags=["model-runtime"]` group and carry the D9 gate
dependency; the Aether (`models`, `tenant-default`) and Kyber (`registry`,
`health`, `entitlements`, `usage`, `traces`) clients are typed to these exact
paths in `apps/aether-web/src/features/model-selection/types.ts` and
`apps/kyber-web/src/features/model-runtime/types.ts` respectively.

---

## Universal Asset Registry API — `/v1/assets` (v8.12.0)

The Universal Asset Registry (`services/api/graph/assets/`) is the canonical reference
registry for the financial-normalization program: global identity for fiat
currencies, crypto natives, stablecoins, and tokens (namespaced ids
`fiat:USD`, `crypto:ETH`, `stablecoin:USDC`, `token:<chain>:<contract>`),
their chain deployments, and alias rows that bridge legacy ids. Registry rows
are authoritative **global** reference data (no tenant), except one
tenant-scoped observational table that records UNRESOLVED references. The
registry observes and records; it never originates, signs, or settles
transfers — `execution_by_aether` is always False.

`registry_version` is a deterministic sha256 digest over the sorted canonical
seed content — never a wall-clock timestamp — so identical registry seed states
always hash to one version. Legacy stablecoin-domain ids (`usdc`,
`usdc:eip155:8453`) are bridged via alias rows that resolve to universal ids;
they are never rewritten. Canonicalization preserves the native payload
verbatim; a reference the registry cannot verify is recorded as unresolved,
never guessed.

**Feature gating (all default OFF, fail-closed).** The router is mounted in
`main.py` only when `settings.assets.api_enabled`
(`AETHER_ASSETS_API_ENABLED`) is true — otherwise the surface is absent. Every
route fail-closes on that flag. Registration, seed, and canonicalize
additionally require `settings.assets.ingestion_enabled`
(`AETHER_ASSETS_INGESTION_ENABLED`). GET routes require the base `READ`
permission; POST register/seed/canonicalize routes require `ADMIN`, and the
register and seed routes, which write the global registry every tenant reads,
also require a platform operator. Runtime seeding is not enabled by default —
the canonical seed ships as an operator action (`POST /v1/assets/seed`), it is
not run at startup.

### Reference & observational reads (GET, `READ`)

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/v1/assets/assets` | read | List canonical assets. Filters: `kind`, `symbol`; `limit` (1–1000, default 100), `offset`. |
| GET | `/v1/assets/assets/{asset_id}` | read | Get one canonical asset by canonical id. Response: `{ "asset_id", "found": true\|false, "asset" }`. |
| GET | `/v1/assets/by-symbol/{symbol}` | read | Resolve a bare symbol to candidate canonical assets (case-insensitive; a bare symbol may match several — never guessed). |
| GET | `/v1/assets/chains` | read | List chain references. Filter: `vm`; `limit`/`offset`. |
| GET | `/v1/assets/chains/{chain_id}` | read | Get one chain reference. Response: `{ "chain_id", "found": true\|false, "chain" }`. |
| GET | `/v1/assets/deployments` | read | List deployments. Filters: `asset_id`, `chain_id`; `limit`/`offset`. |
| GET | `/v1/assets/deployments/{deployment_id}` | read | Get one deployment by canonical `deploy:<asset_id>@<chain>:<contract>` id. |
| GET | `/v1/assets/aliases` | read | List alias rows. Filter: `target_asset_id`; `limit`/`offset`. |
| GET | `/v1/assets/aliases/{alias}` | read | Resolve one alias (case-insensitive) to its canonical target asset/deployment. |
| GET | `/v1/assets/meta` | read | Registry metadata: deterministic `registry_version` + the meta ledger row (counts by asset/chain/deployment/fiat/alias). |
| GET | `/v1/assets/unresolved` | read | List the calling tenant's recorded unresolved-reference sightings. Filter: `reason`; `limit`/`offset`. |

### Registration & canonicalization (POST, `ADMIN` + `ingestion_enabled`)

| Method | Path | Permission | Purpose |
|---|---|---|---|
| POST | `/v1/assets/canonicalize` | admin | Canonicalize one native payload (`{ "native": {...} }`) into a resolution report under the resolver priority (chain+contract → namespaced id → legacy alias → symbol). Native preserved verbatim; unresolvable refs recorded unresolved on the tenant's observational table. Returns 200. |
| POST | `/v1/assets/assets` | admin + platform operator | Register a canonical asset (idempotent upsert on canonical id). Returns 201. |
| POST | `/v1/assets/chains` | admin + platform operator | Register a chain reference. Returns 201. |
| POST | `/v1/assets/fiat` | admin + platform operator | Register an ISO 4217 fiat currency **and** its `fiat:<ISO>` canonical asset. Returns 201. |
| POST | `/v1/assets/deployments` | admin + platform operator | Register a deployment; EVM contract is lowercased and the id recomputed as `deploy:<asset_id>@<chain>:<contract>`. Returns 201. |
| POST | `/v1/assets/aliases` | admin + platform operator | Register an alias row → canonical target (alias stored lowercase). Returns 201. |
| POST | `/v1/assets/capabilities` | admin + platform operator | Register an asset support capability. Returns 201. |
| POST | `/v1/assets/seed` | admin + platform operator | Run the full canonical seed: fiat → chains (+ native crypto) → x402-verified stablecoins → legacy aliases. Idempotent; rewrites the deterministic `registry_version` meta row from the digest. Returns 201. |

### Operator console — `/v1/admin/assets` (W5, default OFF)

The financial-normalization operator console (`services/api/graph/assets/admin_routes.py`)
is data-integrity scaffolding over the registry — human review-and-apply of
reference data plus the automated-discovery lifecycle. Observation-only: the
console records canonical reference data; it never originates, signs, or settles
a transfer, and `execution_by_aether` stays False.

**Feature gating (default OFF, fail-closed).** The router mounts only when
`settings.assets.admin_enabled` (`AETHER_ASSETS_ADMIN_ENABLED`) is true —
otherwise the surface is absent (an ADMIN principal gets 404). Every route is
global-ADMIN gated and, as an `/v1/admin` route, platform-operator only; the
write/apply routes (`POST …/discovery/apply` and the register routes)
additionally require the apply capability `admin_mode`
(`AETHER_ASSETS_ADMIN_MODE`) and check for a platform operator in the handler. No new migration — the console reads/writes the
existing registry tables (plus the typed in-memory repos under
`AETHER_ENV=local`).

**Discovery lifecycle (`unresolved → candidate → verified → active`).**
`GET …/discovery/candidates` lists unresolved references a resolver seam (the
stablecoin canonical-identity seam) can now plausibly map — suggestions only,
never auto-applied. `POST …/discovery/confirm` marks one candidate verified for
the reviewer (no write; a mapping no seam supports is 409). `POST
…/discovery/apply` applies a verified mapping as an alias row — the sole write
path, re-verified against the live registry state, idempotent on the lowercased
alias, and gated on `admin_mode`. Nothing auto-advances and nothing auto-writes.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/v1/admin/assets/status` | admin | Console status: registry reference counts + discovery-view availability. |
| GET | `/v1/admin/assets/assets` | admin | List canonical assets (registry review). |
| GET | `/v1/admin/assets/assets/{asset_id}` | admin | Get one canonical asset by canonical id. |
| GET | `/v1/admin/assets/aliases` | admin | List alias rows (legacy-id bridging review). |
| GET | `/v1/admin/assets/unresolved` | admin | List unresolved-reference sightings feeding discovery. |
| GET | `/v1/admin/assets/discovery/candidates` | admin | Suggested mappings a resolver seam can now surface (never auto-applied). |
| POST | `/v1/admin/assets/discovery/confirm` | admin | Confirm one candidate (unresolved → verified). No write; no-seam match → 409. |
| POST | `/v1/admin/assets/discovery/apply` | admin + `admin_mode` | Apply a verified mapping (verified → active) as an alias row. Idempotent; re-verified live. |
| POST | `/v1/admin/assets/assets` | admin + `admin_mode` | Register a canonical asset (idempotent upsert). Returns 201. |
| POST | `/v1/admin/assets/chains` | admin + `admin_mode` | Register a chain reference. Returns 201. |
| POST | `/v1/admin/assets/fiat` | admin + `admin_mode` | Register an ISO 4217 fiat currency + its `fiat:<ISO>` canonical asset. Returns 201. |
| POST | `/v1/admin/assets/deployments` | admin + `admin_mode` | Register a deployment (`deploy:<asset_id>@<chain>:<contract>`). Returns 201. |
| POST | `/v1/admin/assets/aliases` | admin + `admin_mode` | Register an alias row → canonical target. Returns 201. |

## Event-Time Valuation API — `/v1/valuation`

The event-time valuation surface (`services/api/value/valuation/`) values a native payload
(the exact amount + currency a domain observed) into an **immutable tenant
valuation snapshot** denominated in a canonical reporting asset, at an explicit
`effective_at`, through the real asset registry. It is the persistence + API
half of the financial-normalization valuation core: canonicalize (registry) →
observe (append-only price facts) → value (pure event-time engine) → persist.

House rules that the surface enforces:
- **Append-only economics.** `valuation_snapshots` are immutable once written;
  a correction appends a NEW superseding snapshot via `supersedes_snapshot_id`
  and flips the prior row to `superseded` (back-pointer only — the economic fact
  is never mutated in place). Price observations are append-only too.
- **Resolve-never-invent.** `reporting_asset_id` / allowed ids must be canonical
  assets the registry already knows (seeded or registered) — a phantom unit is
  rejected, never guessed. A native payload whose currency is unverifiable is
  persisted as an unresolved observation, never silently zeroed.
- **NULL = UNAVAILABLE.** A missing/stale rate yields `price_status`
  `missing_rate`/`stale_rate` and a `reporting_amount` of NULL — never coerced to
  0. Stablecoins are valued peg-aware from their observed rate, never assumed $1.
- **Observation-only.** The domain reports valuations; it never originates,
  signs, or settles a transfer. Every persisted row carries
  `execution_by_aether` False.

**Feature gating (default OFF, fail-closed).** The router is mounted in
`main.py` only when `settings.valuation.api_enabled`
(`AETHER_VALUATION_API_ENABLED`) is true. Reads require the base `READ`
permission; the observational writes (`observe`, `value`, policy) additionally
require `settings.valuation.ingestion_enabled`
(`AETHER_VALUATION_INGESTION_ENABLED`) + `ADMIN`. shared/auth has no
`valuation:*` scope yet, so the surface reuses the existing permission constants
rather than inventing one.

### Reads (GET, `READ` + `valuation.api_enabled`)

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/v1/valuation/snapshots` | read | List the calling tenant's valuation snapshots (newest first). Filters: `canonical_asset_id`, `status`; `limit` (1–1000, default 100), `offset`. |
| GET | `/v1/valuation/snapshots/{valuation_id}` | read | Get one tenant snapshot. Response: `{ "tenant_id", "valuation_id", "found": true\|false, "snapshot" }`. |
| GET | `/v1/valuation/policy` | read | Get the tenant's current value policy. Response: `{ "tenant_id", "found": true\|false, "policy" }`. |
| GET | `/v1/valuation/observations` | read | List recorded market-price observations (global market facts). Filters: `asset_id`, `provider`; `limit`/`offset`. |

### Observational writes (POST/PUT, `ADMIN` + `valuation.ingestion_enabled`)

| Method | Path | Permission | Purpose |
|---|---|---|---|
| POST | `/v1/valuation/observe` | admin + platform operator | Record one price observation (idempotent single append path; a replay returns the existing observation). Returns 201. |
| POST | `/v1/valuation/value` | admin | Canonicalize → value → persist one tenant snapshot at `effective_at`. Body: `{ "native", "effective_at", "reporting_asset_id"?, "deployment_id"?, "valuation_basis"?, "economic_role"?, "supersedes_snapshot_id"? }`. A `supersedes_snapshot_id` correction APPENDS a new superseding snapshot; replay of identical inputs is a no-op returning the persisted row. Returns 201. |
| PUT | `/v1/valuation/policy` | admin | Create/update the tenant's current value policy (one row per tenant; `policy_version` advances monotonically, a re-PUT of the current policy is a no-op). Returns 200. |

---

## Data Exchange Plane (v8.12.0, flag-gated)

The governed tenant-facing import/export layer. Doctrine: *many ways in — one
canonical graph — many ways out — one governed portability layer*. The plane is
a control layer that composes onto the existing canonical seams (import
FSM/commit/rollback, exporter registry, identity resolution, durable jobs,
shared ObjectStore) — it is never a second ingestion path and never a third
import state machine. Payload bytes live in the shared ObjectStore; Postgres
holds only envelope metadata (`data_artifacts`, `data_exchange_saved_mappings`,
`report_renders`).

**Availability:** every `/v1/data-exchange/*` router is mounted in `main.py`
only behind the `settings.data_exchange.*` flags (`enabled`,
`object_store_enabled`, `parquet_enabled`, `reports_enabled`,
`signed_transfers_enabled`) — all OFF by default. Flags switch
transport/storage/surface availability only, never semantics. The detailed
contract-level spec is `docs/architecture/plans/data-exchange-api.md`.

**Authorization:** routes enforce the canonical seam they proxy and are never
weaker than it. Each dotted `data_exchange.*` grant is enforced *or* resolved
to the legacy single-word permission the proxied seam admits (read / write /
admin) via `services/api/ingestion/data_exchange/authz.py`, so existing tenant JWTs/API keys
keep working; the `admin` role short-circuits as always. Import mutations gate
on `write`-equivalence, import approve/rollback and all egress
(export/transfer-download/report) gate on `admin`-equivalence — matching the
canonical `/v1/imports` and `/v1/exports` seams.

The canonical `/v1/imports` seam also offers the suggested mapping
(`GET /v1/imports/{id}/mapping/suggested`, `read`: a saved template for the
file's headers, else the best starter — contacts, orders, products, events)
and a one-step accept (`POST /v1/imports/{id}/accept`, `write`: map, save as a
template, validate; for an `admin` caller it also approves and enqueues
`import.commit`, otherwise it returns `awaiting_approval`). See
`docs/reference/source-of-truth/IMPORTS.md`.

### Settings, capabilities & usage (read)

| Method | Path | Summary | Notes |
|---|---|---|---|
| GET | `/v1/data-exchange/settings` | Tenant data-exchange settings + flag state | Read-only adapters over the canonical capability surface. |
| GET | `/v1/data-exchange/capabilities` | Per-format / per-destination availability | Drives M6 frontend control enablement. |
| GET | `/v1/data-exchange/usage` | Per-tenant artifact usage | Computed over `data_artifacts` metadata (no metering service dependency). |

### Import envelope (over the canonical import engine)

| Method | Path | Summary | Notes |
|---|---|---|---|
| POST | `/v1/data-exchange/imports` | Open an import session envelope | `write`. |
| GET | `/v1/data-exchange/imports` | List import envelopes | `read`. |
| GET | `/v1/data-exchange/imports/{import_id}` | Fetch one envelope | `read`. |
| POST | `/v1/data-exchange/imports/{import_id}/files` | Upload a source file (ObjectStore-backed) | `write`; requires `object_store_enabled`. |
| POST | `/v1/data-exchange/imports/{import_id}/analyze` | Run analysis over the source | `write`. |
| PUT | `/v1/data-exchange/imports/{import_id}/mapping` | Set the field/identity/temporal/currency mapping | `write`. |
| POST | `/v1/data-exchange/imports/{import_id}/preview/identity` | Identity-resolution preview | `write`; delegates to the canonical identity seam. |
| POST | `/v1/data-exchange/imports/{import_id}/preview/graph` | Graph-mutation preview | `write`; delegates to the canonical commit preview. |
| POST | `/v1/data-exchange/imports/{import_id}/commit` | Commit the import | `admin`; enqueues the canonical `import.commit` durable job. |
| POST | `/v1/data-exchange/imports/{import_id}/rollback` | Roll back a committed import | `admin`; uses canonical source-tag rollback. The manifest also reports `semantic_facts_deleted`: the import's canonical semantic facts are removed with it. |

For CSV commits, the worker resolves Rights Authority decisions for
`tenant_lake`, `write_tenant_graph`, and `tenant_insights` against the import's
source before identity, Bronze, Silver, or graph writes. A durable active grant
for the exact tenant and source must remain valid through the writes. Missing,
denied, wrong-source, revoked, or unavailable rights fail closed as
`import_rights_denied`; the import session keeps the attempt history and any
durable decision references. Successful commit records and Bronze/Silver
evidence retain those references, and governed graph mutations carry the graph
decision reference. Silver remains a best-effort projection under its existing
contract. CSV graph writes currently use the mutation gateway's shadow mode,
but the commit is not acknowledged complete unless its graph-ledger rows retain
durable rights references. If projection succeeds and a ledger append fails,
the import remains failed; requeue resumes under the preserved commit ID and
repairs an already projected same-commit edge without adding a duplicate.

### Saved import mappings

| Method | Path | Summary | Notes |
|---|---|---|---|
| GET | `/v1/data-exchange/import-mappings` | List saved mappings | `read`. |
| POST | `/v1/data-exchange/import-mappings` | Save a mapping | `write`. |
| GET | `/v1/data-exchange/import-mappings/{mapping_id}` | Fetch one mapping | `read`; tenant-scoped (cross-tenant → 404). |
| DELETE | `/v1/data-exchange/import-mappings/{mapping_id}` | Delete a mapping | `write`. |

### Export envelope

| Method | Path | Summary | Notes |
|---|---|---|---|
| GET | `/v1/data-exchange/exports/types` | Available exporter types | `read`. |
| POST | `/v1/data-exchange/exports` | Request an export | `admin`; enqueues the canonical `export.generate` durable job. |
| GET | `/v1/data-exchange/exports` | List export envelopes | `read`. |
| GET | `/v1/data-exchange/exports/{export_id}` | Fetch one export envelope | `read`. |
| DELETE | `/v1/data-exchange/exports/{export_id}` | Delete an export artifact | `admin`. |

### Signed transfers (ObjectStore presigned URLs)

| Method | Path | Summary | Notes |
|---|---|---|---|
| POST | `/v1/data-exchange/transfers/{artifact_id}/upload-url` | Short-TTL presigned PUT URL | `write`; requires `signed_transfers_enabled`. |
| POST | `/v1/data-exchange/transfers/{artifact_id}/upload-complete` | Server-side size/hash/prefix verification | `write`. |
| GET | `/v1/data-exchange/transfers/{artifact_id}/download-url` | Short-TTL presigned GET URL | `admin`; mirrors the canonical export-download audit. An egress artifact made before a fence raise or an erasure request answers **409**; generate it again. |

**Exports after a revocation.** A tenant fence raise, an erasure request (and
again when its erasure job finishes), a consent denial or withdrawal, or a
tenant deletion advances the tenant's revocation epoch. An export artifact built under an older
epoch is refused: `GET /v1/exports/{artifact_id}/download` and the egress
download URL answer **409** ("Generate it again"), and **503** when the epoch
cannot be read. An export job whose epoch moves while it runs fails with
`revoked_during_generation` and writes no artifact. Every export manifest also
records the exporter's declared `purpose` (a consent-registry purpose, an
Aether controller activity, or `tenant-instruction`) and its `data_use`
(`{use: "export", rights_rollout}`). The same request repeated within the hour
returns the same job unless the epoch has moved since, so "generate it again"
after a **409** always builds a new artifact. `POST /v1/exports` answers **503**
when the epoch cannot be read.

### Artifact history (read)

| Method | Path | Summary | Notes |
|---|---|---|---|
| GET | `/v1/data-exchange/artifacts` | Unified artifact history (paged) | `read`; filters: direction / artifact_type. |
| GET | `/v1/data-exchange/artifacts/{artifact_id}` | One artifact envelope | `read`. |

### Reports plane (PDF egress)

| Method | Path | Summary | Notes |
|---|---|---|---|
| POST | `/v1/data-exchange/reports` | Request a report render | `admin`; requires `reports_enabled`. |
| GET | `/v1/data-exchange/reports` | List report renders | `read`. |
| GET | `/v1/data-exchange/reports/{report_id}` | Fetch one render | `read`. |
| GET | `/v1/data-exchange/reports/{report_id}/download` | Download the rendered PDF | `admin`; bytes streamed from ObjectStore. |
| DELETE | `/v1/data-exchange/reports/{report_id}` | Delete a render + object | `admin`. |

Ops/hardening (M7) adds durable reconcile / expire / cleanup jobs
(`data_exchange.reconcile_artifacts`, `data_exchange.expire_artifacts`,
`data_exchange.cleanup_artifacts`, `data_exchange.finalize_pending_egress`)
that reconcile `data_artifacts` metadata against ObjectStore state with
strict tenant-prefix-scoped deletion.

## Rights Authority — `/v1/rights` (blueprint §16/§17/§66)

The canonical rights/IRRL runtime surface: it resolves — and durably records —
the *effective* rights decision governing a requested use of a source, reads a
tenant's durable decision ledger, and runs the §66 revocation pipeline against a
tenant-owned grant. Doctrine is *fail closed* (blueprint §1.5/§13): the router
is **always mounted** in `main.py` beside `/v1/dsr`, but while the authority is
in rollout `off` (the default) every route returns HTTP 503 and no data is
read, resolved, or revoked.

**Availability:** `RIGHTS_AUTHORITY_ROLLOUT=off|shadow|warn|enforce`, default
`off`; unset or invalid ⇒ `off` ⇒ inert. Activation is deliberate: set
`RIGHTS_AUTHORITY_ROLLOUT=shadow|warn|enforce` and restart. `shadow` and `warn`
evaluate and return observational metadata without making a denial binding;
`enforce` makes the decision/revocation result authoritative. The resolver's
consent seam (the server consent authority behind `services/api/governance/consent/authority.py`)
and the §66 revocation pipeline therefore remain fail-closed at the mutation
boundary until `enforce`.

**Authorization:** each handler is gated on a **granular `rights.*` grant**
(`services/api/tenancy/rights_authority/permissions.py`), not the bare
single-word scope: `rights.decision.resolve` (effective-rights resolution),
`rights.decision.read` (tenant-scoped decision read), and
`rights.revocation.run` (the §66 revocation pipeline). The legacy single-word
scopes are preserved as *aliases* — `read` confers
`rights.decision.resolve` / `rights.decision.read`, `write` confers
`rights.revocation.run` — so an already-granted tenant session keeps working and
nothing previously reachable became unreachable. `Role.ADMIN` still
short-circuits. The `rights` RBAC domain is registered in `ALL_DOMAINS` /
`GovernanceDomain` / `packages/shared/security-governance.ts`, so the dotted
grants resolve against real role authority rather than being edge cosmetics.
Routes also enforce the caller's tenant server-side. The actor whose rights are
resolved is the **authenticated caller** (derived from `tenant_actor`), never a
client-supplied identity. The durable decision store is a tenant-scoped
**ledger** — tenant (not actor) is the ownership boundary — so a read-only
principal can resolve/read while only a revocation grant can revoke.
Cross-tenant body/route mismatches are refused server-side (403) before any
resolver/pipeline work; unknown or cross-tenant records read as 404. The
Generalization Gateway is deliberately **not** exposed over HTTP: its
eligibility context (PII/population/grants) is server-derived from lineage +
data-profiling evidence, never client-asserted.

### POST `/v1/rights/decisions/effective` — resolve + durably record an effective-rights decision

Grant `rights.decision.resolve` (a read-class query that changes nothing; the
§17 decision is recorded for the tenant audit ledger as a side effect). Legacy
alias: `read`. Rollout gate: `503` when `off`.

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string | The caller's tenant (must equal the authenticated principal's tenant). |
| `source` | string | Governing rights/source id — a **single** ref mirroring `RightsDecisionRequest.source_id` (lists are rejected). |
| `artifact` | string? | Optional artifact being used. |
| `requested_use` | string | The requested use. |
| `purpose` | string | Purpose of the requested use (required — grants/receipts are matched by purpose). |
| `destination` | string | Destination/scope of the requested use (required — part of the §17 decision identity). |
| `subject_ref` | string? | Optional canonical data-subject reference for consent receipt lookup; `consent_basis` remains legal/purpose metadata. |
| `as_of` | string? | Optional ISO as-of instant. |

Response: `APIResponse.data` = the durable `RightsDecision` (`decision_id`
`rdec_...`, disposition, reason codes, effective-as-of, §17 identity key).

Errors: `503` rollout `off`; `403` cross-tenant; `422` validation (a list
`source`, or a missing `purpose`/`destination`, is rejected).

### GET `/v1/rights/decisions/{decision_id}` — tenant-scoped decision-ledger read

Grant `rights.decision.read`. Legacy alias: `read`. Rollout gate: `503` when
`off`. The record must belong to the caller's tenant; unknown or cross-tenant
records read as `404` (the store is tenant-isolated and the route checks tenant
equality server-side). Returns the full durable `RightsDecision` row.

### GET `/v1/rights/projection-shadow` — projection-read decisions in shadow (WO-01)

Grant `rights.decision.read`. Tenant-scoped. Reports its own gate,
`RIGHTS_PROJECTION_READ_ROLLOUT` (`off` | `shadow` | `enforce`, default `off`;
`warn` runs as `shadow`), not `RIGHTS_AUTHORITY_ROLLOUT`. While the gate is
`shadow`, every governed 360 frame read (`POST /v1/experience360/frames` and the
Entity and Relationship Records) schedules, off the request path, one resolver
decision per active source of the tenant: `render_insights` to `tenant_internal`,
`artifact_class` `tenant_projection_read`, subject included because consent can
differ per subject. The decision is recorded and changes nothing; the frame is
returned exactly as before. A decision for the same tenant, source, grant and
subject is reused for five minutes. Returns `mode`, `evaluations`,
`would_restrict`, per surface and source counts with the last decision ref, and
the restricting reason codes, from `rights_projection_read_shadow` (one row per
tenant, surface and source; no subject references).

Exports use the same ladder under their own gate, `RIGHTS_EXPORT_ROLLOUT`
(default `off`; staging `shadow`). Each generated export artifact, and each route
that hands data out (downloads, CSV and PDF files, evidence packs, shared case
files), records one decision per source the tenant holds or held a grant for:
`export` to `tenant_export`. An exporter's per-source row counts are not rights
sources and are never decided on. `export` is allowed only by a grant created with
`tenant_export_allowed`. In `shadow` nothing else changes. The summary reports each use
under `by_use` and each gate under `modes`; export rows have scope
`export:{export_type}`.

Retention follows the same ladder under `RIGHTS_RETENTION_ROLLOUT` (default
`off`; staging `shadow`). Every rights decision now carries the retention
authority's action in `retention` (with `lifecycle:<basis>` in its evidence
refs) instead of a placeholder: the blueprint §9 precedence over the stored
authorities that exist (an active legal hold, the source grant's state and its
own `retention_authority` / `termination_authority`, and the storage policy
when the artifact class is a storage resource type), falling back to the
retention-safe platform default (`preserve`). Stored events are decided per source
and per event retention class: while the class's window runs the event stays, so a
`financial_7y` event outlives a shorter storage window, and the grant of one source
never keeps or releases the events of another. A packed object goes only as a whole,
so one event that must stay keeps it. Levels with no stored authority yet (legal
prohibition, contract, source license, tenant rights profile) are never invented.
In `shadow` the storage retention sweep records the decision per scope in its report (`retention_authority`: decisions,
`would_block`, bases); in `enforce` it also skips a removal the decision does
not allow, and an unavailable decision blocks (fail closed).

**Enforce** (either gate set to `enforce`; off everywhere by default, staging
stays `shadow` until shadow review). The same decisions are taken before the
data leaves, and fail closed:

- A governed frame read (`POST /v1/experience360/frames`) is decided
  synchronously before the frame is built. Frames carry no per-source
  provenance, so enforcement is per frame: when any source the tenant holds or
  held a grant for is denied `render_insights` (a revoked, expired or missing
  grant is denied `grant_revoked` / `no_grant`, since its retained data is still
  read), or its decision or the source list is unavailable, the read answers
  `403` with `{code: "rights_restricted", use, restricted_sources,
  reason_codes}`. A tenant that never held a grant is allowed. Every such
  source is decided (up to 1,000; a larger set is refused with
  `source_set_exceeds_evaluation_limit`); shadow evaluates the first 50 and
  reports `truncated` and `sources_total`.
- An Entity or Relationship Record is decided for the whole Record (scope
  `record:entity_record` / `record:relationship_record`) before any section,
  lineage, delegation or attribution read; a `403` from any section's frame
  also refuses the whole Record, never one degraded section.
- Financial evidence (`POST /v1/observability/mcp/intelligence`,
  `GET /v1/observability/mcp/observations/{id}`), lake reads and the raw records of
  a provider connection are decided before they are read. Financial evidence is
  decided only on financial sources, and raw records only on the sources of that
  connection, so a grant withdrawn elsewhere does not close them.
- A route that hands data out is decided before it answers, downloads included: an
  artifact made while a grant was active answers `403 rights_restricted` once the
  grant no longer allows it. Someone outside the workspace (a shared case file or
  shared orders) gets the same answer as for an item that does not exist.
- An export is decided after the artifact is generated and before it is
  written. A restricted export fails the `export.generate` job with error
  `rights_restricted` (result carries the same detail); no artifact is stored.

### POST `/v1/rights/revocations` — run the §66 revocation pipeline

Grant `rights.revocation.run` (a destructive mutation — aliased by `write`,
never by `read`). Rollout gate: `503` when `off`.

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string | The caller's tenant (must equal the authenticated principal's tenant). |
| `grant_id` | string | Tenant-owned grant to revoke — ownership is verified inside the pipeline (Step-0 grant load), never asserted by the caller. |
| `reason` | string | Revocation reason. |
| `delivery_evidence` | string[] | Optional delivery/notice evidence. |

The pipeline loads the grant by id and refuses any unknown or cross-tenant
grant (`RevocationError` → `404`) before a single decision/impact row is
recorded. Response: `APIResponse.data` = the revocation summary (decisions
denied, impacts cascaded/queued, pending remediation).

Revoking a grant through any other route lists the same clean-up work. Clean-up rows
that have moved past `pending` are not reset by a second run.

## Reconciled Control Plane (operator surface, v8.12.0, flag-gated)

The Reconciled Control Plane converges managed integrations (SDKs, connectors,
provider connections, webhooks, imports, curated feeds) toward an authorized,
healthy, supportable desired state — *install once, continuously reconcile*.
This section documents the operator **read surface**; the engines behind it
(reconcile classification, ChangeSet planning/execution, admission) are flag-gated OFF and
exercised by tests only. Full architecture + boundaries:
`docs/architecture/RECONCILED_CONTROL_PLANE.md`; close-out evidence in
`docs/product/productization/reconciled-control-plane/EXECUTION_STATE.md`.

**Availability:** the router is mounted in `main.py` only behind
`settings.reconciled_control.enabled` AND `settings.reconciled_control.kyber_route_enabled`
(`AETHER_RECONCILED_CONTROL_PLANE_ENABLED` + `AETHER_RECONCILED_CONTROL_KYBER_ROUTE_ENABLED`)
— OFF by default. Routes are read-only; there is no tenant-facing counterpart.

**Authorization:** every route requires the Kyber operator gate
(`kyber:operator` permission; fail-closed denial otherwise). The surface is
declared in the Kyber console vocabulary: capability
`kyber.reconciled_control.read` (domain `reconciled_control`, action `read`,
scope `all_tenants_aggregate`, disclosure D4 event evidence) rides the
`_READ_EVIDENCE` role-template grant beside `kyber.audit.read`, and each route
below carries a `kyber_routes` registry declaration
(`config/route_registry.yaml`) that engages denial once backend authorization
enforcement is on.

### Managed-integration registry + review surface (all GET)

| Method | Path | Summary | Notes |
|---|---|---|---|
| GET | `/v1/admin/kyber/managed-integrations` | List managed integrations | Filters: tenant/environment/kind; registry + last-reconcile evidence |
| GET | `/v1/admin/kyber/managed-integrations/{managed_integration_id}` | One integration detail | Includes last reconcile run + drift summary |
| GET | `/v1/admin/kyber/managed-integrations/change-sets` | List ChangeSets | Planning + status + risk/guard fields |
| GET | `/v1/admin/kyber/managed-integrations/change-sets/{changeset_id}` | One ChangeSet detail | Status history, risk, approvals evidence |
| GET | `/v1/admin/kyber/managed-integrations/approvals` | Approval records | §21 role-gated review queue |
| GET | `/v1/admin/kyber/managed-integrations/action-required` | ActionRequired items | §12.14 exceptions awaiting an operator decision |

## Prediction-market observation

Mounted only when `AETHER_PREDICTION_MARKET_INGESTION_ENABLED` is set; each venue also needs its own flag (`AETHER_PROVIDER_POLYMARKET_ENABLED` / `AETHER_PROVIDER_KALSHI_ENABLED`). Observation-only: Aether never places orders. Callers submit venue payloads; Aether does not poll the venues, and a venue-reported resolution is stored as reported and is never evidence of settlement.

| Method | Path | Permission | Summary |
|---|---|---|---|
| POST | `/v1/prediction-markets/observations/normalize` | `write` | Validate a Polymarket or Kalshi market payload and return the canonical observation (`Decimal` outcome prices in [0, 1] as strings). Stores nothing (`persisted: false`). `404` when ingestion or the venue is disabled; `422` for an invalid payload |
| POST | `/v1/prediction-markets/observations` | `write` | Normalize and store the observation, tenant-scoped and immutable. Resubmitting the market's latest observation is an idempotent retry (`created: false`); any other content is a new occurrence, including a quote that returns to an earlier value (0.40 → 0.60 → 0.40 stores three rows), so latest and `as_of` reads follow the observed sequence. `received_at` is strictly increasing per market |
| GET | `/v1/prediction-markets/markets/{venue}/{market_ref}` | `read` | Latest stored observation for the tenant, with server-assigned `received_at`. Optional `as_of` (timezone-aware ISO-8601) returns the latest observation received at or before that instant. `404` when none exists |

The market normalizers behind these routes now live in the derivatives plane
(`value/derivatives/event_contracts.py`), where event contracts are
derivatives instruments: a condition with outcome tokens, the outcome bought as
the position side, and a venue-reported resolution state. Kalshi records are
read from the current `last_price_dollars` / `volume_fp` fields, with the older
integer-cent `last_price` still accepted.

## Venue account links

Gated by `AETHER_VENUE_ACCOUNT_LINKS_ENABLED` (default off; `503` while off).
A link binds one tenant subject to one read-only venue account. Every link
needs a consent receipt. A venue account has at most one owner per tenant
among active and disconnected links: linking it to a second subject returns
`400` `account_already_linked_to_another_subject`.

Behind every link the server creates a provider connection for the venue's
account capability (`<venue>.account.<capability>`, for example
`polymarket.account.activity_read`) and a data-rights grant for the source
`provider-account:<connection_id>:<account_ref>`. Wallet, key and OAuth links
are `personal_account` sources owned by the subject; tenant-push links are
`organization_system` sources owned by the tenant, and only their grant records
`tenant_export_allowed`. Account records are stored
only after the Rights Authority admits them under that grant. Each link
response carries `connection_id`, `source_id`, `grant_id` and
`source_relationship`; a key is never returned. Wallet venues (Hyperliquid,
Polymarket, dYdX, GMX, Drift) accept only wallet and tenant-push links
(`400` `venue_does_not_accept_read_only_api_key` otherwise); Kalshi accepts
key and tenant-push links (`api_key` = key id, `api_secret` = the PEM private
key; requests are signed per Kalshi's RSA-PSS scheme). Bybit (CEX perpetuals)
accepts key links (`api_key`, `api_secret`; HMAC-signed reads). Coinbase
Financial Markets futures (`coinbase_futures`, CFTC-regulated) accepts a CDP
key link (`api_key` = key name, `api_secret` = EC private key PEM; ES256 JWT
per request) or an OAuth link through the Aether-hosted Coinbase app. The reserved
`olympus` scope cannot hold a link (`400` `olympus_scope_not_linkable`).

| Method | Path | Permission | Summary |
|---|---|---|---|
| GET | `/v1/derivatives/account-links` | `derivatives:read` | Active and disconnected links; filter by `venue` or `subject_id`; `include_revoked=true` adds revoked rows |
| POST | `/v1/derivatives/account-links/wallet` | `derivatives:connect` | Link a wallet. `proof_evidence_id` must be active `wallet_ownership_verified` evidence of this tenant whose address, chain namespace, and bound subject match the request; otherwise `400` with a machine-readable reason (`wallet_proof_subject_mismatch`, `wallet_proof_address_mismatch`, ...) |
| POST | `/v1/derivatives/account-links/credential` | `derivatives:connect` | Link with a read-only venue key (`api_key`, optional `api_secret` and `passphrase`, `scopes`). Mutating scopes return `400`. The key is stored by the credential broker under the link's connection; re-linking the same account rotates it in place |
| POST | `/v1/derivatives/account-links/oauth/{venue}/start` | `derivatives:connect` | Begin an OAuth link through the Aether-hosted venue app: returns `authorize_url` (PKCE S256) and a signed state valid 10 minutes that names this tenant, subject, account and consent receipt. `400` `venue_oauth_not_supported` / `venue_oauth_app_not_configured` |
| POST | `/v1/derivatives/account-links/oauth/complete` | `derivatives:connect` | Redeem `state` + `code` (posted by the tenant app the venue redirected to). The state must be this tenant's, unexpired and unused; the code is exchanged with the Olympus app secret; a granted scope that is not read-only returns `400` `granted_scope_not_read_only`. The tokens become the link's credential; expired tokens are refreshed at sync |
| POST | `/v1/derivatives/account-links/tenant-push` | `derivatives:connect` | Record that the tenant already holds this account's activity for its own subject. Fills it then posts to `/v1/derivatives/runtime/observations` with `venue_id` and `account_ref` are admitted under this link's grant |
| POST | `/v1/derivatives/account-links/sync` | `derivatives:connect` | Read every active link of the tenant through rights admission and write admitted fills. Per-link result: `ok`, `degraded`, `denied` (the grant no longer admits; nothing after it is kept and the checkpoint does not move), `failed`, or `skipped` |
| POST | `/v1/derivatives/account-links/{link_id}/sync` | `derivatives:connect` | Same, for one link |
| POST | `/v1/derivatives/account-links/{link_id}/disconnect` | `derivatives:connect` | Stop reading the account: the credential is deleted and the connection disabled. The grant stays, so admitted activity keeps its governed uses. Linking again reconnects under the same grant |
| POST | `/v1/derivatives/account-links/{link_id}/revoke` | `derivatives:connect` | Revoke the grant first (the next raw write for the account is denied), then delete the credential and close the connection. Later propagation runs exclude the account. `404` for another tenant's link |

Orders, fills and positions need their market's reference row first; intake
of one without it returns `409` `market_reference_missing`. Kyber operators
provision the Olympus market sources that fill the registry:

| Method | Path | Permission | Summary |
|---|---|---|---|
| GET | `/v1/admin/kyber/derivatives/runtime/market-sources` | Kyber operator | Olympus market-reference source per supported venue (Hyperliquid, dYdX, Polymarket, Kalshi, Bybit, Coinbase futures), or `null` when none is provisioned or its grant was revoked |
| GET | `/v1/admin/kyber/derivatives/runtime/oauth-apps/{venue}` | Kyber operator | Whether the Aether-hosted OAuth app for a venue is configured (client id and scopes, never the secret) |
| PUT | `/v1/admin/kyber/derivatives/runtime/oauth-apps/{venue}` | Kyber operator | Store or rotate the Olympus OAuth app credential (`client_id`, `client_secret`) under the reserved `olympus` scope |
| POST | `/v1/admin/kyber/derivatives/runtime/market-sources/{venue}` | Kyber operator | Provision the venue's source under the reserved `olympus` scope: a connection for `<venue>.markets.market_data` and a `public_reference` grant of class `olympus_provider`. Idempotent; `400` `market_reference_not_supported` for venues without a public market fetcher |

DSR erasure revokes each of the subject's link grants, deletes their
credentials and then deletes the rows. A client cannot supply
`source_id`, `source_grant_ref` or `rights_decision_ref` in a fill's
`source_refs`; the server strips them and writes its own.

## Propagation & Diffusion lens

Gated by `AETHER_PROPAGATION_LENS_ENABLED` (default off; `503` while off).
Requires `analytics` and `derivatives:read`, and computing a run requires the
tenant's `derivatives.enabled` entitlement (`403` `derivatives_not_entitled`).
Each computed run, subject summary or recompute records one
`propagation_run_computed` usage event. Read-only: computes over the caller's
own linked subjects and never writes graph truth. Responses follow
`packages/shared/contracts/propagation-run.schema.json`.

| Method | Path | Summary |
|---|---|---|
| POST | `/v1/social360/propagation/runs` | Compute one run for `window_start`..`window_end` (optional `instrument_keys`, `channels`, `exposure_window_seconds`, `max_hops`, `include_live`). Returns one episode per instrument and side: first-entry adopters, evidence-backed exposure paths, separate reach/radius/breadth/velocity/lag metrics, an exposed-vs-unexposed baseline, coordination signals, and an inferred `organic` / `viral` / `coordinated` / `insufficient_data` classification. `include_live` first syncs the tenant's linked accounts through rights admission. Runs use only fills admitted under a grant; others are excluded and reported as `unadmitted_fills_excluded` |
| POST | `/v1/social360/propagation/subjects/{subject_id}/summary` | Profile360 view of one subject inside the same run: episodes seeded or joined, and inbound and outbound paths |
| GET | `/v1/social360/propagation/runs` | Saved runs of the tenant (runs created with `save=true`), newest first |
| GET | `/v1/social360/propagation/runs/{run_id}` | One saved run with `stale` and `stale_reasons`: `source_grant_revoked` when a grant behind one of its fills is no longer active, `linked_population_changed` when links were added, revoked or reassigned, `algorithm_changed` when an earlier version of the calculation made it. `404` for another tenant's run |
| POST | `/v1/social360/propagation/runs/{run_id}/recompute` | Run the saved query again over current inputs and save the new run with `supersedes` set. When the result is unchanged (same `run_id`) nothing is superseded; the saved run's provenance (`grant_refs`, `population_digest`) is refreshed in place if it moved, so its staleness clears |


## Retarget recommendations, stablecoin reconciliation, Kyber fleet aggregate

| Method | Path | Permission | Summary |
|---|---|---|---|
| GET | `/v1/recommendations/{entity_id}` | `read` | Retarget recommendations for an entity, highest score first |
| GET | `/v1/recommendations/{id}/status` | `read` | Review and execution status of one recommendation |
| POST | `/v1/recommendations/{id}/approve` | `write` | Approve and push the audience to the recommended ad platform. The reviewer recorded is the authenticated caller; a `reviewed_by` in the body is ignored. A failed push returns `502` and puts the recommendation back in `pending_review` |
| POST | `/v1/recommendations/{id}/reject` | `write` | Reject with a reason (final); reviewer is the authenticated caller |
| POST | `/v1/stablecoins/reconciliation` | `stablecoins:investigate` | Compare independently sourced amounts (`tenant_reported`, `onchain`, `provider`…) for one of the tenant's observations. Appends a record to the reconciliation trail (`matched`, `partial`, `mismatched`, `missing_onchain`, `unresolved`) and never changes the observation. `404` for an observation the tenant does not own |
| GET | `/v1/kyber/aggregate/fleet` | Kyber operator | Cross-tenant operator snapshot: worker fleet health, credential slot states (no secrets), provider cursor and reconciliation roll-up, activation and readiness roll-ups, credential-audit count. Each roll-up reports `truncated` when it hit its row limit; a source with no signal reports `null`, never a fabricated zero |

Approving a delivery-eligible suggestion from a notification source hands it to the delivery pipeline; recording a suggestion outcome runs the outcome loop to `closed` (see the suggestion intelligence source of truth).

### Profile journeys, freshness and agent drift evidence

- `GET /v1/profile/{id}/unified-journey` and `GET /v1/journeys/{id}/steps`
  reject naive `after`/`before` bounds (400). The profile route also takes
  `tz` for date-only bounds and `cursor` for the next page; a cursor from an
  older journey version is a 409. Pages carry `next_cursor`, `has_more` and
  `complete`, and `meta.journey_bounds` gives the true first and last step.
  The in-memory step store filters by instant, as SQL does.
- `GET /v1/profile/{id}/summary` adds `snapshot.activity` from session
  rollups (counts null, not 0, when the rollups are unavailable).
- `GET /v1/profile/{id}/quality` and `/data-freshness` report a freshness state
  per dimension (`fresh`/`aging`/`stale`/`unknown`/`unavailable`/
  `not_applicable`); unknown freshness never yields `readiness_status: ready`.
- Journey stitcher output gives `completion_rate` null and
  `completion_state: in_progress` for a journey still under way (1 completed,
  0 abandoned).
- Agent behavioral drift compares a feature only when each window has at least
  10 observations of it. With no comparable feature the status is
  `insufficient_evidence`, not `no_drift_detected`. Every result carries
  `assessment` (both windows, sample sizes, comparable features, coverage,
  model version). When the scheduler's current window was skipped (truncated),
  the result is `current_assessment_unavailable` with the older comparison
  under `historical`, and it raises no risk signal.

### 360 frames: applicability and readiness

- A frame slot that no binding serves for the requested subject kind is
  `not_applicable` with `slot_not_applicable_to_subject_kind`; it does not
  count against frame readiness. Disclosed limitations never make a frame
  `partial`. A slot's state no longer depends on which other slots were
  requested in the same frame.

### Economic totals: currency, scope and lifecycle

- `GET /v1/economic/overview` sums spend in USD only from rows with an
  evidenced rate and never counts an unpriced credit as $0; an incomplete total
  is `null` with `UNPRICED_SPEND` or `UNPRICED_REVENUE`, and `TRUNCATED` marks a
  read past 5000 rows.
- `GET /v1/profile/{id}/economic/campaigns` is the profile's own contribution
  (its credits, in the window, for `campaign_id` when given); the campaign-wide
  revenue over the same window is `campaign_attributed_revenue`, and `roas` is
  the campaign's (`roas_scope: campaign`). Both are `null`, with
  `UNPRICED_CAMPAIGN_REVENUE` and `partial` quality, when any campaign credit
  has no USD value.
- `GET /v1/profile/{id}/economic/agentic` applies `window` to activity time and
  orders its timeline by instant.
- `GET /v1/profile/{id}/financials` resolves settlement attempts per payment
  intent and reports each actor's share; `/rewards` sums lifecycle steps apart,
  per unit; `/attribution` orders touches by occurrence time within the window.
