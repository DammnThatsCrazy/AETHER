"""Agent360 / Profile360 behavior read models, routes and query capabilities (WO-110–WO-132)."""
from __future__ import annotations

import dataclasses
import itertools
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from shared.auth.auth import Role

import actions.agent.deployment_routes as agent_routes
from ingestion.silver import writer as silver_writer
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior.facts import normalize_rows
from intelligence.agent_behavior.read_models import (
    QUERY_CAPABILITIES, agent360_behavior, communications, decision_detail, human_agent_coupling,
    human_overrides, profile360_agents, run_capability,
)
from repositories.repos import reset_in_memory_stores
from shared.common.common import NotFoundError

FIXTURE = json.loads((Path(__file__).resolve().parents[4] / "tests/fixtures/agent_behavior/golden_scenarios.json").read_text())
T = FIXTURE["tenant_id"]


def _events(sid):
    return [{"messageId": ev["id"], "type": ev["type"], "tenantId": T, "timestamp": ev["at"],
             "properties": {"agentId": ev["agent"], **ev["properties"]}}
            for ev in next(s for s in FIXTURE["scenarios"] if s["id"] == sid)["events"]]


def _facts(events):
    rows = [r for e in events for r in AgentExecutionProjector().project(e).rows]
    return normalize_rows(rows, T)


def _extra(i, etype, agent, **props):
    return {"messageId": f"rm-{i:03d}", "type": etype, "tenantId": T,
            "timestamp": f"2026-10-22T14:00:{i:02d}Z", "properties": {"agentId": agent, **props}}


def test_agent360_sections_report_state_and_blind_spots():
    facts = _facts(_events("GS-A"))
    rm = agent360_behavior(facts, "gsa-orch")
    sec = rm["sections"]
    assert sec["identity"]["data"]["agent"]["recognition"] == "probable_agent"
    assert all(cl["merge_eligible"] is False for cl in sec["identity"]["data"]["resolver_claims"])
    assert sec["authority"]["state"] == "unavailable" and sec["value"]["state"] == "unavailable"
    assert sec["behavior"]["state"] == "available"
    assert [a["agent"] for a in sec["journey"]["data"]["agents"]] == ["gsa-orch", "gsa-wkr-flights", "gsa-wkr-hotels"]
    assert "memory" in sec["observability"]["data"]["not_observed_families"]
    assert sec["influence"]["data"]["by_state"]["observed"] == 2
    assert agent360_behavior(facts, "nobody")["sections"]["behavior"]["state"] == "unavailable"
    assert agent360_behavior(facts, "gsa-orch", truncated=True)["sections"]["behavior"]["state"] == "partial"


def test_decision_detail_for_gs_c():
    facts = _facts(_events("GS-C"))
    detail = decision_detail(facts, "derived:gsc-buyer:gsc-task-buy")
    assert detail["envelope"]["disposition"]["disposition"] == "constrained_non_action"
    assert detail["counterfactual"]["status"] == "hypothetical"
    assert detail["attribution"]["factors"][0]["factor"] == "constraint_removed_alternative"
    assert decision_detail(facts, "missing") is None


def test_profile360_overrides_coupling_and_communications():
    events = _events("GS-A") + [
        _extra(1, "agent_authorization_requested", "gsa-orch", authorizationId="az1"),
        _extra(5, "agent_authorization_granted", "gsa-orch", authorizationId="az1", approverActorId="gsa-person-1"),
        _extra(6, "agent_human_override_observed", "gsa-orch", decisionId="dz", overriddenBy="gsa-person-1",
               humanOverride=True),
        _extra(7, "agent_execution_succeeded", "gsa-orch", decisionId="dz"),
        _extra(8, "agent_message_sent_observed", "gsa-orch", threadId="th1"),
        _extra(9, "agent_message_generated", "gsa-orch", threadId="th1"),
    ]
    facts = _facts(events)
    grants = [{"delegation_id": "gsa-del-1", "grantor_entity_id": "gsa-person-1", "grantee_entity_id": "gsa-orch"}]
    prof = profile360_agents("gsa-person-1", facts, grants)
    assert prof["identity_merge"] == "not_performed"
    assert prof["agents"][0] == {**prof["agents"][0], "agent_ref": "gsa-orch", "link_basis": "recorded_grant"}
    coupling = human_agent_coupling("gsa-person-1", facts, ["gsa-orch"])
    assert coupling["approval_requests"] == 1 and coupling["approval_latency_seconds_median"] == 4.0
    [ov] = human_overrides(facts)
    assert ov["overridden_by"]["value"] == "gsa-person-1" and ov["outcome_after"] == "agent_execution_succeeded"
    comms = communications(facts, "gsa-orch")
    assert comms["threads"] == 1 and comms["content"] == "not_stored"


def test_query_capabilities_are_closed():
    facts = _facts(_events("GS-A"))
    assert set(QUERY_CAPABILITIES) >= {"agent_behavior.summary", "agent_behavior.decision"}
    assert run_capability("agent_behavior.summary", facts, {"agent_ref": "gsa-orch"})["agent_ref"] == "gsa-orch"
    with pytest.raises(ValueError):
        run_capability("agent_behavior.free_text", facts, {})
    with pytest.raises(ValueError):
        run_capability("agent_behavior.summary", facts, {})


@pytest.fixture
def _routes(monkeypatch):
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    monkeypatch.setattr(agent_routes.settings, "external_agent_telemetry",
                        dataclasses.replace(agent_routes.settings.external_agent_telemetry,
                                            enabled=True, registry_enabled=True))
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


def _request(tenant=T):
    t = SimpleNamespace(tenant_id=tenant, user_id="u", site_ids=[], require_permission=lambda _: None,
                        has_permission=lambda _: True, role=Role.VIEWER, permissions=["read"])
    return SimpleNamespace(state=SimpleNamespace(tenant=t), client=None, headers={})


async def _persist(events):
    for e in events:
        r = AgentExecutionProjector().project(e)
        await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)


@pytest.mark.asyncio
async def test_behavior_routes_are_tenant_scoped(_routes):
    await _persist(_events("GS-C"))
    data = (await agent_routes.agent_behavior_read_model("gsc-buyer", _request()))["data"]
    assert data["sections"]["decisions"]["data"][0]["disposition"] == "constrained_non_action"
    other = (await agent_routes.agent_behavior_read_model("gsc-buyer", _request("other-tenant")))["data"]
    assert other["sections"]["behavior"]["state"] == "unavailable"
    detail = (await agent_routes.agent_decision_detail(
        "gsc-buyer", "derived:gsc-buyer:gsc-task-buy", _request()))["data"]
    assert detail["envelope"]["status"] == "closed"
    with pytest.raises(NotFoundError):
        await agent_routes.agent_decision_detail("gsc-buyer", "derived:gsc-buyer:gsc-task-buy", _request("other-tenant"))
    with pytest.raises(NotFoundError):
        await agent_routes.agent_decision_detail("someone-else", "derived:gsc-buyer:gsc-task-buy", _request())


def test_governance_sections_compose_owner_seams():
    events = [
        _extra(1, "agent_transaction_initiated", "buyer", amount="120.00", currency="USD",
               resourceRef="merchant:shop-1", actionType="purchase", decisionId="dz"),
        _extra(2, "agent_action_selected", "buyer", decisionId="dz", candidateId="sku"),
        *[_extra(3 + i, "agent_authorization_denied", "buyer") for i in range(3)],
    ]
    facts = _facts(events)
    grants = [{"delegation_id": "g1", "grantor_entity_id": "person-1", "grantee_entity_id": "buyer",
               "starts_at": "2026-10-01T00:00:00Z", "scope": {"actions": ["purchase"], "max_amount": "100.00"}}]
    sec = agent360_behavior(facts, "buyer", grants=grants)["sections"]
    [check] = sec["authority"]["data"]
    assert check["status"] == "outside" and "max_transaction_exceeded" in check["reasons"]
    [total] = sec["value"]["data"]["totals"]
    assert total == {"class": "agent_selected_and_executed", "currency": "USD", "finality": "reported", "amount": "120.00"}
    sources = {s["source"] for s in sec["risk"]["data"]["signals"]}
    assert "agent_behavior.authority_boundary_exceeded" in sources
    assert {a["kind"] for a in sec["risk"]["data"]["adversarial"]} >= {"authority_probing", "authority_boundary_exceeded"}
    assert sec["trust"]["data"]["trust"]["authority_compliance"]["outside"] == 1
    assert sec["trust"]["data"]["reputation"]["kind"] == "reputation"
    assert sec["market"]["data"][0]["target"] == "merchant:shop-1"


def test_a_cut_short_read_never_claims_that_something_is_absent():
    facts = _facts([_extra(1, "agent_authorization_denied", "buyer")])
    cut = agent360_behavior(facts, "buyer", truncated=True)["sections"]
    whole = agent360_behavior(facts, "buyer")["sections"]
    unread = "; not every fact was read"
    for name, absent in (("authority", "no value-moving actions observed"), ("value", "no value-moving actions observed"),
                         ("decisions", "no decisions reconstructed")):
        assert whole[name]["reason"] == absent
        assert cut[name]["reason"] == absent + unread
    other = agent360_behavior(facts, "someone-else", truncated=True)["sections"]
    assert other["behavior"]["reason"] == other["identity"]["reason"] == "no facts for this agent" + unread


@pytest.mark.asyncio
async def test_behavior_route_shows_queued_agent_continuity_reviews(_routes, monkeypatch):
    from actions.agent.deployments import get_deployment_repository
    from config.settings import settings
    from identity.identity import ingestion_worker
    from shared.events.events import Event, Topic

    monkeypatch.setattr(settings, "identity_continuity",
                        dataclasses.replace(settings.identity_continuity, resolution_enabled=True))
    deps = [await get_deployment_repository().create(T, {
        "agent_id": "dup-agent", "display_name": "bot", "external_platform": platform,
        "environment": "production", "consent_mode": "tenant_managed"}, actor="t", request_id="r")
        for platform in ("web_widget", "slack_app")]

    class _Producer:
        async def publish(self, event):
            return None

    for i, dep in enumerate(deps):
        await ingestion_worker.resolve_sdk_observation(Event(
            topic=Topic.SDK_EVENTS_VALIDATED, tenant_id=T,
            payload={"event_id": f"q-{i}", "event_type": "agent_tool_invocation_observed", "tenant_id": T,
                     "properties": {}, "context": {},
                     "validated_agent_deployment": {"deployment_id": dep["id"], "agent_id": "dup-agent"}}),
            _Producer())
    await _persist([_extra(1, "agent_tool_invocation_observed", "dup-agent", toolName="t", status="succeeded")])
    data = (await agent_routes.agent_behavior_read_model("dup-agent", _request()))["data"]
    [review] = data["sections"]["identity"]["data"]["queued_reviews"]
    assert review["reason_codes"] == ["agent_ref_reported_by_multiple_deployments"]
    assert review["status"] == "open"


# --- WO-110: behavior sections through the agent360 projection provider -------------

def _projection(tenant=T, subject_kind="agent", subject_id="gsc-buyer", authorized=True, auth_tenant=None,
                slot="agent_behavior"):
    from shared.intelligence_projections import ProjectionContext, ProjectionRequest, ProjectionSubject
    from shared.intelligence_projections.contracts import ProjectionReadAuthorization

    subject = ProjectionSubject(kind=subject_kind, id=subject_id)
    req = ProjectionRequest(projectionId="agent360", tenantId=tenant, subject=subject)
    auths = [ProjectionReadAuthorization(
        tenantId=auth_tenant or tenant, sourceSurfaceId="agent360", sourceSubject=subject,
        sourceSlotId=slot, consumerProjectionId="agent360", targetProjectionId="agent360",
        capabilityKey="agent_behavior", policyState="allowed")] if authorized else []
    ctx = ProjectionContext(projectionId="agent360", tenantId=tenant, registryState="in_flight",
                            dependencyState=[], warnings=[], experience360ReadAuthorizations=auths)
    return req, ctx


class _BehaviorOnlySource:
    """Every core Agent360 read fails closed; only the behavior seam answers."""

    def __init__(self, model=None, fail=False):
        self.model, self.fail = model, fail

    def __getattr__(self, name):
        async def _unavailable(*a, **k):
            raise RuntimeError("core source not under test")
        return _unavailable

    async def behavior_read_model(self, tenant_id, agent_id):
        from actions.agent.agent360_provider import Agent360ReadBatch

        if self.fail:
            raise RuntimeError("diagnostic must not leak")
        return Agent360ReadBatch(rows=[self.model] if self.model else [])


@pytest.mark.asyncio
async def test_a_timeline_authorization_does_not_open_the_behavior_sections(_routes):
    from actions.agent.agent360_provider import BEHAVIOR_SECTIONS, Agent360Provider, RepositoryAgent360Source

    await _persist(_events("GS-C"))
    provider = Agent360Provider(RepositoryAgent360Source())
    for slot, opened in (("agent_behavior", True), ("actor_attribution", False)):
        result = await provider.project(*_projection(slot=slot))
        states = {s.state for s in result.sections if s.id in BEHAVIOR_SECTIONS}
        assert (states == {"suppressed"}) is not opened, slot


def test_agent360_registry_declares_behavior_sections():
    from actions.agent.agent360_provider import BEHAVIOR_SECTIONS, OUTPUT_SECTIONS
    from shared.intelligence_projections.generated_registry import INTELLIGENCE_PROJECTION_DEFINITIONS

    declared = INTELLIGENCE_PROJECTION_DEFINITIONS["agent360"]["outputSections"]
    assert set(declared) == set(OUTPUT_SECTIONS)
    assert set(BEHAVIOR_SECTIONS) <= set(declared)


@pytest.mark.asyncio
async def test_agent360_provider_serves_the_route_read_model(_routes):
    from actions.agent.agent360_provider import Agent360Provider, BEHAVIOR_SECTIONS, RepositoryAgent360Source

    await _persist(_events("GS-C"))
    route = (await agent_routes.agent_behavior_read_model("gsc-buyer", _request()))["data"]
    result = await Agent360Provider(RepositoryAgent360Source()).project(*_projection())
    by_id = {s.id: s for s in result.sections}
    for section_id, key in BEHAVIOR_SECTIONS.items():
        assert by_id[section_id].content["data"] == route["sections"][key]["data"], section_id
        assert by_id[section_id].content["binding"]["agentRefBasis"] == "source_reported"
    assert by_id["behavior_decisions"].state == "available"
    assert by_id["behavior_value"].state == "empty"  # no value-moving action observed
    [claim] = [c for c in result.claims if c.kind == "agent_behavior_decision"]
    assert claim.claimState.value == "derived" and claim.domainSlotIds is None
    gs_c = next(s for s in FIXTURE["scenarios"] if s["id"] == "GS-C")
    assert {r.id for r in claim.evidenceRefs} <= {e["id"] for e in gs_c["events"]}

    other = await Agent360Provider(RepositoryAgent360Source()).project(*_projection(tenant="other-tenant"))
    other_by_id = {s.id: s for s in other.sections}
    assert other_by_id["behavior"].state == "empty"
    assert other_by_id["behavior_decisions"].content["data"] == []


@pytest.mark.asyncio
async def test_agent360_behavior_sections_degrade_honestly(_routes):
    from actions.agent.agent360_provider import Agent360Provider, BEHAVIOR_SECTIONS

    facts = _facts(_events("GS-C"))
    capped_model = agent360_behavior(facts, "gsc-buyer", truncated=True)

    failed = await Agent360Provider(_BehaviorOnlySource(fail=True)).project(*_projection())
    assert {s.state for s in failed.sections if s.id in BEHAVIOR_SECTIONS} == {"degraded"}
    assert "agent_behavior_source_unavailable" in failed.degradedReasons
    assert "diagnostic must not leak" not in str([s.model_dump() for s in failed.sections])

    capped = await Agent360Provider(_BehaviorOnlySource(capped_model)).project(*_projection())
    by_id = {s.id: s for s in capped.sections}
    assert by_id["behavior"].state == "degraded"
    assert by_id["behavior_value"].state == "unknown"  # absence in a capped read is not proof
    assert "agent_behavior_source_truncated" in capped.degradedReasons

    wrong = await Agent360Provider(_BehaviorOnlySource(agent360_behavior(facts, "someone"))).project(
        *_projection())
    assert {s.state for s in wrong.sections if s.id in BEHAVIOR_SECTIONS} == {"degraded"}

    req, ctx = _projection()
    windowed_req = type(req).model_validate({
        **req.model_dump(by_alias=True, exclude_none=True),
        "timeRange": {"from": "2026-10-01T00:00:00Z", "to": "2026-10-02T00:00:00Z"}})
    windowed = await Agent360Provider(_BehaviorOnlySource(capped_model)).project(windowed_req, ctx)
    assert {s.state for s in windowed.sections if s.id in BEHAVIOR_SECTIONS} == {"unknown"}


@pytest.mark.asyncio
async def test_agent360_behavior_sections_fail_closed_without_gate_parity(_routes, monkeypatch):
    """The projection path must not bypass the route's registry flag or agent:manage."""
    from actions.agent.agent360_provider import BEHAVIOR_SECTIONS, Agent360Provider

    source = _BehaviorOnlySource()
    for kwargs in ({"authorized": False}, {"auth_tenant": "other-tenant"}):
        res = await Agent360Provider(source).project(*_projection(**kwargs))
        states = {sec.state for sec in res.sections if sec.id in BEHAVIOR_SECTIONS}
        assert states == {"suppressed"}, kwargs
        assert "agent_behavior_not_authorized" in res.degradedReasons
    monkeypatch.setattr(agent_routes.settings, "external_agent_telemetry",
                        dataclasses.replace(agent_routes.settings.external_agent_telemetry,
                                            enabled=False, registry_enabled=False))
    res = await Agent360Provider(source).project(*_projection())
    assert {sec.state for sec in res.sections if sec.id in BEHAVIOR_SECTIONS} == {"not_applicable"}


@pytest.mark.asyncio
async def test_principal_agents_route_reconciles_without_merging(_routes):
    from repositories.repos import DelegationRepository

    await _persist(_events("GS-A"))
    repo = DelegationRepository()
    await repo.grant(delegation_id="d-live", tenant_id=T, grantor_entity_id="gsa-person-1",
                     grantee_entity_id="gsa-orch", scope={"actions": ["task"]})
    await repo.grant(delegation_id="d-other", tenant_id=T, grantor_entity_id="someone-else",
                     grantee_entity_id="gsa-wkr-flights", scope={"actions": ["task"]})
    data = (await agent_routes.principal_agents("gsa-person-1", _request()))["data"]
    assert data["identity_merge"] == "not_performed"
    assert [a["agent_ref"] for a in data["agents"]] == ["gsa-orch"]
    assert data["agents"][0]["link_basis"] == "recorded_grant"
    other = (await agent_routes.principal_agents("gsa-person-1", _request("other-tenant")))["data"]
    assert other["agents"] == []
    await repo.revoke("d-live", "gsa-person-1")
    revoked = (await agent_routes.principal_agents("gsa-person-1", _request()))["data"]
    assert revoked["agents"] == []


def test_behavior_fact_load_reports_truncation_past_the_repository_cap():
    """query_silver clamps limits to 1,000, so truncation must come from the paged
    read's has-more flag rather than from asking for LIMIT + 1 rows."""
    import asyncio

    from actions.agent.behavior_read_model import BEHAVIOR_FACT_LIMIT, load_behavior_facts

    class CappedAnalytics:
        def __init__(self, total: int) -> None:
            self.total = total

        async def query_silver_page(self, table, filters, *, limit, cursor=None):
            if "source_event_type" in filters:
                return [], None, False
            limit = min(limit, 1000)
            return [], None, self.total > limit

        async def query_silver(self, table, filters, *, limit=50):
            return []

    _, truncated = asyncio.run(load_behavior_facts("t", "a", analytics=CappedAnalytics(BEHAVIOR_FACT_LIMIT + 5)))
    assert truncated is True
    _, truncated = asyncio.run(load_behavior_facts("t", "a", analytics=CappedAnalytics(BEHAVIOR_FACT_LIMIT)))
    assert truncated is False


def test_root_journey_loads_descendant_activity():
    """The journey traverses spawned workers, so their activity is loaded (bounded)."""
    import asyncio

    from actions.agent import behavior_read_model
    from actions.agent.behavior_read_model import load_behavior_facts
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

    def project(i, etype, agent, props):
        return AgentExecutionProjector().project({
            "messageId": f"j-{i:03d}", "type": etype, "tenantId": "t",
            "timestamp": f"2026-10-22T10:00:{i:02d}Z", "properties": {"agentId": agent, **props}}).rows

    by_agent = {
        "orch": project(0, "agent_task_started", "orch", {"taskId": "t1"}),
        "worker": project(2, "agent_tool_invocation_observed", "worker", {"toolName": "search", "status": "succeeded"}),
    }
    spawns = project(1, "agent_subagent_spawned", "orch", {"parentAgentId": "orch", "childAgentId": "worker"})

    class Analytics:
        edges = spawns

        async def query_silver_page(self, table, filters, *, limit, cursor=None):
            if "source_event_type" in filters:
                return self.edges, None, False
            return by_agent.get(filters["agent_id"], []), None, False

    facts, truncated = asyncio.run(load_behavior_facts("t", "orch", analytics=Analytics()))
    assert {f.agent_ref for f in facts} == {"orch", "worker"} and truncated is False
    assert any(f.tool_name == "search" for f in facts)

    many = [r for i in range(40) for r in project(
        3 + i % 50, "agent_subagent_spawned", "orch", {"parentAgentId": "orch", "childAgentId": f"w{i}"})]

    class Wide(Analytics):
        edges = many

    _, truncated = asyncio.run(load_behavior_facts("t", "orch", analytics=Wide()))
    assert truncated is True and behavior_read_model.MAX_JOURNEY_DESCENDANTS < 40


def test_delegations_into_the_agent_are_loaded_up_the_chain():
    """Spawn edges alone name the wrong parent when the task came by delegation."""
    import asyncio

    from actions.agent.behavior_read_model import load_behavior_facts
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
    from intelligence.agent_behavior.responsibility import decompose

    rows = [r for i, (etype, agent, props) in enumerate([
        ("agent_subagent_spawned", "P1", {"parentAgentId": "P1", "childAgentId": "w"}),
        ("agent_delegated_task", "root", {"delegatedToAgentId": "P2", "taskId": "t2"}),
        ("agent_delegated_task", "P2", {"delegatedToAgentId": "w", "taskId": "t2"}),
        ("agent_delegated_task", "P2", {"delegatedToAgentId": "unrelated", "taskId": "t3"}),
        ("agent_transaction_settled", "w", {"taskId": "t2", "amount": "5"}),
    ]) for r in AgentExecutionProjector().project({
        "messageId": f"d-{i}", "type": etype, "tenantId": "t", "timestamp": f"2026-10-22T10:00:0{i}Z",
        "properties": {"agentId": agent, **props}}).rows]

    class Analytics:
        more = False

        async def query_silver_page(self, table, filters, *, limit, cursor=None):
            found = [r for r in rows if all(r.get(k) == v for k, v in filters.items())]
            return found, None, self.more and "delegated_to_ref" in filters

    facts, truncated = asyncio.run(load_behavior_facts("t", "w", analytics=Analytics()))
    [action] = [f for f in facts if f.amount is not None]
    roles = decompose(action, facts)
    assert roles["instruction_source"]["value"] == "P2" and roles["initiating_actor"]["value"] == "root"
    assert truncated is False and "unrelated" not in {f.delegated_to_ref for f in facts}

    capped = Analytics()
    capped.more = True
    assert asyncio.run(load_behavior_facts("t", "w", analytics=capped))[1] is True


def test_unread_spawn_edges_mark_the_journey_truncated():
    """Codex review on #867: the tenant-wide spawn-edge read was one unpaged
    query capped at 1,000 rows, so an older root's edges could be dropped while
    ``truncated`` stayed false. Edges are now paged; edges left unread at the
    page cap mark the inputs truncated."""
    import asyncio

    from actions.agent import behavior_read_model
    from actions.agent.behavior_read_model import load_behavior_facts
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

    root_edge = AgentExecutionProjector().project({
        "messageId": "old-root-edge", "type": "agent_subagent_spawned", "tenantId": "t",
        "timestamp": "2026-10-01T10:00:00Z",
        "properties": {"agentId": "root", "parentAgentId": "root", "childAgentId": "old-worker"}}).rows
    edge_pages = {None: ([], "page-2", True), "page-2": (root_edge, None, False)}
    edge_reads = []

    class Paged:
        async def query_silver_page(self, table, filters, *, limit, cursor=None):
            if filters.get("source_event_type") == "agent_subagent_spawned":
                edge_reads.append(cursor)
                return edge_pages[cursor]
            return [], None, False

    facts, truncated = asyncio.run(load_behavior_facts("t", "root", analytics=Paged()))
    assert edge_reads == [None, "page-2"] and truncated is False
    assert any(f.child_agent_ref == "old-worker" for f in facts)

    class Endless:
        async def query_silver_page(self, table, filters, *, limit, cursor=None):
            if "source_event_type" in filters:
                return [], "more", True
            return [], None, False

    _, truncated = asyncio.run(load_behavior_facts("t", "root", analytics=Endless()))
    assert truncated is True and behavior_read_model.SPAWN_EDGE_MAX_PAGES >= 2



@pytest.mark.asyncio
async def test_principal_agents_counts_a_granted_child_once(_routes, monkeypatch):
    """Fact loads include spawned descendants, so a principal granting both a parent
    and its child must not feed the child's events into the aggregation twice."""
    from intelligence.agent_behavior import read_models
    from repositories.repos import DelegationRepository

    await _persist(_events("GS-A"))
    repo = DelegationRepository()
    for ref in ("gsa-orch", "gsa-wkr-flights"):
        await repo.grant(delegation_id=f"d-{ref}", tenant_id=T, grantor_entity_id="gsa-person-1",
                         grantee_entity_id=ref, scope={"actions": ["task"]})
    seen = {}
    real = read_models.profile360_agents

    def capture(entity_id, facts, grants):
        seen["keys"] = [(f.event_id, f.event_type, f.agent_ref, f.child_agent_ref) for f in facts]
        return real(entity_id, facts, grants)

    monkeypatch.setattr(read_models, "profile360_agents", capture)
    await agent_routes.principal_agents("gsa-person-1", _request())
    assert seen["keys"] and len(seen["keys"]) == len(set(seen["keys"]))


@pytest.mark.asyncio
async def test_noesis_and_decision_detail_use_grant_history(_routes, monkeypatch):
    """Every behavior surface must judge history against grant history, like the
    HTTP behavior read model; none may load only currently active grants."""
    from intelligence.noesis.adapters import agent_behavior_adapter
    from repositories.repos import DelegationRepository

    await _persist(_events("GS-C"))
    asked = []
    real = DelegationRepository.history_for

    async def history(self, ref, tenant_id, *args, **kwargs):
        asked.append((ref, tenant_id))
        return await real(self, ref, tenant_id, *args, **kwargs)

    async def active(*_args, **_kwargs):
        raise AssertionError("history judged against currently active grants only")

    monkeypatch.setattr(DelegationRepository, "history_for", history)
    monkeypatch.setattr(DelegationRepository, "active_for", active)
    await agent_behavior_adapter.read_agent_behavior(T, "gsc-buyer")
    await agent_routes.agent_decision_detail("gsc-buyer", "derived:gsc-buyer:gsc-task-buy", _request())
    assert asked == [("gsc-buyer", T)] * 2


# --- WO-13 decision 1: a canonical Agent reads behavior under its bound runtime ref ---


class _CrosswalkSource(_BehaviorOnlySource):
    """Behavior is recorded under ``gsc-buyer``; the subject is canonical ``agent-buyer``."""

    def __init__(self, model, bound):
        super().__init__(model)
        self.bound, self.read_refs = bound, []

    async def behavior_read_model(self, tenant_id, agent_id, *, canonical_agent_id=None):
        self.read_refs.append(agent_id)
        self.canonical_agent_id = canonical_agent_id
        return await super().behavior_read_model(tenant_id, agent_id)

    async def bound_runtime_refs(self, tenant_id, canonical_agent_entity_id):
        if self.bound == "boom":
            raise RuntimeError("binding store down")
        return self.bound


async def _canonical_behavior(source):
    from actions.agent.agent360_provider import Agent360Provider

    req, ctx = _projection(subject_id="agent-buyer")
    return await Agent360Provider(source)._behavior_sections(
        req, ctx, T, "agent-buyer", canonical_agent_id="agent-buyer")


@pytest.mark.asyncio
async def test_a_canonical_agent_reads_behavior_under_its_one_bound_runtime_ref(_routes):
    source = _CrosswalkSource(agent360_behavior(_facts(_events("GS-C")), "gsc-buyer"), {"gsc-buyer"})
    sections, claims, reasons = await _canonical_behavior(source)
    by_id = {s.id: s for s in sections}
    assert source.read_refs == ["gsc-buyer"] and reasons == []
    assert source.canonical_agent_id == "agent-buyer"  # the source limits facts to its bound deployments
    binding = by_id["behavior"].content["binding"]
    assert binding["agentRef"] == "gsc-buyer"
    assert binding["agentRefBasis"] == "tenant_admin_explicit_binding"
    assert binding["identityResolution"] == "exact_runtime_binding"
    assert binding["canonicalAgentEntityId"] == "agent-buyer"
    assert by_id["behavior_decisions"].state == "available" and claims
    # A served section cites the Silver facts its data rests on, so a frame can show it.
    evidence = by_id["behavior_journey"].content["evidence"]
    assert evidence and {ref["source"] for ref in evidence} == {"silver_agent_execution_facts"}


@pytest.mark.asyncio
async def test_a_canonical_agent_with_several_bound_runtime_refs_is_unknown(_routes):
    from actions.agent.agent360_provider import BEHAVIOR_SECTIONS

    source = _CrosswalkSource(agent360_behavior(_facts(_events("GS-C")), "gsc-buyer"),
                              {"gsc-buyer", "gsc-buyer-2"})
    sections, _, _ = await _canonical_behavior(source)
    assert {s.state for s in sections if s.id in BEHAVIOR_SECTIONS} == {"unknown"}
    assert source.read_refs == []  # neither ref is picked


@pytest.mark.asyncio
async def test_an_unreadable_runtime_binding_degrades_behavior(_routes):
    from actions.agent.agent360_provider import BEHAVIOR_SECTIONS

    source = _CrosswalkSource(agent360_behavior(_facts(_events("GS-C")), "gsc-buyer"), "boom")
    sections, _, reasons = await _canonical_behavior(source)
    assert {s.state for s in sections if s.id in BEHAVIOR_SECTIONS} == {"degraded"}
    assert reasons == ["agent_behavior_runtime_binding_unreadable"]


@pytest.mark.asyncio
async def test_a_runtime_ref_subject_still_reads_its_own_facts(_routes):
    from actions.agent.agent360_provider import Agent360Provider

    source = _CrosswalkSource(agent360_behavior(_facts(_events("GS-C")), "gsc-buyer"), {"other"})
    req, ctx = _projection()
    sections, _, _ = await Agent360Provider(source)._behavior_sections(
        req, ctx, T, "gsc-buyer", canonical_agent_id="agent-buyer")
    assert source.read_refs == ["gsc-buyer"]
    assert sections[0].content["binding"]["agentRefBasis"] == "source_reported"


@pytest.mark.parametrize("truncated, state", [(True, "partial"), (False, "available")])
def test_every_section_built_from_facts_says_when_they_were_cut_short(truncated, state):
    facts = _facts([_extra(1, "agent_transaction_initiated", "buyer", amount="120.00", currency="USD",
                           resourceRef="merchant:shop-1", actionType="purchase", decisionId="dz")])
    sec = agent360_behavior(facts, "buyer", truncated=truncated)["sections"]
    built = {k: v["state"] for k, v in sec.items() if v["state"] != "unavailable"}
    assert {"identity", "authority", "value", "risk", "trust", "market", "observability"} <= set(built)
    assert set(built.values()) == {state}


# ── What is one action (repair 1c) ─────────────────────────────────────────


def _phase(event_id, kind, at="2026-10-22T10:00:00Z", deployment=None, action="order-1", **props):
    event = {"messageId": event_id, "type": f"agent_transaction_{kind}", "tenantId": T, "timestamp": at,
             "properties": {"agentId": "buyer", "actionId": action, "amount": "40.00", "currency": "USD", **props}}
    return event | ({"validated_agent_deployment": {"deployment_id": deployment, "agent_id": "buyer"}} if deployment else {})


def _distinct(*events):
    from intelligence.agent_behavior.read_models import distinct_actions
    return [f.event_id for f in distinct_actions(_facts(events))]


def test_two_deployments_reusing_an_order_id_are_two_actions():
    events = [_phase("a", "settled", deployment="d-1"), _phase("b", "settled", deployment="d-2")]
    assert _distinct(*events) == ["a", "b"]
    value = agent360_behavior(_facts(events), "buyer")["sections"]["value"]["data"]
    assert [total["amount"] for total in value["totals"]] == ["80.00"]


def test_a_phase_without_a_deployment_joins_the_only_possible_one():
    assert _distinct(_phase("a", "initiated"), _phase("b", "settled", deployment="d-1")) == ["b"]


def test_a_phase_without_a_deployment_stays_apart_when_two_are_possible():
    assert _distinct(_phase("a", "initiated"), _phase("b", "settled", deployment="d-1"),
                     _phase("c", "settled", deployment="d-2")) == ["a", "b", "c"]


def test_the_later_settlement_wins_across_time_formats():
    assert _distinct(_phase("e1", "settled", "2026-10-22T10:00:00Z"),
                     _phase("e2", "settled", "2026-10-22T10:00:00.200Z")) == ["e2"]


def test_started_authorized_settled_is_one_action():        # control
    assert _distinct(*(_phase(kind, kind, f"2026-10-22T10:00:0{n}Z", "d-1")
                       for n, kind in enumerate(("initiated", "authorized", "settled")))) == ["settled"]


def test_input_order_changes_nothing():
    from intelligence.agent_behavior.read_models import distinct_actions
    facts = _facts([_phase("a", "initiated"), _phase("b", "authorized", deployment="d-1"),
                    _phase("c", "settled", "2026-10-22T10:00:00.200Z", "d-1"), _phase("d", "settled", deployment="d-2", action="order-2")])
    assert {tuple(f.event_id for f in distinct_actions(list(order)))
            for order in itertools.permutations(facts)} == {("d", "c")}


def test_another_deployments_grant_and_spend_are_not_this_actions():
    """The same order ID elsewhere supplies no grant, and its amount counts as an earlier spend."""
    grant = {"grantee_entity_id": "buyer", "grantor_entity_id": "p-1", "delegation_id": "g-1",
             "starts_at": "2026-10-01T00:00:00Z", "ends_at": "2026-11-01T00:00:00Z", "scope": {"daily_limit": "60"}}
    facts = _facts([_phase("a", "settled", "2026-10-22T10:00:00Z", "d-1", delegationId="g-1"),
                    _phase("b", "settled", "2026-10-22T11:00:00Z", "d-2", delegationId="g-1")])
    checks = agent360_behavior(facts, "buyer", grants=[grant])["sections"]["authority"]["data"]
    assert ["daily_limit_exceeded" in check["reasons"] for check in checks] == [False, True]


# ── What a spend is counted as (review of repair 1c) ─────────────────────────


def _daily_checks(*events):
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
    from intelligence.agent_behavior.facts import normalize_rows
    from intelligence.agent_behavior.read_models import agent360_behavior

    rows = []
    for event_id, kind, at, amount, action, deployment, currency in events:
        event = {"messageId": event_id, "type": f"agent_transaction_{kind}", "tenantId": "t",
                 "timestamp": f"2026-11-10T{at}:00Z",
                 "properties": {"agentId": "b", "actionId": action, "amount": amount,
                                **({"currency": currency} if currency else {})}}
        if deployment:
            event["validated_agent_deployment"] = {"deployment_id": deployment, "agent_id": "b"}
        rows += AgentExecutionProjector().project(event).rows
    grant = {"grantee_entity_id": "b", "grantor_entity_id": "p", "delegation_id": "g",
             "starts_at": "2026-01-01T00:00:00Z", "scope": {"daily_limit": "100"}}
    checks = agent360_behavior(normalize_rows(rows, "t"), "b", grants=[grant])["sections"]["authority"]["data"]
    return {check["event_id"]: (check["status"], check["reasons"]) for check in checks}


def test_a_settlement_without_a_currency_takes_it_from_its_earlier_phase():
    checks = _daily_checks(
        ("i1", "initiated", "08:59", "90", "o1", None, "USD"),
        ("s1", "settled", "09:00", "90", "o1", None, None),
        ("s2", "settled", "11:00", "50", "o2", None, "USD"))
    assert checks["s2"] == ("outside", ["daily_limit_exceeded"])


def test_a_phase_that_may_be_the_same_action_never_breaks_the_limit_alone():
    checks = _daily_checks(
        ("x", "settled", "08:00", "10", "o1", "d2", "USD"),
        ("i1", "initiated", "08:59", "60", "o1", None, "USD"),
        ("s1", "settled", "09:00", "60", "o1", "d1", "USD"),
        ("s2", "settled", "10:00", "20", "o2", "d1", "USD"),
        ("s3", "settled", "11:00", "20", "o3", "d1", "USD"))
    assert checks["s1"] == ("unknown", ["prior_spend_action_unclear"])
    assert checks["s2"] == ("unknown", ["prior_spend_action_unclear"])
    assert checks["s3"] == ("outside", ["daily_limit_exceeded"])  # 10 + 60 + 20 + 20 without the unclear one


def test_a_phase_without_a_deployment_is_not_added_to_the_reports_it_may_repeat():
    checks = _daily_checks(
        ("x", "settled", "08:00", "10", "o1", "d2", "USD"),
        ("a", "initiated", "08:30", "60", "o1", "d1", "USD"),
        ("s", "settled", "09:00", "60", "o1", None, "USD"))
    assert checks["s"] == ("unknown", ["prior_spend_action_unclear"])


@pytest.mark.parametrize("amount", ["NaN", "1,000"])
def test_an_unreadable_earlier_payment_makes_the_daily_check_unknown(amount):
    checks = _daily_checks(
        ("n", "settled", "08:00", amount, "o1", None, "USD"),
        ("s", "settled", "09:00", "60", "o2", None, "USD"))
    assert checks["s"] == ("unknown", ["prior_spend_amount_unreadable"])
    assert checks["n"][0] == "unknown"
