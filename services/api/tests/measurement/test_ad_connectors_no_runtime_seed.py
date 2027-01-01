"""Ad connectors never seed provider records or report local mock health."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from journeys.measurement.connectors.google_ads import GoogleAdsConnector
from journeys.measurement.connectors.linkedin_ads import LinkedInAdsConnector
from journeys.measurement.connectors.meta_ads import MetaAdsConnector
from journeys.measurement.connectors.microsoft_ads import MicrosoftAdsConnector
from journeys.measurement.connectors.reddit_ads import RedditAdsConnector
from journeys.measurement.connectors.tiktok_ads import TikTokAdsConnector
from journeys.measurement.connectors.x_ads import XAdsConnector
from shared.logger.logger import metrics

@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("connector_type", "uses_datetime"),
    [
        (GoogleAdsConnector, True),
        (MetaAdsConnector, True),
        (TikTokAdsConnector, True),
        (XAdsConnector, False),
        (RedditAdsConnector, False),
        (LinkedInAdsConnector, False),
        (MicrosoftAdsConnector, False),
    ],
)
async def test_missing_credentials_are_unavailable_not_seeded(
    connector_type, uses_datetime, monkeypatch
):
    monkeypatch.setenv("AETHER_ENV", "local")
    connector = connector_type("connector-1", "tenant-1", {}, {})
    start = (
        datetime(2026, 1, 1, tzinfo=timezone.utc)
        if uses_datetime
        else date(2026, 1, 1)
    )
    end = (
        datetime(2026, 1, 2, tzinfo=timezone.utc)
        if uses_datetime
        else date(2026, 1, 2)
    )

    failed = {"platform": connector.connector_type, "status": "error"}
    before = metrics.get_counter("campaign_source_sync_total", failed)
    result = await connector.backfill(start, end)
    # CampaignSourceSyncFailed watches this exact label.
    assert metrics.get_counter("campaign_source_sync_total", failed) == before + 1
    health = await connector.health_check()

    assert result.spend_records_written == 0
    assert result.errors
    assert health.healthy is False


@pytest.mark.parametrize(
    "module_source",
    [
        GoogleAdsConnector,
        MetaAdsConnector,
        TikTokAdsConnector,
        XAdsConnector,
        RedditAdsConnector,
        LinkedInAdsConnector,
        MicrosoftAdsConnector,
    ],
)
def test_connector_source_has_no_runtime_seed_factory(module_source):
    import inspect

    source = inspect.getsource(module_source)
    assert "_mock_backfill" not in source
    assert "mock mode" not in source
    assert "Mock Campaign" not in source


_ALL_AD_CONNECTORS = [
    (GoogleAdsConnector, True),
    (MetaAdsConnector, True),
    (TikTokAdsConnector, True),
    (XAdsConnector, False),
    (RedditAdsConnector, False),
    (LinkedInAdsConnector, False),
    (MicrosoftAdsConnector, False),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("connector_type", "uses_datetime"), _ALL_AD_CONNECTORS)
async def test_failed_sync_keeps_cursor(connector_type, uses_datetime, monkeypatch):
    # A sync that errored must hand back the cursor it started from, so the
    # next run retries the same window instead of skipping it.
    monkeypatch.setenv("AETHER_ENV", "local")
    prior = {"last_sync_date": "2026-01-01"}
    connector = connector_type("connector-1", "tenant-1", {}, dict(prior))
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) if uses_datetime else date(2026, 1, 1)
    end = datetime(2026, 1, 2, tzinfo=timezone.utc) if uses_datetime else date(2026, 1, 2)

    result = await connector.backfill(start, end)

    assert result.errors
    assert result.cursor_state == prior


@pytest.mark.asyncio
async def test_partial_failure_keeps_cursor():
    # Rows were written but one failed: the window is not complete.
    from types import SimpleNamespace

    from journeys.measurement.connectors.writer import WriteResult

    prior = {"last_sync_date": "2026-01-01"}
    connector = GoogleAdsConnector("connector-1", "tenant-1", {"customer_id": "1"}, dict(prior))

    async def _client():
        return object()

    async def _rows(client, start, end):
        return [{"campaign_id": 1, "campaign_name": "a", "date": "2026-01-01", "impressions": 1,
                 "clicks": 0, "cost_micros": 1, "currency": "USD", "time_zone": "UTC"}]

    class _Writer:
        async def write_metrics(self, *args, **kwargs):
            return WriteResult(spend_records_written=1, errors=["page 3 failed"])

    connector._get_client = _client
    connector._fetch_campaign_spend = _rows
    connector._writer = _Writer()
    result = await connector.backfill(
        datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 1, 2, tzinfo=timezone.utc)
    )
    assert result.errors == ["page 3 failed"]
    assert result.cursor_state == prior


@pytest.mark.asyncio
async def test_successful_sync_advances_cursor():
    from journeys.measurement.connectors.writer import WriteResult

    connector = GoogleAdsConnector("connector-1", "tenant-1", {"customer_id": "1"},
                                   {"last_sync_date": "2026-01-01"})

    async def _client():
        return object()

    async def _rows(client, start, end):
        return []

    class _Writer:
        async def write_metrics(self, *args, **kwargs):
            return WriteResult()

    connector._get_client = _client
    connector._fetch_campaign_spend = _rows
    connector._writer = _Writer()
    result = await connector.backfill(
        datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 1, 2, tzinfo=timezone.utc)
    )
    assert result.errors == []
    assert result.cursor_state == {"last_sync_date": "2026-01-02"}


@pytest.mark.asyncio
@pytest.mark.parametrize(("connector_type", "uses_datetime"), _ALL_AD_CONNECTORS)
async def test_incremental_window_is_bounded(connector_type, uses_datetime, monkeypatch):
    # A cursor held by repeated failures must not make each run fetch a larger
    # range: the window is capped and advances in chunks once syncs succeed.
    from datetime import timedelta

    from journeys.measurement.connectors.base import MAX_INCREMENTAL_WINDOW_DAYS

    seen: list[tuple] = []

    async def _capture(start, end):
        seen.append((start, end))
        return connector._sync_result()

    old = (date.today() - timedelta(days=200)).isoformat()
    connector = connector_type("connector-1", "tenant-1", {}, {"last_sync_date": old})
    monkeypatch.setattr(connector, "backfill", _capture)
    await connector.sync_incremental({"last_sync_date": old})

    start, end = seen[0]
    if uses_datetime:
        start, end = start.date(), end.date()
    assert (end - start).days + 1 <= MAX_INCREMENTAL_WINDOW_DAYS
    assert start < date.today() - timedelta(days=150)
