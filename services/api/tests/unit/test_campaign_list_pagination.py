"""Campaign list pages are complete, gap-free and bound to their filters."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from journeys.campaign import repository as registry_module
from journeys.campaign import routes as campaign_routes
from journeys.campaign.repository import CampaignRegistryRepository
from shared.common.common import BadRequestError


@pytest.fixture(autouse=True)
def _local_registry(monkeypatch):
    saved = dict(registry_module._LOCAL_CAMPAIGNS)
    registry_module._LOCAL_CAMPAIGNS.clear()

    async def _no_pool(self):
        return None

    monkeypatch.setattr(CampaignRegistryRepository, "_acquire_pool", _no_pool)
    yield
    registry_module._LOCAL_CAMPAIGNS.clear()
    registry_module._LOCAL_CAMPAIGNS.update(saved)


def _request(tenant="t-a"):
    return SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(
        tenant_id=tenant, require_permission=lambda permission: None)))


async def _list(cursor=None, limit=50, status=None, channel=None, tenant="t-a"):
    return await campaign_routes.list_campaigns(
        _request(tenant), limit=limit, cursor=cursor, status=status, channel=channel
    )


async def _walk(limit, **filters):
    seen, cursor = [], None
    for _ in range(1000):
        page = await _list(cursor=cursor, limit=limit, **filters)
        seen.extend(row["campaign_id"] for row in page["data"])
        cursor = page["pagination"]["next_cursor"]
        if not cursor:
            return seen
    raise AssertionError("pagination did not terminate")


@pytest.mark.asyncio
async def test_pages_cover_more_than_limit_plus_500_campaigns():
    repo = CampaignRegistryRepository()
    created = [str((await repo.create("t-a", f"C{n}", channel="email"))["campaign_id"]) for n in range(620)]
    seen = await _walk(50)
    assert len(seen) == 620
    assert set(seen) == set(created)


@pytest.mark.asyncio
async def test_equal_timestamps_page_without_gaps():
    repo = CampaignRegistryRepository()
    same = datetime(2026, 11, 1, tzinfo=timezone.utc)
    ids = []
    for n in range(5):
        record = await repo.create("t-a", f"Same {n}", channel="email")
        registry_module._LOCAL_CAMPAIGNS[str(record["campaign_id"])]["created_at"] = same
        ids.append(str(record["campaign_id"]))
    seen = await _walk(2)
    assert sorted(seen) == sorted(ids)
    assert len(seen) == len(set(seen))


@pytest.mark.asyncio
async def test_cursor_bound_to_filters():
    repo = CampaignRegistryRepository()
    for n in range(3):
        await repo.create("t-a", f"E{n}", channel="email")
    page = await _list(limit=1, channel="email")
    cursor = page["pagination"]["next_cursor"]
    assert cursor
    with pytest.raises(BadRequestError):
        await _list(cursor=cursor, limit=1, channel="sms")


@pytest.mark.asyncio
async def test_cursor_bound_to_tenant():
    repo = CampaignRegistryRepository()
    for n in range(3):
        await repo.create("t-a", f"E{n}", channel="email")
    cursor = (await _list(limit=1))["pagination"]["next_cursor"]
    with pytest.raises(BadRequestError):
        await _list(cursor=cursor, limit=1, tenant="t-b")


@pytest.mark.asyncio
async def test_last_page_has_no_cursor():
    repo = CampaignRegistryRepository()
    for n in range(4):
        await repo.create("t-a", f"E{n}", channel="email")
    page = await _list(limit=4)
    assert len(page["data"]) == 4
    assert page["pagination"]["next_cursor"] is None
    assert page["pagination"]["has_more"] is False
