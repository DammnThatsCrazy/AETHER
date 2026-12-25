"""How many store reads a page costs with 1, 10 and 100 records behind it (WO-24, WO-60, WO-74, WO-87)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from actions.agent_attribution import timeline
from actions.agent_attribution.reads import GovernedTimelineReads
from repositories import repos
from repositories.repos import DelegationRepository, reset_in_memory_stores

#: Relative to today: a token that has run out is refused.
START = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=10)
READS = ("find_by_id", "find_many", "find_page_desc", "find_by_ids", "find_many_in")


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def counted(monkeypatch):
    """Every read of a relational store, by table."""
    calls: list[str] = []

    def watch(name):
        original = getattr(repos.BaseRepository, name)

        async def read(self, *args, **kwargs):
            calls.append(self.table_name)
            return await original(self, *args, **kwargs)

        monkeypatch.setattr(repos.BaseRepository, name, read)

    for name in READS:
        watch(name)
    return calls


class _Lineage:
    async def list_rows(self, *_args):
        return [{"agent_entity_id": "bot", "attribution_class": "verified"}]


class _Bindings:
    async def find_many(self, **_kwargs):
        return []


class _Links:
    async def list_links(self, *_args, **_kwargs):
        return []


class _Identity:
    class _source_identities:
        @staticmethod
        async def find_many(**_kwargs):
            return []


async def _grant(tenant, person, ref):
    grants = DelegationRepository()
    await grants.insert(ref, {
        "delegation_id": ref, "tenant_id": tenant, "grantor_entity_id": person, "grantee_entity_id": "bot",
        "starts_at": "2026-01-01T00:00:00Z"})
    grants._store[ref]["created_at"] = "2026-01-01T00:00:00Z"      # on record before the work


async def _work(service, tenant, count, *, grant, name, at=START):
    """``count`` tasks, each with one report of its own."""
    for number in range(count):
        when = at + timedelta(minutes=number)
        task = await service.register_task(tenant, agent_platform="xai_grok", agent_ref="bot", delegation_id=grant,
                                           ttl=timedelta(days=20), now=when)
        await service.ingest_record(tenant, "aether_mcp", "tool_call_reported", {
            "agent_platform": "xai_grok", "call_id": f"{name}-{number}", "correlation_token": task["correlation_token"],
            "occurred_at": when.isoformat(), "output": "ok"})


def _reads(service):
    return GovernedTimelineReads(lineage=_Lineage(), bindings=_Bindings(), links=_Links(), identity=_Identity(),
                                 correlation=service, tasks=service.tasks)


async def _shown(service, tenant, person):
    return (await timeline.build_agent_timeline(tenant, _reads(service), principal_entity_id=person)).to_dict()


async def test_a_persons_timeline_costs_the_same_with_1_10_and_100_tasks(service, tenant_id, counted):
    await _grant(tenant_id, "sam", "g-sam")
    cost, done = {}, 0
    for size in (1, 10, 100):
        await _work(service, tenant_id, size - done, grant="g-sam", name=f"s{size}", at=START + timedelta(hours=size))
        done = size
        counted.clear()
        shown = await _shown(service, tenant_id, "sam")
        cost[size] = len(counted)
        assert sum(row["kind"] == "task" for row in shown["rows"]) == size
        assert len([row for row in shown["rows"] if row["kind"] != "task"]) >= size
    # Records near each other in time are looked at one step further, so one task alone costs less.
    assert cost[1] <= cost[10] == cost[100] <= 15, cost


async def test_the_batched_read_gives_the_same_chains_as_one_at_a_time(service, tenant_id):
    await _work(service, tenant_id, 12, grant=None, name="x")
    refs = [row["task_ref"] for row in await service.tasks.find_many({"tenant_id": tenant_id}, limit=50)]
    together = await service.chains_for_tasks(tenant_id, [*refs, "nobody"])
    assert together == {**{ref: await service.chain_for_task(tenant_id, ref) for ref in refs}, "nobody": None}
    assert (await service.chains_for_tasks("someone-else", refs)) == dict.fromkeys(refs)


async def test_a_person_is_found_past_any_amount_of_other_peoples_work(service, tenant_id, monkeypatch):
    monkeypatch.setattr(timeline, "MAX_TASKS_SEARCHED", 20)
    await _grant(tenant_id, "sam", "g-sam")
    await _grant(tenant_id, "pat", "g-pat")
    await _work(service, tenant_id, 3, grant="g-sam", name="sam")
    alone = await _shown(service, tenant_id, "sam")
    assert sum(row["kind"] == "task" for row in alone["rows"]) == 3
    await _work(service, tenant_id, 30, grant="g-pat", name="pat", at=START + timedelta(days=1))
    assert await _shown(service, tenant_id, "sam") == alone and alone["truncated"] is False


async def _agent_view(service, tenant):
    return (await timeline.build_agent_timeline(tenant, _reads(service), agent_entity_id="bot")).to_dict()


def _tasks(shown):
    return [row["task_ref"] for row in shown["rows"] if row["kind"] == "task"]


async def test_two_people_with_a_hundred_tasks_each_get_exactly_their_own(service, tenant_id):
    for person in ("sam", "pat"):
        await _grant(tenant_id, person, f"g-{person}")
        await _work(service, tenant_id, 100, grant=f"g-{person}", name=person, at=START + timedelta(hours=len(person) + ord(person[0])))
    cited = {row["task_ref"]: row["delegation_id"] for row in await service.tasks.find_many({"tenant_id": tenant_id}, limit=500)}
    for person in ("sam", "pat"):
        shown = await _shown(service, tenant_id, person)
        mine = _tasks(shown)
        assert len(mine) == 100 and {cited[ref] for ref in mine} == {f"g-{person}"}
        assert shown["unassigned_tasks"] == 0 and shown["truncated"] is False
    assert sorted(_tasks(await _agent_view(service, tenant_id))) == sorted(cited) and len(cited) == 200


async def test_a_name_the_agent_gave_and_a_grant_withdrawn_before_the_work_prove_nothing(service, tenant_id):
    await _grant(tenant_id, "sam", "g-sam")
    await _work(service, tenant_id, 2, grant="g-made-up", name="claimed")
    assert _tasks(await _shown(service, tenant_id, "sam")) == []
    await _work(service, tenant_id, 1, grant="g-sam", name="real", at=START + timedelta(hours=3))
    assert len(_tasks(await _shown(service, tenant_id, "sam"))) == 1
    DelegationRepository()._store["g-sam"]["revoked_at"] = (START - timedelta(days=1)).isoformat()
    after = await _shown(service, tenant_id, "sam")
    assert _tasks(after) == [] and after["counts"] == {}
