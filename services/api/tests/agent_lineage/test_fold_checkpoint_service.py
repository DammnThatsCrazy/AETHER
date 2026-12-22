"""C4: a restarted worker restores the lineage fold instead of refolding everything."""
from __future__ import annotations

import pytest

from actions.agent_lineage import synthetic as S
from actions.agent_lineage.checkpoint import FoldCheckpointStore
from actions.agent_lineage.repository import InMemoryLineageRepository
from actions.agent_lineage.service import AgentLineageService
from repositories.repos import reset_in_memory_stores
from shared.storage.manager import StorageManager
from shared.storage.object_store import InMemoryObjectStore

T = S.TENANT


def _service(repo, facts_newest_first: list, store):
    async def silver(tenant, cursor):
        start = int(cursor or 0)
        page = facts_newest_first[start:start + 500]
        next_cursor = str(start + 500) if start + 500 < len(facts_newest_first) else None
        return [dict(f) for f in page if f["tenant_id"] == tenant], next_cursor

    async def empty_list(tenant):
        return []

    async def empty_map(tenant):
        return {}

    async def empty_set(tenant):
        return set()

    return AgentLineageService(
        repo, silver_reader=silver, authority_loader=empty_list, binding_loader=empty_list,
        alias_loader=empty_map, risk_loader=empty_map, resource_loader=empty_set,
        adjudication_loader=empty_map, checkpoint_store=store,
    )


@pytest.mark.asyncio
async def test_restart_restores_the_fold_and_folds_only_new_facts():
    reset_in_memory_stores()
    store = FoldCheckpointStore(manager=StorageManager(
        object_store=InMemoryObjectStore(), externalization_enabled=True))
    repo = InMemoryLineageRepository()
    old = list(S.high_volume_facts([f"agent-{i}" for i in range(40)], events_per_agent=30,
                                   instances_per_agent=2, runs_per_agent=3))
    facts = list(reversed(old))  # newest first, like the Silver reader

    first = await _service(repo, facts, store).reconcile(T)
    assert first["mode"] == "full" and first["checkpointed"] is True

    # New facts arrive (newest first), then the worker restarts.
    new = list(S.high_volume_facts([f"agent-new-{i}" for i in range(5)], events_per_agent=4,
                                   instances_per_agent=1, runs_per_agent=1))
    restarted = _service(repo, list(reversed(new)) + facts, store)
    second = await restarted.reconcile(T)
    assert second["mode"] == "restored"
    assert second["facts_applied"] == len(new)
    assert second["facts_read"] < len(new) + len(facts)  # stopped at the first known page

    # The restored fold's read model matches a from-scratch rebuild of the same evidence.
    rebuilt_repo = InMemoryLineageRepository()
    rebuilt = await _service(rebuilt_repo, list(reversed(new)) + facts, None).reconcile(T)
    assert second["agents"] == rebuilt["agents"] and second["rows"] == rebuilt["rows"]

    def _model(r):
        return sorted((principal, agent, row.get("lineage_status"), row.get("evidence_count"),
                       row.get("parent_agent_id"))
                      for principal, agents in r._rows[T].items()  # noqa: SLF001
                      for agent, row in agents.items())

    assert _model(repo) == _model(rebuilt_repo)


@pytest.mark.asyncio
async def test_erasure_deletes_the_checkpoint_and_forces_a_rebuild():
    reset_in_memory_stores()
    store = FoldCheckpointStore(manager=StorageManager(
        object_store=InMemoryObjectStore(), externalization_enabled=True))
    repo = InMemoryLineageRepository()
    facts = list(reversed(list(S.high_volume_facts(["agent-1", "agent-2"], events_per_agent=5,
                                                   instances_per_agent=1, runs_per_agent=1))))
    service = _service(repo, facts, store)
    await service.reconcile(T)
    assert await store.status(T) is not None
    counts = await service.erase_subject(T, ["agent-1"])
    assert counts["fold_checkpoints"] == 1 and await store.status(T) is None
    again = await _service(repo, facts, store).reconcile(T)
    assert again["mode"] == "full"
