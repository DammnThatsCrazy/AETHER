"""Stripe products and prices: acquisition and normalization.

One record is one product snapshot with its prices
(``{"product": {...}, "prices": [...]}``). Two phases share one opaque cursor,
like the charges stream:

* ``backfill`` pages ``/v1/products`` and reads each product's prices;
* ``events`` then reads product and price events from the instant the backfill
  began. A price event re-reads its product, so every record is a whole,
  current snapshot; the event id is the revision key.

The normalizer emits ``commerce.product.updated`` in the shape
``value.commerce.catalog_sources`` writes into the Commerce 360 catalog: the
product, and one offer (variant) per price with its amount, currency and billing
interval. Stripe ``active=false`` and deleted products are ``archived``.
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from decimal import Decimal
from typing import Any, Optional

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.events import (
    AetherEvent,
    RawProviderRecord,
    ReadBatch,
    compute_checksum,
    make_raw_record,
)
from shared.integration_contracts.normalization import NormalizationResult
from shared.integration_contracts.results import AdapterResult, AdapterStatus

from connectors.providers.stripe_payments import client as _transport
from connectors.providers.stripe_payments.client import (
    StripeFailure,
    api_key,
    get,
    key_realm,
    valid_account_id,
)
from connectors.providers.stripe_payments.normalizer import _exponent
from connectors.providers.stripe_payments.pull import _iso

STREAM_ID = "products"
PAYLOAD_SCHEMA_VERSION = "stripe-product-2026-03-25"
NORMALIZER_VERSION = "1"
_DEFAULT_PAGE = 25
_PRICE_PAGE = 100
_MAX_PRICE_PAGES = 50
_EVENT_RETENTION_SECONDS = 30 * 24 * 3600
_OVERLAP_SECONDS = 60
_EVENT_TYPES = (
    "product.created", "product.updated", "product.deleted",
    "price.created", "price.updated", "price.deleted",
)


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
        or state.get("stream") != STREAM_ID
        or state.get("phase") not in ("backfill", "events")
        or state.get("connection") != connection_id
    ):
        raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "cursor_invalid")
    return state


def _fresh(connection_id: str, now: int) -> dict[str, Any]:
    return {"v": 1, "stream": STREAM_ID, "phase": "backfill", "connection": connection_id,
            "since": now - _OVERLAP_SECONDS, "after": None}


class StripeProductsPullAdapter:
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
            state = _decode(cursor, context.connection_id) if cursor else _fresh(context.connection_id, now)
            if state["phase"] == "events" and now - int(state["gt"]) > _EVENT_RETENTION_SECONDS:
                state = _fresh(context.connection_id, now)
            async with _transport.http_client() as client:
                if state["phase"] == "backfill":
                    return await self._backfill(client, key, context, account, realm, state, page, cursor)
                return await self._events(client, key, context, account, realm, state, page, cursor)
        except StripeFailure as exc:
            return exc.result()

    @staticmethod
    def _check_mode(obj: dict[str, Any], realm: str) -> None:
        if bool(obj.get("livemode")) != (realm == "live"):
            raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "source_account_realm_mismatch")

    async def _prices(self, client, key: str, product_id: str) -> list[dict[str, Any]]:
        """Every price of the product, across pages: a snapshot is never
        persisted missing prices (older but still active ones included)."""
        prices: list[dict[str, Any]] = []
        params: dict[str, Any] = {"product": product_id, "limit": _PRICE_PAGE}
        for _ in range(_MAX_PRICE_PAGES):
            body = await get(client, key, "prices", params)
            page = [p for p in body.get("data") or [] if isinstance(p, dict) and p.get("id")]
            prices.extend(page)
            if not body.get("has_more") or not page:
                return prices
            params = dict(params, starting_after=page[-1]["id"])
        raise StripeFailure(AdapterStatus.RETRYABLE_ERROR, "prices_page_budget_exceeded")

    def _record(self, context, account, realm, product, prices, *, revision, occurred, cursor):
        payload = {"product": product, "prices": prices}
        return make_raw_record(
            provider_identity=self.provider_identity,
            provider_record_id=str(product["id"]),
            provider_record_type="product",
            source_account_key=account,
            source_account_realm=realm,
            source_object_type="product",
            source_object_id=str(product["id"]),
            source_revision_key=revision or f"snapshot:{compute_checksum(payload)}",
            stream_id=STREAM_ID,
            provider_occurred_at=occurred,
            payload=payload,
            payload_schema_version=PAYLOAD_SCHEMA_VERSION,
            schema_version="2",
            acquisition_mode="poll",
            account_id=context.account_id,
            connection_id=context.connection_id,
            tenant_id=context.tenant_id,
            cursor=cursor,
        )

    async def _backfill(self, client, key, context, account, realm, state, page, cursor):
        params: dict[str, Any] = {"limit": page}
        if state.get("after"):
            params["starting_after"] = state["after"]
        body = await get(client, key, "products", params)
        products = [p for p in body.get("data") or [] if isinstance(p, dict) and p.get("id")]
        records = []
        for product in products:
            self._check_mode(product, realm)
            prices = await self._prices(client, key, product["id"])
            records.append(
                self._record(context, account, realm, product, prices, revision=None,
                             occurred=_iso(product.get("updated") or product.get("created")),
                             cursor=cursor)
            )
        if body.get("has_more") and products:
            next_state = dict(state, after=products[-1]["id"])
        else:
            next_state = {"v": 1, "stream": STREAM_ID, "phase": "events",
                          "connection": state["connection"], "gt": state["since"],
                          "window_max": None, "after": None}
        return AdapterResult.ok(ReadBatch(records=records, next_cursor=_encode(next_state), has_more=True))

    async def _events(self, client, key, context, account, realm, state, page, cursor):
        params: list[tuple[str, Any]] = [("limit", page), ("created[gte]", state["gt"])]
        params += [("types[]", name) for name in _EVENT_TYPES]
        if state.get("after"):
            params.append(("starting_after", state["after"]))
        body = await get(client, key, "events", params)
        events = [
            e for e in body.get("data") or []
            if isinstance(e, dict) and e.get("id")
            and isinstance((e.get("data") or {}).get("object"), dict)
        ]
        records = []
        window_max = state.get("window_max")
        for event in events:
            self._check_mode(event, realm)
            created = int(event.get("created") or 0)
            window_max = max(window_max or created, created)
            obj = event["data"]["object"]
            # An event carries the object as it was then; events arrive newest
            # first and each record gets a later observed_at, so persisting the
            # historical object would let an older state replace a newer one.
            # Read the current product instead (a deletion keeps its object).
            if obj.get("object") == "product" and (obj.get("deleted") or event.get("type") == "product.deleted"):
                product = obj
            elif obj.get("object") in ("product", "price"):
                product_id = obj.get("id") if obj.get("object") == "product" else obj.get("product")
                if not isinstance(product_id, str):
                    continue
                try:
                    product = await get(client, key, f"products/{product_id}")
                except StripeFailure as exc:
                    if exc.code != "http_404":
                        raise
                    continue
            else:
                continue
            if not product.get("id"):
                continue
            prices = [] if product.get("deleted") else await self._prices(client, key, product["id"])
            records.append(
                self._record(context, account, realm, product, prices,
                             revision=f"event:{event['id']}", occurred=_iso(created), cursor=cursor)
            )
        more = bool(body.get("has_more")) and bool(events)
        if more:
            next_state = dict(state, after=events[-1]["id"], window_max=window_max)
        else:
            next_state = {"v": 1, "stream": STREAM_ID, "phase": "events",
                          "connection": state["connection"],
                          "gt": window_max if window_max is not None else state["gt"],
                          "window_max": None, "after": None}
        return AdapterResult.ok(ReadBatch(records=records, next_cursor=_encode(next_state), has_more=more))


def _variant(price: dict[str, Any], product_name: str) -> Optional[dict[str, Any]]:
    currency = str(price.get("currency") or "").upper()
    exponent = _exponent(currency)
    amount = price.get("unit_amount")
    if not price.get("id") or exponent is None:
        return None
    recurring = price.get("recurring") if isinstance(price.get("recurring"), dict) else None
    interval = recurring.get("interval") if recurring else None
    title = price.get("nickname") or (f"{product_name} ({interval})" if interval else product_name)
    return {
        "variant_id": str(price["id"]),
        "title": title,
        "price": str(Decimal(int(amount)) / (Decimal(10) ** exponent)) if isinstance(amount, int) else None,
        "currency": currency,
        "billing_interval": interval,
        "available": bool(price.get("active")),
    }


class StripeProductNormalizer:
    normalizer_version = NORMALIZER_VERSION

    def normalize(self, raw: RawProviderRecord) -> NormalizationResult:
        def drop(reason: str) -> NormalizationResult:
            return NormalizationResult(events=[], skipped=0, dropped=[f"{raw.record_id}:{reason}"],
                                       normalizer_version=NORMALIZER_VERSION)

        if raw.provider_record_type != "product":
            return drop(str(raw.provider_record_type))
        payload = raw.payload if isinstance(raw.payload, dict) else {}
        product = payload.get("product") if isinstance(payload.get("product"), dict) else {}
        if not product.get("id"):
            return drop("unparseable:missing_id")
        name = str(product.get("name") or "").strip()
        if not name and not product.get("deleted"):
            return drop("unparseable:missing_name")
        archived = bool(product.get("deleted")) or product.get("active") is False
        variants = [
            v for v in (
                _variant(price, name) for price in payload.get("prices") or [] if isinstance(price, dict)
            ) if v
        ]
        data = {
            "product_id": str(product["id"]),
            "title": name or str(product["id"]),
            "description": product.get("description"),
            "status": "archived" if archived else "active",
            "variants": variants,
            "provider": {"metadata": product.get("metadata") or {},
                         "default_price": product.get("default_price")},
        }
        event_type = "commerce.product.updated"
        account_id = raw.account_id or "default"
        return NormalizationResult(
            events=[
                AetherEvent(
                    event_id=f"{raw.record_id}:{event_type}",
                    event_type=event_type,
                    event_family="commerce",
                    tenant_id=raw.tenant_id,
                    provider="stripe",
                    provider_identity=raw.provider_identity,
                    source_record_id=raw.record_id,
                    occurred_at=raw.provider_occurred_at or raw.observed_at,
                    observed_at=raw.observed_at,
                    account_id=account_id,
                    data=data,
                    context={
                        "acquisition_mode": raw.acquisition_mode,
                        "connection_id": raw.connection_id,
                        "raw_provider_event_type": "product.snapshot",
                        "raw_provider_payload": payload,
                    },
                    schema_version="1",
                )
            ],
            skipped=0,
            dropped=[],
            normalizer_version=NORMALIZER_VERSION,
        )


__all__ = ["STREAM_ID", "StripeProductNormalizer", "StripeProductsPullAdapter"]
