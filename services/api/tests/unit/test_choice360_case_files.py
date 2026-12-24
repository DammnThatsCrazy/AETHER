"""Sealed case files: one decision kept as it was, and shown to one named outside person."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from governance.consent import erasure_planes as planes
from governance.consent.erasure_fence import record_erasure_markers
from governance.security.audit_ledger import audit_ledger
from governance.security.repositories import SecurityAuditEventRepository
from intelligence.agent_choice import case_file_routes, case_files
from repositories.repos import AdminRepository, UserRepository
from shared.auth.auth import Role

from ..agent.test_behavior_attribution import BOT, fact
from .test_choice360_people import set_rules
from .test_choice360_provider import (  # noqa: F401 - fixtures
    DECISION, _on, act_as, client, facts, hide_people, tracked,
)

FILES = "/v1/choice360/case-files"
SHARED = "/v1/choice360/shared"
SEALER = ["read", "write", "agent:manage"]
RITA = "rita@outside.example"
FILE = case_files.CaseFileRepository
RELEASE = case_files.CaseFileReleaseRepository


def run(work):
    return asyncio.run(work)


@pytest.fixture
def app(client, facts):
    client.app.include_router(case_file_routes.router)
    act_as(client, permissions=SEALER)
    run(AdminRepository().insert("t-1", {"tenant_id": "t-1", "name": "Harborlight"}))
    return client


def seal(app, **changes):
    act_as(app, tenant_id="t-1", user_id="p-1", role=Role.EDITOR, permissions=SEALER)
    return app.post(FILES, json={"agent": BOT, "decision": "d-1", **changes})


def sealed(app):
    answer = seal(app)
    assert answer.status_code == 201, answer.text
    return answer.json()["file_ref"]


def owner(app, permissions=("read", "write", "agent:manage", "admin")):
    act_as(app, tenant_id="t-1", user_id="boss", role=Role.EDITOR, permissions=list(permissions), credential_class="legacy")


def outsider(app, user_id="u-rita", email=RITA, tenant="t-2", **changes):
    run(UserRepository().insert(user_id, {"user_id": user_id, "tenant_id": tenant, "email": email, "status": "active",
                                          "email_verified": True, "membership_status": "active", **changes}))
    act_as(app, tenant_id=tenant, user_id=user_id, role=Role.VIEWER, permissions=["read"], credential_class="legacy")


def release(app, ref, **changes):
    owner(app)
    return app.post(f"{FILES}/{ref}/releases", json={"email": RITA, **changes})


def released(app, **changes):
    ref = sealed(app)
    answer = release(app, ref, **changes)
    assert answer.status_code == 201, answer.text
    return ref, answer.json()["release_ref"]


def code(response):
    return response.status_code, response.json()["detail"]["code"]


def events(kind, tenant="t-1"):
    return run(SecurityAuditEventRepository().find_many(filters={"tenant_id": tenant, "event_type": kind}, limit=100))


def erase(*refs, tenant="t-1"):
    subject = planes.ErasureSubject(tenant, refs[0], entity_ids=frozenset(refs[1:]))
    return run(planes.erase_agent_case_file_plane(subject))["agent_case_files"]


def broken_log(monkeypatch):
    async def record(**kwargs):
        raise OSError("no ledger")

    monkeypatch.setattr(audit_ledger, "record", record)


# ── Sealing ──────────────────────────────────────────────────────────────────

def test_a_file_holds_the_decision_as_it_was(app, facts):
    ref = sealed(app)
    facts.rows = [*facts.rows, fact("late", "refund_issued", 9, run="run-1", decision_ref="d-1")]
    file = app.get(f"{FILES}/{ref}").json()
    decision = file["content"]["decision"]
    assert (file["seal"], decision["state"], decision["decision_ref"]) == ("intact", "available", "d-1")
    assert decision["path"] and decision["facts"]["selected"]["evidence"] and "gaps" in decision
    assert decision["result"]["later"] == []
    assert file["content"]["scope"] == {
        "agent": BOT, "run": None, "all_facts_read": True, "person": "withheld", "read_with": ["agent:manage"]}
    assert file["content"]["schema"] == "aether.case-file.v1"
    assert [item["file_ref"] for item in app.get(FILES).json()["files"]] == [ref]


def test_the_sealed_content_never_holds_the_person(app):
    ref = sealed(app)
    row = run(FILE().find_by_id(ref))
    assert "sam" not in row["content"] and len(json.loads(row["content"])["person_commitment"]) == 64
    assert app.get(f"{FILES}/{ref}").json()["person"] == {"state": "known", "ref": "sam"}


def test_the_person_follows_the_ceiling_and_the_readers_role(app, monkeypatch):
    ref = sealed(app)
    set_rules(app, "groups")
    owner(app)
    assert app.get(f"{FILES}/{ref}").json()["person"] == {"state": "withheld", "ref": None}
    set_rules(app, "work_only")
    owner(app)
    hide_people(monkeypatch)
    assert app.get(f"{FILES}/{ref}").json()["person"] == {"state": "withheld", "ref": None}


def test_a_decision_with_no_person_says_so(app, facts):
    facts.rows = tracked(person=None)
    file = app.get(f"{FILES}/{sealed(app)}").json()
    assert file["person"] == {"state": "not_recorded", "ref": None} and file["content"]["scope"]["person"] == "not_recorded"


@pytest.mark.parametrize("change", ["content", "digest", "both", "person"])
def test_a_changed_file_is_caught(app, change):
    ref = sealed(app)
    row = run(FILE().find_by_id(ref))
    content = row["content"].replace('"candidate_ref":"a"', "").replace('"a"', '"b"')
    assert content != row["content"]
    changes = {"content": {"content": content}, "digest": {"digest": "0" * 64},
               "both": {"content": content, "digest": case_files.digest_of(content)}, "person": {"person_ref": "eve"}}[change]
    run(FILE().update(ref, changes))
    file = app.get(f"{FILES}/{ref}").json()
    assert file["seal"] == "changed"
    if change == "person":
        assert file["person"] == {"state": "withheld", "ref": None}


def test_a_seal_that_cannot_be_checked_is_never_called_intact(app, monkeypatch):
    ref = sealed(app)

    async def lost(self, record_id):
        raise OSError("no ledger")

    with monkeypatch.context() as patch:
        patch.setattr(SecurityAuditEventRepository, "find_by_id", lost)
        assert app.get(f"{FILES}/{ref}").json()["seal"] == "unchecked"
    row = run(FILE().find_by_id(ref))
    run(SecurityAuditEventRepository().delete(row["audit_event_id"]))
    assert app.get(f"{FILES}/{ref}").json()["seal"] == "unchecked"


def test_what_cannot_be_sealed(app, facts):
    assert code(seal(app, decision="nope")) == (404, "not_found")
    assert code(seal(app, decision=DECISION)) == (404, "not_found")           # a session's decision has no agent here
    facts.rows = [*tracked("run-1"), *tracked("run-2")]
    assert code(seal(app)) == (409, "decision_not_settled")
    assert seal(app, run="run-2").status_code == 201
    facts.rows, facts.truncated = [], True
    assert code(seal(app, decision="gone")) == (409, "decision_not_settled")


@pytest.mark.parametrize("permissions", [["read", "write"], ["read", "agent:manage"]])
def test_sealing_needs_both_permissions(app, permissions):
    act_as(app, permissions=permissions)
    assert app.post(FILES, json={"agent": BOT, "decision": "d-1"}).status_code == 403


def test_only_a_signed_in_person_seals_or_releases(app):
    ref = sealed(app)
    owner(app)
    act_as(app, user_id=None)
    assert code(app.post(FILES, json={"agent": BOT, "decision": "d-1"})) == (403, "person_required")
    assert code(app.post(f"{FILES}/{ref}/releases", json={"email": RITA})) == (403, "person_required")
    assert code(app.delete(f"{FILES}/{ref}")) == (403, "person_required")


def test_another_workspace_sees_none_of_it(app):
    ref = sealed(app)
    act_as(app, tenant_id="t-2", permissions=["read", "write", "agent:manage", "admin"])
    assert app.get(FILES).json()["files"] == []
    assert code(app.get(f"{FILES}/{ref}")) == (404, "not_found")
    assert code(app.delete(f"{FILES}/{ref}")) == (404, "not_found")
    assert code(app.post(f"{FILES}/{ref}/releases", json={"email": RITA})) == (404, "not_found")


def test_sealing_that_cannot_be_logged_keeps_nothing(app, monkeypatch):
    broken_log(monkeypatch)
    assert code(seal(app)) == (503, "case_file_log_unavailable")
    assert run(FILE().find_many()) == []


def test_every_opening_is_logged_or_shows_nothing(app, monkeypatch):
    ref = sealed(app)
    assert app.get(f"{FILES}/{ref}").status_code == 200
    assert [e["resource_id"] for e in events("choice360.case_file_read")] == [ref]
    broken_log(monkeypatch)
    assert code(app.get(f"{FILES}/{ref}")) == (503, "case_file_log_unavailable")


def test_a_workspace_keeps_a_limited_number_of_files(app, monkeypatch):
    monkeypatch.setattr(case_files, "MAX_FILES", 1)
    sealed(app)
    assert code(seal(app)) == (409, "too_many_case_files")


# ── Releasing ────────────────────────────────────────────────────────────────

def test_the_named_person_opens_it_from_another_workspace(app):
    ref, shared = released(app)
    outsider(app)
    answer = app.get(f"{SHARED}/{shared}")
    assert answer.status_code == 200, answer.text
    file = answer.json()
    assert set(file) == {"content", "sealed_at", "digest", "seal", "person", "expires_at", "shared_by", "trust"}
    assert (file["seal"], file["shared_by"], file["person"]) == ("intact", "Harborlight", {"state": "withheld", "ref": None})
    assert "sam" not in answer.text and "boss" not in answer.text and RITA not in answer.text
    logged = events("choice360.case_file_opened")
    assert [(e["resource_id"], e["metadata"]["file_ref"]) for e in logged] == [(shared, ref)]
    assert "u-rita" not in json.dumps(logged)
    owner(app)
    shown, = app.get(f"{FILES}/{ref}").json()["releases"]
    assert (shown["email"], shown["state"], shown["openings"]) == (RITA, "open", 1) and shown["last_opened_at"]


def test_the_address_is_compared_without_case(app):
    _, shared = released(app, email="Rita@Outside.Example")
    outsider(app, email="rita@outside.example")
    assert app.get(f"{SHARED}/{shared}").status_code == 200


@pytest.mark.parametrize("who", [
    {"email": "eve@outside.example"}, {"email_verified": False}, {"status": "suspended"}, {"membership_status": "removed"}])
def test_anybody_else_is_told_nothing(app, who):
    _, shared = released(app)
    outsider(app, **who)
    refused = app.get(f"{SHARED}/{shared}")
    assert code(refused) == (404, "not_found") and refused.json() == app.get(f"{SHARED}/{'0' * 32}").json()
    assert events("choice360.case_file_opened") == []


def test_a_key_or_an_agent_cannot_open_it(app):
    _, shared = released(app)
    outsider(app)
    act_as(app, credential_class="connected_agent")
    assert code(app.get(f"{SHARED}/{shared}")) == (403, "person_required")


def test_a_user_record_of_another_workspace_does_not_count(app):
    _, shared = released(app)
    outsider(app)
    act_as(app, tenant_id="t-3")
    assert code(app.get(f"{SHARED}/{shared}")) == (404, "not_found")


def test_a_release_ends(app):
    ref, shared = released(app)
    owner(app)
    assert app.delete(f"{FILES}/{ref}/releases/{shared}").status_code == 200
    assert app.get(f"{FILES}/{ref}").json()["releases"][0]["state"] == "withdrawn"
    outsider(app)
    assert code(app.get(f"{SHARED}/{shared}")) == (404, "not_found")


def test_a_release_runs_out(app):
    ref, shared = released(app, days=1)
    row = run(RELEASE().find_by_id(shared))
    left = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00")) - datetime.now(timezone.utc)
    assert timedelta(hours=23) < left <= timedelta(days=1)
    run(RELEASE().update(shared, {"expires_at": "2026-01-01T00:00:00.000000Z"}))
    outsider(app)
    assert code(app.get(f"{SHARED}/{shared}")) == (404, "not_found")
    owner(app)
    assert app.get(f"{FILES}/{ref}").json()["releases"][0]["state"] == "expired"


@pytest.mark.parametrize("body", [{"days": 0}, {"days": 91}, {"email": "nobody"}, {"email": f"{'a' * 250}@b.example"}, {"extra": 1}])
def test_what_a_release_cannot_be(app, body):
    assert release(app, sealed(app), **body).status_code == 422


def test_only_an_admin_releases_withdraws_and_deletes(app):
    ref, shared = released(app)
    owner(app, SEALER)
    assert app.post(f"{FILES}/{ref}/releases", json={"email": RITA}).status_code == 403
    assert app.delete(f"{FILES}/{ref}/releases/{shared}").status_code == 403
    assert app.delete(f"{FILES}/{ref}").status_code == 403
    file = app.get(f"{FILES}/{ref}").json()
    assert file["releases"] is None and file["can_release"] is False


def test_the_person_is_shown_only_if_asked_for_and_still_allowed(app):
    _, shared = released(app, show_person=True)
    outsider(app)
    assert app.get(f"{SHARED}/{shared}").json()["person"] == {"state": "known", "ref": "sam"}
    set_rules_as_owner(app, "groups")
    outsider(app)
    assert app.get(f"{SHARED}/{shared}").json()["person"] == {"state": "withheld", "ref": None}


def set_rules_as_owner(app, ceiling):
    act_as(app, tenant_id="t-1", user_id="boss", role=Role.EDITOR)
    set_rules(app, ceiling)


def test_the_person_cannot_be_released_above_the_ceiling(app):
    ref = sealed(app)
    set_rules_as_owner(app, "groups")
    assert code(release(app, ref, show_person=True)) == (403, "people_above_ceiling")
    assert release(app, ref).status_code == 201


@pytest.mark.parametrize("change, refusal", [
    ({"digest": "0" * 64}, (409, "seal_broken")), ({"audit_event_id": "gone"}, (409, "seal_broken")), (None, (503, "seal_unchecked"))])
def test_an_outside_person_never_sees_a_file_whose_seal_does_not_check(app, change, refusal):
    ref, shared = released(app)
    if change is None:
        run(SecurityAuditEventRepository().delete(run(FILE().find_by_id(ref))["audit_event_id"]))
    else:
        run(FILE().update(ref, change))
    outsider(app)
    assert code(app.get(f"{SHARED}/{shared}")) == refusal


def test_a_file_whose_seal_is_broken_cannot_be_released(app):
    ref = sealed(app)
    run(FILE().update(ref, {"digest": "0" * 64}))
    assert code(release(app, ref)) == (409, "seal_broken")


def test_an_opening_that_cannot_be_logged_shows_nothing(app, monkeypatch):
    _, shared = released(app)
    outsider(app)
    broken_log(monkeypatch)
    assert code(app.get(f"{SHARED}/{shared}")) == (503, "case_file_log_unavailable")


def test_a_file_has_a_limited_number_of_open_releases(app, monkeypatch):
    monkeypatch.setattr(case_files, "MAX_OPEN_RELEASES", 1)
    ref, shared = released(app)
    assert code(release(app, ref, email="second@outside.example")) == (409, "too_many_releases")
    app.delete(f"{FILES}/{ref}/releases/{shared}")
    assert release(app, ref, email="second@outside.example").status_code == 201


def test_deleting_a_file_ends_its_releases(app):
    ref, shared = released(app)
    owner(app)
    assert app.delete(f"{FILES}/{ref}").status_code == 200
    assert code(app.get(f"{FILES}/{ref}")) == (404, "not_found")
    assert run(RELEASE().find_many()) == []
    outsider(app)
    assert code(app.get(f"{SHARED}/{shared}")) == (404, "not_found")
    assert [e["resource_id"] for e in events("choice360.case_file_deleted")] == [ref]


@pytest.mark.parametrize("gone", ["deleted", "inactive"])
def test_a_workspace_that_is_gone_shows_nothing_more(app, gone):
    _, shared = released(app)
    run(AdminRepository().delete("t-1") if gone == "deleted" else AdminRepository().update("t-1", {"status": gone}))
    outsider(app)
    assert code(app.get(f"{SHARED}/{shared}")) == (404, "not_found")


def hold(monkeypatch, *subjects):
    from shared.storage.lifecycle import StorageLifecycle

    async def active_hold(self, tenant_id, resource_type, subject_ref=None):
        held = resource_type == case_files.TABLE and (subject_ref is None or subject_ref in subjects)
        return {"hold_id": "h-1", "reason": "case"} if held else None

    monkeypatch.setattr(StorageLifecycle, "active_hold", active_hold)


def test_a_file_on_legal_hold_is_not_deleted(app, monkeypatch):
    ref = sealed(app)
    hold(monkeypatch, "sam")
    owner(app)
    assert code(app.delete(f"{FILES}/{ref}")) == (409, "legal_hold")
    assert app.get(f"{FILES}/{ref}").status_code == 200


# ── Erasure ──────────────────────────────────────────────────────────────────

def test_erasing_the_person_marks_the_file_and_ends_its_releases(app):
    ref, shared = released(app, show_person=True)
    receipt = erase("sam-login", "sam")
    assert (receipt.records_impacted, receipt.status) == (1, "completed")
    assert '"sam"' not in json.dumps(run(FILE().find_by_id(ref)))
    owner(app)
    file = app.get(f"{FILES}/{ref}").json()
    assert (file["seal"], file["person"]) == ("intact", {"state": "erased", "ref": None})
    assert file["releases"][0]["state"] == "withdrawn"
    outsider(app)
    assert code(app.get(f"{SHARED}/{shared}")) == (404, "not_found")
    assert erase("sam-login", "sam").records_impacted == 0


def test_an_erased_file_can_be_released_again_without_the_person(app):
    ref, _ = released(app)
    erase("sam")
    assert code(release(app, ref, show_person=True)) == (409, "person_erased")
    shared = release(app, ref).json()["release_ref"]
    outsider(app)
    assert app.get(f"{SHARED}/{shared}").json()["person"] == {"state": "erased", "ref": None}


def test_erasing_the_outside_person_removes_their_release(app):
    ref, shared = released(app)
    assert erase("RITA@outside.example").records_impacted == 1
    assert run(RELEASE().find_by_id(shared)) is None
    owner(app)
    assert app.get(f"{FILES}/{ref}").json()["person"] == {"state": "known", "ref": "sam"}


def test_erasure_leaves_everything_else_alone(app):
    ref, _ = released(app)
    assert erase("eve").records_impacted == 0
    assert erase("sam", tenant="t-2").records_impacted == 0
    assert run(FILE().find_by_id(ref))["person_ref"] == "sam"


def test_a_legal_hold_skips_the_erasure(app, monkeypatch):
    ref = sealed(app)
    hold(monkeypatch, "sam")
    assert erase("sam").status == "skipped_legal_hold"
    assert run(FILE().find_by_id(ref))["person_ref"] == "sam"


def after(minutes=0):
    """A moment after the decision (2026-12-10 10:01) but before the file is sealed."""
    return datetime(2026, 12, 10, 11, minutes, tzinfo=timezone.utc)


def seal_while(app, monkeypatch, erasure):
    """Seal a file whose row is stored only after ``erasure`` has run."""
    real = case_files.CaseFileRepository.insert

    async def insert(self, record_id, data):
        await erasure()
        return await real(self, record_id, data)

    with monkeypatch.context() as patch:
        patch.setattr(case_files.CaseFileRepository, "insert", insert)
        return sealed(app)


def test_an_erasure_that_ran_before_the_file_was_stored_still_counts(app, monkeypatch):
    async def erasure():
        await record_erasure_markers("t-1", user_id="sam", anonymous_id=None, submitted_at=after())
        await planes.erase_agent_case_file_plane(planes.ErasureSubject("t-1", "sam"))

    ref = seal_while(app, monkeypatch, erasure)
    assert run(FILE().find_by_id(ref))["person_ref"] is None
    assert app.get(f"{FILES}/{ref}").json()["person"] == {"state": "erased", "ref": None}


def test_so_does_one_asked_for_under_another_id_of_the_person(app, monkeypatch):
    async def erasure():
        await record_erasure_markers("t-1", user_id="sam-login", anonymous_id=None, submitted_at=after())
        await planes.erase_agent_case_file_plane(planes.ErasureSubject("t-1", "sam-login", entity_ids=frozenset({"sam"})))

    ref = seal_while(app, monkeypatch, erasure)
    assert run(FILE().find_by_id(ref))["person_ref"] is None


def test_an_erasure_from_before_the_decision_does_not_count(app):
    run(record_erasure_markers("t-1", user_id="sam", anonymous_id=None, submitted_at="2026-12-01T00:00:00Z"))
    assert run(FILE().find_by_id(sealed(app)))["person_ref"] == "sam"


# ── What the review found ────────────────────────────────────────────────────

@pytest.mark.parametrize("changes", [
    {"sealed_at": "2020-01-01T00:00:00.000Z"}, {"agent_ref": "someone"}, {"decision_ref": "d-9"},
    {"person_ref": None, "person_salt": None}])
def test_a_change_beside_the_sealed_text_is_caught(app, changes):
    ref = sealed(app)
    run(FILE().update(ref, changes))
    assert app.get(f"{FILES}/{ref}").json()["seal"] == "changed"


@pytest.mark.parametrize("name", ["sam", "Sam", "plan-for-sam"])
def test_a_decision_that_names_the_person_elsewhere_is_not_sealed(app, facts, name):
    facts.rows = [*facts.rows, fact("c", "agent_candidate_considered", 2, run="run-1", decision_ref="d-1", candidate_ref=name)]
    assert code(seal(app)) == (422, "person_in_content")
    assert run(FILE().find_many()) == [] and events(case_files.SEALED) == []


def test_part_of_a_word_or_a_time_does_not_name_the_person(app, facts):
    facts.rows = [*tracked(person="10"),
                  fact("c", "agent_candidate_considered", 2, run="run-1", decision_ref="d-1", candidate_ref="same100")]
    assert seal(app).status_code == 201


def test_older_files_can_be_reached(app, monkeypatch):
    monkeypatch.setattr(case_files, "MAX_LISTED", 2)
    refs = [sealed(app) for _ in range(3)]
    first = app.get(FILES).json()
    assert [item["file_ref"] for item in first["files"]] == refs[:0:-1] and first["more"] is True
    rest = app.get(FILES, params={"offset": 2}).json()
    assert [item["file_ref"] for item in rest["files"]] == refs[:1] and rest["more"] is False
    assert app.get(FILES, params={"offset": -1}).status_code == 422


def test_a_new_release_answers_even_if_its_openings_cannot_be_read(app, monkeypatch):
    ref = sealed(app)

    async def broken(release_row):
        raise OSError("no ledger")

    monkeypatch.setattr(case_files, "openings", broken)
    answer = release(app, ref)
    assert answer.status_code == 201
    assert (answer.json()["openings"], answer.json()["last_opened_at"]) == (0, None)


def test_a_refused_deletion_is_not_logged_as_one(app, monkeypatch):
    ref = sealed(app)
    hold(monkeypatch, "sam")
    owner(app)
    app.delete(f"{FILES}/{ref}")
    assert events("choice360.case_file_deleted") == []


def test_a_legal_hold_on_a_release_keeps_the_file(app, monkeypatch):
    from shared.storage.lifecycle import StorageLifecycle

    ref, shared = released(app)

    async def active_hold(self, tenant_id, resource_type, subject_ref=None):
        return {"hold_id": "h-1"} if resource_type == case_files.RELEASES and subject_ref in (None, RITA) else None

    monkeypatch.setattr(StorageLifecycle, "active_hold", active_hold)
    assert code(app.delete(f"{FILES}/{ref}")) == (409, "legal_hold")
    assert run(RELEASE().find_by_id(shared)) is not None


def test_a_forged_file_that_names_no_audit_entry_is_still_caught(app):
    ref = sealed(app)
    content = run(FILE().find_by_id(ref))["content"].replace('"a"', '"b"')
    run(FILE().update(ref, {"content": content, "digest": case_files.digest_of(content), "audit_event_id": "nowhere"}))
    assert app.get(f"{FILES}/{ref}").json()["seal"] == "changed"


def test_every_opening_is_counted(app, monkeypatch):
    ref, shared = released(app)
    monkeypatch.setattr(case_files, "_MAX_OPENINGS", 2, raising=False)
    outsider(app)
    for _ in range(4):
        assert app.get(f"{SHARED}/{shared}").status_code == 200
    owner(app)
    (one,) = app.get(f"{FILES}/{ref}").json()["releases"]
    assert one["openings"] == 4 and one["last_opened_at"] == max(event["created_at"] for event in events(case_files.OPENED))


def test_a_deletion_that_stops_leaves_no_release_without_its_file(app, monkeypatch):
    ref, shared = released(app)
    real = RELEASE.delete

    async def stuck(self, record_id):
        raise OSError("no store")

    monkeypatch.setattr(RELEASE, "delete", stuck)
    with pytest.raises(OSError):
        run(case_files.remove(run(FILE().find_by_id(ref))))
    assert run(FILE().find_by_id(ref))              # so that it can be deleted again
    monkeypatch.setattr(RELEASE, "delete", real)
    run(case_files.remove(run(FILE().find_by_id(ref))))
    assert run(FILE().find_by_id(ref)) is None and run(RELEASE().find_by_id(shared)) is None
