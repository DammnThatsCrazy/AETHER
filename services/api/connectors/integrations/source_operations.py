"""What happens after a source delivered: recovery, corrections, withdrawals, impact and history.

``source_inventory`` answers which sources a workspace has. This module answers
what an operator asks next, for one workspace:

* :func:`recovery` - work that is being repeated or is stuck, over every path
  that can repeat it: jobs, the event outbox, provider syncs, the agent graph.
* :func:`corrections` - what sources corrected, and whether the graph still
  shows a replaced report.
* :func:`withdrawals` - how far the clean-up after withdrawn rights has come.
* :func:`impact` - how many semantic facts and graph records rest on the newest
  events of each source.
* :func:`capture` and :func:`inventory_as_of` - the inventory of an earlier day.

Everything except :func:`capture` only reads. Nothing here starts, repairs or
retries work. A part that cannot be read is ``unavailable`` with no numbers, so
it never looks like "nothing to do". Error texts, subjects and payloads stay out.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

from repositories.repos import BaseRepository
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.integrations.source_operations")

#: Jobs that process stored evidence again or repair what was made from it.
RECOVERY_JOBS = (
    "ingestion.replay", "provider.raw_replay", "semantic.replay", "import.replay", "identity.projection_restatement",
    "consent.erasure", "graph.history_parity", "graph.history_checkpoint", "measurement.source_classification_repair",
)
MAX_ROWS = 500
SNAPSHOT_KEEP = timedelta(days=400)
SNAPSHOT_TICK_S = 3600.0


async def _part(name: str, read: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    try:
        return {"status": "read", **await read()}
    except Exception as exc:  # noqa: BLE001 - one part never hides the others
        metrics.increment("source_operations_unavailable_total", labels={"part": name})
        logger.warning("source operations could not read %s: %s", name, type(exc).__name__)
        return {"status": "unavailable"}


def _count(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for row in rows:
        key = str(getattr(row.get(field), "value", row.get(field)) or "unknown")
        found[key] = found.get(key, 0) + 1
    return dict(sorted(found.items()))


# -- Recovery ---------------------------------------------------------------------------------------------------------


async def _jobs(tenant: str) -> dict[str, Any]:
    from repositories.jobs_repo import get_jobs_repository

    jobs, types, complete = get_jobs_repository(), {}, True
    for job_type in RECOVERY_JOBS:
        rows = await jobs.list_jobs(tenant, job_type=job_type, limit=MAX_ROWS + 1)
        complete = complete and len(rows) <= MAX_ROWS
        if rows:
            newest = rows[0]
            types[job_type] = {"by_state": _count(rows[:MAX_ROWS], "status"), "newest": {
                "job_id": newest.get("id"), "state": newest.get("status"), "attempts": newest.get("attempts"),
                "created_at": str(newest.get("created_at") or "") or None}}
    return {"types": types, "complete": complete}


async def _outbox(tenant: str) -> dict[str, Any]:
    from repositories.repos import _IN_MEMORY_STORES, get_pool

    pool = await get_pool()
    if pool is None:
        rows = [row for row in _IN_MEMORY_STORES.get("event_outbox", {}).values() if row.get("tenant_id") == tenant]
        states, waiting = _count(rows, "status"), [
            row["created_at"] for row in rows if row.get("status") not in ("published", "dead_letter")
            and row.get("created_at")]
        oldest = min(map(str, waiting), default=None)
    else:
        rows = await pool.fetch(
            "SELECT status, count(*) AS n, min(created_at) AS oldest FROM event_outbox WHERE tenant_id = $1 "
            "GROUP BY status ORDER BY status", tenant)
        states = {row["status"]: row["n"] for row in rows}
        times = [row["oldest"] for row in rows if row["status"] not in ("published", "dead_letter")]
        oldest = min(times).isoformat() if times else None
    return {"by_state": states, "oldest_waiting_at": oldest, "dead_letter": states.get("dead_letter", 0)}


async def _syncs(tenant: str) -> dict[str, Any]:
    from journeys.comms.sync_runs import SyncRunRepository

    rows = await SyncRunRepository().list_for_tenant(tenant, limit=MAX_ROWS)
    return {"by_state": _count(rows, "status"), "complete": len(rows) < MAX_ROWS,
            "drift": sum(row.get("reconciliation_status") == "drift" for row in rows)}


async def _agent_graph(tenant: str) -> dict[str, Any]:
    from actions.agent_marketplace.projection import AgentMarketplaceGraphOutboxRepository

    rows = await AgentMarketplaceGraphOutboxRepository().list_for_tenant(tenant, limit=MAX_ROWS + 1)
    return {"by_state": _count(rows[:MAX_ROWS], "status"), "complete": len(rows) <= MAX_ROWS}


async def recovery(tenant: str) -> dict[str, Any]:
    names = {"jobs": _jobs, "event_outbox": _outbox, "provider_syncs": _syncs, "agent_graph": _agent_graph}
    parts = await asyncio.gather(*(_part(name, lambda read=read: read(tenant)) for name, read in names.items()))
    return dict(zip(names, parts))


# -- Corrections ------------------------------------------------------------------------------------------------------


async def _financial_corrections(tenant: str) -> dict[str, Any]:
    from actions.agentic_observability.financial_analytics import superseded
    from actions.agentic_observability.mcp_feed import MCPFeedObservation, payload_intact
    from ingestion.silver.projectors.silver_graph_projector import feed_series_id
    from repositories.lake import BronzeRepository
    from shared.graph.graph import get_graph_client

    rows = await BronzeRepository("sdk_events").find_feed_page(tenant, limit=MAX_ROWS)
    known = [(row["event_id"], MCPFeedObservation.model_validate(row["payload"]["properties"]["mcpFeed"]),
              row["received_at"]) for row in rows if payload_intact(row)]
    replaced = superseded(known)
    series = {feed_series_id(tenant, feed) for _, feed, _ in known if feed.supersedes_record_id}
    shown = 0
    for series_id in sorted(series)[:100]:
        vertex = await get_graph_client().get_vertex_for_tenant(tenant, series_id)
        shown += bool(vertex and vertex.properties.get("report_id") in replaced)
    return {"reports_read": len(known), "corrections": sum(bool(feed.supersedes_record_id) for _, feed, _ in known),
            "replaced": len(replaced), "graph_shows_replaced": shown,
            "complete": len(rows) < MAX_ROWS and len(series) <= 100}


async def corrections(tenant: str) -> dict[str, Any]:
    return {"financial_reports": await _part("corrections", lambda: _financial_corrections(tenant))}


# -- Withdrawals ------------------------------------------------------------------------------------------------------


async def _impacts(tenant: str) -> dict[str, Any]:
    from tenancy.rights_authority.repositories import rights_impact_repository

    rows = await rights_impact_repository.list_for_tenant(tenant, limit=MAX_ROWS + 1)
    kept = rows[:MAX_ROWS]
    open_rows = [row for row in kept if row.get("remediation_state") in ("pending", "in_progress", "blocked")]
    return {"by_state": _count(kept, "remediation_state"), "open_by_component": _count(open_rows, "component_type"),
            "oldest_open_at": min((str(row["created_at"]) for row in open_rows if row.get("created_at")), default=None),
            "complete": len(rows) <= MAX_ROWS}


async def withdrawals(tenant: str) -> dict[str, Any]:
    return {"clean_up": await _part("withdrawals", lambda: _impacts(tenant))}


# -- Impact -----------------------------------------------------------------------------------------------------------


def event_source(row: dict[str, Any], accounts: list[str]) -> str:
    """The source of a stored event, spelled like ``source_id`` in the source inventory."""
    from actions.agentic_observability.mcp_feed import stored_rights_source
    from ingestion.ingestion.spine import is_provider_canonical_event

    payload = row["payload"]
    if is_provider_canonical_event(payload):
        connection = str((payload.get("context") or {}).get("connection_id") or "")
        return f"provider_connection:{connection}" if connection else f"provider:{payload.get('provider_identity')}"
    governed = stored_rights_source(payload, accounts)
    if governed:
        return governed.replace("financial_feed:", "tenant_collector:", 1)
    kind, _, rest = str(row.get("source_tag") or "").partition(":")
    if kind == "connector" and rest:
        return f"native_connector:{rest.partition(':')[0]}"
    return f"channel:{payload.get('source') or 'sdk'}"


async def _impact(tenant: str) -> dict[str, Any]:
    from actions.agentic_observability.financial_accounts import FinancialConnectionRepository
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
    from repositories.lake import BronzeRepository
    from shared.semantic.backfill import fact_from_bronze_payload
    from shared.semantic.store import SemanticFactStore

    accounts = [row["id"] for row in await FinancialConnectionRepository().all(tenant)]
    rows = await BronzeRepository("sdk_events").find_page_desc(filters={"tenant_id": tenant}, limit=MAX_ROWS)
    events, unread = [], 0
    for row in rows:
        payload = row.get("payload")
        if row.get("payload_externalized") or not isinstance(payload, dict):
            unread += 1
            continue
        fact = fact_from_bronze_payload(payload, tenant)
        events.append((event_source(row, accounts), str(row.get("event_id") or payload.get("event_id")),
                       fact.fact_id if fact else None))
    stored = await SemanticFactStore().existing_ids(tenant, [fact for _, _, fact in events if fact])
    graph = await GraphMutationLedgerRepository().aggregates_by_source_event(tenant, [event for _, event, _ in events])
    sources: dict[str, dict[str, Any]] = {}
    for source, event, fact in events:
        entry = sources.setdefault(source, {"events": 0, "semantic_facts": 0, "events_in_graph": 0, "_graph": set()})
        entry["events"] += 1
        entry["semantic_facts"] += fact in stored
        entry["events_in_graph"] += event in graph
        entry["_graph"] |= graph.get(event, set())
    return {"sources": [{"source_id": name, **{key: value for key, value in entry.items() if key != "_graph"},
                         "graph_records": len(entry["_graph"])} for name, entry in sorted(sources.items())],
            "events_read": len(events), "events_in_cold_storage": unread, "complete": len(rows) < MAX_ROWS}


async def impact(tenant: str) -> dict[str, Any]:
    return await _part("impact", lambda: _impact(tenant))


async def source_operations(tenant: str) -> dict[str, Any]:
    if not tenant:
        raise ValueError("source operations need a scope")
    repeated, corrected, withdrawn, reached = await asyncio.gather(
        recovery(tenant), corrections(tenant), withdrawals(tenant), impact(tenant))
    return {"scope": tenant, "read_at": datetime.now(timezone.utc).isoformat(), "recovery": repeated,
            "corrections": corrected, "withdrawals": withdrawn, "impact": reached}


# -- History ----------------------------------------------------------------------------------------------------------


class SourceSnapshotRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("source_inventory_snapshots")


async def capture(tenant: str, *, now: Optional[datetime] = None) -> bool:
    """Keep today's inventory. False when today is already kept or the inventory could not be read in full.

    The label is left out: a workspace may have typed a person's name into it.
    """
    from connectors.integrations.source_inventory import source_inventory

    now = now or datetime.now(timezone.utc)
    key, repository = f"{tenant}:{now.date().isoformat()}", SourceSnapshotRepository()
    if await repository.find_by_id(key) is not None:
        return False
    found = await source_inventory(tenant)
    if any(system["status"] != "read" for system in found["systems"].values()):
        return False  # Tried again on the next pass, so a store that was down never looks like removed sources.
    if not found["items"] and not await repository.find_many(filters={"tenant_id": tenant}, limit=1):
        return False  # Never had a source. Once it had one, an empty day is kept, or removed sources would still show.
    await repository.insert(key, {
        "tenant_id": tenant, "taken_at": now.isoformat(), "complete": found["complete"], "systems": found["systems"],
        "items": [{name: value for name, value in item.items() if name != "label"} for item in found["items"]]})
    return True


async def inventory_as_of(tenant: str, as_of: datetime) -> Optional[dict[str, Any]]:
    """The last inventory kept at or before ``as_of``, or None. ``taken_at`` says how old it is."""
    if as_of.tzinfo is None:
        raise ValueError("as_of needs a time zone")
    moment = as_of.astimezone(timezone.utc)
    for row in await SourceSnapshotRepository().find_page_desc(filters={"tenant_id": tenant}, limit=MAX_ROWS):
        if datetime.fromisoformat(row["taken_at"]) <= moment:
            return {"scope": tenant, "as_of": moment.isoformat(), "taken_at": row["taken_at"],
                    "items": row["items"], "count": len(row["items"]), "systems": row["systems"],
                    "complete": row["complete"]}
    return None


async def snapshot_days(tenant: str) -> list[str]:
    rows = await SourceSnapshotRepository().find_page_desc(filters={"tenant_id": tenant}, limit=MAX_ROWS)
    return [row["taken_at"] for row in rows]


async def capture_all(now: Optional[datetime] = None) -> int:
    from repositories.repos import AdminRepository
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    now, repository, kept = now or datetime.now(timezone.utc), SourceSnapshotRepository(), 0
    tenants, offset = {OLYMPUS_SOURCE_TENANT_ID}, 0
    while page := await AdminRepository().find_many(
            limit=MAX_ROWS, offset=offset, sort_by="created_at", sort_order="asc"):
        tenants |= {str(row["id"]) for row in page if row.get("status") != "suspended"}
        offset += len(page)
    for tenant in sorted(tenants):
        try:
            kept += await capture(tenant, now=now)
            for row in await repository.find_page_desc(filters={"tenant_id": tenant}, limit=1000):
                if datetime.fromisoformat(row["taken_at"]) < now - SNAPSHOT_KEEP:
                    await repository.delete(row["id"])
        except Exception as exc:  # noqa: BLE001 - one workspace never stops the next
            metrics.increment("source_snapshot_errors_total")
            logger.warning("source snapshot failed: %s", type(exc).__name__)
    return kept


async def run_source_snapshot_loop(interval_seconds: float = SNAPSHOT_TICK_S) -> None:
    while True:
        try:
            await capture_all()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one pass
            metrics.increment("source_snapshot_errors_total")
            logger.warning("source snapshot pass failed: %s", type(exc).__name__)
        await asyncio.sleep(interval_seconds)


__all__ = ["RECOVERY_JOBS", "SourceSnapshotRepository", "capture", "capture_all", "corrections", "event_source",
           "impact", "inventory_as_of", "recovery", "snapshot_days", "source_operations", "withdrawals"]
