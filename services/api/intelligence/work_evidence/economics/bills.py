"""Check usage against bills and prepaid credit (EC-07): one charge per consumed unit.

Buying credit is not an expense. Using it is. Each operation is compared only
with its own bill, by exact operation id. A bill with no task or order is shown
as overhead and never spread over the work.

``places``, ``atomic`` and ``shown`` add amounts of one asset that were reported
with different numbers of decimals. They only ever scale up, so nothing is rounded.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from ..contracts import iso, parse_time
from .contracts import SUPPORTED, Line, Money
from .engine import GAPS, Cut, CutLine, covered_by, value_in

REASONS: dict[str, str] = {
    **{code: GAPS[code] for code in ("missing_costs", "unproven_costs", "unsupported_valuation", "quarantined_lines",
                                     "no_cost_basis")},
    "no_bill": "Usage was reported and no bill has arrived for it.",
    "estimate_only": "Only an estimate exists. Nobody has reported the usage or the bill.",
    "no_usage": "A bill arrived and no usage was reported for it.",
    "usage_not_supplied": "The usage reports were not passed in, so the bill has nothing to be checked against.",
    "credit_not_covered": "The usage names a credit pool, but the credit on record does not cover it.",
    "no_purchase_on_record": "No proven purchase of this credit is on record in this asset.",
    "unproven_credit": "Some of the credit or its use is only claimed, so the balance is not certain.",
}


def places(cut: Cut) -> dict[str, int]:
    """The most decimals any amount in the cut uses, by asset."""
    out: dict[str, int] = {cut.unit: cut.decimals}
    held = [m for x in cut.lines for m in (x.record.money, x.record.reporting)]
    held += [x for m in cut.mandates.values() for x in (m.cap, m.per_purchase, m.per_period)] + [b.total for b in cut.balances]
    for money in [*held, *(c.money for c in cut.commitments)]:
        if money is not None:
            out[money.asset] = max(out.get(money.asset, 0), money.decimals)
    return out


def atomic(money: Money, scale: Mapping[str, int]) -> int:
    return int(money.units * 10 ** (scale[money.asset] - money.decimals))


def shown(units: int, asset: str, scale: Mapping[str, int]) -> dict[str, Any]:
    return {"amount": str(units), "asset": asset, "decimals": scale[asset]}


def explain(codes: Iterable[str], text: Mapping[str, str]) -> list[dict[str, str]]:
    return [{"code": code, "text": text[code]} for code in sorted(set(codes))]


# ------------------------------------------------------------------ prepaid credit

def credit_pools(cut: Cut, *, at: Any = None) -> list[dict[str, Any]]:
    """Every credit pool by asset, with all purchases and use on record up to ``at`` (the end of the cut).

    Use counts even when only claimed; a purchase does not. ``overdrawn`` is None
    when the claimed part could change the answer.
    """
    until, scale = parse_time(at, "at") if at is not None else cut.end, places(cut)
    pools: dict[tuple[str, str], list[CutLine]] = defaultdict(list)
    for line in cut.lines:
        row = line.record
        if row.credit_pool and row.stage in ("incurred", "settled") and line.at <= until:
            pools[(row.credit_pool, row.money.asset)].append(line)
    return [_pool(pool, asset, lines, scale) for (pool, asset), lines in sorted(pools.items())]


def _pool(pool: str, asset: str, lines: list[CutLine], scale: Mapping[str, int]) -> dict[str, Any]:
    sums: Counter[str] = Counter()
    native: Counter[str] = Counter()
    used_at: list[datetime] = []
    ran_out: list[str] = []
    left = 0
    # Credit bought at the same instant as it is used was there to use.
    for line in sorted(lines, key=lambda x: (x.at, x.record.line_kind != "prepay", x.operation)):
        units, row = atomic(line.record.money, scale), line.record
        if row.line_kind == "prepay":
            sums["bought" if line.proven else "unproven_bought"] += units
            left += units if line.proven else 0
            continue
        sums["used"] += units
        sums["unproven_used"] += 0 if line.proven else units
        used_at.append(line.at)
        if row.quantity is not None:
            native[row.quantity_unit or "unit_not_given"] += int(row.quantity)
        if left > 0 >= left - units:
            ran_out.append(iso(line.at))
        left -= units
    bought, used = sums["bought"], sums["used"]
    overdrawn: Optional[bool] = None
    if bought and used <= bought:
        overdrawn = False
    elif bought and used - sums["unproven_used"] > bought + sums["unproven_bought"]:
        overdrawn = True
    why = ["no_purchase_on_record"] if not bought else ["unproven_credit"] if overdrawn is None else []
    state = "unknown" if overdrawn is None else "overdrawn" if overdrawn else "open" if left else "used_up"
    return {
        "credit_pool": pool, "asset": asset, "decimals": scale[asset], "state": state, "overdrawn": overdrawn,
        "bought": str(bought), "used": str(used), "unused": str(left),
        "unproven_bought": str(sums["unproven_bought"]), "unproven_used": str(sums["unproven_used"]),
        "first_used_at": iso(used_at[0]) if used_at else None, "last_used_at": iso(used_at[-1]) if used_at else None,
        "ran_out_at": ran_out, "quantities": {k: str(v) for k, v in sorted(native.items())},
        "operations": sorted(x.operation for x in lines), "reasons": explain(why, REASONS),
    }


# ------------------------------------------------------------------ usage against bills

@dataclass
class _Group:
    sums: Counter[str] = field(default_factory=Counter)
    why: set[str] = field(default_factory=set)
    found: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    mandates: set[str] = field(default_factory=set)


def bill_check(cut: Cut, records: Optional[Iterable[Any]] = None) -> dict[str, Any]:
    """Compare usage with bills for every cost inside the cut's periods.

    A cut keeps one winning report for each operation, so pass ``records`` (the
    parsed records the cut was built from) to compare a bill with its usage
    report. Without them a bill reads ``usage_not_supplied``.

    ``reconciled`` needs every cost to be proven, valued and matched, and the
    bills confirmed complete. Any gap makes the state ``incomplete``, even when a
    difference was found; the difference is still listed.
    """
    given = None if records is None else {r.record_id: r for r in records if r.kind == "line"}
    pools = {(p["credit_pool"], p["asset"]): p["overdrawn"] for p in credit_pools(cut)}
    scale = places(cut)
    groups: dict[tuple[str, str], _Group] = defaultdict(_Group)
    unallocated: list[CutLine] = []
    paid: dict[str, list[CutLine]] = defaultdict(list)
    native: dict[tuple[str, str], list[CutLine]] = defaultdict(list)
    denied: list[str] = []
    for line in cut.lines:
        row = line.record
        if row.line_kind != "cost" or line.period not in cut.periods:
            continue
        if row.stage == "denied":
            denied.append(line.operation)
            continue
        group = groups[(row.source_system, str(row.category))]
        group.mandates.add(row.mandate)
        if line.value is None:
            native[(row.money.asset, str(row.category))].append(line)
        _compare(cut, group, line, given, pools)
        if row.stage == "estimated":
            continue
        if row.task_ref is None and row.order is None:
            unallocated.append(line)
        if row.paid_by and row.paid_by != row.mandate:
            paid[row.paid_by].append(line)

    unconfirmed = {m for m in cut.mandates if not all(covered_by(cut, m, i, "bills_complete") for i in cut.periods)}
    shown_groups = []
    for (source, category), group in sorted(groups.items()):
        if group.mandates & unconfirmed:
            group.why.add("missing_costs")
        shown_groups.append({"source_system": source, "category": category, **_show_group(group)})
    why = {reason for group in groups.values() for reason in group.why}
    if unconfirmed:
        why.add("missing_costs")
    if not groups:
        why.add("no_cost_basis")
    aside = [q["operation"] for q in cut.quarantined if q["period"] in cut.periods
             and (given is None or q["record_id"] not in given or given[q["record_id"]].line_kind == "cost")]
    if aside:
        why.add("quarantined_lines")
    return {
        "state": _state(why, any(g["state"] == "difference" for g in shown_groups)),
        "unit": cut.unit, "decimals": cut.decimals, "reasons": explain(why, REASONS), "groups": shown_groups,
        "unallocated": _sum(unallocated),
        "paid_by_others": [{"paid_by": who, **_sum(lines)} for who, lines in sorted(paid.items())],
        "native_costs": [
            {"category": category, **shown(sum(atomic(x.record.money, scale) for x in lines), asset, scale),
             "operations": sorted(x.operation for x in lines)}
            for (asset, category), lines in sorted(native.items())],
        "set_aside": sorted(set(aside)), "denied": sorted(denied),
    }


def _compare(cut: Cut, group: _Group, line: CutLine, given: Optional[Mapping[str, Line]],
             pools: Mapping[tuple[str, str], Optional[bool]]) -> None:
    row, value = line.record, line.value
    usage = row if row.stage == "incurred" else None
    if row.stage == "settled" and given is not None:
        reports = [given[i] for i in line.reports if i in given and given[i].stage == "incurred"]
        usage = max(reports, key=lambda x: (x.verification in SUPPORTED, x.record_id), default=None)
    used = value_in(usage, cut.unit, cut.decimals) if usage else None
    if not line.proven or (usage and usage.verification not in SUPPORTED):
        group.why.add("unproven_costs")
    if value is None or (usage and used is None):
        group.why.add("unsupported_valuation")
    if row.stage == "settled" and usage:
        if value is None or used is None:
            return
        group.sums["usage"] += used
        group.sums["billed"] += value
        group.sums["compared"] += 1
        if used != value:
            # The same native amount at two dated rates is one charge, not a wrong bill.
            same = (usage.money.asset == row.money.asset and usage.money.units * 10 ** row.money.decimals
                    == row.money.units * 10 ** usage.money.decimals)
            group.found["differences"].append({
                "operation": line.operation, "usage": str(used), "billed": str(value),
                "difference": str(value - used), "rate_only": same})
        return
    if row.stage != "estimated" and row.credit_pool:
        if pools.get((row.credit_pool, row.money.asset)) is False:
            group.sums["from_credit"] += value or 0
            return
        code = "credit_not_covered"
    elif row.stage == "settled":
        code = "usage_not_supplied" if given is None else "no_usage"
    else:
        code = "estimate_only" if row.stage == "estimated" else "no_bill"
    group.why.add(code)
    group.found["unmatched"].append({"operation": line.operation, "reason": code,
                                     "amount": None if value is None else str(value)})


def _show_group(group: _Group) -> dict[str, Any]:
    differences = group.found["differences"]
    return {
        "state": _state(group.why, any(not d["rate_only"] for d in differences)),
        "compared": group.sums["compared"], "usage": str(group.sums["usage"]), "billed": str(group.sums["billed"]),
        "difference": str(group.sums["billed"] - group.sums["usage"]), "from_credit": str(group.sums["from_credit"]),
        "differences": differences, "unmatched": group.found["unmatched"], "reasons": explain(group.why, REASONS),
    }


def _state(why: Iterable[str], differs: bool) -> str:
    return "incomplete" if set(why) else "difference" if differs else "reconciled"


def _sum(lines: Iterable[CutLine]) -> dict[str, Any]:
    """Valued lines only. The rest are listed in their own asset under ``native_costs``."""
    valued = [x for x in lines if x.value is not None]
    return {"amount": str(sum(x.value or 0 for x in valued)), "operations": sorted(x.operation for x in valued)}


__all__ = ["REASONS", "atomic", "bill_check", "credit_pools", "explain", "places", "shown"]
