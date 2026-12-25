"""Counts a study would ask for, worked out from the records on hand (EC-11, EC-12).

Each count carries its own total, so a share is never shown without what it is
a share of. A step that no record can show is ``None`` with the reason.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, Iterable, Mapping, Optional

from ..contracts import parse_time
from .contracts import SUPPORTED
from .engine import Cut, orders_of
from .orders import delivery, order_money

_HAPPENED = {"line": "at", "engagement": "ordered_at", "decision": "at", "move": "at", "balance": "at",
             "route_leg": "at", "commitment": "made_at"}
NO_CHECKS = "No record says whether a listed service answered, so this step is not counted."


def counts(cut: Cut, rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """``rows`` are the stored revisions: they say when each fact became known."""
    rows = list(rows)
    money = order_money(cut)
    orders = {k: e for k, e in cut.engagements.items() if e.supplier in cut.mandates and e.verification in SUPPORTED}
    paid = {k for k in orders if k in money and money[k].held}
    done = {k for k in paid if delivery(orders[k]) == "yes" and orders[k].acceptance != "disputed"}
    accepted = {k for k, e in orders.items() if e.acceptance == "accepted"}
    addressed = {o for x in cut.lines if x.record.account_ref for o in orders_of(x.record)}
    return {"registry": _registry(cut, orders, done), "jobs_per_payment": _per_payment(cut),
            "accepted_without_an_address": {"count": len(accepted - addressed), "of": len(accepted)},
            "days_to_reconcile": _days(orders, done, rows)}


def _registry(cut: Cut, orders: Mapping[str, Any], done: set[str]) -> dict[str, Any]:
    listed = {x.actor_ref for x in cut.account_links if x.proof == "registry_entry" and x.actor_ref}
    sellers: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for key in done:
        e = orders[key]
        if cut.relations.get(e.buyer) == "independent":
            sellers[cut.mandates[e.supplier].actor_ref][e.buyer].add(key)
    finished = listed & set(sellers)
    repeat = {a for a in finished if any(len(found) > 1 for found in sellers[a].values())}
    return {"listed": len(listed), "answered": None, "answered_reason": NO_CHECKS, "finished_a_paid_job": len(finished),
            "had_a_repeat_buyer": len(repeat)}


def _per_payment(cut: Cut) -> dict[str, Any]:
    jobs = [n for x in cut.lines if x.proven and x.record.line_kind in ("sale", "hire")
            and x.record.stage in ("collected", "settled") and (n := len(orders_of(x.record)))]
    return {"payments": len(jobs), "jobs": sum(jobs), "most_jobs_on_one_payment": max(jobs, default=0),
            "payments_for_several_jobs": sum(n > 1 for n in jobs)}


def _days(orders: Mapping[str, Any], done: set[str], rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """From the order to the moment when the payment and the delivery were both on record."""
    known: dict[str, dict[str, Any]] = defaultdict(dict)
    for r in rows:
        held = r.get("body")
        if not held:
            continue
        at = parse_time(r["recorded_at"], "recorded_at")
        if r["kind"] == "engagement" and held.get("delivered_at"):
            names, what = [r["natural_id"]], "delivered"
        elif r["kind"] == "line" and held["line_kind"] in ("sale", "hire") and (
                held["stage"] in ("collected", "settled") and held["verification"] in SUPPORTED):
            names = [a["order"] for a in held.get("allocations") or []] or [held.get("order")]
            seller = held["mandate"] if held["line_kind"] == "sale" else held["supplier"]
            names, what = [n for n in names if n in done and orders[n].supplier == seller], "paid"
        else:
            continue
        for name in names:
            if name in done:
                known[name][what] = min(at, known[name].get(what, at))
    days = [max((max(k.values()) - parse_time(orders[o].ordered_at, "ordered_at")).days, 0)
            for o, k in known.items() if len(k) == 2]
    return {"orders": len(days), "median": median(days) if days else None, "longest": max(days, default=None)}


def lag(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """How long after an event its first report arrived. Counts and days only, never a source's name."""
    days = []
    for r in rows:
        when: Optional[str] = (r.get("body") or {}).get(_HAPPENED.get(r["kind"], ""))
        if when and int(r["revision"]) == 1:
            days.append(max((parse_time(r["recorded_at"], "recorded_at") - parse_time(when, "at")).days, 0))
    return {"records": len(days), "median_days": median(days) if days else None, "longest_days": max(days, default=None)}


__all__ = ["NO_CHECKS", "counts", "lag"]
