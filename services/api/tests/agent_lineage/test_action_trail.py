"""Action trail (C4): agent → run → actions → spawned child → child's runs.

Hop strength: ``verified`` (explicit parent run, proof-carrying fact),
``inferred`` (shared trace/causation with the lineage parent's run),
``unresolved`` (bare claim). A path is as strong as its weakest hop.
"""
from __future__ import annotations

import random
from types import SimpleNamespace

import pytest

from actions.agent_lineage import checkpoint
from actions.agent_lineage.engine import LineageEngine
from actions.agent_lineage.evidence import PrincipalBinding
from actions.agent_lineage.repository import InMemoryLineageRepository, PostgresLineageRepository
from actions.agent_lineage.service import AgentLineageService
from actions.agent_lineage.trail import weakest
from tests.agent_lineage.conftest import migrated_pool
from tests.agent_lineage.test_lineage_service import _service

T = "tenant-trail"
HUMAN = "human:alice"


def _facts() -> list[dict]:
    seq = iter(range(1, 10_000))
    facts: list[dict] = []

    def fact(agent, event, minute, **extra):
        facts.append({"tenant_id": T, "source_event_id": f"ev-{next(seq)}", "source_event_type": event,
                      "agent_id": agent, "occurred_at": f"2026-11-01T10:{minute:02d}:00+00:00", **extra})

    # A: owned by the human, verified deployment, three tool calls, spawns B (verified).
    for i, tool in enumerate(("search", "fetch", "write")):
        fact("A", "agent_tool_invocation_observed", i, source_run_id="rA1", tool_name=tool,
             action_ref=f"act-A-{i}", span_id=f"sp-A-{i}", trace_id="tr-1",
             execution_verification_state="deployment_verified",
             reported_principal_ref=HUMAN, reported_principal_namespace="human")
    fact("A", "agent_subagent_spawned", 3, source_run_id="rA1", parent_agent_ref="A", child_agent_ref="B",
         trace_id="tr-1", execution_verification_state="deployment_verified")
    # B: explicit, proof-carrying parent run -> verified hop.
    fact("B", "agent_tool_invocation_observed", 4, source_run_id="rB1", parent_run_id="rA1",
         tool_name="plan", trace_id="tr-2", execution_verification_state="deployment_verified")
    fact("B", "agent_subagent_spawned", 5, source_run_id="rB1", parent_agent_ref="B", child_agent_ref="C",
         trace_id="tr-2", execution_verification_state="source_reported")
    # C: no explicit parent run, shares trace tr-2 with its lineage parent's run -> inferred.
    fact("C", "agent_tool_invocation_observed", 6, source_run_id="rC1", tool_name="pay", trace_id="tr-2",
         execution_verification_state="source_reported")
    fact("C", "agent_subagent_spawned", 7, source_run_id="rC1", parent_agent_ref="C", child_agent_ref="D",
         execution_verification_state="source_reported")
    # D: explicit parent run but unverified -> unresolved (a bare claim).
    fact("D", "agent_tool_invocation_observed", 8, source_run_id="rD1", parent_run_id="rC1",
         tool_name="transfer", execution_verification_state="source_reported")
    # E: claims a parent run that was never observed.
    fact("E", "agent_tool_invocation_observed", 9, source_run_id="rE1", parent_run_id="ghost",
         tool_name="noop", execution_verification_state="attested")
    return facts


def _fixture(facts):
    binding = PrincipalBinding(
        tenant_id=T, kind="claim", principal_entity_id=HUMAN, namespace="human", claim_ref=HUMAN,
        evidence_class="PROVIDER_ASSERTED", evidence_refs=("binding:alice",))
    return SimpleNamespace(facts=facts, authorities=[], bindings=[binding])


@pytest.fixture(params=["memory", "postgres"])
async def repo(request):
    if request.param == "memory":
        yield InMemoryLineageRepository()
        return
    async with migrated_pool() as pool:
        yield PostgresLineageRepository(pool)


def _chain(node):
    """(run_id, hop, path) down the first child at each level."""
    out = []
    while node is not None:
        out.append((node["run"]["run_id"], node["hop_strength"], node["path_strength"]))
        node = node["children"][0] if node["children"] else None
    return out


async def test_trail_walks_runs_with_weakest_hop_path_strength(repo):
    service = _service(repo, _fixture(_facts()))
    await service.reconcile(T)
    trail = await service.trail(T, "A", depth=4)
    assert len(trail["items"]) == 1
    root = trail["items"][0]
    assert root["run"]["action_count"] == 3
    assert [t["tool_name"] for t in root["run"]["tools"]] == ["fetch", "search", "write"]
    assert root["run"]["actions_sample"][0]["action_ref"] == "act-A-2"  # newest first
    assert root["run"]["spawned_agents"] == [{"agent_entity_id": "B", "strength": "verified"}]
    assert _chain(root) == [
        ("rA1", None, None),
        ("rB1", "verified", "verified"),
        ("rC1", "inferred", "inferred"),
        ("rD1", "unresolved", "unresolved"),
    ]
    c_run = root["children"][0]["children"][0]["run"]
    assert c_run["parent_link_basis"] == "shared_trace"


async def test_unobserved_parent_run_is_unresolved_and_depth_bounds_the_walk(repo):
    service = _service(repo, _fixture(_facts()))
    await service.reconcile(T)
    e = (await service.trail(T, "E"))["items"][0]["run"]
    assert (e["parent_run_id"], e["parent_link_strength"], e["parent_run_observed"]) == ("ghost", "unresolved", False)
    shallow = (await service.trail(T, "A", depth=1))["items"][0]
    assert _chain(shallow) == [("rA1", None, None), ("rB1", "verified", "verified")]
    assert shallow["children"][0]["children_truncated"] is True


async def test_agent_detail_carries_recent_runs(repo):
    service = _service(repo, _fixture(_facts()))
    await service.reconcile(T)
    detail = await service.agent_detail(T, "B")
    assert [r["run_id"] for r in detail["runs"]["recent"]] == ["rB1"]
    assert detail["runs"]["recent"][0]["parent_link_strength"] == "verified"


async def test_erasure_removes_the_subjects_runs_and_scrubs_spawn_refs(repo):
    service = _service(repo, _fixture(_facts()))
    await service.reconcile(T)
    counts = await service.erase_subject(T, ["C"])
    assert counts["runs"] >= 2  # C's own run and D's run naming C as parent agent
    assert (await service.trail(T, "C"))["items"] == []
    b_run = (await repo.runs(T, ["rB1"]))["rB1"]
    assert all(s["agent_entity_id"] != "C" for s in b_run["spawned_agents"])


def test_the_run_fold_is_order_independent():
    facts = _facts()
    reference = LineageEngine(T)
    reference.ingest(facts)
    expected = {r["run_id"]: r for r in reference.resolve().runs_upserted}
    for seed in range(5):
        shuffled = list(facts)
        random.Random(seed).shuffle(shuffled)
        engine = LineageEngine(T)
        # Arrive in two batches with a resolve between, like incremental reconciles.
        engine.ingest(shuffled[: len(shuffled) // 2])
        engine.resolve()
        engine.ingest(shuffled[len(shuffled) // 2:])
        engine.resolve()
        final = {r: engine._trail._record(T, engine._trail.runs[r], engine._lineage_parent, "x")  # noqa: SLF001
                 for r in engine._trail.runs}  # noqa: SLF001
        assert {r: {**v, "projection_version": None} for r, v in final.items()} == {
            r: {**v, "projection_version": None} for r, v in expected.items()}


def test_checkpoint_round_trip_keeps_the_trail():
    engine = LineageEngine(T)
    engine.ingest(_facts())
    engine.resolve()
    restored = checkpoint.decode(checkpoint.encode(engine), LineageEngine(T))
    for run_id, run in engine._trail.runs.items():  # noqa: SLF001
        assert restored._trail._record(T, restored._trail.runs[run_id], restored._lineage_parent, "v") == \
            engine._trail._record(T, run, engine._lineage_parent, "v")  # noqa: SLF001
    assert restored._trail.persisted == engine._trail.persisted  # noqa: SLF001


def test_weakest_hop_decides():
    assert weakest("verified", "inferred") == "inferred"
    assert weakest("inferred", "unresolved", "verified") == "unresolved"
    assert weakest(None, "verified") == "verified"
    assert weakest(None) is None


async def test_principal_trail_pages_owned_agents():
    service = _service(InMemoryLineageRepository(), _fixture(_facts()))
    await service.reconcile(T)
    page = await service.principal_trail(T, HUMAN, depth=3)
    agents = {item["agent_entity_id"]: item for item in page["items"]}
    assert "A" in agents
    assert agents["A"]["runs"][0]["run"]["run_id"] == "rA1"
    assert isinstance(service, AgentLineageService)


def test_streamed_checkpoint_bytes_equal_the_snapshot_document():
    import json

    engine = LineageEngine(T)
    engine.ingest(_facts())
    engine.resolve()
    assert json.loads(checkpoint.encode(engine)) == json.loads(
        json.dumps(checkpoint.snapshot(engine), separators=(",", ":")))


def _late_parent_facts():
    child = {"tenant_id": T, "source_event_id": "ev-child", "source_event_type": "agent_tool_invocation_observed",
             "agent_id": "B", "occurred_at": "2026-11-01T10:05:00+00:00", "source_run_id": "rB1",
             "parent_run_id": "rA1", "tool_name": "plan", "execution_verification_state": "deployment_verified"}
    parent = {"tenant_id": T, "source_event_id": "ev-parent", "source_event_type": "agent_tool_invocation_observed",
              "agent_id": "A", "occurred_at": "2026-11-01T10:00:00+00:00", "source_run_id": "rA1",
              "tool_name": "search", "execution_verification_state": "deployment_verified"}
    return child, parent


def test_a_parent_run_arriving_later_re_resolves_the_runs_that_named_it():
    # Codex review on #909: the child was persisted unresolved and never re-marked.
    child, parent = _late_parent_facts()
    engine = LineageEngine(T)
    engine.ingest([child])
    first = {r["run_id"]: r for r in engine.resolve().runs_upserted}
    assert first["rB1"]["parent_run_observed"] is False
    assert first["rB1"]["parent_link_strength"] == "unresolved"
    engine.ingest([parent])
    second = {r["run_id"]: r for r in engine.resolve().runs_upserted}
    assert second["rB1"]["parent_run_observed"] is True
    assert second["rB1"]["parent_link_strength"] == "verified"
    assert second["rB1"]["parent_agent_id"] == "A"


def test_a_checkpoint_without_the_parent_index_rebuilds_it():
    import json

    child, parent = _late_parent_facts()
    engine = LineageEngine(T)
    engine.ingest([child])
    engine.resolve()
    doc = json.loads(checkpoint.encode(engine))

    def strip(value):
        if isinstance(value, dict):
            if "$trail" in value:
                value["$trail"].pop("children_of", None)
            for item in value.values():
                strip(item)
        elif isinstance(value, list):
            for item in value:
                strip(item)
    strip(doc)
    restored = checkpoint.decode(json.dumps(doc).encode(), LineageEngine(T))
    assert restored._trail.children_of["rA1"] == {"rB1"}  # noqa: SLF001
    restored.ingest([parent])
    upserted = {r["run_id"]: r for r in restored.resolve().runs_upserted}
    assert upserted["rB1"]["parent_run_observed"] is True
