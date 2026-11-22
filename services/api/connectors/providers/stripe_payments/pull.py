"""Stripe charges acquisition (:class:`PullAdapter`).

Two phases share one opaque cursor:

* ``backfill`` pages ``/v1/charges`` newest to oldest with ``starting_after``.
  It records when the backfill began.
* ``events`` then reads ``/v1/events?type=charge.*`` from that instant, so a
  charge that changes after it was first read (captured, refunded, disputed
  balance moves) arrives again as a new revision. Each window is read newest to
  oldest; the next window starts at the newest event seen (inclusive, so a
  same-second event is never skipped; the event id is the revision key, so a
  re-read is idempotent downstream).

Stripe keeps events for 30 days, so a connection idle longer than that resumes
with a fresh backfill rather than silently skipping changes. Records carry the
verified account (``source_account_key``) and the key's realm.
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from datetime import datetime, timezone
from typing import Any, Optional

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.events import ReadBatch, compute_checksum, make_raw_record
from shared.integration_contracts.results import AdapterResult, AdapterStatus

from connectors.providers.stripe_payments import client as _transport
from connectors.providers.stripe_payments.client import (
    StripeFailure,
    api_key,
    get,
    key_realm,
    valid_account_id,
)

STREAM_ID = "charges"
PAYLOAD_SCHEMA_VERSION = "stripe-charge-2026-03-25"
_DEFAULT_PAGE = 100
_EVENT_RETENTION_SECONDS = 30 * 24 * 3600
_OVERLAP_SECONDS = 60


def _iso(epoch: Any) -> Optional[str]:
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _encode(state: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, sort_keys=True).encode()).decode()


def _decode(cursor: str, connection_id: str) -> dict[str, Any]:
    try:
        state = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "cursor_invalid") from exc
    if (
        not isinstance(state, dict)
        or state.get("v") != 1
        or state.get("phase") not in ("backfill", "events")
        or state.get("connection") != connection_id
    ):
        raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "cursor_invalid")
    return state


class StripeChargesPullAdapter:
    def __init__(self, *, provider_identity: str) -> None:
        self.provider_identity = provider_identity

    async def initial_backfill(self, context: AcquisitionContext) -> AdapterResult[ReadBatch]:
        return await self.fetch(context, cursor=None)

    async def fetch(
        self, context: AcquisitionContext, *, cursor: Optional[str], limit: Optional[int] = None
    ) -> AdapterResult[ReadBatch]:
        if context.stream_id not in (None, STREAM_ID):
            return StripeFailure(AdapterStatus.PERMANENT_ERROR, "stream_mismatch").result()
        key = api_key(context)
        realm = key_realm(key)
        if not key or realm is None:
            return StripeFailure(AdapterStatus.PERMANENT_ERROR, "credential_missing_fields").result()
        account = context.account_id.removeprefix("stripe:")
        if not context.account_id.startswith("stripe:") or not valid_account_id(account):
            return StripeFailure(AdapterStatus.PERMANENT_ERROR, "account_unselected").result()
        if context.config.get("_verified_stripe_account_id") not in (None, account):
            return StripeFailure(AdapterStatus.PERMANENT_ERROR, "account_mismatch").result()
        page = max(1, min(int(limit or _DEFAULT_PAGE), 100))
        now = int(time.time())
        try:
            state = (
                _decode(cursor, context.connection_id)
                if cursor
                else {"v": 1, "phase": "backfill", "connection": context.connection_id,
                      "since": now - _OVERLAP_SECONDS, "after": None}
            )
            if state["phase"] == "events" and now - int(state["gt"]) > _EVENT_RETENTION_SECONDS:
                state = {"v": 1, "phase": "backfill", "connection": context.connection_id,
                         "since": now - _OVERLAP_SECONDS, "after": None}
            async with _transport.http_client() as client:
                if state["phase"] == "backfill":
                    return await self._backfill(client, key, context, account, realm, state, page, cursor)
                return await self._events(client, key, context, account, realm, state, page, cursor)
        except StripeFailure as exc:
            return exc.result()

    def _record(self, context, account, realm, charge, *, revision, occurred, cursor, mode):
        return make_raw_record(
            provider_identity=self.provider_identity,
            provider_record_id=str(charge["id"]),
            provider_record_type="charge",
            source_account_key=account,
            source_account_realm=realm,
            source_object_type="charge",
            source_object_id=str(charge["id"]),
            source_revision_key=revision,
            stream_id=STREAM_ID,
            provider_occurred_at=occurred,
            payload=charge,
            payload_schema_version=PAYLOAD_SCHEMA_VERSION,
            schema_version="2",
            acquisition_mode=mode,
            account_id=context.account_id,
            connection_id=context.connection_id,
            tenant_id=context.tenant_id,
            cursor=cursor,
        )

    @staticmethod
    def _check_mode(obj: dict[str, Any], realm: str) -> None:
        if bool(obj.get("livemode")) != (realm == "live"):
            raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "source_account_realm_mismatch")

    async def _backfill(self, client, key, context, account, realm, state, page, cursor):
        params: dict[str, Any] = {"limit": page}
        if state.get("after"):
            params["starting_after"] = state["after"]
        body = await get(client, key, "charges", params)
        charges = [c for c in body.get("data") or [] if isinstance(c, dict) and c.get("id")]
        records = []
        for charge in charges:
            self._check_mode(charge, realm)
            records.append(
                self._record(
                    context, account, realm, charge,
                    revision=f"snapshot:{compute_checksum(charge)}",
                    occurred=_iso(charge.get("created")),
                    cursor=cursor, mode="poll",
                )
            )
        if body.get("has_more") and charges:
            next_state = dict(state, after=charges[-1]["id"])
        else:
            next_state = {"v": 1, "phase": "events", "connection": state["connection"],
                          "gt": state["since"], "window_max": None, "after": None}
        return AdapterResult.ok(
            ReadBatch(records=records, next_cursor=_encode(next_state), has_more=True)
        )

    async def _events(self, client, key, context, account, realm, state, page, cursor):
        params: dict[str, Any] = {"limit": page, "type": "charge.*", "created[gte]": state["gt"]}
        if state.get("after"):
            params["starting_after"] = state["after"]
        body = await get(client, key, "events", params)
        events = [
            e for e in body.get("data") or []
            if isinstance(e, dict) and e.get("id")
            and isinstance((e.get("data") or {}).get("object"), dict)
            and e["data"]["object"].get("object") == "charge"
        ]
        records = []
        window_max = state.get("window_max")
        for event in events:
            self._check_mode(event, realm)
            created = int(event.get("created") or 0)
            window_max = max(window_max or created, created)
            charge = event["data"]["object"]
            records.append(
                self._record(
                    context, account, realm, charge,
                    revision=f"event:{event['id']}",
                    occurred=_iso(event.get("created")),
                    cursor=cursor, mode="poll",
                )
            )
        more = bool(body.get("has_more")) and bool(events)
        if more:
            next_state = dict(state, after=events[-1]["id"], window_max=window_max)
        else:
            next_state = {"v": 1, "phase": "events", "connection": state["connection"],
                          "gt": window_max if window_max is not None else state["gt"],
                          "window_max": None, "after": None}
        return AdapterResult.ok(
            ReadBatch(records=records, next_cursor=_encode(next_state), has_more=more)
        )


__all__ = ["PAYLOAD_SCHEMA_VERSION", "STREAM_ID", "StripeChargesPullAdapter"]
