"""Kyber's stops, of every tenant or of one, are lifted only by Kyber."""

from __future__ import annotations

import asyncio

import pytest

from actions.agent.routes import (
    KillSwitchAction,
    ObjectiveSubmission,
    _runtime_repo,
    agent_status,
    controller_health,
    submit_objective,
    toggle_kill_switch,
)
from governance.kyber.ops import dispatch, verification
from governance.kyber.ops.containment import containment_service
from governance.kyber.ops.contracts import CommandRequest
from governance.kyber.ops.registry import COMMAND_REGISTRY
from shared.common.common import BadRequestError, ConflictError

from .conftest import FakeRequest, tenant_id

pytestmark = pytest.mark.asyncio

SPEC = COMMAND_REGISTRY["activate_kill_switch"]
FLEET = {"scope": "global", "target": None, "control": "agent_runtime"}


@pytest.fixture(autouse=True)
async def released_afterwards():
    """The fleet stop is process-wide, so it must never outlive a test here."""
    yield
    await containment_service.deactivate(**FLEET, actor_id="operator-1", reason="test over")
    await _runtime_repo.set_kyber_kill_switch("*", False, "operator-1", "test over", "")
    dispatch.reset_handler_instances()


def _command(*tenants: str, **metadata) -> CommandRequest:
    return CommandRequest(
        command_type="activate_kill_switch", requested_by="operator-1",
        reason="agent loop at Acme", action_class=5, idempotency_key=tenant_id(),
        tenant_ids=list(tenants), metadata=metadata,
    )


async def _stopped(tenant: str) -> bool:
    return (await _runtime_repo.get_kill_switch(tenant))["enabled"]


async def _release(**switch):
    return await containment_service.deactivate(
        **{**FLEET, **switch}, actor_id="operator-2", reason="recovered")


async def test_the_fleet_command_stops_every_tenant():
    execution = await dispatch.execute(_command(), SPEC)
    assert execution.error is None
    for tenant in (tenant_id(), tenant_id()):
        with pytest.raises(ConflictError):
            await submit_objective(ObjectiveSubmission(goal="Blocked"), FakeRequest(tenant))


async def test_the_fleet_command_is_confirmed_by_what_a_tenant_reads():
    command = _command()
    execution = await dispatch.execute(command, SPEC)
    context = verification.VerificationContext(command=command, spec=SPEC, execution=execution)
    for check in (verification.kill_switch_engaged, verification.containment_switch_active):
        result = await check(context)
        assert result.outcome == verification.PASSED, result


async def test_releasing_the_fleet_switch_starts_every_tenant_again():
    await dispatch.execute(_command(), SPEC)
    assert await _release() is not None
    assert await _stopped(tenant_id()) is False


async def test_the_switch_on_the_containment_page_stops_the_fleet_too():
    await containment_service.activate(**FLEET, actor_id="operator-1", reason="incident")
    assert await _stopped(tenant_id()) is True


async def test_a_tenants_own_stop_outlives_the_fleet_release():
    tenant = tenant_id()
    await toggle_kill_switch(KillSwitchAction(action="engage", reason="ours"), FakeRequest(tenant))
    await dispatch.execute(_command(), SPEC)
    await _release()
    state = await _runtime_repo.get_kill_switch(tenant)
    assert state["enabled"] is True and state["reason"] == "ours"


async def test_a_tenant_cannot_release_the_fleet_stop_and_is_told_so():
    await dispatch.execute(_command(), SPEC)
    tenant = tenant_id()
    result = await toggle_kill_switch(KillSwitchAction(action="release"), FakeRequest(tenant))
    assert result["data"]["kill_switch"] is True
    assert result["data"]["state"]["scope"] == "fleet"
    assert await _stopped(tenant) is True


async def test_a_tenant_sees_the_fleet_stop_but_not_who_or_why():
    await dispatch.execute(_command(), SPEC)
    request = FakeRequest(tenant_id())
    for response in (await controller_health(request), await agent_status(request)):
        assert "operator-1" not in str(response) and "Acme" not in str(response)
    state = (await controller_health(request))["data"]["kill_switch"]
    assert state["enabled"] is True and state["scope"] == "fleet" and "every tenant" in state["reason"]


async def test_stopping_one_tenant_leaves_the_others_running():
    stopped, running = tenant_id(), tenant_id()
    command = _command(stopped)
    execution = await dispatch.execute(command, SPEC)
    assert await _stopped(stopped) is True
    assert await _stopped(running) is False
    assert not await containment_service.active_switches(scope="global", control="agent_runtime")
    result = await verification.containment_switch_active(
        verification.VerificationContext(command=command, spec=SPEC, execution=execution))
    assert result.outcome == verification.PASSED
    assert await _release(scope="tenant", target=stopped) is not None
    assert await _stopped(stopped) is False


def _switch(tenant: str) -> dict:
    return {"scope": "tenant", "target": tenant, "control": "agent_runtime"}


async def _stop_from_containment(tenant: str) -> None:
    await containment_service.activate(**_switch(tenant), actor_id="operator-1", reason="agent loop at Acme")


async def _stop_by_command(tenant: str) -> None:
    assert (await dispatch.execute(_command(tenant), SPEC)).error is None


KYBER_STOPS = pytest.mark.parametrize("stop", [_stop_from_containment, _stop_by_command])


@KYBER_STOPS
@pytest.mark.parametrize("own_first", [True, False, None])
async def test_a_tenant_cannot_release_the_stop_kyber_put_on_it(stop, own_first):
    """Not even by engaging its own stop, before or after, and releasing that."""
    tenant = tenant_id()
    engage = KillSwitchAction(action="engage", reason="ours")
    if own_first is True:
        await toggle_kill_switch(engage, FakeRequest(tenant))
    await stop(tenant)
    if own_first is False:
        await toggle_kill_switch(engage, FakeRequest(tenant))
    result = await toggle_kill_switch(KillSwitchAction(action="release"), FakeRequest(tenant))
    assert result["data"]["kill_switch"] is True
    assert result["data"]["state"]["scope"] == "kyber"
    with pytest.raises(ConflictError):
        await submit_objective(ObjectiveSubmission(goal="Blocked"), FakeRequest(tenant))
    await _release(**_switch(tenant))
    assert await _stopped(tenant) is False


@KYBER_STOPS
async def test_kyber_releasing_its_stop_leaves_the_tenants_own(stop):
    tenant = tenant_id()
    await toggle_kill_switch(KillSwitchAction(action="engage", reason="ours"), FakeRequest(tenant))
    await stop(tenant)
    await _release(**_switch(tenant))
    state = await _runtime_repo.get_kill_switch(tenant)
    assert state["enabled"] is True and state["reason"] == "ours"


@KYBER_STOPS
async def test_a_tenant_sees_the_stop_on_it_but_not_who_or_why(stop):
    tenant = tenant_id()
    await stop(tenant)
    seen = str((await controller_health(FakeRequest(tenant)))["data"]["kill_switch"])
    seen += str(await _runtime_repo.events_for_tenant(tenant))
    assert "Kyber operator" in seen and "kill_switch.engaged" in seen
    assert "operator-1" not in seen and "Acme" not in seen
    await _release(**_switch(tenant))


async def test_a_stop_naming_several_tenants_is_refused_rather_than_partly_done():
    first, second = tenant_id(), tenant_id()
    execution = await dispatch.execute(_command(first, second), SPEC)
    assert "one tenant" in (execution.error or "")
    assert await _stopped(first) is False


async def test_metadata_cannot_rename_the_switch_away_from_the_stop():
    await dispatch.execute(_command(containment_control="something_else"), SPEC)
    assert await _release() is not None
    assert await _stopped(tenant_id()) is False


async def test_a_fleet_switch_that_names_a_target_is_refused():
    with pytest.raises(BadRequestError):
        await containment_service.activate(
            **{**FLEET, "target": "tenant-x"}, actor_id="operator-1", reason="incident")


async def test_pausing_something_else_does_not_stop_the_agent():
    switch = {"scope": "global", "target": None, "control": "automation"}
    await containment_service.activate(**switch, actor_id="operator-1", reason="incident")
    assert await _stopped(tenant_id()) is False
    await containment_service.deactivate(**switch, actor_id="operator-1")


async def test_a_failed_release_leaves_the_switch_up_to_try_again(monkeypatch):
    await dispatch.execute(_command(), SPEC)

    async def broken(*args, **kwargs):
        raise RuntimeError("store down")

    with monkeypatch.context() as patch:
        patch.setattr(type(_runtime_repo), "set_kyber_kill_switch", broken)
        with pytest.raises(RuntimeError):
            await _release()
    assert await containment_service.is_paused("agent_runtime", scope="global")
    assert await _release() is not None
    assert await _stopped(tenant_id()) is False


@pytest.mark.parametrize("named", [True, False])
async def test_a_stop_whose_switch_was_never_recorded_can_still_be_released(named, monkeypatch):
    tenant = tenant_id()

    async def broken(*args, **kwargs):
        raise RuntimeError("store down")

    with monkeypatch.context() as patch:
        patch.setattr(type(containment_service), "activate", broken)
        execution = await dispatch.execute(_command(tenant) if named else _command(), SPEC)
    assert "follow_up_failed" in execution.error and await _stopped(tenant) is True
    await _release(**(_switch(tenant) if named else {}))
    assert await _stopped(tenant) is False


async def _stopped_by_kyber_before_it_had_its_own_record(last_by: str = "operator-1") -> str:
    tenant, control = tenant_id(), _runtime_repo.control
    await _stop_from_containment(tenant)
    stop = await control.get(f"kyber_kill_switch:{tenant}")
    await control.set(f"kill_switch:{tenant}", {**stop, "updated_by": last_by})
    await control.delete(f"kyber_kill_switch:{tenant}")
    return tenant


async def test_kyber_releases_a_stop_from_before_it_had_its_own_record():
    tenant = await _stopped_by_kyber_before_it_had_its_own_record()
    assert await _stopped(tenant) is True
    await _release(**_switch(tenant))
    assert await _stopped(tenant) is False


@pytest.mark.parametrize("engage_first", [True, False])
async def test_a_tenant_cannot_release_a_kyber_stop_from_before_either(engage_first):
    tenant = await _stopped_by_kyber_before_it_had_its_own_record()
    if engage_first:
        await toggle_kill_switch(KillSwitchAction(action="engage", reason="ours"), FakeRequest(tenant))
    await toggle_kill_switch(KillSwitchAction(action="release"), FakeRequest(tenant))
    assert (await _runtime_repo.get_kill_switch(tenant))["scope"] == "kyber"
    await _release(**_switch(tenant))
    assert await _stopped(tenant) is False


async def test_stopping_again_by_command_takes_over_the_stop_from_before():
    tenant = await _stopped_by_kyber_before_it_had_its_own_record()
    await _stop_by_command(tenant)
    await _release(**_switch(tenant))
    assert await _stopped(tenant) is False


async def test_an_older_stop_is_kybers_whichever_operator_set_it_last():
    tenant = await _stopped_by_kyber_before_it_had_its_own_record("operator-2")
    await toggle_kill_switch(KillSwitchAction(action="release"), FakeRequest(tenant))
    assert (await _runtime_repo.get_kill_switch(tenant))["scope"] == "kyber"
    await _release(**_switch(tenant))
    assert await _stopped(tenant) is False


@pytest.mark.parametrize("stopped_again", [True, False])
async def test_a_slow_reader_moving_an_older_stop_undoes_nothing_newer(stopped_again, monkeypatch):
    tenant = await _stopped_by_kyber_before_it_had_its_own_record()
    looked, go_on = asyncio.Event(), asyncio.Event()
    active = type(containment_service).active_switches

    async def slow(self, **filters):
        found = await active(self, **filters)
        looked.set()
        await go_on.wait()
        return found

    with monkeypatch.context() as patch:
        patch.setattr(type(containment_service), "active_switches", slow)
        reader = asyncio.create_task(_runtime_repo.get_kill_switch(tenant))
        await looked.wait()
    await _release(**_switch(tenant))
    if stopped_again:
        await toggle_kill_switch(KillSwitchAction(action="engage", reason="ours"), FakeRequest(tenant))
    go_on.set()
    await reader
    state = await _runtime_repo.get_kill_switch(tenant)
    assert (state["enabled"], state["reason"]) == ((True, "ours") if stopped_again else (False, ""))


async def test_moving_an_older_stop_finishes_if_it_was_interrupted(monkeypatch):
    tenant = await _stopped_by_kyber_before_it_had_its_own_record()

    update = _runtime_repo.control.atomic_update

    async def broken(key, mutate, **options):
        if key == f"kill_switch:{tenant}":
            raise RuntimeError("store down")
        return await update(key, mutate, **options)

    with monkeypatch.context() as patch:
        patch.setattr(_runtime_repo.control, "atomic_update", broken)
        with pytest.raises(RuntimeError):
            await _runtime_repo.get_kill_switch(tenant)
        with pytest.raises(RuntimeError):
            await _release(**_switch(tenant))
    await _release(**_switch(tenant))
    assert await _stopped(tenant) is False


async def test_a_release_that_names_a_target_never_lifts_the_fleet_stop():
    await dispatch.execute(_command(), SPEC)
    await _release(target="tenant-x")
    assert await _stopped(tenant_id()) is True


async def test_a_tenant_stop_ordered_during_a_fleet_stop_outlives_it():
    tenant = tenant_id()
    switch = {"scope": "tenant", "target": tenant, "control": "agent_runtime"}
    await containment_service.activate(**FLEET, actor_id="operator-1", reason="incident")
    await containment_service.activate(**switch, actor_id="operator-1", reason="this one too")
    await _release()
    assert await _stopped(tenant) is True
    await _release(**switch)
    assert await _stopped(tenant) is False


@pytest.mark.parametrize("scope,target", [
    ("environment", "production"), ("region", "us-east-1"), ("feature", "f"),
    ("connector", "c"), ("worker", "w"), ("model", "m"), ("tenant", None), ("tenant", " "),
])
async def test_an_agent_stop_that_would_stop_nothing_is_refused(scope, target):
    switch = {"scope": scope, "target": target, "control": "agent_runtime"}
    with pytest.raises(BadRequestError):
        await containment_service.activate(**switch, actor_id="operator-1", reason="incident")
    assert not await containment_service.active_switches(scope=scope, control="agent_runtime")
