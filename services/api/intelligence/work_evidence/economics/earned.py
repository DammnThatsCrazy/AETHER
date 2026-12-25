"""How far customer money covers the recorded costs, and what is still missing before saying so (EC-08, EC-09).

The ratio is money from independent customers over costs. It is shown only when
the engine can settle the period. The checklist is stricter than the engine: it
also asks that bills are really paid, that the work arrived and that no new
outside money came in. Passing it describes the past. It promises nothing.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Iterable, Optional

from ..contracts import iso
from .engine import Cut, Tally, orders_of, tally
from .orders import delivery

PERIODS = 3
CHECKS: dict[str, str] = {
    "covered_three_periods": "Independent customers covered the costs in the last three finished periods.",
    "bills_paid": "Every cost in those periods was paid, not only owed.",
    "work_delivered": "Every counted sale names an order, and that order was delivered.",
    "no_new_funding": "No seed money, loan, sponsor or outside payer covered part of those periods.",
}


def ratio(earned: int, spent: int) -> Optional[str]:
    """Two decimals. A shortfall never rounds up to 1.00."""
    if spent <= 0:
        return None
    units = abs(earned)  # whole numbers only: an amount can have more digits than Decimal keeps
    cents = units * 100 // spent if earned < spent else (units * 200 + spent) // (2 * spent)
    return f"{'-' if earned < 0 and cents else ''}{cents // 100}.{cents % 100:02d}"


def earned(cut: Cut, keys: Iterable[str], *, now: datetime) -> dict[str, Any]:
    keys = frozenset(keys)
    tallies = [tally(cut, keys, i) for i in cut.periods]
    clean = all(not t.gaps for t in tallies)
    got, spent = sum(t.independent for t in tallies), sum(t.spend for t in tallies)
    return {
        "earned": str(got), "costs": str(spent), "ratio": ratio(got, spent) if clean else None,
        "periods": [{"index": i, "earned": str(t.independent), "costs": str(t.spend),
                     "ratio": None if t.gaps else ratio(t.independent, t.spend)} for i, t in enumerate(tallies)],
        "text": "Money from independent customers for each unit of cost." if clean
        else "No ratio is shown, because at least one period has missing records.",
        "checklist": _checklist(cut, keys, tallies, now),
        "first_earned_purchase": first_purchase(cut, keys, now=now),
    }


def _checklist(cut: Cut, keys: frozenset[str], tallies: list[Tally], now: datetime) -> dict[str, Any]:
    done = [i for i in cut.periods if cut.bounds[i + 1] <= now][-PERIODS:]
    seen = [tallies[i] for i in done]
    unpaid = [x for x in cut.lines if x.period in done and x.record.mandate in keys and x.record.supplier not in keys
              and ((x.record.line_kind == "hire" and x.record.stage == "billed")
                   or (x.record.line_kind == "cost" and x.record.stage == "incurred" and not x.record.credit_pool))]
    late, unnamed = [], []
    for x in cut.lines:
        row = x.record
        if (x.period not in done or row.mandate not in keys or row.line_kind != "sale" or row.stage != "collected"
                or not x.proven or cut.relations.get(str(row.payer)) != "independent"):
            continue
        found = [cut.engagements.get(o) for o in orders_of(row)]
        if None in found or not found:
            unnamed.append(x.operation)
        elif any(delivery(e, now) != "yes" for e in found if e):
            late.append(x.operation)
    outside: Counter[str] = Counter()
    for t in seen:
        outside.update({k: t.totals[k] for k in ("seed", "debt", "subsidy", "paid_by_others")})
    gaps = any(t.gaps for t in seen)
    short = any(t.margin < 0 for t in seen)
    enough = len(done) == PERIODS

    def check(code: str, bad: bool, open_: bool, operations: Iterable[str] = ()) -> dict[str, Any]:
        return {"code": code, "text": CHECKS[code], "state": "no" if bad else "unknown" if open_ or not enough else "yes",
                "operations": sorted(operations)}

    checks = [
        check("covered_three_periods", short and not gaps, gaps),
        check("bills_paid", bool(unpaid), any("missing_costs" in t.gaps for t in seen), (x.operation for x in unpaid)),
        check("work_delivered", bool(late), bool(unnamed), [*late, *unnamed]),
        check("no_new_funding", any(v > 0 for v in outside.values()), any("missing_receipts" in t.gaps for t in seen)),
    ]
    states = {c["state"] for c in checks}
    result = "no" if "no" in states else "unknown" if "unknown" in states else "yes"
    return {"title": "Observed costs covered by earned receipts", "state": result, "finished_periods": len(done),
            "needed_periods": PERIODS, "checks": checks,
            "note": "This describes the periods shown. It does not say that the team is solvent, or will be."}


def first_purchase(cut: Cut, keys: Iterable[str], *, now: datetime) -> list[dict[str, Any]]:
    """For each mandate: its first earned payment, and the first thing it then bought itself."""
    out = []
    for key in sorted(keys):
        mine = [x for x in cut.lines if x.record.mandate == key and x.proven and x.at <= now]
        first = next((x for x in mine if x.record.line_kind == "sale" and x.record.stage == "collected"
                      and cut.relations.get(str(x.record.payer)) == "independent"), None)
        if first is None:
            continue
        bought = next((x for x in mine if x.at >= first.at and x.record.stage in ("incurred", "settled")
                       and x.record.line_kind in ("cost", "hire", "prepay")
                       and x.record.paid_by in (None, key)), None)
        same = bool(bought and first.record.account_ref and first.record.account_ref == bought.record.account_ref
                    and first.record.money.asset == bought.record.money.asset
                    and (first.record.network == bought.record.network
                         or None in (first.record.network, bought.record.network)))
        out.append({
            "mandate": key, "earned": first.operation, "earned_at": iso(first.at),
            "bought": bought.operation if bought else None, "bought_at": iso(bought.at) if bought else None,
            "days_between": (bought.at - first.at).days if bought else None, "same_account": same,
            "text": "No purchase of its own is recorded after its first earned payment." if bought is None
            else "Both used the same account. That still does not show which money paid for the purchase." if same
            else "The purchase came after the payment. No record shows that the payment funded it."})
    return out


__all__ = ["CHECKS", "PERIODS", "earned", "first_purchase", "ratio"]
