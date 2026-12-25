"""Three alerts about agent choices. They appear inside Aether, once each, and what they say never leaves it."""
from __future__ import annotations

import copy
import dataclasses
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from actions.agent_sessions import routes as session_routes
from actions.agent_sessions.store import AgentSessionStore
from config.settings import settings
from governance.consent.erasure_planes import ErasureSubject, erase_agent_session_plane
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior import scheduler
from intelligence.agent_behavior.facts import normalize_rows
from intelligence.agent_choice import alerts
from intelligence.work_evidence.service import WorkEvidenceService
from journeys.notification_intelligence import inbox
from journeys.notification_intelligence import routes as inbox_routes
from repositories.repos import reset_in_memory_stores
from shared.auth.auth import Role, TenantContext
from shared.common.common import NotFoundError

from tests.agent_sessions.conftest import make_record, recorder  # noqa: F401 - fixtures

pytestmark = pytest.mark.asyncio
T = "t-1"
NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture(autouse=True)
def published(monkeypatch):
    """Alerts on, an empty store, and a list of everything the inbox sent out."""
    reset_in_memory_stores()
    monkeypatch.setattr(settings, "choice360", dataclasses.replace(settings.choice360, enabled=True))
    sent: list[str] = []

    async def publish(topic, tenant_id, payload):
        sent.append(topic)

    monkeypatch.setattr(inbox, "publish_notification_event", publish)
    yield sent
    reset_in_memory_stores()


@pytest.fixture
def client():
    app = FastAPI()
    app.state.who = TenantContext(T, user_id="p-1", role=Role.EDITOR, permissions=["read", "write"])

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = app.state.who
        return await call_next(request)

    @app.exception_handler(NotFoundError)
    async def _missing(request: Request, error):
        return JSONResponse({}, status_code=404)

    app.include_router(session_routes.router)
    app.include_router(inbox_routes.router)
    return TestClient(app)


def act_as(client, person):
    client.app.state.who = copy.copy(client.app.state.who)
    client.app.state.who.user_id = person


# ── Sessions ────────────────────────────────────────────────────────────────

def stamp(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def session(number, when, switches=1, *, tools=("pytest", "ls"), considered=None, first="failed", extra=0):
    """A session in which the first tool fails and the agent says that it switched to the second."""
    events, moment = [], when

    def add(kind, **fields):
        nonlocal moment
        moment += timedelta(seconds=1)
        events.append({"kind": kind, "at": stamp(moment), **fields})

    def call(ref, program, state):
        add("tool_started", call_ref=ref, tool="Bash", programs=[program])
        add("tool_finished" if state == "finished" else "tool_failed", call_ref=ref, tool="Bash", duration_ms=5)

    add("session_started")
    for n in range(switches):
        call(f"{number:016x}{n:015x}a", tools[0], first)
        add("fork_reported", action="switched", reason="failed" if first == "failed" else "other",
            considered=list(tools) if considered is None else considered)
        call(f"{number:016x}{n:015x}b", tools[1], "finished")
    for n in range(extra):
        call(f"{number:016x}{n:015x}c", tools[1], "finished")
    return {"session_ref": f"{number:032x}", "events": events}


@pytest.fixture
def upload(client, make_record):  # noqa: F811 - the fixture above
    """Import a session as the signed-in person. Real recorder output with these events put in."""
    template = make_record(["ls"], start=NOW - timedelta(minutes=5))

    def send(made):
        record = copy.deepcopy(template)
        record["session_ref"] = made["session_ref"]
        record["events"] = [{"seq": n, **event} for n, event in enumerate(made["events"], 1)]
        record["started_at"], record["last_event_at"] = record["events"][0]["at"], record["events"][-1]["at"]
        body = json.dumps(record).encode()
        seen = client.post("/v1/agent-sessions/inspect", content=body)
        assert seen.status_code == 200, seen.text
        answer = client.post("/v1/agent-sessions", params={"confirmed_digest": seen.json()["digest"]}, content=body)
        assert answer.status_code == 200, answer.text
        return answer.json()["result"]

    return send


def inbox_of(client, person="p-1"):
    act_as(client, person)
    rows = client.get("/v1/notifications/inbox").json()["data"]
    assert client.get("/v1/notifications/inbox/unread-count").json()["data"]["unread"] == len(rows)
    act_as(client, "p-1")
    return rows


async def test_the_third_same_switch_in_seven_days_alerts(client, upload):
    upload(session(1, NOW - timedelta(days=6)))
    upload(session(2, NOW - timedelta(days=3)))
    assert inbox_of(client) == []
    upload(session(3, NOW - timedelta(hours=1)))
    [alert] = inbox_of(client)
    assert "Bash: pytest" in alert["body"] and "Bash: ls" in alert["body"]
    assert alert["link"] == f"/choice360/{alert['evidence'][-1]}"
    # A fourth is not a new alert, and neither is reading it and importing again.
    upload(session(4, NOW - timedelta(minutes=30)))
    client.post(f"/v1/notifications/inbox/{alert['id']}/archive")
    upload(session(5, NOW - timedelta(minutes=20)))
    assert inbox_of(client) == []
    # Three more are.
    upload(session(6, NOW - timedelta(minutes=10)))
    assert len(inbox_of(client)) == 1


async def test_two_switches_or_three_over_eight_days_do_not(client, upload):
    upload(session(1, NOW - timedelta(days=8)))
    upload(session(2, NOW - timedelta(days=4)))
    upload(session(3, NOW - timedelta(hours=1)))
    assert inbox_of(client) == []


async def test_other_pairs_and_unclear_switches_are_not_counted(client, upload):
    upload(session(1, NOW - timedelta(days=2)))
    upload(session(2, NOW - timedelta(days=1)))
    upload(session(3, NOW - timedelta(hours=2), tools=("ls", "pytest")))         # the other way round
    upload(session(4, NOW - timedelta(hours=1), considered=["git"]))      # it names another tool
    upload(session(5, NOW - timedelta(hours=1), considered=["pytest", "git"]))      # its next call is not one it named
    assert inbox_of(client) == []


async def test_importing_a_longer_file_does_not_count_a_switch_twice(client, upload):
    when = NOW - timedelta(hours=2)
    assert upload(session(1, when, switches=2)) == "imported"
    assert upload(session(1, when, switches=2, extra=1)) == "replaced"
    assert upload(session(1, when, switches=2, extra=2)) == "replaced"
    assert inbox_of(client) == []
    assert upload(session(2, when, switches=1)) == "imported"
    assert len(inbox_of(client)) == 1
    assert upload(session(2, when, switches=1, extra=1)) == "replaced"
    assert [row["count"] for row in inbox_of(client)] == [1]


async def test_a_session_alert_reaches_only_its_importer(client, upload):
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    [alert] = inbox_of(client)
    assert inbox_of(client, "p-2") == []
    act_as(client, "p-2")
    assert client.post(f"/v1/notifications/inbox/{alert['id']}/read").status_code == 404
    assert client.post(f"/v1/notifications/inbox/{alert['id']}/archive").status_code == 404
    assert client.post("/v1/notifications/inbox/read-all").json()["data"] == {"read": 0}
    # Readers that do not say who is asking, such as the phone digest, get only shared alerts.
    assert await inbox.list_inbox_notifications(T) == []
    assert (await inbox.inbox_snapshot(T))["rows"] == [] and (await inbox.inbox_snapshot(T))["unread_count"] == 0
    assert await inbox.unread_notification_count(T) == 0
    [mine] = inbox_of(client)
    assert mine["read"] is False
    # Another person's switches are never added to this person's.
    act_as(client, "p-2")
    upload(session(8, NOW - timedelta(hours=1), switches=2))
    assert inbox_of(client, "p-2") == []


async def test_an_alert_goes_when_its_session_goes(client, upload):
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    upload(session(2, NOW - timedelta(hours=1), switches=3, tools=("git", "ls")))
    assert len(inbox_of(client)) == 2
    assert client.delete(f"/v1/agent-sessions/{1:032x}").status_code == 204
    [left] = inbox_of(client)
    assert "Bash: git" in left["body"]
    await AgentSessionStore().purge_expired(now=NOW + timedelta(days=91))
    assert inbox_of(client) == []


async def test_an_alert_written_while_its_session_is_deleted_goes_too(client, upload, monkeypatch):
    from actions.agent_sessions import store as sessions

    upload(session(1, NOW - timedelta(hours=1), switches=3))
    [alert] = inbox_of(client)
    whole, writes = sessions._forget_alerts, []

    async def then_an_import_finishes(tenant_id, person_id, *refs):
        await whole(tenant_id, person_id, *refs)
        if not writes:
            writes.append(await inbox.create_alert_once(
                T, alert_key="late", category="agent-choice", severity="info", title="Late", body="b", link="/x",
                evidence=["r"], unknown="u", recipient_id="p-1", about=[f"{1:032x}"]))

    monkeypatch.setattr(sessions, "_forget_alerts", then_an_import_finishes)
    assert client.delete(f"/v1/agent-sessions/{1:032x}").status_code == 204
    assert writes and inbox_of(client) == []


@pytest.mark.parametrize("how", ["erased", "left the workspace"])
async def test_an_alert_goes_with_its_person(client, upload, how):
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    await inbox.create_inbox_notification(T, category="jobs", severity="info", title="Shared", body="Stays")
    if how == "erased":
        await erase_agent_session_plane(ErasureSubject(tenant_id=T, user_id="p-1"))
    else:
        await AgentSessionStore().delete_for_person(T, "p-1")
    assert [row["title"] for row in inbox_of(client)] == ["Shared"]


async def test_a_failed_alert_does_not_fail_the_import(client, upload, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("inbox down")

    monkeypatch.setattr(inbox, "create_alert_once", broken)
    assert upload(session(1, NOW - timedelta(hours=1), switches=3)) == "imported"


async def test_with_choice_360_off_nothing_alerts(client, upload, monkeypatch):
    monkeypatch.setattr(settings, "choice360", dataclasses.replace(settings.choice360, enabled=False))
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    await work(accept=True)
    assert inbox_of(client) == []


# ── Accepted work, reopened ─────────────────────────────────────────────────

async def work(accept=True, *, verdict_first=True, accepted_days_ago=4, reopened_days_ago=2):
    service = WorkEvidenceService()
    await service.record_case(T, {"case_id": "case_1", "exception_class": "amount_mismatch",
                                  "commerce_order_ref": "shop:1", "opened_at": "2026-12-01T12:00:00Z"})
    attempt = await service.record_attempt(T, {
        "attempt_id": "att_1", "case_id": "case_1", "agent_ref": "agent:bot", "started_at": "2026-12-01T12:01:00Z",
        "artifact": {"exception_class": "amount_mismatch", "reason_codes": ["amount_differs"], "difference": "-10",
                     "refs": ["shop:1"]}})
    assert attempt
    verdict = {"attempt_id": "att_1", "verdict_id": "v1", "verdict": "accepted" if accept else "returned",
               "source": "case_tool", "reviewer_ref": "user:r", "at": stamp(NOW - timedelta(days=accepted_days_ago))}
    reopened = [{"event_id": "e1", "kind": "reopened", "at": stamp(NOW - timedelta(days=reopened_days_ago)),
                 "source": "case_tool"}]
    steps = [lambda: service.record_verdict(T, verdict), lambda: service.record_events(T, "case_1", reopened)]
    for step in steps if verdict_first else reversed(steps):
        await step()
    await service.record_events(T, "case_1", reopened)          # delivered twice
    return service


@pytest.mark.parametrize("verdict_first", [True, False])
async def test_reopening_an_accepted_case_alerts_once(client, verdict_first):
    service = await work(verdict_first=verdict_first)
    [alert] = inbox_of(client)
    assert "case_1" in alert["body"] and alert["evidence"] == ["v1", "e1"] and alert["count"] == 1
    assert inbox_of(client, "p-2") == [alert]                  # shared work, so a shared alert
    await service.record_events(T, "case_1", [{"event_id": "e2", "kind": "reopened", "at": stamp(NOW - timedelta(days=1))}])
    assert len(inbox_of(client)) == 2


async def test_one_reopening_alerts_once_when_an_older_acceptance_arrives_later(client):
    service = await work()
    await service.record_verdict(T, {"attempt_id": "att_1", "verdict_id": "v2", "verdict": "accepted", "source": "case_tool",
                                     "reviewer_ref": "user:r", "at": stamp(NOW - timedelta(days=3))})
    assert len(inbox_of(client)) == 1


@pytest.mark.parametrize("on", [True, False])
async def test_a_failed_read_for_an_alert_does_not_fail_the_case_write(client, monkeypatch, on):
    service = await work()
    monkeypatch.setattr(settings, "choice360", dataclasses.replace(settings.choice360, enabled=on))

    async def broken(*args, **kwargs):
        raise RuntimeError("verdicts down")

    monkeypatch.setattr(service.verdicts, "list_all", broken)
    event = {"event_id": "e9", "kind": "reopened", "at": stamp(NOW), "source": "case_tool"}
    assert await service.record_events(T, "case_1", [event]) == {"added": 1, "duplicate": 0}


async def test_reopening_work_that_was_not_accepted_does_not_alert(client):
    await work(accept=False)
    assert inbox_of(client) == []


async def test_work_accepted_only_after_it_was_reopened_does_not_alert(client):
    await work(accepted_days_ago=1)
    assert inbox_of(client) == []


async def test_importing_old_case_history_does_not_alert(client):
    await work(accepted_days_ago=40, reopened_days_ago=30)
    assert inbox_of(client) == []


# ── Outside recorded permission ─────────────────────────────────────────────

GRANT = {"delegation_id": "g1", "tenant_id": T, "grantor_entity_id": "sam", "grantee_entity_id": "buyer",
         "starts_at": "2026-01-01T00:00:00Z", "scope": {"actions": ["purchase"], "max_amount": "100.00"}}


def spends(*amounts, first=0, when=None):
    events = [{"messageId": f"m-{first + n}", "type": "agent_transaction_initiated", "tenantId": T,
               "timestamp": stamp((when or NOW - timedelta(hours=2)) + timedelta(minutes=first + n)),
               "properties": {"agentId": "buyer", "amount": amount, "currency": "USD", "actionType": "purchase",
                              "decisionId": f"d {first + n}"}} for n, amount in enumerate(amounts)]
    return normalize_rows([row for event in events for row in AgentExecutionProjector().project(event).rows], T)


@pytest.fixture
def run_pass(monkeypatch):
    """One pass of the behavior job over these facts."""
    from actions.agent import behavior_read_model as brm

    async def go(facts, grants=(GRANT,)):
        async def inputs(*args, **kwargs):
            return brm.BehaviorInputs(facts=facts, truncated=False, grants=list(grants))

        async def window(*args, **kwargs):
            return facts, False

        monkeypatch.setattr(brm, "load_behavior_inputs", inputs)
        monkeypatch.setattr(brm, "load_window_facts", window)
        report = await scheduler.run_once(NOW, agents=[(T, "buyer")], tenants=[])
        assert report.errors == []

    return go


async def test_only_outside_alerts_and_unknown_does_not(client, run_pass):
    await run_pass(spends("50.00", "not a number"))
    await run_pass(spends("500.00"), grants=[])                # no recorded permission to compare with
    assert inbox_of(client) == []
    await run_pass(spends("50.00", "500.00"))
    [alert] = inbox_of(client)
    assert alert["link"] == "/choice360/d%201?agent=buyer"
    assert "limit for one transaction" in alert["body"] and "500" not in alert["body"]


async def test_each_outside_action_alerts_once_and_only_while_recent(client, run_pass):
    await run_pass(spends("500.00", when=NOW - timedelta(days=9)))
    assert inbox_of(client) == []
    await run_pass(spends("500.00", "600.00"))
    await run_pass(spends("500.00", "600.00"))
    [alert] = inbox_of(client)
    assert "2 actions" in alert["body"] and len(alert["evidence"]) == 2
    await run_pass(spends("500.00", "600.00", "700.00"))
    latest = [row for row in inbox_of(client) if row["id"] != alert["id"]]
    assert [len(row["evidence"]) for row in latest] == [1] and "1 action " in latest[0]["body"]


async def test_a_failed_alert_does_not_fail_the_pass(run_pass, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("inbox down")

    monkeypatch.setattr(inbox, "create_alert_once", broken)
    await run_pass(spends("500.00"))


def phases(*kinds, first=0):
    """One purchase over the limit, as the reports of its phases."""
    events = [{"messageId": f"p-{first + n}", "type": f"agent_transaction_{kind}", "tenantId": T,
               "timestamp": stamp(NOW - timedelta(hours=2) + timedelta(minutes=first + n)),
               "properties": {"agentId": "buyer", "amount": "500.00", "currency": "USD", "actionType": "purchase",
                              "actionId": "act-1", "decisionId": "d1"}} for n, kind in enumerate(kinds)]
    return normalize_rows([row for event in events for row in AgentExecutionProjector().project(event).rows], T)


async def test_one_purchase_is_one_action_however_many_reports_it_has(client, run_pass):
    await run_pass(phases("initiated", "authorized"))
    [alert] = inbox_of(client)
    assert "1 action " in alert["body"]
    await run_pass(phases("initiated", "authorized", "settled"))
    assert len(inbox_of(client)) == 1


async def test_an_attempt_that_failed_is_not_an_act(client, run_pass):
    await run_pass(phases("failed"))
    await run_pass(phases("initiated", "failed"))
    assert inbox_of(client) == []


# ── All three ───────────────────────────────────────────────────────────────

async def test_every_alert_links_to_evidence_and_says_what_is_unknown(client, upload, run_pass, published):
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    await work()
    await run_pass(spends("500.00"))
    rows = inbox_of(client)
    assert {row["title"] for row in rows} == set(alerts.TITLES.values()) and len(rows) == 3
    for row in rows:
        assert row["category"] == "agent-choice"
        assert row["link"] and row["evidence"]
        assert row["unknown"] and row["body"].endswith(row["unknown"])
        assert len(row["title"]) <= 80
    # No message bus event, so no email, phone or webhook delivery can start from one.
    assert published == []


async def test_the_shared_change_feed_does_not_name_a_private_alert(client, upload, monkeypatch):
    from journeys.notification_intelligence import routes as notification_routes

    told = []

    async def feed(**change):
        told.append(change.get("resource_id"))

    monkeypatch.setattr(notification_routes, "enqueue_sync_change", feed)
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    [alert] = inbox_of(client)
    for act in ("read", "archive"):
        assert client.post(f"/v1/notifications/inbox/{alert['id']}/{act}").status_code == 200
    assert told == [None, None]


# ── email, where it is turned on ─────────────────────────────────────────────


@pytest.fixture
def mailbox(monkeypatch):
    """Alert emails turned on, and what was sent: (to, subject and body)."""
    from shared.email import email_service

    monkeypatch.setattr(settings, "choice360", dataclasses.replace(settings.choice360, alert_emails_enabled=True))
    sent: list[tuple[str, str]] = []

    async def send_email(to, subject, body_html, body_text=None):
        sent.append((to, subject + body_html))
        return True

    monkeypatch.setattr(email_service, "send_email", send_email)
    return sent


async def person(user_id, **other):
    from repositories.repos import UserRepository

    await UserRepository().insert(user_id, {
        "id": user_id, "tenant_id": T, "email": f"{user_id}@acme.test", "email_verified": True,
        "status": "active", "membership_status": "active", "role": "viewer", **other})


async def test_nothing_is_emailed_unless_it_is_turned_on(client, upload, mailbox, monkeypatch):
    monkeypatch.undo()
    from config.settings import Choice360Config

    assert Choice360Config().alert_emails_enabled is False


async def test_a_private_alert_is_emailed_to_its_person_only_once_and_says_nothing(client, upload, mailbox):
    await person("p-1")
    await person("boss", role="admin")
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    upload(session(1, NOW - timedelta(hours=1), switches=3, extra=1))
    [alert] = inbox_of(client)
    [(to, text)] = mailbox
    assert to == "p-1@acme.test" and "needs a look" in text and "/notifications" in text
    for told in (alert["title"], alert["body"], alert["link"], "pytest", "Bash", "acme.test"):
        assert told not in text


async def test_a_shared_alert_is_emailed_to_the_admins_who_can_still_read_it(client, run_pass, mailbox):
    await person("boss", role="admin")
    await person("viewer")
    await person("left", role="admin", membership_status="removed")
    await person("unproven", role="admin", email_verified=False)
    await person("elsewhere", role="admin", tenant_id="t-2")
    await run_pass(spends("500.00"))
    assert len(inbox_of(client)) == 1
    assert [to for to, _ in mailbox] == ["boss@acme.test"]


async def test_an_email_that_fails_does_not_lose_the_alert(client, upload, mailbox, monkeypatch):
    from repositories.repos import UserRepository

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(UserRepository, "find_many", broken)
    monkeypatch.setattr(UserRepository, "find_by_id", broken)
    upload(session(1, NOW - timedelta(hours=1), switches=3))
    upload(session(2, NOW - timedelta(hours=1), switches=3, tools=("git", "ls")))
    assert len(inbox_of(client)) == 2 and mailbox == []
