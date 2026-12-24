"""Whose decision was it: behavior reads tie work to people, runs and grants by
exact references only. Sam's reads never change because Pat used the same agent.
"""
from __future__ import annotations

import dataclasses
from decimal import Decimal
from types import SimpleNamespace

import pytest

from actions.agent import behavior_read_model
from intelligence.agent_behavior.decisions import project_decisions
from intelligence.agent_behavior.facts import AgentFact
from intelligence.agent_behavior.model import behavior_features
from intelligence.agent_behavior.read_models import (
    agent360_behavior, decision_detail, human_agent_coupling, human_overrides, profile360_agents,
)
from intelligence.agent_behavior.responsibility import decompose
from config.settings import settings
from repositories.repos import DelegationRepository, reset_in_memory_stores

T = "tenant-attr"
BOT = "assistant"
SAM_GRANT = {"delegation_id": "del-sam", "tenant_id": T, "grantor_entity_id": "sam", "grantee_entity_id": BOT,
             "starts_at": "2026-12-01T00:00:00Z"}


def fact(event_id, event_type, minute, *, agent=BOT, run="run-sam", deployment="dep-1", **extra) -> AgentFact:
    return AgentFact(event_id=event_id, event_type=event_type, tenant_id=T, agent_ref=agent,
                     occurred_at=f"2026-12-10T10:{minute:02d}:00Z", run_id=run, deployment_id=deployment, **extra)


def sams_work():
    return [
        fact("s-select", "agent_action_selected", 1, decision_ref="d-1", principal_id="sam",
             delegation_id="del-sam", object_type="payment", object_id="p-1"),
        fact("s-exec", "agent_execution_succeeded", 9, decision_ref="d-1"),
    ]


def pats_work():
    """The same agent, working for Pat, reusing Sam's local decision and authorization ids."""
    return [
        fact("p-ask", "agent_authorization_requested", 2, run="run-pat", decision_ref="d-1",
             authorization_ref="az-1", principal_id="pat"),
        fact("p-select", "agent_action_selected", 3, run="run-pat", decision_ref="d-1", principal_id="pat"),
        fact("p-escalate", "agent_escalated_to_human", 4, run="run-pat", decision_ref="d-1", principal_id="pat"),
        fact("p-override", "agent_human_override_observed", 5, run="run-pat", decision_ref="d-1", principal_id="pat"),
        fact("p-exec", "agent_execution_failed", 6, run="run-pat", decision_ref="d-1", principal_id="pat"),
    ]


# --- 1. who the work belongs to ------------------------------------------------------

def test_pats_run_leaves_every_one_of_sams_numbers_unchanged():
    alone = profile360_agents("sam", sams_work(), [SAM_GRANT])
    shared = profile360_agents("sam", sams_work() + pats_work(), [SAM_GRANT])
    assert shared == alone
    # Selecting and executing one decision is one act, not two.
    assert shared["agent_mediated_actions"] == 1
    assert shared["agents"][0]["decisions"] == 1
    assert shared["coupling"]["escalations"] == shared["coupling"]["overrides"] == 0
    assert shared["coupling"]["approval_requests"] == 0


def test_a_grant_lists_the_agent_but_does_not_claim_its_unreferenced_work():
    data = profile360_agents("sam", [fact("x", "agent_action_selected", 1, decision_ref="d-9")], [SAM_GRANT])
    assert [a["agent_ref"] for a in data["agents"]] == [BOT]
    assert data["agent_mediated_actions"] == 0
    assert data["agents"][0]["decisions"] == 0


def test_a_declared_beneficiary_is_its_own_claim_not_mediated_work():
    data = profile360_agents("sam", [fact("x", "agent_action_selected", 1, decision_ref="d-9", principal_id="sam")], [])
    assert data["agents"][0]["link_basis"] == "declared_beneficiary"
    assert data["agent_mediated_actions"] == 0
    assert data["declared_beneficiary_actions"] == 1


@pytest.mark.parametrize("window", [
    {"ends_at": "2026-12-05T00:00:00Z"}, {"revoked_at": "2026-12-05T00:00:00Z"},
    {"starts_at": "2026-12-20T00:00:00Z"},
])
def test_a_grant_outside_its_window_attributes_nothing(window):
    assert profile360_agents("sam", sams_work(), [{**SAM_GRANT, **window}])["agent_mediated_actions"] == 0


def test_a_later_revocation_keeps_the_earlier_act():
    revoked = {**SAM_GRANT, "revoked_at": "2026-12-11T00:00:00Z"}
    assert profile360_agents("sam", sams_work(), [revoked])["agent_mediated_actions"] == 1


def test_facts_without_a_principal_are_not_shared_out_when_a_decision_is_contested():
    contested = [*sams_work(), fact("p", "agent_action_selected", 2, decision_ref="d-1", principal_id="pat",
                                    delegation_id="del-pat"),
                 fact("loose", "agent_escalated_to_human", 3, decision_ref="d-1")]
    assert profile360_agents("sam", contested, [SAM_GRANT])["coupling"]["escalations"] == 0


def test_two_actions_in_one_decision_are_two_acts():
    facts = [fact("a", "agent_execution_succeeded", 1, decision_ref="d", action_ref="a-1", delegation_id="del-sam"),
             fact("b", "agent_execution_started", 2, decision_ref="d", action_ref="a-2", delegation_id="del-sam"),
             fact("c", "agent_execution_succeeded", 3, decision_ref="d", action_ref="a-2", delegation_id="del-sam")]
    data = profile360_agents("sam", facts, [SAM_GRANT])
    assert data["agent_mediated_actions"] == 2 and data["agents"][0]["decisions"] == 1


def test_coupling_does_not_pair_an_approval_with_another_runs_request():
    facts = [fact("ask", "agent_authorization_requested", 1, authorization_ref="az-1"),
             fact("grant", "agent_authorization_granted", 5, run="run-pat", authorization_ref="az-1")]
    coupling = human_agent_coupling("sam", facts, [BOT])
    assert coupling["approval_requests"] == 1 and coupling["approval_latency_seconds_median"] is None


# --- 2. which outcome belongs to a decision --------------------------------------------

def _override(**extra):
    return fact("ov", "agent_human_override_observed", 2, **{"decision_ref": "d-1", **extra})


def test_an_override_never_takes_another_runs_outcome():
    pat = fact("p", "agent_execution_succeeded", 3, run="run-pat", decision_ref="d-1")
    [open_] = human_overrides([_override(), pat])
    assert (open_["outcome_state"], open_["outcome_after"], open_["outcome_evidence"]) == ("open", None, [])
    [linked] = human_overrides([_override(), pat, fact("s", "agent_execution_succeeded", 8, decision_ref="d-1")])
    assert (linked["outcome_state"], linked["outcome_evidence"]) == ("linked", ["s"])


def test_time_alone_never_links_an_outcome():
    unreferenced = fact("later", "agent_execution_succeeded", 3, decision_ref="d-other")
    assert human_overrides([_override(), unreferenced])[0]["outcome_state"] == "open"


def test_conflicting_outcomes_are_ambiguous_and_name_their_evidence():
    facts = [_override(), fact("ok", "agent_execution_succeeded", 3, decision_ref="d-1"),
             fact("bad", "agent_execution_failed", 4, decision_ref="d-1")]
    [ov] = human_overrides(facts)
    assert ov["outcome_state"] == "ambiguous" and ov["outcome_after"] is None
    assert ov["outcome_evidence"] == ["ok", "bad"]


@pytest.mark.parametrize("first,second,state", [
    ("success", "failure", "ambiguous"), ("completed", "denied", "ambiguous"), ("OK", "resolution_failed", "ambiguous"),
    ("bought", "returned", "ambiguous"),
    ("success", "completed", "linked"), ("failure", "error", "linked"), ("bought", "bought", "linked"),
    ("pending_resolution", "success", "linked"),
])
def test_results_are_compared_by_meaning_not_by_their_last_word(first, second, state):
    facts = [_override(), fact("one", "agent_outcome_recorded", 3, decision_ref="d-1", outcome=first),
             fact("two", "agent_outcome_recorded", 4, decision_ref="d-1", outcome=second)]
    [ov] = human_overrides(facts)
    assert ov["outcome_state"] == state
    if first.startswith("pending"):  # a result that is still pending is not the outcome
        assert (ov["outcome_after"], ov["outcome_evidence"]) == ("success", ["two"])


def test_an_overridden_action_never_takes_another_actions_result():
    other = fact("other", "agent_execution_succeeded", 3, decision_ref="d-1", action_ref="a-2")
    unnamed = fact("unnamed", "agent_execution_succeeded", 4, decision_ref="d-1")
    override = _override(action_ref="a-1")
    assert human_overrides([override, other, unnamed])[0]["outcome_state"] == "open"
    mine = fact("mine", "agent_execution_failed", 5, decision_ref="d-1", action_ref="a-1")
    [ov] = human_overrides([override, other, unnamed, mine])
    assert (ov["outcome_state"], ov["outcome_evidence"]) == ("linked", ["mine"])
    # An action id reused under another decision is another action.
    reused = fact("reused", "agent_execution_failed", 5, decision_ref="d-2", action_ref="a-1")
    assert human_overrides([override, reused])[0]["outcome_state"] == "open"


def test_an_override_without_a_run_is_ambiguous_when_two_runs_reuse_its_decision_id():
    facts = [_override(run=None, deployment=None),
             fact("s", "agent_execution_succeeded", 3, decision_ref="d-1"),
             fact("p", "agent_execution_succeeded", 4, run="run-pat", decision_ref="d-1")]
    assert human_overrides(facts)[0]["outcome_state"] == "ambiguous"


def test_an_outcome_time_is_compared_as_an_instant_not_as_text():
    early = dataclasses.replace(fact("before", "agent_execution_succeeded", 1, decision_ref="d-1"),
                                occurred_at="2026-12-10T11:30:00+02:00")  # 09:30Z, before the override
    assert human_overrides([_override(), early])[0]["outcome_state"] == "open"


def test_a_reused_decision_id_stays_two_decisions():
    decisions = project_decisions(sams_work() + pats_work())["decisions"]
    assert [(d["decision_id"], d["scope"]["run_id"]) for d in decisions] == [("d-1", "run-pat"), ("d-1", "run-sam")]
    assert decisions[1]["evidence"] == ["s-select", "s-exec"]


def test_decision_detail_asks_which_run_instead_of_merging():
    facts = sams_work() + pats_work()
    detail = decision_detail(facts, "d-1")
    assert detail["state"] == "ambiguous" and detail["envelope"] is None
    assert {c["run_id"] for c in detail["candidates"]} == {"run-sam", "run-pat"}
    sam = decision_detail(facts, "d-1", run_id="run-sam")
    assert sam["envelope"]["evidence"] == ["s-select", "s-exec"]
    assert decision_detail(sams_work(), "d-1")["envelope"]["evidence"] == ["s-select", "s-exec"]


def test_responsibility_reads_the_selection_and_approval_of_its_own_run():
    pat_grant = fact("p-ok", "agent_authorization_granted", 1, run="run-pat", decision_ref="d-1",
                     attributes={"approverActorId": "pat"})
    roles = decompose(sams_work()[1], [pat_grant, *pats_work()])
    assert roles["decision_actor"]["value"] is None and roles["authorization_actor"]["value"] is None


def test_an_approval_in_another_run_does_not_approve_this_action():
    from decimal import Decimal

    act = fact("buy", "agent_transaction_initiated", 5, authorization_ref="az-1", amount=Decimal("5"), currency="USD")
    other = fact("ok", "agent_authorization_granted", 1, run="run-pat", authorization_ref="az-1")
    own = dataclasses.replace(other, run_id="run-sam")
    from intelligence.agent_behavior import read_models

    def ref(approval):
        facts = [approval, act]
        return read_models._granted_approval_ref(act, read_models._approval_timeline(facts), facts)

    assert ref(other) is None and ref(own) == "az-1"


# --- explicit links join legitimate cross-run work ---------------------------------------

def test_a_delegated_task_joins_the_childs_run():
    facts = [
        fact("select", "agent_action_selected", 1, decision_ref="d-1", task_ref="t-1"),
        fact("delegate", "agent_delegated_task", 2, task_ref="t-1", delegated_to_ref="helper"),
        fact("child", "agent_execution_succeeded", 3, agent="helper", run="run-child", deployment="dep-2",
             decision_ref="d-1", task_ref="t-1"),
    ]
    [decision] = project_decisions(facts)["decisions"][:1]
    assert decision["evidence"] == ["select", "child"]


@pytest.mark.parametrize("runs", [("run-sam", "run-child"), (None, None)])
def test_a_delegated_task_does_not_join_the_delegators_other_task(runs):
    mine, childs = runs
    facts = [
        fact("ov", "agent_human_override_observed", 1, run=mine, decision_ref="d-1", task_ref="t-other"),
        fact("delegate", "agent_delegated_task", 2, run=mine, task_ref="t-1", delegated_to_ref="helper"),
        fact("child", "agent_execution_succeeded", 3, agent="helper", run=childs,
             decision_ref="d-1", task_ref="t-1"),
    ]
    assert human_overrides(facts)[0]["outcome_state"] == "open"
    assert all({"ov", "child"} - set(d["evidence"]) for d in project_decisions(facts)["decisions"])


def test_spawning_an_agent_does_not_join_its_unrelated_runs():
    facts = [
        fact("select", "agent_action_selected", 1, decision_ref="d-1"),
        fact("spawn", "agent_subagent_spawned", 2, child_agent_ref="helper"),
        fact("unrelated", "agent_execution_succeeded", 3, agent="helper", run="run-pat-child",
             deployment="dep-2", decision_ref="d-1"),
    ]
    assert sorted(len(d["evidence"]) for d in project_decisions(facts)["decisions"]) == [1, 1]


def test_a_child_run_that_names_its_parent_run_is_joined():
    facts = [
        fact("select", "agent_action_selected", 1, decision_ref="d-1"),
        fact("child", "agent_execution_succeeded", 3, agent="helper", run="run-child", deployment="dep-2",
             decision_ref="d-1", parent_run_id="run-sam"),
    ]
    [decision] = project_decisions(facts)["decisions"]
    assert decision["evidence"] == ["select", "child"]


# --- roster: canonical agent -> exact deployment and source reference ------------------------

@pytest.fixture
def stores():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


async def _bind(ref, deployment, canonical="agent-canonical", namespace="ns"):
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    await AgentDeploymentIdentityBindingRepository().bind(
        tenant_id=T, source_namespace=namespace, source_agent_ref=ref, canonical_agent_entity_id=canonical,
        bound_by="admin", source_deployment_id=deployment)


@pytest.mark.asyncio
async def test_the_roster_reads_the_bound_deployment_only(stores, monkeypatch):
    await _bind("rt-1", "dep-1")
    loads = []

    async def load(tenant_id, ref):
        loads.append(ref)
        return [fact("mine", "agent_action_selected", 1, agent="rt-1", decision_ref="d", delegation_id="del-sam"),
                fact("other", "agent_action_selected", 2, agent="rt-1", deployment="dep-9", decision_ref="d2",
                     delegation_id="del-sam")], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)

    class Grants:
        async def find_many(self, filters, limit):
            return [{**SAM_GRANT, "grantee_entity_id": "agent-canonical"}]

    data = await behavior_read_model.build_principal_agents(T, "sam", grants_repo=Grants())
    assert loads == ["rt-1"]
    [agent] = data["agents"]
    assert (agent["agent_ref"], agent["runtime_refs"]) == ("agent-canonical", ["rt-1"])
    assert data["agent_mediated_actions"] == 1


# --- 3. which grant applied ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_validation_and_the_run_writer_agree_through_revocation_and_expiry(stores, monkeypatch):
    from actions.agent.run_linked_execution_writer import _delegation_check
    from actions.delegation import routes
    from actions.delegation.engine import DelegationEngine

    events = []

    class Producer:
        async def publish(self, event):
            events.append(event)

    async def validated(tenant=T):
        request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(
            tenant_id=tenant, require_permission=lambda p: None)))
        body = routes.ValidateRequest(grantee_entity_id=BOT, action="refund", resource="orders:1")
        return (await routes.validate(body, request, engine=DelegationEngine(DelegationRepository()),
                                      producer=Producer()))["data"]

    async def written():
        log, _, _ = await _delegation_check(T, BOT, {"action": "refund", "resource": "orders:1"})
        return log["delegation_check"]

    async def agree():
        a, b = await validated(), await written()
        assert (a["allowed"], a["reason"], a.get("delegation_id")) == (b["allowed"], b["reason"], b.get("delegation_id"))
        return a["allowed"], b

    repo = DelegationRepository()
    row = {**SAM_GRANT, "id": "del-sam", "scope": {"actions": ["refund"], "resources": ["orders:*"]}}
    await repo.insert("del-sam", row)
    allowed, earlier = await agree()
    assert allowed is True and earlier["delegation_id"] == "del-sam"
    assert (await validated("another-tenant"))["allowed"] is False
    await repo.update("del-sam", {"revoked_at": "2026-12-02T00:00:00+00:00"})
    assert (await agree())[0] is False
    assert earlier["allowed"] is True  # the recorded check still says what applied then
    await repo.update("del-sam", {"revoked_at": None, "ends_at": "2026-12-02T00:00:00+00:00"})
    assert (await agree())[0] is False


# --- the two connections -----------------------------------------------------------------------

def test_only_a_redeemed_handoff_makes_the_human_journey_observed():
    facts = [fact("f", "agent_task_started", 1, attributes={"journeyId": "j-1"})]

    def basis(handoffs):
        return agent360_behavior(facts, BOT, handoffs=handoffs)["sections"]["journey"]["data"]["human_journey"]["basis"]

    assert basis([{"journey_id": "j-1", "link_basis": "explicit_handoff"}]) == "observed"
    assert basis([{"journey_id": "j-1", "link_basis": None}]) == "declared"
    assert basis([]) == "declared"


@pytest.mark.asyncio
async def test_the_composer_supplies_recorded_handoffs_for_the_agents_own_journeys(stores, monkeypatch):
    from journeys.handoff import service

    async def load(tenant_id, ref):
        return [fact("f", "agent_task_started", 1, attributes={"journeyId": "j-1"}),
                fact("c", "agent_task_started", 2, agent="child", attributes={"journeyId": "j-other"})], False

    asked = []

    async def handoffs(tenant_id, journey_id):
        asked.append((tenant_id, journey_id))
        return [{"journey_id": journey_id, "link_basis": "explicit_handoff", "from_session_id": "secret"}]

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)
    monkeypatch.setattr(service, "list_handoffs", handoffs)
    # Off by default: a deployment without journey handoffs asks for none.
    assert (await behavior_read_model.load_behavior_inputs(T, BOT)).handoffs == [] and asked == []
    monkeypatch.setattr(settings, "identity_continuity", dataclasses.replace(
        settings.identity_continuity, journey_handoff_enabled=True))
    inputs = await behavior_read_model.load_behavior_inputs(T, BOT)
    assert asked == [(T, "j-1")]
    assert inputs.handoffs == [{"journey_id": "j-1", "link_basis": "explicit_handoff"}]
    asked.clear()
    assert (await behavior_read_model.load_behavior_inputs(T, BOT, include_handoffs=False)).handoffs == []
    assert asked == []


@pytest.mark.asyncio
async def test_a_canonical_agent_id_reads_its_bound_runtime_reference(stores):
    resolve = behavior_read_model.resolve_runtime_ref
    assert await resolve(T, "unbound") == ("unbound", "source_reported", None)
    await _bind("rt-1", "dep-1")
    assert await resolve(T, "agent-canonical") == ("rt-1", "tenant_admin_explicit_binding", {"dep-1"})
    await _bind("rt-2", "dep-2")
    assert await resolve(T, "agent-canonical") == (None, "ambiguous_runtime_binding", None)


@pytest.mark.asyncio
async def test_a_canonical_agents_behavior_is_limited_to_its_bound_deployment(stores, monkeypatch):
    from actions.agent.agent360_provider import RepositoryAgent360Source

    async def load(tenant_id, ref):
        return [fact("mine", "agent_action_selected", 1, agent="rt-1", decision_ref="d-mine"),
                fact("other", "agent_action_selected", 2, agent="rt-1", deployment="dep-9", decision_ref="d-other"),
                fact("none", "agent_action_selected", 3, agent="rt-1", deployment=None, decision_ref="d-none")], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)
    await _bind("rt-1", "dep-1")

    def decisions(model):
        return sorted(row["decision_id"] for row in model["sections"]["decisions"]["data"])

    assert decisions(await behavior_read_model.read_agent_behavior(T, "agent-canonical")) == ["d-mine"]
    source = RepositoryAgent360Source()
    batch = await source.behavior_read_model(T, "rt-1", canonical_agent_id="agent-canonical")
    assert decisions(batch.rows[0]) == ["d-mine"]
    # The runtime reference itself still reads everything reported under it.
    assert decisions(await behavior_read_model.read_agent_behavior(T, "rt-1")) == ["d-mine", "d-none", "d-other"]
    # A second deployment bound to the same Agent is included.
    await _bind("rt-1", "dep-9", namespace="ns-2")
    assert decisions(await behavior_read_model.read_agent_behavior(T, "agent-canonical")) == ["d-mine", "d-other"]


@pytest.mark.asyncio
async def test_a_bound_agents_work_is_judged_against_grants_made_to_the_canonical_agent(stores, monkeypatch):
    from actions.agent import deployment_routes
    from actions.agent.agent360_provider import RepositoryAgent360Source

    async def load(tenant_id, ref):
        return [fact("pick", "agent_action_selected", 1, agent="rt-1", decision_ref="d-1"),
                fact("spend", "agent_transaction_initiated", 2, agent="rt-1", decision_ref="d-1",
                     delegation_id="del-c", amount=Decimal("100"), currency="USD")], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)
    monkeypatch.setattr(deployment_routes, "_require_registry_enabled", lambda: None)
    monkeypatch.setattr(deployment_routes, "_tenant", lambda request: SimpleNamespace(tenant_id=T))
    _reads_people(monkeypatch)
    await DelegationRepository().insert("del-c", {
        **SAM_GRANT, "id": "del-c", "delegation_id": "del-c", "grantee_entity_id": "agent-canonical",
        "scope": {"max_amount": "10"}})
    await _bind("rt-1", "dep-1")

    def checks(model):
        return [(c["status"], c["grant_id"]) for c in model["sections"]["authority"]["data"]]

    assert checks(await behavior_read_model.read_agent_behavior(T, "agent-canonical")) == [("outside", "del-c")]
    batch = await RepositoryAgent360Source().behavior_read_model(T, "rt-1", canonical_agent_id="agent-canonical")
    assert checks(batch.rows[0]) == [("outside", "del-c")]
    detail = (await deployment_routes.agent_decision_detail("agent-canonical", "d-1", None))["data"]
    assert detail["responsibility"]["authorization_actor"]["value"] == "sam"


@pytest.mark.asyncio
async def test_decision_detail_is_limited_to_the_bound_deployment(stores, monkeypatch):
    from actions.agent import deployment_routes
    from shared.common.common import NotFoundError

    async def load(tenant_id, ref):
        return [fact("mine", "agent_action_selected", 1, agent="rt-1", decision_ref="d-mine"),
                fact("other", "agent_action_selected", 2, agent="rt-1", deployment="dep-9", decision_ref="d-other")], False

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)
    monkeypatch.setattr(deployment_routes, "_require_registry_enabled", lambda: None)
    monkeypatch.setattr(deployment_routes, "_tenant", lambda request: SimpleNamespace(tenant_id=T))
    _reads_people(monkeypatch)
    await _bind("rt-1", "dep-1")

    async def read(decision_id):
        return (await deployment_routes.agent_decision_detail("agent-canonical", decision_id, None))["data"]

    assert await read("d-mine")
    with pytest.raises(NotFoundError):
        await read("d-other")


@pytest.mark.asyncio
async def test_a_decision_missing_from_a_cut_short_read_is_unknown_not_absent(stores, monkeypatch):
    from actions.agent import deployment_routes
    from shared.common.common import NotFoundError

    truncated = True

    async def load(tenant_id, ref):
        return [fact("mine", "agent_action_selected", 1, agent=ref, decision_ref="d-1")], truncated

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)
    monkeypatch.setattr(deployment_routes, "_require_registry_enabled", lambda: None)
    monkeypatch.setattr(deployment_routes, "_tenant", lambda request: SimpleNamespace(tenant_id=T))
    _reads_people(monkeypatch)

    async def read(decision_id):
        return (await deployment_routes.agent_decision_detail("rt-1", decision_id, None))["data"]

    assert await read("d-older") == {"state": "unknown", "reason": "agent_behavior_source_truncated",
                                     "decision_id": "d-older", "envelope": None, "source_truncated": True}
    found = await read("d-1")
    assert found["state"] == "available" and found["source_truncated"] is True
    truncated = False
    assert (await read("d-1"))["source_truncated"] is False
    with pytest.raises(NotFoundError):
        await read("d-older")


def test_a_decision_row_carries_the_override_and_whether_an_outcome_is_linked():
    facts = [*sams_work(), fact("ov", "agent_human_override_observed", 5, decision_ref="d-1",
                                attributes={"overriddenBy": "lee", "overrideKind": "corrected_amount"}), *pats_work()]
    rows = agent360_behavior(facts, BOT)["sections"]["decisions"]["data"]
    [sam] = [r for r in rows if r["scope"]["run_id"] == "run-sam"]
    assert [(o["event_id"], o["overridden_by"]["value"], o["outcome_state"]) for o in sam["overrides"]] == [
        ("ov", "lee", "linked")]


@pytest.mark.asyncio
async def test_noesis_states_an_ambiguous_binding_instead_of_no_behavior(stores):
    from intelligence.noesis.adapters.agent_behavior_adapter import agent_behavior

    await _bind("rt-1", "dep-1")
    await _bind("rt-2", "dep-2")
    result = await agent_behavior(T, "agent-canonical")
    assert result["sufficient"] is False
    assert "several runtime references" in result["answer"]


def _reads_people(monkeypatch):
    """These tests call the route without a signed-in caller."""
    from intelligence.agent_choice import routes

    async def allowed(request, decision_ref):
        return True

    monkeypatch.setattr(routes, "may_read_people", allowed)


def test_approval_latency_median_of_even_sample_averages_the_middle_pair():
    facts = [fact("ask-1", "agent_authorization_requested", 1, authorization_ref="az-1"),
             fact("ok-1", "agent_authorization_granted", 3, authorization_ref="az-1"),
             fact("ask-2", "agent_authorization_requested", 1, authorization_ref="az-2"),
             fact("ok-2", "agent_authorization_granted", 5, authorization_ref="az-2")]
    coupling = human_agent_coupling("sam", facts, [BOT])
    # 120 s and 240 s: the median is 180 s, not the upper-middle 240 s.
    assert coupling["approval_requests"] == 2 and coupling["approval_latency_seconds_median"] == 180.0


def test_tool_latency_median_of_even_sample_averages_the_middle_pair():
    facts = [fact(f"t-{ms}", "agent_tool_completed", 1, tool_name="search", status="succeeded", latency_ms=ms)
             for ms in (10, 20, 30, 40)]
    assert behavior_features(facts, [])["latency_ms_median"] == 25
