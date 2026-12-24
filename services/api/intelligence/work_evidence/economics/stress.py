"""Stress lab: the same records with something taken away or made dearer.

A scenario changes the lines of a cut and reads it again with the same engine.
It says what the answer would have been. It does not say what will happen.

Only integers are used. Costs round up and receipts round down, line by line, so
a scenario never looks better than it is. Every gap in the real records stays a
gap, so a scenario cannot turn ``unknown`` into an answer.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from dataclasses import replace
from typing import Any, Iterable, Mapping, Optional

from ..contracts import iso
from .engine import Cut, CutLine, overall, scopes, show_tally, tally

LABEL = "A scenario, not a forecast."
ROUNDING = "Costs are rounded up and receipts are rounded down, one line at a time."
MAX_SHOCKS = 20
ERRORS: dict[str, str] = {
    "bad_shock": "A shock has a missing, extra or unknown field.",
    "bad_percent": "A percent must be a whole number from -100 to 1000.",
    "too_many_shocks": f"A scenario takes at most {MAX_SHOCKS} shocks.",
    "unknown_payer": "This payer has no sale in this scope.",
    "no_paying_customer": "No independent payer has paid in this scope.",
    "unknown_category": "This scope has no cost in this category.",
}
NOT_COVERED = {"unknown": "The answer is unknown, so there is no breaking point to find.",
               "shortfall": "This period is already not covered."}
_FIELDS = {"lose_payer": {"payer"}, "sponsor_leaves": set(), "cost_change": {"category", "percent"},
           "receipts_change": {"percent"}, "supplier_change": {"percent"}}
_SUPPORT = ("seed", "debt", "subsidy")


def stress(cut: Cut, scope: str, shocks: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Read one scope before and after ``shocks``, applied in the order given.

    Raises ``KeyError("scope_not_found")``, or ``ValueError`` with a code from ``ERRORS``.
    ``break_points`` describe the scenario; with no shocks they describe the records.
    """
    readable = scopes(cut)
    if scope not in readable:
        raise KeyError("scope_not_found")
    keys, wanted = readable[scope], [_checked(s) for s in shocks]
    if len(wanted) > MAX_SHOCKS:
        raise ValueError("too_many_shocks")
    lines, changes = list(cut.lines), []
    for shock in wanted:
        lines, said = _apply(cut, keys, lines, shock)
        changes.append(said)
    after_cut = cut.with_lines(lines)
    before, gaps = _read(cut, keys), [tally(cut, keys, i).gaps for i in cut.periods]
    after = _read(after_cut, keys, gaps)
    for old, new in zip(before, after):
        if old["coverage"] != new["coverage"]:
            changes.append(f"Period {old['index'] + 1} goes from {old['coverage']} to {new['coverage']}.")
    return {
        "scope": scope, "label": LABEL, "rounding": ROUNDING, "unit": cut.unit, "decimals": cut.decimals,
        "shocks": wanted, "changes": changes,
        "before": {"periods": before, "independent_coverage": overall(p["coverage"] for p in before)},
        "after": {"periods": after, "independent_coverage": overall(p["coverage"] for p in after)},
        "break_points": [_break_point(after_cut, keys, p) for p in after],
    }


def _checked(shock: Mapping[str, Any]) -> dict[str, Any]:
    kind = shock.get("kind") if isinstance(shock, Mapping) else None
    if not isinstance(kind, str) or kind not in _FIELDS or set(shock) != _FIELDS[kind] | {"kind"}:
        raise ValueError("bad_shock")
    if any(not isinstance(shock[f], str) or not shock[f] for f in _FIELDS[kind] - {"percent"}):
        raise ValueError("bad_shock")
    if "percent" in shock and (type(shock["percent"]) is not int or not -100 <= shock["percent"] <= 1000):
        raise ValueError("bad_percent")
    return dict(shock)


# ------------------------------------------------------------------ shocks

def _apply(cut: Cut, keys: frozenset[str], lines: list[CutLine], shock: Mapping[str, Any]) -> tuple[
        list[CutLine], str]:
    kind = shock["kind"]
    if kind == "lose_payer":
        payer = _payer(cut, keys, lines, shock["payer"])
        sales = {x.operation for x in lines if x.record.payer == payer and x.record.line_kind == "sale"}
        return ([x for x in lines if x.operation not in sales and x.record.original not in sales],
                f"Every sale to {payer}, and every refund of one, is taken out.")
    if kind == "sponsor_leaves":
        inside = _insiders(cut, keys)
        kept = [x if x.record.paid_by is None or x.record.paid_by in inside
                else replace(x, record=x.record.model_copy(update={"paid_by": None}))
                for x in lines if x.record.line_kind not in _SUPPORT]
        return kept, ("Seed money, debt and sponsor money are taken out, and the team pays the costs others paid. "
                      "The independent margin stays the same, because it never counted that help. "
                      "The result with support falls.")
    percent = shock["percent"]
    if kind == "receipts_change":
        return [_scaled(x, percent) if x.record.mandate in keys and x.record.line_kind in ("sale", "refund") else x
                for x in lines], f"Sales and their refunds change by {percent}%."
    if kind == "supplier_change":
        return [_scaled(x, percent) if x.record.line_kind == "hire" and x.record.mandate in keys
                and x.record.supplier not in keys else x for x in lines], (
            f"Bills from suppliers outside this scope change by {percent}%.")
    category = shock["category"]
    hit = {x.operation for x in lines if x.record.line_kind == "cost" and x.record.mandate in keys
           and category in ("*", x.record.category)}
    if not hit and category != "*":
        raise ValueError("unknown_category")
    named = "All costs change" if category == "*" else f"The {category} cost changes"
    return [_scaled(x, percent) if x.operation in hit else x for x in lines], f"{named} by {percent}%."


def _payer(cut: Cut, keys: frozenset[str], lines: list[CutLine], name: str) -> str:
    if name != "largest":
        if not any(x.record.payer == name and x.record.line_kind == "sale" and x.record.mandate in keys for x in lines):
            raise ValueError("unknown_payer")
        return name
    paid: Counter[str] = Counter()
    for period in cut.periods:
        paid.update(tally(cut.with_lines(lines), keys, period).payers)
    top = max(((value, payer) for payer, value in paid.items() if value > 0), default=None)
    if top is None:
        raise ValueError("no_paying_customer")
    return top[1]


def _scale(value: int, percent: int, *, up: bool) -> int:
    scaled = value * (100 + percent)
    return -(-scaled // 100) if up else scaled // 100


def _scaled(line: CutLine, percent: int) -> CutLine:
    """Only the value the engine adds up changes. The record keeps what was reported."""
    if line.value is None:
        return line
    return replace(line, value=_scale(line.value, percent, up=line.record.line_kind != "sale"))


def _insiders(cut: Cut, keys: frozenset[str]) -> set[str]:
    held = [cut.mandates[k] for k in keys]
    return set(keys) | {m.actor_ref for m in held} | {m.organization for m in held}


# ------------------------------------------------------------------ reads

def _read(cut: Cut, keys: frozenset[str], known_gaps: Optional[list[set[str]]] = None) -> list[dict[str, Any]]:
    out, inside = [], _insiders(cut, keys)
    for period in cut.periods:
        found = tally(cut, keys, period)
        if known_gaps is not None:
            found.gaps |= known_gaps[period]
        shown = show_tally(cut, found, period)
        paid = sum(x.value or 0 for x in cut.lines
                   if x.period == period and x.record.line_kind == "cost" and x.record.mandate in keys
                   and x.record.stage in ("incurred", "settled") and x.record.paid_by not in {None, *inside})
        support = paid + sum(found.totals[name] for name in _SUPPORT)
        out.append({**shown, "support": str(support),
                    "result_with_support": str(int(shown["service_margin"]) + support)})
    return out


def _break_point(cut: Cut, keys: frozenset[str], period: Mapping[str, Any]) -> dict[str, Any]:
    """The smallest whole-percent moves, one at a time, that end a covered period."""
    head = {"index": period["index"], "start": iso(cut.bounds[period["index"]]), "coverage": period["coverage"]}
    if period["coverage"] != "covered":
        return {**head, "receipts_drop_percent": None, "cost_rise_percent": None,
                "reason": NOT_COVERED[period["coverage"]]}
    known = cut.by_operation()
    sales: list[int] = []
    refunds: list[int] = []
    spend: list[int] = []
    for x in cut.lines:
        row, value = x.record, x.value or 0
        if x.period != period["index"] or row.mandate not in keys:
            continue
        if row.line_kind == "cost" and row.stage in ("incurred", "settled") or (
                row.line_kind == "hire" and row.stage in ("billed", "settled") and row.supplier not in keys):
            spend.append(value)
        elif row.line_kind in ("sale", "refund") and row.stage == "collected":
            sale = known[str(row.original)] if row.line_kind == "refund" else x
            if cut.relations.get(str(sale.record.payer)) == "independent":
                (refunds if row.line_kind == "refund" else sales).append(value)
    earned, spent = sum(sales) - sum(refunds), sum(spend)

    def short(rise: int) -> bool:
        return earned < sum(_scale(v, rise, up=True) for v in spend)

    # Rounding up can only bring this bound closer, so the answer is at or below it.
    bound = (earned - spent) * 100 // spent + 1
    drop = next(p for p in range(1, 101) if sum(_scale(v, -p, up=False) for v in sales)
                - sum(_scale(v, -p, up=True) for v in refunds) < spent)
    return {**head, "receipts_drop_percent": drop,
            "cost_rise_percent": bisect_left(range(1, bound + 1), True, key=short) + 1, "reason": None}


__all__ = ["ERRORS", "LABEL", "MAX_SHOCKS", "ROUNDING", "stress"]
