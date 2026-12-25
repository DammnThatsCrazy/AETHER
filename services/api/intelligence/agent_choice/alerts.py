"""Three alerts about agent choices. What they say is shown only inside Aether.

* ``work_reopened``: work evidence says a reviewer accepted a case and its case
  tool later reopened it.
* ``outside_permission``: an agent's action broke the permission recorded for it.
  A check that could not tell (``unknown``) never alerts, and neither does an
  attempt that failed. All reports of one action count as one action.
* ``repeated_switch``: one person's sessions say, at least three times within
  seven days, that the agent left one tool for the same other tool. Only switches
  whose report names both tools count.

An alert reports; it blocks nothing. Each names its evidence and what nobody
knows. The first two are shared by the workspace, like the records they come from.
The third belongs to the person who imported the sessions.

Where ``CHOICE360_ALERT_EMAILS_ENABLED`` is on, a new alert also sends an email that
says only that something needs a look: a private one to its person, a shared one to the
workspace's admins.

``choice_alerts`` is pure. The ``alert_*`` functions read, write each alert once
through the in-app inbox, and never fail the work that called them. They do
nothing while Choice 360 is off.
"""
from __future__ import annotations

import functools
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional
from urllib.parse import quote

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.service.agent_choice.alerts")

CATEGORY = "agent-choice"
SWITCHES = 3
_MOST_EMAILS = 50
WINDOW = timedelta(days=7)      # for counting switches, and for how old the other two may be

TITLES = {
    "work_reopened": "Accepted agent work was reopened",
    "outside_permission": "An agent acted outside its recorded permission",
    "repeated_switch": "Your agent keeps making the same switch",
}
UNKNOWNS = {
    "work_reopened": "Not known: why it was reopened, and whether the agent's work was the cause.",
    "outside_permission": "Not known: whether someone allowed this outside Aether. The agent's own reports say what it did.",
    "repeated_switch": "Not known: whether the first tool was really at fault. The agent said that it switched.",
}
_SEVERITY = {"work_reopened": "P3", "outside_permission": "P2", "repeated_switch": "info"}
_BROKEN = {
    "action_not_in_scope": "the kind of action",
    "resource_not_in_scope": "what it acted on",
    "max_transaction_exceeded": "the limit for one transaction",
    "daily_limit_exceeded": "the daily limit",
    "merchant_not_allowlisted": "the allowed merchants",
    "protocol_not_allowlisted": "the allowed protocols",
    "asset_not_allowlisted": "the allowed assets",
    "human_approval_required_not_observed": "a person's approval, which is not on record",
}


def _alert(kind: str, evidence: list[str], what: str, link: str, about: Iterable[str] = (),
           *, once_for: Optional[str] = None) -> dict[str, Any]:
    """``once_for`` names what one alert is about, when its evidence can still grow."""
    key = hashlib.sha256((once_for or "\n".join(evidence)).encode()).hexdigest()[:32]
    return {"kind": kind, "dedupe_key": f"{CATEGORY}:{kind}:{key}", "evidence": evidence, "unknown": UNKNOWNS[kind],
            "title": TITLES[kind], "body": f"{what} {UNKNOWNS[kind]}", "link": link, "about": sorted(set(about))}


def _reopened(case_id: str, verdicts: list[dict], events: list[dict], since: datetime) -> list[dict[str, Any]]:
    """One alert for each recent reopening whose newest earlier review was an acceptance."""
    from intelligence.work_evidence.contracts import instant_key
    from intelligence.work_evidence.service import review_of

    found = []
    for event in sorted(events, key=lambda e: (instant_key(e["at"]), e["event_id"])):
        at = instant_key(event["at"])
        # Only the case tool reopens a case, as for handling time.
        if event["kind"] != "reopened" or event["source"] != "case_tool" or at < since:
            continue
        earlier = [v for v in verdicts if instant_key(v["at"]) <= at]
        verdict, source = review_of(earlier)
        if verdict != "accepted":
            continue
        accepted = max((v for v in earlier if v["source"] == source),
                       key=lambda v: (instant_key(v["at"]), v["verdict_id"]))
        found.append(_alert("work_reopened", [accepted["verdict_id"], event["event_id"]],
                            f"Case {case_id} was accepted and then reopened.",
                            f"/work-evidence?case={quote(case_id, safe='')}", once_for=event["event_id"]))
    return found


def _outside(agent_ref: str, checks: list[dict], facts: list[Any], seen: set[str],
             since: datetime) -> list[dict[str, Any]]:
    """One alert for all of an agent's recent actions outside its permission that no alert names yet."""
    from intelligence.agent_behavior.work_scope import action_keys
    from shared.temporal.instant import coerce_utc_lenient

    by_event = {fact.event_id: fact for fact in facts}
    keys = action_keys(facts)
    phases: dict[Any, list[Any]] = {}       # every report of one action
    for fact in facts:
        phases.setdefault(keys[fact.event_id] or fact.event_id, []).append(fact)

    def acted(reports: list[Any]) -> bool:
        ends = [report.event_type for report in reports]
        return any(end.endswith(("_succeeded", "_settled")) for end in ends) or not any(
            end.endswith(("_failed", "_aborted")) for end in ends)

    latest_of: dict[Any, tuple[Any, dict, Any]] = {}
    for check in checks:
        fact = by_event.get(check["event_id"])
        at = coerce_utc_lenient(fact.occurred_at) if fact else None
        if check["status"] != "outside" or at is None or at < since:
            continue
        action = keys[fact.event_id] or fact.event_id
        reports = phases[action]
        if acted(reports) and not any(report.event_id in seen for report in reports):
            latest_of[action] = max((at, check, fact), latest_of.get(action, (at, check, fact)),
                                    key=lambda item: (item[0], item[1]["event_id"]))
    new = list(latest_of.values())
    if not new:
        return []
    new.sort(key=lambda item: (item[0], item[1]["event_id"]))
    broken = sorted({_BROKEN[reason] for _, check, _ in new for reason in check["reasons"] if reason in _BROKEN})
    latest, agent = new[-1][2], quote(agent_ref, safe="")
    link = (f"/choice360/{quote(latest.decision_ref, safe='')}?agent={agent}"
            + (f"&run={quote(latest.run_id, safe='')}" if latest.run_id else "")
            if latest.decision_ref else f"/agents/{agent}")
    count = "1 action" if len(new) == 1 else f"{len(new)} actions"
    what = f"{agent_ref}: {count} went beyond {'; '.join(broken) or 'the recorded permission'}."
    return [_alert("outside_permission", [check["event_id"] for _, check, _ in new], what, link)]


def _switches(decisions: list[dict[str, Any]], seen: set[str]) -> list[dict[str, Any]]:
    """One alert for each run of the same switch, counting only switches that no alert names yet."""
    pairs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for decision in decisions:
        if decision["ref"] not in seen:
            pairs.setdefault((decision["from"], decision["to"]), []).append(decision)
    found = []
    for (left, right), made in sorted(pairs.items()):
        made.sort(key=lambda d: (d["at"], d["ref"]))
        start = 0
        while start + SWITCHES <= len(made):
            near = [d for d in made[start:] if d["at"] - made[start]["at"] <= WINDOW]
            if len(near) < SWITCHES:
                start += 1
                continue
            start += len(near)
            found.append(_alert("repeated_switch", [d["ref"] for d in near],
                                f"It switched from {left} to {right} {len(near)} times within seven days.",
                                f"/choice360/{near[-1]['ref']}", [d["session"] for d in near]))
    return found


def choice_alerts(
    *, case: Optional[dict[str, Any]] = None, permission: Optional[dict[str, Any]] = None,
    switches: Iterable[dict[str, Any]] = (), seen: Iterable[str] = (), now: datetime,
) -> list[dict[str, Any]]:
    """The alerts these records call for. ``seen`` is the evidence that earlier alerts already name."""
    known, since, found = set(seen), now - WINDOW, []
    if case is not None:
        found += _reopened(case["case_id"], case["verdicts"], case["events"], since)
    if permission is not None:
        found += _outside(permission["agent_ref"], permission["checks"], permission["facts"], known, since)
    return found + _switches(list(switches), known)


# ── Reading the records and writing the alerts ──────────────────────────────

def _best_effort(kind: str) -> Callable[[Callable[..., Awaitable[None]]], Callable[..., Awaitable[None]]]:
    """Run only while Choice 360 is on, and never fail the caller."""
    def wrap(work: Callable[..., Awaitable[None]]) -> Callable[..., Awaitable[None]]:
        @functools.wraps(work)
        async def run(*args: Any, **kwargs: Any) -> None:
            from config.settings import settings

            if not settings.choice360.enabled:
                return
            try:
                await work(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - an alert never fails an import, a case write or a pass
                logger.warning("agent choice alert failed: %s %s", kind, type(exc).__name__)
                metrics.increment("agent_choice_alert_errors_total", labels={"kind": kind})
        return run
    return wrap


async def _write(tenant_id: str, found: list[dict[str, Any]], recipient_id: Optional[str] = None) -> None:
    from journeys.notification_intelligence import inbox

    new = False
    for alert in found:
        new |= await inbox.create_alert_once(
            tenant_id, alert_key=alert["dedupe_key"], category=CATEGORY, severity=_SEVERITY[alert["kind"]],
            title=alert["title"], body=alert["body"], link=alert["link"], evidence=alert["evidence"],
            unknown=alert["unknown"], recipient_id=recipient_id, about=alert["about"])
    if new:
        await _email(tenant_id, recipient_id)


async def _email(tenant_id: str, recipient_id: Optional[str]) -> None:
    """Say that something needs a look, and nothing about what. An email that fails never loses the alert."""
    from config.settings import settings

    if not settings.choice360.alert_emails_enabled:
        return
    try:
        from repositories.repos import UserRepository
        from shared.email import email_service, templates

        users = UserRepository()
        people = ([await users.find_by_id(recipient_id)] if recipient_id else await users.find_many(
            filters={"tenant_id": tenant_id, "role": "admin", "status": "active"}, limit=_MOST_EMAILS))
        subject, body = templates.needs_a_look()
        for person in people:
            if (person and person.get("tenant_id") == tenant_id and person.get("status") == "active"
                    and person.get("membership_status", "active") == "active" and person.get("email_verified")):
                await email_service.send_email(to=person.get("email") or "", subject=subject, body_html=body)
    except Exception as error:  # noqa: BLE001 - the alert itself is already in the inbox
        logger.warning("agent choice alert email not sent (%s)", type(error).__name__)
        metrics.increment("agent_choice_alert_email_errors_total")


async def _named_already(tenant_id: str, recipient_id: Optional[str] = None) -> set[str]:
    from journeys.notification_intelligence import inbox

    rows = await inbox.alerts_of(tenant_id, category=CATEGORY, recipient_id=recipient_id)
    return {ref for row in rows for ref in row.get("evidence") or ()}


@_best_effort("work_reopened")
async def alert_reopened_work(tenant_id: str, case_id: str, *, verdicts: Any, events: Any) -> None:
    """``verdicts`` and ``events`` are the case's repositories, read here so that a failed read stays here."""
    case = {"case_id": case_id, "verdicts": await verdicts.list_all(tenant_id, case_id=case_id),
            "events": await events.list_all(tenant_id, case_id=case_id)}
    await _write(tenant_id, choice_alerts(case=case, now=datetime.now(timezone.utc)))


@_best_effort("outside_permission")
async def alert_outside_permission(tenant_id: str, agent_ref: str, *, checks: list[dict], facts: list[Any],
                                   now: Optional[datetime] = None) -> None:
    if any(check["status"] == "outside" for check in checks):
        await _write(tenant_id, choice_alerts(
            permission={"agent_ref": agent_ref, "checks": checks, "facts": facts},
            seen=await _named_already(tenant_id), now=now or datetime.now(timezone.utc)))


def _reports_a_switch(record: dict[str, Any]) -> bool:
    return any(event["kind"] == "fork_reported" and event["action"] == "switched" for event in record["events"])


def _switches_in(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The switches a session reports, where the report names both tools."""
    from intelligence.agent_choice.decisions import session_decision
    from intelligence.agent_choice.runs import read_run

    run, made = read_run(row), []
    for report in run["reports"]:
        decision = session_decision(run, report["decision_ref"]) if report["action"] == "switched" else None
        left = next((o for o in decision["options"] if "replaced_by" in o), None) if decision else None
        if left:
            made.append({"ref": decision["decision_ref"], "session": row["session_ref"],
                         "at": datetime.fromisoformat(decision["decided_at"].replace("Z", "+00:00")),
                         "from": left["name"], "to": left["replaced_by"]})
    return made


@_best_effort("repeated_switch")
async def alert_repeated_switch(tenant_id: str, person_id: str, record: dict[str, Any]) -> None:
    """After an import: count the person's same switches over all their saved sessions."""
    from actions.agent_sessions.store import AgentSessionStore
    from journeys.notification_intelligence import inbox

    if not _reports_a_switch(record):
        return
    now, store, made = datetime.now(timezone.utc), AgentSessionStore(), []
    async for row in store.each_for(tenant_id, person_id, now=now):
        if _reports_a_switch(row["record"]):
            made += _switches_in(row)
    found = choice_alerts(switches=made, seen=await _named_already(tenant_id, person_id), now=now)
    await _write(tenant_id, found, person_id)
    # A session deleted or erased while this ran could not take its alert with it.
    about = {ref for alert in found for ref in alert["about"]}
    gone = {ref for ref in about if await store.get(tenant_id, person_id, ref, now=now) is None}
    if gone:
        await inbox.forget_alerts(tenant_id, person_id, gone)


__all__ = ["CATEGORY", "TITLES", "UNKNOWNS", "alert_outside_permission", "alert_reopened_work",
           "alert_repeated_switch", "choice_alerts"]
