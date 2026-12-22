"""commerce_order_ref end to end: SDK order events and provider orders.

Commerce 360 purchase/value and Value 360's commerce link join on
``canonical_activity.commerce_order_ref``. The SDK carries it as the
``commerceOrderRef`` property on order events (revenue projector → Silver →
canonical activity). Provider ``commerce.order.*`` deliveries are projected
into ``silver_revenue_facts`` as the authoritative order record with the same
reference, but emit no canonical activity: the SDK event owns the activity
(ADR-C4, one real-world event → one activity), so an order is never counted
twice.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from shared.events.events import Event, Topic
from shared.integration_contracts.events import make_aether_event

REF = "shopify:shop-1.myshopify.com:9000100001"


def _sdk_order(props: dict) -> dict:
    return {
        "type": "order_completed",
        "messageId": "sdk-order-1",
        "userId": "user-1",
        "timestamp": "2026-11-22T10:00:00Z",
        "context": {"tenantId": "t-1"},
        "properties": {"revenue": 42.5, "currency": "USD", **props},
    }


def test_revenue_projector_carries_a_valid_commerce_order_ref():
    from ingestion.silver.projectors.revenue_projector import RevenueProjector

    row = RevenueProjector().project(_sdk_order({"commerceOrderRef": REF})).rows[0]
    assert row["commerce_order_ref"] == REF
    assert RevenueProjector().project(_sdk_order({})).rows[0]["commerce_order_ref"] is None
    bad = RevenueProjector().project(_sdk_order({"commerceOrderRef": "bad\x00ref"})).rows[0]
    assert bad["commerce_order_ref"] is None
    long_ref = RevenueProjector().project(_sdk_order({"commerceOrderRef": "x" * 513})).rows[0]
    assert long_ref["commerce_order_ref"] is None


def test_sdk_order_ref_reaches_canonical_activity():
    from ingestion.silver.projectors.revenue_projector import RevenueProjector
    from journeys.measurement.silver_adapters import adapt_from_silver

    row = RevenueProjector().project(_sdk_order({"commerceOrderRef": REF})).rows[0]
    activity = adapt_from_silver("silver_revenue_facts", row)
    assert activity["commerce_order_ref"] == REF
    assert activity["profile_id"] == "user-1"


def _provider_payload(event_type: str, *, total: str = "42.50", ref: str = REF) -> dict:
    canonical = make_aether_event(
        provider_identity="shopify.admin.orders_read",
        event_type=event_type,
        event_family="commerce",
        tenant_id="t-1",
        source_record_id=f"raw-{event_type}",
        data={
            "order_id": "9000100001",
            "status": event_type.rsplit(".", 1)[-1],
            "currency": "USD",
            "total": {"amount": total, "currency": "USD"},
            "created_at": "2026-11-22T10:00:00Z",
        },
        context={"commerce_order_ref": ref},
    )
    payload = canonical.model_dump(mode="json")
    payload["source_type"] = "provider"
    payload["source"] = "shopify"
    return payload


@pytest.mark.parametrize(
    "event_type,revenue_type",
    [
        ("commerce.order.created", "order_completed"),
        ("commerce.order.updated", "order_completed"),
        ("commerce.order.paid", "order_completed"),
        ("commerce.order.cancelled", "order_cancelled"),
        ("commerce.order.refunded", "order_refunded"),
    ],
)
def test_provider_order_projects_to_revenue_with_stable_identity(event_type, revenue_type):
    from ingestion.silver.projectors.provider_commerce_order_projector import (
        ProviderCommerceOrderProjector,
    )

    result = ProviderCommerceOrderProjector().project(_provider_payload(event_type))
    assert result.table == "silver_revenue_facts"
    row = result.rows[0]
    assert row["revenue_type"] == revenue_type
    assert row["commerce_order_ref"] == REF
    assert Decimal(str(row["amount"])) == Decimal("42.50")
    assert row["currency"] == "USD"
    assert row["tenant_id"] == "t-1"
    # Snapshot updates of the same order share the created row's identity, so
    # repeated provider snapshots never add revenue.
    assert row["idempotency_key"] == f"provider-order:t-1:{REF}:{revenue_type}"
    assert row["source_event_type"] == event_type
    assert row["payload"]["provider"] == "shopify"


def test_provider_projector_ignores_non_order_events_and_missing_refs():
    from ingestion.silver.projectors.provider_commerce_order_projector import (
        ProviderCommerceOrderProjector,
    )

    projector = ProviderCommerceOrderProjector()
    assert projector.project(_provider_payload("commerce.product.updated")) is None
    assert projector.project(_provider_payload("commerce.order.created", ref="")) is None


@pytest.mark.asyncio
async def test_silver_worker_projects_provider_orders_without_emitting_activity(monkeypatch):
    from ingestion.ingestion import workers
    from ingestion.silver import writer
    from journeys.measurement.repositories.activity_repo import ActivityRepository

    writer.reset_local_tables()
    upserts: list[dict] = []

    async def record(self, activity):
        upserts.append(activity)

    monkeypatch.setattr(ActivityRepository, "upsert", record)
    order = Event(
        topic=Topic.SDK_EVENTS_VALIDATED,
        tenant_id="t-1",
        source_service="ingestion.outbox_relay",
        payload=_provider_payload("commerce.order.created"),
    )
    await workers.silver_fact_projector(order)
    rows = list(writer._local_tables.get("silver_revenue_facts", {}).values())
    assert [r["commerce_order_ref"] for r in rows] == [REF]
    assert upserts == []

    # Other provider events stay deferred from SDK projections.
    writer.reset_local_tables()
    product = Event(
        topic=Topic.SDK_EVENTS_VALIDATED,
        tenant_id="t-1",
        source_service="ingestion.outbox_relay",
        payload=_provider_payload("commerce.product.updated"),
    )
    await workers.silver_fact_projector(product)
    assert not writer._local_tables.get("silver_revenue_facts")


def test_tiktok_orders_carry_the_stable_commerce_order_ref():
    from shared.integration_contracts.events import make_raw_record
    from connectors.providers.tiktok.normalizer import TikTokOrderNormalizer

    raw = make_raw_record(
        provider_identity="tiktok.shop.orders_read",
        provider_record_id="5770001",
        provider_record_type="order",
        provider_occurred_at="1763805600",
        payload={
            "order_id": "5770001", "order_status": "AWAITING_SHIPMENT",
            "create_time": 1763805600, "update_time": 1763805600, "currency": "USD",
            "payment": {"total_amount": {"amount": "58.00", "currency": "USD"}},
        },
        acquisition_mode="webhook",
        tenant_id="t-1",
        account_id="shop:seed-shop",
    )
    events = TikTokOrderNormalizer().normalize(raw).events
    assert events and events[0].context["commerce_order_ref"] == "tiktok:shop:seed-shop:5770001"


def test_tiktok_reads_multi_credentials_and_config_shop_id():
    """The credential platform stores TikTok secrets as a MultiCredential of
    named api_key components; shop_id is non-secret and may live in config."""
    from types import SimpleNamespace

    from connectors.providers.tiktok.auth import _credential_dict
    from shared.credentials.types import from_plaintext_dict

    multi = from_plaintext_dict({"type": "multi", "credentials": {
        "app_key": {"type": "api_key", "api_key": "k"},
        "app_secret": {"type": "api_key", "api_key": "s"},
        "shop_id": {"type": "api_key", "api_key": "shop-9"},
    }})
    assert _credential_dict(SimpleNamespace(credential=multi, config={})) == {
        "app_key": "k", "app_secret": "s", "shop_id": "shop-9",
    }
    secrets_only = from_plaintext_dict({"type": "multi", "credentials": {
        "app_key": {"type": "api_key", "api_key": "k"},
        "app_secret": {"type": "api_key", "api_key": "s"},
    }})
    assert _credential_dict(SimpleNamespace(credential=secrets_only, config={"shop_id": "shop-7"}))["shop_id"] == "shop-7"
