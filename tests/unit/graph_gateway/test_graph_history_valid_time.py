"""Valid-time selection (C2): what held in the world at v, as known at τ.

Knowledge time picks the ledger prefix; valid time picks and orders the rows
inside it. A late-arriving backfill lands where it held in the world, and a
change already known but not yet in effect at v is excluded.
"""

from __future__ import annotations

import uuid

import pytest

from graph.temporal360.history_replay import GraphHistoryReplay, select_valid_rows
from repositories.graph_mutation_ledger import GraphMutationLedgerRepository, reset_graph_ledger_memory
from shared.common.common import BadRequestError, parse_iso
from shared.graph.mutation_models import MutationRecord

TENANT = "tenant_valid"


@pytest.fixture(autouse=True)
def _reset():
    reset_graph_ledger_memory()
    yield
    reset_graph_ledger_memory()


async def _node(ledger, *, recorded: str, valid: str | None, node_id: str, status: str, key: str,
                valid_to: str | None = None, op: str = "node_created"):
    record = MutationRecord(
        mutation_id=str(uuid.uuid4()), tenant_id=TENANT, aggregate_type="node", aggregate_id=node_id,
        operation=op, recorded_at=parse_iso(recorded),
        valid_from=parse_iso(valid) if valid else None,
        valid_to=parse_iso(valid_to) if valid_to else None, idempotency_key=key)
    payload = {"kind": "node", "vertex_type": "User", "vertex_id": node_id,
               "properties": {"tenant_id": TENANT, "kind": "human", "status": status}}
    assert (await ledger.append(record, payload)).inserted


async def _edge(ledger, *, recorded: str, valid: str, key: str, revoke: bool = False):
    record = MutationRecord(
        mutation_id=str(uuid.uuid4()), tenant_id=TENANT, aggregate_type="edge", aggregate_id="a:b:WORKS_AT",
        operation="edge_expired" if revoke else "edge_created", recorded_at=parse_iso(recorded),
        valid_from=parse_iso(valid), idempotency_key=key)
    payload = ({"kind": "edge_revocation", "edge_type": "WORKS_AT", "from_vertex_id": "a",
                "to_vertex_id": "b", "reason": "ended"} if revoke else
               {"kind": "edge", "edge_type": "WORKS_AT", "from_vertex_id": "a", "to_vertex_id": "b",
                "properties": {"tenant_id": TENANT}})
    assert (await ledger.append(record, payload)).inserted


async def _scenario(ledger):
    # a joined in January but Aether learned in March (late arrival / backfill).
    await _node(ledger, recorded="2026-03-01T00:00:00+00:00", valid="2026-01-01T00:00:00+00:00",
                node_id="a", status="active", key="a")
    await _node(ledger, recorded="2026-03-01T00:00:00+00:00", valid="2026-01-01T00:00:00+00:00",
                node_id="b", status="active", key="b")
    await _edge(ledger, recorded="2026-03-02T00:00:00+00:00", valid="2026-01-15T00:00:00+00:00", key="e")
    # Announced in March, effective in June: already known, not yet in effect at May.
    await _node(ledger, recorded="2026-03-10T00:00:00+00:00", valid="2026-06-01T00:00:00+00:00",
                node_id="a", status="archived", key="a2", op="node_versioned")
    await _edge(ledger, recorded="2026-03-11T00:00:00+00:00", valid="2026-06-01T00:00:00+00:00",
                key="e-end", revoke=True)


@pytest.mark.asyncio
async def test_a_backfill_lands_where_it_held_in_the_world():
    ledger = GraphMutationLedgerRepository()
    await _scenario(ledger)
    replay = GraphHistoryReplay(ledger)
    # World February, as known now: the backfilled employment holds.
    feb = await replay.valid_as_of(TENANT, "2026-02-01T00:00:00+00:00")
    assert set(feb.state.vertices) == {"a", "b"}
    assert [e.edge_type for e in feb.state.edges if not e.properties.get("revoked")] == ["WORKS_AT"]
    assert feb.valid_at == "2026-02-01T00:00:00+00:00" and feb.future_valid_rows == 2
    # World February, as known in February: Aether had not learned any of it yet.
    known_feb = await replay.valid_as_of(TENANT, "2026-02-01T00:00:00+00:00",
                                         known_at="2026-02-01T00:00:00+00:00")
    assert known_feb.state.vertices == {} and known_feb.state.edges == []


@pytest.mark.asyncio
async def test_a_known_change_that_takes_effect_later_is_excluded():
    ledger = GraphMutationLedgerRepository()
    await _scenario(ledger)
    replay = GraphHistoryReplay(ledger)
    may = await replay.valid_as_of(TENANT, "2026-05-01T00:00:00+00:00")
    assert may.state.vertices["a"].properties["status"] == "active"
    assert not any(e.properties.get("revoked") for e in may.state.edges)
    july = await replay.valid_as_of(TENANT, "2026-07-01T00:00:00+00:00")
    assert july.state.vertices["a"].properties["status"] == "archived"
    assert all(e.properties.get("revoked") for e in july.state.edges)
    # Valid-time and knowledge-time answers are different questions.
    known_may = await replay.known_as_of(TENANT, "2026-05-01T00:00:00+00:00")
    assert known_may.state.vertices["a"].properties["status"] == "archived"


@pytest.mark.asyncio
async def test_rows_without_world_time_fall_back_to_recorded_time_and_valid_to_ends_an_assertion():
    ledger = GraphMutationLedgerRepository()
    await _node(ledger, recorded="2026-01-10T00:00:00+00:00", valid=None, node_id="c", status="active", key="c")
    await _node(ledger, recorded="2026-01-10T00:00:00+00:00", valid="2026-01-01T00:00:00+00:00",
                valid_to="2026-01-05T00:00:00+00:00", node_id="d", status="trial", key="d")
    replay = GraphHistoryReplay(ledger)
    assert set((await replay.valid_as_of(TENANT, "2026-01-03T00:00:00+00:00")).state.vertices) == {"d"}
    assert set((await replay.valid_as_of(TENANT, "2026-01-20T00:00:00+00:00")).state.vertices) == {"c"}


@pytest.mark.asyncio
async def test_a_naive_instant_is_rejected():
    replay = GraphHistoryReplay(GraphMutationLedgerRepository())
    with pytest.raises(BadRequestError):
        await replay.valid_as_of(TENANT, "2026-01-01T00:00:00")
    with pytest.raises(BadRequestError):
        await replay.valid_as_of(TENANT, "2026-01-01T00:00:00+00:00", known_at="yesterday")


def test_ties_keep_ledger_order():
    rows = [{"ledger_offset": 2, "valid_from": "2026-01-01T00:00:00+00:00", "operation": "node_versioned"},
            {"ledger_offset": 1, "valid_from": "2026-01-01T00:00:00+00:00", "operation": "node_created"}]
    selected, future = select_valid_rows(rows, "2026-02-01T00:00:00+00:00")
    assert [r["ledger_offset"] for r in selected] == [1, 2] and future == 0


@pytest.mark.asyncio
async def test_temporal360_serves_the_world_state_at_valid_at():
    from graph.temporal360.provider import LedgerTemporalReader

    ledger = GraphMutationLedgerRepository()
    await _scenario(ledger)
    reader = LedgerTemporalReader(GraphHistoryReplay(ledger))
    may = await reader.subject_history(tenant_id=TENANT, subject_id="a", valid_at="2026-05-01T00:00:00+00:00")
    july = await reader.subject_history(tenant_id=TENANT, subject_id="a", valid_at="2026-07-01T00:00:00+00:00")
    assert may.present and july.present
    assert len(july.events) > len(may.events)


def test_projection_and_frame_requests_reject_a_naive_valid_at():
    from shared.intelligence_projections.contracts import Experience360FrameRequest, ProjectionSubject

    with pytest.raises(ValueError):
        Experience360FrameRequest(surfaceId="profile360", tenantId="t", subject=ProjectionSubject(kind="entity", id="a"),
                                  validAt="2026-01-01T00:00:00")
    ok = Experience360FrameRequest(surfaceId="profile360", tenantId="t", subject=ProjectionSubject(kind="entity", id="a"),
                                   validAt="2026-01-01T00:00:00Z")
    assert ok.validAt == "2026-01-01T00:00:00Z"
