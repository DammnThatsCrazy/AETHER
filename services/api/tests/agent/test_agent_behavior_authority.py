"""Authority boundaries, responsibility roles and influence semantics (WO-020–WO-023)."""
from __future__ import annotations

from itertools import permutations

import pytest

from actions.delegation.authority_boundary import INSIDE, OUTSIDE, UNKNOWN, ObservedAction, check_action
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior.dynamics import influence_graph
from intelligence.agent_behavior.facts import normalize_rows
from intelligence.agent_behavior.read_models import agent360_behavior
from intelligence.agent_behavior.responsibility import (
    CIRCUMSTANTIAL_CAP, ROLES, InfluenceEdge, decompose, infer_influence, observed_influence,
)
from intelligence.risk360.agent_behavior_signals import signals_from_authority_checks

T = "tenant-auth"
GRANT = {
    "delegation_id": "del-1", "grantor_entity_id": "person-1", "grantee_entity_id": "agent-1",
    "starts_at": "2026-10-01T00:00:00Z", "ends_at": "2026-11-01T00:00:00Z",
    "scope": {"actions": ["purchase"], "resources": ["merchant:*"], "max_amount": "100.00",
              "daily_limit": "150.00", "merchant_allowlist": ["shop-1", "shop-2"],
              "asset_allowlist": ["USD"], "human_approval_threshold": "80.00"},
}


def act(eid="a1", amount="20.00", at="2026-10-22T10:00:00Z", **kw):
    base = dict(event_id=eid, actor_ref="agent-1", action="purchase", occurred_at=at,
                resource="merchant:shop-1", amount=amount, merchant="shop-1", asset="USD")
    base.update(kw)
    return ObservedAction(**base)


def test_inside_boundary_explains_that_it_is_not_an_authorization_decision():
    r = check_action(act(), [GRANT])
    assert r.status == INSIDE and r.grant_id == "del-1"
    assert "daily_limit_checked_against_observed_spend_only" in r.notes
    assert "not an authorization decision" in r.to_dict()["note"]


@pytest.mark.parametrize("kwargs,reason", [
    ({"amount": "120.00"}, "max_transaction_exceeded"),
    ({"merchant": "shop-9"}, "merchant_not_allowlisted"),
    ({"asset": "BTC"}, "asset_not_allowlisted"),
    ({"action": "transfer_asset"}, "action_not_in_scope"),
    ({"resource": "wallet:abc"}, "resource_not_in_scope"),
    ({"at": "2026-12-01T00:00:00Z"}, "grant_not_active_at_action_time"),
    ({"amount": "90.00"}, "human_approval_required_not_observed"),
])
def test_outside_boundary_names_the_violation(kwargs, reason):
    r = check_action(act(**kwargs), [GRANT])
    assert r.status == OUTSIDE and reason in r.reasons


def _grant(ref, person="person-1", **scope):
    return {"delegation_id": ref, "grantor_entity_id": person, "grantee_entity_id": "agent-1",
            "starts_at": "2026-10-01T00:00:00Z", "scope": scope}


def test_a_cited_grant_is_the_only_one_considered():
    grants = [_grant("g1", max_amount="10"), _grant("g2", "person-2", max_amount="100")]
    r = check_action(act(amount="25", grant_ref="g1"), grants)
    assert (r.status, r.grant_id, r.reasons) == (OUTSIDE, "g1", ["max_transaction_exceeded"])
    assert check_action(act(amount="25"), grants).grant_id == "g2"


@pytest.mark.parametrize("grants", [[], [_grant("g2")]])
def test_citing_a_grant_that_is_not_recorded_is_unknown(grants):
    r = check_action(act(grant_ref="g9"), grants)
    assert (r.status, r.grant_id, r.reasons) == (UNKNOWN, None, ["cited_grant_not_found"])


@pytest.mark.parametrize("scope, missing, reason", [
    ({"merchant_allowlist": ["shop-1"]}, "merchant", "merchant_not_reported"),
    ({"protocol_allowlist": ["uniswap"]}, "protocol", "protocol_not_reported"),
    ({"asset_allowlist": ["USD"]}, "asset", "asset_not_reported"),
    ({"resources": ["merchant:*"]}, "resource", "resource_not_reported"),
    ({"max_amount": "10"}, "amount", "amount_not_reported"),
    ({"daily_limit": "10"}, "amount", "amount_not_reported"),
    ({"human_approval_threshold": "10"}, "amount", "amount_not_reported"),
])
def test_a_limit_without_its_evidence_is_unknown_not_inside(scope, missing, reason):
    r = check_action(act(**{missing: None}), [_grant("g1", **scope)])
    assert (r.status, r.reasons) == (UNKNOWN, [reason])
    assert signals_from_authority_checks(T, "agent-1", [r.to_dict()]) == []
    # The same value missing under a grant that does not limit it is no problem.
    assert check_action(act(**{missing: None}), [_grant("g1")]).status == INSIDE


@pytest.mark.parametrize("limit", ["max_amount", "daily_limit", "human_approval_threshold"])
@pytest.mark.parametrize("value", ["ten dollars", "NaN", True])
def test_a_grant_limit_that_cannot_be_read_is_unknown_not_unlimited(limit, value):
    r = check_action(act(), [_grant("g1", **{limit: value})])
    assert (r.status, r.reasons) == (UNKNOWN, [f"{limit}_unreadable"])
    assert signals_from_authority_checks(T, "agent-1", [r.to_dict()]) == []
    # "*" and an absent value still mean no limit.
    assert all(check_action(act(), [_grant("g1", **{limit: v})]).status == INSIDE for v in ("*", None))


@pytest.mark.parametrize("bound", ["starts_at", "ends_at", "revoked_at"])
def test_a_grant_time_that_cannot_be_read_is_unknown_not_active(bound):
    r = check_action(act(), [{**_grant("g1"), bound: "soon"}])
    assert (r.status, r.reasons) == (UNKNOWN, ["grant_window_unreadable"])
    # A bound that can be read and rules the grant out still decides.
    ended = {**_grant("g1"), "ends_at": "2026-10-02T00:00:00Z", "revoked_at": "2026-10-02T00:00:00Z", bound: "soon"}
    assert check_action(act(), [ended]).reasons == ["grant_not_active_at_action_time"]
    assert check_action(act(at="soon"), [_grant("g1")]).reasons == ["action_time_unknown"]


def test_a_grant_open_to_any_resource_needs_no_resource():
    assert check_action(act(resource=None), [_grant("g1", resources=["*"])]).status == INSIDE


def test_a_broken_limit_outranks_missing_evidence_and_names_both():
    r = check_action(act(amount="25", merchant=None), [_grant("g1", max_amount="10", merchant_allowlist=["shop-1"])])
    assert r.status == OUTSIDE
    assert r.reasons == ["max_transaction_exceeded", "merchant_not_reported"]


def test_uncited_grants_prefer_inside_then_unknown_then_outside():
    outside, unknown = _grant("g1", max_amount="1"), _grant("g2", merchant_allowlist=["x"], protocol_allowlist=["y"])
    missing = act(merchant=None)
    assert check_action(missing, [outside, unknown]).grant_id == "g2"
    assert check_action(missing, [outside, unknown, _grant("g3")]).grant_id == "g3"


def test_the_agent_page_checks_each_action_against_the_grant_it_cites():
    grants = [_grant("g1", max_amount="3"), _grant("g2", "person-2", max_amount="100")]
    facts = _facts(_acts(agent="agent-1", delegationId="g1", actionId="buy-1"),
                   ("agent_transaction_settled", "agent-1", {"amount": "5", "actionId": "buy-1"}))
    checks = agent360_behavior(facts, "agent-1", grants=grants)["sections"]["authority"]["data"]
    # The settled phase does not repeat the citation; it is still the same purchase.
    assert [(chk["status"], chk["grant_id"]) for chk in checks] == [("outside", "g1")] * 2


def test_human_approval_and_daily_limit():
    approved = check_action(act(amount="90.00", human_approval_ref="appr-1"), [GRANT])
    assert approved.status == INSIDE and approved.requires_human_approval and approved.human_approval_observed
    earlier = [act("p1", "70.00", "2026-10-22T08:00:00Z"), act("p2", "60.00", "2026-10-22T09:00:00Z"),
               act("p0", "99.00", "2026-10-21T09:00:00Z")]
    r = check_action(act(amount="30.00"), [GRANT], earlier)
    assert r.status == OUTSIDE and r.reasons == ["daily_limit_exceeded"]


def test_no_grant_is_unknown_not_outside():
    assert check_action(act(), []).status == UNKNOWN
    assert check_action(act(at="not-a-time"), [GRANT]).status == UNKNOWN


def _facts(*events):
    rows = []
    for i, (etype, agent, props) in enumerate(events):
        rows.extend(AgentExecutionProjector().project({
            "messageId": f"r-{i:03d}", "type": etype, "tenantId": T,
            "timestamp": f"2026-10-22T10:00:{i:02d}Z", "properties": {"agentId": agent, **props},
        }).rows)
    return normalize_rows(rows, T)


def test_roles_are_independent_and_never_copied():
    facts = _facts(
        ("agent_objective_created", "orch", {"objectiveId": "o1", "ownerActorId": "person-1"}),
        ("agent_subagent_spawned", "orch", {"parentAgentId": "orch", "childAgentId": "buyer"}),
        ("agent_action_selected", "buyer", {"decisionId": "d1", "objectiveId": "o1", "recommendedBy": "advisor"}),
        ("agent_authorization_granted", "buyer", {"decisionId": "d1", "approverActorId": "person-2"}),
        ("agent_transaction_initiated", "buyer", {"decisionId": "d1", "objectiveId": "o1", "amount": "40"}),
    )
    action = facts[-1]
    roles = decompose(action, facts, influence=observed_influence(facts))
    assert set(roles) == set(ROLES)
    assert roles["execution_actor"]["value"] == "buyer"
    assert roles["decision_actor"]["value"] == "buyer"
    assert roles["instruction_source"]["value"] == "orch"
    assert roles["initiating_actor"] == {**roles["initiating_actor"], "value": "orch", "basis": "derived"}
    assert roles["authorization_actor"]["value"] == "person-2"
    assert roles["authorization_actor"]["basis"] == "declared"
    assert roles["objective_owner"]["value"] == "person-1"
    assert roles["funding_actor"]["epistemic_status"] == "unavailable"
    assert roles["beneficiary_actor"]["value"] is None and roles["beneficiary_actor"]["basis"] == "unknown"
    assert roles["influencing_actor"]["value"] in {"orch", "advisor"}


def _delegates(parent, task=None, child="w", **extra):
    return ("agent_delegated_task", parent, {"delegatedToAgentId": child, **({"taskId": task} if task else {}), **extra})


def _acts(task=None, agent="w", **extra):
    return ("agent_transaction_initiated", agent, {"amount": "5", **({"taskId": task} if task else {}), **extra})


def _instructed(action, facts):
    role = decompose(action, facts)["instruction_source"]
    return role["value"], role["basis"]


def test_each_task_names_its_own_parent_in_any_order():
    facts = _facts(_delegates("P1", "t1"), _delegates("P2", "t2"), _acts("t1"), _acts("t2"))
    for order in permutations(facts):
        assert _instructed(facts[2], order) == ("P1", "observed")
        assert _instructed(facts[3], order) == ("P2", "observed")


def test_a_later_assignment_does_not_change_an_earlier_action():
    facts = _facts(_delegates("P1"), _acts(), _delegates("P2"))
    assert _instructed(facts[1], facts[::-1]) == ("P1", "observed")


def test_two_possible_parents_are_unknown():
    facts = _facts(_delegates("P1"), _delegates("P2"), _acts())
    assert _instructed(facts[2], facts) == (None, "unknown")
    assert decompose(facts[2], facts)["initiating_actor"]["basis"] == "unknown"


def test_a_handoff_for_another_task_does_not_name_the_parent():
    facts = _facts(_delegates("P1", "t1"), _acts("t2"))
    assert _instructed(facts[1], facts) == (None, "unknown")


def test_the_parent_run_decides_when_two_parents_reuse_a_task_name():
    facts = _facts(_delegates("P1", "t1", runId="r1"), _delegates("P2", "t1", runId="r2"),
                   _acts("t1", runId="r3", parentRunId="r2"), _acts("t1", runId="r4"))
    assert _instructed(facts[2], facts) == ("P2", "observed")
    assert _instructed(facts[3], facts) == (None, "unknown")


def test_the_chain_above_follows_the_same_task():
    facts = _facts(_delegates("R1", "t1", child="mid"), _delegates("R2", "t2", child="mid"),
                   _delegates("mid", "t2"), _acts("t2"))
    assert decompose(facts[3], facts)["initiating_actor"]["value"] == "R2"
    # Two people's agents above, and nothing says which: no guess at the top.
    facts = _facts(_delegates("R1", child="mid"), _delegates("R2", child="mid"), _delegates("mid", "t2"), _acts("t2"))
    assert _instructed(facts[3], facts) == ("mid", "observed")
    assert decompose(facts[3], facts)["initiating_actor"]["basis"] == "unknown"


def test_a_step_handed_down_under_its_own_name_keeps_its_root():
    facts = _facts(_delegates("root", "t1", child="mid"), _delegates("mid", "t1-step"), _acts("t1-step"))
    assert decompose(facts[2], facts)["initiating_actor"]["value"] == "root"


def test_a_later_phase_keeps_the_task_and_time_the_purchase_began_with():
    settled = ("agent_transaction_settled", "w", {"amount": "5", "actionId": "buy-1"})
    facts = _facts(_delegates("P1", "t1"), _acts("t2", actionId="buy-1"), settled)
    assert _instructed(facts[2], facts) == (None, "unknown")
    facts = _facts(_delegates("P1", "t1"), _acts("t1", actionId="buy-1"), _delegates("P2", "t2"), settled)
    assert _instructed(facts[3], facts) == ("P1", "observed")
    # No task anywhere: only P1 had handed over work when the purchase began.
    facts = _facts(_delegates("P1"), _acts(actionId="buy-1"), _delegates("P2"), settled)
    assert _instructed(facts[3], facts) == ("P1", "observed")


def test_influence_shows_only_what_reaches_this_agent():
    mine = [_delegates("top", child="parent"), _delegates("parent", child="a"), _delegates("a", child="helper"),
            ("agent_policy_evaluated", "a", {"policyId": "spend", "decision": "deny"})]
    unrelated = [_delegates("parent", child="sibling"), _delegates("stranger", child="other"),
                 _delegates("stranger", child="helper"),
                 ("agent_policy_evaluated", "other", {"policyId": "secret", "decision": "deny"})]
    graph = influence_graph(_facts(*mine), subject="a")
    assert graph["nodes"] == ["a", "helper", "parent", "policy:spend", "top"]
    both = influence_graph(_facts(*mine, *unrelated), subject="a")
    assert both == graph


def test_the_agent_page_scopes_its_influence_section():
    facts = _facts(_acts(agent="a"), _delegates("stranger", child="other"))
    data = agent360_behavior(facts, "a")["sections"]["influence"]["data"]
    assert data["nodes"] == [] and data["edges"] == []


def test_grant_backed_authorization_and_ambiguity():
    facts = _facts(("agent_transaction_initiated", "agent-1", {"amount": "5"}))
    roles = decompose(facts[0], facts, grants=[GRANT])
    assert roles["authorization_actor"]["value"] == "person-1"
    assert roles["authorization_actor"]["epistemic_status"] == "resolved"
    two = [GRANT, {**GRANT, "delegation_id": "del-2", "grantor_entity_id": "person-3"}]
    assert decompose(facts[0], facts, grants=two)["authorization_actor"]["basis"] == "unknown"
    assert decompose(facts[0], facts)["instruction_source"]["basis"] == "unknown"


def test_influence_edges_and_guardrail():
    facts = _facts(
        ("agent_subagent_spawned", "orch", {"parentAgentId": "orch", "childAgentId": "w"}),
        ("agent_policy_evaluated", "w", {"policyId": "spend", "decision": "deny"}),
    )
    edges = {(e.source, e.relation): e for e in observed_influence(facts)}
    assert edges[("orch", "instructed")].state == "observed"
    assert edges[("policy:spend", "blocked")].target == "w"
    weak = infer_influence("x", "y", {"shared_egress": ["e1"], "shared_tools": ["e2"], "similar_behavior": ["e3"],
                                      "timing_correlation": ["e4"], "overlapping_targets": ["e5"]})
    assert weak.confidence <= CIRCUMSTANTIAL_CAP and weak.implies_control is False
    assert weak.competing_explanations
    with pytest.raises(ValueError):
        InfluenceEdge("x", "y", "influenced", "inferred", ("e",), implies_control=True)
    with pytest.raises(ValueError):
        InfluenceEdge("x", "y", "instructed", "observed", ())


def test_one_purchase_across_lifecycle_phases_counts_once():
    """initiated -> authorized -> settled of one $60 purchase is one spend: it must
    not breach a $100 daily limit, and value counts the amount once. Phases are
    correlated only by explicit references; uncorrelated events stay distinct."""
    from intelligence.agent_behavior.read_models import agent360_behavior

    grant = {**GRANT, "scope": {**GRANT["scope"], "daily_limit": "100.00"}}
    purchase = {"amount": "60.00", "currency": "USD", "actionType": "purchase", "merchant": "shop-1",
                "resourceRef": "merchant:shop-1", "objectType": "order", "objectId": "o-1", "decisionId": "d-1"}
    facts = _facts(*[(f"agent_transaction_{phase}", "agent-1", purchase)
                     for phase in ("initiated", "authorized", "settled")])
    sections = agent360_behavior(facts, "agent-1", grants=[grant])["sections"]
    checks = sections["authority"]["data"]
    assert len(checks) == 3
    assert not any("daily_limit_exceeded" in c["reasons"] for c in checks)
    value = sections["value"]["data"]
    assert [r["event_id"] for r in value["actions"]] == [facts[-1].event_id]  # the settled phase
    assert [t["amount"] for t in value["totals"]] == ["60.00"]

    # Without an explicit correlation reference two $60 purchases are two spends.
    loose = {k: v for k, v in purchase.items() if k not in {"objectType", "objectId"}}
    facts = _facts(("agent_transaction_settled", "agent-1", loose), ("agent_transaction_settled", "agent-1", loose))
    checks = agent360_behavior(facts, "agent-1", grants=[grant])["sections"]["authority"]["data"]
    assert "daily_limit_exceeded" in checks[-1]["reasons"]


def test_expired_or_revoked_grants_still_judge_the_actions_they_covered():
    """Rebuilding a model after a grant lapses must not turn actions it covered into
    unknown/no_recorded_grant; actions after revocation are outside the grant."""
    import asyncio

    from actions.agent.behavior_read_model import load_behavior_inputs
    from repositories.repos import DelegationRepository, reset_in_memory_stores

    reset_in_memory_stores()
    repo = DelegationRepository()
    grant = asyncio.run(repo.grant(
        delegation_id="del-hist", tenant_id=T, grantor_entity_id="person-1", grantee_entity_id="agent-1",
        scope=GRANT["scope"], starts_at="2026-10-01T00:00:00Z", ends_at="2026-10-30T00:00:00Z"))
    assert asyncio.run(repo.active_for("agent-1", T)) == []  # lapsed relative to now

    inputs = asyncio.run(load_behavior_inputs(T, "agent-1"))
    assert [g["delegation_id"] for g in inputs.grants] == [grant["delegation_id"]]
    assert check_action(act(at="2026-10-22T10:00:00Z"), inputs.grants).status == INSIDE
    late = check_action(act(at="2026-10-31T10:00:00Z"), inputs.grants)
    assert late.status == OUTSIDE and late.reasons[0] == "grant_not_active_at_action_time"

    facts = _facts(("agent_transaction_initiated", "agent-1", {"amount": "5"}))  # 2026-10-22
    assert decompose(facts[0], facts, grants=inputs.grants)["authorization_actor"]["value"] == "person-1"
    expired_before = {**GRANT, "delegation_id": "del-old", "grantor_entity_id": "person-9",
                      "starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-02-01T00:00:00Z"}
    # A grant that had already expired at action time is not a candidate grantor.
    assert decompose(facts[0], facts, grants=[*inputs.grants, expired_before])[
        "authorization_actor"]["value"] == "person-1"
    reset_in_memory_stores()


def test_requested_or_denied_authorization_is_not_observed_approval():
    """The same authorizationId names requested, granted and denied, so only a
    grant at or before the action counts as human approval."""
    from intelligence.agent_behavior.read_models import agent360_behavior

    big = {"amount": "90.00", "currency": "USD", "actionType": "purchase", "merchant": "shop-1",
           "resourceRef": "merchant:shop-1", "authorizationId": "appr-1"}  # above the 80.00 threshold

    def approval(*statuses):
        facts = _facts(*[(f"agent_authorization_{s}", "agent-1", {"authorizationId": "appr-1"}) for s in statuses],
                       ("agent_transaction_settled", "agent-1", big))
        [check] = agent360_behavior(facts, "agent-1", grants=[GRANT])["sections"]["authority"]["data"]
        return check

    for statuses in (("requested",), ("requested", "denied"), ("granted", "denied")):
        check = approval(*statuses)
        assert check["human_approval_observed"] is False, statuses
        assert "human_approval_required_not_observed" in check["reasons"], statuses
    granted = approval("requested", "granted")
    assert granted["human_approval_observed"] is True
    assert "human_approval_required_not_observed" not in granted["reasons"]



def test_repeat_purchases_of_one_product_stay_distinct():
    """An object names a target, not a transaction: two purchases of one product
    under different decisions are two spends, unless an actionId joins them."""
    from intelligence.agent_behavior.read_models import agent360_behavior

    grant = {**GRANT, "scope": {**GRANT["scope"], "daily_limit": "100.00"}}
    base = {"amount": "60.00", "currency": "USD", "actionType": "purchase", "merchant": "shop-1",
            "resourceRef": "merchant:shop-1", "objectType": "product", "objectId": "sku-1"}
    facts = _facts(("agent_transaction_settled", "agent-1", {**base, "decisionId": "d-1"}),
                   ("agent_transaction_settled", "agent-1", {**base, "decisionId": "d-2"}))
    sections = agent360_behavior(facts, "agent-1", grants=[grant])["sections"]
    assert "daily_limit_exceeded" in sections["authority"]["data"][-1]["reasons"]
    assert [t["amount"] for t in sections["value"]["data"]["totals"]] == ["120.00"]


def test_correlated_action_keeps_the_decision_link_from_an_earlier_phase():
    """Settlement often omits decisionId; the single value row must keep the link
    the initiation reported, so attribution does not fall back to unattributed."""
    from intelligence.agent_behavior.read_models import agent360_behavior

    pay = {"amount": "60.00", "currency": "USD", "actionType": "purchase", "actionId": "act-1"}
    facts = _facts(
        ("agent_action_selected", "agent-1", {"decisionId": "d-1", "candidateId": "c-1"}),
        ("agent_transaction_initiated", "agent-1", {**pay, "decisionId": "d-1"}),
        ("agent_transaction_settled", "agent-1", pay),
    )
    [row] = agent360_behavior(facts, "agent-1")["sections"]["value"]["data"]["actions"]
    assert row["event_id"] == facts[-1].event_id and row["class"] == "agent_selected_and_executed"


def test_approval_timeline_compares_instants_not_strings():
    """Silver mixes whole and fractional seconds; "...00Z" sorts after
    "...00.100000Z" as text, which would hide a grant or reorder a denial."""
    import dataclasses

    from intelligence.agent_behavior.read_models import _approval_timeline, _granted_approval_ref

    grant, deny, action = _facts(
        ("agent_authorization_granted", "agent-1", {"authorizationId": "appr-1"}),
        ("agent_authorization_denied", "agent-1", {"authorizationId": "appr-1"}),
        ("agent_transaction_settled", "agent-1", {"amount": "90.00", "authorizationId": "appr-1"}),
    )
    grant = dataclasses.replace(grant, occurred_at="2026-10-22T10:00:00Z")
    action = dataclasses.replace(action, occurred_at="2026-10-22T10:00:00.100000Z")
    assert _granted_approval_ref(action, _approval_timeline([grant])) == "appr-1"
    deny = dataclasses.replace(deny, occurred_at="2026-10-22T10:00:00.050000Z")  # after the grant
    assert _granted_approval_ref(action, _approval_timeline([grant, deny])) is None


def test_correlated_action_keeps_currency_from_an_earlier_phase():
    from intelligence.agent_behavior.read_models import agent360_behavior

    facts = _facts(
        ("agent_transaction_initiated", "agent-1", {"amount": "60.00", "currency": "USD", "actionId": "act-1"}),
        ("agent_transaction_settled", "agent-1", {"amount": "60.00", "actionId": "act-1"}),
    )
    value = agent360_behavior(facts, "agent-1")["sections"]["value"]["data"]
    assert [r["currency"] for r in value["actions"]] == ["USD"]
    assert [(t["currency"], t["amount"]) for t in value["totals"]] == [("USD", "60.00")]


def test_daily_limit_orders_spends_by_instant_not_timestamp_text():
    # "…10:00:00Z" sorts after "…10:00:00.200000Z" as text, which hid the
    # earlier spend and classified the second purchase inside the limit.
    grant = {**GRANT, "scope": {**GRANT["scope"], "daily_limit": "100.00",
                                "human_approval_threshold": None}}
    first = act("p1", amount="60.00", at="2026-10-22T10:00:00Z")
    second = act("p2", amount="60.00", at="2026-10-22T10:00:00.200000Z")
    assert check_action(first, [grant], [first, second]).status == INSIDE
    r = check_action(second, [grant], [first, second])
    assert r.status == OUTSIDE and "daily_limit_exceeded" in r.reasons


def test_daily_limit_buckets_by_normalized_utc_day():
    grant = {**GRANT, "scope": {**GRANT["scope"], "daily_limit": "100.00",
                                "human_approval_threshold": None}}
    # 2026-10-21T23:30-02:00 is 2026-10-22T01:30Z: the same UTC day.
    first = act("p1", amount="60.00", at="2026-10-21T23:30:00-02:00")
    second = act("p2", amount="60.00", at="2026-10-22T09:00:00Z")
    assert "daily_limit_exceeded" in check_action(second, [grant], [first, second]).reasons
    # 2026-10-22T01:00+02:00 is 2026-10-21T23:00Z: the previous UTC day.
    other_day = act("p3", amount="60.00", at="2026-10-22T01:00:00+02:00")
    assert check_action(second, [grant], [other_day, second]).status == INSIDE


# ── One currency per limit (repair 1c) ─────────────────────────────────────


def _daily(limit="100", **scope):
    return {**GRANT, "scope": {"daily_limit": limit, **scope}}


def _earlier(amount, asset, n=0):
    return act(f"p{n}", amount, "2026-10-22T08:00:00Z", asset=asset)


def test_yen_spent_earlier_does_not_use_up_a_dollar_limit():
    r = check_action(act(), [_daily()], [_earlier("1000", "JPY")])
    assert r.status == INSIDE and r.reasons == []


def test_earlier_dollars_still_count():                              # control
    r = check_action(act(), [_daily()], [_earlier("90", "USD")])
    assert r.status == OUTSIDE and r.reasons == ["daily_limit_exceeded"]


def test_an_earlier_spend_without_a_currency_is_noted_not_added():
    small = check_action(act(), [_daily()], [_earlier("10", None)])
    assert small.status == INSIDE and "prior_spend_currency_unknown" in small.notes
    large = check_action(act(), [_daily()], [_earlier("90", None)])
    assert large.status == UNKNOWN and large.reasons == ["prior_spend_currency_unknown"]
    sure = check_action(act(), [_daily()], [_earlier("90", None), _earlier("90", "USD", 1)])
    assert sure.status == OUTSIDE and sure.reasons == ["daily_limit_exceeded"]


def test_a_spend_without_a_currency_cannot_be_added_to_earlier_ones():
    r = check_action(act(asset=None), [_daily()], [_earlier("90", "USD")])
    assert r.status == UNKNOWN and r.reasons == ["spend_currency_unknown"]
    alone = check_action(act("a2", "120", asset=None), [_daily()], [])
    assert alone.status == OUTSIDE and alone.reasons == ["daily_limit_exceeded"]


def test_a_limit_without_a_stated_currency_is_noted():
    assert "limit_currency_not_stated" in check_action(act(), [_daily()]).notes
    assert "limit_currency_not_stated" in check_action(act(), [_daily(asset_allowlist=["USD", "EUR"])]).notes
    assert "limit_currency_not_stated" not in check_action(act(), [_daily(asset_allowlist=["USD"])]).notes
    no_limit = {**GRANT, "scope": {"actions": ["purchase"]}}
    assert "limit_currency_not_stated" not in check_action(act(), [no_limit]).notes


def test_currency_codes_match_in_any_letter_case():
    r = check_action(act(asset="usd"), [_daily(asset_allowlist=["USD"])], [_earlier("90", " Usd")])
    assert r.reasons == ["daily_limit_exceeded"]
    # An address is not a code: its letter case can matter.
    assert check_action(act(asset="0xAb"), [_daily(asset_allowlist=["0xab"])]).reasons == ["asset_not_allowlisted"]


@pytest.mark.parametrize("amount", ["NaN", "1,000", None])
def test_an_earlier_spend_with_an_unreadable_amount_is_unknown_not_zero(amount):
    r = check_action(act(), [_daily()], [_earlier(amount, "USD")])
    assert r.status == UNKNOWN and r.reasons == ["prior_spend_amount_unreadable"]
    # It cannot excuse a limit that the readable spends already break.
    sure = check_action(act(), [_daily()], [_earlier(amount, "USD"), _earlier("90", "USD", 1)])
    assert sure.status == OUTSIDE and sure.reasons == ["daily_limit_exceeded"]


def test_an_unreadable_amount_in_another_currency_or_without_a_limit_changes_nothing():
    assert check_action(act(), [_daily()], [_earlier("NaN", "JPY")]).status == INSIDE
    no_limit = {**GRANT, "scope": {"actions": ["purchase"]}}
    assert check_action(act(), [no_limit], [_earlier("NaN", "USD")]).status == INSIDE


@pytest.mark.parametrize("asks", [
    [("granted", "10:00:00Z"), ("denied", "10:00:00Z")],                 # at the same moment
    [("denied", "10:00:00Z"), ("granted", "10:00:00.000Z")],
    [("granted", "10:00:00Z"), ("denied", None)],                        # nobody knows when it was denied
    [("granted", None)],                                                 # or when it was approved
])
def test_an_approval_that_cannot_be_told_from_a_denial_is_a_gap_and_not_an_answer(asks):
    import dataclasses

    from intelligence.agent_behavior.read_models import authority_checks

    facts = _facts(*[(f"agent_authorization_{status}", "agent-1", {"authorizationId": "appr-1"}) for status, _ in asks],
                   ("agent_transaction_settled", "agent-1", {
                       "amount": "90.00", "currency": "USD", "actionType": "purchase", "merchant": "shop-1",
                       "resourceRef": "merchant:shop-1", "authorizationId": "appr-1"}))
    facts = [dataclasses.replace(f, occurred_at=f"2026-10-22T{at}" if at else "sometime") for f, (_, at) in zip(facts, asks)] + [
        dataclasses.replace(facts[-1], occurred_at="2026-10-22T10:05:00Z")]
    for order in (facts, facts[::-1]):
        [check] = authority_checks(order, "agent-1", [GRANT])
        assert check["status"] == "unknown" and check["human_approval_observed"] is False
        assert "human_approval_unclear" in check["reasons"] and "human_approval_required_not_observed" not in check["reasons"]
