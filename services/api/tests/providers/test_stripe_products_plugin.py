"""Stripe products: synthetic transport tests (live run is recorded separately)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.events import make_raw_record
from connectors.providers.stripe_payments import client as stripe_client
from connectors.providers.stripe_payments.plugin import StripeProductsPlugin
from connectors.providers.stripe_payments.products import StripeProductNormalizer

KEY = "rk_test_" + "b" * 24
ACCOUNT = "acct_1SYNTHETIC0002"
IDENTITY = "stripe.api.products_read"


def _product(pid="prod_1", **extra):
    product = {"id": pid, "object": "product", "name": "Plan", "active": True,
               "livemode": False, "created": 1_763_000_000, "updated": 1_763_000_100,
               "description": "A plan", "metadata": {}}
    product.update(extra)
    return product


def _price(pid="price_1", **extra):
    price = {"id": pid, "object": "price", "product": "prod_1", "active": True,
             "currency": "usd", "unit_amount": 1999, "recurring": {"interval": "month"},
             "nickname": None, "livemode": False}
    price.update(extra)
    return price


def _install(monkeypatch, handler):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(stripe_client, "http_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(wrapped)))
    return seen


def _ctx():
    return AcquisitionContext.model_construct(
        tenant_id="t1", provider_identity=IDENTITY, connection_id="c1",
        account_id=f"stripe:{ACCOUNT}", stream_id="products",
        credential={"api_key": KEY}, config={},
    )


@pytest.mark.asyncio
async def test_backfill_reads_each_product_with_its_prices_then_follows_events(monkeypatch):
    def handler(request):
        path = request.url.path
        if path == "/v1/products":
            return httpx.Response(200, json={"data": [_product()], "has_more": False})
        if path == "/v1/prices":
            assert request.url.params["product"] in ("prod_1", "prod_2")
            return httpx.Response(200, json={"data": [_price()], "has_more": False})
        if path == "/v1/events":
            assert "price.updated" in request.url.params.get_list("types[]")
            event = {"id": "evt_p", "created": 1_763_000_900, "livemode": False,
                     "data": {"object": _price("price_2", product="prod_2")}}
            return httpx.Response(200, json={"data": [event], "has_more": False})
        if path == "/v1/products/prod_2":
            return httpx.Response(200, json=_product("prod_2", name="Other"))
        raise AssertionError(path)

    _install(monkeypatch, handler)
    pull = StripeProductsPlugin().pull()
    first = (await pull.fetch(_ctx(), cursor=None)).data
    record = first.records[0]
    assert record.provider_record_type == "product"
    assert record.payload["prices"][0]["id"] == "price_1"
    assert record.source_revision_key.startswith("snapshot:")
    second = (await pull.fetch(_ctx(), cursor=first.next_cursor)).data
    assert second.records[0].provider_record_id == "prod_2"
    assert second.records[0].source_revision_key == "event:evt_p"
    state = json.loads(base64.urlsafe_b64decode(second.next_cursor))
    assert state["stream"] == "products" and state["gt"] == 1_763_000_900


@pytest.mark.asyncio
async def test_a_charges_cursor_is_not_accepted_by_the_products_stream(monkeypatch):
    _install(monkeypatch, lambda r: httpx.Response(200, json={"data": [], "has_more": False}))
    foreign = base64.urlsafe_b64encode(json.dumps(
        {"v": 1, "phase": "events", "connection": "c1", "gt": 1, "after": None}).encode()).decode()
    assert (await StripeProductsPlugin().pull().fetch(_ctx(), cursor=foreign)).error_code == "cursor_invalid"


def _raw(payload):
    return make_raw_record(provider_identity=IDENTITY, provider_record_id=payload["product"]["id"],
                           provider_record_type="product", payload=payload, tenant_id="t1",
                           account_id=f"stripe:{ACCOUNT}",
                           provider_occurred_at="2026-11-22T00:00:00+00:00")


def test_product_snapshot_becomes_a_catalog_product_with_one_offer_per_price():
    result = StripeProductNormalizer().normalize(
        _raw({"product": _product(), "prices": [_price(), _price("price_y", currency="jpy", unit_amount=500, recurring=None, nickname="One-off")]})
    )
    event = result.events[0]
    assert event.event_type == "commerce.product.updated" and event.provider == "stripe"
    data = event.data
    assert (data["product_id"], data["title"], data["status"]) == ("prod_1", "Plan", "active")
    offers = {v["variant_id"]: v for v in data["variants"]}
    assert offers["price_1"]["price"] == "19.99" and offers["price_1"]["title"] == "Plan (month)"
    assert offers["price_y"]["price"] == "500" and offers["price_y"]["title"] == "One-off"


def test_inactive_and_deleted_products_are_archived_and_unknown_currencies_skipped():
    inactive = StripeProductNormalizer().normalize(_raw({"product": _product(active=False), "prices": [_price(currency="xyz")]}))
    assert inactive.events[0].data["status"] == "archived"
    assert inactive.events[0].data["variants"] == []
    deleted = StripeProductNormalizer().normalize(_raw({"product": {"id": "prod_9", "deleted": True}, "prices": []}))
    assert deleted.events[0].data["status"] == "archived"
    nameless = StripeProductNormalizer().normalize(_raw({"product": {"id": "prod_8", "name": ""}, "prices": []}))
    assert nameless.events == [] and nameless.dropped[0].endswith("missing_name")


@pytest.mark.asyncio
async def test_every_price_page_is_read_and_product_events_use_the_current_product(monkeypatch):
    # Prices: two pages. Events: two updates of prod_1, newest first, each
    # carrying the product as it was then; the current product wins.
    events = [
        {"id": "evt_new", "type": "product.updated", "created": 1_763_000_950, "livemode": False,
         "data": {"object": _product(name="Newer")}},
        {"id": "evt_old", "type": "product.updated", "created": 1_763_000_900, "livemode": False,
         "data": {"object": _product(name="Older")}},
    ]
    price_calls = []

    def handler(request):
        path = request.url.path
        if path == "/v1/products":
            return httpx.Response(200, json={"data": [], "has_more": False})
        if path == "/v1/prices":
            price_calls.append(dict(request.url.params))
            if "starting_after" not in request.url.params:
                return httpx.Response(200, json={"data": [_price("price_a")], "has_more": True})
            assert request.url.params["starting_after"] == "price_a"
            return httpx.Response(200, json={"data": [_price("price_b")], "has_more": False})
        if path == "/v1/events":
            return httpx.Response(200, json={"data": events, "has_more": False})
        if path == "/v1/products/prod_1":
            return httpx.Response(200, json=_product(name="Current"))
        raise AssertionError(path)

    _install(monkeypatch, handler)
    pull = StripeProductsPlugin().pull()
    first = (await pull.fetch(_ctx(), cursor=None)).data
    records = (await pull.fetch(_ctx(), cursor=first.next_cursor)).data.records
    assert [r.payload["product"]["name"] for r in records] == ["Current", "Current"]
    assert [p["id"] for p in records[0].payload["prices"]] == ["price_a", "price_b"]
