"""The agent city: made-up companies with a written answer for each storyline."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest

from governance.demo_seed.agent_city import (
    COMPANIES, END, STORIES, WEEK_ONE, WEEK_TWO, city_events, city_grants,
)
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

REGISTRY = json.loads((Path(__file__).resolve().parents[4] / "packages/shared/contracts/event-registry.json").read_text())
KEYS = [company.key for company in COMPANIES]
CITY = {key: city_events(key) for key in KEYS}
ALL = [event for events in CITY.values() for event in events]


def of(key, kind=None, **props):
    return [e for e in CITY[key] if (kind is None or e["type"] == kind)
            and all(e["properties"].get(name) == value for name, value in props.items())]


def at(event):
    return datetime.fromisoformat(event["timestamp"])


def test_five_companies_sixty_agents_and_two_thousand_tasks():
    assert len(KEYS) == len({c.tenant_id for c in COMPANIES}) == 5
    assert len({e["properties"]["agentId"] for e in ALL}) == 60
    for key in KEYS:
        assert len({e["properties"]["agentId"] for e in CITY[key]}) == 12
        assert len({e["properties"]["taskId"] for e in of(key, "agent_task_started")}) == 400


def test_every_visit_is_identical():
    assert all(city_events(key) == CITY[key] for key in KEYS)
    assert len({e["messageId"] for e in ALL}) == len(ALL)


def test_event_ids_are_uuids_as_the_fact_table_stores_them():
    assert all(str(UUID(e["messageId"])) == e["messageId"] for e in ALL)


def test_the_second_week_starts_no_task_and_only_reopens_work():
    assert all(WEEK_ONE <= at(e) < WEEK_TWO for e in ALL if e["type"] == "agent_task_started")
    assert all(WEEK_ONE <= at(e) < END for e in ALL)
    assert {(e["type"], e["properties"]["outcome"]) for e in ALL if at(e) >= WEEK_TWO} == {
        ("agent_outcome_recorded", "reopened")}


def test_every_event_is_registered_labeled_and_in_its_own_tenant():
    active = {e["type"] for e in REGISTRY["events"] if e["status"] == "active"}
    for company in COMPANIES:
        for event in CITY[company.key]:
            assert event["type"] in active and event["type"] in AgentExecutionProjector.handles
            assert event["tenantId"] == company.tenant_id
            assert event["properties"]["dataOrigin"] == "synthetic_city"


@pytest.mark.parametrize("key", KEYS)
def test_events_are_in_order_and_no_agent_exceeds_what_one_read_returns(key):
    assert CITY[key] == sorted(CITY[key], key=lambda e: (e["timestamp"], e["messageId"]))
    assert max(Counter(e["properties"]["agentId"] for e in CITY[key]).values()) < 1000


def test_the_provider_update_reaches_forty_agents():
    exposed = {e["properties"]["agentId"] for e in ALL if e["properties"].get("providerVersion") == "2"}
    assert len(exposed) == 40
    first = [e for e in ALL if e["properties"].get("decisionId", "").startswith("d-relay-")]
    by_agent = {}
    for event in first:
        by_agent.setdefault(event["properties"]["agentId"], set()).add(event["type"])
    switched = {a for a, kinds in by_agent.items() if "agent_tool_switched" in kinds}
    stalled = {a for a, kinds in by_agent.items() if not kinds & {"agent_task_completed", "agent_task_failed"}}
    assert (len(by_agent), len(switched), len(stalled)) == (40, 15, 10) and not switched & stalled


def test_the_seller_is_on_every_list_and_its_own_record_does_not_say_so():
    lists = {e["properties"]["decisionId"] for e in of("meridian", "agent_candidate_considered", candidateId="copperline")}
    picks = of("meridian", "agent_action_selected", candidateId="brightforge")
    assert len(lists) == 12 and {e["properties"]["decisionId"] for e in picks} == lists
    assert not of("meridian", "agent_action_selected", candidateId="copperline")
    seller = json.dumps(CITY["copperline"])
    assert "meridian" not in seller and "brightforge" not in seller


def test_three_agents_keep_the_old_price_after_the_correction():
    uses = of("lumen", "agent_price_evaluated", candidateId="paperline")
    corrected = min(at(e) for e in uses if e["properties"]["sourceRef"] == "price:paperline:2")
    late = [e for e in uses if at(e) >= corrected]
    assert Counter(e["properties"]["sourceRef"] for e in late) == {"price:paperline:1": 3, "price:paperline:2": 5}


def test_each_story_names_a_real_company_and_a_recorded_decision_or_waits_for_its_lens():
    assert [s.key for s in STORIES if s.lens is not None] == ["payment", "update", "default", "liar", "unseen", "held", "overreach"]
    assert len(STORIES) == 8 and all(s.question.endswith("?") and s.answer for s in STORIES)
    for story in STORIES:
        assert story.company in KEYS
        if story.lens == "ghost_market":
            assert story.option == "copperline"
        elif story.lens == "agent_weather":
            kind, name, version = story.change
            assert kind == "provider" and of(story.company, "agent_tool_invocation_observed", toolName=name, providerVersion=version)
        elif story.lens:
            assert of(story.company, "agent_decision_started", agentId=story.agent_ref,
                      decisionId=story.decision_id, runId=story.run_id)


def test_a_grant_ends_in_the_middle_of_the_overreach():
    (grant,) = [g for g in city_grants("fathom") if g["revoked_at"]]
    paid = of("fathom", "agent_transaction_settled", agentId=grant["grantee_entity_id"])
    revoked = datetime.fromisoformat(grant["revoked_at"])
    assert [at(e) < revoked for e in paid] == [True, True, False, False]


def test_two_agents_do_the_same_accepted_work_and_one_has_to_do_it_again():
    asked = {e["properties"]["taskId"]: e["properties"]["agentId"] for e in of("copperline", "agent_task_started", taskType="refund-request")}
    accepted = {e["properties"]["taskId"] for e in of("copperline", "agent_outcome_recorded", outcome="accepted")}
    again = {e["properties"]["taskId"] for e in of("copperline", "agent_outcome_recorded", outcome="reopened")}
    assert Counter(asked.values()) == {"copperline-support": 24, "copperline-returns": 24} and set(asked) <= accepted
    assert Counter(asked[task] for task in again & set(asked)) == {"copperline-support": 2, "copperline-returns": 13}
