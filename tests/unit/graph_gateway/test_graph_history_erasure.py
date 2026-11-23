"""C2: history is structure only under a current erasure; KNOWN_THEN is complete.

Decisions (convergence plan §4): an erasure is a ledger tombstone (reason
``dsr_erasure``); history keeps showing that the fact existed, but since-erased
personal payloads are hidden in KNOWN_THEN and KNOWN_NOW alike. Integrity
digests still cover the raw ledger state; the served view has its own digest.
"""

from __future__ import annotations

import uuid

import pytest

from repositories.graph_mutation_ledger import (
    GraphMutationLedgerRepository,
    reset_graph_ledger_memory,
)
from shared.common.common import parse_iso
from shared.graph.mutation_models import MutationRecord

from graph.temporal360.history_replay import ERASURE_REASON, GraphHistoryReplay

TENANT = "tenant_c2"
T1 = "2026-01-01T00:00:00+00:00"
T2 = "2026-01-02T00:00:00+00:00"
T3 = "2026-01-03T00:00:00+00:00"
T4 = "2026-01-04T00:00:00+00:00"


@pytest.fixture(autouse=True)
def _reset():
    reset_graph_ledger_memory()
    yield
    reset_graph_ledger_memory()


async def _node(ledger, *, at, node_id, props, op="node_created", reason=None, key=None):
    record = MutationRecord(
        mutation_id=str(uuid.uuid4()), tenant_id=TENANT, aggregate_type="node",
        aggregate_id=node_id, operation=op, recorded_at=parse_iso(at),
        valid_from=parse_iso(at), idempotency_key=key or str(uuid.uuid4()),
        reason_code=reason, actor_id="dsr_erasure_job" if reason else None,
    )
    payload = {"kind": "node", "vertex_type": "User", "vertex_id": node_id,
               "properties": {"tenant_id": TENANT, **props}}
    assert (await ledger.append(record, payload)).inserted


async def _edge(ledger, *, at, a, b, props, revoke=False, reason=None):
    record = MutationRecord(
        mutation_id=str(uuid.uuid4()), tenant_id=TENANT, aggregate_type="edge",
        aggregate_id=f"{a}|KNOWS|{b}", operation="edge_tombstoned" if revoke else "edge_created",
        recorded_at=parse_iso(at), valid_from=parse_iso(at),
        idempotency_key=str(uuid.uuid4()), reason_code=reason,
    )
    payload = (
        {"kind": "edge_revocation", "edge_type": "KNOWS", "from_vertex_id": a,
         "to_vertex_id": b, "reason": reason or "corrected"}
        if revoke else
        {"kind": "edge", "edge_type": "KNOWS", "from_vertex_id": a, "to_vertex_id": b,
         "properties": {"tenant_id": TENANT, **props}}
    )
    assert (await ledger.append(record, payload)).inserted


async def _seed_then_erase(ledger):
    await _node(ledger, at=T1, node_id="alice", props={"email": "a@example.test", "kind": "human"})
    await _node(ledger, at=T1, node_id="bob", props={"email": "b@example.test"})
    await _edge(ledger, at=T2, a="alice", b="bob", props={"note": "met at conf"})
    await _node(ledger, at=T3, node_id="alice", props={"email": "a2@example.test"}, op="node_versioned")
    # Erasure at T4: edges tombstoned, the subject vertex tombstoned and blanked.
    await _edge(ledger, at=T4, a="alice", b="bob", props={}, revoke=True, reason=ERASURE_REASON)
    await _node(ledger, at=T4, node_id="alice", props={"email": "", "erased": True},
                op="node_tombstoned", reason=ERASURE_REASON)


@pytest.mark.asyncio
async def test_known_then_before_erasure_shows_structure_not_payload():
    ledger = GraphMutationLedgerRepository()
    await _seed_then_erase(ledger)
    replay = GraphHistoryReplay(ledger)

    then = await replay.known_as_of(TENANT, T2)
    alice = then.state.vertices["alice"]
    assert "email" not in alice.properties
    assert alice.properties["redacted"] == "structure_only"
    assert alice.properties["kind"] == "human"  # structural keys survive
    # The relationship still existed then; its payload is hidden.
    (edge,) = [e for e in then.state.edges if e.from_vertex_id == "alice"]
    assert "note" not in edge.properties
    # A vertex nobody erased is served untouched.
    assert then.state.vertices["bob"].properties["email"] == "b@example.test"
    assert then.redaction == {"policy": "structure_only", "vertices": 1, "edges": 1}


@pytest.mark.asyncio
async def test_integrity_digest_is_stable_across_the_erasure():
    ledger = GraphMutationLedgerRepository()
    await _node(ledger, at=T1, node_id="alice", props={"email": "a@example.test"})
    replay = GraphHistoryReplay(ledger)
    before = await replay.known_as_of(TENANT, T2)
    assert before.redaction is None and before.state.digest == before.integrity_digest

    await _node(ledger, at=T4, node_id="alice", props={"email": "", "erased": True},
                op="node_tombstoned", reason=ERASURE_REASON)
    after = await replay.known_as_of(TENANT, T2)
    assert after.integrity_digest == before.integrity_digest
    assert await replay.digest_known_as_of(TENANT, T2) == before.integrity_digest
    assert after.state.digest != after.integrity_digest  # served view is marked


@pytest.mark.asyncio
async def test_subject_timeline_keeps_changes_but_hides_erased_values():
    ledger = GraphMutationLedgerRepository()
    await _seed_then_erase(ledger)
    history = await GraphHistoryReplay(ledger).subject_history(TENANT, "alice", as_of=T3)
    assert history.present and "email" not in history.vertex
    superseded = [e for e in history.events if e.kind == "vertex_superseded"]
    assert superseded[0].changed["email"] == {"before": "[erased]", "after": "[erased]"}
    assert history.redaction["policy"] == "structure_only"
    assert history.digest != history.integrity_digest
    # A non-erased subject keeps its full timeline.
    bob = await GraphHistoryReplay(ledger).subject_history(TENANT, "bob")
    assert bob.vertex["email"] == "b@example.test" and bob.redaction is None


@pytest.mark.asyncio
async def test_known_then_reads_past_the_old_thousand_row_ceiling():
    ledger = GraphMutationLedgerRepository()
    for i in range(1205):
        await _node(ledger, at=T1, node_id=f"n{i}", props={"i": i})
    then = await GraphHistoryReplay(ledger).known_as_of(TENANT, T2)
    assert then.row_count == 1205 and len(then.state.vertices) == 1205
    assert then.truncated is False


@pytest.mark.asyncio
async def test_the_erasure_index_reads_every_row_with_no_ceiling(monkeypatch):
    """Codex #907: the privacy index pages to completion (Postgres path)."""
    import repositories.graph_mutation_ledger as ledger_module

    rows = [{"ledger_offset": i, "tenant_id": TENANT, "reason_code": ERASURE_REASON,
             "operation": "node_tombstoned", "aggregate_id": f"v{i}",
             "payload": {"kind": "node", "vertex_id": f"v{i}"}} for i in range(5)]
    calls = []

    class _Pool:
        async def fetch(self, sql, tenant_id, reason_code, after):
            calls.append(after)
            page = [r for r in rows if r["ledger_offset"] > after][:2]
            return page

    async def _pool():
        return _Pool()

    async def _schema(self, pool):
        return None

    monkeypatch.setattr(ledger_module, "get_pool", _pool)
    monkeypatch.setattr(GraphMutationLedgerRepository, "_ensure_schema", _schema)
    got = await GraphMutationLedgerRepository().list_erasure_records(TENANT, page_size=2)
    assert [r["aggregate_id"] for r in got] == [f"v{i}" for i in range(5)]
    assert calls == [-1, 1, 3]
