"""From one event to everything stored that was made from it, and whether each part has caught up.

``config/agent_derived_records.yaml`` lists every table that holds something made from agents' events, how it
catches up after a late or corrected event, and which of them are looked up here. Views such as Choice 360's
patterns are not stored: they read the events again each time, so nothing of them can be behind.

Each part is ``current``, ``waiting`` (its own job or command has not read the event yet), ``deleted`` (the day was
deleted and is not made again) or ``sealed`` (a case file, which never changes).
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from actions.agent.behavior_read_model import SILVER_TABLE
from actions.agent.work_lookup import _canonical
from intelligence.agent_behavior.facts import AgentFact, normalize_rows
from shared.logger.logger import get_logger
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.agent.event_effects")
_PAGE = 200

Part = dict[str, Any]


async def _conversions(tenant_id: str, fact: AgentFact, agents: list[str]) -> Optional[Part]:
    from journeys.measurement.repositories.conversion_repo import ConversionRepository

    rows = await ConversionRepository().list_by_source_events(tenant_id, [fact.event_id])
    return {"ids": sorted(str(row["conversion_id"]) for row in rows), "state": "current"} if rows else None


async def _daily_snapshot(tenant_id: str, fact: AgentFact, agents: list[str]) -> Optional[Part]:
    from intelligence.agent_behavior.scheduler import facts_by_day
    from intelligence.agent_behavior.snapshot_store import BehaviorSnapshotRepository

    at, repo = coerce_utc_lenient(fact.occurred_at), BehaviorSnapshotRepository()
    if at is None or not fact.agent_ref:
        return None
    gone = await repo.deleted_before(tenant_id, fact.agent_ref)
    for row in await repo._stored(tenant_id, fact.agent_ref):
        start, end = coerce_utc_lenient(row["window_start"]), coerce_utc_lenient(row["window_end"])
        if start is not None and end is not None and start <= at < end:
            held = await facts_by_day(tenant_id, fact.agent_ref, (row["window_start"], row["window_end"]))
            return {"ids": [row["id"]], "state": "current" if row.get("facts_seen") == held.get(row["window_start"], 0) else "waiting"}
    return {"ids": [], "state": "deleted" if gone is not None and at < gone else "waiting"}


async def _findings(tenant_id: str, fact: AgentFact, agents: list[str]) -> Optional[Part]:
    from intelligence.risk360.agent_behavior_signals import evidence_events, is_superseded
    from intelligence.risk360.store import RiskSignalRepository

    repo, citing = RiskSignalRepository(), []
    for agent in agents:
        offset = 0
        while True:
            page = await repo.list_scoped(tenant_id, {"subject_kind": "agent", "subject_id": agent}, limit=_PAGE, offset=offset)
            citing += [row for row in page if fact.event_id in evidence_events(row)]
            offset += len(page)
            if len(page) < _PAGE:
                break
    return {"ids": sorted({row["signal_id"] for row in citing}),
            "state": "waiting" if any(map(is_superseded, citing)) else "current"} if citing else None


async def _lineage_run(tenant_id: str, fact: AgentFact, agents: list[str]) -> Optional[Part]:
    from actions.agent_lineage.service import get_service

    if not fact.run_id:
        return None
    known = await (await get_service()).repo.runs(tenant_id, [fact.run_id])
    return {"ids": sorted(known), "state": "current" if known else "waiting"}


async def _case_files(tenant_id: str, fact: AgentFact, agents: list[str]) -> Optional[Part]:
    from intelligence.agent_choice import case_files

    files = [row for agent in agents for row in await case_files._all(
        case_files.CaseFileRepository(), {"tenant_id": tenant_id, "agent_ref": agent})]
    citing = sorted(row["id"] for row in files if fact.event_id in case_files._texts(case_files.content_of(row)))
    return {"ids": citing, "state": "sealed"} if citing else None


LOOKUPS: dict[str, Callable[[str, AgentFact, list[str]], Awaitable[Optional[Part]]]] = {
    "canonical_conversions": _conversions,
    "agent_behavior_snapshots": _daily_snapshot,
    "agent_lineage_runs": _lineage_run,
    "risk_signals": _findings,
    "agent_case_files": _case_files,
}


async def made_from(tenant_id: str, event_id: str) -> dict[str, Any]:
    """``state`` is ``found``, ``partial`` (a store in ``not_read`` could not be read) or ``not_found``, which is
    also the answer for another workspace's event."""
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    rows, _, _ = await AnalyticsRepository(get_cache()).query_silver_page(
        SILVER_TABLE, {"tenant_id": tenant_id, "source_event_id": event_id}, limit=1)
    facts = normalize_rows(rows, tenant_id)
    answer: dict[str, Any] = {"event_id": event_id, "state": "found" if facts else "not_found", "parts": [], "not_read": []}
    if not facts:
        return answer
    [fact] = facts
    answer["parts"].append({"store": SILVER_TABLE, "ids": [fact.event_id], "state": "current"})
    agents = [fact.agent_ref] if fact.agent_ref else []
    bound = await _canonical(tenant_id, {(fact.agent_ref or "", fact.deployment_id or "")})
    agents += [agent for agent in bound.values() if agent not in agents]
    for store, look in LOOKUPS.items():
        try:
            part = await look(tenant_id, fact, agents)
        except Exception as error:  # noqa: BLE001 - one store that is down must not hide the others, or pass as empty
            logger.warning("event effects: %s could not be read (%s)", store, type(error).__name__)
            answer["not_read"].append(store)
            answer["state"] = "partial"
            continue
        if part is not None:
            answer["parts"].append({"store": store, **part})
    return answer
