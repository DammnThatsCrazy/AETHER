"""Recheck stored permission findings after the permission check changes.

A finding from an earlier check stays in ``risk_signals``, and every later
assessment of the agent reads it again. This judges each such finding with the
current check, over everything the agent reported. A finding that still holds
keeps only the events that still break a limit, and takes the current version.
One that no longer holds is removed. The agent, and the canonical Agent that
holds a copy, are then assessed again from what is left; with nothing left the
new assessment says ``unknown``. Earlier assessments stay as history.

When the agent's history is too long to read whole, or a finding cites an event
that is no longer stored, the finding stays as it is, with its earlier version,
and counts as ``not_rechecked``.

    python -m intelligence.agent_behavior.recompute --tenant T [--agent A] [--apply]

Without ``--agent`` it covers every agent of the tenant that has an earlier
finding. Without ``--apply`` it only counts. It sends no alert. If it stops
half-way, run it again.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from itertools import count
from typing import Any, Optional

_PAGE = 200


async def _signals(tenant_id: str, subject_id: Optional[str] = None) -> list[dict[str, Any]]:
    from intelligence.risk360.store import RiskSignalRepository

    filters = {"subject_kind": "agent", **({"subject_id": subject_id} if subject_id else {})}
    repo = RiskSignalRepository()
    found: dict[str, dict[str, Any]] = {}
    for page in count():
        rows = await repo.list_scoped(tenant_id, filters, limit=_PAGE, offset=page * _PAGE)
        found.update((row["signal_id"], row) for row in rows)
        if len(rows) < _PAGE:
            return list(found.values())
    raise AssertionError("unreachable")


async def _superseded(tenant_id: str) -> dict[Optional[str], list[dict[str, Any]]]:
    """Every earlier permission finding, by the runtime agent it judges.

    A copy under a canonical Agent names its binding, and the binding names the
    runtime agent, also after it ended. ``None`` holds copies whose binding is gone."""
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from intelligence.risk360.agent_behavior_signals import is_superseded
    from intelligence.risk360.agent_crosswalk import BINDING_SOURCE

    bindings = AgentDeploymentIdentityBindingRepository()
    found: dict[Optional[str], list[dict[str, Any]]] = {}
    for row in await _signals(tenant_id):
        if not is_superseded(row):
            continue
        agent_ref: Optional[str] = row["subject_id"]
        cited = [ref["id"] for ref in row.get("evidence_refs") or [] if ref.get("source") == BINDING_SOURCE]
        if cited:
            binding = await bindings.find_by_id(cited[0])
            known = binding is not None and binding.get("tenant_id") == tenant_id
            agent_ref = binding.get("source_agent_ref") if known else None
        found.setdefault(agent_ref, []).append(row)
    return found


async def agents_to_recheck(tenant_id: str) -> list[str]:
    """Every runtime agent with an earlier finding, deployed or not."""
    return sorted(agent_ref for agent_ref in await _superseded(tenant_id) if agent_ref)


async def recompute_agent(tenant_id: str, agent_ref: str, *, apply: bool = False) -> dict[str, Any]:
    from actions.agent.behavior_read_model import load_behavior_inputs, load_own_history
    from intelligence.agent_behavior.read_models import authority_checks
    from intelligence.risk360.agent_behavior_signals import evidence_events, recheck_signal
    from intelligence.risk360.contracts import RiskSignal
    from intelligence.risk360.store import RiskSignalRepository

    stale = (await _superseded(tenant_id)).get(agent_ref, [])
    report: dict[str, Any] = {
        "tenant_id": tenant_id, "agent_ref": agent_ref, "applied": apply, "superseded": len(stale)}
    if not apply or not stale:
        return report

    own, complete = await load_own_history(tenant_id, agent_ref)
    read = {f.event_id for f in own}
    judged = [row for row in stale if complete and (cited := evidence_events(row)) and cited <= read]
    # The usual read adds what others reported: approvals, handed-over tasks and sub-agents.
    inputs = await load_behavior_inputs(tenant_id, agent_ref, include_handoffs=False)
    facts = own + [f for f in inputs.facts if f.event_id not in read]
    events = {event for row in judged for event in evidence_events(row)}
    outside = {check["event_id"] for check in authority_checks(facts, agent_ref, inputs.grants, events)
               if check["status"] == "outside"}

    repo, confirmed, removed = RiskSignalRepository(), 0, 0
    for subject_id in dict.fromkeys(row["subject_id"] for row in judged):
        mine = {row["signal_id"]: recheck_signal(RiskSignal.model_validate(row), outside)
                for row in judged if row["subject_id"] == subject_id}
        kept = [signal for signal in mine.values() if signal is not None]
        others = [RiskSignal.model_validate(row) for row in await _signals(tenant_id, subject_id)
                  if row["signal_id"] not in mine]
        # Assessed before anything is deleted: a run that stops here is finished by the next one.
        await _assess(tenant_id, subject_id, others + kept, kept)
        for signal_id, signal in mine.items():
            if signal is None:
                removed += bool(await repo.delete_scoped(tenant_id, signal_id))
        confirmed += len(kept)
    return {**report, "confirmed": confirmed, "removed": removed, "not_rechecked": len(stale) - len(judged)}


async def _assess(tenant_id: str, subject_id: str, signals: list[Any], changed: list[Any]) -> None:
    from intelligence.risk360.pipeline import compute_assessment, persist_assessment

    await persist_assessment(
        compute_assessment(tenant_id=tenant_id, subject_kind="agent", subject_id=subject_id,
                           signals=sorted(signals, key=lambda s: s.signal_id),
                           observed_at=datetime.now(timezone.utc)),
        tenant_id=tenant_id, signals=changed)


async def _main(args: argparse.Namespace) -> int:
    from repositories.repos import close_pool

    try:
        if not args.agent:
            unplaced = (await _superseded(args.tenant)).get(None, [])
            if unplaced:
                print(json.dumps({"tenant_id": args.tenant, "agent_ref": None, "not_rechecked": len(unplaced)}))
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
