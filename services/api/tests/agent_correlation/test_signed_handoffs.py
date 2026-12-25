"""Work that passes from one maker's client to another's, proved by a signed hand-off."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from actions.agent_correlation.mcp_server import handle_jsonrpc

NOW = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)


async def start(service, tenant, platform="anthropic", agent="planner", **extra):
    return await service.register_task(tenant, agent_platform=platform, agent_ref=agent, now=NOW, **extra)


async def hand(service, tenant, task, **extra):
    said = {"to_platform": "openai", "to_agent_ref": "worker", "kind": "continue", "now": NOW, **extra}
    return await service.hand_off(tenant, correlation_token=task["correlation_token"], **said)


@pytest.mark.asyncio
async def test_two_clients_are_linked_and_keep_their_own_identity(service, tenant_id):
    first = await start(service, tenant_id, principal_ref="sam", delegation_id="del-sam")
    passed = await hand(service, tenant_id, first)
    second = await start(service, tenant_id, "openai", "worker", handoff_token=passed["handoff_token"])
    row = await service.tasks.get(tenant_id, second["task_ref"])
    assert row["handed_off_from"] == {"task_ref": first["task_ref"], "kind": "continue", "handed_off_at": "2026-12-10T10:00:00+00:00"}
    # The person and the grant of the first client's task say nothing about the second.
    assert row["declared_principal_ref"] is None and row["delegation_id"] is None
    chain = await service.chain_for_task(tenant_id, second["task_ref"])
    assert chain["task"]["handed_off_from"]["task_ref"] == first["task_ref"]
    # The two tasks stay two: neither chain holds the other's records.
    assert first["task_ref"] not in str(chain["observations"])


@pytest.mark.asyncio
@pytest.mark.parametrize("platform, agent", [("cursor", "worker"), ("openai", "somebody-else"), ("openai", None)])
async def test_only_the_client_it_was_made_for_can_use_it(service, tenant_id, platform, agent):
    passed = await hand(service, tenant_id, await start(service, tenant_id))
    with pytest.raises(ValueError, match="hand-off"):
        await start(service, tenant_id, platform, agent, handoff_token=passed["handoff_token"])


@pytest.mark.asyncio
async def test_it_works_once_for_a_while_and_only_in_its_own_tenant(service, tenant_id):
    first = await start(service, tenant_id)
    passed = (await hand(service, tenant_id, first))["handoff_token"]
    for changed in (passed[:-3] + "AAA", first["correlation_token"], "x", 7):
        with pytest.raises(ValueError, match="hand-off"):
            await start(service, tenant_id, "openai", "worker", handoff_token=changed)
    with pytest.raises(ValueError, match="hand-off"):
        await start(service, "another-tenant", "openai", "worker", handoff_token=passed)
    with pytest.raises(ValueError, match="hand-off"):
        await service.register_task(tenant_id, agent_platform="openai", agent_ref="worker",
                                    handoff_token=passed, now=NOW + timedelta(hours=2))
    results = await asyncio.gather(*(start(service, tenant_id, "openai", "worker", handoff_token=passed) for _ in range(4)),
                                   return_exceptions=True)
    assert sum(isinstance(r, dict) for r in results) == 1
    assert len([t for t in await service.tasks.find_many({"tenant_id": tenant_id}, limit=50) if t.get("handed_off_from")]) == 1


@pytest.mark.asyncio
async def test_a_hand_off_needs_the_first_clients_own_task(service, tenant_id):
    first = await start(service, tenant_id)
    for changes in ({"correlation_token": "x"}, {"kind": "steal"}, {"to_platform": "Not A Platform"}):
        with pytest.raises(ValueError):
            await service.hand_off(tenant_id, **{"correlation_token": first["correlation_token"], "to_platform": "openai",
                                                 "kind": "fork", "now": NOW, **changes})
    with pytest.raises(ValueError):
        await service.hand_off("another-tenant", correlation_token=first["correlation_token"], to_platform="openai", now=NOW)


@pytest.mark.asyncio
async def test_the_same_machine_login_or_provider_never_links_two_tasks(service, tenant_id):
    first, second = await start(service, tenant_id), await start(service, tenant_id)
    for task in (first, second):
        assert (await service.tasks.get(tenant_id, task["task_ref"]))["handed_off_from"] is None


@pytest.mark.asyncio
async def test_agents_hand_off_through_the_tools_they_already_use(service, tenant_id):
    async def call(name, **args):
        reply = await handle_jsonrpc(service, tenant_id, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        return reply["result"]

    first = (await call("aether_register_task", agent_platform="anthropic", agent_ref="planner"))["structuredContent"]
    passed = await call("aether_hand_off_task", correlation_token=first["correlation_token"], to_platform="openai", kind="fork")
    second = await call("aether_register_task", agent_platform="openai", agent_ref="any",
                        handoff_token=passed["structuredContent"]["handoff_token"])
    row = await service.tasks.get(tenant_id, second["structuredContent"]["task_ref"])
    assert row["handed_off_from"]["kind"] == "fork"
    again = await call("aether_register_task", agent_platform="openai", handoff_token=passed["structuredContent"]["handoff_token"])
    assert again["isError"] is True
