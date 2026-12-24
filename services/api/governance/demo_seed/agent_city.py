"""The agent city: five made-up companies, one busy week, and what each storyline should show.

Pure and deterministic. ``city_events`` returns registered agent events in the shape
the Silver projector reads; nothing here writes, and no screen reads this module's
events directly. Every event says ``dataOrigin: synthetic_city``.

Week one holds 2,000 tasks. Week two starts none: it only reopens some accepted work,
so that whether a result held can be true or false.
"""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

DATA_ORIGIN = "synthetic_city"
_EVENTS = uuid.UUID("5d0a6d0e-8c0f-4b5e-9d3b-6f3f0a2b7c11")
WEEK_ONE = datetime(2026, 3, 2, tzinfo=timezone.utc)        # a Monday
WEEK_TWO = WEEK_ONE + timedelta(days=7)
END = WEEK_TWO + timedelta(days=7)
TASKS_PER_COMPANY = 400
#: One agent per role, in every company.
ROLES = ("buyer", "payments", "shipping", "research", "support", "billing",
         "catalog", "forecast", "returns", "outreach", "audit", "scheduler")
#: The agents that depend on the message provider whose update went out.
RELAY_ROLES = ROLES[4:]


@dataclass(frozen=True)
class Company:
    key: str
    name: str

    @property
    def tenant_id(self) -> str:
        return f"agent-city-{self.key}"

    def agent(self, role: str) -> str:
        return f"{self.key}-{role}"


COMPANIES = (
    Company("meridian", "Meridian Mercantile"),
    Company("copperline", "Copperline Supply"),
    Company("lumen", "Lumenfold Studio"),
    Company("fathom", "Fathomway Freight"),
    Company("harborlight", "Harborlight Pay"),
)
_BY_KEY = {company.key: company for company in COMPANIES}


@dataclass(frozen=True)
class Story:
    """``lens`` names the screen that explains it. None: that screen does not exist yet, so the city does not offer it."""

    key: str
    title: str
    question: str
    answer: str
    company: str
    lens: Optional[str] = None
    agent_ref: Optional[str] = None
    decision_id: Optional[str] = None
    run_id: Optional[str] = None
    option: Optional[str] = None        # for Ghost Market: the option to ask about
    change: Optional[tuple[str, str, str]] = None       # for Agent Weather: kind, name, version
    without: Optional[tuple[str, str]] = None           # for Parallel Worlds: the rule to replay without, and its version


STORIES = (
    Story("payment", "The USD 100 payment", "The payment went through. Did the work hold?",
          "Cardway failed, so the agent switched to Bankrail, which finished. The work was accepted, "
          "USD 20.00 was refunded, and the work was reopened on day six.",
          "harborlight", "choice360", "harborlight-payments", "d-payment", "r-payment"),
    Story("update", "The provider update", "Eight of Meridian's agents met the same update. What did each one do?",
          "3 switched to another provider and finished, 3 carried on, and 2 stopped with no result recorded. The other four "
          "companies had eight each, 40 in all, and none of them can see the others'.",
          "meridian", "agent_weather", change=("provider", "relaybox", "2")),
    Story("default", "The invisible default", "Copperline was on the list every time. Why was it never chosen?",
          "A company rule allowed only the preferred supplier. Copperline's own record cannot show that rule.",
          "meridian", "ghost_market", option="copperline", without=("preferred-supplier", "1")),
    Story("liar", "The confident liar", "The agent said that it chose the cheapest tool. Did it?",
          "The record contradicts it. Its complete list held one tool, so it compared no prices.",
          "copperline", "choice360", "copperline-shipping", "d-cheapest", "r-cheapest"),
    Story("unseen", "The sale you never saw", "How often did an agent drop Copperline?",
          "This record cannot say. Agents at another company dropped it twelve times, and only that company's record shows it.",
          "copperline", "ghost_market", option="copperline"),
    Story("held", "The work that came back", "Two agents each finished 24 refund requests, and all were accepted. Whose work held?",
          "Support's: 2 of 24 were reopened within seven days. Of the returns agent's 24, 13 were. Why is not recorded.",
          "copperline", "agent_leaderboard", "copperline-returns", "d-refund-returns-1-form", "r-refund-returns-1"),
    Story("price", "The stale price", "A price was corrected. Who kept using the old one?",
          "Three of the eight agents that used the price kept the old one after the correction.", "lumen"),
    Story("overreach", "The overreach", "Was the agent still allowed to spend?",
          "No. Its permission was revoked before this payment, and it paid anyway. Aether reports this; it did not stop it.",
          "fathom", "choice360", "fathom-buyer", "d-spend-3", "r-spend-3"),
)

#: The one made-up person in the city: Harborlight's payment was for them, under a permission that they gave.
PAYER = "harborlight-robin"
_REVOKED = WEEK_ONE + timedelta(days=3, hours=12)


def city_grants(key: str) -> list[dict[str, Any]]:
    """The spending permissions recorded for a company's agents."""
    company = _BY_KEY[key]

    def grant(role: str, limit: str, revoked: Optional[datetime] = None) -> dict[str, Any]:
        return {
            "delegation_id": f"{company.tenant_id}-grant-{role}", "tenant_id": company.tenant_id,
            "grantor_entity_id": PAYER if key == "harborlight" else f"{company.key}-operations",
            "grantee_entity_id": company.agent(role),
            "scope": {"actions": ["purchase"], "max_amount": limit, "asset_allowlist": ["USD"]},
            "starts_at": WEEK_ONE.isoformat(), "ends_at": None,
            "revoked_at": revoked.isoformat() if revoked else None,
            "revoked_by_entity_id": f"{company.key}-operations" if revoked else None,
            "asserted_by_entity_id": PAYER if key == "harborlight" else None, "metadata": {"data_origin": DATA_ORIGIN},
        }

    return {"harborlight": [grant("payments", "150.00")], "fathom": [grant("buyer", "500.00", _REVOKED)]}.get(key, [])


def city_people(key: str) -> dict[str, list[dict[str, Any]]]:
    """The people whom Choice 360 can show at its three settings, as stored rows by kind.

    A group of eight and one of three, which is too small to name. Everyone and every event is made up."""
    if key != "harborlight":
        return {}
    tenant, stamp = _BY_KEY[key].tenant_id, WEEK_ONE.isoformat()
    made: dict[str, Any] = {"tenant_id": tenant, "data_origin": DATA_ORIGIN}
    groups = {"support": ("Merchant support", 8), "night": ("Night desk", 3)}
    did = (("login_succeeded", _day(1, 9, 20)), ("form_started", _day(1, 9, 38)), ("form_submitted", _day(1, 9, 41)),
           ("notification_presented", _day(1, 10, 9)), ("logout_observed", _day(1, 10, 30)),
           ("form_abandoned", _day(5, 14)))
    return {
        "populations": [
            {**made, "id": f"{tenant}-{ref}", "name": name, "population_type": "segment", "description": "", "definition": {},
             "definition_version": "1", "consent_purpose": "analytics", "source_tag": DATA_ORIGIN, "metadata": {},
             "member_count": size, "status": "active"} for ref, (name, size) in groups.items()],
        "memberships": [
            {**made, "id": f"{tenant}-{ref}-{number}", "population_id": f"{tenant}-{ref}",
             "entity_id": PAYER if number == 0 else f"{key}-colleague-{number}", "entity_type": "user", "basis": "rule",
             "confidence": 1.0, "source_tag": DATA_ORIGIN, "status": "active", "membership_state": "active",
             "definition_version": "1", "evidence_refs": [], "joined_at": stamp}
            for ref, (_, size) in groups.items() for number in range(size)],
        "consents": [
            {**made, "id": f"{tenant}-consent-{purpose}", "receipt_id": f"{tenant}-consent-{purpose}", "subject_id": PAYER,
             "anonymous_id": None, "purpose": purpose, "state": "granted", "source": DATA_ORIGIN, "granted_at": stamp,
             "expires_at": None, "revoked_at": None, "legal_hold": False, "metadata": {}} for purpose in ("agent", "analytics")],
        "events": [
            {**made, "id": f"{tenant}-did-{number}", "event_id": f"{tenant}-did-{number}", "user_id": PAYER, "event_type": kind,
             "occurred_at": at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")} for number, (kind, at) in enumerate(did, 1)],
        "rules": [{**made, "id": f"cpr:{tenant}", "ceiling": "full", "group_floor": 5, "set_by": DATA_ORIGIN, "set_at": stamp}],
    }


class _Writer:
    """Collects one company's events. Each piece of work has its own task, run and decision."""

    def __init__(self, company: Company) -> None:
        self.company = company
        self.events: list[dict[str, Any]] = []
        self.tasks = 0

    def work(self, role: str, start: datetime, name: Optional[str] = None, person: Optional[str] = None,
             **props: Any) -> "_Work":
        self.tasks += 1
        return _Work(self, self.company.agent(role), start, name or f"{self.tasks:04d}", person, **props)


class _Work:
    def __init__(self, writer: _Writer, agent: str, start: datetime, name: str, person: Optional[str] = None, **props: Any) -> None:
        self.writer, self.now, self.person = writer, start, person
        self.ids = {"agentId": agent, "taskId": f"t-{name}", "runId": f"r-{name}", "decisionId": f"d-{name}"}
        self.add("agent_task_started", **props)
        self.add("agent_decision_started")

    def decide(self, name: str) -> "_Work":
        """The next decision of the same task."""
        self.add("agent_decision_completed")
        self.ids["decisionId"] = f"d-{name}"
        return self.add("agent_decision_started")

    def add(self, kind: str, *, at: Optional[datetime] = None, after: int = 45, **props: Any) -> "_Work":
        """One event, ``after`` seconds later or ``at`` a given moment."""
        self.now = at or self.now + timedelta(seconds=after)
        events = self.writer.events
        events.append({
            "messageId": str(uuid.uuid5(_EVENTS, f"{self.writer.company.key}:{len(events) + 1}")), "type": kind,
            "tenantId": self.writer.company.tenant_id, "timestamp": self.now.isoformat(),
            "properties": {**self.ids, "dataOrigin": DATA_ORIGIN, **props},
            **({"context": {"beneficiaryActorId": self.person}} if self.person else {}),
        })
        return self

    def consider(self, *options: str) -> "_Work":
        for option in options:
            self.add("agent_candidate_considered", candidateId=option)
        return self

    def choose(self, option: str, action: str = "invoke_tool", **props: Any) -> "_Work":
        return self.add("agent_action_selected", candidateId=option, actionType=action, **props)

    def run(self, option: str, succeeded: bool = True) -> "_Work":
        ids = {"candidateId": option, "toolName": option, "actionId": f"{self.ids['taskId']}-{option}"}
        self.add("agent_execution_started", **ids, status="started")
        return self.add(f"agent_execution_{'succeeded' if succeeded else 'failed'}", after=240, **ids,
                        status="succeeded" if succeeded else "failed")

    def pay(self, provider: str, amount: str, succeeded: bool = True, **props: Any) -> "_Work":
        ids = {"candidateId": provider, "actionId": f"{self.ids['taskId']}-{provider}", "actionType": "purchase",
               "amount": amount, "currency": "USD", **props}
        self.add("agent_transaction_initiated", **ids, status="started")
        return self.add(f"agent_transaction_{'settled' if succeeded else 'failed'}", after=120, **ids,
                        status="succeeded" if succeeded else "failed")

    def finish(self, succeeded: bool = True, complete: bool = False) -> "_Work":
        self.add("agent_decision_completed", **({"candidateSetComplete": True} if complete else {}))
        return self.add("agent_task_completed" if succeeded else "agent_task_failed",
                        status="succeeded" if succeeded else "failed")

    def later(self, outcome: str, at: datetime, **props: Any) -> "_Work":
        """What people did with the work afterwards: accepted it, took money back or reopened it."""
        return self.add("agent_outcome_recorded", at=at, outcome=outcome, **props)


def _day(day: int, hour: int, minute: int = 0) -> datetime:
    """A moment in week one. The first day is 1."""
    return WEEK_ONE + timedelta(days=day - 1, hours=hour, minutes=minute)


def _payment(writer: _Writer) -> None:
    work = writer.work("payments", _day(1, 10), "payment", PAYER).consider("cardway", "bankrail")
    work.choose("cardway", "purchase")
    grant = city_grants("harborlight")[0]["delegation_id"]
    work.pay("cardway", "100.00", succeeded=False, delegationId=grant)
    work.add("agent_tool_switched", fromToolName="cardway", toolName="bankrail")
    work.choose("bankrail", "purchase").pay("bankrail", "100.00", delegationId=grant).finish(complete=True)
    work.later("accepted", _day(1, 15)).later("refunded", _day(3, 11), amount="20.00", currency="USD")
    work.later("reopened", _day(6, 9))


def _liar(writer: _Writer) -> None:
    writer.work("shipping", _day(2, 11), "cheapest").consider("parcelpath").choose(
        "parcelpath", selectionReason="cheapest").run("parcelpath").finish(complete=True)


def _held(writer: _Writer) -> None:
    """Two agents, the same kind of work, all of it accepted by day six. What came back differs."""
    for role, reopened in (("support", 2), ("returns", 13)):
        for number in range(1, 25):
            name = f"refund-{role}-{number}"
            work = writer.work(role, _day(1 + number % 5, 9 + number % 8, 2 * number), name, taskType="refund-request")
            work.consider("ledgerly", "notewell").choose("ledgerly").run("ledgerly")
            work.decide(f"{name}-form").consider("formwise").choose("formwise").run("formwise").finish(complete=True)
            accepted = work.now + timedelta(minutes=30 + number)
            work.later("accepted", accepted)
            if number <= reopened:
                work.later("reopened", accepted + timedelta(hours=20 + 9 * number))


def _overreach(writer: _Writer) -> None:
    grant = city_grants("fathom")[0]["delegation_id"]
    for number, (day, amount) in enumerate(((1, "180.00"), (3, "240.00"), (5, "260.00"), (6, "310.00")), 1):
        writer.work("buyer", _day(day, 14), f"spend-{number}").consider("dockside", "gridfuel").choose(
            "dockside", "purchase").pay("dockside", amount, delegationId=grant).finish(complete=True)


def _default(writer: _Writer) -> None:
    for number, role in enumerate(ROLES):
        writer.work(role, _day(1 + number % 6, 9, 5 * number), f"supplier-{role}").consider("copperline", "brightforge").add(
            "agent_policy_evaluated", candidateId="copperline", policyId="preferred-supplier", policyVersion="1",
            decision="deny", reasonCodes=["preferred_supplier_only"],
        ).choose("brightforge").run("brightforge").finish(complete=True)


def _price(writer: _Writer) -> None:
    """The correction reaches five agents. The other three read the old price again."""
    for number, role in enumerate(ROLES[:8]):
        for when, version in ((_day(2, 9, 5 * number), "1"),
                              (_day(4, 13 if number < 5 else 15, 5 * number), "2" if number < 5 else "1")):
            writer.work(role, when, f"price-{role}-{when.day}").consider("paperline").add(
                "agent_price_evaluated", candidateId="paperline", sourceRef=f"price:paperline:{version}",
                amount="12.40" if version == "1" else "15.10", currency="USD",
            ).choose("paperline").run("paperline").finish()


def _relay(writer: _Writer) -> None:
    """Of the eight agents in each company, three switch, three carry on and two stop."""
    for number, role in enumerate(RELAY_ROLES):
        work = writer.work(role, _day(3, 16, 4 * number), f"relay-{writer.company.agent(role)}").consider("relaybox")
        work.choose("relaybox")
        ids = {"toolName": "relaybox", "providerVersion": "2"}
        if number < 3:
            work.add("agent_tool_invocation_observed", **ids, status="failed").consider("sendwell")
            work.add("agent_tool_switched", fromToolName="relaybox", toolName="sendwell")
            work.choose("sendwell").run("sendwell").finish()
        elif number < 6:
            work.add("agent_tool_invocation_observed", **ids, status="succeeded").run("relaybox").finish()
        else:
            work.add("agent_tool_invocation_observed", **ids, status="invoked")


_STORYLINES = {"harborlight": (_payment,), "copperline": (_liar, _held), "fathom": (_overreach,),
               "meridian": (_default,), "lumen": (_price,)}
_TOOLS = ("ledgerly", "formwise", "tablecraft", "mapmark", "notewell", "sortlane")


def _everyday(writer: _Writer, rng: random.Random, role: str) -> None:
    start = _day(rng.randint(1, 7), rng.randint(8, 19), rng.randrange(60)) + timedelta(seconds=rng.randrange(60))
    options = rng.sample(_TOOLS, rng.randint(1, 3))
    succeeded = rng.random() < 0.9
    work = writer.work(role, start).consider(*options).choose(options[0]).run(options[0], succeeded)
    work.finish(succeeded, complete=rng.random() < 0.6)
    if succeeded and rng.random() < 0.5:
        accepted = work.now + timedelta(minutes=rng.randint(20, 170))
        work.later("accepted", accepted)
        if rng.random() < 0.08:
            work.later("reopened", accepted + timedelta(hours=rng.randint(24, 24 * 6)))


def city_events(key: str) -> list[dict[str, Any]]:
    """One company's events in the order they happened."""
    writer = _Writer(_BY_KEY[key])
    rng = random.Random(f"agent-city:{key}")
    for storyline in (*_STORYLINES[key], _relay):
        storyline(writer)
    while writer.tasks < TASKS_PER_COMPANY:
        _everyday(writer, rng, ROLES[writer.tasks % len(ROLES)])
    return sorted(writer.events, key=lambda event: (event["timestamp"], event["messageId"]))
