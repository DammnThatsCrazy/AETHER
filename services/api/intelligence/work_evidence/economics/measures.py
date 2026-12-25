"""The study's measures that the records themselves can give (EC-12).

A measure is a count, an amount or a number of days, each with what it is out
of. One that the records cannot show is ``None``. Measures that compare
answers with reviewers' labels are in ``study.evaluate``, and those about
leaving data out are in ``minimum``.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from statistics import median
from typing import Any, Iterable, Mapping, Optional

from ..contracts import parse_time
from .contracts import SUPPORTED
from .counts import counts
from .engine import Cut, orders_of, tally
from .orders import delivery, order_money

# Where each measure that a study question names is worked out.
SOURCES: dict[str, str] = {
    **dict.fromkeys(("precision", "recall", "abstention", "false_merges", "overstatement", "net_error",
                     "missed_continuations"), "study"),
    **dict.fromkeys(("accuracy_retained", "fields_excluded", "deletion_completion"), "minimum"),
    **dict.fromkeys(("stage_conversion", "missing_coverage", "independent_cost_coverage", "retained_payers",
                     "sponsor_dependence", "disagreements_by_reason", "time_to_detect", "undelivered_spend",
                     "correction_lag", "review_time", "recovered_value", "repeat_use"), "records"),
}


def measures(cut: Cut, rows: Iterable[Mapping[str, Any]], reviews: Iterable[Mapping[str, Any]], *,
             now: datetime) -> dict[str, Any]:
    """``rows`` are stored revisions and ``reviews`` the reviews on record. Both say when something became known."""
    rows, reviews = list(rows), list(reviews)
    steps = counts(cut, rows)["registry"]
    return {
        "stage_conversion": {k: steps[k] for k in ("listed", "answered", "finished_a_paid_job", "had_a_repeat_buyer")},
        "missing_coverage": [k for k, v in steps.items() if v is None],
        "independent_cost_coverage": dict(sorted(Counter(
            tally(cut, [k], i).coverage for k in cut.mandates for i in cut.periods).items())),
        "retained_payers": _retained(cut),
        "sponsor_dependence": _sponsors(cut),
        "disagreements_by_reason": dict(sorted(Counter(q["reason"] for q in cut.quarantined).items())),
        "time_to_detect": _days(_revocations(rows)),
        "undelivered_spend": _undelivered(cut, now),
        "correction_lag": _days(_corrections(rows)),
        "review_time": _days((r["opened_at"], r["closed_at"]) for r in reviews if r.get("closed_at")),
        "recovered_value": _recovered(cut, reviews),
        "repeat_use": {"reviewers": len(by := Counter(r["opened_by"] for r in reviews)),
                       "came_back": sum(n > 1 for n in by.values())},
    }


def _days(pairs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    days = [max((parse_time(b, "end") - parse_time(a, "start")).days, 0) for a, b in pairs]
    return {"count": len(days), "median_days": median(days) if days else None, "longest_days": max(days, default=None)}


def _retained(cut: Cut) -> list[dict[str, int]]:
    """Independent payers of each period who paid again in the next one."""
    paid = [{p for p, v in tally(cut, cut.mandates, i).payers.items() if v > 0} for i in cut.periods]
    return [{"index": i + 1, "of": len(a), "kept": len(a & b)} for i, (a, b) in enumerate(zip(paid, paid[1:], strict=False))]


def _sponsors(cut: Cut) -> dict[str, str]:
    """Money put in by funders next to money earned from independent customers."""
    seen = [tally(cut, cut.mandates, i) for i in cut.periods]
    funded = sum(t.totals[k] for t in seen for k in ("seed", "debt", "subsidy", "paid_by_others"))
    return {"funded": str(funded), "of": str(funded + sum(max(0, t.independent) for t in seen))}


def _revocations(rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """From the end of a permission or role to the first record that says so."""
    first: dict[tuple[str, str], str] = {}
    for r in sorted(rows, key=lambda r: int(r["revision"])):
        held = r.get("body") or {}
        ended: Optional[str] = held.get("revoked_at" if r["kind"] == "mandate" else "withdrawn_at")
        if r["kind"] in ("mandate", "account_link") and ended:
            first.setdefault((r["key"], ended), r["recorded_at"])
    return [(ended, known) for (_, ended), known in first.items()]


def _corrections(rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, str]]:
    first = {r["key"]: r["recorded_at"] for r in rows if int(r["revision"]) == 1}
    return [(first[r["key"]], r["recorded_at"]) for r in rows
            if int(r["revision"]) > 1 and r["state"] == "active" and r["key"] in first]


def _undelivered(cut: Cut, now: datetime) -> dict[str, Any]:
    """Money still paid on orders that are past due with no delivery on record."""
    money, late = order_money(cut, now), []
    for key, e in cut.engagements.items():
        if key in money and money[key].held and e.due_at and parse_time(e.due_at, "due") < now and delivery(e, now) == "no":
            late.append(key)
    known = [n for k in late if (n := money[k].net) is not None]
    return {"orders": len(late), "amount": str(sum(known)), "not_known": len(late) - len(known)}


def _recovered(cut: Cut, reviews: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Proven refunds on a payment or an order that arrived after someone opened a review of it."""
    known, opened = cut.by_operation(), {}
    for r in reviews:
        for name in (r.get("operation"), r.get("order")):
            if name:
                opened[name] = min(opened.get(name, r["opened_at"]), r["opened_at"], key=lambda t: parse_time(t, "opened"))
    total, refunds = 0, 0
    for x in cut.lines:
        sale = known.get(x.record.original or "")
        if x.record.line_kind != "refund" or x.record.stage != "collected" or x.record.verification not in SUPPORTED \
                or x.value is None or sale is None:
            continue
        since = [parse_time(opened[n], "opened") for n in (sale.operation, *orders_of(sale.record)) if n in opened]
        if since and min(since) <= x.at:
            total, refunds = total + x.value, refunds + 1
    return {"refunds": refunds, "amount": str(total)}


__all__ = ["SOURCES", "measures"]
