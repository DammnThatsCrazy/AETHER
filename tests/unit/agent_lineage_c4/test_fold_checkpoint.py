"""C4: a checkpointed lineage fold restores to exactly the same state.

Property: snapshot(engine) -> restore into a fresh engine -> resolve() gives the
same rows as the original, and folding more facts after the restore gives the
same rows as one engine that folded everything without a restart.
"""

from __future__ import annotations

import pytest

from actions.agent_lineage import checkpoint
from actions.agent_lineage.engine import LineageEngine
from actions.agent_lineage.synthetic import TENANT, build_fixture, high_volume_facts, load


def _rows(engine: LineageEngine) -> list:
    result = engine.resolve()
    return sorted((r["principal_entity_id"], r["agent_entity_id"], r.get("lineage_status"), r.get("attribution_class"), r.get("parent_agent_id"))
                  for r in engine._rows.values()), result.stats  # noqa: SLF001


def test_restored_fold_resolves_identically_and_keeps_folding():
    fixture = build_fixture(400, seed=11)
    half = len(fixture.facts) // 2

    original = LineageEngine(TENANT)
    for record in fixture.authorities:
        original.upsert_authority(record)
    for binding in fixture.bindings:
        original.upsert_binding(binding)
    original.ingest(fixture.facts[:half])
    original.resolve()

    payload = checkpoint.encode(original)
    restored = checkpoint.decode(payload, LineageEngine(TENANT))

    # Keep folding the second half into both.
    original.ingest(fixture.facts[half:])
    restored.ingest(fixture.facts[half:])
    reference = LineageEngine(TENANT)
    load(reference, fixture)

    assert _rows(restored)[0] == _rows(original)[0] == _rows(reference)[0]
    assert restored.duplicates_ignored == original.duplicates_ignored


def test_restore_refuses_another_tenant_or_version():
    engine = LineageEngine(TENANT)
    engine.ingest(list(high_volume_facts(["a-1"], events_per_agent=3,
                                         instances_per_agent=1, runs_per_agent=1)))
    doc = checkpoint.snapshot(engine)
    with pytest.raises(checkpoint.CheckpointError):
        checkpoint.restore(doc, LineageEngine("someone-else"))
    with pytest.raises(checkpoint.CheckpointError):
        checkpoint.restore({**doc, "projection_version": "old"}, LineageEngine(TENANT))


def test_codec_never_builds_classes_outside_the_allowlist():
    with pytest.raises(checkpoint.CheckpointError):
        checkpoint._dec({"$dc": "os.system", "v": {}})  # noqa: SLF001
    with pytest.raises(checkpoint.CheckpointError):
        checkpoint._dec({"$nt": "Evil", "v": []})  # noqa: SLF001


@pytest.mark.asyncio
async def test_store_saves_loads_invalidates_and_erases(monkeypatch):
    from repositories.repos import reset_in_memory_stores
    from shared.storage.manager import StorageManager
    from shared.storage.object_store import InMemoryObjectStore

    reset_in_memory_stores()
    objects = InMemoryObjectStore()
    manager = StorageManager(object_store=objects, externalization_enabled=True)
    store = checkpoint.FoldCheckpointStore(manager=manager)
    engine = LineageEngine(TENANT)
    load(engine, build_fixture(120, seed=3))
    engine.resolve()

    row = await store.save(engine, generation=4, alias_key="k", facts_seen=999)
    assert row["agents"] == len(engine._nodes) and row["branches"]  # noqa: SLF001
    loaded = await store.load(LineageEngine(TENANT), generation=4, alias_key="k")
    assert loaded is not None and len(loaded._nodes) == len(engine._nodes)  # noqa: SLF001
    # An erasure (new generation) or a changed alias set invalidates it.
    assert await store.load(LineageEngine(TENANT), generation=5, alias_key="k") is None
    assert await store.load(LineageEngine(TENANT), generation=4, alias_key="other") is None
    # Erasure deletes the object: it holds subject references.
    locator = row["descriptor"]["locator"]
    assert await store.delete_tenant(TENANT) == 1
    with pytest.raises(Exception):
        objects.get(locator)
    assert await store.load(LineageEngine(TENANT), generation=4, alias_key="k") is None


@pytest.mark.asyncio
async def test_save_is_a_no_op_when_externalization_is_off():
    from repositories.repos import reset_in_memory_stores
    from shared.storage.manager import StorageManager
    from shared.storage.object_store import InMemoryObjectStore

    reset_in_memory_stores()
    store = checkpoint.FoldCheckpointStore(
        manager=StorageManager(object_store=InMemoryObjectStore(), externalization_enabled=False))
    assert await store.save(LineageEngine(TENANT), generation=1, alias_key="k", facts_seen=0) is None
