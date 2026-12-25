"""Links and records that failed part way are finished without a second delivery (WO-17)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from actions.agent_correlation import repair
from repositories.repos import reset_in_memory_stores

LATER = timedelta(hours=1)


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


class _Graph:
    down = True

    def __init__(self) -> None:
        self.edges: list[str] = []

    async def project(self, left, right, verdict, verdict_id):
        if self.down:
            raise ConnectionError("graph")
        self.edges.append(verdict_id)
        return {"graph_projection_status": "persisted", "graph_mutations_persisted": 2}


async def _report_call(service, tenant_id, task=None):
    task = task or await service.register_task(tenant_id, agent_platform="xai_grok")
    return await service.ingest_record(tenant_id, "aether_mcp", "tool_call_reported", {
        "agent_platform": "xai_grok", "call_id": "c7", "correlation_token": task["correlation_token"],
        "occurred_at": datetime.now(timezone.utc).isoformat(), "output": "ok"})


@pytest.fixture
def graph(service):
    service.engine._projector = _Graph()  # noqa: SLF001 - test seam
    return service.engine._projector  # noqa: SLF001


@pytest.mark.asyncio
async def test_a_link_lost_to_a_graph_outage_is_restored_once(service, tenant_id, graph) -> None:
    links = [link for link in (await _report_call(service, tenant_id))[0]["links"] if link["status"] == "linked"]
    assert links and not graph.edges
    graph.down = False
    now = datetime.now(timezone.utc) + LATER
    first = await repair.repair_once(service, now=now)
    again = await repair.repair_once(service, now=now + LATER)
    assert first["links_restored"] == len(links) and first["links_waiting"] == 0
    assert sorted(graph.edges) == sorted(link["verdict_id"] for link in links)
    assert again["links_restored"] == 0


@pytest.mark.asyncio
async def test_a_failing_link_waits_longer_each_time_and_is_then_set_aside(service, tenant_id, graph) -> None:
    link = next(x for x in (await _report_call(service, tenant_id))[0]["links"] if x["status"] == "linked")
    soon = await repair.repair_once(service, now=datetime.now(timezone.utc) + timedelta(minutes=1))
    assert soon["links_waiting"] >= 1 and soon["links_failed"] == 0
    now = datetime.now(timezone.utc)
    for _ in range(repair.MAX_ATTEMPTS + 1):
        now += repair.MAX_WAIT + LATER
        await repair.repair_once(service, now=now)
    row = await service.verdicts.get(tenant_id, link["verdict_id"])
    assert row["graph_projection_status"] == "dead_letter"
    assert row["graph_projection_attempts"] == repair.MAX_ATTEMPTS
    # Sending the record again still finishes it once the graph is back.
    graph.down = False
    await service.engine._retry_incomplete_projections(  # noqa: SLF001
        tenant_id, row["left_observation_id"], _result(row["left_observation_id"]))
    assert (await service.verdicts.get(tenant_id, link["verdict_id"]))["graph_projection_status"] == "persisted"


@pytest.mark.asyncio
async def test_a_link_that_cannot_be_read_does_not_stop_the_others(service, tenant_id, graph, monkeypatch) -> None:
    links = [link for link in (await _report_call(service, tenant_id))[0]["links"] if link["status"] == "linked"]
    graph.down = False
    real = service.engine.project_stored

    async def project(tenant, row):
        if row["verdict_id"] == "unreadable":
            raise ValueError("not a verdict")
        return await real(tenant, row)

    monkeypatch.setattr(service.engine, "project_stored", project)
    row = dict(await service.verdicts.get(tenant_id, links[0]["verdict_id"]))
    await service.verdicts.insert("unreadable", {**row, "id": "unreadable", "verdict_id": "unreadable"})
    out = await repair.repair_once(service, now=datetime.now(timezone.utc) + LATER)
    assert out["links_failed"] == 1 and out["links_restored"] == len(links)


def _result(observation_id):
    from actions.agent_correlation.engine import IngestResult
    return IngestResult(observation_id=observation_id, source_role="", duplicate=True)


@pytest.mark.asyncio
async def test_an_erased_record_is_never_put_back_in_the_graph(service, tenant_id, graph) -> None:
    link = next(x for x in (await _report_call(service, tenant_id))[0]["links"] if x["status"] == "linked")
    row = await service.verdicts.get(tenant_id, link["verdict_id"])
    await service.observations.delete(service.observations.row_id(tenant_id, row["left_observation_id"]))
    graph.down = False
    out = await repair.repair_once(service, now=datetime.now(timezone.utc) + LATER)
    assert link["verdict_id"] not in graph.edges and out["links_without_records"] >= 1
    assert (await service.verdicts.get(tenant_id, link["verdict_id"]))["graph_projection_status"] == "record_gone"


async def _interrupt(service, tenant_id, monkeypatch):
    async def stop(*_args, **_kwargs):
        raise ConnectionError("database")

    task = await service.register_task(tenant_id, agent_platform="xai_grok")
    with monkeypatch.context() as patch:
        patch.setattr(service.engine._keys, "index", stop)  # noqa: SLF001
        with pytest.raises(ConnectionError):
            await _report_call(service, tenant_id, task)
    return [r for r in await service.observations.find_many({"tenant_id": tenant_id})
            if not r.get("correlation_completed_at")]


@pytest.mark.asyncio
async def test_a_record_saved_before_a_crash_is_joined_later(service, tenant_id, graph, monkeypatch) -> None:
    graph.down = False
    [row] = await _interrupt(service, tenant_id, monkeypatch)
    fresh = await repair.repair_once(service, now=datetime.now(timezone.utc))
    assert fresh["records_joined"] == 0  # it may still be in its first delivery
    out = await repair.repair_once(service, now=datetime.now(timezone.utc) + LATER)
    assert out["records_joined"] == 1
    assert await service.observations.is_correlated(tenant_id, row["observation_id"])
    assert graph.edges


@pytest.mark.asyncio
async def test_without_token_keys_a_record_waits_instead_of_losing_its_task(service, tenant_id, graph, monkeypatch) -> None:
    graph.down = False
    [row] = await _interrupt(service, tenant_id, monkeypatch)
    service.keyring = None
    out = await repair.repair_once(service, now=datetime.now(timezone.utc) + LATER)
    assert out["records_joined"] == 0 and out["records_waiting"] == 1
    assert not await service.observations.is_correlated(tenant_id, row["observation_id"])


def test_the_repair_runs_as_a_maintenance_worker() -> None:
    from config.settings import settings
    from workers.runtime.roles import ROLE_TO_SPEC_NAMES
    from workers.runtime.specs import build_worker_specs

    assert "agent_correlation_repair" in ROLE_TO_SPEC_NAMES["maintenance"]
    spec = next(s for s in build_worker_specs(registry=None, settings=settings) if s.name == "agent_correlation_repair")
    assert spec.enabled() is settings.agent_correlation.enabled


@pytest.mark.asyncio
async def test_records_that_keep_failing_do_not_hide_older_ones(service, tenant_id, monkeypatch) -> None:
    """Each pass goes on where the last one stopped, and then starts again from the newest."""
    monkeypatch.setattr(repair, "MAX_ROWS", 2)
    monkeypatch.setattr(repair, "_PAGE", 2)
    finish = service.engine.finish

    async def stop(*_args, **_kwargs):
        raise ConnectionError("stopped")

    monkeypatch.setattr(service.engine, "finish", stop)
    for _ in range(5):
        with pytest.raises(ConnectionError):
            await _report_call(service, tenant_id)
    rows = sorted([r async for r in _all(service.observations)], key=lambda r: (r["created_at"], r["id"]))
    oldest = rows[0]["observation_id"]

    async def only_the_oldest(obs, result):
        if obs.observation_id != oldest:
            raise ValueError("unreadable")
        return await finish(obs, result)

    monkeypatch.setattr(service.engine, "finish", only_the_oldest)
    now = datetime.now(timezone.utc) + LATER
    joined = [(await repair.repair_once(service, now=now))["records_joined"] for _ in range(3)]
    assert joined == [0, 0, 1]
    assert (await repair.repair_once(service, now=now))["records_failed"] == 2       # the newest again


async def _all(repo):
    for row in await repo.find_page_desc({"correlation_completed_at": None}, limit=100):
        yield row
