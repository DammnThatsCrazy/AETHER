"""The agent session API: inspect first, then import exactly what was inspected."""
from __future__ import annotations

import copy
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from actions.agent_sessions import routes
from intelligence.agent_choice import ghost_routes, held_routes, weather_routes
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores
from shared.auth.auth import Role, TenantContext

from .conftest import encode

MARKER = "zq-secret-7f3a"
BASE = "/v1/agent-sessions"
RECENT = datetime.now(timezone.utc) - timedelta(hours=1)


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def client():
    app = FastAPI()
    app.state.who = TenantContext("t-1", user_id="p-1", role=Role.EDITOR, permissions=["read", "write"])

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = app.state.who
        return await call_next(request)

    app.include_router(routes.router)
    app.include_router(ghost_routes.router)
    app.include_router(weather_routes.router)
    app.include_router(held_routes.router)
    return TestClient(app)


@pytest.fixture
def raw(make_record):
    return lambda *args, **options: encode(make_record(*args, **{"start": RECENT, **options}))


def act_as(client, **changes):
    who = copy.copy(client.app.state.who)
    for name, value in changes.items():
        setattr(who, name, value)
    client.app.state.who = who


def rows():
    return list(_IN_MEMORY_STORES.get("agent_session_records", {}).values())


def upload(client, body):
    digest = client.post(f"{BASE}/inspect", content=body).json()["digest"]
    return client.post(BASE, params={"confirmed_digest": digest}, content=body)


def test_inspecting_stores_nothing(client, raw):
    body = raw(["ls"])
    response = client.post(f"{BASE}/inspect", content=body)
    assert response.status_code == 200
    seen = response.json()
    assert seen["record"] == json.loads(body)
    assert seen["summary"]["tools"] == [{"name": "Bash", "count": 1}]
    assert seen["would"] == "imported"
    assert rows() == []


def test_an_inspected_file_can_be_imported_read_listed_and_deleted(client, raw):
    body = raw(["ls"])
    response = upload(client, body)
    assert (response.status_code, response.json()["result"]) == (200, "imported")
    ref = json.loads(body)["session_ref"]
    assert client.get(f"{BASE}/{ref}").json()["record"] == json.loads(body)
    listed = client.get(BASE).json()
    assert [session["summary"]["session_ref"] for session in listed["sessions"]] == [ref]
    assert client.post(f"{BASE}/inspect", content=body).json()["would"] == "unchanged"
    assert client.delete(f"{BASE}/{ref}").status_code == 204
    assert client.get(f"{BASE}/{ref}").status_code == 404
    assert client.delete(f"{BASE}/{ref}").status_code == 404


def test_answers_never_name_the_storage_owner_fields(client, raw):
    body = raw(["ls"])
    upload(client, body)
    found = client.get(f"{BASE}/{json.loads(body)['session_ref']}").json()
    assert set(found) == {"digest", "imported_at", "replaced_at", "expires_at", "arrivals", "summary", "record"}


def test_import_needs_the_digest_of_exactly_this_file(client, raw):
    body, longer = raw(["ls"]), raw(["ls", "pwd"])
    digest = client.post(f"{BASE}/inspect", content=body).json()["digest"]
    assert client.post(BASE, content=body).status_code == 422
    changed = client.post(BASE, params={"confirmed_digest": digest}, content=longer)
    assert (changed.status_code, changed.json()["detail"]["code"]) == (409, "digest_changed")
    assert rows() == []


def test_a_file_that_contradicts_the_stored_one_is_a_conflict(client, raw):
    upload(client, raw(["ls", "pwd"]))
    other = raw(["ls", "cat"])
    seen = client.post(f"{BASE}/inspect", content=other).json()
    assert seen["would"] == "conflict"
    response = client.post(BASE, params={"confirmed_digest": seen["digest"]}, content=other)
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "conflict")


def test_a_refused_file_answers_422_without_repeating_or_logging_its_content(client, raw, caplog):
    caplog.set_level(logging.DEBUG)
    record = json.loads(raw(["ls"]))
    record["events"][1]["tool"] = f"{MARKER} text"
    for body in (encode(record), encode({**record, "prompt": MARKER}), MARKER.encode()):
        for path in (f"{BASE}/inspect", f"{BASE}?confirmed_digest={'0' * 64}"):
            response = client.post(path, content=body)
            assert response.status_code == 422 and response.json()["detail"]["code"]
            assert MARKER not in response.text + caplog.text
    assert response.json()["detail"] == {"code": "not_json", "where": ""}


def test_an_oversized_body_is_cut_off_at_the_limit(client):
    sent = 0

    def endless():
        nonlocal sent
        for _ in range(100):
            sent += 1
            yield b" " * 1_048_576

    response = client.post(f"{BASE}/inspect", content=endless())
    assert (response.status_code, response.json()["detail"]["code"]) == (413, "too_large")


async def test_reading_stops_as_soon_as_the_limit_is_passed():
    read = 0

    class Endless:
        async def stream(self):
            nonlocal read
            while True:
                read += 1
                yield b" " * 1_048_576

    with pytest.raises(routes.HTTPException) as caught:
        await routes._read_body(Endless())
    assert caught.value.status_code == 413 and read == 6


@pytest.mark.parametrize("identity", [
    {"user_id": None},                          # an API key
    {"credential_class": "service_credential"},
    {"credential_class": "mcp_oauth"},          # an agent acting for a person
    {"role": Role.SERVICE},                     # a service token, whatever user it names
])
def test_only_a_signed_in_person_can_import_or_read(client, raw, identity):
    act_as(client, **identity)
    ref = "0" * 32
    for response in (client.post(f"{BASE}/inspect", content=raw(["ls"])),
                     client.post(BASE, params={"confirmed_digest": "0" * 64}, content=raw(["ls"])),
                     client.get(BASE), client.get(f"{BASE}/{ref}"), client.delete(f"{BASE}/{ref}")):
        assert response.status_code == 403


def test_permissions_are_enforced(client, raw):
    act_as(client, permissions=["read"])
    assert client.get(BASE).status_code == 200
    assert client.post(f"{BASE}/inspect", content=raw(["ls"])).status_code == 403
    assert client.delete(f"{BASE}/{'0' * 32}").status_code == 403
    act_as(client, permissions=[])
    assert client.get(BASE).status_code == 403


def test_another_persons_session_looks_missing(client, raw):
    body = raw(["ls"])
    upload(client, body)
    ref = json.loads(body)["session_ref"]
    act_as(client, user_id="p-2")
    assert client.get(f"{BASE}/{ref}").status_code == 404
    assert client.delete(f"{BASE}/{ref}").status_code == 404
    assert client.get(BASE).json()["sessions"] == []
    response = upload(client, body)
    assert response.status_code == 409 and "p-1" not in response.text
    assert len(rows()) == 1


def test_a_session_on_legal_hold_says_it_cannot_be_deleted(client, raw):
    import asyncio

    from shared.storage.lifecycle import StorageLifecycle

    body = raw(["ls"])
    upload(client, body)
    asyncio.run(StorageLifecycle().place_hold("t-1", reason="inquiry"))
    response = client.delete(f"{BASE}/{json.loads(body)['session_ref']}")
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "legal_hold")


@pytest.mark.parametrize("path", ["?limit=0", "?limit=21", "?cursor=zz", "/not-a-reference"])
def test_bad_requests_are_refused(client, path):
    assert client.get(f"{BASE}{path}").status_code == 422


def test_import_is_off_by_default(monkeypatch):
    from config.settings import AgentSessionImportConfig, Settings

    monkeypatch.delenv("AGENT_SESSION_IMPORT_ENABLED", raising=False)
    assert AgentSessionImportConfig().enabled is False
    assert "agent_session_import" in Settings.__dataclass_fields__


def test_an_erased_session_is_refused_before_and_at_import(client, raw):
    import asyncio

    from governance.consent import erasure_planes as planes

    body = raw(["ls"])
    upload(client, body)
    subject = planes.ErasureSubject(tenant_id="t-1", user_id="p-1")
    asyncio.run(planes.erase_agent_session_plane(subject))
    assert client.post(f"{BASE}/inspect", content=body).json()["would"] == "import_blocked"
    response = upload(client, body)
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "import_blocked")
    assert rows() == []


def test_a_session_past_the_limit_is_refused_before_and_at_import(client, raw, monkeypatch):
    monkeypatch.setattr("actions.agent_sessions.store.MAX_SESSIONS", 1)
    upload(client, raw(["ls"]))
    body = raw(["ls"], session_id="s-2")
    assert client.post(f"{BASE}/inspect", content=body).json()["would"] == "too_many_sessions"
    response = upload(client, body)
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "too_many_sessions")
    assert len(rows()) == 1


# ── A session as a run ───────────────────────────────────────────────────────


@pytest.fixture
def saved(client, raw):
    body = raw(["ls", "FAIL pytest", "pwd"])
    upload(client, body)
    return json.loads(body)["session_ref"]


def test_the_importer_reads_their_run(client, saved):
    response = client.get(f"{BASE}/{saved}/run")
    assert response.status_code == 200
    seen = response.json()
    assert seen["trust"] == "reported_not_verified"
    assert seen["run"]["session_ref"] == saved and len(seen["run"]["marks"]) == 8
    assert [decision["trigger"] for decision in seen["run"]["decisions"]] == ["failed"]


def test_a_run_can_be_read_as_it_was_known_earlier(client, saved):
    run = client.get(f"{BASE}/{saved}/run", params={"as_of": "2020-01-01T00:00:00Z"}).json()["run"]
    assert run["marks"] == [] and run["knowledge"]["known_events"] == 0
    assert run["knowledge"]["total_events"] == 8
    later = client.get(f"{BASE}/{saved}/run", params={"as_of": "2099-01-01T02:00:00+02:00"}).json()["run"]
    assert len(later["marks"]) == 8 and later["knowledge"]["as_of"] == "2099-01-01T00:00:00.000Z"


@pytest.mark.parametrize("who", [{"user_id": "p-2"}, {"tenant_id": "t-2"}])
def test_anyone_elses_run_is_not_found(client, saved, who):
    act_as(client, **who)
    assert client.get(f"{BASE}/{saved}/run").status_code == 404


@pytest.mark.parametrize("credential", ["api_key", "delegated_agent"])
def test_a_key_or_agent_cannot_read_a_run(client, saved, credential):
    act_as(client, credential_class=credential)
    response = client.get(f"{BASE}/{saved}/run")
    assert (response.status_code, response.json()["detail"]["code"]) == (403, "person_required")


@pytest.mark.parametrize("moment", ["yesterday", "", "2026-12-22T10:00:00"])
def test_an_unreadable_moment_is_refused(client, saved, moment):
    assert client.get(f"{BASE}/{saved}/run", params={"as_of": moment}).status_code == 422


def test_an_expired_sessions_run_is_not_found(client, saved):
    rows()[0]["expires_at"] = "2020-01-01T00:00:00.000Z"
    assert client.get(f"{BASE}/{saved}/run").status_code == 404


def test_reading_a_run_writes_nothing(client, saved):
    before = copy.deepcopy(_IN_MEMORY_STORES)
    client.get(f"{BASE}/{saved}/run")
    assert {table: dict(kept) for table, kept in _IN_MEMORY_STORES.items() if kept} == {
        table: dict(kept) for table, kept in before.items() if kept}


@pytest.mark.parametrize("enabled", [False, True])
def test_the_routes_exist_only_when_the_flag_is_on(enabled):
    import os
    import subprocess
    import sys

    from .conftest import ROOT

    code = "import main; print(any(p.startswith('/v1/agent-sessions') for p in main.app.openapi()['paths']))"
    env = {**os.environ, "AGENT_SESSION_IMPORT_ENABLED": str(enabled).lower()}
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "services" / "api", env=env,
                          capture_output=True, text=True, timeout=240)
    assert done.stdout.strip().splitlines()[-1:] == [str(enabled)], done.stderr[-800:]


GHOSTS = "/v1/choice360/ghosts/sessions"


@pytest.fixture
def imports_on(monkeypatch):
    monkeypatch.setattr(ghost_routes.settings, "agent_session_import", SimpleNamespace(enabled=True))


def test_a_person_sees_what_their_own_sessions_dropped_and_nobody_elses(client, raw, imports_on):
    assert upload(client, raw(["FAIL pytest", "ls"])).status_code in (200, 201)
    mine = client.get(GHOSTS).json()
    assert (mine["sessions"], mine["more"], mine["trust"]) == (1, False, "reported_not_verified")
    assert [(g["kind"], g["known"]) for g in mine["ghosts"]] == [("tried", "observed")]
    assert mine["gaps"]
    act_as(client, user_id="p-2")
    assert client.get(GHOSTS).json()["sessions"] == 0
    act_as(client, user_id=None)
    assert client.get(GHOSTS).status_code == 403


def test_only_the_newest_sessions_are_read_and_it_says_so(client, raw, monkeypatch, imports_on):
    monkeypatch.setattr(ghost_routes, "MAX_SESSIONS", 1)
    for name in ("s-1", "s-2"):
        upload(client, raw(["ls"], session_id=name))
    seen = client.get(GHOSTS).json()
    assert (seen["sessions"], seen["more"]) == (1, True)


def test_a_long_session_is_read_from_its_end_and_it_says_so(client, raw, monkeypatch, imports_on):
    upload(client, raw(["FAIL pytest", "ls", "FAIL mypy", "ls"]))
    assert [g["option"] for g in client.get(GHOSTS).json()["ghosts"]] == ["Bash: mypy", "Bash: pytest"]
    monkeypatch.setattr(ghost_routes, "MAX_WORK", 1)
    seen = client.get(GHOSTS).json()
    assert ([g["option"] for g in seen["ghosts"]], seen["more"]) == (["Bash: mypy"], True)


def test_a_person_sees_the_program_versions_of_their_own_sessions(client, raw, imports_on):
    for name in ("s-1", "s-2"):
        upload(client, raw(["FAIL pytest", "ls"], session_id=name))
    seen = client.get("/v1/choice360/weather/sessions").json()
    assert (seen["sessions"], seen["more"], seen["trust"]) == (2, False, "reported_not_verified")
    rows = {row["kind"]: (row["sessions"], row["calls"], row["failed_calls"]) for row in seen["dependencies"]}
    assert rows == {"program": (2, 4, 2), "model": (2, 4, 2)}
    act_as(client, user_id="p-2")
    assert client.get("/v1/choice360/weather/sessions").json()["sessions"] == 0
    act_as(client, user_id=None)
    assert client.get("/v1/choice360/weather/sessions").status_code == 403


HELD = "/v1/choice360/leaderboard/sessions"


def test_own_sessions_are_not_ranked_and_only_further_requests_are_counted(client, imports_on, make_record):
    for name, requests in (("s-1", 3), ("s-2", 1)):
        record = make_record(["ls"], session_id=name, start=RECENT)
        asks = [{"kind": "request_received", "at": record["events"][0]["at"]}] * requests
        events = [record["events"][0], *asks, *record["events"][1:]]
        assert upload(client, encode({**record, "events": [{**event, "seq": n} for n, event in enumerate(events, 1)]})).status_code in (200, 201)
    assert client.get(HELD).json() == {"trust": "reported_not_verified", "sessions": 2, "more": False, "asked_further": 1, "further_requests": 2}
    act_as(client, user_id="p-2")
    assert client.get(HELD).json()["sessions"] == 0
    act_as(client, user_id=None)
    assert client.get(HELD).status_code == 403
