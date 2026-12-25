"""Origin coverage: for a time window, how much of each request's origin is known.

Counts, per hop kind, the identity-field state of every request (an
application entry and the chain behind it), plus the gaps that matter most:
no initiation, unknown user, children with no model of their own, replayed
receipts, and registry labels that resolved to nothing (so they can be added).
Resolution is bounded: at most ``MAX_ENTRIES`` requests and ``MAX_READS_PER_CALL``
store reads per call, beyond either of which the result says ``sampled``.
A chain the resolver cut off (hop limit, read budget, truncated candidates)
counts under ``chains_truncated``: the hops it never reached are
``unresolved``, not ``missing``, and it adds nothing to ``no_initiation`` or
``user_unknown``.

``reporting`` compares those records with two independent counts: the agent tasks
Aether received in the same window, and the records that payment, shop and other
providers sent. Agents working while no origin record arrives is ``silent`` (or
``stopped``), which is different from a ``quiet`` workspace. Provider records alone
are ``outcomes_only``: people act too, so they do not show that an agent did.
The three are only counted side by side; nothing is matched to a request here.
``check_reporting`` runs the same check for every workspace without being asked.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from actions.origin.resolver import HOP_ORDER, IDENTITY_FIELD, resolve_chain
from shared.agents.name_registry import resolve_agent_name
from shared.common.common import utc_now
from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.actions.origin.coverage")

MAX_ENTRIES = 5000
MAX_SCAN = 50_000
#: Store reads spent resolving chains in one call (each chain is itself capped
#: by the resolver's per-chain budget).
MAX_READS_PER_CALL = 250_000
PAGE = 500
#: Agent facts read for the independent count of tasks.
MAX_WORK_PAGES = 20
WORK_PAGE = 1000
#: Work this long after the last origin record means the reports stopped.
STOPPED_AFTER = timedelta(hours=24)
NOT_REPORTING = ("silent", "stopped", "unknown")
MAX_WINDOW = timedelta(days=31)
DEFAULT_WINDOW = timedelta(days=7)
#: Resolver gaps that mean the chain was not fully walked.
TRUNCATION_GAPS = frozenset({"hop_limit", "read_budget", "candidates_truncated"})


def parse_window(start: Optional[str], end: Optional[str], *, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """Parse ``from``/``to``; raises ``ValueError`` on a bad or oversized window."""
    def parse(value: Optional[str]) -> Optional[datetime]:
        if value is None or value == "":
            return None
        parsed = coerce_utc_lenient(value)
        if parsed is None:
            raise ValueError(f"not an ISO-8601 instant: {value!r}")
        return parsed

    to = parse(end) or (now or utc_now())
    frm = parse(start) or (to - DEFAULT_WINDOW)
    if frm >= to:
        raise ValueError("from must be before to")
    if to - frm > MAX_WINDOW:
        raise ValueError("the window may be at most 31 days")
    return frm, to


async def _agent_tasks(tenant_id: str, start: datetime, end: datetime) -> tuple[dict[str, datetime], bool]:
    """Each agent task's latest fact in the window, and whether every fact was read."""
    from actions.agent.behavior_read_model import SILVER_TABLE
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    analytics = AnalyticsRepository(get_cache())
    tasks: dict[str, datetime] = {}
    cursor: Optional[str] = None
    for _ in range(MAX_WORK_PAGES):
        rows, cursor, more = await analytics.query_silver_page(
            SILVER_TABLE, {"tenant_id": tenant_id}, limit=WORK_PAGE, cursor=cursor)
        for row in rows:  # newest first
            at = coerce_utc_lenient(row.get("occurred_at"))
            if at is not None and start <= at < end and row.get("task_ref"):
                tasks.setdefault(f"{row.get('agent_id')}\x1f{row['task_ref']}", at)
        oldest = coerce_utc_lenient(rows[-1].get("occurred_at")) if rows else None
        if not more or not cursor or (oldest is not None and oldest < start):
            return tasks, True
    return tasks, False


async def _origin_records(tenant_id: str, start: datetime, end: datetime,
                          records_repo) -> tuple[Counter, Optional[datetime], bool]:
    """Origin records in the window by kind (and the different requests among them), when the last one
    happened, and whether every record was read."""
    count, last, scanned = Counter(), None, 0
    requests: set[str] = set()
    before: Optional[tuple[str, str]] = None
    while scanned < MAX_SCAN:
        page = await records_repo.find_page_desc({"tenant_id": tenant_id}, before=before, limit=PAGE)
        for row in page:
            at = coerce_utc_lenient(row.get("occurred_at"))
            if at is not None and start <= at < end:
                count[row.get("kind")] += 1
                if row.get("kind") == "application_entry":
                    requests.add(str((row.get("record") or {}).get("request_id") or row["record_id"]))
                last = at if last is None else max(last, at)
        scanned += len(page)
        count["unique_requests"] = len(requests)
        if len(page) < PAGE:
            return count, last, True
        before = (str(page[-1].get("created_at") or ""), str(page[-1].get("id") or ""))
    return count, last, False


async def _provider_outcomes(tenant_id: str, start: datetime, end: datetime) -> tuple[Counter, bool]:
    """What systems of record say happened in the window, per provider, and whether every record was read."""
    from actions.agent_correlation.repository import CorrelationObservationRepository

    repo, found, scanned = CorrelationObservationRepository(), Counter(), 0
    before: Optional[tuple[str, str]] = None
    while scanned < MAX_SCAN:
        page = await repo.find_page_desc({"tenant_id": tenant_id, "source_role": "system_of_record"},
                                         before=before, limit=PAGE)
        for row in page:
            at = coerce_utc_lenient(row.get("occurred_at"))
            if at is not None and start <= at < end:
                found[str(row.get("provider"))] += 1
        scanned += len(page)
        if len(page) < PAGE:
            return found, True
        before = (str(page[-1].get("created_at") or ""), str(page[-1].get("id") or ""))
    return found, False


_NEXT_STEP = {
    "silent": "Agents worked in this window, but no origin record arrived. Check that a client sends them.",
    "stopped": "Origin records stopped arriving while agents kept working. Check the client that sent them.",
    "outcomes_only": "Providers recorded events, but no agent work and no origin record arrived. Aether cannot tell "
                     "whether agents took part. If they do, connect the client they run in.",
    "unknown": "The agents' work could not be read, so Aether cannot say whether origin records are missing.",
    "unread_outcomes": "What providers recorded could not be read, so Aether cannot say whether nothing happened.",
}
_NOT_ALL_READ = "There are more origin records than one report reads, so Aether cannot say whether any are missing. Ask for a later window."


async def _reporting(tenant_id: str, start: datetime, end: datetime, records_repo) -> dict[str, Any]:
    kinds, last, records_complete = await _origin_records(tenant_id, start, end, records_repo)
    records = sum(n for kind, n in kinds.items() if kind != "unique_requests")
    try:
        tasks, complete = await _agent_tasks(tenant_id, start, end)
    except Exception as exc:  # noqa: BLE001 - an unread count is unknown, never zero
        logger.warning("origin coverage could not count agent tasks: %s", type(exc).__name__)
        tasks, complete = None, False
    try:
        outcomes, outcomes_complete = await _provider_outcomes(tenant_id, start, end)
    except Exception as exc:  # noqa: BLE001 - an unread count is unknown, never zero
        logger.warning("origin coverage could not count provider records: %s", type(exc).__name__)
        outcomes, outcomes_complete = None, False
    step = None
    after = None if tasks is None else sum(last is None or at - last > STOPPED_AFTER for at in tasks.values())
    if tasks is None or not (tasks or complete):
        state = "unknown"
    elif not tasks:
        state = "reporting" if records else "outcomes_only" if outcomes else "quiet"
        if state == "quiet" and not outcomes_complete:
            state, step = "unknown", "unread_outcomes"
    elif not records:
        state = "silent"
    else:
        state = "stopped" if after else "reporting"
    unread = not records_complete and state in ("silent", "stopped", "quiet", "outcomes_only")
    if unread:  # the records that are missing here may be the ones that were not read
        state = "unknown"
    if state in ("silent", "stopped"):
        metrics.increment("agent_origin_reports_missing_total", labels={"state": state})
    return {"state": state, "agent_tasks": None if tasks is None else len(tasks), "tasks_complete": complete,
            "provider_outcomes": {"count": None if outcomes is None else sum(outcomes.values()),
                                  "by_provider": dict(sorted((outcomes or {}).items())), "complete": outcomes_complete},
            "attempts": kinds["application_entry"], "unique_requests": kinds["unique_requests"], "active_runs": kinds["run"],
            "origin_records": records, "last_record_at": last.isoformat() if last else None,
            "records_complete": records_complete,
            "tasks_after_last_record": after, "next_step": _NOT_ALL_READ if unread else _NEXT_STEP.get(step or state)}


async def check_reporting(tenant_ids: Iterable[str], *, now: Optional[datetime] = None, records_repo=None) -> dict[str, int]:
    """How many of these workspaces have agents at work and no origin reports now (last 7 days), as gauges.

    A workspace that cannot be read counts as ``unknown`` and never stops the others."""
    from actions.origin.repository import OriginRecordRepository

    end = now or utc_now()
    found = dict.fromkeys(NOT_REPORTING, 0)
    for tenant_id in tenant_ids:
        try:
            state = (await _reporting(tenant_id, end - DEFAULT_WINDOW, end, records_repo or OriginRecordRepository()))["state"]
        except Exception as exc:  # noqa: BLE001 - one workspace must not stop the check
            logger.warning("origin reporting check failed for a workspace: %s", type(exc).__name__)
            state = "unknown"
        if state in found:
            found[state] += 1
    for state, count in found.items():
        metrics.gauge("agent_origin_workspaces_not_reporting", count, labels={"state": state})
    return found


async def origin_coverage(tenant_id: str, *, start: datetime, end: datetime, caller_is_admin: bool,
                          records_repo=None) -> dict[str, Any]:
    if records_repo is None:
        from actions.origin.repository import OriginRecordRepository

        records_repo = OriginRecordRepository()

    by_hop: dict[str, Counter] = defaultdict(Counter)
    labels: Counter = Counter()
    counts = Counter()
    considered = 0
    reads = 0
    sampled = False
    scanned = 0
    covered: set[str] = set()
    before: Optional[tuple[str, str]] = None

    while scanned < MAX_SCAN and not sampled:
        page = await records_repo.find_page_desc({"tenant_id": tenant_id, "kind": "application_entry"},
                                                 before=before, limit=PAGE)
        if not page:
            break
        scanned += len(page)
        before = (str(page[-1].get("created_at") or ""), str(page[-1].get("id") or ""))
        for row in page:
            occurred = coerce_utc_lenient(row.get("occurred_at"))
            if occurred is None or not (start <= occurred < end) or row["record_id"] in covered:
                continue
            if considered >= MAX_ENTRIES or reads >= MAX_READS_PER_CALL:
                sampled = True
                break
            considered += 1
            if (row.get("receipt_check") or {}).get("replayed"):
                counts["receipts_replayed"] += 1
            chain = await resolve_chain(tenant_id, row["record_id"], caller_is_admin=caller_is_admin,
                                        records_repo=records_repo)
            reads += chain.reads if chain else 1
            data = chain.to_dict() if chain else {"hops": [], "effects": [], "gaps": []}
            truncated = any(g["type"] in TRUNCATION_GAPS for g in data.get("gaps", []))
            if truncated:
                counts["chains_truncated"] += 1
            covered.update(h["record_id"] for h in data["hops"] if h["kind"] == "application_entry")
            kinds = {h["kind"] for h in data["hops"]}
            for kind in HOP_ORDER:
                if kind not in kinds:
                    by_hop[kind]["unresolved" if truncated else "missing"] += 1
            for hop in data["hops"]:
                by_hop[hop["kind"]][hop["fields"][IDENTITY_FIELD[hop["kind"]]]["state"]] += 1
                if hop["kind"] == "run" and hop["fields"]["child_task"]["value"] is not None \
                        and hop["fields"]["model"]["state"] == "unknown":
                    counts["child_model_unknown"] += 1
                if hop["kind"] == "initiation" and hop["fields"]["product"]["state"] == "unknown":
                    label = resolve_agent_name(client_name=hop["fields"]["producer"]["value"]).reported_label
                    if label:
                        labels[label] += 1
            for effect in data["effects"]:
                by_hop["effect"][effect["fields"]["result"]["state"]] += 1
            initiations = [h for h in data["hops"] if h["kind"] == "initiation"]
            if truncated and not initiations:
                continue  # the initiation may lie beyond the limit: unresolved, not absent
            if not initiations:
                counts["no_initiation"] += 1
            if not any(h["fields"]["user"]["state"] == "confirmed" for h in initiations):
                counts["user_unknown"] += 1
        if len(page) < PAGE:
            break

    return {
        "window": {"from": start.isoformat(), "to": end.isoformat(),
                   "days": round((end - start).total_seconds() / 86400, 3)},
        "entries_considered": considered,
        "sampled": sampled or scanned >= MAX_SCAN,
        "reporting": await _reporting(tenant_id, start, end, records_repo),
        "by_hop": {kind: dict(counter) for kind, counter in by_hop.items()},
        "no_initiation": counts["no_initiation"],
        "user_unknown": counts["user_unknown"],
        "child_model_unknown": counts["child_model_unknown"],
        "receipts_replayed": counts["receipts_replayed"],
        "chains_truncated": counts["chains_truncated"],
        "unknown_labels": [{"label": label, "count": n} for label, n in labels.most_common(20)],
    }


__all__ = ["MAX_ENTRIES", "check_reporting", "origin_coverage", "parse_window"]
