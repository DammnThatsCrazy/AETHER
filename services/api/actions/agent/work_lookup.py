"""From a payment, task, person, agent, model or run to the runs behind it, by exact reference only.

Every page and tool that starts from an effect or a person asks here, so the same caller gets the same facts,
evidence and gaps whichever way it came in. Nothing is matched by name, time or likeness: a fact that names no run
is counted as a gap. A run of one agent in one deployment is one entry; a parent and the child it started are two.

A person is tied to a run only by the run's own facts (:func:`decision_assignment`). A caller that may not read
people is told ``withheld`` for every run alike, and cannot look anything up by person.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Optional

from actions.agent.behavior_read_model import GRANT_READ_PAGE, SILVER_TABLE, load_grant_history, resolve_runtime_ref
from intelligence.agent_behavior.assignment import decision_assignment
from intelligence.agent_behavior.facts import AgentFact, fact_order, normalize_rows
from intelligence.agent_behavior.read_models import decision_parts, distinct_actions
from intelligence.agent_behavior.work_scope import action_keys
from shared.temporal.instant import coerce_utc_lenient

#: What a question can start from, and the recorded references that answer it.
BY: dict[str, tuple[str, ...]] = {
    "run": ("run_id",),
    "task": ("task_ref",),
    "action": ("action_ref",),
    "event": ("source_event_id",),
    "object": ("object_id", "resource_ref"),            # an order, a post, an incident
    "payment": ("payment_intent_ref", "settlement_event_ref"),
    "agent": ("agent_id",),
    "model": ("model_id",),
    "person": ("principal_id", "delegation_id"),
}
#: References that stand for one piece of work, so that several runs for one of them need a choice.
_ONE_PIECE = frozenset({"run", "action", "event", "payment"})
MAX_RUNS = 20
PAGE = 1000
MAX_PAGES = 20

_ENDS = {"agent_execution_succeeded": "succeeded", "agent_task_completed": "succeeded", "agent_execution_failed": "failed",
         "agent_task_failed": "failed", "agent_execution_aborted": "aborted", "agent_execution_started": "started",
         "agent_task_started": "started"}
_MONEY = {"agent_transaction_settled": "settled", "agent_transaction_failed": "failed",
          "agent_transaction_authorized": "authorized", "agent_transaction_initiated": "initiated"}

RunKey = tuple[str, str, str]


def _key(fact: AgentFact) -> RunKey:
    return fact.run_id or "", fact.agent_ref or "", fact.deployment_id or ""


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _one(found: set[str]) -> str:
    return found.pop() if len(found) == 1 else "mixed" if found else "not_recorded"


def _people(assignment: dict[str, Any], show: bool) -> dict[str, Any]:
    if not show:
        return {"person": {"ref": None, "state": "withheld"}, "on_behalf_of": {"ref": None, "state": "withheld"}, "purpose": None}
    ref, party = assignment["person"]["value"], assignment["represented"]["value"]
    return {"person": {"ref": ref, "state": {"bound": "known", "ambiguous": "ambiguous"}.get(assignment["state"], "unknown")},
            "on_behalf_of": {"ref": party, "state": "known" if party else "unknown"},
            "purpose": assignment["purpose"]["value"]}


def describe_run(facts: list[AgentFact], grants: Iterable[dict[str, Any]], *, show_people: bool) -> dict[str, Any]:
    """What one run's own facts say. That it ran, that it was allowed, that money moved and that the result was
    accepted are four answers, and none is read from another."""
    facts = sorted(facts, key=fact_order)
    assignment = decision_assignment(facts, facts, grants)
    money = [f for f in facts if f.event_type in _MONEY]
    effects = distinct_actions(money, action_keys(facts))
    ended = [f for f in facts if f.event_type in _ENDS]
    later = decision_parts(facts)["later"]
    people = _people(assignment, show_people)

    def seen(name: str) -> list[str]:
        return list(dict.fromkeys(value for f in facts if (value := getattr(f, name))))

    gaps = {"unknown": ["person_not_recorded"], "ambiguous": ["several_people_named"]}.get(people["person"]["state"], [])
    if not ended:
        gaps.append("ending_not_recorded")
    if any(f.amount is None for f in effects):
        gaps.append("amount_not_recorded")
    return {
        "run_id": facts[0].run_id, "agent_ref": facts[0].agent_ref, "deployment_id": facts[0].deployment_id,
        "parent_run_id": next(iter(seen("parent_run_id")), None),
        "tasks": seen("task_ref"), "decisions": seen("decision_ref"), "actions": seen("action_ref"), "copies": seen("instance_ref"),
        "models": [{"model": model, "version": version} for model, version in dict.fromkeys(
            (f.model_id, _version(f)) for f in facts if f.model_id)],
        "started_at": facts[0].occurred_at, "last_at": facts[-1].occurred_at,
        **people,
        "states": {
            "invocation": _ENDS[ended[-1].event_type] if ended else "not_recorded",
            "authority": assignment["grant"]["state"],
            "settlement": _one({_MONEY[f.event_type] for f in effects}),
            "outcome": later[-1]["outcome"] if later else "not_recorded",
        },
        "effects": [{"action_ref": f.action_ref, "object": f.object_ref, "amount": None if f.amount is None else str(f.amount),
                     "currency": f.currency, "status": _MONEY[f.event_type], "at": f.occurred_at, "evidence": f.event_id}
                    for f in effects],
        "evidence": [f.event_id for f in facts],
        "gaps": gaps,
    }


def _version(fact: AgentFact) -> Optional[str]:
    said = fact.attr("modelVersion", "model_version")
    return said if isinstance(said, str) and said else None


async def _grants_by(tenant_id: str, person: str) -> list[str]:
    """The references of every grant this person gave, ended ones included."""
    from repositories.repos import DelegationRepository

    repo, rows = DelegationRepository(), []
    while True:
        page = await repo.find_many({"tenant_id": tenant_id, "grantor_entity_id": person}, limit=GRANT_READ_PAGE, offset=len(rows))
        rows += page
        if len(page) < GRANT_READ_PAGE:
            return sorted({str(row["delegation_id"]) for row in rows if row.get("tenant_id") == tenant_id and row.get("delegation_id")})


async def _canonical(tenant_id: str, agents: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """The one Agent that an admin bound each of these to. A reference bound to several is bound to none."""
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    rows = await AgentDeploymentIdentityBindingRepository().find_many_in(
        tenant_id, "source_agent_ref", {agent for agent, _ in agents}, each=PAGE)
    found: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        if row.get("status") == "active" and row.get("binding_authority") == "tenant_admin_explicit":
            found.setdefault((str(row["source_agent_ref"]), str(row.get("source_deployment_id"))), set()).add(
                str(row["canonical_agent_entity_id"]))
    return {key: next(iter(ids)) for key, ids in found.items() if len(ids) == 1}


async def _seeds(analytics: Any, tenant_id: str, wanted: dict[str, Any], before: Optional[datetime]) -> tuple[list[AgentFact], bool, bool]:
    """The newest facts that carry one of the wanted references, and whether older ones were left unread;
    last, whether some of one very full moment were."""
    found, more, unread = {}, False, False
    oldest: Optional[datetime] = None
    for column, value in wanted.items():
        rows, cursor, cut = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, column: value}, limit=PAGE, before=before)
        # A page that is all one moment is read on, because the next page of runs starts before that moment.
        for _ in range(MAX_PAGES - 1):
            if not cut or coerce_utc_lenient(rows[0]["occurred_at"]) != coerce_utc_lenient(rows[-1]["occurred_at"]):
                break
            page, cursor, cut = await analytics.query_silver_page(
                SILVER_TABLE, {"tenant_id": tenant_id, column: value}, limit=PAGE, before=before, cursor=cursor)
            rows = [*rows, *page]
        found.update({fact.event_id: fact for fact in normalize_rows(rows, tenant_id)})
        if cut:
            # Others of the oldest moment may be unread, so the list ends just after it.
            edge = coerce_utc_lenient(rows[-1]["occurred_at"])
            more, oldest = True, max(edge, oldest) if oldest else edge
            unread = unread or edge == coerce_utc_lenient(rows[0]["occurred_at"])
    facts = sorted(found.values(), key=fact_order, reverse=True)
    newer = [f for f in facts if oldest is None or coerce_utc_lenient(f.occurred_at) > oldest]
    return newer or facts, more, unread


async def _run_facts(analytics: Any, tenant_id: str, runs: list[str]) -> tuple[dict[RunKey, list[AgentFact]], set[str], bool]:
    """Each run's facts, the facts that named only a trace, and whether a run was too long to read whole."""
    rows: list[dict[str, Any]] = []
    cursor, more = None, bool(runs)
    for _ in range(MAX_PAGES):
        if not more:
            break
        page, cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id, "run_id": runs}, limit=PAGE, cursor=cursor)
        rows += page
    found: dict[RunKey, list[AgentFact]] = {}
    for fact in normalize_rows(rows, tenant_id):
        found.setdefault(_key(fact), []).append(fact)
    return found, {str(row.get("source_event_id")) for row in rows if row.get("run_correlation_source") == "trace_id"}, more


async def find_work(tenant_id: str, by: str, ref: str, *, show_people: bool, version: Optional[str] = None,
                    before: Optional[str] = None, analytics: Any = None) -> dict[str, Any]:
    """The runs behind one reference, newest first.

    ``state``: ``found``, ``ambiguous`` (several runs for what should be one piece of work), ``partial`` (the
    reference is on record but no run can be named, or not all could be read yet) or ``not_found``. A long list goes on
    with ``before=next_before``; each run is listed once, where its newest matching fact stands."""
    if by not in BY:
        raise ValueError(f"start from one of: {', '.join(BY)}")
    if by == "person" and not show_people:
        raise PermissionError("the caller may not read people")
    if version is not None and by != "model":
        raise ValueError("a version narrows a model only")
    until = coerce_utc_lenient(before) if before else None
    if before and until is None:
        raise ValueError("before must be an ISO-8601 instant")
    if analytics is None:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        analytics = AnalyticsRepository(get_cache())

    answer: dict[str, Any] = {"found_by": {"by": by, "ref": ref, **({"version": version} if version else {})},
                              "state": "not_found", "runs": [], "gaps": [], "next_before": None}
    wanted: dict[str, Any] = dict.fromkeys(BY[by], ref)
    deployments: Optional[set[str]] = None
    if by == "person":
        wanted["delegation_id"] = await _grants_by(tenant_id, ref)
        if not wanted["delegation_id"]:
            del wanted["delegation_id"]
    elif by == "agent":
        runtime_ref, basis, deployments = await resolve_runtime_ref(tenant_id, ref)
        if runtime_ref is None:
            return {**answer, "state": "partial", "gaps": [{"kind": basis, "count": 1}]}
        wanted = {"agent_id": runtime_ref}

    def matches(fact: AgentFact) -> bool:
        named = {"run_id": fact.run_id, "task_ref": fact.task_ref, "action_ref": fact.action_ref, "source_event_id": fact.event_id,
                 "agent_id": fact.agent_ref, "model_id": fact.model_id, "principal_id": fact.principal_id,
                 "delegation_id": fact.delegation_id, "object_id": fact.object_id, "resource_ref": fact.resource_ref}
        # A payment's own references are not part of a fact, so the rows found by them are remembered instead.
        return fact.event_id in seeded or any(
            named.get(column) is not None and named[column] in (value if isinstance(value, list) else (value,))
            for column, value in wanted.items())

    seeds, more, unread = await _seeds(analytics, tenant_id, wanted, until)
    reached = seeds[-1].occurred_at if seeds else None     # how far back was read, whatever the narrowing below keeps
    seeds = [f for f in seeds if deployments is None or f.deployment_id in deployments]
    gaps: dict[str, int] = {}
    if version is not None:
        gaps["calls_without_a_version"] = sum(_version(f) is None for f in seeds)
        seeds = [f for f in seeds if _version(f) == version]
    gaps["facts_without_a_run"] = sum(not f.run_id for f in seeds)
    seeded = {f.event_id for f in seeds}

    keys = dict.fromkeys(_key(f) for f in seeds if f.run_id)
    facts, traced, cut = (await _run_facts(analytics, tenant_id, sorted({key[0] for key in keys}))) if keys else ({}, set(), False)
    entries = []
    for key in keys:
        # A run that also has a newer matching fact was listed on an earlier page.
        matched = [f for f in facts.get(key, []) if matches(f) and (version is None or _version(f) == version)]
        if matched and (until is None or coerce_utc_lenient(matched[-1].occurred_at) < until):
            entries.append((matched[-1].occurred_at, key, [f.event_id for f in matched]))
    entries.sort(key=lambda entry: coerce_utc_lenient(entry[0]), reverse=True)
    if len(entries) > MAX_RUNS:
        # All runs of the last moment are shown, so that the next page can start before it.
        last = entries[MAX_RUNS - 1][0]
        entries, more = [e for n, e in enumerate(entries) if n < MAX_RUNS or e[0] == last], more or entries[-1][0] != last
    if more:
        oldest = entries[-1][0] if entries else reached
        answer["next_before"] = _iso(coerce_utc_lenient(oldest)) if oldest else None

    bound = await _canonical(tenant_id, {(key[1], key[2]) for _, key, _ in entries}) if entries else {}
    history: dict[tuple[str, Optional[str]], list[dict[str, Any]]] = {}
    for _, key, matched in entries:
        who = key[1], bound.get((key[1], key[2]))
        if who not in history:
            history[who] = await load_grant_history(tenant_id, *who)
        run = describe_run(facts[key], history[who], show_people=show_people)
        if by == "person" and run["person"]["ref"] != ref:
            continue
        if not traced.isdisjoint(run["evidence"]):
            run["gaps"].append("run_named_by_its_trace")     # the source gave no run, only the trace it was in
        answer["runs"].append({**run, "matched": matched})
    if unread:
        gaps["moment_not_read_whole"] = 1
    if cut:
        gaps["runs_not_read_whole"] = 1
    answer["gaps"] = [{"kind": kind, "count": count} for kind, count in gaps.items() if count]
    if by in _ONE_PIECE and len(answer["runs"]) > 1:
        answer["state"] = "ambiguous"
    elif answer["runs"]:
        answer["state"] = "partial" if cut or unread else "found"
    elif answer["next_before"] or (seeds and by != "person"):
        answer["state"] = "partial"
    return answer
