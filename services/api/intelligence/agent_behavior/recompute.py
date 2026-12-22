"""Recheck stored permission findings after the permission check changes.

A finding from an earlier check stays in ``risk_signals``, and every later
assessment of the agent reads it again. This runs the agent's normal behavior
pass, then removes the earlier findings that the current check no longer makes
and assesses the agent again from what is left. With nothing left, the new
assessment says ``unknown``. Earlier assessments stay as history.

A finding that could not be fully rechecked, because its events or the day's
earlier spends may not all have been read, is kept with its earlier version
number and counted as ``not_rechecked``.

    python -m intelligence.agent_behavior.recompute --tenant T [--agent A] [--apply]

Without ``--agent`` it covers every agent of the tenant that has an earlier
finding. Without ``--apply`` it only counts. It is safe to run again.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from itertools import count
from typing import Any, Optional

_PAGE = 200


async def _superseded(tenant_id: str, subject_id: Optional[str] = None) -> list[dict[str, Any]]:
    from intelligence.risk360.agent_behavior_signals import is_superseded
    from intelligence.risk360.store import RiskSignalRepository

    filters = {"subject_kind": "agent", **({"subject_id": subject_id} if subject_id else {})}
    repo = RiskSignalRepository()
    found: list[dict[str, Any]] = []
    for page in count():
        rows = await repo.list_scoped(tenant_id, filters, limit=_PAGE, offset=page * _PAGE)
        found.extend(row for row in rows if is_superseded(row))
        if len(rows) < _PAGE:
            break
    return found


async def agents_to_recheck(tenant_id: str) -> list[str]:
    """Every runtime agent with an earlier finding, deployed or not."""
    # The copy under a canonical Agent is handled with the runtime agent it came from.
    return sorted({row["subject_id"] for row in await _superseded(tenant_id)
                   if ".via_runtime_binding:" not in str(row.get("source"))})


def _rechecked_events(inputs: Any, agent_ref: str) -> set[str]:
    """The agent's events that this read can judge.

    A daily limit adds up the day's earlier spends. When the read was cut short,
    the oldest day it reached may lack some, so that day is not judged."""
    from shared.temporal.instant import coerce_utc_lenient

    days = {f.event_id: at.date() for f in inputs.facts
            if f.agent_ref == agent_ref and (at := coerce_utc_lenient(f.occurred_at)) is not None}
    oldest = min(days.values(), default=None)
    return {event for event, day in days.items() if not inputs.truncated or day > oldest}


async def recompute_agent(tenant_id: str, agent_ref: str, *, apply: bool = False,
                          now: Optional[datetime] = None) -> dict[str, Any]:
    from actions.agent.behavior_read_model import load_behavior_inputs
    from intelligence.agent_behavior.scheduler import PassReport, last_complete_day, run_agent
    from intelligence.risk360.agent_behavior_signals import evidence_events
    from intelligence.risk360.agent_crosswalk import canonical_agent_for_runtime_ref
    from intelligence.risk360.assessment_producer import assess_subject_signals
    from intelligence.risk360.pipeline import compute_assessment, persist_assessment
    from intelligence.risk360.store import RiskSignalRepository

    binding = await canonical_agent_for_runtime_ref(tenant_id, agent_ref)
    subjects = list(dict.fromkeys([agent_ref, *([binding.canonical_agent_entity_id] if binding else [])]))
    report: dict[str, Any] = {
        "tenant_id": tenant_id, "agent_ref": agent_ref, "applied": apply,
        "superseded": sum([len(await _superseded(tenant_id, s)) for s in subjects]),
    }
    if not apply or not report["superseded"]:
        return report

    # The facts are read before the pass, so every one counted as read was checked by it.
    read = _rechecked_events(await load_behavior_inputs(tenant_id, agent_ref, include_handoffs=False), agent_ref)
    window = last_complete_day(now)
    await run_agent(tenant_id, agent_ref, window, PassReport(window=window))

    repo, removed, kept = RiskSignalRepository(), 0, 0
    for subject_id in subjects:
        # What the pass found again now carries the current version.
        stale = await _superseded(tenant_id, subject_id)
        gone = [s for s in stale if (cited := evidence_events(s)) and cited <= read]
        kept += len(stale) - len(gone)
        for signal in gone:
            removed += bool(await repo.delete_scoped(tenant_id, signal["signal_id"]))
        if gone and await assess_subject_signals(
                tenant_id=tenant_id, subject_kind="agent", subject_id=subject_id) is None:
            await persist_assessment(
                compute_assessment(tenant_id=tenant_id, subject_kind="agent", subject_id=subject_id,
                                   observed_at=datetime.now(timezone.utc)),
                tenant_id=tenant_id)
    return {**report, "removed": removed, "not_rechecked": kept,
            "confirmed": report["superseded"] - removed - kept}


async def _main(args: argparse.Namespace) -> int:
    from repositories.repos import close_pool

    try:
        for agent_ref in args.agent or await agents_to_recheck(args.tenant):
            print(json.dumps(await recompute_agent(args.tenant, agent_ref, apply=args.apply)))
    finally:
        await close_pool()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m intelligence.agent_behavior.recompute")
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--agent", action="append", help="a runtime agent reference; repeat for several")
    parser.add_argument("--apply", action="store_true", help="write the changes; without it, only count")
    return asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
