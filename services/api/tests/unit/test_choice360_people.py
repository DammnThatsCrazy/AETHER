"""Choice 360: how far a decision shows the person it was for."""
from __future__ import annotations

import asyncio

import pytest

from dependencies.providers import get_cache
from governance.consent.authority import ConsentReceiptRepository
from governance.security.audit_ledger import audit_ledger
from identity.population.models import MembershipState, PopulationType, make_membership_record, make_population_record
from identity.population.registry import membership_repo, population_repo
from intelligence.agent_choice import people
from repositories.repos import AnalyticsRepository, DelegationRepository

from ..agent.test_behavior_attribution import BOT, fact
from .test_choice360_provider import (  # noqa: F401 - fixtures
    BASE, DECISION, _on, act_as, client, content, facts, frame, hide_people, slots, tracked,
)

RULES = "/v1/choice360/people"
ADMIN = ["read", "agent:manage", "consent:manage"]


def run(work):
    return asyncio.run(work)


def set_rules(client, ceiling="full", floor=5):
    act_as(client, permissions=ADMIN)
    answer = client.put(RULES, json={"ceiling": ceiling, "group_floor": floor})
    assert answer.status_code == 200, answer.text
    return answer.json()


def read(client, setting=None):
    return client.get(f"{BASE}/d-1", params={"agent": BOT, **({"people": setting} if setting else {})})


def group(name, members, *, kind=PopulationType.SEGMENT, tenant="t-1", row_tenant=None, entity_type="user", **extra):
    record = make_population_record(name, kind, tenant_id=tenant)
    run(population_repo.insert(record["id"], record))
    for member in members:
        row = make_membership_record(record["id"], member, entity_type=entity_type, tenant_id=row_tenant or tenant, **extra)
        run(membership_repo.insert(row["id"], row))
    return record["id"]


def crowd(count):
    """Sam and enough others to make ``count``."""
    return ["sam", *(f"other-{n}" for n in range(count - 1))]


def share(state="granted", purposes=("agent", "analytics"), tenant="t-1", when="2026-12-01"):
    for purpose in purposes:
        run(ConsentReceiptRepository().record(f"{purpose}-{state}-{when}", tenant, purpose, state, subject_id="sam",
                                              granted_at=when if state == "granted" else None,
                                              revoked_at=when if state == "revoked" else None))


def linked(facts, *, grantor="sam", cited="g-1", **grant):
    """The decision cites a grant."""
    facts.rows = [*facts.rows, fact("paid", "agent_transaction_settled", 5, run="run-1", decision_ref="d-1",
                                    principal_id="sam", delegation_id=cited, status="succeeded")]
    row = {"delegation_id": "g-1", "tenant_id": "t-1", "grantor_entity_id": grantor, "grantee_entity_id": BOT, "scope": {},
           "starts_at": "2026-12-01T00:00:00Z", "ends_at": None, "revoked_at": None, "asserted_by_entity_id": "sam", **grant}
    run(DelegationRepository().insert("g-1", row))


def did(kind, at, person="sam", tenant="t-1", **extra):
    run(AnalyticsRepository(get_cache()).record_event(f"{tenant}:{person}:{at}:{kind}", {
        "tenant_id": tenant, "user_id": person, "event_type": kind, "event_id": f"{person}:{at}", "occurred_at": at, **extra}))


@pytest.fixture
def full(client, facts):
    set_rules(client)
    share()
    linked(facts)
    did("order_opened", "2026-12-10T09:30:00.000000Z", properties={"note": "private words"})
    return client


# --- the admin's rule ---

def test_work_only_and_five_until_an_admin_says_otherwise(client, facts):
    assert client.get(RULES).json() == {"ceiling": "work_only", "group_floor": 5, "can_change": False}
    assert read(client).json()["people"] == "work_only"


def test_an_admin_changes_the_rule_and_the_change_is_logged(client):
    assert set_rules(client, "full", 6) == {"ceiling": "full", "group_floor": 6, "can_change": True}
    assert client.get(RULES).json()["group_floor"] == 6
    (row,) = [row for row in run(audit_ledger._repo.list_for_tenant("t-1")) if row["event_type"] == "choice360.people_rule_changed"]
    assert (row["actor_id"], row["metadata"]["ceiling"], row["metadata"]["group_floor"]) == ("p-1", "full", 6)
    act_as(client, tenant_id="t-2")
    assert client.get(RULES).json()["ceiling"] == "work_only"


@pytest.mark.parametrize("body", [{"ceiling": "full", "group_floor": 4}, {"ceiling": "everything", "group_floor": 5},
                                  {"ceiling": "full"}])
def test_the_floor_cannot_go_under_five(client, body):
    act_as(client, permissions=ADMIN)
    assert client.put(RULES, json=body).status_code == 422


def test_only_who_manages_consent_may_change_the_rule(client):
    assert client.put(RULES, json={"ceiling": "full", "group_floor": 5}).status_code == 403


def test_a_stored_rule_that_makes_no_sense_is_read_as_the_narrowest(client, facts):
    run(people.PeopleRuleRepository().insert("cpr:t-1", {"tenant_id": "t-1", "ceiling": "all", "group_floor": 1}))
    assert client.get(RULES).json() == {"ceiling": "groups", "group_floor": 5, "can_change": False}


def test_a_rule_that_cannot_be_read_shows_nothing(client, facts, monkeypatch):
    async def broken(self, *args, **kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(people.PeopleRuleRepository, "find_by_id", broken)
    assert read(client).status_code == 503


# --- which setting applies ---

def test_a_viewer_can_go_lower_and_never_higher(client, facts):
    assert read(client, "groups").json()["people"] == "groups"
    higher = read(client, "full")
    assert (higher.status_code, higher.json()["detail"]) == (403, {"code": "people_above_ceiling", "people_ceiling": "work_only"})
    set_rules(client, "groups")
    assert (read(client).json()["people"], read(client).json()["people_ceiling"]) == ("groups", "groups")
    assert read(client, "work_only").status_code == 403


def test_a_session_is_about_its_only_reader_so_there_is_nothing_to_choose(client):
    set_rules(client, "groups")
    body = client.get(f"{BASE}/{DECISION}").json()
    assert (body["people"], body["people_ceiling"]) == ("work_only", None)
    refused = client.get(f"{BASE}/{DECISION}", params={"people": "groups"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "people_not_supported")


# --- groups ---

def test_groups_name_the_group_and_not_the_person(client, facts):
    group("Operations", crowd(5))
    before = read(client).json()["decision"]["evidence_count"]["present"]
    body = read(client, "groups").json()
    assert body["group"] == {"state": "known", "name": "Operations"}
    assert body["decision"]["asked_by"][0] == {"kind": "person", "ref": None, "state": "withheld"}
    assert body["decision"]["evidence_count"]["present"] == before - 1
    assert "sam" not in read(client, "groups").text
    assert (read(client).json()["group"], read(client).json()["journey"]) == (None, None)


NONE = {"state": "none_large_enough", "name": None}


def test_a_decision_with_no_person_has_an_unknown_group(client, facts):
    facts.rows = tracked(person=None)
    body = read(client, "groups").json()
    assert (body["group"], body["decision"]["asked_by"][0]["state"]) == ({"state": "unknown", "name": None}, "unknown")


def test_a_group_of_four_reads_the_same_as_no_group(client, facts):
    nothing = read(client, "groups").json()["group"]
    group("Night desk", crowd(4))
    assert read(client, "groups").json()["group"] == nothing == NONE


def test_an_admins_higher_floor_hides_a_group_of_five(client, facts):
    group("Operations", crowd(5))
    set_rules(client, "full", 6)
    assert read(client, "groups").json()["group"] == NONE


def test_only_active_people_of_this_tenant_count(client, facts):
    ref = group("Operations", crowd(4))
    for number, row in enumerate([
            make_membership_record(ref, "bot-1", entity_type="agent", tenant_id="t-1"),
            make_membership_record(ref, "gone", tenant_id="t-1", membership_state=MembershipState.LEFT.value),
            make_membership_record(ref, "foreign", tenant_id="t-2")]):
        run(membership_repo.insert(row["id"], row))
    assert read(client, "groups").json()["group"] == NONE


def test_risk_and_anomaly_groups_are_never_named(client, facts):
    for kind in PopulationType:
        if kind not in (PopulationType.SEGMENT, PopulationType.COHORT):
            group(f"{kind.value} people", crowd(6), kind=kind)
    assert read(client, "groups").json()["group"] == NONE


def test_only_the_largest_group_is_named(client, facts):
    group("Night desk", crowd(6))
    group("Operations", crowd(8))
    assert read(client, "groups").json()["group"]["name"] == "Operations"


def test_another_tenants_group_is_never_named(client, facts):
    group("Theirs", crowd(9), tenant="t-2", row_tenant="t-1")
    assert read(client, "groups").json()["group"] == NONE


# --- full ---

def test_full_shows_kinds_and_times_of_what_the_person_did(full):
    body = read(full, "full").json()
    assert body["journey"] == {"state": "shown", "truncated": False,
                               "events": [{"kind": "order_opened", "at": "2026-12-10T09:30:00.000000Z"}]}
    assert body["decision"]["asked_by"][0]["ref"] == "sam"
    assert "private words" not in read(full, "full").text


def test_full_stays_within_a_day_of_the_decision_and_this_person(full):
    for at in ("2026-12-09T09:59:00.000000Z", "2026-12-11T10:09:00.000000Z"):
        did("too_far", at)
    did("someone_else", "2026-12-10T09:31:00.000000Z", person="pat")
    did("elsewhere", "2026-12-10T09:31:00.000000Z", tenant="t-2")
    assert [event["kind"] for event in read(full, "full").json()["journey"]["events"]] == ["order_opened"]


def test_a_long_journey_is_cut_and_says_so(full):
    for second in range(55):
        did("click", f"2026-12-10T09:40:{second:02d}.000000Z")
    journey = read(full, "full").json()["journey"]
    assert (len(journey["events"]), journey["truncated"]) == (50, True)
    assert journey["events"] == sorted(journey["events"], key=lambda event: event["at"])


NOT_SHARED = {"state": "not_shared", "events": [], "truncated": False}


@pytest.mark.parametrize("missing", ["agent", "analytics"])
def test_full_needs_both_consents(client, facts, missing):
    set_rules(client)
    linked(facts)
    share(purposes=[purpose for purpose in ("agent", "analytics") if purpose != missing])
    did("order_opened", "2026-12-10T09:30:00.000000Z")
    assert read(client, "full").json()["journey"] == NOT_SHARED


def test_withdrawing_consent_ends_it_without_saying_why(full):
    share("revoked", purposes=["analytics"], when="2026-12-20")
    assert read(full, "full").json()["journey"] == NOT_SHARED


@pytest.mark.parametrize("grant", [
    {"grantor": "pat"}, {"cited": "g-other"}, {"asserted_by_entity_id": "pat"},
    {"asserted_by_entity_id": None}, {"asserted_by_entity_id": ""},      # an API key made it, or who made it was erased
    {"starts_at": "2026-12-11T00:00:00Z"},
    {"revoked_at": "2026-12-10T10:01:00Z"}])
def test_an_agent_naming_a_person_is_not_enough(client, facts, grant):
    set_rules(client)
    share()
    linked(facts, **grant)
    did("order_opened", "2026-12-10T09:30:00.000000Z")
    assert read(client, "full").json()["journey"] == {**NOT_SHARED, "state": "not_linked"}


def test_a_person_whose_sign_in_is_proven_to_be_them_gave_it_themselves(client, facts):
    from actions.agent_lineage.repository import PrincipalBindingRepository

    set_rules(client)
    share()
    linked(facts, asserted_by_entity_id="sam-login")
    did("order_opened", "2026-12-10T09:30:00.000000Z")
    assert read(client, "full").json()["journey"]["state"] == "not_linked"
    run(PrincipalBindingRepository().insert("b-1", {
        "tenant_id": "t-1", "namespace": "aether_user", "kind": "claim", "claim_ref": "sam-login", "principal_entity_id": "sam",
        "evidence_class": "DETERMINISTIC_BINDING"}))
    assert read(client, "full").json()["journey"]["state"] == "shown"


def test_every_use_of_full_is_logged_first(full, monkeypatch):
    read(full, "full")
    rows = [row for row in run(audit_ledger._repo.list_for_tenant("t-1")) if row["event_type"] == "choice360.people_full_read"]
    assert [(row["actor_id"], row["resource_id"]) for row in rows] == [("p-1", "d-1")]

    async def broken(**kwargs):
        raise RuntimeError("log down")

    def unread(*args, **kwargs):
        raise AssertionError("read before it was logged")

    monkeypatch.setattr(audit_ledger, "record", broken)
    monkeypatch.setattr(AnalyticsRepository, "query_events", unread)
    refused = read(full, "full")
    assert (refused.status_code, "sam" in refused.text) == (503, False)


def test_who_may_not_see_the_person_gets_no_journey(full, monkeypatch):
    def unread(*args, **kwargs):
        raise AssertionError("journey read for someone who may not see the person")

    hide_people(monkeypatch)
    monkeypatch.setattr(AnalyticsRepository, "query_events", unread)
    body = read(full, "full").json()
    assert (body["journey"], body["decision"]["asked_by"][0]["state"]) == ({**NOT_SHARED, "state": "withheld"}, "withheld")


@pytest.mark.parametrize("credential", ["tenant_api_key", "connected_agent"])
def test_full_is_for_signed_in_people(full, credential):
    act_as(full, credential_class=credential)
    refused = read(full, "full")
    assert (refused.status_code, refused.json()["detail"]) == (403, {"code": "person_required"})


# --- the frame ---

def test_a_frame_follows_the_ceiling_down_and_never_carries_a_journey(full):
    assert content(slots(frame(full))["request"])["askedBy"][0]["ref"] == "sam"
    assert "order_opened" not in frame(full).text
    set_rules(full, "groups")
    assert content(slots(frame(full))["request"])["askedBy"][0] == {"kind": "person", "ref": None, "state": "withheld"}


def test_a_frame_shows_nothing_when_the_rule_cannot_be_read(client, facts, monkeypatch):
    async def broken(self, *args, **kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(people.PeopleRuleRepository, "find_by_id", broken)
    assert {slot["state"] for slot in slots(frame(client)).values()} == {"degraded"}


def test_a_long_journey_keeps_what_was_nearest_to_the_decision(full):
    did("just_before", "2026-12-10T10:00:30.000000Z")
    for minute in range(55):
        did("much_later", f"2026-12-10T20:{minute:02d}.000000Z".replace("20:", "20:00:"))
    journey = read(full, "full").json()["journey"]
    assert (len(journey["events"]), journey["truncated"]) == (50, True)
    assert [event["kind"] for event in journey["events"]][:2] == ["order_opened", "just_before"]


def test_a_rule_change_that_was_not_saved_is_logged_as_failed(client, facts, monkeypatch):
    async def broken(*args, **kwargs):
        raise OSError("no store")

    act_as(client, permissions=ADMIN)
    monkeypatch.setattr(people, "save_people_rules", broken)
    answer = client.put(RULES, json={"ceiling": "full", "group_floor": 5})
    assert (answer.status_code, answer.json()["detail"]["code"]) == (503, "people_rule_not_saved")
    from governance.security.repositories import SecurityAuditEventRepository
    rows = run(SecurityAuditEventRepository().find_many(filters={"tenant_id": "t-1", "event_type": "choice360.people_rule_changed"}, limit=10))
    assert sorted(row["outcome"] for row in rows) == ["allowed", "failed"]


def test_an_agents_decision_needs_the_right_to_read_people(client, facts, monkeypatch):
    from actions.agent import deployment_routes

    client.app.include_router(deployment_routes.lineage_router)
    act_as(client, permissions=["read", "agent:manage"])
    path = next(route.path for route in deployment_routes.lineage_router.routes if route.path.endswith("/decisions/{decision_id}"))
    path = path.replace("{agent_ref}", BOT).replace("{decision_id}", "d-1")
    assert client.get(path).status_code == 200 and "sam" in client.get(path).text
    hide_people(monkeypatch)
    answer = client.get(path)
    assert answer.status_code == 403 and "sam" not in answer.text
