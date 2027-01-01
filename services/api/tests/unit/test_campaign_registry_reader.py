"""Former legacy-campaign-store readers read the canonical registry.

The legacy JSONB ``repositories.repos.CampaignRepository`` is retired after the
verified migration; every remaining reader goes through
``journeys.campaign.registry_reader``.
"""

from __future__ import annotations

import ast
import uuid
from pathlib import Path

import pytest

from journeys.campaign import repository as registry_module
from journeys.campaign.registry_reader import CampaignRegistryReader
from journeys.campaign.repository import CampaignRegistryRepository

BACKEND = Path(__file__).resolve().parents[2]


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


async def _make(tenant="t-a", name="Spring", **kwargs):
    return await CampaignRegistryRepository().create(
        tenant, name, channel="email", properties={"utm_params": {"utm_source": "x"}, "team": "growth"},
        **kwargs,
    )


@pytest.mark.asyncio
async def test_reader_scopes_reads_and_hides_archived_campaigns():
    row = await _make()
    other = await _make(tenant="t-b", name="Other")
    reader = CampaignRegistryReader()

    view = await reader.find_by_id(str(row["campaign_id"]), tenant_id="t-a")
    assert view["name"] == "Spring" and view["utm_params"] == {"utm_source": "x"}
    assert view["team"] == "growth"  # flat like the legacy rows
    assert await reader.find_by_id(str(row["campaign_id"]), tenant_id="t-b") is None
    # Tenant-less lookup reports the owner so callers can detect foreign ids.
    assert (await reader.find_by_id(str(other["campaign_id"])))["tenant_id"] == "t-b"
    assert await reader.find_by_id("not-a-uuid") is None

    assert [c["name"] for c in await reader.find_many(filters={"tenant_id": "t-a"})] == ["Spring"]
    assert await reader.find_many(filters={}) == []
    assert await reader.count({"tenant_id": "t-a"}) == 1

    assert await reader.delete(str(row["campaign_id"])) is True
    assert await reader.find_by_id(str(row["campaign_id"]), tenant_id="t-a") is None
    assert await reader.find_many(filters={"tenant_id": "t-a"}) == []


@pytest.mark.asyncio
async def test_reader_insert_keeps_the_given_id_and_seed_provenance():
    reader = CampaignRegistryReader()
    campaign_id = str(uuid.uuid4())
    await reader.insert(campaign_id, {
        "tenant_id": "t-a", "name": "Seeded", "status": "active", "channel": "email",
        "data_origin": "synthetic_seed", "seed_provenance": {"seed_namespace": "demo"},
    })
    view = await reader.find_by_id(campaign_id)
    assert view["campaign_id"] == campaign_id
    assert view["data_origin"] == "synthetic_seed"
    assert view["seed_provenance"] == {"seed_namespace": "demo"}


@pytest.mark.asyncio
async def test_seed_reset_seed_restores_the_archived_campaign(monkeypatch):
    # Reset archives the seeded campaign; reseeding derives the same id. The
    # archived row still holds the primary key, so insert restores it rather
    # than inserting over it (a plain INSERT fails in PostgreSQL).
    reader = CampaignRegistryReader()
    campaign_id = str(uuid.uuid4())
    record = {"tenant_id": "t-a", "name": "Seeded", "status": "active", "channel": "email"}
    await reader.insert(campaign_id, record)
    assert await reader.delete(campaign_id) is True
    assert await reader.find_by_id(campaign_id, tenant_id="t-a") is None

    async def _no_create(*_args, **_kwargs):
        raise AssertionError("reseed must restore the archived row, not insert a duplicate key")

    monkeypatch.setattr(CampaignRegistryRepository, "create", _no_create)
    await reader.insert(campaign_id, record)
    assert (await reader.find_by_id(campaign_id, tenant_id="t-a"))["name"] == "Seeded"
    with pytest.raises(ValueError):
        await reader.insert(campaign_id, {**record, "tenant_id": "t-b"})


@pytest.mark.asyncio
async def test_command_center_campaign_movement_reads_the_registry():
    from governance.command_center.service import CommandCenterService

    await _make()
    service = CommandCenterService.__new__(CommandCenterService)
    state, campaigns = await service._build_campaign_movement("t-a")
    assert state.value == "live"
    assert [c["name"] for c in campaigns] == ["Spring"]


@pytest.mark.asyncio
async def test_mobile_campaign_lookup_reads_the_registry():
    from ingestion.mobile.projections import MobileProjectionService

    row = await _make()
    service = MobileProjectionService.__new__(MobileProjectionService)
    service._campaign_repo = None
    campaign = await service._find_campaign(str(row["campaign_id"]))
    assert campaign["tenant_id"] == "t-a" and campaign["name"] == "Spring"


@pytest.mark.asyncio
async def test_semantic_resolution_detects_a_campaign_owned_by_another_tenant():
    from intelligence.semantic_intelligence.resolution import SemanticSubjectResolver

    row = await _make(tenant="t-b")
    resolver = SemanticSubjectResolver()
    assert await resolver._belongs_to_other_tenant(str(row["campaign_id"]), "t-a") is True
    assert await resolver._belongs_to_other_tenant(str(row["campaign_id"]), "t-b") is False


def test_no_reader_imports_the_legacy_campaign_repository():
    """Only the migration may still read the legacy JSONB store."""
    offenders = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests/", "alembic/")) or rel in {
            "repositories/repos.py", "journeys/campaign/legacy_migration.py",
        }:
            continue
        try:
            source = path.read_text(encoding="utf-8")
            if "CampaignRepository" not in source:  # an import must name it, so most files need no parse
                continue
            tree = ast.parse(source)
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "repositories.repos":
                if any(alias.name == "CampaignRepository" for alias in node.names):
                    offenders.append(rel)
    assert offenders == []


@pytest.mark.asyncio
async def test_channel_filter_applies_before_the_limit():
    # The campaigns route filters by channel; the predicate must be part of the
    # registry query so an older matching campaign is not cut by the limit.
    repo = CampaignRegistryRepository()
    await repo.create("t-a", "Old SMS", channel="sms")
    for n in range(3):
        await repo.create("t-a", f"Email {n}", channel="email")
    rows = await repo.list_campaigns("t-a", channel="sms", limit=1)
    assert [row["name"] for row in rows] == ["Old SMS"]
