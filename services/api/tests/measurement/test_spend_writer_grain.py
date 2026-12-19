"""The spend writer reports real outcomes and keeps ad-level rows distinct."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from journeys.measurement.connectors.writer import (
    CampaignMeasurementWriter,
    ExternalCampaignMetric,
    spend_idempotency_key,
)

DAY = datetime(2026, 11, 3, tzinfo=timezone.utc)


class _Registry:
    async def upsert_external_campaign(self, tenant_id, platform, account_id, campaign_id, **_):
        return {"campaign_id": uuid.uuid5(uuid.NAMESPACE_URL, f"{tenant_id}:{platform}:{campaign_id}")}


class _Spend:
    def __init__(self):
        self.rows: list[dict] = []

    async def upsert(self, row):
        self.rows.append(dict(row))
        return row


def _metric(**overrides) -> ExternalCampaignMetric:
    base = dict(
        platform="meta_ads", external_account_id="act_1", external_campaign_id="c-1",
        period_start=DAY, period_end=DAY + timedelta(days=1),
        spend=Decimal("10.00"), currency="EUR",
    )
    base.update(overrides)
    return ExternalCampaignMetric(**base)


@pytest.mark.asyncio
async def test_metrics_use_labels_and_write_succeeds():
    # The real collector: a ``tags=`` keyword raised after both rows persisted.
    spend = _Spend()
    writer = CampaignMeasurementWriter(_Registry(), spend)
    result = await writer.write_metrics("t-1", "conn-1", [_metric(ad_id="a-1"), _metric(ad_id="a-2")])
    assert result.spend_records_written == 2
    assert result.errors == []
    assert len(spend.rows) == 2


@pytest.mark.asyncio
async def test_two_ads_same_day_get_distinct_keys():
    spend = _Spend()
    writer = CampaignMeasurementWriter(_Registry(), spend)
    await writer.write_metrics("t-1", "conn-1", [
        _metric(ad_id="a-1", source_timezone="America/New_York"),
        _metric(ad_id="a-2", source_timezone="America/New_York"),
    ])
    keys = {row["idempotency_key"] for row in spend.rows}
    assert len(keys) == 2
    assert {row["ad_id"] for row in spend.rows} == {"a-1", "a-2"}
    assert {row["source_timezone"] for row in spend.rows} == {"America/New_York"}


def test_campaign_day_key_unchanged():
    m = _metric()
    legacy = hashlib.sha256(
        f"t-1:{m.platform}:{m.external_account_id}:{m.external_campaign_id}:{m.period_start.isoformat()}".encode()
    ).hexdigest()
    assert spend_idempotency_key("t-1", m) == legacy


def test_each_sub_dimension_changes_the_key():
    base = spend_idempotency_key("t-1", _metric())
    variants = [
        _metric(ad_group_id="g"), _metric(ad_set_id="s"), _metric(ad_id="a"),
        _metric(placement="feed"), _metric(keyword="shoes"),
    ]
    keys = {spend_idempotency_key("t-1", v) for v in variants}
    assert base not in keys and len(keys) == len(variants)


def test_non_utc_campaign_day_key_unchanged():
    """A campaign-day row from a non-UTC account keeps its historical key.

    Adapters already reported source_timezone before the grain change, so a
    timezone in the key would re-key stored rows and double-count spend.
    """
    m = _metric(source_timezone="America/Los_Angeles")
    legacy = hashlib.sha256(
        f"t-1:{m.platform}:{m.external_account_id}:{m.external_campaign_id}:{m.period_start.isoformat()}".encode()
    ).hexdigest()
    assert spend_idempotency_key("t-1", m) == legacy
