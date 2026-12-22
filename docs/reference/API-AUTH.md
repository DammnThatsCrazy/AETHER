---
title: API Authentication
slug: api/api-auth
section: reference
visibility: I
audience: [dev-junior, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 3
---

# API Authentication

Every non-public `/v1` request is authenticated by the middleware and resolved to
a tenant context.

## Credentials

- **API key**: `X-API-Key: <key>` — resolves tenant, plan tier, permissions.
- **JWT**: `Authorization: Bearer <jwt>` — HS256 (or RS256), claims → tenant.
- **Auth0 / OIDC**: frontends obtain a token; the backend validates it.

## Public paths (no auth)

`/v1/health`, `/v1/metrics`, `/docs`, `/openapi.json`, `/v1/auth/*` (register,
login, verify, recovery), `/v1/tenants`, and provider webhook endpoints
(signature-protected).

## Authorization

Tenant context carries role + permissions; routes enforce
`require_permission(...)`. Kyber operator routes use a fail-closed operator gate
(no Aether tenant may access Kyber) — see [Access Control](../architecture/ACCESS-CONTROL.md).
Cross-tenant access is denied; aggregate Kyber views are tenant-anonymous.

## Sessions and two-step verification

A signed-in person manages only their own sessions and two-step verification
(`/v1/me/sessions`, `/v1/me/mfa`); a teammate's session reads as not found.
From a human session these need only `read`, so viewers can secure their own
account. An owner or admin can act for another member who cannot: revoke all
of that member's sessions in the workspace (every active session, however
long their session history), or reset their two-step verification so they
can set it up again. Neither works on the organization
owner or the caller's own membership, and both are written to the audit
ledger. See [Access Control](../architecture/ACCESS-CONTROL.md).

## Destructive cleanup and rehearsal credentials

Administrative tenant cleanup is fail-closed. Durable API keys are revoked
before their rows are removed, then every corresponding Redis auth-cache entry
is evicted and read back to verify that a stale cache hit cannot authenticate.
Contained public-ingest identifiers are revoked before the tenant is deleted;
any repository or per-identifier failure aborts cleanup so an orphaned ingest
credential is never reported as removed. The deactivation fallback applies the
same credential invalidation contract but deliberately retains tenant data for
recovery.

The staging smoke harness uses two credentials with different boundaries. The
run-scoped tenant key is limited to data-plane checks. The encrypted durable
`STAGING_ADMIN_API_KEY` is the `ak_...` key returned by the one-time first-admin
bootstrap; it is validated against `/v1/me` with admin scope after wake and is
then supplied only to the diagnostics probes and the run-scoped bootstrap/cleanup
calls. It is never written to an artifact or used as the tenant's application
credential. The AWS `FIRST_ADMIN_BOOTSTRAP_TOKEN` is a separate one-time
Secrets Manager credential and is never copied into the GitHub admin-key secret.
A successful destructive cleanup must
return its complete erasure receipt, including consent/DSR, ingestion and
analytics records, profiles, and graph projection data. Billing and immutable
security-audit evidence remain retained under policy.

See [API Rate Limits](API-RATE-LIMITS.md) and [API Errors](API-ERRORS.md).
