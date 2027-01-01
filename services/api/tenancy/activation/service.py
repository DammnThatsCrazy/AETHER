"""Self-serve activation service.

Orchestrates the tenant-driven activation flow by *reusing* existing
primitives — it does not reimplement them:

* API-key minting reuses the exact registration sequence
  (:class:`repositories.repos.APIKeyRepository` insert of a hashed key +
  ``registry.api_key_validator.register_api_key``).
* The test event is sent IN-PROCESS through the canonical
  :func:`ingestion.ingestion.batch.ingest_batch`, so Bronze durability, the
  ``sha256(tenant_id:event_id:schema_version)`` idempotency claim, and the
  accepted/duplicate/rejected disposition are all the real ingestion path.
* First value is proved by reading the durable Bronze ``sdk_events`` rows —
  never a hard-coded success.
* Billing state is DERIVED read-only from the Stripe billing account; this
  service performs no billing writes.

State transitions go through :meth:`ActivationService.advance`, which enforces
an explicit ``ALLOWED_FROM`` map and raises :class:`ConflictError` on any
illegal transition. The ``manual_pending`` / ``blocked`` / ``externally_blocked``
states are set only when a precondition genuinely cannot be met — never faked
into a forward state.
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any, Optional

from fastapi import Request

from shared.common.common import ConflictError, utc_now
from shared.billing import stripe_repository
from shared.logger.logger import get_logger, metrics
from repositories.lake import BronzeRepository
from repositories.repos import APIKeyRepository
from dependencies.providers import get_producer, get_registry
from ingestion.ingestion.batch import BaseEvent, BatchRequest, ingest_batch

from .models import ActivationRecord, ActivationState, TestEventRequest
from .repository import ActivationRepository

# Purposes the dashboard test visitor's receipt covers (core web events).
_TEST_CONSENT_PURPOSES = ("analytics",)

logger = get_logger("aether.service.activation")

S = ActivationState

# Stripe subscription statuses that mean billing is genuinely active. Everything
# else (incomplete, past_due, canceled, unpaid, paused, None) is treated as
# pending — the state is derived, never asserted.
_ACTIVE_SUBSCRIPTION_STATUSES: frozenset[str] = frozenset({"active", "trialing", "canceling"})

# Key-minting posture reused verbatim from services/api/tenancy/registration/routes.py.
_KEY_PERMISSIONS: list[str] = ["read", "write", "ingest", "analytics"]

# States the service may set from anywhere to record an honest inability to
# proceed. They are never a substitute for a forward state.
_HONEST_HALT_STATES: frozenset[ActivationState] = frozenset(
    {S.manual_pending, S.blocked, S.externally_blocked}
)

_ALL_STATES: frozenset[ActivationState] = frozenset(ActivationState)

# States from which durable first-event evidence may move a record forward:
# every pre-completion state of the flow (not the honest-halt states, and not
# not_started, which _load_or_create always advances past).
_FIRST_EVIDENCE_FROM: frozenset[ActivationState] = frozenset(
    {
        S.account_verified,
        S.plan_selected,
        S.billing_pending,
        S.billing_active,
        S.sdk_selected,
        S.keys_created,
        S.waiting_for_event,
    }
)

# Durable Bronze stores written by the tenant's own ingestion paths, read in
# order. ``sdk_events`` keeps its ``source == "sdk"`` filter (SDK and
# publishable site-key events); the others hold only tenant ingestion.
_FIRST_VALUE_STORES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("sdk_events", {"source": "sdk"}),
    ("provider_records", {}),
    ("connector_events", {}),
    ("tenant_import", {}),
)


# Test events sent from the dashboard (POST /v1/activation/test-event) prove the
# ingestion path but not an install: they are authorized by the operator's own
# session, not by a key an SDK was configured with. Their ids are remembered so
# the first event an installed SDK actually sends can be told apart from them.
_TEST_EVENT_IDS_KEPT = 20
# Stamped by the server on every dashboard test event, so a test row is told
# apart by its own payload. The id list above covers rows written before the
# marker existed; the marker keeps a test row from ever counting once its id
# has aged out of that list.
ACTIVATION_TEST_MARKER = "aether_activation_test"
_FIRST_SDK_EVENT_SCAN = 50


class ActivationService:
    """Drives the self-serve activation lifecycle for a tenant."""

    # target_state -> set of states it may legally be entered from. A
    # self-transition (current == target) is always permitted for idempotent
    # re-calls; the honest-halt states may be entered from anywhere.
    ALLOWED_FROM: dict[ActivationState, frozenset[ActivationState]] = {
        S.account_verified: frozenset({S.not_started}),
        S.plan_selected: frozenset(
            {S.not_started, S.account_verified, S.billing_pending, S.billing_active}
        ),
        S.billing_pending: frozenset({S.plan_selected, S.billing_active}),
        S.billing_active: frozenset({S.plan_selected, S.billing_pending}),
        S.sdk_selected: frozenset(
            {S.plan_selected, S.billing_pending, S.billing_active}
        ),
        S.keys_created: frozenset({S.sdk_selected, S.waiting_for_event}),
        S.waiting_for_event: frozenset({S.keys_created, S.event_received}),
        # First value can be proved from any tenant ingestion path (SDK keys,
        # publishable site keys, connector syncs, imports), so a real event may
        # arrive before -- or without -- the SDK key step. Every connector and
        # SDK is optional; only durable evidence moves this state.
        S.event_received: _FIRST_EVIDENCE_FROM,
        S.first_value_ready: frozenset({S.event_received, S.waiting_for_event}),
        S.complete: frozenset({S.first_value_ready}),
        S.manual_pending: _ALL_STATES,
        S.blocked: _ALL_STATES,
        S.externally_blocked: _ALL_STATES,
    }

    def __init__(self) -> None:
        self.repo = ActivationRepository()

    # ── State machine ────────────────────────────────────────────────────────

    def advance(
        self,
        record: dict[str, Any],
        target: ActivationState,
        reason: Optional[str] = None,
    ) -> dict[str, Any]:
        """Move ``record`` to ``target`` or raise :class:`ConflictError`.

        A no-op self-transition still stamps ``updated_at`` but records no new
        history entry.
        """
        current = ActivationState(record.get("state", S.not_started.value))
        if current != target:
            allowed = self.ALLOWED_FROM.get(target, frozenset())
            if current not in allowed:
                raise ConflictError(
                    f"Illegal activation transition: {current.value} -> {target.value}"
                )
            record.setdefault("history", []).append({
                "from": current.value,
                "to": target.value,
                "at": utc_now().isoformat(),
                "reason": reason,
            })
            record["state"] = target.value
            metrics.increment(
                "activation_transition_total",
                labels={"to": target.value},
            )
        record["updated_at"] = utc_now().isoformat()
        return record

    # ── Record lifecycle ─────────────────────────────────────────────────────

    def _new_record(self, tenant_id: str) -> dict[str, Any]:
        now = utc_now().isoformat()
        return ActivationRecord(
            activation_id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            state=S.not_started,
            created_at=now,
            updated_at=now,
        ).model_dump()

    async def _load_or_create(self, tenant_id: str) -> dict[str, Any]:
        record = await self.repo.get_for_tenant(tenant_id)
        if record is not None:
            return record
        record = self._new_record(tenant_id)
        # The caller is an authenticated tenant, so the account is verified.
        self.advance(record, S.account_verified, reason="tenant_authenticated")
        return await self.repo.save_or_update(record)

    async def _status_view(self, record: dict[str, Any]) -> dict[str, Any]:
        billing = await self.derive_billing_state(record["tenant_id"])
        return {
            "state": record["state"],
            "selected_plan_tier": record.get("selected_plan_tier"),
            "sdk_selection": record.get("sdk_selection", []),
            "created_key_ids": record.get("created_key_ids", []),
            "billing_state": billing.value,
            "first_value_evidence": record.get("first_value_evidence", {}),
            # The first event an installed SDK sent, as opposed to a dashboard
            # test event. None until one arrives. Additive.
            "first_sdk_event": record.get("first_sdk_event"),
            "waiting_reason": record.get("waiting_reason"),
            # WS-3 (intent-driven activation): the tenant's selected ActivationIntent
            # tokens (durable; drives the recommended connect plan). Additive.
            "intents": list(record.get("intents", [])),
            "intents_updated_at": record.get("intents_updated_at"),
            "history": record.get("history", []),
        }

    # ── Billing (read-only derivation) ───────────────────────────────────────

    async def derive_billing_state(self, tenant_id: str) -> ActivationState:
        """Map the Stripe subscription status to a billing activation state.

        READ-ONLY: reads the billing account row and derives the state. It never
        writes billing data — a Stripe subscription is created through the
        billing service, not here.
        """
        account = await stripe_repository.get_billing_account(tenant_id)
        status = (account or {}).get("subscription_status")
        if status in _ACTIVE_SUBSCRIPTION_STATUSES:
            return S.billing_active
        return S.billing_pending

    # ── Public flow methods ──────────────────────────────────────────────────

    async def get_status(self, tenant_id: str) -> dict[str, Any]:
        record = await self._load_or_create(tenant_id)
        # Status is what onboarding polls while it waits for an install, so it
        # looks for the first SDK event until one is recorded (then never again).
        if not record.get("first_sdk_event"):
            await self._reconcile_first_sdk_event(record)
            evidence = record.get("first_sdk_event")
            if evidence:
                # Persist only the evidence: the snapshot above predates the
                # awaited Bronze read, and writing it back whole could undo a
                # transition another request made in the meantime.
                stored = await self.repo.record_first_sdk_event(
                    record["activation_id"], tenant_id, evidence
                )
                if stored is not None:
                    record = stored
        return await self._status_view(record)

    async def select_plan(self, tenant_id: str, plan_tier: str) -> dict[str, Any]:
        record = await self._load_or_create(tenant_id)
        self.advance(record, S.plan_selected, reason=f"plan_tier={plan_tier}")
        record["selected_plan_tier"] = plan_tier
        billing = await self.derive_billing_state(tenant_id)
        self.advance(record, billing, reason="billing_state_derived")
        record = await self.repo.save_or_update(record)
        return await self._status_view(record)

    async def select_sdks(self, tenant_id: str, platforms: list[str]) -> dict[str, Any]:
        record = await self._load_or_create(tenant_id)
        self.advance(record, S.sdk_selected, reason=f"platforms={list(platforms)}")
        record["sdk_selection"] = list(platforms)
        record = await self.repo.save_or_update(record)
        return await self._status_view(record)

    async def create_sdk_keys(
        self, tenant_id: str, count: int, label: str
    ) -> dict[str, Any]:
        record = await self._load_or_create(tenant_id)
        self.advance(record, S.keys_created, reason=f"count={count}")
        # Keys carry the plan billing has applied to the tenant, never the
        # plan the tenant selected here: entitlements read the key's plan, and
        # a selection is not a paid upgrade.
        tier = await self._billed_plan_tier(tenant_id)
        keys = await self.provision_sdk_keys(tenant_id, count, label, tier=tier)
        record["created_key_ids"] = list(record.get("created_key_ids", [])) + [
            k["id"] for k in keys
        ]
        # Keys exist; the tenant now needs to send a first event.
        self.advance(record, S.waiting_for_event, reason="keys_provisioned")
        record["waiting_reason"] = "no_events_received_yet"
        record = await self.repo.save_or_update(record)
        return {"keys": keys, "state": record["state"]}

    async def _billed_plan_tier(self, tenant_id: str) -> str:
        """The tenant's applied plan (set by billing or an operator); ``alpha`` if none."""
        from repositories.repos import AdminRepository
        from shared.auth.auth import PlanTier

        record = await AdminRepository().find_by_id(tenant_id) or {}
        try:
            return PlanTier(str(record.get("plan_tier") or "alpha")).value
        except ValueError:
            return PlanTier.ALPHA.value

    async def provision_sdk_keys(
        self, tenant_id: str, count: int, label: str, tier: str = "alpha"
    ) -> list[dict[str, str]]:
        """Mint ``count`` API keys, reusing the registration key-mint sequence.

        Raw keys are returned exactly ONCE; only the hashed key id (``hashed[:12]``)
        is persisted here for the caller to record. The hashed key itself lives
        in the ``api_keys`` store, identical to public registration.
        """
        count = max(1, min(int(count), 5))
        registry = get_registry()
        key_repo = APIKeyRepository()
        minted: list[dict[str, str]] = []
        key_label = label or "onboarding key"
        # ``tier`` holds the selected plan (alpha..omega). Key records carry the
        # plan in ``plan_tier`` and the legacy tier it falls under in ``tier``.
        from shared.auth.auth import PlanTier, plan_to_legacy_tier

        plan = PlanTier(tier)
        legacy_tier = plan_to_legacy_tier(plan).value
        for _ in range(count):
            raw_key = f"ak_{uuid.uuid4().hex[:24]}"
            hashed = hashlib.sha256(raw_key.encode()).hexdigest()
            key_id = hashed[:12]
            await key_repo.insert(key_id, {
                "tenant_id": tenant_id,
                "name": key_label,
                "tier": legacy_tier,
                "plan_tier": plan.value,
                "permissions": list(_KEY_PERMISSIONS),
                "key_hash": hashed,
                "last_used_at": None,
            })
            try:
                await registry.api_key_validator.register_api_key(
                    api_key=raw_key,
                    tenant_id=tenant_id,
                    role="editor",
                    tier=legacy_tier,
                    plan_tier=plan.value,
                    permissions=list(_KEY_PERMISSIONS),
                )
            except Exception as exc:
                logger.warning(
                    f"Auth cache registration failed: tenant={tenant_id} error={exc}"
                )
            minted.append({"id": key_id, "key": raw_key, "label": key_label})
        metrics.increment(
            "activation_sdk_keys_created_total",
            value=len(minted),
            labels={"tenant_id": tenant_id},
        )
        return minted

    async def run_test_event(
        self, request: Request, tenant_id: str, body: TestEventRequest
    ) -> dict[str, Any]:
        """Send a single event IN-PROCESS through the canonical ingestion path.

        Builds a real :class:`BatchRequest` and awaits
        :func:`ingestion.ingestion.batch.ingest_batch` with the same request (so
        ``request.state.tenant`` authorizes it) — not an HTTP round-trip. The
        Bronze write, idempotency claim, and per-event disposition are the real
        ingestion behavior.
        """
        now = utc_now().isoformat()
        anonymous_id = body.anonymous_id
        if not anonymous_id:
            # The dashboard's own synthetic visitor: no person stands behind
            # it, so the tenant's test records its consent receipt, marked as
            # an activation test. A caller-supplied visitor must already have a
            # receipt; none is ever fabricated for it.
            anonymous_id = f"activation-test-{uuid.uuid4().hex[:16]}"
            await self._record_test_consent(tenant_id, anonymous_id)
        event = BaseEvent(
            id=str(uuid.uuid4()),
            type=body.event_type,
            timestamp=now,
            sessionId=body.session_id or str(uuid.uuid4()),
            anonymousId=anonymous_id,
            properties={**(body.properties or {}), ACTIVATION_TEST_MARKER: True},
            # The canonical envelope an SDK stamps; with envelope enforcement on
            # (staging) an event without it is rejected (envelope_missing).
            context={
                "schemaVersion": "1.0.0",
                "surface": "web",
                "sequence": {"event": 0},
                "library": {"name": "aether-activation-test", "version": "1"},
            },
        )
        batch_request = BatchRequest(batch=[event], sentAt=now)
        response = await ingest_batch(request, batch_request, get_producer())

        results: list[dict[str, Any]] = []
        for ev in response.get("events", []):
            result: dict[str, Any] = {"status": ev.get("status")}
            if ev.get("reason"):
                result["reason"] = ev["reason"]
            results.append(result)

        record = await self._load_or_create(tenant_id)
        # Remember the id before reconciling, so this event is never reported
        # as the installed SDK's first event.
        record["activation_test_event_ids"] = (
            list(record.get("activation_test_event_ids") or []) + [event.id]
        )[-_TEST_EVENT_IDS_KEPT:]
        record = await self._reconcile_first_value(record)
        record = await self.repo.save_or_update(record)
        return {"results": results, "state": record["state"]}

    async def _record_test_consent(self, tenant_id: str, anonymous_id: str) -> None:
        from governance.consent.authority import record_consent_receipt_envelope
        from governance.consent.routes import ConsentRecord, _normalize_receipt

        receipt = _normalize_receipt(
            ConsentRecord(
                anonymous_id=anonymous_id,
                purposes=list(_TEST_CONSENT_PURPOSES),
                granted=True,
                source="activation_test_event",
                mode="opt_in",
                idempotency_key=f"activation-test:{anonymous_id}",
            ),
            tenant_id=tenant_id,
            effective_mode="opt_in",
        )
        await record_consent_receipt_envelope(receipt)

    async def evaluate_first_value(self, tenant_id: str) -> dict[str, Any]:
        record = await self._load_or_create(tenant_id)
        record = await self._reconcile_first_value(record)
        record = await self.repo.save_or_update(record)
        ready = record["state"] == S.first_value_ready.value
        return {
            "state": record["state"],
            "ready": ready,
            "evidence": record.get("first_value_evidence", {}),
        }

    async def complete(self, tenant_id: str) -> dict[str, Any]:
        record = await self._load_or_create(tenant_id)
        if record["state"] == S.complete.value:
            return await self._status_view(record)
        # Re-prove first value from durable evidence before allowing completion.
        record = await self._reconcile_first_value(record)
        if record["state"] != S.first_value_ready.value:
            raise ConflictError(
                "Activation cannot complete before first_value_ready "
                f"(current state: {record['state']})"
            )
        self.advance(record, S.complete, reason="tenant_completed")
        record = await self.repo.save_or_update(record)
        return await self._status_view(record)

    # ── First-value evidence (durable Bronze read) ───────────────────────────

    async def _reconcile_first_sdk_event(self, record: dict[str, Any]) -> None:
        """Record the first event an installed SDK sent, once.

        First value (below) accepts any durable row, including a dashboard test
        event, because that proves the pipeline. It does not prove an install:
        the test event is authorized by the operator's session, not by a key an
        SDK was configured with. This scans recent Bronze ``sdk_events`` rows
        and skips the remembered test-event ids, so "an SDK is sending" is only
        reported once something other than the dashboard sent an event.
        """
        if record.get("first_sdk_event"):
            return
        excluded = set(record.get("activation_test_event_ids") or [])
        rows = await BronzeRepository("sdk_events").find_many(
            filters={"tenant_id": record["tenant_id"], "source": "sdk"},
            limit=_FIRST_SDK_EVENT_SCAN,
            sort_by="created_at",
            sort_order="desc",
        )
        for row in rows:
            payload = row.get("payload") or {}
            event_id = row.get("provider_record_id") or payload.get("event_id")
            if not event_id or event_id in excluded:
                continue
            if (payload.get("properties") or {}).get(ACTIVATION_TEST_MARKER) is True:
                continue
            source_tag = row.get("source_tag") or ""
            record["first_sdk_event"] = {
                "event_id": event_id,
                "event_type": payload.get("event_type") or payload.get("type"),
                "batch_id": source_tag.split("batch:")[-1] if "batch:" in source_tag else payload.get("batch_id"),
                "received_at": row.get("ingested_at") or payload.get("received_at"),
                "bronze_id": row.get("id"),
            }
            return

    async def _reconcile_first_value(self, record: dict[str, Any]) -> dict[str, Any]:
        """Derive first-value state from durable Bronze rows.

        Evidence is a durable row in any store the tenant's own ingestion paths
        write (``_FIRST_VALUE_STORES``): SDK and publishable site-key events,
        connector syncs, or committed imports. Every connector and SDK is
        optional, so none of them is privileged.

        No rows  -> waiting_for_event once keys exist (nothing has arrived yet);
                    earlier records are left as they are.
        >=1 row  -> event_received then first_value_ready, with REAL
                    event_id / batch_id / received_at stored in the evidence
                    dict. The durable Bronze row IS the confirmation — there is
                    no hard-coded success.

        State is only moved from a pre-completion flow state
        (``_FIRST_EVIDENCE_FROM``); honest-halt states are never
        force-transitioned.
        """
        tenant_id = record["tenant_id"]
        await self._reconcile_first_sdk_event(record)
        current = ActivationState(record["state"])
        reachable = _FIRST_EVIDENCE_FROM | {S.event_received, S.first_value_ready}
        if current not in reachable:
            return record

        rows: list[dict[str, Any]] = []
        store = ""
        for store, extra in _FIRST_VALUE_STORES:
            rows = await BronzeRepository(store).find_many(
                filters={"tenant_id": tenant_id, **extra},
                limit=1,
                sort_by="created_at",
                sort_order="desc",
            )
            if rows:
                break
        if not rows:
            if current == S.keys_created:
                self.advance(record, S.waiting_for_event, reason="no_bronze_rows")
            if current in {S.keys_created, S.waiting_for_event}:
                record["waiting_reason"] = "no_events_received_yet"
            return record

        row = rows[0]
        payload = row.get("payload") or {}
        event_id = row.get("provider_record_id") or payload.get("event_id")
        source_tag = row.get("source_tag") or ""
        if "batch:" in source_tag:
            batch_id = source_tag.split("batch:")[-1]
        else:
            batch_id = payload.get("batch_id")
        received_at = row.get("ingested_at") or payload.get("received_at")

        record["first_event_id"] = event_id
        record["first_event_batch_id"] = batch_id
        record["first_value_evidence"] = {
            "event_id": event_id,
            "batch_id": batch_id,
            "received_at": received_at,
            "source": f"bronze_{store}",
            "bronze_id": row.get("id"),
            "confirmed": True,
        }
        record["waiting_reason"] = None

        if current not in {S.first_value_ready, S.complete}:
            self.advance(record, S.event_received, reason="bronze_row_present")
            self.advance(
                record, S.first_value_ready, reason="durable_bronze_row_confirmed"
            )
        return record
