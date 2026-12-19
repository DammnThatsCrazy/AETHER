---
title: Production Specification v1.1 — Workstream B Implementation Plan
slug: plans/production-spec-v1-1-workstream-b-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream B — Origin Attribution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans
> to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Ship the versioned agent name registry, per-field evidence states,
the five origin records with per-call receipts, `origins explain` /
`origins coverage`, and paged agent activity.

**Architecture:** Origin records are stored as correlation observations (the
existing store, key index and join rules), with the full record in a sibling
repository. A resolver walks explicit parent references and grades each field
from its own hop's evidence at read time. The registry is a generated platform
contract.

**Tech stack:** FastAPI and Pydantic v2 (`services/api`); the contract
generator (`scripts/generate_platform_contracts.py`); Node ESM plus zod (Access
Kit); React plus zod (`apps/aether-web`).

**Spec:** `docs/architecture/plans/PRODUCTION_SPEC_V1_1_WORKSTREAM_B_DESIGN.md`

**Branch:** `feat/spec-v1-1-workstream-b`. It is stacked on
`fix/spec-v1-1-workstream-a` (pull request #921), because both change
`protocol_identity.py`. Open the pull request against `development` once #921
merges, or rebase onto `development` first.

## Global Constraints

- Observation only (ADR-012). Origin data never gates a request.
- Python tests run from `services/api`:
  `python -m pytest -q -p no:cacheprovider -n0 <files>`.
- New Python tests go under `services/api/tests/agent_correlation/origin/`.
  The `agent-correlation-journeys` suite owns that path. Add an `__init__.py`.
- Time handling:
  - Use only the temporal kernel: `shared.temporal.instant`
    (`coerce_utc_lenient`, `ensure_aware_utc`) and `shared.common.common.utc_now`.
  - Never use `datetime.now()`, `utcnow`, or `.replace(tzinfo=`.
- Generated files are never hand-edited. Regenerate them with:
  - `python scripts/generate_platform_contracts.py`
  - `node scripts/generate-agent-catalog.mjs` (from `packages/access-kit`)
  - `make repo-doctor-fix`
- Origin routes mount only when `settings.agent_correlation.enabled` is set,
  next to the correlation router.
- Every origin read is tenant-scoped via `active_tenant_id(request)`. A value
  from another tenant is never returned.
- The field states are exactly `confirmed`, `reported`, `candidate`,
  `conflicting`, `unknown`, and `withheld`.
- The record kinds are exactly `initiation`, `run`, `model_invocation`,
  `application_entry`, and `effect`.
- Receipt token prefix and MAC domain:
  - prefix `aor1`
  - MAC domain `b"aether-origin-receipt:v1\x00"`
  - default time to live 300 s; maximum 900 s
- Child reference MAC domain: `b"aether-origin-child:v1\x00"`, prefix `och_`.
- Resolver hop bound: 64.
- Coverage limits: window at most 31 days (default 7); at most 5,000 entries
  resolved per call; `sampled: true` beyond that.
- Activity paging: `limit` default 100, maximum 500; batch size 500; at most
  5,000 rows scanned per request.

## Review Focus

1. **Out-of-order arrival.** An effect posted before its entry, or a child
   before its parent, shows a dangling-reference gap. When the parent arrives
   later, the next read links it. Covered by
   `test_out_of_order_parent_links_on_next_read` (Task 6).
2. **Same record ID re-posted with a different body.** This returns 409 and
   never overwrites. Covered by `test_record_id_conflict_is_409` (Task 5).
3. **Receipt minted for tenant A, presented by tenant B.** It is `reported`,
   never `confirmed`, and B never sees A's data. Covered by
   `test_receipt_from_other_tenant_not_confirmed` (Task 4).
4. **Registry label with punctuation and case variants.** For example,
   `Claude-Desktop/1.2 (mac)` resolves to the same entry as `claude desktop`,
   while `claudette` does not match. Covered by `test_token_matching_variants`
   (Task 2).
5. **Activity filters that match nothing in the first batch.** Paging still
   advances: it returns an empty page with a `next_cursor`, and never loops or
   repeats rows. Covered by `test_sparse_filter_still_advances` (Task 8).

---

### Task 1: Field states

**Files:**
- Create: `services/api/actions/origin/__init__.py`,
  `services/api/actions/origin/states.py`
- Test: `services/api/tests/agent_correlation/origin/test_states.py`

**Interfaces:**
- Produces:
  - `FIELD_STATES: tuple[str, ...]`
  - `Evidence`, a frozen dataclass with these fields:
    - `evidence_id: str`
    - `value: Any`
    - `reporter: str`
    - `validation_method: str`
    - `strength: Literal["confirmed", "reported", "candidate"]`
    - `scope: str`
    - `observed_at: datetime | None`
    - `valid_from: datetime | None = None`
    - `valid_to: datetime | None = None`
  - `OriginField`, a frozen dataclass with these fields:
    - `value`
    - `state`
    - `evidence_ids: tuple[str, ...]`
    - `reporter`
    - `validation_method`
    - `scope`
    - `observed_at`
    - `valid_from`
    - `valid_to`
    - `mapping_version: int | None`
    - `conflicting_values: tuple = ()`
    - a `to_dict()` method
  - `field_from_evidence(evidence: Sequence[Evidence], *, visible: bool = True, mapping_version: int | None = None, at: datetime | None = None) -> OriginField`
  - `weakest(states: Iterable[str]) -> str`. The order, weakest first, is:
    `withheld`, `conflicting`, `unknown`, `candidate`, `reported`,
    `confirmed`.

**Rules:**
- With no evidence (after dropping evidence outside its valid interval at
  `at`), the state is `unknown`.
- If `visible` is false, the state is `withheld`, and `value`,
  `evidence_ids` and `conflicting_values` are emptied.
- Two or more distinct non-null values give `conflicting`, carrying all
  values and all evidence IDs.
- Otherwise the state is the strongest `strength` among the agreeing
  evidence.

- [ ] **Step 1: Write the failing tests.** Name them:
  - `test_no_evidence_unknown`
  - `test_withheld_hides_value_and_ids`
  - `test_disagreement_is_conflicting`
  - `test_strongest_agreeing_strength_wins`
  - `test_expired_evidence_ignored`
  - `test_weakest_order`

  Each asserts the exact state; withheld also asserts that `to_dict()` has
  `value is None` and `evidence_ids == []`.
- [ ] **Step 2: Run the tests.** Expected: FAIL (ImportError).
- [ ] **Step 3: Implement `states.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "Origin: per-field evidence states"`

### Task 2: Agent name registry contract and resolver

**Files:**
- Create: `packages/shared/contracts/agent-name-registry.json`
- Modify: `scripts/generate_platform_contracts.py` (a new registry section
  plus a `REGISTRIES` entry)
- Generated: `services/api/shared/agents/generated_name_registry.py`,
  `packages/shared/agent-name-registry.ts`,
  `docs/_generated/agent-name-registry-table.md`
- Create: `services/api/shared/agents/__init__.py` (only if it is missing),
  `services/api/shared/agents/name_registry.py`
- Test: `services/api/tests/agent_correlation/origin/test_name_registry.py`

**Interfaces:**
- Produces:
  - `resolve_agent_name(*, client_name: str | None = None, user_agent: str | None = None, oauth_client_id: str | None = None, oauth_verified: bool = False, mapping_version: int | None = None) -> NameResolution`
  - `NameResolution` is a frozen dataclass with these fields:
    - `provider: OriginField`
    - `product: OriginField`
    - `surface: OriginField`
    - `relay: bool`
    - `reported_label: str | None`
    - `mapping_version: int`
    - `matched_entry_ids: tuple[str, ...]`
  - `CURRENT_MAPPING_VERSION: int`
- Consumes: `OriginField` and `field_from_evidence` (Task 1).

**JSON shape.** The file has `schemaVersion: "1.0.0"`, `contractVersion`,
`mappingVersion: 1`, `description`, and `entries[]`. Each entry has:
- `id`
- `match: {field, kind, value}`
- `provider`
- `product` (may be null)
- `surface` (may be null)
- `relay`
- `since`
- `retired` (may be null)

**Seed entries** come from the current `KNOWN_AGENT_CLIENTS`, split into
separate fields:

| Match | Provider | Product | Surface |
| --- | --- | --- | --- |
| `claude` (token) | anthropic | claude | null |
| `claude desktop` (token) | anthropic | claude | desktop |
| `claude code` (token) | anthropic | claude_code | cli |
| `anthropic` (token) | anthropic | null | null |
| `chatgpt` (token) | openai | chatgpt | null |
| `openai` (token) | openai | null | null |
| `codex` (token) | openai | codex | cli |
| `gemini` (token) | google | gemini | null |
| `copilot` (token) | microsoft | copilot | null |
| `cursor` (token) | anysphere | cursor | ide |
| `perplexity` (token) | perplexity | perplexity | null |

Relays have `relay: true` and every other field null:
- `openrouter` (token)
- `litellm` (token)

**Validation** in the generator:
- Ids are unique.
- `field` is one of `client_name`, `user_agent`, `oauth_client_id`.
- `kind` is `exact` or `token`.
- `since <= mappingVersion`.
- `retired` is either null or greater than `since`.
- A relay entry has a null product and a null surface.

- [ ] **Step 1: Write the failing tests**

```python
from shared.agents.name_registry import resolve_agent_name, CURRENT_MAPPING_VERSION

def test_unknown_name_is_unknown_with_label():
    r = resolve_agent_name(client_name="Zeta Agent 9")
    assert (r.provider.state, r.product.state, r.surface.state) == ("unknown",) * 3
    assert r.product.value is None and r.reported_label == "zeta agent 9"

def test_vendor_only_label_has_no_product():
    r = resolve_agent_name(client_name="anthropic-sdk")
    assert r.provider.value == "anthropic" and r.provider.state == "reported"
    assert r.product.state == "unknown" and r.product.value is None

def test_relay_label_has_no_product():
    r = resolve_agent_name(user_agent="OpenRouter/1.0")
    assert r.relay is True and r.product.state == "unknown"

def test_conflicting_signals_preserved():
    r = resolve_agent_name(client_name="Claude Desktop", user_agent="Cursor/0.4")
    assert r.product.state == "conflicting"
    assert {e for e in r.product.conflicting_values} == {"claude", "cursor"}

def test_self_reported_label_is_reported_not_confirmed():
    assert resolve_agent_name(client_name="Claude Desktop").product.state == "reported"

REG = {"mappingVersion": 2, "entries": [
    {"id": "oc", "match": {"field": "oauth_client_id", "kind": "exact", "value": "cid-123"},
     "provider": "anthropic", "product": "claude", "surface": "desktop", "relay": False, "since": 1, "retired": None},
    {"id": "old", "match": {"field": "client_name", "kind": "token", "value": "legacybot"},
     "provider": "acme", "product": "legacybot", "surface": None, "relay": False, "since": 1, "retired": 2},
]}

def test_verified_oauth_client_is_confirmed():
    r = resolve_agent_name(oauth_client_id="cid-123", oauth_verified=True, registry=REG)
    assert r.product.state == "confirmed" and r.product.validation_method == "server_authenticated_oauth_client"
    assert resolve_agent_name(oauth_client_id="cid-123", oauth_verified=False, registry=REG).product.state == "reported"

def test_token_matching_variants():
    assert resolve_agent_name(client_name="Claude-Desktop/1.2 (mac)").surface.value == "desktop"
    assert resolve_agent_name(client_name="claudette").provider.state == "unknown"

def test_mapping_version_stamped():
    assert resolve_agent_name(client_name="cursor").mapping_version == CURRENT_MAPPING_VERSION

def test_retired_entry_still_resolves_at_old_version():
    assert resolve_agent_name(client_name="legacybot", registry=REG).product.state == "unknown"
    old = resolve_agent_name(client_name="legacybot", registry=REG, mapping_version=1)
    assert old.product.value == "legacybot" and old.mapping_version == 1
```

`resolve_agent_name` accepts an optional keyword, `registry: dict | None`,
which takes a parsed registry. The last two tests use it with fixture
registries. The default is the generated table.

**Matching rule.** Normalize the input: lowercase it, then split it on
`[^a-z0-9]+`. A `token` entry matches when its normalized tokens appear as a
contiguous run. When two entries match the same signal, the longest token run
wins, so `claude desktop` beats `claude`.

**States.** The provider, product and surface states come from
`field_from_evidence`:
- A match on a client name or user agent is `reported`, with validation
  method `self_reported_label`.
- A match on an OAuth client ID where `oauth_verified` is true is
  `confirmed`, with validation method `server_authenticated_oauth_client`.
- Different non-null values for the same field across signals give
  `conflicting`.

- [ ] **Step 2: Run the tests and confirm they fail with ImportError.**
  - Run: `python -m pytest -q -p no:cacheprovider -n0 tests/agent_correlation/origin/test_name_registry.py`
  - Expected: FAIL (module not found).
- [ ] **Step 3: Add the JSON contract, then the generator section.** Copy the
  interaction-vocabulary pattern: `validate_*`, `gen_*_py`, `gen_*_ts`,
  `gen_*_md`, and `_summary_*`. Run
  `python scripts/generate_platform_contracts.py`.
- [ ] **Step 4: Implement `shared/agents/name_registry.py`** over the
  generated tuple.
- [ ] **Step 5: Run the tests.**
  - Run: the same file, plus `python scripts/generate_platform_contracts.py --check`
  - Expected: PASS, and "no drift".
- [ ] **Step 6: Commit.**
  `git commit -m "Origin: versioned agent name registry contract and resolver"`

### Task 3: `protocol_identity` delegates to the registry

**Files:**
- Modify: `services/api/journeys/traffic/protocol_identity.py`
- Modify: `services/api/tests/unit/test_agent_protocol_identity.py`

**Interfaces:**
- Consumes: `resolve_agent_name` (Task 2).
- Produces: the same `evaluate_agent_protocol` verdict dict, plus these
  keys:
  - `reported_label`
  - `surface`
  - `relay`
  - `mapping_version`
  - `identity_states`, which maps provider, product and surface to their
    states

  `provider`, `product` and `surface` hold the resolved values. They are
  `None` unless resolved: an unknown name no longer becomes a product.

**Changes:**
- Delete `KNOWN_AGENT_CLIENTS` and `_known`.
- MCP: pass `client_name`, plus `oauth_client_id` with
  `oauth_verified=verified`.
- A2A: pass the provider organization or name as `client_name`.
- Remove `KNOWN_AGENT_CLIENTS` from `__all__`.

- [ ] **Step 1: Update and add tests.**
  - Keep `test_vendor_label_never_implies_a_product`.
  - Add `test_unknown_declared_name_is_not_a_product`:
    `_declared("Zeta Agent")["product"] is None` and
    `["reported_label"] == "zeta agent"`.
  - Add `test_verdict_carries_mapping_version`.
  - Run: `python -m pytest -q -p no:cacheprovider -n0 tests/unit/test_agent_protocol_identity.py`
  - Expected: the new tests FAIL.
- [ ] **Step 2: Implement the delegation.** The classifier
  (`journeys/traffic/classifier.py:_classify_agent_protocol`) already falls
  back to `provider or product or protocol`, so it needs no change. Confirm
  with `tests/unit -k "classif and agent"`.
- [ ] **Step 3: Run the tests.**
  - Run: `test_agent_protocol_identity.py`, and
    `grep -rn KNOWN_AGENT_CLIENTS services packages docs --include=*.py --include=*.md`
  - Expected: PASS, and no Python hits. Update any doc mentions.
- [ ] **Step 4: Commit.**
  `git commit -m "Traffic: agent protocol identity resolves through the name registry"`

### Task 4: Per-call receipts

**Files:**
- Create: `services/api/actions/origin/receipts.py`
- Modify: `services/api/middleware/middleware.py` (`_record_access_interaction`)
- Test: `services/api/tests/agent_correlation/origin/test_receipts.py`

**Interfaces:**
- Consumes: `CorrelationKeyring` (`actions/agent_correlation/keys.py`),
  `configured_keyring()`, and
  `CorrelationKeyIndexRepository.index` / `.observations_for`.
- Produces:
  - `mint_receipt(keyring, *, tenant_id: str, audience: str, request_id: str, task_ref: str | None = None, ttl: timedelta = timedelta(seconds=300), now: datetime | None = None) -> IssuedReceipt`
    - `IssuedReceipt` has `token: str`, `receipt_id: str` (`orc_` plus 26
      ULID-like characters, or `secrets.token_urlsafe` trimmed), and
      `expires_at`.
  - `verify_receipt(keyring, token: str, *, tenant_id: str, audience: str, now=None) -> ReceiptCheck`
    - `ReceiptCheck` has `valid: bool`, `reason: str | None` (one of
      `signature`, `tenant`, `audience`, `expired`, `malformed`),
      `receipt_id`, `request_id`, and `task_ref`.
  - `async record_receipt_use(keys_repo, tenant_id: str, receipt_id: str, observation_id: str, request_id: str) -> bool`
    - It returns `False` when the receipt ID was already used by a different
      request (a replay).
  - `RECEIPT_HEADER = "X-Aether-Origin-Receipt"`

**Format.** A receipt is `aor1.<b64url(json payload)>.<b64url(mac)>`.
- The payload holds `kid`, `rid`, `aud`, `req`, `task`, `iat`, and `exp`.
- The MAC is HMAC-SHA256 over
  `_DOMAIN + sha256(tenant) + payload_b64`, using `keyring.secret(kid)`.
  This mirrors `shared/integration_contracts/correlation_token.py:_mac`.
- Reject any token over 1,024 characters.
- Compare with `hmac.compare_digest`.

**Middleware.** After the audit write in `_record_access_interaction`, mint a
receipt when all of these hold:
- the outcome is `allowed`;
- `configured_keyring()` is not None;
- the audience is `"aether-api"`;
- the task ref comes from the `x-aether-task-ref` header, if it matches
  `^ctk_[A-Za-z0-9_-]{16,64}$`.

The middleware then:
- adds the receipt to `references[RECEIPT_HEADER]`;
- puts `origin_receipt_id` in the audit metadata. Mint before the audit
  write so the receipt ID lands in the same row.

A mint failure logs a warning and never changes the response.

- [ ] **Step 1: Write the failing tests:**
  - `test_mint_verify_roundtrip`
  - `test_tampered_payload_rejected` (reason `signature`)
  - `test_receipt_from_other_tenant_not_confirmed` (reason `tenant`)
  - `test_wrong_audience_rejected`
  - `test_expired_rejected`
  - `test_rotated_key_still_verifies` (a keyring of two entries; mint with
    the old key first)
  - `test_replayed_receipt_detected` (`record_receipt_use` returns True,
    then True again for the same request, then False for another request)
  - `test_middleware_attaches_receipt_header`: use the FastAPI TestClient
    pattern from `tests/agent_correlation/test_mappers_and_routes.py`, with
    `AGENT_CORRELATION_TOKEN_KEYS` monkeypatched through
    `settings.agent_correlation`. Assert the header verifies for the
    tenant.
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement `receipts.py` and the middleware hook.**
- [ ] **Step 4: Run the tests, plus the existing middleware tests.**
  - Run: the test file, and
    `python -m pytest -q -p no:cacheprovider -n auto tests -k "access_interaction or access_kit_surface"`
  - Expected: PASS.
- [ ] **Step 5: Commit.**
  `git commit -m "Origin: audience-bound per-call receipts on Access Kit calls"`

### Task 5: Origin record contract, ingestion and account mappings

**Files:**
- Create: `services/api/shared/integration_contracts/origin.py`
- Create: `services/api/actions/origin/repository.py`
  (`OriginRecordRepository`, `OriginAccountMappingRepository`, both
  `BaseRepository`)
- Create: `services/api/actions/origin/ingest.py`
- Create: `services/api/actions/origin/routes.py`
- Modify: `services/api/main.py` (mount next to the correlation router)
- Test: `services/api/tests/agent_correlation/origin/test_ingest.py`

**Interfaces:**
- Consumes:
  - `CorrelationService` (`get_service()` in
    `actions/agent_correlation/routes.py`) and its `engine.ingest(obs, provider=..., kind=..., tenant_surface=None)`
  - `CorrelationObservation`, `SignedRequestRef`, `ObservedObjectRef`
  - `verify_receipt`, `record_receipt_use` (Task 4)
- Produces:
  - `ORIGIN_SCHEMA_VERSION = "1"`
  - Pydantic models (`extra="forbid"`, frozen): `OriginRecordIn`, a
    discriminated union on `kind` of `InitiationRecord`, `RunRecord`,
    `ModelInvocationRecord`, `ApplicationEntryRecord`, and `EffectRecord`.
    They carry the design §3 fields plus `record_id` (1–128 characters,
    `^[A-Za-z0-9_.:-]+$`), `occurred_at` (aware), `parent_refs` (at most
    16), and `task_token: str | None`.
  - `ParentRef(relation: Literal["initiated_by","child_of","invoked_in","entered_from","effect_of"], ref: str)`
  - `child_ref(keyring, tenant_id, root_task_ref, child_task) -> str`
    (`och_` + b64url(mac)[:22])
  - `async ingest_origin_record(tenant_id: str, record: OriginRecordIn, *, service, records_repo, keyring) -> dict`
    - It returns `{"record_id", "observation_id", "duplicate", "receipt": {"valid", "reason", "replayed"} | None, "links": [...]}`.
  - The stored origin document has:
    - `tenant_id`
    - `record_id`
    - `kind`
    - `observation_id = f"aor_{kind}_{record_id}"`
    - `record` (the model dump)
    - `body_digest` (the sha256 of canonical JSON)
    - `receipt_check`
    - `child_ref_valid: bool | None`
    - `occurred_at`
  - Routes (prefix `/v1/observability/agent/origins`):
    - `POST /records` (status 201; requires `write`)
    - `PUT /account-mappings/{mapping_ref}` (requires `admin`). Its body is
      `{principal_entity_id, issuer, external_subject}`.
    - `GET /account-mappings` (requires `admin`)

**Mapping to `CorrelationObservation`:**
- `provider_family = "aether_origin"`.
- `source_role` by kind:

  | Kind | Source role |
  | --- | --- |
  | initiation | `agent_runtime` |
  | run | `agent_runtime` |
  | model_invocation | `agent_runtime` |
  | application_entry | `tool_bridge` |
  | effect | `system_of_record` |

- `correlation_tokens = (task_token,)` when present.
- An application entry with a valid receipt gets
  `SignedRequestRef(request_id=f"receipt:{rid}", signature_verified=True)`.
  With an invalid receipt, it gets the same ref with
  `signature_verified=False`.
- An effect gets the same signed request when it carries `receipt_id`, and
  its object as `object_refs` when `resource_namespace` names a verified
  provider-account scope. Otherwise it is omitted.
- `actor_refs` gets `f"oauth_client:{authenticated_caller}"` for an entry.

**Rules:**
- **Idempotency.** The same `record_id` with the same `body_digest` returns
  `duplicate: true`. A different digest raises `OriginConflict`, which the
  route turns into a 409.
- **Replay.** `record_receipt_use` returning False stores
  `receipt_check.replayed = True`.
- **Run records.** When `child_task` and `root_task` are both present and
  the record carries `child_ref`, compute
  `child_ref_valid = hmac.compare_digest(child_ref(...), record.child_ref)`.
- **Human claims.** An initiation record's `claimed_user`, when present, is
  stored as is. Grading happens only in the resolver.
- **Delegation.** Ingestion goes through `service.engine.ingest`, so joins
  use the existing rules unchanged.

- [ ] **Step 1: Write the failing tests:**
  - `test_each_kind_round_trips_and_maps_role` (parametrized over the five
    kinds)
  - `test_record_id_conflict_is_409` (through the route)
  - `test_duplicate_same_body_is_idempotent`
  - `test_naive_occurred_at_rejected` (422)
  - `test_entry_with_valid_receipt_is_signed_request_verified`
  - `test_replayed_receipt_marked`
  - `test_sibling_children_get_distinct_refs`
    (`child_ref(.., "c1") != child_ref(.., "c2")`; a forged ref gives
    `child_ref_valid is False`)
  - `test_account_mapping_requires_admin` (403 for a read-only key)
  - `test_entry_and_effect_link_by_receipt` (the engine verdict is `linked`
    between the two observations)
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement the contract, repositories, ingestion, routes and
  mount.**
- [ ] **Step 4: Run the tests, plus the existing correlation suite.**
  - Run: the test file, and
    `python -m pytest -q -p no:cacheprovider -n auto tests/agent_correlation`
  - Expected: PASS.
- [ ] **Step 5: Commit.**
  `git commit -m "Origin: versioned origin records, receipts on entry, account mappings"`

### Task 6: Resolver and `origins explain`

**Files:**
- Create: `services/api/actions/origin/resolver.py`
- Modify: `services/api/actions/origin/routes.py`
- Test: `services/api/tests/agent_correlation/origin/test_resolver.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 4, and 5; `CorrelationVerdictRepository.for_observation`;
  and `resolve_agent_name` (Task 2).
- Produces:
  - `async resolve_chain(tenant_id: str, request_ref: str, *, caller_is_admin: bool, records_repo=None, mappings_repo=None, verdicts_repo=None, keys_repo=None) -> OriginChain`
  - `OriginChain.to_dict()` returns:
    - `request_ref`
    - `hops`: a list of `{kind, record_id, observation_id, fields: {name: OriginField.to_dict()}, parents: [...]}`
    - `effects`: a list of `{record_id, fields, join: {verdict_status, evidence_class}}`
    - `summary`: `{weakest_state, hop_kinds_present, hop_kinds_missing}`
    - `gaps`: a list of `{type: "missing_hop"|"dangling_ref"|"cycle"|"withheld"|"hop_limit", detail}`
  - Route: `GET /requests/{request_ref}/explain`, which requires `read`. It
    returns 404 when no entry matches the ref in this tenant, and never
    reveals whether the ref exists in another tenant.

**Lookup.** The `request_ref` can be:
- an entry `record_id`;
- a `request_id` found on an entry record (index it as key
  `("origin_request", request_id)` at ingest in Task 5, via `keys_repo.index`
  on the origin observation);
- a receipt ID.

**Fields per hop and what makes them `confirmed`:**

| Hop | Field | Confirmed when | Otherwise |
| --- | --- | --- | --- |
| initiation | `user` | `trigger_kind == "human"` and `account_mapping_ref` resolves to a mapping in this tenant whose `issuer` equals the record's `issuer` (validation method `permitted_account_mapping`) | A `claimed_user` without a mapping is `reported` for admins and `withheld` for non-admins. No claim at all is `unknown`. |
| initiation | `producer` / `surface` / `application_id` | never | `reported`; `surface` uses `resolve_agent_name(client_name=producer)` for provider, product and surface |
| run | `child_task` | `child_ref_valid` | `reported` |
| run | `agent`, `role` | never | `reported` |
| model_invocation | `served_model` | never | `reported`. A child run without its own invocation record has `model` `unknown`; never fall back to a parent's invocation. |
| application_entry | `authenticated_caller` | the receipt is valid and not replayed | A replayed receipt is `conflicting`. An invalid receipt is `reported`. |
| application_entry | `status` | never | `reported`. Each attempt is its own hop. |
| effect | `result` | `independent_source` and joined by an engine verdict of `linked` | A `candidate` verdict is `candidate`; otherwise `reported`. |

**Walk:**
- Breadth-first over `parent_refs` upward and over child records downward.
  Children are found through the key index `("origin_parent", ref)`, written
  at ingest.
- Stop at 64 hops.
- On a cycle, emit a gap.
- A ref whose record is missing in this tenant becomes `dangling_ref`.
- A parent ref that exists only in another tenant is indistinguishable from
  a missing one, so it is reported as `dangling_ref`. Nothing about the
  other tenant leaks. The design's `withheld` hop applies only when a
  same-tenant hop is admin-only.

**Summary.** `summary.weakest_state` is `weakest()` over the identity field
of each hop: `user`, `child_task`, `served_model`, `authenticated_caller` and
`result`. Fields are never promoted across hops.

- [ ] **Step 1: Write the failing tests:**
  - `test_name_without_mapping_never_binds_user`
  - `test_mapping_with_matching_issuer_confirms_user`
  - `test_claimed_user_withheld_for_non_admin`
  - `test_child_model_never_inherits_parent`
  - `test_one_confirmed_hop_does_not_promote_chain`
  - `test_cross_tenant_parent_ref_is_withheld`. It asserts the gap is
    `dangling_ref` and no foreign value appears anywhere in `to_dict()`.
    Keep the name from the design.
  - `test_out_of_order_parent_links_on_next_read`
  - `test_cycle_reported_as_gap`
  - `test_ip_and_timing_alone_give_candidate_at_most`. An effect sharing
    only an `infrastructure_refs` value and time with the entry gives
    `result.state in {"candidate", "reported"}` and never `confirmed`.
  - `test_retries_are_separate_hops`
  - `test_explain_route_404_for_other_tenant_ref`
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement the resolver and the route.** Add the two index
  keys to Task 5's ingest, with a test in `test_ingest.py`.
- [ ] **Step 4: Run the tests.** Run: the origin test directory. Expected:
  PASS.
- [ ] **Step 5: Commit.**
  `git commit -m "Origin: chain resolver and origins explain"`

### Task 7: `origins coverage`

**Files:**
- Create: `services/api/actions/origin/coverage.py`
- Modify: `services/api/actions/origin/routes.py`
- Test: `services/api/tests/agent_correlation/origin/test_coverage.py`

**Interfaces:**
- Consumes: `resolve_chain` (Task 6) and `find_page_desc` (Task 8). The
  repository method is built here if Task 8 has not landed: build it in
  this task, and Task 8 reuses it.
- Produces:
  - `async origin_coverage(tenant_id: str, *, start: datetime, end: datetime, caller_is_admin: bool, records_repo=None) -> dict`
  - The result's keys:
    - `window`
    - `entries_considered`
    - `sampled`
    - `by_hop`, which maps each kind to a map of states to counts
    - `no_initiation`
    - `user_unknown`
    - `child_model_unknown`
    - `receipts_replayed`
    - `unknown_labels`: the top 20 of `{label, count}`
  - Route: `GET /coverage?from=&to=`, which requires `read`. The window is
    at most 31 days and defaults to 7; otherwise it returns 422.

- [ ] **Step 1: Write the failing tests:**
  - `test_coverage_counts_states_per_hop`
  - `test_coverage_window_over_31_days_is_422`
  - `test_coverage_samples_beyond_cap` (monkeypatch the cap to 3)
  - `test_unknown_labels_listed`
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "Origin: origins coverage"`

### Task 8: Keyset paging and the paged activity projection

**Files:**
- Modify: `services/api/repositories/repos.py`, adding
  `BaseRepository.find_page_desc`
- Modify: `services/api/actions/agent_interface/service.py`
- Modify: `services/api/actions/agent_interface/routes.py`
- Modify: `apps/aether-web/src/features/agent-access/use-agent-access.ts`
- Modify: `apps/aether-web/src/pages/agent-access/agent-tools-section.tsx`
- Modify: `apps/aether-web/src/test/component/agent-tools-section.test.tsx`
- Test: `services/api/tests/agent_correlation/origin/test_activity_paging.py`
  and `services/api/tests/unit/test_find_page_desc.py`. The latter needs a
  suite owner: add its path to the suite that owns `repositories/repos.py`
  tests, found with `grep -n "repos" config/test_suites.yaml`.

**Interfaces:**
- Produces:
  - `async BaseRepository.find_page_desc(filters: dict, *, before: tuple[str, str] | None, limit: int) -> list[dict]`
    - It orders by `(created_at, id)` descending, strictly below `before`.
    - Supported only in JSONB mode. In SQL it uses
      `(data->>'created_at', id) < ($n, $n+1)`; `insert` always writes ISO
      UTC, so text order is time order. In memory it uses the same tuple
      comparison on the stored dict.
    - Explicit-column repositories raise `NotImplementedError`.
  - `encode_cursor(created_at: str, row_id: str) -> str` and
    `decode_cursor(cursor: str) -> tuple[str, str]` (b64url JSON) in
    `actions/agent_interface/service.py`. A bad cursor raises
    `ValueError`, which the route turns into a 422.
  - `agent_activity(tenant_id, *, filters, since, limit=100, cursor=None, repo=None)` returns the existing summary keys plus:
    - `next_cursor`
    - `summary_scope: "page"`
    - `truncated = next_cursor is not None`
    - `scanned`, the number of rows read this request
    - Each `recent` row gains `identity: {provider, product, surface}` as
      `OriginField` dicts from `resolve_agent_name(user_agent=client_reported)`,
      plus `mapping_version`.
  - Route: `limit` takes `ge=1, le=500`, default 100; `cursor` takes
    `max_length=512`. It still requires `admin`.

**Paging.** Read batches of 500 with `find_page_desc` and apply the filters,
until `limit` rows have matched or 5,000 rows have been scanned. Set
`next_cursor` to the position of the last scanned row when the batch was
full, or when the scan cap was hit. Otherwise it is None.

- [ ] **Step 1: Write the failing tests:**
  - `test_find_page_desc_orders_and_excludes_cursor_row` (an equal
    `created_at` with different IDs never skips or repeats)
  - `test_activity_pages_through_all_rows` (insert 1,203 rows; follow
    `next_cursor` until None; collect exactly 1,203 distinct audit IDs)
  - `test_sparse_filter_still_advances`
  - `test_bad_cursor_is_422`
  - `test_activity_still_admin_only`
  - `test_recent_rows_carry_registry_identity`
  - Web: in `agent-tools-section.test.tsx`, add
    `"shows Load more when next_cursor present"` and
    `"page totals labelled as this page"`.
- [ ] **Step 2: Run the tests.**
  - Run: the Python files, and
    `cd apps/aether-web && npx vitest run src/test/component/agent-tools-section.test.tsx`
  - Expected: FAIL.
- [ ] **Step 3: Implement the repository method, service, route and web
  change.**
  - The zod schema adds `next_cursor: z.string().nullish()` and
    `summary_scope: z.string().nullish()`.
  - The note text becomes `"… on this page"`.
  - The "Load more" button refetches with `cursor` and appends the clients
    and `recent` rows.
- [ ] **Step 4: Run the tests.** Expected: PASS. Also run
  `cd apps/aether-web && npx tsc --noEmit -p .` and expect no new errors
  compared with the baseline.
- [ ] **Step 5: Commit.**
  `git commit -m "Agent interface: keyset-paged activity with registry identity"`

### Task 9: Access Kit `origins explain` and `origins coverage`

**Files:**
- Modify: `packages/access-kit/src/agent-attribution.mjs`, adding the
  inputs and calls
- Modify: `packages/access-kit/src/agent-attribution-tools.mjs`, adding two
  `TOOLS` entries
- Modify: `packages/access-kit/src/access-operations.mjs`, adding two
  operations
- Modify: `packages/access-kit/bin/aether.js`. Add the `origins` area, the
  help lines, and an `area === 'origins'` clause in `needsTenantRead`.
- Regenerate: `node scripts/generate-agent-catalog.mjs`, which updates
  `packages/shared/agent-catalog.ts` and the contracts catalog
- Test: `packages/access-kit/test/agent-attribution.test.mjs`,
  `test/cli.test.mjs`

**Interfaces:**
- Produces:
  - `originExplainInput = z.object({ request_ref: id(256) }).strict()`
  - `originCoverageInput = z.object({ from: z.string().datetime({offset:true}).optional(), to: ...optional() }).strict()`
  - `getOriginExplain` calls
    `GET /v1/observability/agent/origins/requests/{ref}/explain`.
  - `getOriginCoverage` calls `GET /v1/observability/agent/origins/coverage`
    with `{from, to}`.
  - Neither uses `BARE`: the origin routes return the
    `APIResponse(data=...)` envelope, following the agent-interface
    pattern. Use that envelope in Task 5–7 routes as well.
  - Operation `origins.explain`: CLI `aether origins explain`, MCP
    `origin_explain`, owner `agent_correlation`.
  - Operation `origins.coverage`: CLI `aether origins coverage`, MCP
    `origin_coverage`.
  - Neither sets `required_server_permission`, so both are offered to
    delegated OAuth.

- [ ] **Step 1: Write the failing tests:**
  - `origin_explain calls the explain route with the encoded ref`
  - `origin_coverage passes from/to`
  - `cli: aether origins explain REQ --json returns operation_id origins.explain`
  - `cli: aether origins coverage rejects unknown flags`
  - `delegated OAuth is offered origin_explain`
  - Run: `cd packages/access-kit && npm test`
  - Expected: the new tests FAIL.
- [ ] **Step 2: Implement, then regenerate the catalog.**
- [ ] **Step 3: Run the tests.** Run: `npm test`. Expected: all pass,
  including the catalog drift test.
- [ ] **Step 4: Commit.**
  `git commit -m "Access Kit: origins explain and origins coverage (CLI + MCP)"`

### Task 10: Docs, regeneration and verification

**Files:**
- Create: `docs/architecture/ORIGIN-ATTRIBUTION.md`. Give it frontmatter
  with `source_files` listing these files:
  - `services/api/actions/origin/*.py`
  - `services/api/shared/integration_contracts/origin.py`
  - `services/api/shared/agents/name_registry.py`
  - `packages/shared/contracts/agent-name-registry.json`

  Copy the frontmatter keys from `docs/architecture/AGENT-DETECTION-RELIABILITY.md`.
- Modify: `docs/architecture/AGENT-DETECTION-RELIABILITY.md` (registry
  replaces substrings; the unknown-name product rule), the agent-interface
  API doc (find it with `grep -rln "agent-interface/activity" docs`), and
  the Access Kit tool reference docs that list the attribution tools.
- Run: `make docs-generate-changed DOCS_CHANGED="<each reviewed doc>"`,
  then `make repo-doctor-fix`.

- [ ] **Step 1: Write and update the docs.** Then run
  `python scripts/docs_drift.py --strict`. Expected: no stale docs after the
  hash refresh.
- [ ] **Step 2: Run `make repo-doctor`.** Expected: PASS.
- [ ] **Step 3: Run
  `make verification-disposition BASE=origin/development EXECUTE=1`.**
  Expected: all lanes pass except those with a known environmental cause
  (no Docker socket for `integration`). Record each such lane.
- [ ] **Step 4: Commit the docs and regenerated files.**
  `git commit -m "Docs: origin attribution, registry and paged activity"`

## Final checks (after Task 10)

- `python scripts/generate_platform_contracts.py --check`: no drift.
- `cd packages/access-kit && npm test`: pass.
- `python -m pytest -q -p no:cacheprovider -n auto tests/agent_correlation tests/unit/test_agent_protocol_identity.py`
  (from `services/api`): pass.
- `grep -rn "KNOWN_AGENT_CLIENTS\|SCAN_LIMIT" services/api --include=*.py`:
  no hits.
