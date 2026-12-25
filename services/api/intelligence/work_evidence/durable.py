"""Whether an accepted case stayed accepted for seven days, and what such a case cost (pure; no I/O).

``rows`` are what the case tool and its reviewers reported: ``case_id``, ``kind`` (a case event, or a
reviewer's verdict), ``at``, ``id`` and ``source``. ``as_of`` shows the record as it stood then: what
happened later is left out. Silence counts as follow-up only while the case tool goes on reporting.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional

from .contracts import iso, parse_time
from .scorecard import _costs

FOLLOW_UP = timedelta(days=7)
#: A case that nobody accepted this long after it was opened is counted as not resolved.
RESOLUTION = timedelta(days=14)
_BACK = frozenset({"reopened", "returned"})


def case_history(events: Iterable[Mapping[str, Any]], verdicts: Iterable[Mapping[str, Any]],
                 case_of: Mapping[str, str], *, as_of: Any) -> list[dict[str, Any]]:
    """What the case tool and reviewers reported, by case. An annotation counts only where the case tool had given
    no verdict by ``as_of``: a later one does not rewrite the earlier record."""
    now = parse_time(as_of, "as_of")
    said = [(case_of[v["attempt_id"]], v) for v in verdicts
            if v.get("attempt_id") in case_of and parse_time(v["at"], "at") <= now]
    observed = {case_id for case_id, v in said if v.get("source") == "case_tool"}
    return [
        *({"case_id": e["case_id"], "kind": e["kind"], "at": e["at"], "id": e["event_id"], "source": "case_tool"}
          for e in events if e.get("source") == "case_tool"),
        *({"case_id": case_id, "kind": v["verdict"], "at": v["at"], "id": v["verdict_id"], "source": v.get("source")}
          for case_id, v in said if v.get("source") == "case_tool" or case_id not in observed)]


def durable_acceptance(opened: Mapping[str, Any], rows: Iterable[Mapping[str, Any]], *, as_of: Any) -> dict[str, Any]:
    """Each case by its first acceptance: ``held``, ``taken_back``, ``pending``, ``unknown``, ``open`` or ``not_accepted``.

    ``opened``: each case with the time it was recorded as opened. A case that nothing was ever reported about
    runs out of time from there too."""
    now = parse_time(as_of, "as_of")
    seen = {(row["case_id"], row["id"]): row for row in rows if parse_time(row["at"], "at") <= now}
    ordered = sorted(((parse_time(row["at"], "at"), row) for row in seen.values()), key=lambda item: (item[0], str(item[1]["id"])))
    heard = max((at for at, row in ordered if row.get("source") == "case_tool"), default=None)
    cases, held, over = [], 0, 0
    for case_id, since in opened.items():
        mine = [(at, row["kind"]) for at, row in ordered if row["case_id"] == case_id]
        accepted = next((at for at, kind in mine if kind == "accepted"), None)
        lost: Optional[str] = None
        if accepted is None:
            state = "not_accepted" if now >= parse_time(since, "opened_at") + RESOLUTION else "open"
        else:
            until = accepted + FOLLOW_UP
            lost = next((kind for at, kind in mine if accepted <= at <= until and kind in _BACK), None)
            if lost:
                state = "taken_back"
            elif now < until:
                state = "pending"
            else:
                state = "held" if heard is not None and heard >= until else "unknown"
            if now >= until and state != "unknown":
                over += 1
                held += state == "held"
        cases.append({"case_id": case_id, "state": state, "accepted_at": iso(accepted) if accepted else None, "lost_to": lost})
    count = {state: sum(case["state"] == state for case in cases) for state in ("pending", "unknown", "open", "not_accepted")}
    return {"as_of": iso(now), "days": FOLLOW_UP.days, "numerator": held, "denominator": over,
            "rate": round(held / over, 4) if over else None, "withheld": None if over else "no_case_followed_for_seven_days",
            **count, "cases": cases}


def _plain(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.000001")).normalize(), "f")


def cost_per_durable_resolution(kept: Mapping[str, Any], costs: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """What one case that stayed accepted cost, with the cost of those that did not. Currencies are never added up.

    Withheld while a case can still change, and when a case has no recorded cost or no cost for the reviewer."""
    ids = {case["case_id"] for case in kept["cases"]}
    costs = [cost for cost in costs if cost.get("case_id") in ids and cost.get("stage") != "estimated"]
    kinds: dict[str, set[Any]] = {case_id: set() for case_id in ids}
    for cost in costs:
        kinds[str(cost["case_id"])].add(cost.get("kind"))
    not_priced = sum("reviewer" not in found or len(found) < 2 for found in kinds.values())
    withheld = ("follow_up_not_over" if kept["pending"] or kept["open"] else "history_unknown" if kept["unknown"]
                else "cost_not_complete" if not_priced else None if kept["numerator"] else "no_durable_resolution")
    totals = dict(sorted(_costs(costs).items()))
    return {"resolved": kept["numerator"], "of": len(ids), "not_priced": not_priced, "withheld": withheld,
            "total": {asset: _plain(total) for asset, total in totals.items()},
            "per_resolution": None if withheld else {asset: _plain(total / kept["numerator"]) for asset, total in totals.items()}}


__all__ = ["case_history", "cost_per_durable_resolution", "durable_acceptance"]
