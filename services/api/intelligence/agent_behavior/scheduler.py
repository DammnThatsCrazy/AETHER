"""Scheduled agent behavior jobs (supervised worker, default OFF).

Per active deployment agent this records the last *complete* UTC day as a
stored snapshot, fills in days on which the job did not run, adds facts that
arrived late to the days before it, compares the two latest stored windows for drift, and, when
the behavior evidence yields Risk360 signals, persists a deterministic
Risk360 assessment for the agent subject. Everything it writes is derived and
rebuildable (ADR-AB-002); it reads canonical facts and never writes them
(ADR-AB-008). One agent failing never stops the pass.

Tenants and agents come from the deployment registry, the same source the
telemetry plane validates against. Agent refs stay source-reported.
"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from shared.agents.pause import paused
from typing import Any, Iterable, Optional

from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.service.agent_behavior.scheduler")

MAX_AGENTS_PER_PASS = 500
MISSED_DAYS_LOOKBACK = 31  # days before yesterday that are checked for a missing snapshot
MAX_MISSED_DAYS_PER_AGENT = 7  # filled per pass; the rest wait for the next one
LATE_DAYS = 3  # stored days before yesterday that are always read again; an older day only when it holds more facts
_DAY_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass
class PassReport:
    window: tuple[str, str]
    agents_total: int = 0        # active agents when the pass began
    agents_seen: int = 0
    agents_not_reached: int = 0  # left for a later pass
    snapshots_recorded: int = 0
    drift_detected: int = 0
    assessments_persisted: int = 0
    canonical_assessments_persisted: int = 0
    skipped_no_facts: int = 0
    skipped_truncated_snapshots: int = 0
    missed_days_filled: int = 0
    missed_days_pending: int = 0  # still without a complete snapshot after this pass
    late_days_updated: int = 0
    continuity_reviews_expired: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "window": list(self.window)}


def last_complete_day(now: Optional[datetime] = None) -> tuple[str, str]:
    """``[start, end)`` of the most recent complete UTC day, ISO-8601 with ``Z``."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=1)
    return start.strftime(_DAY_FORMAT), end.strftime(_DAY_FORMAT)


def missed_days(stored: Iterable[dict[str, Any]], window: tuple[str, str]) -> list[tuple[str, str]]:
    """Days before ``window`` with no stored snapshot, newest first.

    Only days after the agent's first snapshot count, and at most
    ``MISSED_DAYS_LOOKBACK`` of them."""
    have = {at for row in stored if (at := coerce_utc_lenient(row.get("window_start"))) is not None}
    day = coerce_utc_lenient(window[0])
    if not have or day is None:
        return []
    missing = []
    for back in range(1, MISSED_DAYS_LOOKBACK + 1):
        start = day - timedelta(days=back)
        if start < min(have):
            break
        if start not in have:
            missing.append((start.strftime(_DAY_FORMAT), (start + timedelta(days=1)).strftime(_DAY_FORMAT)))
    return missing


async def facts_by_day(tenant_id: str, agent_ref: str, window: tuple[str, str]) -> dict[str, int]:
    """How many facts each day up to the end of ``window`` holds now, by the day's start."""
    from dependencies.providers import get_cache
    from actions.agent.behavior_read_model import SILVER_TABLE
    from repositories.repos import AnalyticsRepository

    start, end = coerce_utc_lenient(window[0]), coerce_utc_lenient(window[1])
    if start is None or end is None:
        return {}
    counts = await AnalyticsRepository(get_cache()).count_silver_by_day(
        SILVER_TABLE, {"tenant_id": tenant_id, "agent_id": agent_ref}, start - timedelta(days=MISSED_DAYS_LOOKBACK), end)
    return {day.strftime(_DAY_FORMAT): found for day, found in counts.items()}


def turns(agents: Iterable[tuple[str, str]]) -> dict[tuple[str, str], int]:
    """Each agent's turn within its tenant: 0 for the first agent, and so on."""
    by_tenant: dict[str, int] = defaultdict(int)
    out: dict[tuple[str, str], int] = {}
    for tenant_id, agent_id in sorted(set(agents)):
        out[(tenant_id, agent_id)] = by_tenant[tenant_id]
        by_tenant[tenant_id] += 1
    return out


def fair_batch(pairs: Iterable[tuple[str, str]], limit: int,
               after: Optional[tuple[str, str]] = None,
               registered: Iterable[tuple[str, str]] = (),
               after_turn: Optional[int] = None) -> list[tuple[str, str]]:
    """Next bounded batch, resuming after ``after`` and interleaving tenants.

    Tenants are taken round-robin so one tenant cannot fill the batch, and the
    order is rotated to start after the last finished agent, so every active
    agent is visited within ceil(n / limit) passes. Turns come from every
    ``registered`` agent, not only the active ones in ``pairs``, so an agent
    that is switched off moves no other agent. ``after_turn`` is the turn
    ``after`` had when it finished: if registrations have changed it since, the
    earlier of the two is used, which can repeat an agent but skips none."""
    active = set(pairs)
    turn = turns(active | set(registered))
    order = sorted(active, key=lambda pair: (turn[pair], pair[0]))
    if after is not None:
        tenant_id, agent_id = after
        starts = []
        if after_turn is not None:
            starts.append(sum((turn[p], p[0]) <= (after_turn, tenant_id) for p in order))
        if after in turn:
            starts.append(sum((turn[p], p[0]) <= (turn[after], tenant_id) for p in order))
        elif any(t == tenant_id for t, _ in turn):
            # No longer registered: its tenant's next agent now has its turn.
            gone = sum(t == tenant_id and a < agent_id for t, a in turn)
            starts.append(sum((turn[p], p[0]) < (gone, tenant_id) for p in order))
        start = min(starts, default=0)
        order = order[start:] + order[:start]
    return order[:limit]


async def active_agents() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Distinct ``(tenant_id, agent_id)`` of the active and of all registered deployments.

    A system-level enumeration (like retention sweeps); every later read is
    tenant-scoped."""
    from actions.agent.deployments import get_deployment_repository

    rows = [r for r in await get_deployment_repository().list_all() if r.get("tenant_id") and r.get("agent_id")]
    return ({(r["tenant_id"], r["agent_id"]) for r in rows if r.get("status") == "active"},
            {(r["tenant_id"], r["agent_id"]) for r in rows})


async def run_agent(tenant_id: str, agent_ref: str, window: tuple[str, str], report: PassReport) -> None:
    from actions.agent.behavior_read_model import (
        compose_behavior_read_model, load_behavior_inputs, load_window_facts,
    )
    from intelligence.agent_behavior.model import build_behavior_model
    from intelligence.agent_behavior.snapshot_store import (
        BehaviorSnapshotRepository, drift_over_stored_windows, record_window,
    )
    from intelligence.agent_choice.alerts import alert_outside_permission
    from intelligence.risk360.pipeline import compute_assessment, persist_assessment
    from intelligence.risk360.signals import RiskEvidenceBundle, signals_from_evidence_bundle

    inputs = await load_behavior_inputs(tenant_id, agent_ref, include_handoffs=False)
    if not inputs.facts or not any(f.agent_ref == agent_ref for f in inputs.facts):
        report.skipped_no_facts += 1
        return
    repo = BehaviorSnapshotRepository()
    # Days the job did not run come first, so drift compares neighbouring days.
    stored = await repo.windows(tenant_id, agent_ref, limit=200)
    # Counted before the days are read: a fact that arrives in between is found by the next pass.
    held = await facts_by_day(tenant_id, agent_ref, window)
    await _add_late_facts(repo, tenant_id, agent_ref, stored, window, held, report)
    missing = missed_days(stored, window)
    filled = 0
    for day in missing[:MAX_MISSED_DAYS_PER_AGENT]:
        day_facts, day_truncated = await load_window_facts(tenant_id, agent_ref, day)
        if day_truncated:
            report.skipped_truncated_snapshots += 1
        else:
            await record_window(repo, tenant_id, agent_ref, day_facts, day, facts_seen=held.get(day[0], 0))
            filled += 1
    report.missed_days_filled += filled
    report.missed_days_pending += len(missing) - filled
    # The snapshot reads the requested window itself (paged), not the newest
    # facts, so today's traffic cannot crowd yesterday out. A window still too
    # large to read whole is skipped rather than overwrite a stored snapshot.
    window_facts, window_truncated = await load_window_facts(tenant_id, agent_ref, window)
    if window_truncated:
        report.skipped_truncated_snapshots += 1
        report.missed_days_pending += 1
    elif await record_window(repo, tenant_id, agent_ref, window_facts, window, facts_seen=held.get(window[0], 0)):
        report.snapshots_recorded += 1
    # A skipped (truncated) window leaves older snapshots newest: that pair is
    # reported as historical, and never fed to risk as today's drift.
    drift = await drift_over_stored_windows(repo, tenant_id, agent_ref, expected_window_end=window[1])
    if drift.get("status") == "drift_detected":
        report.drift_detected += 1

    sections = compose_behavior_read_model(inputs, agent_ref)["sections"]
    # Checks from a cut-short read are still real checks; only absence is unproven.
    authority = sections["authority"]["data"] if sections["authority"]["state"] != "unavailable" else []
    await alert_outside_permission(tenant_id, agent_ref, checks=authority or [], facts=inputs.facts)
    adversarial = (sections["risk"]["data"] or {}).get("adversarial", [])
    bundle = RiskEvidenceBundle(agent_behavior={
        "model": build_behavior_model(inputs.facts, agent_ref),
        "authority_checks": authority, "adversarial": adversarial, "drift": drift,
    })
    signals = signals_from_evidence_bundle(
        bundle, subject_kind="agent", subject_id=agent_ref, tenant_id=tenant_id)
    if not signals:
        return
    result = compute_assessment(
        tenant_id=tenant_id, subject_kind="agent", subject_id=agent_ref, evidence_bundle=bundle)
    await persist_assessment(result, tenant_id=tenant_id, signals=signals)
    report.assessments_persisted += 1
    await _assess_canonical_agent(tenant_id, agent_ref, signals, report)


async def _add_late_facts(repo: Any, tenant_id: str, agent_ref: str, stored: list[dict[str, Any]],
                          window: tuple[str, str], held: dict[str, int], report: PassReport) -> None:
    """Read the last ``LATE_DAYS`` stored days again, and any older one that holds more facts than when it
    was stored, and store those whose facts changed since.

    A day that can no longer be read whole keeps the snapshot it has and counts as pending."""
    from actions.agent.behavior_read_model import load_window_facts
    from intelligence.agent_behavior.snapshot_store import compute_window_snapshot

    latest = coerce_utc_lenient(window[0])
    if latest is None:
        return
    for row in stored:
        start = coerce_utc_lenient(row.get("window_start"))
        if start is None or not latest - timedelta(days=MISSED_DAYS_LOOKBACK) <= start < latest:
            continue
        now_held, seen = held.get(row["window_start"], 0), row.get("facts_seen")
        if start < latest - timedelta(days=LATE_DAYS) and (seen is None or now_held <= seen):
            continue
        day = (row["window_start"], row["window_end"])
        facts, truncated = await load_window_facts(tenant_id, agent_ref, day)
        if truncated:
            report.missed_days_pending += seen is not None and now_held > seen
            continue
        snap = compute_window_snapshot([f for f in facts if f.tenant_id == tenant_id], agent_ref, day)
        changed = json.dumps(snap, sort_keys=True, default=str) != json.dumps(row["snapshot"], sort_keys=True, default=str)
        if (changed or seen != now_held) and await repo.put(tenant_id, agent_ref, snap, facts_seen=now_held):
            report.late_days_updated += changed


async def _assess_canonical_agent(tenant_id: str, agent_ref: str, signals: list[Any],
                                  report: PassReport) -> None:
    """Assess the canonical Agent this runtime reference is exactly bound to (WO-13).

    The same signals, under the canonical subject with the binding cited, so
    Agent 360 ``risk_summary`` and the agent-scoped Risk 360 slots read them.
    No exact binding: nothing is written. A failure here never undoes the
    runtime assessment already persisted.
    """
    from intelligence.risk360.agent_crosswalk import (
        canonical_agent_for_runtime_ref, crosswalk_signals,
    )
    from intelligence.risk360.assessment_producer import assess_subject_signals

    try:
        binding = await canonical_agent_for_runtime_ref(tenant_id, agent_ref)
        if binding is None:
            return
        summary = await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="agent",
            subject_id=binding.canonical_agent_entity_id,
            new_signals=crosswalk_signals(signals, binding),
        )
        if summary is not None:
            report.canonical_assessments_persisted += 1
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the canonical copy never fails the pass
        report.errors.append(f"{tenant_id}:{agent_ref}:canonical:{type(exc).__name__}")
        metrics.increment("agent_behavior_canonical_assessment_errors_total")


async def run_once(now: Optional[datetime] = None, agents: Optional[list[tuple[str, str]]] = None,
                   tenants: Optional[list[str]] = None) -> PassReport:
    """One pass: the named ``agents``, or the next batch of all active ones.

    The place in the rotation is saved after each finished agent, so a pass that
    stops halfway is continued, not started over. A job that finds the place
    already moved leaves the rest to the job that moved it."""
    from repositories.repos import BehaviorRotationRepository

    window = last_complete_day(now)
    report = PassReport(window=window)
    rotation = BehaviorRotationRepository() if agents is None else None
    position = None
    if rotation is not None:
        active, registered = await active_agents()
        position = await rotation.position()
        turn = turns(active | registered)
        after, after_turn = (position[:2], position[2]) if position else (None, None)
        agents = fair_batch(active, MAX_AGENTS_PER_PASS, after, registered, after_turn)
        report.agents_total = len(active)
    else:
        report.agents_total = len(agents)
    for tenant_id, agent_ref in agents:
        report.agents_seen += 1
        try:
            await run_agent(tenant_id, agent_ref, window, report)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one agent must not stop the pass
            report.errors.append(f"{tenant_id}:{agent_ref}:{type(exc).__name__}")
            metrics.increment("agent_behavior_job_errors_total")
        if rotation is not None:
            try:
                finished = (tenant_id, agent_ref, turn[(tenant_id, agent_ref)])
                if not await rotation.advance(position, finished):
                    break
                position = finished
            except Exception as exc:  # noqa: BLE001 - an unsaved place only repeats work
                if (error := f"rotation:{type(exc).__name__}") not in report.errors:
                    report.errors.append(error)
                metrics.increment("agent_behavior_job_errors_total")
    report.agents_not_reached = report.agents_total - report.agents_seen
    metrics.increment("agent_behavior_job_snapshots_total", value=report.snapshots_recorded)
    metrics.gauge("agent_behavior_job_missed_days_pending", report.missed_days_pending)
    await expire_continuity_reviews(report, tenants=tenants)
    return report


async def _deployment_tenants() -> list[str]:
    from actions.agent.deployments import get_deployment_repository

    return sorted({r["tenant_id"] for r in await get_deployment_repository().list_all()
                   if r.get("tenant_id")})


async def expire_continuity_reviews(report: PassReport, *, tenants: Optional[list[str]] = None,
                                    expiry_days: Optional[int] = None) -> None:
    """Expire stale agent continuity review items for every deployment tenant.

    Runs once per pass. Every tenant with a registered deployment is visited,
    not only the agents in this pass's batch, and one tenant failing does not
    stop the rest."""
    from config.settings import settings
    from identity.identity.pending_review import PendingIdentityReviewRepository

    days = settings.external_agent_telemetry.continuity_review_expiry_days if expiry_days is None else expiry_days
    if days <= 0:
        return
    repo = PendingIdentityReviewRepository()
    for tenant_id in (tenants if tenants is not None else await _deployment_tenants()):
        try:
            report.continuity_reviews_expired += await repo.expire_stale_agent_continuity(
                tenant_id, older_than_days=days)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one tenant must not stop the pass
            report.errors.append(f"{tenant_id}:continuity_expiry:{type(exc).__name__}")
            metrics.increment("agent_behavior_job_errors_total")
    if report.continuity_reviews_expired:
        metrics.increment("agent_continuity_reviews_expired_total", value=report.continuity_reviews_expired)


async def run_agent_behavior_loop(interval_seconds: Optional[float] = None) -> None:
    from config.settings import settings

    cfg = settings.external_agent_telemetry
    interval = float(interval_seconds or cfg.behavior_jobs_interval_seconds)
    while True:
        try:
            if cfg.behavior_jobs_enabled and not paused("accounting"):
                report = await run_once()
                logger.info("agent behavior pass: %s", report.to_dict())
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one tick
            logger.warning("agent behavior pass failed: %s", type(exc).__name__)
            metrics.increment("agent_behavior_job_pass_errors_total")
        await asyncio.sleep(interval)


def build_agent_behavior_coro():
    return run_agent_behavior_loop()
