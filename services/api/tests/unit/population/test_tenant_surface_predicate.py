"""WO-15: Population 360 scopes by tenant surface."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from identity.population.qualification import compile_definition, evaluate
from identity.population.resolvers import tenant_surface_resolver
from repositories.repos import reset_in_memory_stores
from tenancy.surfaces.identity_gate import EntitySurfaceRepository
from tenancy.surfaces.registry import SurfaceRegistry

TENANT = "tenant_surface_population"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
US, EU, APP = "ts_us_example_com", "ts_eu_example_com", "ts_app_example_com"


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


def _registry() -> SurfaceRegistry:
    registry = SurfaceRegistry(TENANT)
    for site in ("us.example.com", "eu.example.com", "app.example.com"):
        registry, sid = registry.propose("sdk_key", site, kind="web_storefront", environment="live",
                                         observed_at=T0)
        registry = registry.confirm(sid)
    return registry


async def _seed():
    index = EntitySurfaceRepository()
    await index.add(TENANT, "both", US)
    await index.add(TENANT, "both", EU)
    await index.add(TENANT, "us_only", US)
    return index


def _definition(ids, match="any"):
    return {"expression": {"kind": "tenant_surface", "tenant_surface_ids": ids, "match": match}}


async def _verdicts(registry, ids, match="any"):
    await _seed()

    async def load(_tenant):
        return registry

    plan = compile_definition(_definition(ids, match))
    results = await evaluate(plan, TENANT, ["both", "us_only", "none"],
                             {"tenant_surface": tenant_surface_resolver(load)})
    return {r.entity_id: r.qualified for r in results}, results


@pytest.mark.asyncio
async def test_entities_active_on_a_surface():
    verdicts, _ = await _verdicts(_registry(), [US])
    assert verdicts == {"both": True, "us_only": True, "none": False}


@pytest.mark.asyncio
async def test_active_on_both_needs_the_pair_allowed_for_aggregate_metric():
    verdicts, results = await _verdicts(_registry(), [US, EU], match="all")
    assert verdicts == {"both": None, "us_only": None, "none": None}
    assert "cross_surface_restricted" in str(results[0].explanation())

    registry = _registry().allow_pair(US, EU, ["aggregate_metric"])
    verdicts, _ = await _verdicts(registry, [US, EU], match="all")
    assert verdicts == {"both": True, "us_only": False, "none": False}


@pytest.mark.asyncio
async def test_a_merged_surface_counts_as_its_target():
    registry = _registry().merge(EU, US)
    verdicts, _ = await _verdicts(registry, [US])
    assert verdicts["both"] is True


@pytest.mark.asyncio
async def test_off_or_unknown_surface_is_unknown_never_false():
    async def off(_tenant):
        return None

    await _seed()
    plan = compile_definition(_definition([US]))
    results = await evaluate(plan, TENANT, ["both"], {"tenant_surface": tenant_surface_resolver(off)})
    assert results[0].qualified is None
    verdicts, _ = await _verdicts(_registry(), ["ts_missing"])
    assert set(verdicts.values()) == {None}


def test_definitions_are_bounded():
    with pytest.raises(Exception):
        compile_definition(_definition([]))
    with pytest.raises(Exception):
        compile_definition(_definition([f"ts_{i}" for i in range(9)]))
