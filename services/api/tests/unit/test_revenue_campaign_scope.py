"""WO-08: a revenue event's canonical campaign scope is server-validated.

An ``order_completed`` that names its canonical Aether campaign carries that
campaign onto its Silver revenue row and canonical commerce activity only after
the CampaignResolver confirms the UUID for this tenant. UTMs alone, conflicting
claims, unknown campaigns and client-supplied validation keys never scope it.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest

from ingestion.silver import dispatcher as dispatcher_module
from ingestion.silver.dispatcher import VALIDATED_REVENUE_CAMPAIGN_KEY, _validate_revenue_campaign
from ingestion.silver.projectors import RevenueProjector
from journeys.measurement.silver_adapters import adapt_revenue

CAMPAIGN = "6f1d2c3b-4a5e-4f60-8a7b-9c0d1e2f3a4b"


def _event(**context) -> dict:
    return {
        "type": "order_completed",
        "messageId": "evt-1",
        "userId": "buyer-1",
        "timestamp": "2026-11-24T09:03:00Z",
        "properties": {"orderId": "o-1", "revenue": "42.50", "currency": "USD",
                       "commerceOrderRef": "shopify:shop:x.myshopify.com:1"},
        "context": {"tenantId": "tenant-a", **context},
    }


class _Resolver:
    calls: list[dict] = []
    known = {CAMPAIGN}

    async def resolve_one(self, tenant_id, *, canonical_campaign_id=None, **kwargs):
        _Resolver.calls.append({"tenant_id": tenant_id, "id": canonical_campaign_id, **kwargs})
        if canonical_campaign_id in self.known:
            return SimpleNamespace(status="resolved", method="canonical_uuid",
                                   campaign_id=UUID(canonical_campaign_id))
        return SimpleNamespace(status="invalid", method=None, campaign_id=None)


@pytest.fixture(autouse=True)
def _resolver(monkeypatch):
    import journeys.campaign.resolver as resolver_module

    _Resolver.calls = []
    monkeypatch.setattr(resolver_module, "CampaignResolver", _Resolver)


@pytest.mark.asyncio
async def test_validated_canonical_campaign_reaches_revenue_row_and_activity():
    event = _event(campaign={"canonicalCampaignId": CAMPAIGN},
                   acquisitionEvidence={"canonicalCampaignId": CAMPAIGN})
    await _validate_revenue_campaign(event, [RevenueProjector()])

    assert event[VALIDATED_REVENUE_CAMPAIGN_KEY] == CAMPAIGN
    assert _Resolver.calls == [{"tenant_id": "tenant-a", "id": CAMPAIGN,
                                "create_review_on_failure": False}]
    row = RevenueProjector().project(event).rows[0]
    assert row["campaign_id"] == CAMPAIGN
    assert row["commerce_order_ref"] == "shopify:shop:x.myshopify.com:1"
    activity = adapt_revenue(row)
    assert activity["campaign_id"] == CAMPAIGN
    assert activity["activity_family"] == "commerce"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "context",
    [
        {},  # no campaign claim
        {"campaign": {"campaign": "spring", "source": "newsletter"}},  # UTMs only
        {"campaign": {"canonicalCampaignId": "7a1d2c3b-4a5e-4f60-8a7b-9c0d1e2f3a4b"}},  # unknown
        {"campaign": {"canonicalCampaignId": CAMPAIGN},
         "acquisitionEvidence": {"canonicalCampaignId": "7a1d2c3b-4a5e-4f60-8a7b-9c0d1e2f3a4b"}},
    ],
)
async def test_unvalidated_claims_never_scope_an_order(context):
    event = _event(**context)
    event[VALIDATED_REVENUE_CAMPAIGN_KEY] = CAMPAIGN  # client-supplied: discarded
    await _validate_revenue_campaign(event, [RevenueProjector()])

    assert VALIDATED_REVENUE_CAMPAIGN_KEY not in event
    assert RevenueProjector().project(event).rows[0]["campaign_id"] is None


@pytest.mark.asyncio
async def test_non_revenue_events_are_not_validated():
    event = _event(campaign={"canonicalCampaignId": CAMPAIGN})
    await _validate_revenue_campaign(event, [])
    assert VALIDATED_REVENUE_CAMPAIGN_KEY not in event
    assert _Resolver.calls == []


def test_dispatcher_runs_validation_before_projectors():
    import inspect

    source = inspect.getsource(dispatcher_module.SilverDispatcher.project_with_outcome)
    assert source.index("_validate_revenue_campaign") < source.index("for projector in projectors")
