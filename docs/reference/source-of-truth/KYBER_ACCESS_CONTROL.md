---
title: Kyber Access Control
slug: kyber/access-control
section: operations
visibility: I
audience: [architect, security, ops]
status: beta
since_version: 0.1.0
source_files: [services/api/governance/security/request_context.py, services/api/governance/security/route_registry.py, services/api/governance/security/policy_engine.py, services/api/governance/kyber/access/capabilities.py, services/api/governance/kyber/access/roles.py, services/api/governance/kyber/agent/gate.py, services/api/governance/kyber/agent/service.py, config/route_registry.yaml]
---

# Kyber Access Control

Kyber is the internal Olympus operator console. Its callers are **workforce
principals** — Google Workspace identities bound to a trusted device, carrying
role templates, capability grants and purpose-bound tenant access scopes. They
are not Aether tenants, and no Aether tenant may reach Kyber, including one
holding `Role.ADMIN`. The one caller that is not a person is the owner's
**platform agent** (§9).

This document is the authority for four things: the capability vocabulary, the
role-template → `AccessRole` mapping, disclosure levels, and how a route
declares the authority it requires.

---

## 1. Authority has four independent dimensions

A Kyber request is authorized along dimensions that are deliberately *not*
collapsed into a single "admin" bit:

| Dimension | Question it answers | Where it lives |
|---|---|---|
| **Capability** | *What operation?* | `services/api/governance/kyber/access/capabilities.py` |
| **Disclosure** | *How much may be revealed?* | `services/api/governance/kyber/access/disclosure.py` |
| **Tenant scope** | *Whose data?* | tenant access scopes (purpose-bound, expiring) |
| **Action class** | *How much can it break?* | `action_class` on each capability |

Holding a capability does not imply a disclosure level, and neither implies a
tenant scope. There is no `canViewAll`: reading fleet aggregates does not imply
reading one tenant, reading a tenant does not imply reading raw evidence, and no
read capability implies any command.

---

## 2. Capability vocabulary

A capability is the *name* a route declares. Each resolves to a
`(GovernanceDomain, PermissionAction, PermissionScope)` triple the existing
`AccessControlService` already evaluates, plus the two dimensions the governance
model does not carry: a disclosure ceiling and an action class.

`ALL_CAPABILITY_IDS` is the closed set. A route may not declare anything else —
an unknown id fails at load (see §5).

| Group | Capability ids |
|---|---|
| Platform / fleet | `kyber.platform.health.read`, `kyber.platform.cost.read`, `kyber.platform.release.read` |
| Graph | `kyber.graph.platform.read`, `kyber.graph.fleet.read`, `kyber.graph.cohort.read`, `kyber.graph.tenant.read`, `kyber.graph.entities.cross_tenant.read`, `kyber.graph.evidence.read` |
| Tenant inspection | `kyber.tenant.mirror.read_masked`, `kyber.tenant.mirror.read`, `kyber.tenant.raw.read` |
| Incidents | `kyber.incident.read`, `kyber.incident.manage`, `kyber.incident.close` |
| Command plane | `kyber.command.retry`, `kyber.command.requeue`, `kyber.command.replay`, `kyber.command.recompute`, `kyber.command.rebuild`, `kyber.command.pause`, `kyber.command.rollback`, `kyber.command.kill_switch` |
| Exports & governance | `kyber.export.create`, `kyber.audit.read`, `kyber.policy.read` |
| Source authority | `kyber.source_authority.manage` (action class 4, held by `founder_operator`, `emergency_root` and `cto_engineering_command`; the platform agent cannot hold it) |
| Platform agent | `kyber.agent.approve`, `kyber.agent.manage` (owner only; the agent can hold neither) |
| Workforce administration | `kyber.device.approve`, `kyber.workforce.manage`, `kyber.role.manage`, `kyber.workforce.self.read` |

Workforce administration is separated from every read capability on purpose: an
operator who can see everything still cannot grant themselves more.

`kyber.graph.entities.cross_tenant.read` (scope `all_tenants_admin`, D3, not
tenant-scoped) lets an operator search and open any tenant's entities without
a purpose-bound scope or a stated reason, as decided for the Kyber console. It
rides with the tenant read set (every role that holds `kyber.graph.tenant.read`
holds it, subject to the role's disclosure ceiling). The access decision is
recorded like every Kyber route, and each search (`kyber.cross_tenant_entity.search`,
with the query) and each entity opened (`kyber.cross_tenant_entity.view`, with
tenant and entity) is also written to the governance audit ledger — History.
Results are served only under `/v1/kyber/graph/entities/*`: never on a tenant
surface, never exported, never written into tenant data.

### Action classes

| Class | Meaning | Consequence |
|---|---|---|
| 0 | read / search / compare | — |
| 1 | note / acknowledge | — |
| 2 | retry / requeue | command capability required |
| 3 | recompute / replay a bounded window | command capability required |
| 4 | pause / rollback / high-impact tenant action | fresh step-up required |
| 5 | fleet-wide / global / destructive | fresh step-up required |

A principal's ceiling comes from its role templates (`max_action_class_for`). A
route whose declared class exceeds that ceiling is denied at the boundary.

### Tenant-scoped capabilities

A capability with `tenant_scoped=True` names *one tenant* and therefore requires
an active, purpose-bound tenant access scope naming that same tenant. Where the
route carries a `{tenant_id}` the authorization boundary matches the scope
against that tenant; where it does not, the boundary can only require that some
scope is active and leaves the precise target to the route's own Kyber
dependency, which knows which tenant the resource belongs to.

---

## 3. Role templates → AccessRole

Role templates (`services/api/governance/kyber/access/roles.py`) are the only way a principal
acquires capabilities. `ROLE_TEMPLATES` maps each template to its
`access_roles`, `capabilities`, `max_disclosure`, `max_action_class`, session
and device lifetimes, and allowed environments.

* `access_roles_for(template_ids)` → the governance `AccessRole`s used by the
  existing access-control and audit surfaces.
* `capabilities_for(template_ids)` → the union of granted capability ids.
* `max_disclosure_for` / `max_action_class_for` → the principal's ceilings.

The workforce `AccessRole` values are `olympus_founder`,
`olympus_engineering`, `olympus_product`, `olympus_observer` (alongside the
pre-existing `olympus_admin` / `olympus_operator`). Every workforce principal
resolves to `actor_type='olympus_operator'` with `tenant_id=None` — an operator
is never scoped to a tenant by identity, only by an access scope.

---

## 4. Disclosure levels

| Level | Reveals |
|---|---|
| `D0` | Platform topology: services, releases, dependency shape |
| `D1` | Fleet aggregates: cross-tenant counts/rates, never a tenant row |
| `D2` | Masked tenant summaries: one tenant, identifiers masked |
| `D3` | Tenant-visible Aether data — exactly what the tenant sees (Tenant Mirror) |
| `D4` | Event-level evidence: individual events, lineage, decisions |
| `D5` | Restricted raw evidence: unmasked raw records; always step-up gated |

Levels are ordered and composed by **minimum**: `effective_disclosure(...)`
takes the least-revealing of every constraint in play (role ceiling, route
declaration, purpose, environment, device state, session strength, consent).
`D2` and above name a tenant and require a scope; `D4` and above require fresh
step-up.

---

## 5. Route registry v3 — declaring authority

`config/route_registry.yaml` is `schema_version: 3`. Policy is still derived
from the path (prefix → domain → sensitivity/risk; any path containing `/kyber`
is operator-required, audited and high risk). v3 adds an **optional per-route
declaration**:

```yaml
kyber_routes:
  - route: "GET /v1/kyber/tenants/{tenant_id}/operational-envelope"
    capability: kyber.tenant.mirror.read
    disclosure: D3
    action_class: 0
```

* `route` is `"<METHOD> <FastAPI path template>"`; `METHOD` may be `*`.
* `capability` **must** be in `ALL_CAPABILITY_IDS` — an unknown id raises
  `ROUTE_REGISTRY_UNKNOWN_CAPABILITY` at load, so a typo is a startup failure
  rather than a silently unenforced route.
* `disclosure` must parse as `D0`..`D5`; `action_class` must be `0..5`;
  duplicate `route` keys are rejected.

`classify(path, method=None)` layers the declaration over the derived policy and
returns `required_capability`, `minimum_disclosure` and `action_class`. The
single-argument form `classify(path)` still works, and a route with no
declaration classifies exactly as it did under v2 with the three new fields
defaulting to `None`/`0`.

**Undeclared is not unguarded.** A Kyber route with no entry still requires an
operator, because `kyber_operator_required` is derived from the path. It is
simply not yet capability-classified — a gap to close, never a state to leave a
shipped route in. New routes are declared below the marked insertion point in
the catalog.

Validated by `scripts/release/check_route_registry.py` and
`tests/unit/test_route_registry_coverage.py`.

---

## 6. Enforcement points

### Admission

An Aether route is opened by an API key. Kyber callers have none, so
`governance/kyber/agent/gate.py::admit` runs first and admits:

* a signed-in person on Kyber routes. Their session must hold the route's
  declared capability; a changing route nobody has declared needs a role that
  may make high-impact changes;
* `founder_operator` on `/v1/admin/**`, where any change also needs a fresh
  step-up. A Kyber session never opens a tenant route;
* the platform agent (§9).

Four routes create an identity and so run before one exists (`PREAUTH_ROUTES`):
login, its callback, accepting an invitation, and the bootstrap.

### Middleware (the leverage point)

`middleware/middleware.py::_evaluate_route_policy` classifies every request
against the registry independently of route dependencies. After the operator
check it enforces the declared capability:

* no resolvable workforce context → deny;
* capability not held → deny;
* declared `action_class` above the principal's ceiling → deny;
* tenant-scoped capability with no matching active scope → deny. Opening a scope
  (`POST /v1/kyber/scopes`) is the exception: it cannot require one.

Denials use the distinct code `ROUTE_POLICY_KYBER_CAPABILITY_REQUIRED`
(separate from `ROUTE_POLICY_KYBER_OPERATOR_REQUIRED`, so the two failure modes
are distinguishable in logs and dashboards). When a fresh step-up is all that is
missing, the refusal says so instead ("A fresh step-up is required for this
change", `denial_reason: step_up_required`), and Kyber offers the sign-in beside
the control. This is what carries capability
authority to ~158 existing `require_kyber_operator` call sites without editing
them.

### Policy decisions

`PolicyEngine.check_kyber_access(...)` records the outcome under
`policy_key="kyber.access"`. That key is in `_SENSITIVE_KEYS`, so **allowed**
decisions are persisted alongside denials — an operator access log that records
only refusals is not an access log. It runs through the shared `_finalize`
path: the decision lands in `security_policy_decisions` and a linked
`audit_ledger` entry is written. There is no second table and no second ledger.
The method records a decision; it does not re-evaluate authority, because a
second divergent copy of the rules is precisely the failure this design avoids.

---

## 7. Compatibility adapter and migration path

`is_kyber_operator` / `require_kyber_operator`
(`services/api/governance/security/request_context.py`) keep their names, signatures and
exception types — `UnauthorizedError` when nothing identifies the caller,
`ForbiddenError` when the caller is identified but not an operator. What changed
is the order of resolution:

1. **Workforce session first.** A valid Kyber session resolves the caller to an
   `ActorContext` with `actor_type='olympus_operator'`, `tenant_id=None` and
   roles from `access_roles_for(role_template_ids)`. No Aether tenant and no
   tenant permission is needed or consulted.
2. **Legacy fallback**, only while `KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED` is
   true: the `kyber:operator` permission grant or the operator tenant-id
   allowlist, inspected against the RAW permission list so a `Role.ADMIN` tenant
   cannot pass.
3. **Otherwise deny**, with `legacy_identity_disabled` in the message.

`is_kyber_operator(tenant)` keeps its positional contract; the new optional
`request` argument is what admits a workforce session.

Worker-owned modules under `services/api/governance/kyber/access/` are imported **lazily**
inside functions. Every failure mode — module absent, import raising, or an
unawaitable coroutine returned to synchronous code — resolves to "no workforce
session", which callers treat as **deny**.

### Migration sequence

1. Ship the adapter with `KYBER_WORKFORCE_IDENTITY_ENABLED=true` and
   `KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED=true`. Both identities work.
2. Onboard workforce principals and devices; watch
   `route_policy_kyber_capability_observed` with
   `KYBER_BACKEND_AUTHZ_ENFORCED=true` and route policy in observe mode.
3. Declare the remaining Kyber routes in `kyber_routes`.
4. Set `KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED=false`. Legacy operator identity
   is retired across all call sites by one flag.

---

## 8. Flags and rollback

`config/settings.py::KyberWorkforceConfig`, attribute `settings.kyber_workforce`.

| Attribute | Env var | Default |
|---|---|---|
| `workforce_identity_enabled` | `KYBER_WORKFORCE_IDENTITY_ENABLED` | true (non-local) |
| `device_trust_required` | `KYBER_DEVICE_TRUST_REQUIRED` | false (identity-approved sign-in; see `KYBER_SESSIONS_AND_SCOPES.md` §1.4) |
| `backend_authz_enforced` | `KYBER_BACKEND_AUTHZ_ENFORCED` | true (non-local) |
| `scope_v2_enabled` | `KYBER_SCOPE_V2_ENABLED` | true |
| `step_up_required` | `KYBER_STEP_UP_REQUIRED` | true (non-local) |
| `legacy_operator_identity_allowed` | `KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED` | true local, false otherwise |
| `google_client_id` | `KYBER_GOOGLE_CLIENT_ID` | — |
| `google_client_secret` | `KYBER_GOOGLE_CLIENT_SECRET` | — |
| `google_redirect_uri` | `KYBER_GOOGLE_REDIRECT_URI` | — |
| `google_hosted_domain` | `KYBER_GOOGLE_HOSTED_DOMAIN` | — |
| `google_discovery_url` | `KYBER_GOOGLE_DISCOVERY_URL` | Google OIDC discovery |
| `webauthn_rp_id` | `KYBER_WEBAUTHN_RP_ID` | — |
| `webauthn_rp_name` | `KYBER_WEBAUTHN_RP_NAME` | `Kyber` |
| `webauthn_origin` | `KYBER_WEBAUTHN_ORIGIN` | — |
| `bootstrap_enabled` | `KYBER_BOOTSTRAP_ENABLED` | false |
| `bootstrap_founder_email` | `KYBER_BOOTSTRAP_FOUNDER_EMAIL` | — |
| `bootstrap_founder_google_subject` | `KYBER_BOOTSTRAP_FOUNDER_GOOGLE_SUBJECT` | — |
| `directory_sync_enabled` | `KYBER_DIRECTORY_SYNC_ENABLED` | false |
| — (read by `DirectorySyncService`, not a settings field) | `KYBER_DIRECTORY_MAX_AGE_HOURS` | 24 |
| `session_cookie_secure` | `KYBER_SESSION_COOKIE_SECURE` | true (non-local); declared but not read: the cookie's `Secure` attribute follows `AETHER_ENV` (`services/api/governance/kyber/sessions/cookies.py`), and the field is awaiting retirement (`delivery-unread-settings-flags-pending`) |

### Rollback

* `KYBER_BACKEND_AUTHZ_ENFORCED=false` turns off capability enforcement
  entirely — pre-migration behaviour, no code change.
* Route policy in observe mode (`ROUTE_REGISTRY_ENFORCED=false`) keeps the
  checks running but warns and increments
  `route_policy_kyber_capability_observed` instead of denying.
* `KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED=true` restores the legacy operator
  path.

### Staging / production fail-closed

Mirroring the `ROUTE_POLICY_ENFORCEMENT_REQUIRED` precedent, `Settings()` raises
`KYBER_WORKFORCE_ENFORCEMENT_REQUIRED:` on a deploy target when workforce
identity is disabled, backend authz is in observe mode, step-up is off,
legacy operator identity is still accepted alongside workforce identity, the
founder bootstrap path is open, or the Google client id / redirect URI /
WebAuthn RP id / origin are unset while workforce identity is on. Device trust
is not a deploy-target requirement: an invited Google Workspace identity with
Workspace 2-Step Verification is the sign-in bar, and fresh step-up (Google
re-authentication) guards the high-impact action classes.

---

## 9. The platform agent

Olympus runs one agent for the owner. It can see the whole system and change
nothing the owner has not approved, one change or one type of change at a time. It has no Google account, session, passkey or step-up.

**One key.** A founder with a fresh step-up connects it at `/platform-agent`
(`POST /v1/kyber/agent/keys`). The key is shown once, stored as a hash and sent
as `X-Kyber-Agent-Key`. It does not expire. It stops on the next request after
it is revoked, or once the founder who created it is no longer an active
founder.

**Reading** needs nothing more, within the `platform_agent` template. A tenant
still needs an open scope with a purpose and reason, and a route declared as raw
evidence (D5) needs an approval, checked at admission whatever its handler asks. `PREPARING_ROUTES` lists the few POSTs it may send unapproved:
opening a scope, drafting, dry-running and verifying a command, and filing its
own requests.

**Changing** anything takes three steps:

1. The agent files the exact change (`POST /v1/kyber/agent/actions`): a method,
   path, tenant and body, or an operation outside Aether such as a merge or a
   deployment.
2. The owner approves it at `/platform-agent`. The page shows what Aether
   recorded, apart from the agent's own words, and the decision names its
   digest. Class 4 and above, any undeclared changing route, raw evidence and
   every outside operation except a merge need a fresh step-up.
   Waiting requests are listed oldest first and apart from the history, so newer
   ones cannot push one out of the owner's reach.
3. The agent sends that request with `X-Kyber-Approval`. Any difference is
   refused. An approval works once and lasts 24 hours; a request waits 7 days. A
   command that changed after approval is refused. An answer of 500 or above, or
   none, is recorded as `unknown` and is never retried on the same approval. A
   command's record follows the command: `failed` if it failed, `unverified` until
   its own checks pass, and `succeeded` once they do.

Aether cannot carry out an outside operation. The agent's host claims the
approval, does the work with its own credentials and reports the result, so
those records are the host's word.

**Standing permissions.** The owner may let the agent make one type of change
without asking, once it has made at least one that worked. There is no score and
no set number: `GET /v1/kyber/agent/record` counts how each type went and says
who confirmed it (Aether's own checks, only Aether's reply, or the agent's host),
and the owner judges.

- The type comes from Aether, not the agent: the route, the command type, or for
  an outside change everything that sets its reach. A merge into `development`
  and one into `main` are different types, and so is each deployment environment.
  Other outside operations, raw customer reads and routes that take any path have
  no type, so they are asked for every time.
- Giving one needs a founder's fresh step-up (`POST /v1/kyber/agent/permissions`).
  Withdrawing needs none (`.../permissions/{grant_id}/withdraw`). It covers every
  customer, belongs to one key, and ends when that key is revoked or the founder
  who gave it stops being one.
- Aether then approves a matching change as it is filed. The approval is the same
  as any other: that exact change, once, within 24 hours.
- Aether messages the operator tenant's notification channels as each one starts,
  without going through the agent. With no channel set up, the alert is only
  stored and the change shows at `/platform-agent`.
- One change that ends `failed` or `unknown`, or whose command fails its checks,
  withdraws the permission and sends an urgent message. While one is `unverified`, or has run for over an hour, the
  permission rests and the owner is asked.
- A change approved under a permission that has since ended goes back to the
  owner instead of running.

**Never, even with an approval** (`never_allowed`): sign-in, workforce, devices,
emergency access, the agent's own keys and approvals, API and proof keys, break-glass,
credentials, webhooks, roles and members. Changes outside `/v1/kyber/**` and
`/v1/admin/**` are refused too. An agent that could reach these could stop
needing the owner.

Keys, actions and permissions are kept in `kyber_agent_keys`,
`kyber_agent_actions` and `kyber_agent_grants`
(`retention_class: legal`), and every transition is written to the audit ledger.
`KYBER_WORKFORCE_IDENTITY_ENABLED=false` turns the agent off with the rest of
Kyber sign-in; the pilot lane deploys that way.

---

## 10. Related fixes

Two authorization branches that predated this plane were corrected alongside it:

* `services/api/graph/operational_intelligence/routes.py` gated the graph reconciliation
  and cross-tenant graph-health paths on `getattr(tenant, "is_platform_admin",
  False)`. `TenantContext` has no such field, so the branch was permanently
  False and the documented operator path could not work. Both now use the
  canonical gate plus a required active tenant access scope.
* `services/api/intelligence/noesis/service.py::_resolve_scope` authorized cross-tenant Kyber
  access on `tenant.role == Role.ADMIN` — the very tenant the canonical gate
  rejects — and entered fleet-wide mode by substring-matching the user's
  natural-language message. It now uses the canonical gate, requires an active
  scope for single-tenant cross-tenant reads, and requires both an explicit
  `tenant_id` aggregate token and the `kyber.graph.fleet.read` capability for
  fleet-wide mode. The Noesis response contract is unchanged.
