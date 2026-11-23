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


@pytest.mark.asyncio
async def test_a_later_omission_keeps_a_variant_retired_against_a_delayed_snapshot():
    """Snapshots: t1 lists v-b, t2 and t4 omit it, a delayed t3 lists it: t4 wins."""
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await workers.silver_fact_projector(_provider_product_event(variants=["v-a", "v-b"]))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], revision="rev-2", observed_at="2026-11-20T12:00:00Z"))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], revision="rev-4", observed_at="2026-11-20T16:00:00Z"))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a", "v-b"], revision="rev-3", observed_at="2026-11-20T14:00:00Z"))
    offers, _ = await repo.list_offers_for_product(TENANT, _pid("p-1"))
    assert {o.native_id: o.lifecycle_state for o in offers}["v-b"] == "retired"


@pytest.mark.asyncio
async def test_an_out_of_order_omission_is_recorded_for_its_own_interval():
    """Codex #907: snapshots T1 (v-b), T3 (v-b), then a delayed T2 omitting v-b."""
    from datetime import datetime, timezone

    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    repo = CommerceProductOfferCatalogRepository()
    await workers.silver_fact_projector(_provider_product_event(variants=["v-a", "v-b"]))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a", "v-b"], revision="rev-3", observed_at="2026-11-20T16:00:00Z"))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], revision="rev-2", observed_at="2026-11-20T12:00:00Z"))

    t2 = datetime(2026, 11, 20, 13, 0, tzinfo=timezone.utc)
    assert (await repo.get_offer(TENANT, _pid("v-b"), as_of=t2)).lifecycle_state == "retired"
    assert (await repo.get_offer(TENANT, _pid("v-b"))).lifecycle_state == "active"


@pytest.mark.asyncio
async def test_retiring_a_hashed_long_key_offer_keeps_its_native_id():
    """Codex #907: a long account hashes into the key; retirement keeps native_id."""
    from ingestion.ingestion import workers
    from value.commerce.catalog_sources import qualified_catalog_id
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    account = "shop:" + "a" * 195 + ".myshopify.com"
    variant = "v" * 60
    await workers.silver_fact_projector(_provider_product_event(
        variants=[variant, "v-a"], account_id=account))
    await workers.silver_fact_projector(_provider_product_event(
        variants=["v-a"], account_id=account, revision="rev-2", observed_at="2026-11-21T10:00:00Z"))
    offer_id = qualified_catalog_id("shopify", account, variant)
    offer = await CommerceProductOfferCatalogRepository().get_offer(TENANT, offer_id)
    assert offer.lifecycle_state == "retired" and offer.native_id == variant


@pytest.mark.asyncio
async def test_replaying_a_retiring_snapshot_after_the_variant_changed_is_idempotent():
    from ingestion.ingestion import workers
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    await workers.silver_fact_projector(_provider_product_event(variants=["v-a", "v-b"]))
    retiring = _provider_product_event(variants=["v-a"], revision="rev-2", observed_at="2026-11-20T12:00:00Z")
    await workers.silver_fact_projector(retiring)
    # v-b comes back later under a new title, then the retiring snapshot replays.
    back = _provider_product_event(variants=["v-a", "v-b"], revision="rev-3",
                                   observed_at="2026-11-20T14:00:00Z", title="Renamed Shoe")
    await workers.silver_fact_projector(back)
    from value.commerce.catalog_sources import record_provider_product_event

    await record_provider_product_event(retiring.payload)
    offers, _ = await CommerceProductOfferCatalogRepository().list_offers_for_product(TENANT, _pid("p-1"))
    assert {o.native_id: o.lifecycle_state for o in offers}["v-b"] == "active"


@pytest.mark.asyncio
async def test_retirement_covers_more_offers_than_one_page():
    from value.commerce import catalog_sources
    from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

    many = [f"v-{i:04d}" for i in range(7)]
    original = catalog_sources._RETIRE_PAGE
    catalog_sources._RETIRE_PAGE = 3
    try:
        await catalog_sources.record_provider_product_event(_provider_product_event(variants=many).payload)
        await catalog_sources.record_provider_product_event(_provider_product_event(
            variants=[], revision="rev-2", observed_at="2026-11-21T10:00:00Z").payload)
    finally:
        catalog_sources._RETIRE_PAGE = original
    offers, _ = await CommerceProductOfferCatalogRepository().list_offers_for_product(TENANT, _pid("p-1"))
    assert len(offers) == 7 and {o.lifecycle_state for o in offers} == {"retired"}


def test_long_accounts_are_digested_not_truncated():
    from value.commerce.catalog_sources import qualified_catalog_id

    stem = "site:" + "a" * 240
    one = qualified_catalog_id("woocommerce", stem + ".one.example", "42")
    two = qualified_catalog_id("woocommerce", stem + ".two.example", "42")
    assert one != two and len(one) <= 256 and len(two) <= 256
    assert qualified_catalog_id("shopify", SHOP, "42") == f"shopify:{SHOP}:42"


@pytest.mark.asyncio
async def test_backfill_rebuilds_qualified_rows_and_drops_legacy_ones():
    import repositories.repos as repos
    from value.commerce import product_offer_catalog as cat
    from value.commerce.catalog_backfill import backfill_provider_catalog
    from value.commerce.product_offer_catalog import CommerceProductRecord
    from graph.operational_intelligence.models import EvidenceRef

    # A legacy native-keyed provider row, and the stored canonical event behind it.
    await cat.CommerceProductOfferCatalogRepository().record_product(CommerceProductRecord(
        tenant_id=TENANT, product_id="p-1", title="Trail Shoe", lifecycle_state="active",
        observed_at="2026-11-20T10:00:00Z", source_provider="shopify", source_record_id="raw-p-1-rev-1",
        source_revision_id="rev-1", evidence_refs=[EvidenceRef(id="raw-p-1-rev-1", type="event", source="shopify")],
    ))
    store = repos._IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})
    store["backfill-1"] = {"id": "backfill-1", "tenant_id": TENANT, "event_type": "commerce.product.updated",
                           "received_at": "2026-11-20T10:00:01Z", "payload": _provider_product_event().payload}
    try:
        dry = await backfill_provider_catalog(TENANT, dry_run=True)
        assert dry["events_replayed"] == 1 and dry["legacy_rows_removed"] == 0
        result = await backfill_provider_catalog(TENANT)
    finally:
        store.pop("backfill-1", None)
    assert result["events_replayed"] == 1 and result["legacy_rows_removed"] == 1
    repo = cat.CommerceProductOfferCatalogRepository()
    assert await repo.get_product(TENANT, "p-1") is None
    assert (await repo.get_product(TENANT, _pid("p-1"))).title == "Trail Shoe"


@pytest.mark.asyncio
async def test_backfill_hydrates_compacted_events_and_blocks_cleanup_when_one_is_lost(monkeypatch):
    """Codex #907: externalized Bronze payloads are hydrated; an unreadable one
    keeps the tenant's legacy rows (nothing would rebuild them)."""
    import repositories.repos as repos
    from value.commerce import catalog_backfill
    from value.commerce import product_offer_catalog as cat
    from value.commerce.product_offer_catalog import CommerceProductRecord
    from graph.operational_intelligence.models import EvidenceRef

    for pid in ("p-1", "p-2"):
        await cat.CommerceProductOfferCatalogRepository().record_product(CommerceProductRecord(
            tenant_id=TENANT, product_id=pid, title=pid, lifecycle_state="active",
            observed_at="2026-11-20T10:00:00Z", source_provider="shopify",
            source_record_id=f"raw-{pid}", source_revision_id=f"rev-{pid}",
            evidence_refs=[EvidenceRef(id=f"raw-{pid}", type="event", source="shopify")],
        ))
    cold = _provider_product_event(product_id="p-2").payload

    class _Compactor:
        def __init__(self, recoverable):
            self.recoverable = recoverable

        async def read_payload(self, row):
            if not self.recoverable:
                raise KeyError("descriptor missing")
            return cold

    store = repos._IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})
    store["hot"] = {"id": "hot", "tenant_id": TENANT, "event_type": "commerce.product.updated",
                    "received_at": "2026-11-20T10:00:01Z", "payload": _provider_product_event().payload}
    store["cold"] = {"id": "cold", "tenant_id": TENANT, "event_type": "commerce.product.updated",
                     "received_at": "2026-11-20T09:00:00Z", "payload": {},
                     "payload_externalized": True, "payload_descriptor_id": "desc-1"}
    real = catalog_backfill._stored_product_events
    try:
        monkeypatch.setattr(catalog_backfill, "_stored_product_events",
                            lambda tenant_id: real(tenant_id, compactor=_Compactor(False)))
        blocked = await catalog_backfill.backfill_provider_catalog(TENANT)
        assert blocked["tenants_failed"] == [TENANT] and blocked["legacy_rows_removed"] == 0
        repo = cat.CommerceProductOfferCatalogRepository()
        assert await repo.get_product(TENANT, "p-2") is not None  # legacy row kept

        monkeypatch.setattr(catalog_backfill, "_stored_product_events",
                            lambda tenant_id: real(tenant_id, compactor=_Compactor(True)))
        done = await catalog_backfill.backfill_provider_catalog(TENANT)
    finally:
        store.pop("hot", None)
        store.pop("cold", None)
    assert done["events_replayed"] == 2 and done["legacy_rows_removed"] == 2
    assert (await repo.get_product(TENANT, _pid("p-2"))).title == "Trail Shoe"


@pytest.mark.asyncio
async def test_backfill_keeps_legacy_rows_whose_events_expired():
    """Codex #907: a legacy product with no surviving Bronze event is not dropped."""
    import repositories.repos as repos
    from value.commerce import product_offer_catalog as cat
    from value.commerce.catalog_backfill import backfill_provider_catalog
    from value.commerce.product_offer_catalog import CommerceProductRecord
    from graph.operational_intelligence.models import EvidenceRef

    for pid in ("p-1", "p-old"):
        await cat.CommerceProductOfferCatalogRepository().record_product(CommerceProductRecord(
            tenant_id=TENANT, product_id=pid, title=pid, lifecycle_state="active",
            observed_at="2026-11-20T10:00:00Z", source_provider="shopify",
            source_record_id=f"raw-{pid}", source_revision_id=f"rev-{pid}",
            evidence_refs=[EvidenceRef(id=f"raw-{pid}", type="event", source="shopify")],
        ))
    store = repos._IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})
    store["recent"] = {"id": "recent", "tenant_id": TENANT, "event_type": "commerce.product.updated",
                       "received_at": "2026-11-20T10:00:01Z", "payload": _provider_product_event().payload}
    try:
        result = await backfill_provider_catalog(TENANT)
    finally:
        store.pop("recent", None)
    repo = cat.CommerceProductOfferCatalogRepository()
    assert result["legacy_rows_removed"] == 1  # only p-1, which was rebuilt
    assert await repo.get_product(TENANT, "p-1") is None
    assert (await repo.get_product(TENANT, "p-old")).title == "p-old"


class _SilverRows:
    def __init__(self, rows):
        self.rows = rows

    async def query_silver(self, table, filters, limit=None):
        return [r for r in self.rows if all(r.get(k) == v for k, v in filters.items())][:limit]


def _flow_row(subject_id, event_id, kind="product"):
    return {"tenant_id": TENANT, "subject_kind": kind, "subject_id": subject_id,
            "source_event_id": event_id, "source_event_type": "cart_item_added",
            "occurred_at": "2026-11-20T11:00:00Z", "received_at": "2026-11-20T11:00:01Z"}


@pytest.mark.asyncio
async def test_sdk_observations_keyed_by_native_id_reach_the_qualified_product():
    from ingestion.ingestion import workers
    from shared.intelligence_projections.contracts import ProjectionSubject
    from value.commerce.observed_events import RepositoryCommerceObservedEventSource

    await workers.silver_fact_projector(_provider_product_event(product_id="123"))
    source = RepositoryCommerceObservedEventSource(repository=_SilverRows([_flow_row("123", "sdk-evt-1")]))
    result = await source.read(TENANT, ProjectionSubject(kind="product", id=_pid("123")),
                               slot="cart_checkout", as_of="2026-11-22T00:00:00Z", historical=False)
    assert [r["sourceEventId"] for r in result["records"]] == ["sdk-evt-1"]


@pytest.mark.asyncio
async def test_a_native_id_shared_by_two_shops_is_not_aliased():
    from ingestion.ingestion import workers
    from shared.intelligence_projections.contracts import ProjectionSubject
    from value.commerce.observed_events import RepositoryCommerceObservedEventSource

    await workers.silver_fact_projector(_provider_product_event(product_id="123"))
    await workers.silver_fact_projector(_provider_product_event(product_id="123", account_id="shop:other.myshopify.com"))
    source = RepositoryCommerceObservedEventSource(repository=_SilverRows([_flow_row("123", "sdk-evt-1")]))
    result = await source.read(TENANT, ProjectionSubject(kind="product", id=_pid("123")),
                               slot="cart_checkout", as_of="2026-11-22T00:00:00Z", historical=False)
    assert result["records"] == []


@pytest.mark.asyncio
async def test_an_offer_native_id_is_aliased_only_when_unique():
    """Codex #907: offers get the same uniqueness check as products."""
    from ingestion.ingestion import workers
    from shared.intelligence_projections.contracts import ProjectionSubject
    from value.commerce.observed_events import RepositoryCommerceObservedEventSource

    await workers.silver_fact_projector(_provider_product_event(product_id="p-1", variants=["v-9"]))
    source = RepositoryCommerceObservedEventSource(repository=_SilverRows([_flow_row("v-9", "sdk-evt-9", kind="offer")]))
    subject = ProjectionSubject(kind="offer", id=_pid("v-9"))
    result = await source.read(TENANT, subject, slot="cart_checkout",
                               as_of="2026-11-22T00:00:00Z", historical=False)
    assert [r["sourceEventId"] for r in result["records"]] == ["sdk-evt-9"]

    await workers.silver_fact_projector(_provider_product_event(
        product_id="p-2", variants=["v-9"], account_id="shop:other.myshopify.com"))
    result = await source.read(TENANT, subject, slot="cart_checkout",
                               as_of="2026-11-22T00:00:00Z", historical=False)
    assert result["records"] == []


@pytest.mark.asyncio
async def test_backfill_job_is_tenant_invocable_and_scoped_to_the_caller():
    from types import SimpleNamespace

    from value.commerce.catalog_backfill import CATALOG_BACKFILL_JOB_TYPE, register_catalog_backfill_handler
    from workers.jobs.handlers import HANDLER_REGISTRY, TENANT_INVOCABLE

    register_catalog_backfill_handler()
    assert CATALOG_BACKFILL_JOB_TYPE in TENANT_INVOCABLE
    outcome = await HANDLER_REGISTRY[CATALOG_BACKFILL_JOB_TYPE]({"dry_run": True}, SimpleNamespace(tenant_id=TENANT))
    assert outcome.status == "succeeded" and outcome.result["dry_run"] is True
