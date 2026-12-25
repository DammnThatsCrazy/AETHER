"""Contract B: a recommendation's loop as observed, resolved, inferred, ... stages."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from graph.geo.location_facts import LocationFactRepository
from intelligence.intelligence import routes
from intelligence.intelligence.lineage import LAYERS, build_lineage
from repositories.repos import AnalyticsRepository, analytics_event_record_id, reset_in_memory_stores
from shared.cache.cache import CacheClient
from shared.common.common import NotFoundError


class _Tenant:
    def __init__(self, tenant_id: str) -> None:
        self.tenant_id = tenant_id

    def require_permission(self, _permission: str) -> None:
        return None


def _request(tenant_id="t1"):
    return SimpleNamespace(state=SimpleNamespace(tenant=_Tenant(tenant_id)))


def _rec(**over):
    rec = {
        "recommendation_id": "rec-1", "tenant_id": "t1", "entity_id": "agent-va",
        "recommendation_type": "agent_policy_review", "computed_at": "2026-12-16T09:00:00+00:00",
        "recommended_action": {"action_key": "review", "action_type": "policy_review",
                               "label": "Review the agent's overnight spending policy"},
        "expected_outcome": "fewer out-of-window payments",
        "confidence": {"overall": 0.7}, "data_freshness": {"status": "fresh"},
        "evidence": [
            {"evidence_id": "e1", "source_type": "event", "source_id": "evt-pay",
             "summary": "payment request at 04:00 UTC", "observed_at": "2026-12-16T04:00:00+00:00"},
            {"evidence_id": "e2", "source_type": "economic_state", "source_id": "settle-1",
             "summary": "settled for $100", "observed_at": "2026-12-16T04:05:00+00:00"},
            {"evidence_id": "e3", "source_type": "profile_signal", "source_id": "sig-overnight",
             "summary": "the agent often executes overnight"},
        ],
    }
    rec.update(over)
    return rec


DECISION = {"decision_id": "dec-1", "recommendation_id": "rec-1", "decision_status": "approved",
            "actor_id": "ops-1", "created_at": "2026-12-16T10:00:00+00:00",
            "selected_action": {"label": "Adjust the policy"}}
ACTION = {"action_id": "act-1", "decision_id": "dec-1", "status": "executed", "action_type": "policy_update",
          "actor_type": "human", "created_at": "2026-12-16T11:00:00+00:00"}
OUTCOME = {"outcome_id": "out-1", "action_id": "act-1", "recommendation_id": "rec-1", "label": "success",
           "outcome_type": "out_of_window_spend", "value": -40.0, "currency": "USD",
           "observed_window": {"start": "2026-12-16T11:00:00+00:00", "end": "2026-12-30T11:00:00+00:00"},
           "computed_at": "2026-12-30T12:00:00+00:00"}


def _stored_fact(location_id, tenant_id="t1", event_id="evt-pay"):
    """A location fact as the real producer builds and the repository stores it."""
    from graph.geo.location_producers import _fact

    fact = _fact(tenant_id, "agent-va", "agent_execution_region",
                 {"country": "US", "region": "VA", "city": "Ashburn"}, provider="agent_execution",
                 source_record_id=event_id, subject_type="agent")
    assert fact is not None
    return {**fact.model_dump(mode="json"), "location_id": location_id, "lifecycle_state": "active"}


def _codes(lineage):
    return [issue["code"] for issue in lineage["integrity"]]


def test_each_stage_keeps_its_layer_claim_and_parents():
    context = {"evt-pay": {
        "actor": {"automation": "automated", "basis": "validated_agent_deployment",
                  "performer": {"kind": "agent", "id": "agent-va"},
                  "principal": {"kind": "person", "sdkId": "customer"}},
        "locations": [_stored_fact("loc-1")],
    }}
    out = build_lineage(_rec(), [DECISION], [ACTION], [], [OUTCOME], context)
    stages = {s["stage_id"]: s for s in out["stages"]}

    assert stages["evidence_event:e1"]["claim"] == "observed"
    assert stages["evidence_event:e1"]["source_id"] == "evt-pay"
    actor = stages["event_actor:evt-pay"]
    assert (actor["layer"], actor["claim"], actor["derived_from"]) == (
        "resolved_context", "resolved", ["evidence_event:e1"])
    assert actor["automation"] == "automated"
    place = stages["location_fact:loc-1"]
    assert (place["layer"], place["subject_type"], place["country_code"]) == ("geographic_context", "agent", "US")
    assert place["place_name"] and place["place_name"] in place["summary"]
    assert place["region_type"] in {"admin_region", "city"}
    assert place["provider"] == "agent_execution"
    assert stages["evidence_economic_state:e2"]["layer"] == "economic_outcome"
    # The overnight pattern stays an inference even though the recommendation cites it.
    assert stages["evidence_profile_signal:e3"]["claim"] == "inferred"
    rec = stages["recommendation:rec-1"]
    assert "evidence_profile_signal:e3" in rec["derived_from"]
    assert "location_fact:loc-1" in rec["derived_from"]
    assert stages["decision:dec-1"]["claim"] == "authorized"
    assert stages["action:act-1"]["derived_from"] == ["decision:dec-1"]
    assert stages["outcome:out-1"]["derived_from"] == ["action:act-1"]
    assert [s["layer"] for s in out["stages"]] == sorted(
        (s["layer"] for s in out["stages"]), key=LAYERS.index)
    assert out["summary"]["consistent"] is True and out["summary"]["measured"] is True
    assert out["integrity"] == []


def test_a_recommendation_resting_only_on_inferences_is_flagged():
    rec = _rec(evidence=[{"evidence_id": "e3", "source_type": "ml_prediction", "source_id": "m1",
                          "summary": "predicted churn"}])
    out = build_lineage(rec, [], [], [], [])
    assert _codes(out) == ["recommendation_without_observed_evidence"]
    assert out["summary"]["consistent"] is False


def test_order_breaks_are_flagged():
    early_decision = {**DECISION, "created_at": "2026-12-16T08:00:00+00:00"}
    unapproved = {**DECISION, "decision_id": "dec-2", "decision_status": "deferred"}
    pending_action = {**ACTION, "action_id": "act-2", "decision_id": "dec-2", "status": "planned"}
    measured_on_pending = {**OUTCOME, "outcome_id": "out-2", "action_id": "act-2"}
    stray = {**OUTCOME, "outcome_id": "out-3", "action_id": "act-unknown"}
    before = {**OUTCOME, "outcome_id": "out-4",
              "observed_window": {"start": "2026-12-01T00:00:00+00:00", "end": "2026-12-10T00:00:00+00:00"}}
    late_evidence = _rec(evidence=_rec()["evidence"] + [
        {"evidence_id": "e9", "source_type": "event", "source_id": "evt-late",
         "summary": "later", "observed_at": "2026-12-17T00:00:00+00:00"}])
    out = build_lineage(late_evidence, [early_decision, unapproved], [ACTION, pending_action], [],
                        [measured_on_pending, stray, before])
    codes = _codes(out)
    for code in ("evidence_after_recommendation", "decision_before_recommendation",
                 "action_without_approved_decision", "outcome_on_unexecuted_action",
                 "outcome_without_known_action", "outcome_window_before_action"):
        assert code in codes, code


def test_a_delivered_dispatch_counts_as_the_action_having_run():
    queued = {**ACTION, "status": "queued"}
    dispatch = {"dispatch_id": "d-1", "action_id": "act-1", "status": "delivered", "target_type": "slack",
                "created_at": "2026-12-16T11:01:00+00:00"}
    out = build_lineage(_rec(), [DECISION], [queued], [dispatch], [OUTCOME])
    assert "outcome_on_unexecuted_action" not in _codes(out)
    assert {s["stage_id"]: s for s in out["stages"]}["dispatch:d-1"]["claim"] == "executed"


@pytest.mark.asyncio
async def test_route_reads_the_loop_and_the_event_context_for_this_tenant_only():
    reset_in_memory_stores()
    await routes._recommendations.insert("rec-1", _rec())
    await routes._decisions.insert("dec-1", {**DECISION, "tenant_id": "t1"})
    await routes._actions.insert("act-1", {**ACTION, "tenant_id": "t1"})
    await routes._outcomes.insert("out-1", {**OUTCOME, "tenant_id": "t1"})
    analytics = AnalyticsRepository(CacheClient())
    await analytics._events.insert(analytics_event_record_id("t1", "evt-pay"), {
        "tenant_id": "t1", "event_id": "evt-pay",
        "actor": {"automation": "automated", "performer": {"kind": "agent", "id": "agent-va"},
                  "principal": {"kind": "person"}}})
    facts = LocationFactRepository()
    await facts.insert("loc-1", _stored_fact("loc-1"))
    await facts.insert("loc-x", _stored_fact("loc-x", tenant_id="t2"))

    data = (await routes.get_recommendation_lineage("rec-1", _request()))["data"]
    ids = {s["stage_id"] for s in data["stages"]}
    assert {"event_actor:evt-pay", "location_fact:loc-1", "decision:dec-1", "action:act-1", "outcome:out-1"} <= ids
    assert "location_fact:loc-x" not in ids
    [place] = [s for s in data["stages"] if s["stage_id"] == "location_fact:loc-1"]
    assert place["country_code"] == "US" and place["place_name"]
    assert data["completeness"]["complete"] is True

    with pytest.raises(NotFoundError):
        await routes.get_recommendation_lineage("rec-1", _request("t2"))
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_a_later_observation_of_the_same_place_keeps_the_earlier_events_location():
    from graph.geo.location_facts import LocationFactRepository
    from graph.geo.location_producers import _fact
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    facts = LocationFactRepository()

    def _observed(event_id):
        fact = _fact("t1", "agent-va", "agent_execution_region",
                     {"country": "US", "region": "VA", "city": "Ashburn"}, provider="agent_execution",
                     source_record_id=event_id, subject_type="agent")
        return fact.model_copy(update={"location_id": "loc-same"})

    await facts.record(_observed("evt-first"))
    await facts.record(_observed("evt-later"))  # same place: the row is re-recorded in place

    [row] = await facts.facts_for_observation("t1", "evt-first")
    assert row["source_observation_id"] == "evt-later"
    assert row["observation_ids"] == ["evt-first", "evt-later"]
    assert [r["location_id"] for r in await facts.facts_for_observation("t1", "evt-later")] == ["loc-same"]
    assert await facts.facts_for_observation("t2", "evt-first") == []

    # A superseded place was still where the event happened; a revoked one is gone.
    await facts.supersede("loc-same", superseded_by="loc-next", tenant_id="t1")
    assert len(await facts.facts_for_observation("t1", "evt-first")) == 1
    await facts.revoke("loc-same", actor_id="dsr", reason="erasure", tenant_id="t1")
    assert await facts.facts_for_observation("t1", "evt-first") == []
    reset_in_memory_stores()


def test_two_cited_events_at_one_place_give_one_geographic_stage_derived_from_both():
    second = {"evidence_id": "e4", "source_type": "event", "source_id": "evt-pay-2",
              "summary": "second payment request", "observed_at": "2026-12-16T04:30:00+00:00"}
    rec = _rec()
    rec["evidence"] = [*rec["evidence"], second]
    context = {"evt-pay": {"locations": [_stored_fact("loc-1")]},
               "evt-pay-2": {"locations": [_stored_fact("loc-1", event_id="evt-pay-2")]}}
    out = build_lineage(rec, [DECISION], [ACTION], [], [OUTCOME], context)
    ids = [s["stage_id"] for s in out["stages"]]
    assert len(ids) == len(set(ids))
    [place] = [s for s in out["stages"] if s["stage_id"] == "location_fact:loc-1"]
    assert place["derived_from"] == ["evidence_event:e1", "evidence_event:e4"]


def test_an_estimated_economic_finding_stays_inferred():
    """AI-efficiency candidates are estimates, not billed outcomes, and cannot satisfy observed evidence."""
    from intelligence.intelligence.lineage import evidence_layer_and_claim

    estimate = {"evidence_id": "e9", "source_type": "economic_state", "source_id": "ai_efficiency:overqualified_model",
                "summary": "estimated savings", "claim": "inferred"}
    legacy = {**estimate, "claim": None}  # stored before evidence carried its claim
    settled = {"evidence_id": "e2", "source_type": "economic_state", "source_id": "settle-1", "summary": "settled"}
    assert evidence_layer_and_claim(estimate) == ("economic_outcome", "inferred")
    assert evidence_layer_and_claim(legacy) == ("economic_outcome", "inferred")
    assert evidence_layer_and_claim(settled) == ("economic_outcome", "observed")
    # A stated claim can lower, never raise, its source type's.
    assert evidence_layer_and_claim({**estimate, "source_type": "ml_prediction", "claim": "observed"})[1] == "inferred"

    rec = _rec(evidence=[estimate])
    out = build_lineage(rec, [], [], [], [], {})
    assert "recommendation_without_observed_evidence" in _codes(out)


@pytest.mark.asyncio
async def test_the_record_limit_bounds_each_whole_collection_not_each_parent(monkeypatch):
    """Two decisions with 3 actions each and a limit of 4: 4 actions in all, not 6, and marked truncated."""
    reset_in_memory_stores()
    monkeypatch.setattr(routes, "LINEAGE_RECORD_LIMIT", 4)
    await routes._recommendations.insert("rec-1", _rec(evidence=[]))
    calls: list = []
    original = routes._dispatches.find_many

    async def _counted(filters, **kwargs):
        calls.append(filters)
        return await original(filters, **kwargs)

    monkeypatch.setattr(routes._dispatches, "find_many", _counted)
    for d in ("dec-a", "dec-b"):
        await routes._decisions.insert(d, {**DECISION, "decision_id": d, "tenant_id": "t1"})
        for i in range(3):
            await routes._actions.insert(f"{d}-act-{i}", {**ACTION, "action_id": f"{d}-act-{i}",
                                                          "decision_id": d, "tenant_id": "t1"})

    data = (await routes.get_recommendation_lineage("rec-1", _request()))["data"]
    actions = [s for s in data["stages"] if s["stage_id"].startswith("action:")]
    assert len(actions) == 4
    assert len(calls) == 4  # one dispatch read per kept action, never per action found
    assert data["completeness"]["truncated"]["actions"] is True
    assert data["completeness"]["complete"] is False
    reset_in_memory_stores()


def test_findings_sharing_one_source_reference_are_distinct_stages():
    """Two retry-waste findings (one per model) cite ai_efficiency:retry_waste: two stages, not one id twice."""
    evidence = [
        {"evidence_id": "ev-a", "source_type": "economic_state", "source_id": "ai_efficiency:retry_waste",
         "summary": "model A", "claim": "inferred"},
        {"evidence_id": "ev-b", "source_type": "economic_state", "source_id": "ai_efficiency:retry_waste",
         "summary": "model B", "claim": "inferred"},
        {"source_type": "policy", "source_id": "pol-1", "summary": "no evidence id"},
        {"source_type": "policy", "source_id": "pol-1", "summary": "no evidence id, again"},
    ]
    out = build_lineage(_rec(evidence=evidence), [], [], [], [])
    ids = [s["stage_id"] for s in out["stages"]]
    assert len(ids) == len(set(ids))
    found = [s for s in out["stages"] if s.get("source_id") == "ai_efficiency:retry_waste"]
    assert [s["stage_id"] for s in found] == ["evidence_economic_state:ev-a", "evidence_economic_state:ev-b"]
    [rec_stage] = [s for s in out["stages"] if s["layer"] == "recommendation"]
    assert set(rec_stage["derived_from"]) >= {"evidence_economic_state:ev-a", "evidence_economic_state:ev-b"}


def test_an_outcome_window_is_judged_against_when_the_action_actually_ran():
    """Created Dec 1, delivered Dec 5: an outcome measured Dec 2-3 predates execution."""
    action = {**ACTION, "status": "executed", "created_at": "2026-12-01T00:00:00+00:00"}
    decision = {**DECISION, "created_at": "2026-11-30T00:00:00+00:00"}
    dispatch = {"dispatch_id": "d-1", "action_id": "act-1", "status": "delivered",
                "created_at": "2026-12-01T00:00:00+00:00", "dispatched_at": "2026-12-05T00:00:00+00:00"}
    early = {**OUTCOME, "observed_window": {"start": "2026-12-02T00:00:00+00:00", "end": "2026-12-03T00:00:00+00:00"}}
    rec = _rec(computed_at="2026-11-29T00:00:00+00:00")
    out = build_lineage(rec, [decision], [action], [dispatch], [early])
    assert "outcome_window_before_action" in _codes(out)
    assert out["summary"]["consistent"] is False
    later = {**OUTCOME, "observed_window": {"start": "2026-12-05T00:00:00+00:00", "end": "2026-12-12T00:00:00+00:00"}}
    assert "outcome_window_before_action" not in _codes(build_lineage(rec, [decision], [action], [dispatch], [later]))


def test_a_partial_read_never_reports_a_missing_action_as_a_break():
    """The outcome's action was left out by the read budget: a warning, and the loop stays consistent."""
    queued = {**ACTION, "status": "queued"}
    out = build_lineage(_rec(), [DECISION], [], [], [OUTCOME], {}, {"actions": True})
    assert [(i["code"], i["severity"]) for i in out["integrity"]] == [("outcome_action_unresolved", "warning")]
    assert out["summary"]["consistent"] is True
    # Its run may sit in an unread dispatch.
    out = build_lineage(_rec(), [DECISION], [queued], [], [OUTCOME], {}, {"dispatches": True})
    assert ("outcome_action_run_unresolved", "warning") in [(i["code"], i["severity"]) for i in out["integrity"]]
    assert out["summary"]["consistent"] is True
    # A complete read still asserts both.
    assert "outcome_without_known_action" in _codes(build_lineage(_rec(), [DECISION], [], [], [OUTCOME]))
    assert "outcome_on_unexecuted_action" in _codes(build_lineage(_rec(), [DECISION], [queued], [], [OUTCOME]))
