"""Choice 360: explain one agent decision.

``GET /v1/choice360/decisions/{decision_ref}?agent=&run=&as_of=&people=``
``GET`` and ``PUT /v1/choice360/people``: how far the tenant lets it show people.

* With ``agent``, a tracked agent's decision. Needs ``agent:manage``, like the
  agent behavior routes. An id used by several runs asks for ``run``.
* Without ``agent``, a decision in a session file the caller imported. Only
  that signed-in person can read it: never a connected agent, an API key or
  someone else.

``people`` is ``groups``, ``work_only`` (the default) or ``full``. The caller can ask
for less than the tenant's ceiling and never for more (see ``people.py``). A person
the caller may not read is ``withheld``, before anything is counted. A session file
is read only by the person it is about, so there is nothing to choose. Mounted only when ``CHOICE360_ENABLED`` is true.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from governance.security.access_control import access_control
from governance.security.audit_ledger import audit_ledger
from governance.security.request_context import tenant_actor
from intelligence.agent_choice import people as people_rule
from intelligence.agent_choice.decisions import session_decision, tracked_decision
from intelligence.agent_choice.runs import read_run
from shared.auth.auth import signed_in_person
from shared.logger.logger import get_logger

logger = get_logger("aether.choice360")
router = APIRouter(prefix="/v1/choice360", tags=["Choice 360"])

_SESSION_DECISION = re.compile(r"([0-9a-f]{32})-[0-9]{1,9}")


People = Literal["groups", "work_only", "full"]


class PeopleRuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ceiling: People
    group_floor: int = Field(ge=people_rule.MIN_GROUP, le=10_000)


def refuse(status: int, code: str, **more: Any) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, **more})


async def people_rules_or_refuse(tenant_id: str) -> people_rule.PeopleRules:
    try:
        return await people_rule.people_rules(tenant_id)
    except Exception as error:  # noqa: BLE001 - an unread rule must not become a wider one
        logger.warning("choice360 people rule unavailable (%s)", type(error).__name__)
        raise refuse(503, "people_rule_unavailable") from error


async def _log(request: Request, event_type: str, *, resource_id: str, action: str, metadata: dict[str, Any],
               outcome: Literal["allowed", "failed"] = "allowed") -> None:
    """Record it, or refuse: what is not logged does not happen."""
    actor = tenant_actor(request)
    try:
        await audit_ledger.record(
            actor_id=actor.actor_id, actor_type=actor.actor_type, event_type=event_type, resource_type="choice360_people",
            action=action, outcome=outcome, tenant_id=actor.tenant_id, resource_id=resource_id,
            ip_address=actor.ip_address, user_agent=actor.user_agent, metadata=metadata)
    except Exception as error:  # noqa: BLE001
        logger.warning("choice360 could not write its audit entry (%s)", type(error).__name__)
        raise refuse(503, "people_log_unavailable") from error


async def may_read_people(request: Request, decision_ref: str) -> bool:
    """Whether the caller's own role may read identities in this tenant."""
    actor = tenant_actor(request)
    decision = await access_control.evaluate(
        actor_id=actor.actor_id, actor_type=actor.actor_type, roles=actor.roles, domain="profile", action="read",
        actor_tenant=actor.tenant_id, target_tenant=actor.tenant_id, resource_type="choice360_person",
        resource_id=decision_ref, ip_address=actor.ip_address, user_agent=actor.user_agent)
    return decision.allowed


async def _from_session(request: Request, decision_ref: str, as_of: Optional[datetime]) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    named = _SESSION_DECISION.fullmatch(decision_ref)
    if named is None:
        raise refuse(422, "decision_ref_invalid")
    row = None
    if settings.agent_session_import.enabled:
        row = await AgentSessionStore().get(tenant_id, person_id, named[1], now=datetime.now(timezone.utc))
    run = read_run(row, as_of=as_of) if row is not None else None
    decision = session_decision(run, decision_ref) if run else None
    if decision is None:
        raise refuse(404, "not_found")
    return {"decision": decision, "source_truncated": False, "arrivals": run["knowledge"]["arrivals"]}


async def _from_agent(
    request: Request, decision_ref: str, agent_ref: str, run_id: Optional[str], as_of: Optional[datetime],
    asked: Optional[People],
) -> dict[str, Any]:
    from actions.agent.behavior_read_model import load_decision_detail

    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    if as_of is not None:
        # The agent's facts do not say when Aether learned them.
        raise refuse(422, "as_of_not_supported")
    telemetry = settings.external_agent_telemetry
    if not (telemetry.enabled or telemetry.registry_enabled):
        raise refuse(404, "not_found")
    rules = await people_rules_or_refuse(tenant_id)
    try:
        people = people_rule.settle(asked, rules)
    except people_rule.AboveCeiling as error:
        raise refuse(403, "people_above_ceiling", people_ceiling=rules.ceiling) from error
    if people == "full" and signed_in_person(request.state.tenant) is None:
        raise refuse(403, "person_required")
    detail, truncated = await load_decision_detail(tenant_id, agent_ref, decision_ref, run_id=run_id)
    if detail is None:
        raise refuse(404, "not_found")
    if people == "full":
        await _log(request, "choice360.people_full_read", resource_id=decision_ref, action="read", metadata={"agent": agent_ref})
    may_read = people != "groups" and await may_read_people(request, decision_ref)
    decision = tracked_decision(detail, show_people=may_read)
    group = journey = None
    if detail["envelope"] is not None and people != "work_only":
        person = ((detail["responsibility"] or {}).get("beneficiary_actor") or {}).get("value")
        if people == "groups":
            group = await people_rule.person_group(tenant_id, person, rules.group_floor)
        else:
            journey = await people_rule.person_journey(
                tenant_id, person, may_read=may_read, own_grant=detail["own_grant"], decided_at=decision["decided_at"])
    return {"decision": decision, "source_truncated": truncated, "arrivals": [],
            "people": people, "people_ceiling": rules.ceiling, "group": group, "journey": journey,
            "can_seal": decision["state"] == "available" and request.state.tenant.has_permission("write")
                        and signed_in_person(request.state.tenant) is not None}


@router.get("/decisions/{decision_ref}")
async def read_decision(
    decision_ref: Annotated[str, Path(min_length=1, max_length=256)],
    request: Request,
    agent: Annotated[Optional[str], Query(min_length=1, max_length=256)] = None,
    run: Annotated[Optional[str], Query(min_length=1, max_length=256)] = None,
    as_of: Annotated[Optional[AwareDatetime], Query()] = None,
    people: Annotated[Optional[People], Query()] = None,
) -> dict[str, Any]:
    if agent is None:
        if people is not None:
            raise refuse(422, "people_not_supported")
        found = {**await _from_session(request, decision_ref, as_of),
                 "people": "work_only", "people_ceiling": None, "group": None, "journey": None, "can_seal": False}
    else:
        found = await _from_agent(request, decision_ref, agent, run, as_of, people)
    # Nothing here was checked by Aether: a session file or an agent's own reports say it.
    return {**found, "trust": "reported_not_verified"}


def _rule_answer(request: Request, rules: people_rule.PeopleRules) -> dict[str, Any]:
    return {"ceiling": rules.ceiling, "group_floor": rules.group_floor,
            "can_change": request.state.tenant.has_permission("consent:manage")
                          and signed_in_person(request.state.tenant) is not None}


@router.get("/people")
async def read_people_rule(request: Request) -> dict[str, Any]:
    require_permission(request, "read")
    return _rule_answer(request, await people_rules_or_refuse(active_tenant_id(request)))


@router.put("/people")
async def change_people_rule(request: Request, body: PeopleRuleBody) -> dict[str, Any]:
    """An admin sets how far Choice 360 may show people. Logged first, so that no change goes unrecorded."""
    tenant_id = active_tenant_id(request)
    require_permission(request, "consent:manage")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    rules = people_rule.PeopleRules(body.ceiling, body.group_floor)
    change = {"resource_id": tenant_id, "action": "update", "metadata": {"ceiling": rules.ceiling, "group_floor": rules.group_floor}}
    await _log(request, "choice360.people_rule_changed", **change)
    try:
        await people_rule.save_people_rules(tenant_id, rules, actor_id=person_id)
    except Exception as error:  # noqa: BLE001 - the entry above says that it was allowed, so say that it was not done
        logger.warning("choice360 people rule not saved (%s)", type(error).__name__)
        await _log(request, "choice360.people_rule_changed", outcome="failed", **change)
        raise refuse(503, "people_rule_not_saved") from error
    return _rule_answer(request, rules)
