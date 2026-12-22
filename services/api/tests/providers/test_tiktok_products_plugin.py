"""TikTok Shop products: fixture replay (the level-3 evidence) and request signing."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import httpx
import pytest

from shared.integration_contracts.acquisition import AcquisitionContext
from connectors.providers.tiktok import pull as tiktok_pull
from connectors.providers.tiktok.auth import sign_request
from connectors.providers.tiktok.plugin import TikTokProductsPlugin
from connectors.providers.tiktok.products import SEARCH_PATH

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/provider_payloads/tiktok_products.json").read_text()
)
CRED = {"app_key": "ak_synth", "app_secret": "as_synth", "shop_id": "shop-1"}


def _ctx(**extra):
    base = dict(tenant_id="t1", provider_identity="tiktok.shop.products_read", connection_id="c1",
                account_id="shop:shop-1", stream_id="products", config={}, credential=CRED)
    base.update(extra)
    return AcquisitionContext.model_construct(**base)


def _install(monkeypatch, body=FIXTURE, status=200):
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(tiktok_pull, "_http_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return seen


@pytest.mark.asyncio
async def test_fixture_replay_produces_a_deterministic_catalog(monkeypatch):
    plugin = TikTokProductsPlugin()
    _install(monkeypatch)
    first = (await plugin.pull().fetch(_ctx(), cursor=None)).data
    _install(monkeypatch)
    second = (await plugin.pull().fetch(_ctx(), cursor=None)).data
    assert [r.checksum for r in first.records] == [r.checksum for r in second.records]
    events = {r.provider_record_id: plugin.normalizer().normalize(r).events[0].data for r in first.records}
    sneaker = events["1729592969712207008"]
    assert sneaker["status"] == "active"
    assert [(v["variant_id"], v["title"], v["price"], v["available"]) for v in sneaker["variants"]] == [
        ("1729592969712207234", "Synthetic Sneaker (9)", "79.00", True),
        ("1729592969712207235", "Synthetic Sneaker (10)", "89.00", False),
    ]
    assert events["1729592969712207999"]["status"] == "archived"
    # No next page token: the window is read, the cursor advances by update_time.
    assert first.has_more is False and first.next_cursor == "update_time:1763800000"


@pytest.mark.asyncio
async def test_requests_are_signed_over_exactly_the_transmitted_params(monkeypatch):
    seen = _install(monkeypatch)
    await TikTokProductsPlugin().pull().fetch(_ctx(), cursor="update_time:1763000000")
    request = seen[0]
    assert request.url.path == SEARCH_PATH
    query = dict(urllib.parse.parse_qsl(request.url.query.decode()))
    signature = query.pop("sign")
    timestamp, nonce = int(query.pop("timestamp")), query.pop("nonce")
    assert query["update_time_ge"] == "1763000000"
    assert sign_request(app_secret="as_synth", params=query, timestamp=timestamp, nonce=nonce) == signature
    assert json.loads(request.content)["update_time_ge"] == 1763000000


@pytest.mark.asyncio
async def test_failures_are_classified_without_secrets(monkeypatch):
    _install(monkeypatch, body={"message": "as_synth"}, status=401)
    result = await TikTokProductsPlugin().pull().fetch(_ctx(), cursor=None)
    assert result.error_code == "unauthorized" and "as_synth" not in json.dumps(result.data)
    missing = await TikTokProductsPlugin().pull().fetch(_ctx(credential={}), cursor=None)
    assert missing.error_code == "credential_missing_fields"


def test_products_manifest_claims_no_webhooks_and_no_staging():
    manifest = TikTokProductsPlugin().manifest()
    assert manifest.identity_key == "tiktok.shop.products_read"
    assert manifest.webhooks.supported is False and TikTokProductsPlugin().webhook() is None
    assert manifest.availability.environments.staging is False and manifest.readiness.level == 3


@pytest.mark.asyncio
async def test_a_changed_product_is_a_new_bronze_revision_and_a_reread_is_not(monkeypatch):
    plugin = TikTokProductsPlugin()
    _install(monkeypatch)
    first = (await plugin.pull().fetch(_ctx(), cursor=None)).data.records
    _install(monkeypatch)
    again = (await plugin.pull().fetch(_ctx(), cursor=None)).data.records
    changed_body = json.loads(json.dumps(FIXTURE))
    changed_body["data"]["products"][0]["title"] = "Synthetic Sneaker v2"
    _install(monkeypatch, body=changed_body)
    changed = (await plugin.pull().fetch(_ctx(), cursor=None)).data.records
    by_id = lambda records: {r.provider_record_id: r.idempotency_key for r in records}  # noqa: E731
    assert by_id(first) == by_id(again)
    edited = str(changed_body["data"]["products"][0]["id"])
    assert by_id(changed)[edited] != by_id(first)[edited]
    assert all(r.schema_version == "2" and r.source_account_key == "shop-1" for r in first)
