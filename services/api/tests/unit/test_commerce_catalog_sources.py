"""Commerce 360 catalog sources: providers are authoritative, SDK fills gaps.

* A provider ``commerce.product.updated`` delivery writes an immutable catalog
  product revision (and one offer per variant) with the provider's lineage.
* An SDK ``product_viewed`` event writes a ``source_provider="sdk"`` revision
  only when the catalog has no entry for that product (gap fill, source-reported).
* Readers rank any provider revision above SDK revisions regardless of time.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.events.events import Event, Topic
from shared.integration_contracts.events import make_aether_event

TENANT = "t-cat"


@pytest.fixture(autouse=True)
def _clean_catalog():
    from value.commerce import product_offer_catalog as cat

    cat._LOCAL_PRODUCTS.clear()
    cat._LOCAL_OFFERS.clear()
    yield
    cat._LOCAL_PRODUCTS.clear()
    cat._LOCAL_OFFERS.clear()


def _provider_product_event(product_id="p-1", title="Trail Shoe", status="active", revision="rev-1"):
    canonical = make_aether_event(
        provider_identity="shopify.admin.orders_read",
        event_type="commerce.product.updated",
        event_family="commerce",
        tenant_id=TENANT,
        source_record_id=f"raw-{product_id}-{revision}",
        event_id=revision,
        observed_at="2026-11-20T10:00:00Z",
        data={
            "product_id": product_id,
            "title": title,
            "description": "Light trail running shoe",
            "status": status,
            "variants": [
                {"variant_id": f"{product_id}-v1", "title": "Size 9", "price": {"amount": "120.00", "currency": "USD"}},
            ],
        },
    )
    payload = canonical.model_dump(mode="json")
    payload["source_type"] = "provider"
    payload["source"] = "shopify"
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
    product = await repo.get_product(TENANT, "p-1")
    assert product is not None
    assert product.title == "Trail Shoe"
    assert product.source_provider == "shopify"
    assert product.lifecycle_state == "active"
    assert product.source_revision_id == "rev-1"
    offers, truncated = await repo.list_offers_for_product(TENANT, "p-1")
    assert [o.offer_id for o in offers] == ["p-1-v1"] and truncated is False

    # Replaying the same delivery is idempotent.
    await workers.silver_fact_projector(_provider_product_event())


@pytest.mark.asyncio
async def test_archived_provider_products_are_retired():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    await workers.silver_fact_projector(_provider_product_event(status="archived", revision="rev-2"))
    product = await CommerceProductOfferCatalogRepository().get_product(TENANT, "p-1")
    assert product.lifecycle_state == "retired"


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
    await fill_catalog_gap_from_sdk(_sdk_view(product_id="p-2", name="SDK says otherwise"))
    assert (await repo.get_product(TENANT, "p-2")).source_provider == "shopify"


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
