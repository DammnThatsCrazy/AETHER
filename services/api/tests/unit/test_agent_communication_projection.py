"""WO-15 3.8: agent ↔ agent communication in the Agent, Execution and Communication 360 frames."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from actions.agent_communication import projection
from actions.agent_communication.capture import from_report
from actions.agent_communication.graph import CommunicationGraphProjector
from actions.agent_communication.service import AgentCommunicationService
from actions.agent_communication.store import (
    AgentCommunicationAnalysisRepository,
    AgentCommunicationInterpretationRepository,
    AgentCommunicationObservationRepository,
)
from actions.agent_communication.translation import TranslationCacheRepository
from repositories import repos

TENANT = "tenant-1"
OTHER = "tenant-2"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(projection, "_enabled", lambda: True)


def run(coro):
    return asyncio.run(coro)


def _entry(ref, resolved):
    if ref.startswith("tool:"):
        return {"ref": ref, "status": "not_agent"}
    if ref in resolved:
        return {"ref": ref, "status": "resolved", "canonical_agent_entity_id": f"agent:{ref}"}
    return {"ref": ref, "status": "unresolved"}


def _row(oid, sender, recipients, *, tenant=TENANT, at=T0, channel="direct_message", decode="decoded",
         run_id=None, resolved=("planner", "coder", "reviewer"), lang=None, digest=None, delegation=None,
         resource=None, op=None):
    resolution = {"sender": _entry(sender, resolved), "recipients": [_entry(r, resolved) for r in recipients]}
    sender_id = resolution["sender"].get("canonical_agent_entity_id")
    return {
        "tenant_id": tenant, "observation_id": oid, "occurred_at": at.isoformat(), "sender": sender,
        "recipients": list(recipients), "channel": channel, "transport": "mcp", "payload_kind": "natural_language",
        "decode_state": decode, "opaque_reason": "encrypted" if decode == "opaque" else None, "run_id": run_id,
        "delegation_id": delegation, "language": lang, "payload_digest": digest, "resource_ref": resource,
        "resource_operation": op, "resolution": resolution, "sender_agent_entity_id": sender_id,
        "recipient_agent_entity_ids": sorted(e["canonical_agent_entity_id"] for e in resolution["recipients"]
                                             if e.get("canonical_agent_entity_id")),
        "payload_stored": True, "payload_retention": "bodies_30d",
    }


async def _seed(rows, analysis=None):
    store = AgentCommunicationObservationRepository()
    for row in rows:
        await store.save(row)
    if analysis is not None:
        await AgentCommunicationAnalysisRepository().replace(TENANT, analysis)


# ── flag and identity gates ─────────────────────────────────────────────────

def test_flag_off_reads_nothing_and_says_disabled():
    assert projection._enabled() is False  # FEATURE_AGENT_COMMUNICATIONS defaults off
    for view in (run(projection.agent_view(TENANT, "agent:planner")), run(projection.run_view(TENANT, "r1")),
                 run(projection.message_view(TENANT, "m1"))):
        assert view["state"] == "disabled" and "metadata_only" in view["contentPolicy"]


def test_unresolved_agent_is_unknown_not_empty(enabled):
    view = run(projection.agent_view(TENANT, None))
    assert view["state"] == "unknown" and "unresolved" in view["reason"]


def test_failed_read_is_unavailable_never_empty(enabled):
    class Broken:
        async def find_many(self, **_):
            raise RuntimeError("db down")

        async def list_for_tenant(self, *_a, **_kw):
            raise RuntimeError("db down")

    view = run(projection.agent_view(TENANT, "agent:planner", observations=Broken(),
                                     analyses=AgentCommunicationAnalysisRepository()))
    assert view["state"] == "unavailable" and view["reason"] == "read_failed:RuntimeError"


# ── Agent 360 / Communication 360 agent subject ─────────────────────────────

def test_a_peers_evidence_is_newest_first_across_both_directions(enabled):
    # Five older outbound messages and one newer inbound one: the inbound
    # message behind lastAt comes first and is not crowded out by the cap.
    rows = [_row(f"out{i}", "planner", ["coder"], at=T0 + timedelta(minutes=i)) for i in range(5)]
    rows.append(_row("in1", "coder", ["planner"], at=T0 + timedelta(days=1)))
    run(_seed(rows))
    view = run(projection.agent_view(TENANT, "agent:planner"))
    coder = next(p for p in view["peers"] if p["peer"] == "agent:coder")
    assert coder["lastAt"] == (T0 + timedelta(days=1)).isoformat()
    assert coder["evidenceRefs"][0]["id"] == "in1"
    assert [e["id"] for e in coder["evidenceRefs"]] == ["in1", "out4", "out3", "out2", "out1"][
        :projection.MAX_EVIDENCE]


def test_agent_view_joins_sent_and_received_through_the_canonical_id(enabled):
    run(_seed([
        _row("m1", "planner", ["coder"], at=T0, lang="ja"),
        _row("m2", "planner", ["coder"], at=T0 + timedelta(minutes=1), decode="opaque"),
        _row("m3", "coder", ["planner"], at=T0 + timedelta(minutes=2)),
        _row("m4", "planner", ["tool:search"], at=T0 + timedelta(minutes=3), channel="tool_call"),
        _row("m5", "planner", ["ghost"], at=T0 + timedelta(minutes=4)),
        _row("m6", "reviewer", ["coder"], at=T0 + timedelta(minutes=5)),  # does not involve the planner
    ]))
    view = run(projection.agent_view(TENANT, "agent:planner"))
    assert view["state"] == "available" and view["binding"] == "exact_crosswalk_canonical_agent"
    assert view["counts"] == {"sent": 4, "received": 1, "peers": 2}
    coder = next(p for p in view["peers"] if p["peer"] == "agent:coder")
    assert (coder["sent"], coder["received"], coder["peerResolved"]) == (2, 1, True)
    assert coder["decodeStates"] == {"decoded": 2, "opaque": 1}
    assert coder["firstAt"] == T0.isoformat() and len(coder["evidenceRefs"]) == 3
    ghost = next(p for p in view["peers"] if p["peer"] == "ghost")
    assert ghost["peerResolved"] is False and ghost["peerAgentEntityId"] is None
    assert view["toolCalls"] == {"search": 1} and view["languages"] == {"ja": 1}
    assert view["channels"] == {"direct_message": 4, "tool_call": 1}
    # The tool is not a peer agent.
    assert all(not p["peer"].startswith("tool:") for p in view["peers"])


def test_agent_view_is_tenant_scoped(enabled):
    run(_seed([_row("m1", "planner", ["coder"], tenant=OTHER), _row("m2", "coder", ["planner"], tenant=OTHER)]))
    view = run(projection.agent_view(TENANT, "agent:planner"))
    assert view["state"] == "missing" and view["counts"]["sent"] == 0 and view["peers"] == []


def test_unresolved_runtime_ref_never_joins_a_canonical_agent(enabled):
    run(_seed([_row("m1", "planner", ["coder"], resolved=())]))
    assert run(projection.agent_view(TENANT, "agent:planner"))["state"] == "missing"


def test_agent_view_carries_contact_assessments_and_own_swarms(enabled):
    analysis = {
        "analysis_run_id": "aca-run-1",
        "contacts": [{"sender_agent_entity_id": "agent:planner", "recipient_agent_entity_id": "agent:coder",
                      "authority": "denied", "coverage": "covered", "off_roster": True,
                      "roster_evidence_ref": "declared_tree:r1", "initiation_evidence_ref": "m1",
                      "root_run_id": "r1"}],
        "swarms": [{"swarm_id": "s1", "basis": "declared_tree", "members": ["planner", "coder"], "signals": [],
                    "root_run_id": "r1"},
                   {"swarm_id": "s2", "basis": "inferred", "members": ["x", "y"], "signals": ["timing"]}],
    }
    run(_seed([_row("m1", "planner", ["coder"], run_id="r1")], analysis))
    view = run(projection.agent_view(TENANT, "agent:planner"))
    coder = view["peers"][0]
    assert coder["contactAssessment"]["off_roster"] is True
    assert coder["contactAssessment"]["roster_evidence_ref"] == "declared_tree:r1"
    assert [s["swarm_id"] for s in view["swarms"]] == ["s1"] and view["analysisRunId"] == "aca-run-1"


def test_agent_view_reports_truncation(enabled):
    run(_seed([_row(f"m{i}", "planner", ["coder"], at=T0 + timedelta(seconds=i)) for i in range(4)]))
    view = run(projection.agent_view(TENANT, "agent:planner", limit=2))
    assert view["state"] == "degraded" and view["truncated"] is True and view["counts"]["sent"] == 2


# ── Execution 360 ───────────────────────────────────────────────────────────

def test_run_view_orders_the_run_in_event_time(enabled):
    run(_seed([
        _row("m2", "coder", ["tool:fs"], at=T0 + timedelta(seconds=2), run_id="r1", channel="tool_call"),
        _row("m1", "planner", ["coder"], at=T0, run_id="r1", delegation="d1"),
        _row("m3", "coder", ["planner"], at=T0 + timedelta(seconds=3), run_id="r1", resource="file:plan.md",
             op="write"),
        _row("x", "planner", ["coder"], run_id="r2"),
        _row("y", "planner", ["coder"], run_id="r1", tenant=OTHER),
    ]))
    view = run(projection.run_view(TENANT, "r1"))
    assert view["state"] == "available" and view["count"] == 3
    assert [s["observationId"] for s in view["steps"]] == ["m1", "m2", "m3"]
    assert view["steps"][0]["delegationId"] == "d1" and view["steps"][1]["tool"] == "fs"
    assert view["steps"][2]["resourceOperation"] == "write"
    assert run(projection.run_view(TENANT, "nope"))["state"] == "missing"
    assert run(projection.run_view(TENANT, None))["state"] == "unknown"


# ── Communication 360 message subject ───────────────────────────────────────

def test_message_view_has_layers_but_no_body(enabled):
    run(_seed([_row("m1", "planner", ["coder"], lang="ja", digest="sha256:abc")]))
    run(AgentCommunicationInterpretationRepository().save_all(TENANT, [{
        "interpretation_id": "i1", "source_observation_id": "m1", "method": "structural_cluster",
        "method_version": "structure-1", "statement": "s", "confidence": 0.4, "evidence_refs": ["m1"],
        "evidence_count": 1, "layer": "interpretation"}], run_id="aca-run-1"))
    cache = TranslationCacheRepository()
    run(cache.insert_if_absent("act_1", {"tenant_id": TENANT, "translation_id": "act_1",
                                         "payload_digest": "sha256:abc", "target_language": "en",
                                         "text": "hello"}, TENANT))
    run(cache.insert_if_absent("act_2", {"tenant_id": OTHER, "translation_id": "act_2",
                                         "payload_digest": "sha256:abc", "target_language": "fr",
                                         "text": "bonjour"}, OTHER))
    view = run(projection.message_view(TENANT, "m1"))
    assert view["state"] == "available" and view["bodyStored"] is True
    assert view["translationsCached"] == ["en"]
    assert [i["interpretation_id"] for i in view["interpretations"]] == ["i1"]
    assert view["interpretations"][0]["review_state"] == "unreviewed"
    assert view["layers"]["decoded_content"].endswith("/observations/m1/render")
    flat = repr(view)
    assert "hello" not in flat and "bonjour" not in flat
    assert run(projection.message_view(OTHER, "m1"))["state"] == "missing"


# ── store denormalization and attachment ────────────────────────────────────

class _Bindings:
    def __init__(self, pairs):
        self.rows = [{"tenant_id": TENANT, "source_agent_ref": ref, "canonical_agent_entity_id": canonical,
                      "status": "active", "binding_authority": "tenant_admin_explicit", "id": f"b-{ref}"}
                     for ref, canonical in pairs.items()]

    async def find_many(self, filters=None, limit=50, **_kw):
        return [r for r in self.rows if all(r.get(k) == v for k, v in (filters or {}).items())][:limit]


class _Audit:
    async def record(self, **_kw):
        return None


class _NoGraph:
    async def __call__(self, mutations, *, tenant_id, trace_id):
        return SimpleNamespace(graph_projection_status="persisted")


def test_ingested_rows_carry_canonical_agents_and_reach_the_view(enabled):
    service = AgentCommunicationService(crosswalk_repo=_Bindings({"planner": "agent:planner", "coder": "agent:coder"}),
                                        audit=_Audit(), graph=CommunicationGraphProjector(_NoGraph()))
    report = {"observation_id": "m1", "occurred_at": T0.isoformat(), "sender": "planner",
              "recipients": ["coder", "ghost"], "channel": "direct_message", "transport": "mcp",
              "payload_text": "Draft the refund email."}
    run(service.ingest(TENANT, [from_report(TENANT, report)], source="report"))
    row = run(service.get(TENANT, "m1"))
    assert row["sender_agent_entity_id"] == "agent:planner"
    assert row["recipient_agent_entity_ids"] == ["agent:coder"]
    coder_view = run(projection.agent_view(TENANT, "agent:coder"))
    assert coder_view["counts"]["received"] == 1 and coder_view["peers"][0]["peer"] == "agent:planner"


_EVIDENCED = {"state": "available", "evidenceRef": {"id": "m1", "type": "event",
                                                    "source": "agent_communication_observations"}}


def _section(section_id, state, content=None):
    from shared.intelligence_projections.contracts import ProjectionSection

    return ProjectionSection(id=section_id, state=state, content=content)


def test_attach_adds_to_the_interactions_section_only():
    sections = [SimpleNamespace(id="summary", content={}, state="available"),
                SimpleNamespace(id="interactions", content={"a": 1}, state="available")]
    projection.attach(sections, {"state": "available"})
    assert sections[1].content == {"a": 1, "agentToAgent": {"state": "available"}}
    assert "agentToAgent" not in sections[0].content


def test_attach_lifts_a_section_the_provider_left_empty_so_the_frame_shows_it():
    # A frame shows only available sections: an empty interactions section
    # holding an evidenced view would otherwise hide it.
    sections = [_section("interactions", "empty", {"items": []})]
    projection.attach(sections, _EVIDENCED)
    assert sections[0].state == "available" and sections[0].content["agentToAgent"] == _EVIDENCED


def test_attach_never_lifts_a_section_the_provider_read_and_found_degraded():
    sections = [_section("interactions", "degraded", {"items": [1]})]
    projection.attach(sections, _EVIDENCED)
    assert sections[0].state == "degraded" and sections[0].content["agentToAgent"] == _EVIDENCED


def test_attach_adds_the_first_named_section_when_the_result_has_none():
    sections = [_section("summary", "available", {})]
    projection.attach(sections, _EVIDENCED, section_ids=("message_inventory", "evidence_trace"))
    assert [s.id for s in sections] == ["summary", "message_inventory"]
    assert sections[1].state == "available" and sections[1].content == {"agentToAgent": _EVIDENCED}


def test_attach_reaches_every_named_section_present():
    sections = [_section("message_inventory", "unknown", {}), _section("evidence_trace", "unknown", {})]
    projection.attach(sections, _EVIDENCED, section_ids=("interactions", "message_inventory", "evidence_trace"))
    assert [s.state for s in sections] == ["available", "available"]
    assert all(s.content["agentToAgent"] == _EVIDENCED for s in sections)


@pytest.mark.parametrize("view", [
    {"state": "missing", "reason": "no rows"}, {"state": "disabled"}, {"state": "unknown"},
    {"state": "available"},  # nothing cited: nothing to show
])
def test_attach_never_adds_or_lifts_for_a_view_with_nothing_to_show(view):
    sections = [_section("interactions", "empty", {})]
    projection.attach(sections, view)
    assert sections[0].state == "empty" and sections[0].content["agentToAgent"] == view
    bare = [_section("summary", "available", {})]
    projection.attach(bare, view)
    assert [s.id for s in bare] == ["summary"]


def _subject(kind="execution", subject_id="run-1"):
    from shared.intelligence_projections.contracts import ProjectionSubject

    return ProjectionSubject(kind=kind, id=subject_id)


def _step(oid, channel):
    return {"observationId": oid, "channel": channel,
            "evidenceRef": {"id": oid, "type": "event", "source": "agent_communication_observations"}}


def test_slot_claims_is_one_observed_claim_routed_to_the_named_slots():
    view = {"state": "available", "steps": [_step("m1", "direct_message"), _step("m2", "tool_call")]}
    (claim,) = projection.slot_claims(view, _subject(), ("inputs_outputs",))
    assert claim.kind == "agent_communication_observed" and claim.domainSlotIds == ["inputs_outputs"]
    assert claim.claimState.value == "observed"
    assert [e.id for e in claim.evidenceRefs] == ["m1", "m2"]
    # Observation only: the claim never asserts meaning, authority or authorship.
    assert any("not established" in line for line in claim.claims)
    (tools,) = projection.slot_claims(view, _subject(), ("tool_calls",), channels=frozenset({"tool_call"}))
    assert [e.id for e in tools.evidenceRefs] == ["m2"]


def test_slot_claims_cites_peer_evidence_and_message_evidence():
    agent = {"state": "available", "peers": [{"evidenceRefs": [_EVIDENCED["evidenceRef"]]}]}
    assert [e.id for e in projection.slot_claims(agent, _subject("agent", "a"), ("message_inventory",))[0]
            .evidenceRefs] == ["m1"]
    message = {**_EVIDENCED, "sourceEvidence": {"channel": "direct_message"}}
    assert projection.slot_claims(message, _subject("message", "m1"), ("evidence_trace",))[0].evidenceRefs[0].id == "m1"


def test_slot_claims_is_bounded_and_empty_when_nothing_is_cited():
    view = {"state": "available", "steps": [_step(f"m{i}", "direct_message") for i in range(40)]}
    (claim,) = projection.slot_claims(view, _subject(), ("inputs_outputs",))
    assert len(claim.evidenceRefs) == projection.MAX_CLAIM_REFS
    assert projection.slot_claims({"state": "missing"}, _subject(), ("inputs_outputs",)) == []
    assert projection.slot_claims({"state": "disabled"}, _subject(), ("inputs_outputs",)) == []
    assert projection.slot_claims({"state": "available", "steps": [_step("m1", "direct_message")]},
                                  _subject(), ("tool_calls",), channels=frozenset({"tool_call"})) == []


def test_historical_window_is_not_answered_from_the_current_read(enabled):
    run(_seed([_row("m1", "planner", ["coder"])]))
    view = run(projection.agent_view(TENANT, "agent:planner", historical=True))
    assert view["state"] == "unknown" and "historical" in view["reason"]


def test_projection_routes_need_agent_behavior_and_stay_tenant_scoped(enabled, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from actions.agent_communication import routes
    from shared.auth.auth import Role, TenantContext

    run(_seed([_row("m1", "planner", ["coder"], run_id="r1"), _row("x", "planner", ["coder"], tenant=OTHER)]))

    def client(permissions):
        app = FastAPI()

        @app.middleware("http")
        async def tenant(request, call_next):
            request.state.tenant = TenantContext(tenant_id=TENANT, user_id="u-1", role=Role.EDITOR,
                                                 permissions=list(permissions))
            return await call_next(request)

        app.include_router(routes.router)
        return TestClient(app)

    base = "/v1/agent-communications"
    denied = client(("read",))
    assert denied.get(f"{base}/agents/agent:planner/contacts").status_code == 403
    ok = client(("read", "agent_behavior"))
    contacts = ok.get(f"{base}/agents/agent:planner/contacts").json()
    assert contacts["state"] == "available" and contacts["counts"]["sent"] == 1
    assert [s["observationId"] for s in ok.get(f"{base}/runs/r1").json()["steps"]] == ["m1"]
    assert ok.get(f"{base}/observations/m1/detail").json()["bodyStored"] is True
    assert ok.get(f"{base}/observations/x/detail").status_code == 404
