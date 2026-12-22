"""Stripe charges provider: synthetic transport tests (no live credentials).

The live run is recorded separately by ``scripts/certify_provider_live.py``;
these pin the adapter contracts that run relies on.
"""

from __future__ import annotations

import base64
import json
from decimal import Decimal

import httpx
import pytest

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.events import make_raw_record
from shared.integration_contracts.results import AdapterStatus
from connectors.providers.stripe_payments import client as stripe_client
from connectors.providers.stripe_payments.normalizer import StripeChargeNormalizer
from connectors.providers.stripe_payments.plugin import StripeChargesPlugin

KEY = "rk_test_" + "a" * 24
ACCOUNT = "acct_1SYNTHETIC0001"
IDENTITY = "stripe.api.charges_read"


def _charge(charge_id: str = "ch_1", **overrides) -> dict:
    charge = {
        "id": charge_id,
        "object": "charge",
        "amount": 1250,
        "amount_refunded": 0,
        "currency": "usd",
        "status": "succeeded",
        "captured": True,
        "refunded": False,
        "livemode": False,
        "created": 1_763_000_000,
        "customer": "cus_1",
        "payment_intent": "pi_1",
        "billing_details": {"email": "buyer@example.test", "name": "Ada Lovelace"},
        "metadata": {},
    }
    charge.update(overrides)
    return charge


def _install(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        stripe_client,
        "http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(wrapped)),
    )
    return seen


def _ctx(**extra) -> AcquisitionContext:
    base = {"tenant_id": "t1", "provider_identity": IDENTITY, "connection_id": "c1",
            "credential": {"api_key": KEY}}
    base.update(extra)
    return AcquisitionContext.model_construct(config=base.pop("config", {}), **base)


@pytest.mark.asyncio
async def test_structural_validation_refuses_malformed_and_cross_realm_keys():
    auth = StripeChargesPlugin().auth()
    assert (await auth.validate_credentials(_ctx())).success
    bad = await auth.validate_credentials(_ctx(credential={"api_key": "pk_test_nope"}))
    assert bad.error_code == "api_key_malformed"
    live = await auth.validate_credentials(_ctx(config={"source_account_realm": "live"}))
    assert live.error_code == "source_account_realm_mismatch"


@pytest.mark.asyncio
async def test_connection_test_reads_balance_and_charges_and_classifies_401(monkeypatch):
    seen = _install(monkeypatch, lambda r: httpx.Response(200, json={"livemode": False, "data": []}))
    result = await StripeChargesPlugin().auth().test(_ctx())
    assert result.success and result.data["source_account_realm"] == "test"
    assert [r.url.path for r in seen] == ["/v1/balance", "/v1/charges"]
    assert all(r.headers["Stripe-Version"] == stripe_client.STRIPE_API_VERSION for r in seen)

    _install(monkeypatch, lambda r: httpx.Response(401, json={"error": {}}))
    denied = await StripeChargesPlugin().auth().test(_ctx())
    assert denied.status == AdapterStatus.UNAUTHORIZED and KEY not in json.dumps(denied.data)


@pytest.mark.asyncio
async def test_restricted_key_account_is_verified_through_stripe_account(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/account":
            return httpx.Response(403, json={"error": {}})
        if request.headers.get("Stripe-Account") == ACCOUNT:
            return httpx.Response(200, json={"object": "balance"})
        return httpx.Response(403, json={"error": {}})

    _install(monkeypatch, handler)
    adapter = StripeChargesPlugin().account()
    missing = await adapter.discover_accounts(_ctx())
    assert missing.error_code == "stripe_account_id_required"
    ok = await adapter.discover_accounts(_ctx(config={"stripe_account_id": ACCOUNT}))
    assert ok.success and ok.data[0].account_id == f"stripe:{ACCOUNT}"
    assert ok.data[0].external_id == ACCOUNT
    wrong = await adapter.discover_accounts(_ctx(config={"stripe_account_id": "acct_1OTHERACCOUNT1"}))
    assert wrong.error_code == "stripe_account_mismatch"


@pytest.mark.asyncio
async def test_readable_account_wins_and_a_conflicting_configured_id_is_refused(monkeypatch):
    _install(monkeypatch, lambda r: httpx.Response(200, json={"id": ACCOUNT}))
    adapter = StripeChargesPlugin().account()
    assert (await adapter.discover_accounts(_ctx())).data[0].external_id == ACCOUNT
    conflict = await adapter.discover_accounts(_ctx(config={"stripe_account_id": "acct_1OTHERACCOUNT1"}))
    assert conflict.error_code == "stripe_account_mismatch"


def _decode(cursor: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(cursor))


@pytest.mark.asyncio
async def test_backfill_pages_then_hands_over_to_charge_events(monkeypatch):
    pages = {
        None: {"data": [_charge("ch_3"), _charge("ch_2")], "has_more": True},
        "ch_2": {"data": [_charge("ch_1")], "has_more": False},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/charges":
            return httpx.Response(200, json=pages[request.url.params.get("starting_after")])
        assert request.url.params["type"] == "charge.*"
        event = {"id": "evt_9", "object": "event", "created": 1_763_000_500, "livemode": False,
                 "data": {"object": _charge("ch_1", refunded=True, amount_refunded=1250)}}
        return httpx.Response(200, json={"data": [event], "has_more": False})

    _install(monkeypatch, handler)
    pull = StripeChargesPlugin().pull()
    ctx = _ctx(account_id=f"stripe:{ACCOUNT}", stream_id="charges")
    first = (await pull.fetch(ctx, cursor=None)).data
    assert [r.provider_record_id for r in first.records] == ["ch_3", "ch_2"]
    assert all(r.source_revision_key.startswith("snapshot:") for r in first.records)
    assert first.records[0].source_account_key == ACCOUNT and first.records[0].source_account_realm == "test"
    second = (await pull.fetch(ctx, cursor=first.next_cursor)).data
    assert _decode(second.next_cursor)["phase"] == "events"
    third = (await pull.fetch(ctx, cursor=second.next_cursor)).data
    assert third.records[0].source_revision_key == "event:evt_9"
    assert third.has_more is False and _decode(third.next_cursor)["gt"] == 1_763_000_500


@pytest.mark.asyncio
async def test_pull_refuses_other_connections_cursor_and_live_objects_for_a_test_key(monkeypatch):
    _install(monkeypatch, lambda r: httpx.Response(200, json={"data": [_charge(livemode=True)], "has_more": False}))
    pull = StripeChargesPlugin().pull()
    ctx = _ctx(account_id=f"stripe:{ACCOUNT}", stream_id="charges")
    assert (await pull.fetch(ctx, cursor=None)).error_code == "source_account_realm_mismatch"
    foreign = base64.urlsafe_b64encode(json.dumps(
        {"v": 1, "phase": "events", "connection": "other", "gt": 1, "after": None}).encode()).decode()
    assert (await pull.fetch(ctx, cursor=foreign)).error_code == "cursor_invalid"
    unselected = _ctx(account_id="", stream_id="charges")
    assert (await pull.fetch(unselected, cursor=None)).error_code == "account_unselected"


def _raw(charge: dict):
    return make_raw_record(
        provider_identity=IDENTITY, provider_record_id=charge["id"], provider_record_type="charge",
        payload=charge, tenant_id="t1", account_id=f"stripe:{ACCOUNT}",
        provider_occurred_at="2026-11-22T00:00:00+00:00",
    )


@pytest.mark.parametrize(
    ("overrides", "event_type"),
    [
        ({}, "commerce.order.paid"),
        ({"captured": False}, "commerce.order.created"),
        ({"status": "pending"}, "commerce.order.created"),
        ({"amount_refunded": 250}, "commerce.order.partially_refunded"),
        ({"refunded": True, "amount_refunded": 1250}, "commerce.order.refunded"),
    ],
)
def test_charge_status_maps_to_commerce_order_events(overrides, event_type):
    result = StripeChargeNormalizer().normalize(_raw(_charge(**overrides)))
    assert [e.event_type for e in result.events] == [event_type]
    assert result.events[0].data["total"]["amount"] == Decimal("12.50")


def test_minor_units_follow_the_currency_and_unknowns_are_dropped():
    jpy = StripeChargeNormalizer().normalize(_raw(_charge(currency="jpy", amount=500)))
    assert jpy.events[0].data["total"]["amount"] == Decimal("500")
    kwd = StripeChargeNormalizer().normalize(_raw(_charge(currency="kwd", amount=1500)))
    assert kwd.events[0].data["total"]["amount"] == Decimal("1.5")
    odd = StripeChargeNormalizer().normalize(_raw(_charge(currency="xyz")))
    assert odd.events == [] and odd.dropped[0].endswith("known_unsupported_behavior:currency:XYZ")
    failed = StripeChargeNormalizer().normalize(_raw(_charge(status="failed")))
    assert failed.events == [] and failed.dropped[0].endswith("status:failed")
