"""A containment switch is found however many others are active."""

from __future__ import annotations

import pytest

from governance.kyber.ops.containment import ContainmentSwitch, containment_service

from .conftest import tenant_id

pytestmark = pytest.mark.asyncio

ACT = {"actor_id": "operator-1", "reason": "incident"}


@pytest.fixture
async def behind_many_others():
    """Activate a switch, then 801 newer ones on the same control."""
    repo, added = containment_service._repo, []

    async def bury(**switch):
        first = await containment_service.activate(**switch, **ACT)
        added.append(first.switch_id)
        for _ in range(801):
            other = ContainmentSwitch(
                scope="tenant", target=tenant_id(), control=switch["control"],
                active=True, reason="other", activated_by="operator-1",
            )
            await repo.insert(other.switch_id, other.model_dump())
            added.append(other.switch_id)
        return first

    yield bury
    for switch_id in added:
        await repo.delete(switch_id)


@pytest.mark.parametrize("scope", ["tenant", "global"])
async def test_a_switch_is_found_released_and_not_duplicated(scope, behind_many_others):
    switch = {"scope": scope, "target": tenant_id() if scope == "tenant" else None, "control": "ingestion"}
    first = await behind_many_others(**switch)
    again = await containment_service.activate(**switch, **ACT)
    assert again.switch_id == first.switch_id
    released = await containment_service.deactivate(**switch, **ACT)
    assert released is not None and released.switch_id == first.switch_id


async def test_listing_filters_before_it_limits(behind_many_others):
    tenant = tenant_id()
    first = await behind_many_others(scope="tenant", target=tenant, control="ingestion")
    found = await containment_service.active_switches(scope="tenant", control="ingestion", target=tenant)
    assert [switch.switch_id for switch in found] == [first.switch_id]


@pytest.mark.parametrize("scope", ["tenant", "global"])
async def test_a_paused_tenant_reads_as_paused(scope, behind_many_others):
    tenant = tenant_id()
    await behind_many_others(scope=scope, target=tenant if scope == "tenant" else None, control="ingestion")
    assert await containment_service.is_paused("ingestion", scope="tenant", target=tenant)


async def test_a_pause_does_not_reach_another_tenant(behind_many_others):
    await behind_many_others(scope="tenant", target=tenant_id(), control="ingestion")
    assert not await containment_service.is_paused("ingestion", scope="tenant", target=tenant_id())
    assert not await containment_service.is_paused("ingestion", scope="global")

async def test_the_console_lists_and_counts_every_active_switch(behind_many_others):
    first = await behind_many_others(scope="tenant", target=tenant_id(), control="ingestion")
    state = await containment_service.describe()
    assert first.switch_id in {switch["switch_id"] for switch in state["switches"]}
    assert state["active_count"] == len(state["switches"]) >= 802
