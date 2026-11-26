---
title: Self-Serve Tenant Activation
slug: concepts/activation
section: concepts
visibility: I
audience: [architect, dev-senior, ops]
status: stable
since_version: "0.1.0"
source_files:
  - services/api/tenancy/activation/models.py
  - services/api/tenancy/activation/repository.py
  - services/api/tenancy/activation/service.py
  - services/api/tenancy/activation/routes.py
  - services/api/tenancy/activation/intents.py
  - services/api/tenancy/activation/planner.py
  - services/api/tenancy/activation/readiness.py
canonical_owner: platform@aether
estimated_read_minutes: 6
toc_depth: 3
last_synced_commit: "fffcd7dc5f02"
---

# Self-Serve Tenant Activation

Activation is the tenant-facing loop that takes a new tenant from account
creation to first proven value, without operator hand-holding. It is additive
to — and does **not** replace — the CS-driven onboarding/implementation-plan
subsystem (`services/api/tenancy/onboarding`). It is mounted at `/v1/activation` **only when
`AETHER_ACTIVATION_ENABLED=true`** (default OFF; zero runtime change when off).
The staging release flags turn it on (production off until the staging proof
passes); `tests/unit/experience360/test_seeded_onboarding_journey.py` walks the
whole flow on the staging flags.

## State machine

`ActivationState` (`services/api/tenancy/activation/models.py`) — one record per tenant,
persisted in `tenant_activations`:

```
not_started → account_verified → plan_selected → billing_pending → billing_active
  → sdk_selected → keys_created → waiting_for_event → event_received
  → first_value_ready → complete
```

Every connector and SDK is optional. The SDK steps (`sdk_selected` →
`keys_created` → `waiting_for_event`) are one route to first value, not a
prerequisite: `event_received` may be entered from any pre-completion flow state
(`account_verified`, `plan_selected`, `billing_pending`, `billing_active`,
`sdk_selected`, `keys_created`, `waiting_for_event`) once durable first-event
evidence exists (below). So a tenant that only connects sources, only imports a
file, or only installs a browser SDK with a publishable site key still reaches
`first_value_ready` and can complete.

Off-path honest-halt states, set only when a precondition cannot be met (never
faked into a forward state): `manual_pending`, `blocked`, `externally_blocked`.
Evidence never moves a record out of an honest-halt state.

`ActivationService.advance()` enforces an explicit `allowed_from` transition map;
an illegal transition raises `ConflictError` (HTTP 409). A no-op self-transition
restamps `updated_at` but records no new history entry.

## Endpoints

| Method | Path | Effect |
|---|---|---|
| `GET`  | `/v1/activation/status` | Current record + derived `billing_state` + the tenant's durable `intents` (WS-3, lazily creates `not_started`). |
| `POST` | `/v1/activation/select-plan` | Records `plan_tier` (P1–P4) only. Never calls billing checkout. |
| `POST` | `/v1/activation/sdk-selection` | Records target platforms. |
| `POST` | `/v1/activation/create-sdk-keys` | Mints ingestion keys (returns raw key **once**). |
| `POST` | `/v1/activation/test-event` | Sends a canonical event through `/v1/batch` in-process. |
| `GET`  | `/v1/activation/first-value` | Honest first-value proof from the Bronze ledger. |
| `POST` | `/v1/activation/complete` | Allowed only when state is `first_value_ready`. |
| `GET`  | `/v1/activation/readiness` | One readiness chain (`tenancy/activation/readiness.py`): ordered stages, per-app SDK entries and one state per product 360 surface, with blocking reasons. Composed from this record, the SDK fleet, the outbox backlog, canonical-store presence and the recorded launch snapshot; it adds no new source of truth. Always mounted, even with activation disabled, because Home, Explore and onboarding read it. |
| `GET`  | `/v1/activation/intents` | WS-3 intent picker: every `ActivationIntent` goal + its recommended experience categories, plus the canonical category order/labels. |
| `POST` | `/v1/activation/intents` | Saves the tenant's chosen intent tokens (validated, canonical order, replace-on-reselect). |
| `GET`  | `/v1/activation/plan` | Recommended connect plan per experience, derived from REAL tenant connector rows (never fabricated). |
| `POST` | `/v1/activation/connect-action` | Runs one connect step through `connector_service` (`create_tenant_integration \| configure_credential \| enable_connection \| first_sync`). |

Tenant scope is derived from `request.state.tenant` only — never from the body.
GETs require `read`; state-changing POSTs require `Permissions.WRITE`.

## Intent-driven activation (WS-3)

The activation flow also turns a tenant's *goals* into connect steps over the
shared connect contracts (`connector_service` + the credential service + the
consent policy — the same runtime behind Settings). Goal vocabulary lives in
`ActivationIntent` (`services/api/tenancy/activation/intents.py`, stable snake_case tokens
shared with the tenant UI: `grow_revenue`, `run_advertising`, `know_customers`,
`engage_customers`, `understand_behavior`, `grow_community`,
`support_customers`, `streamline_work`). Each intent recommends an ordered set
of `ExperienceCategory` values; recommended integrations are derived from the
one catalog (`ALL_MANIFESTS`) — never a hand-synced provider list.

The planner (`services/api/tenancy/activation/planner.py`) reads the tenant's chosen
intents (persisted on the same `tenant_activations` record, orthogonal to the
SDK state machine) and derives, per recommended experience, each integration's
next connect step from the tenant's REAL connector row facts (enabled /
`secret_configured` / `sync_status`). Only a healthy sync yields `connected`;
a missing credential / disabled connector / never-synced integration each maps
to exactly one next action (`configure_credential` / `enable_connection` /
`first_sync`); a failed or degraded sync surfaces an honest attention state
with no fabricated forward step. Integration connect steps reuse
`connector_service.configure`/`sync`, so credentials go to the credential
service and enablement through the consent policy, with no second
implementation. Only self-service `ingestion`-product manifests offer an
activation connect action; advertising/payment-rail entries with their own
connect flows are surfaced honestly as non-actionable (`connectable: false`). Those managed by another flow (`connect_unavailable_reason:
managed_by_other_flow`) carry `connect_path`, the web route that connects them
(`/campaign-intelligence/sources` for ad platforms, `/payment-rails` for payment
rails); onboarding and the Activate page link there instead of dead-ending.

## Reuse seams (no reimplementation)

- **Keys** — reuses the registration key-mint primitives (`APIKeyRepository` +
  `api_key_validator.register_api_key`), persisting only hashed key ids. A key
  carries the plan billing applied to the tenant (`plan_tier`, from the tenant
  record) and the legacy tier it falls under (`tier`), never the plan selected in
  activation: selecting a plan is not a paid upgrade, and entitlements read the
  key's plan.
- **Test event** — calls `ingest_batch(...)` in-process, reusing the durable
  Bronze write, idempotency (`sha256(tenant_id:event_id:schema_version)`), and
  per-event `accepted|duplicate|rejected` semantics. A re-fired event is
  `duplicate` and does not double-count. The event carries the canonical SDK
  envelope (sequence, schema version, surface) so envelope enforcement accepts
  it. When the caller names no visitor, the dashboard's synthetic visitor gets a
  consent receipt marked `source: activation_test_event`; a caller-supplied
  visitor must already have one. The onboarding page sends a registered `track`
  event (`properties.event = "onboarding_test_event"`).
- **Billing state** — derived read-only from `stripe_repository.get_billing_account`;
  activation never writes billing.
- **First value** — read from the tenant's own durable Bronze stores, in order:
  `sdk_events` (rows with `source == "sdk"`: SDK and publishable site-key events,
  and the in-process test event), `provider_records` (connector syncs),
  `connector_events` (connector events) and `tenant_import` (committed imports).
  No row leaves an early record untouched, and parks a keyed record at
  `waiting_for_event` with `waiting_reason = no_events_received_yet`; a row moves
  it to `event_received` then `first_value_ready`. Evidence carries the real
  record id, batch/source tag, receipt time and `source: bronze_<store>` — never
  a hard-coded success.

## Tenant isolation

Every repository read filters on `tenant_id`; a tenant can neither read nor
advance another tenant's activation, and key ids never leak across tenants
(enforced by `tests/activation/test_activation_tenant_isolation.py`).

## Known limitations

- Flag-gated OFF by default; there is no end-to-end/integration proof under a
  live tenant yet — coverage is unit-level + route-surface (`tests/activation/`),
  including the WS-3 intent/plan/connect-action suites.
- The V2/canary ingestion path writes typed Bronze rather than `bronze_sdk_events`,
  so first-value may lag for canary tenants (documented, not worked around).
