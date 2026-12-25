"""Agent work side by side: by harness, model, agent or campaign (pure; no I/O).

Every case is in one group. A case that several harnesses worked on, or whose attempts name none, is not
credited to any of them: it is in ``several`` or ``not_reported``. An order counts once, in the group that
has all its cases, with the refunds the payment records show. A cost per accepted case is withheld while a
case of the group has no complete cost. What this shows is an observed association, never a lift: nobody
chose at random which harness got which case.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional

from .contracts import SCORECARD_MIN_SAMPLE
from .durable import _plain
from .scorecard import _costs, wilson

SEVERAL, NOT_REPORTED = "several", "not_reported"
DIMENSIONS = ("harness", "model", "agent", "campaign")
_ACCEPTED, _FAILED = frozenset({"held", "pending", "unknown"}), frozenset({"taken_back", "not_accepted"})
#: Refunds and lost disputes give the customer money back; a fee or a payout does not.
_MONEY_BACK_FROM = "reversesPaymentId"


def order_money(record: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """What one order brought in and gave back, or ``None`` when its records do not settle that."""
    if not record or record.get("state") != "matched":
        return None
    [paid] = [p for p in (record.get("payments") or {}).values() if p.get("status") == "completed"] or [None]
    if paid is None:
        return None
    back = Decimal(0)
    for change in (record.get("adjustments") or {}).values():
        if change.get(_MONEY_BACK_FROM) != paid["providerPaymentId"] or change.get("provider") != paid["provider"]:
            continue
        if change.get("currency") != paid["currency"]:
            return None  # no exchange rate is guessed
        back += Decimal(str(change["amount"]))
    return {"currency": paid["currency"], "paid": Decimal(str(paid["amount"])), "refunded": back}


def _one(values: Iterable[Optional[str]]) -> str:
    named = {v for v in values if v}
    return SEVERAL if len(named) > 1 else named.pop() if named else NOT_REPORTED


def _money(records: Iterable[Optional[Mapping[str, Any]]]) -> dict[str, Any]:
    rows = [order_money(r) for r in records]
    sums: dict[str, dict[str, Decimal]] = {"paid": defaultdict(Decimal), "refunded": defaultdict(Decimal), "net": defaultdict(Decimal)}
    for row in filter(None, rows):
        sums["paid"][row["currency"]] += row["paid"]
        sums["refunded"][row["currency"]] += row["refunded"]
        sums["net"][row["currency"]] += row["paid"] - row["refunded"]
    verified = sum(row is not None for row in rows)
    return {"count": len(rows), "verified": verified, "not_verified": len(rows) - verified,
            **{name: {c: _plain(v) for c, v in sorted(found.items())} for name, found in sums.items()}}


def _counts(states: Iterable[str]) -> dict[str, Any]:
    states = list(states)
    accepted, failed = (sum(s in kind for s in states) for kind in (_ACCEPTED, _FAILED))
    return {"cases": len(states), "accepted": accepted, "failed": failed, "undecided": len(states) - accepted - failed,
            "decided": accepted + failed, "failure_rate": wilson(failed, accepted + failed)}


def _cost(ids: set[str], accepted: int, costs: list[Mapping[str, Any]]) -> dict[str, Any]:
    mine = [c for c in costs if c.get("case_id") in ids and c.get("stage") != "estimated"]
    kinds: dict[str, set[Any]] = {case_id: set() for case_id in ids}
    for c in mine:
        kinds[str(c["case_id"])].add(c.get("kind"))
    # The same rule as the cost of a lasting resolution: the reviewer, and what the agent used.
    not_priced = sum("reviewer" not in found or len(found) < 2 for found in kinds.values())
    withheld = "cost_not_complete" if not_priced else None if accepted else "no_accepted_case"
    totals = dict(sorted(_costs(mine).items()))
    return {"total": {a: _plain(t) for a, t in totals.items()}, "withheld": withheld, "not_priced": not_priced,
            "per_accepted": None if withheld else {a: _plain(t / accepted) for a, t in totals.items()}}


def by_group(cases: Iterable[Mapping[str, Any]], values: Mapping[str, Iterable[Optional[str]]], kept: Mapping[str, Any],
             costs: Iterable[Mapping[str, Any]], orders: Mapping[str, Mapping[str, Any]], *,
             minimum: int = SCORECARD_MIN_SAMPLE) -> dict[str, Any]:
    """``values``: what each case's attempts named. ``kept``: ``durable_acceptance`` for the same cases."""
    rows, costs = list(cases), list(costs)
    state = {c["case_id"]: c["state"] for c in kept["cases"]}
    group = {r["case_id"]: _one(values.get(r["case_id"]) or ()) for r in rows}
    of_order: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        of_order[r["commerce_order_ref"]].add(group[r["case_id"]])
    orders_in: dict[str, list[str]] = defaultdict(list)
    for ref, found in of_order.items():
        orders_in[found.copy().pop() if len(found) == 1 else SEVERAL].append(ref)

    groups = []
    for name in sorted(set(group.values()) | set(orders_in)):
        ids = {case_id for case_id, g in group.items() if g == name}
        counts = _counts(state[i] for i in ids)
        groups.append({"group": name, **counts, "cost": _cost(ids, counts["accepted"], costs) if ids else None,
                       "orders": _money(orders.get(ref) for ref in sorted(orders_in[name]))})

    classes = []
    named = sorted(set(group.values()) - {SEVERAL, NOT_REPORTED})
    for cls in sorted({r["exception_class"] for r in rows}):
        cohort = [{"group": name, **_counts(state[r["case_id"]] for r in rows if group[r["case_id"]] == name and r["exception_class"] == cls)}
                  for name in named]
        enough = [c for c in cohort if c["decided"] >= max(1, minimum)]
        if len(enough) > 1:
            classes.append({"exception_class": cls, "groups": enough})
    return {"cases": len(rows), "basis": "observed_association", "groups": groups,
            "comparison": {"classes": classes, "minimum": minimum, "withheld": None if classes else "no_shared_kind_with_enough_cases"}}


__all__ = ["DIMENSIONS", "NOT_REPORTED", "SEVERAL", "by_group", "order_money"]
