"""``GET /v1/agent-city``: one made-up company's two weeks, for its own visitor.

It reads the caller's own stored facts, like every other screen. Another tenant's facts
are never read, and a tenant that the city's seed did not make finds nothing here.
"""
from __future__ import annotations

from typing import Any, Iterable

from fastapi import APIRouter, HTTPException, Request

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from governance.demo_seed.agent_city import COMPANIES, DATA_ORIGIN, END, STORIES, WEEK_ONE, WEEK_TWO, Company
from governance.demo_seed.agent_city_seeder import FACTS, email_for

router = APIRouter(prefix="/v1/agent-city", tags=["Agent city"])

_ENDS = {"agent_task_completed": "succeeded", "agent_task_failed": "failed"}


def _tasks(facts: Iterable[Any]) -> list[dict[str, Any]]:
    """Each task from the facts that name it. One without an end says ``no_result``."""
    tasks: dict[str, dict[str, Any]] = {}
    for fact in facts:          # in the order they happened
        if fact.event_type == "agent_task_started":
            tasks[fact.task_ref] = {"ref": fact.task_ref, "agent": fact.agent_ref, "started_at": fact.occurred_at,
                                    "ended_at": None, "state": "no_result", "reopened_at": None}
        task = tasks.get(fact.task_ref)
        if task is None:
            continue
        if fact.event_type in _ENDS:
            task.update(ended_at=fact.occurred_at, state=_ENDS[fact.event_type])
        elif fact.event_type == "agent_outcome_recorded" and fact.outcome == "reopened":
            task["reopened_at"] = fact.occurred_at
    return list(tasks.values())


def _stories(company: Company) -> list[dict[str, Any]]:
    """The storylines whose screen this deployment can open."""
    telemetry = settings.external_agent_telemetry
    if not (settings.choice360.enabled and (telemetry.enabled or telemetry.registry_enabled)):
        return []
    return [{"key": story.key, "title": story.title, "question": story.question, "answer": story.answer,
             "decision": {"ref": story.decision_id, "agent": story.agent_ref, "run": story.run_id} if story.decision_id else None,
             "ghosts": {"option": story.option} if story.option else None,
             "weather": dict(zip(("kind", "name", "version"), story.change)) if story.change else None,
             "worlds": {"change": "rule", **dict(zip(("rule", "version"), story.without))} if story.without else None,
             "leaderboard": story.lens == "agent_leaderboard"}
            for story in STORIES if story.lens in ("choice360", "ghost_market", "agent_weather", "agent_leaderboard") and story.company == company.key]


@router.get("")
async def read_city(request: Request) -> dict[str, Any]:
    from dependencies.providers import get_cache
    from intelligence.agent_behavior.facts import normalize_rows
    from repositories.repos import AdminRepository, AnalyticsRepository

    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    company = next((company for company in COMPANIES if company.tenant_id == tenant_id), None)
    tenant = await AdminRepository().find_by_id(tenant_id) if company else None
    if company is None or tenant is None or tenant.get("data_origin") != DATA_ORIGIN:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    analytics, rows, cursor, more = AnalyticsRepository(get_cache()), [], None, True
    while more:
        page, cursor, more = await analytics.query_silver_page(FACTS, {"tenant_id": tenant_id}, limit=1000, cursor=cursor)
        rows.extend(page)
    tasks = _tasks(normalize_rows(rows, tenant_id))
    return {
        "synthetic": True, "company": company.name,
        "companies": [{"name": other.name, "sign_in": email_for(other), "current": other is company} for other in COMPANIES],
        "window": {"start": WEEK_ONE.isoformat(), "second_week": WEEK_TWO.isoformat(), "end": END.isoformat()},
        "agents": sorted({task["agent"] for task in tasks}),
        "tasks": tasks, "stories": _stories(company),
    }
