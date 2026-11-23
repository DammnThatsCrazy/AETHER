"""Commerce 360 catalog sources: providers are authoritative, SDK fills gaps.

* A provider ``commerce.product.updated`` delivery writes an immutable catalog
  product revision (and one offer per variant) with the provider's lineage.
* An SDK ``product_viewed`` event writes a ``source_provider="sdk"`` revision
  only when the catalog has no entry for that product (gap fill, source-reported).
* Readers rank any provider revision above SDK revisions regardless of time.
* Provider IDs are qualified ``{provider}:{account}:{native_id}``: the same
  native ID from two providers or two accounts never collides, and a snapshot
  that drops a variant retires that offer.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.events.events import Event, Topic
from shared.integration_contracts.events import make_aether_event

TENANT = "t-cat"
SHOP = "shop:trail.myshopify.com"


def _pid(native, provider="shopify", account=SHOP):
    return f"{provider}:{account}:{native}"


@pytest.fixture(autouse=True)
def _clean_catalog():
    from value.commerce import product_offer_catalog as cat

    cat._LOCAL_PRODUCTS.clear()
    cat._LOCAL_OFFERS.clear()
    yield
    cat._LOCAL_PRODUCTS.clear()
    cat._LOCAL_OFFERS.clear()


def _provider_product_event(
    product_id="p-1", title="Trail Shoe", status="active", revision="rev-1",
    variants=None, account_id=SHOP, provider_identity="shopify.admin.orders_read",
    observed_at="2026-11-20T10:00:00Z", variants_complete=None,
):
    if variants is None:
        variants = [f"{product_id}-v1"]
    canonical = make_aether_event(
        provider_identity=provider_identity,
        account_id=account_id,
        event_type="commerce.product.updated",
        event_family="commerce",
        tenant_id=TENANT,
        source_record_id=f"raw-{product_id}-{revision}",
        event_id=revision,
        observed_at=observed_at,
        data={
            "product_id": product_id,
            "title": title,
            "description": "Light trail running shoe",
            "status": status,
            "variants": [
                {"variant_id": v, "title": "Size 9", "price": {"amount": "120.00", "currency": "USD"}}
                for v in variants
            ],
            **({} if variants_complete is None else {"variants_complete": variants_complete}),
        },
    )
    payload = canonical.model_dump(mode="json")
    payload["source_type"] = "provider"
    payload["source"] = provider_identity.split(".")[0]
    return Event(
        topic=Topic.SDK_EVENTS_VALIDATED,
        tenant_id=TENANT,
        source_service="ingestion.outbox_relay",
        payload=payload,
    )


@pytest.mark.asyncio
async def test_provider_product_delivery_writes_product_and_offers():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    await workers.silver_fact_projector(_provider_product_event())
    repo = CommerceProductOfferCatalogRepository()
    product = await repo.get_product(TENANT, _pid("p-1"))
    assert product is not None
    assert product.native_id == "p-1" and product.source_account_id == SHOP
    assert product.title == "Trail Shoe"
    assert product.source_provider == "shopify"
    assert product.lifecycle_state == "active"
    assert product.source_revision_id == "rev-1"
    offers, truncated = await repo.list_offers_for_product(TENANT, _pid("p-1"))
    assert [o.offer_id for o in offers] == [_pid("p-1-v1")] and truncated is False
    assert offers[0].native_id == "p-1-v1"

    # Replaying the same delivery is idempotent.
    await workers.silver_fact_projector(_provider_product_event())


@pytest.mark.asyncio
async def test_archived_provider_products_are_retired():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await workers.silver_fact_projector(_provider_product_event())
    await workers.silver_fact_projector(_provider_product_event(
        status="archived", revision="rev-2", observed_at="2026-11-21T10:00:00Z"))
    product = await repo.get_product(TENANT, _pid("p-1"))
    assert product.lifecycle_state == "retired"
    offers, _ = await repo.list_offers_for_product(TENANT, _pid("p-1"))
    assert [o.lifecycle_state for o in offers] == ["retired"]


def _sdk_view(product_id="p-sdk", name="SDK Mug", message_id="view-1"):
    return {
        "type": "product_viewed",
        "messageId": message_id,
        "timestamp": "2026-11-21T10:00:00Z",
        "context": {"tenantId": TENANT},
        "properties": {"productId": product_id, "name": name, "price": 12, "currency": "USD"},
    }


@pytest.mark.asyncio
async def test_sdk_product_view_fills_only_catalog_gaps():
    from value.commerce.catalog_sources import fill_catalog_gap_from_sdk
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await fill_catalog_gap_from_sdk(_sdk_view())
    sdk_product = await repo.get_product(TENANT, "p-sdk")
    assert sdk_product.source_provider == "sdk"
    assert sdk_product.title == "SDK Mug"
    # A repeated view never raises and never adds a revision.
    await fill_catalog_gap_from_sdk(_sdk_view(message_id="view-2", name="Renamed"))
    assert (await repo.get_product(TENANT, "p-sdk")).title == "SDK Mug"

    # A product the provider already owns is never written from the SDK.
    from ingestion.ingestion import workers

    await workers.silver_fact_projector(_provider_product_event(product_id="p-2"))
    assert await fill_catalog_gap_from_sdk(_sdk_view(product_id="p-2", name="SDK says otherwise")) is False
    assert await repo.get_product(TENANT, "p-2") is None
    assert (await repo.get_product(TENANT, _pid("p-2"))).source_provider == "shopify"


@pytest.mark.asyncio
async def test_provider_revisions_outrank_newer_sdk_revisions():
    from value.commerce.product_offer_catalog import (
        CommerceProductOfferCatalogRepository,
        CommerceProductRecord,
    )
    from graph.operational_intelligence.models import EvidenceRef

    now = datetime.now(timezone.utc)
    repo = CommerceProductOfferCatalogRepository()

    def record(provider: str, revision: str, observed: datetime, title: str):
        return CommerceProductRecord(
            tenant_id=TENANT, product_id="p-rank", title=title, lifecycle_state="active",
            observed_at=observed, source_provider=provider, source_record_id=f"{provider}-rec",
            source_revision_id=revision,
            evidence_refs=[EvidenceRef(id=f"{provider}-rec", type="event", source=provider)],
        )

    await repo.record_product(record("shopify", "r-provider", now - timedelta(days=3), "Provider title"))
    await repo.record_product(record("sdk", "r-sdk", now, "SDK title"))
    assert (await repo.get_product(TENANT, "p-rank")).title == "Provider title"


@pytest.mark.asyncio
async def test_same_native_id_from_two_providers_or_accounts_never_collides():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await workers.silver_fact_projector(_provider_product_event(product_id="123", title="Shopify shoe"))
    await workers.silver_fact_projector(_provider_product_event(
        product_id="123", title="Other shop shoe", account_id="shop:other.myshopify.com"))
    await workers.silver_fact_projector(_provider_product_event(
        product_id="123", title="Stripe plan", account_id="stripe:acct_1",
        provider_identity="stripe.api.payments_read"))

    assert (await repo.get_product(TENANT, _pid("123"))).title == "Shopify shoe"
    assert (await repo.get_product(TENANT, _pid("123", account="shop:other.myshopify.com"))).title == "Other shop shoe"
    stripe = await repo.get_product(TENANT, _pid("123", provider="stripe", account="stripe:acct_1"))
    assert stripe.title == "Stripe plan"
    matches = await repo.find_provider_products_by_native_id(TENANT, "123")
    assert len(matches) == 3


@pytest.mark.asyncio
async def test_variants_dropped_from_a_snapshot_are_retired():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await workers.silver_fact_projector(_provider_product_event(variants=["v-a", "v-b"]))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], revision="rev-2", observed_at="2026-11-21T10:00:00Z"))
    offers, _ = await repo.list_offers_for_product(TENANT, _pid("p-1"))
    states = {o.native_id: o.lifecycle_state for o in offers}
    assert states == {"v-a": "active", "v-b": "retired"}

    # Replaying the newer snapshot is idempotent; an older replay cannot revive v-b.
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], revision="rev-2", observed_at="2026-11-21T10:00:00Z"))
    await workers.silver_fact_projector(_provider_product_event(variants=["v-a", "v-b"]))
    offers, _ = await repo.list_offers_for_product(TENANT, _pid("p-1"))
    assert {o.native_id: o.lifecycle_state for o in offers}["v-b"] == "retired"


@pytest.mark.asyncio
async def test_an_incomplete_variant_list_retires_nothing():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await workers.silver_fact_projector(_provider_product_event(variants=["v-a", "v-b"]))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], revision="rev-2", observed_at="2026-11-21T10:00:00Z",
        variants_complete=False))
    offers, _ = await repo.list_offers_for_product(TENANT, _pid("p-1"))
    assert {o.native_id: o.lifecycle_state for o in offers} == {"v-a": "active", "v-b": "active"}
