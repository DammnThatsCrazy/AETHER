"""WO-15 step 2f: tenant surfaces in the readiness chain."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tenancy.activation.readiness import ReadinessSources, build_readiness
from tenancy.surfaces.readiness import surfaces_readiness
from tenancy.surfaces.registry import SurfaceRegistry

TENANT = "tenant_surface_readiness"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _registry(confirm=("us.example.com",), propose=("eu.example.com",)) -> SurfaceRegistry:
    registry = SurfaceRegistry(TENANT)
    for site in (*confirm, *propose):
        registry, sid = registry.propose("sdk_key", site, kind="web_storefront", environment="live",
                                         observed_at=T0)
        if site in confirm:
            registry = registry.confirm(sid)
    return registry


def _backfill(registry, *, current=False, checkpoint=None):
    return {"mapping_version": registry.mapping_version, "current": current, "checkpoint": checkpoint}


def test_a_proposed_surface_and_a_stale_backfill_each_name_their_next_action():
    registry = _registry()
    block = surfaces_readiness(registry, _backfill(registry, checkpoint={"mapping_version": "map-old",
                                                                         "state": "complete"}))
    assert block["state"] == "needs_action"
    assert block["registered"] == 1 and block["awaiting_confirmation"] == ["ts_eu_example_com"]
    codes = {b["code"]: b for b in block["blockers"]}
    assert set(codes) == {"surface_awaiting_confirmation", "backfill_not_current"}
    assert "/v1/tenant-surfaces/ts_eu_example_com/confirm" in codes["surface_awaiting_confirmation"]["next_action"]
    assert codes["surface_awaiting_confirmation"]["identifiers"] == ["sdk_key:eu.example.com"]
    assert block["backfill"]["state"] == "not_current"


def test_confirmed_surfaces_with_a_current_backfill_are_ready():
    registry = _registry(propose=())
    block = surfaces_readiness(registry, _backfill(registry, current=True, checkpoint={
        "mapping_version": registry.mapping_version, "state": "complete", "counts": {"corrected": 4}}))
    assert block["state"] == "ready" and block["blockers"] == []
    assert block["backfill"] == {"state": "current", "mapping_version": registry.mapping_version,
                                 "checkpoint_mapping_version": registry.mapping_version, "events_corrected": 4}


def test_a_running_backfill_is_not_a_blocker():
    registry = _registry(propose=())
    block = surfaces_readiness(registry, _backfill(registry, checkpoint={
        "mapping_version": registry.mapping_version, "state": "running"}))
    assert block["backfill"]["state"] == "running" and block["state"] == "ready"


def test_an_empty_registry_says_how_to_start_and_an_unreadable_backfill_is_unknown():
    registry = SurfaceRegistry(TENANT)
    block = surfaces_readiness(registry, None)
    assert [b["code"] for b in block["blockers"]] == ["no_surfaces_registered", "backfill_status_unavailable"]
    assert block["backfill"]["state"] == "unknown"


async def _empty(*_args, **_kwargs):
    return {}


async def _none(*_args, **_kwargs):
    return None


async def _presence(_tenant, refs):
    return {}


def _sources(tenant_surfaces):
    return ReadinessSources(activation=_empty, installations=_none, pipeline=_empty, presence=_presence,
                            tenant_surfaces=tenant_surfaces)


@pytest.mark.asyncio
async def test_the_block_is_added_without_changing_the_chain():
    baseline = await build_readiness(TENANT, _sources(None))
    registry = _registry()

    async def block(_tenant):
        return surfaces_readiness(registry, _backfill(registry))

    with_block = await build_readiness(TENANT, _sources(block))
    assert "tenant_surfaces" not in baseline
    assert with_block["overall"] == baseline["overall"] and with_block["stages"] == baseline["stages"]
    assert "tenant_surfaces:surface_awaiting_confirmation" in with_block["blocking_reasons"]
    assert with_block["tenant_surfaces"]["awaiting_confirmation"] == ["ts_eu_example_com"]

    off = await build_readiness(TENANT, _sources(_none))
    assert "tenant_surfaces" not in off


@pytest.mark.asyncio
async def test_a_failing_block_degrades_to_a_reason():
    async def broken(_tenant):
        raise RuntimeError("down")

    out = await build_readiness(TENANT, _sources(broken))
    assert "source_unavailable:tenant_surfaces:RuntimeError" in out["blocking_reasons"]
    assert "tenant_surfaces" not in out
