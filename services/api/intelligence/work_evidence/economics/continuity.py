"""Who chose an action, and what changed when an agent moved (EC-03, EC-07, EC-09).

A signature shows which key acted. It does not show who chose the action, so
that answer comes only from a ``decision`` record. An agent that changes its
model, host, signer, network or account is one agent only when a ``move`` record
says so. Nothing here links two actors because they look alike.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from ..contracts import iso, parse_time
from .contracts import SUPPORTED, Move
from .engine import Cut, CutLine

CHOSEN: dict[str, str] = {
    "person": "A person chose this action.",
    "script": "A fixed script chose this action.",
    "scheduled_job": "A scheduled job chose this action.",
    "model": "A model chose this action.",
    "several": "Several steps together chose this action.",
    "unknown": "The source does not know who chose this action.",
}
_PROOFS = {"provider_record": "A provider's own record says so.",
           "signed_statement": "A signed statement says so.",
           "tenant_declared": "Only the tenant says so."}
_NOT_A_CAUSE = "These figures are from before and after the move. They do not show that the move caused a change."


def who_chose(cut: Cut, operation: str) -> dict[str, Any]:
    """The sixth control question, for one operation."""
    rows = [d for d in cut.decisions if d.operation == operation and d.verification != "failed"]
    good = [d for d in rows if d.verification in SUPPORTED]
    said = {(d.chosen_by, d.approval, d.approver_ref) for d in good}
    one = good[0] if len(said) == 1 else None
    state = ("answered" if one and one.chosen_by != "unknown" else "disputed" if len(said) > 1
             else "claimed" if rows and not good else "unknown")
    return {
        "question": "Who chose the action?", "state": state,
        "text": (CHOSEN[one.chosen_by] if one else "The records name different answers." if len(said) > 1
                 else "This is only claimed. No provider has reported it." if rows
                 else "No record says who chose this action. The signature alone does not show it."),
        **{f: getattr(one, f, None) for f in ("chosen_by", "approval", "approver_ref", "run_ref", "policy_version")},
        "evidence": sorted(d.record_id for d in rows),
    }


def moves(cut: Cut, keys: Iterable[str], *, now: datetime) -> list[dict[str, Any]]:
    """Each stated move of an actor in this scope, with its spending on both sides."""
    keys = frozenset(keys)
    actors = {cut.mandates[k].actor_ref for k in keys}
    found = [m for m in cut.moves if m.actor_ref in actors and m.verification != "failed"
             and parse_time(m.at, "at") <= now]
    return [_move(cut, m, keys, now) for m in sorted(found, key=lambda m: (parse_time(m.at, "at"), m.record_id))]


def _move(cut: Cut, m: Move, keys: frozenset[str], now: datetime) -> dict[str, Any]:
    at = parse_time(m.at, "at")
    start, end = cut.bounds[0], min(cut.end, now)
    jobs = {k for k in keys if cut.mandates[k].actor_ref == m.actor_ref}
    spent = [x for x in cut.lines if x.record.mandate in jobs and x.record.supplier not in jobs and start <= x.at < end
             and (x.record.line_kind, x.record.stage) in (
                 ("hire", "billed"), ("hire", "settled"), ("cost", "incurred"), ("cost", "settled"))]
    old, new = [x for x in spent if x.at < at], [x for x in spent if x.at >= at]
    paid = [{str(x.record.supplier or x.record.category) for x in side} for side in (old, new)]
    return {
        "record_id": m.record_id, "actor_ref": m.actor_ref, "what": m.what, "before": m.before, "after": m.after,
        "at": m.at, "state": "stated" if m.verification in SUPPORTED else "claimed", "proof": m.proof,
        "text": _PROOFS[m.proof] if m.verification in SUPPORTED else "This move is only claimed.",
        "spend_before": _side(old, start, min(max(at, start), end)),
        "spend_after": _side(new, min(max(at, start), end), end),
        "new_payees": sorted(paid[1] - paid[0]), "payees_no_longer_used": sorted(paid[0] - paid[1]),
        "permissions_still_open": sorted(k for k in jobs if _open_before(cut, k, at, now)), "note": _NOT_A_CAUSE,
    }


def _side(lines: list[CutLine], start: datetime, end: datetime) -> dict[str, Any]:
    return {"from": iso(start), "to": iso(end), "days": (end - start).days, "purchases": len(lines),
            "amount": str(sum(x.value or 0 for x in lines)), "unvalued": sum(x.value is None for x in lines)}


def _open_before(cut: Cut, key: str, at: datetime, now: datetime) -> bool:
    """A permission from before the move that still runs: worth checking that it was meant to carry over."""
    m = cut.mandates[key]
    ends = [parse_time(t, "end") for t in (m.valid_to, m.revoked_at) if t]
    return parse_time(m.valid_from, "from") < at and all(now < end for end in ends)


__all__ = ["CHOSEN", "moves", "who_chose"]
