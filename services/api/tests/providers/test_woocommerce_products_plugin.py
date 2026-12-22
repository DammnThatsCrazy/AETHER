"""WooCommerce products: fixture replay (the level-3 evidence) and the orders array fix."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import httpx
import pytest

from shared.integration_contracts.acquisition import AcquisitionContext
from connectors.providers.woocommerce import products as woo_products
from connectors.providers.woocommerce import pull as woo_pull
from connectors.providers.woocommerce.plugin import WooCommerceProductsPlugin

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/provider_payloads/woocommerce_products.json").read_text()
)
CRED = {"consumer_key": "ck_synth", "consumer_secret": "cs_synth"}
CONFIG = {"site_url": "https://synth-store.example.com"}


def _ctx(**extra):
    base = dict(tenant_id="t1", provider_identity="woocommerce.admin.products_read", connection_id="c1",
                account_id="site:synth-store.example.com", stream_id="products", config=CONFIG, credential=CRED)
    base.update(extra)
    return AcquisitionContext.model_construct(**base)


def _install(monkeypatch, module, pages: dict[int, list] | None = None, total_pages: int = 1):
    seen: list[str] = []

    async def fake_get(url, cred):
        seen.append(url)
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        if parsed.path.endswith("/variations"):
            product_id = parsed.path.split("/")[-2]
            return httpx.Response(200, json=FIXTURE["variations"][product_id])
        page = int(query.get("page", "1"))
        body = (pages or {1: FIXTURE["products"]})[page]
        return httpx.Response(200, json=body, headers={"X-WP-TotalPages": str(total_pages)})

    monkeypatch.setattr(module, "_get", fake_get)
    return seen


@pytest.mark.asyncio
async def test_fixture_replay_produces_a_deterministic_catalog(monkeypatch):
    plugin = WooCommerceProductsPlugin()
    _install(monkeypatch, woo_products)
    first = (await plugin.pull().fetch(_ctx(), cursor=None)).data
    _install(monkeypatch, woo_products)
    second = (await plugin.pull().fetch(_ctx(), cursor=None)).data
    assert [r.checksum for r in first.records] == [r.checksum for r in second.records]
    events = {r.provider_record_id: plugin.normalizer().normalize(r).events[0].data for r in first.records}
    hoodie, tee, draft = events["794"], events["799"], events["805"]
    assert (hoodie["status"], [v["variant_id"] for v in hoodie["variants"]]) == ("active", ["794"])
    assert hoodie["variants"][0]["price"] == "45.00" and hoodie["variants"][0]["available"] is True
    assert [(v["variant_id"], v["title"], v["available"]) for v in tee["variants"]] == [
        ("800", "Synthetic Tee (S)", True), ("801", "Synthetic Tee (M)", False)]
    assert draft["status"] == "draft"
    assert first.next_cursor == "modified:2026-11-21T16:00:00" and first.has_more is False


@pytest.mark.asyncio
async def test_pages_within_a_window_then_advances_by_modification(monkeypatch):
    seen = _install(monkeypatch, woo_products, pages={1: FIXTURE["products"][:1], 2: FIXTURE["products"][2:]},
                    total_pages=2)
    pull = WooCommerceProductsPlugin().pull()
    first = (await pull.fetch(_ctx(), cursor="modified:2026-11-01T00:00:00")).data
    assert first.has_more and first.next_cursor == "modified:2026-11-01T00:00:00:page:2"
    assert "modified_after=2026-11-01T00%3A00%3A00" in seen[0]
    second = (await pull.fetch(_ctx(), cursor=first.next_cursor)).data
    assert second.next_cursor == "modified:2026-11-21T16:00:00"


@pytest.mark.asyncio
async def test_unauthorized_and_missing_credentials_fail_without_secrets(monkeypatch):
    async def denied(url, cred):
        return httpx.Response(401, text="cs_synth")

    monkeypatch.setattr(woo_products, "_get", denied)
    result = await WooCommerceProductsPlugin().pull().fetch(_ctx(), cursor=None)
    assert result.error_code == "unauthorized" and "cs_synth" not in json.dumps(result.data)
    missing = await WooCommerceProductsPlugin().pull().fetch(_ctx(credential={}), cursor=None)
    assert missing.error_code == "credential_missing_fields"


def test_products_manifest_claims_no_webhooks_and_no_staging():
    manifest = WooCommerceProductsPlugin().manifest()
    assert manifest.identity_key == "woocommerce.admin.products_read"
    assert manifest.webhooks.supported is False
    assert manifest.availability.environments.staging is False
    assert manifest.readiness.level == 3
    assert WooCommerceProductsPlugin().webhook() is None


@pytest.mark.asyncio
async def test_orders_pull_reads_the_bare_array_woocommerce_returns(monkeypatch):
    order = {"id": 501, "date_modified": "2026-11-21T10:00:00", "status": "processing"}

    async def fake_get(url, cred):
        return httpx.Response(200, json=[order], headers={"X-WP-TotalPages": "1"})

    monkeypatch.setattr(woo_pull, "_get", fake_get)
    from connectors.providers.woocommerce.plugin import WooCommerceOrdersPlugin

    context = _ctx(provider_identity="woocommerce.admin.orders_read", stream_id=None)
    batch = (await WooCommerceOrdersPlugin().pull().fetch(context, cursor=None)).data
    assert [r.provider_record_id for r in batch.records] == ["501"]


@pytest.mark.asyncio
async def test_a_changed_product_is_a_new_bronze_revision_and_a_reread_is_not(monkeypatch):
    # A product is a mutable snapshot: a price change must reach the catalog,
    # so it gets a new Bronze identity; an identical re-read keeps the old one.
    plugin = WooCommerceProductsPlugin()
    _install(monkeypatch, woo_products)
    first = (await plugin.pull().fetch(_ctx(), cursor=None)).data.records
    _install(monkeypatch, woo_products)
    again = (await plugin.pull().fetch(_ctx(), cursor=None)).data.records
    changed_products = json.loads(json.dumps(FIXTURE["products"]))
    changed_products[0]["price"] = "49.00"
    _install(monkeypatch, woo_products, pages={1: changed_products})
    changed = (await plugin.pull().fetch(_ctx(), cursor=None)).data.records
    by_id = lambda records: {r.provider_record_id: r.idempotency_key for r in records}  # noqa: E731
    assert by_id(first) == by_id(again)
    edited = str(changed_products[0]["id"])
    assert by_id(changed)[edited] != by_id(first)[edited]
    assert {k: v for k, v in by_id(changed).items() if k != edited} == {
        k: v for k, v in by_id(first).items() if k != edited}
    assert all(r.schema_version == "2" and r.source_account_key == "synth-store.example.com" for r in first)


@pytest.mark.asyncio
async def test_every_variation_page_is_read_before_the_snapshot_is_stored(monkeypatch):
    product = dict(FIXTURE["products"][1], type="variable")
    seen = []

    async def fake_get(url, cred):
        seen.append(url)
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        if parsed.path.endswith("/variations"):
            page = int(query.get("page", "1"))
            body = [{"id": 900 + n + 100 * (page - 1), "price": "1.00", "stock_status": "instock",
                     "attributes": [{"option": f"V{n}"}]} for n in range(100 if page == 1 else 5)]
            return httpx.Response(200, json=body, headers={"X-WP-TotalPages": "2"})
        return httpx.Response(200, json=[product], headers={"X-WP-TotalPages": "1"})

    monkeypatch.setattr(woo_products, "_get", fake_get)
    record = (await WooCommerceProductsPlugin().pull().fetch(_ctx(), cursor=None)).data.records[0]
    assert len(record.payload["variations"]) == 105
    assert [dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query)).get("page")
            for u in seen if "/variations" in u] == ["1", "2"]
