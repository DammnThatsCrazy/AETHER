"""Agent handoffs link an agent episode to the execution its event triggered."""

from __future__ import annotations

import pytest

from journeys.measurement.episodes import handoff_linker
from journeys.measurement.episodes.related_authorities import (
    EpisodeAgentHandoffRecord,
    EpisodeJourneyAuthorityWriter,
)
from journeys.measurement.episodes.provider import _handoff_names_episode_observation
from shared.backend_interpretation.primitives import EntityRef, EpisodeRecord

TENANT = "tenant-handoff"
AGENT = "agent-1"


class _Store:
    def __init__(self, episode):
        self.episode = episode

    async def get(self, tenant_id, episode_id):
        return self.episode if episode_id == self.episode.episode_id else None


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    async def find_many(self, filters, limit=100):
        return [r for r in self.rows if all(r.get(k) == v for k, v in filters.items())][:limit]

    async def find_by_ids(self, tenant_id, ids):
        return [r for r in self.rows if r.get("observation_id") in ids]


class _Appended:
    def __init__(self):
        self.records = []

    async def append(self, record):
        self.records.append(record)
        return record


def _episode(observation_ids):
    return EpisodeRecord(
        episode_id="ep-1", tenant_id=TENANT, subject=EntityRef(kind="agent", id=AGENT),
        kind="semantic_observation_stream", observation_ids=observation_ids,
    )


def _execution(trigger="evt-1", **overrides):
    return {"tenant_id": TENANT, "execution_id": "run-1", "agent_id": AGENT,
            "triggered_by_event_id": trigger, "delegation_id": "del-1",
            "started_at": "2026-11-21T10:00:00+00:00", **overrides}


_GRANT = {"tenant_id": TENANT, "delegation_id": "del-1", "grantor_entity_id": "person-1",
          "grantee_entity_id": AGENT, "starts_at": "2026-11-01T00:00:00+00:00",
          "created_at": "2026-11-01T00:00:00+00:00"}


def _observation(observation_id, source_event_id, status="classified"):
    return {"tenant_id": TENANT, "observation_id": observation_id,
            "source_event_id": source_event_id, "status": status}


def _writer(episode, executions, observations):
    return EpisodeJourneyAuthorityWriter(
        repository=_Appended(), episode_store=_Store(episode),
        execution_repository=_Rows(executions), delegation_repository=_Rows([_GRANT]),
        observation_repository=_Rows(observations),
    )


@pytest.mark.asyncio
async def test_trigger_matched_through_the_episodes_semantic_observation():
    writer = _writer(_episode(["obs-1", "obs-2"]), [_execution()],
                     [_observation("obs-1", "evt-0"), _observation("obs-2", "evt-1")])
    record = await writer.link_agent_handoff(tenant_id=TENANT, episode_id="ep-1", execution_id="run-1")
    assert record.source_event_id == "evt-1"
    assert record.observation_id == "obs-2"
    assert _handoff_names_episode_observation(record, _episode(["obs-1", "obs-2"]))
    assert not _handoff_names_episode_observation(record, _episode(["obs-1"]))


@pytest.mark.asyncio
async def test_trigger_recorded_directly_needs_no_observation_match():
    writer = _writer(_episode(["evt-1"]), [_execution()], [])
    record = await writer.link_agent_handoff(tenant_id=TENANT, episode_id="ep-1", execution_id="run-1")
    assert record.observation_id is None
    assert _handoff_names_episode_observation(record, _episode(["evt-1"]))


@pytest.mark.parametrize("observations", [
    [],
    [_observation("obs-1", "evt-other")],
    [_observation("obs-1", "evt-1", status="pending")],
    [_observation("obs-1", "evt-1"), _observation("obs-2", "evt-1")],
])
@pytest.mark.asyncio
async def test_no_unique_matching_observation_links_nothing(observations):
    writer = _writer(_episode(["obs-1", "obs-2"]), [_execution()], observations)
    with pytest.raises(ValueError):
        await writer.link_agent_handoff(tenant_id=TENANT, episode_id="ep-1", execution_id="run-1")


@pytest.mark.asyncio
async def test_another_agents_execution_is_not_linked():
    writer = _writer(_episode(["obs-1"]), [_execution(agent_id="agent-2")],
                     [_observation("obs-1", "evt-1")])
    with pytest.raises(ValueError):
        await writer.link_agent_handoff(tenant_id=TENANT, episode_id="ep-1", execution_id="run-1")


class _LinkWriter:
    def __init__(self, accept):
        self.calls, self.accept = [], accept

    async def link_agent_handoff(self, **kwargs):
        self.calls.append(kwargs)
        if (kwargs["episode_id"], kwargs["execution_id"]) not in self.accept:
            raise ValueError("no exact match")


@pytest.mark.asyncio
async def test_execution_side_links_every_episode_of_its_trigger(monkeypatch):
    from journeys.measurement.episodes import reference_linker

    async def episodes_for(self, tenant_id, event_id):
        return ["ep-1", "ep-2"] if event_id == "evt-1" else []

    monkeypatch.setattr(reference_linker.EpisodeSourceEventIndex, "episodes_for", episodes_for)
    writer = _LinkWriter(accept={("ep-1", "run-1")})
    assert await handoff_linker.link_execution_episodes(TENANT, _execution(), writer=writer) == 1
    assert [c["episode_id"] for c in writer.calls] == ["ep-1", "ep-2"]
    assert await handoff_linker.link_execution_episodes(
        TENANT, _execution(delegation_id=None), writer=writer) == 0
    assert await handoff_linker.link_execution_episodes(
        "other-tenant", _execution(), writer=writer) == 0


@pytest.mark.asyncio
async def test_episode_side_links_executions_naming_its_event(monkeypatch):
    import repositories.repos as repos

    rows = [_execution(), _execution(execution_id="run-2", triggered_by_event_id="evt-9")]
    monkeypatch.setattr(repos, "AgentExecutionRepository", lambda: _Rows(rows))
    writer = _LinkWriter(accept={("ep-1", "run-1")})
    assert await handoff_linker.link_episode_executions(TENANT, "ep-1", "evt-1", writer=writer) == 1
    assert [c["execution_id"] for c in writer.calls] == ["run-1"]


def test_record_accepts_an_observation_id():
    assert "observation_id" in EpisodeAgentHandoffRecord.model_fields
