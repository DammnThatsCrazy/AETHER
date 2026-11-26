"""History checkpoints (C2): resuming replay gives the identical answer."""

from __future__ import annotations

import uuid

import pytest

from graph.temporal360.history_checkpoints import (
    HistoryCheckpointIndex,
    HistoryCheckpointStore,
    materialize_checkpoint,
)
from graph.temporal360.history_replay import GraphHistoryReplay
from repositories.graph_mutation_ledger import GraphMutationLedgerRepository, reset_graph_ledger_memory
from shared.common.common import parse_iso
from shared.graph.mutation_models import MutationRecord
from shared.storage.manager import StorageManager
from shared.storage.object_store import InMemoryObjectStore

TENANT = "tenant_ckpt"


@pytest.fixture(autouse=True)
def _reset():
    reset_graph_ledger_memory()
    HistoryCheckpointIndex()._store.clear()  # noqa: SLF001 - in-memory index
    yield
    reset_graph_ledger_memory()


def _store(enabled: bool = True) -> HistoryCheckpointStore:
    return HistoryCheckpointStore(manager=StorageManager(object_store=InMemoryObjectStore(),
                                                         externalization_enabled=enabled))


async def _node(ledger, i: int, day: int, status: str = "active", node: str | None = None):
    node_id = node or f"n{i}"
    record = MutationRecord(
        mutation_id=str(uuid.uuid4()), tenant_id=TENANT, aggregate_type="node", aggregate_id=node_id,
        operation="node_created", recorded_at=parse_iso(f"2026-01-{day:02d}T00:00:00+00:00"),
        valid_from=parse_iso(f"2026-01-{day:02d}T00:00:00+00:00"), idempotency_key=f"k{i}-{status}")
    payload = {"kind": "node", "vertex_type": "User", "vertex_id": node_id,
               "properties": {"tenant_id": TENANT, "kind": "human", "status": status}}
    assert (await ledger.append(record, payload)).inserted


async def _seed(ledger, count: int, start_day: int = 1):
    for i in range(count):
        await _node(ledger, i, start_day + (i % 5))


@pytest.mark.asyncio
async def test_resumed_replay_is_digest_identical_to_a_full_replay():
    ledger = GraphMutationLedgerRepository()
    await _seed(ledger, 40)
    store = _store()
    written = await materialize_checkpoint(TENANT, ledger=ledger, store=store, every_rows=10)
    assert written["written"] is True
    await _node(ledger, 100, 9, status="late")  # rows after the checkpoint
    await _node(ledger, 101, 10, status="later", node="n1")
    with_ckpt = GraphHistoryReplay(ledger, checkpoints=store)
    full = GraphHistoryReplay(ledger)
    for tau in ("2026-01-08T00:00:00+00:00", "2026-01-09T12:00:00+00:00", "2026-01-11T00:00:00+00:00"):
        a = await with_ckpt.known_as_of(TENANT, tau)
        b = await full.known_as_of(TENANT, tau)
        assert a.integrity_digest == b.integrity_digest and a.row_count == b.row_count


@pytest.mark.asyncio
async def test_a_tau_before_the_checkpoint_replays_in_full():
    ledger = GraphMutationLedgerRepository()
    await _seed(ledger, 20)
    store = _store()
    await materialize_checkpoint(TENANT, ledger=ledger, store=store, every_rows=5)
    early = "2026-01-02T12:00:00+00:00"
    a = await GraphHistoryReplay(ledger, checkpoints=store).known_as_of(TENANT, early)
    b = await GraphHistoryReplay(ledger).known_as_of(TENANT, early)
    assert a.integrity_digest == b.integrity_digest


@pytest.mark.asyncio
async def test_few_new_rows_write_nothing_and_storage_off_is_a_no_op():
    ledger = GraphMutationLedgerRepository()
    await _seed(ledger, 3)
    assert (await materialize_checkpoint(TENANT, ledger=ledger, store=_store(), every_rows=10))["written"] is False
    off = _store(enabled=False)
    assert (await materialize_checkpoint(TENANT, ledger=ledger, store=off, every_rows=1))["written"] is False


@pytest.mark.asyncio
async def test_a_corrupted_checkpoint_is_discarded_and_replay_runs_in_full(monkeypatch):
    ledger = GraphMutationLedgerRepository()
    await _seed(ledger, 12)
    store = _store()
    await materialize_checkpoint(TENANT, ledger=ledger, store=store, every_rows=5)

    async def bad_hydrate(_descriptor):
        return b'{"v":1,"digest":"wrong","vertices":[],"edges":[]}'
    monkeypatch.setattr(store._storage(), "hydrate", bad_hydrate)  # noqa: SLF001
    tau = "2026-01-30T00:00:00+00:00"
    a = await GraphHistoryReplay(ledger, checkpoints=store).known_as_of(TENANT, tau)
    b = await GraphHistoryReplay(ledger).known_as_of(TENANT, tau)
    assert a.integrity_digest == b.integrity_digest and a.row_count == 12


@pytest.mark.asyncio
async def test_erasure_deletes_every_checkpoint_for_the_tenant(monkeypatch):
    from governance.consent import erasure_planes as planes

    ledger = GraphMutationLedgerRepository()
    await _seed(ledger, 30)
    store = _store()
    await materialize_checkpoint(TENANT, ledger=ledger, store=store, every_rows=10)
    await _node(ledger, 200, 20)
    for i in range(10):
        await _node(ledger, 300 + i, 21)
    await materialize_checkpoint(TENANT, ledger=ledger, store=store, every_rows=10)
    assert await store.latest_before(TENANT, None) is not None
    monkeypatch.setattr("graph.temporal360.history_checkpoints.HistoryCheckpointStore", lambda: store)
    assert await planes._purge_history_checkpoints(TENANT) == 2  # noqa: SLF001
    assert await store.latest_before(TENANT, None) is None
