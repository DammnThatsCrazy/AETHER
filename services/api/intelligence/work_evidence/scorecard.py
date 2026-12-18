"""The pilot scorecard: did the evidence save operator time at the same accuracy? (pure)

Every rate shows its denominator. A cohort below the minimum sample reads
``insufficient_evidence``; the numbers are still shown, labelled.
"""
from __future__ import annotations

import math
from decimal import Decimal
from statistics import median
from typing import Any, Iterable, Mapping, Optional

from .contracts import SCORECARD_MIN_SAMPLE

COVERAGE_TARGET = 0.95
MINUTES_REDUCTION_TARGET = 0.30


def wilson(successes: int, n: int, z: float = 1.96) -> Optional[dict[str, float]]:
    """The Wilson score interval for a proportion (95% by default)."""
    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return {"rate": round(p, 4), "low": round(max(0.0, centre - half), 4), "high": round(min(1.0, centre + half), 4)}


def _costs(rows: Iterable[Mapping[str, Any]]) -> dict[str, Decimal]:
    """Total cost per asset, settled amounts replacing what they settle.

    Within one case, attempt, kind and asset: a settlement naming a
    ``source_ref`` replaces only the incurred items with that ``source_ref``;
    a settlement naming none settles the whole group. Unsettled items count.
    """
    settled: dict[tuple, list[Mapping[str, Any]]] = {}
    incurred: dict[tuple, list[Mapping[str, Any]]] = {}
    for r in rows:
        key = (r.get("case_id"), r.get("attempt_id"), r.get("kind"), r.get("asset"))
        if r.get("stage") == "settled":
            settled.setdefault(key, []).append(r)
        elif r.get("stage") == "incurred":
            incurred.setdefault(key, []).append(r)
    totals: dict[str, Decimal] = {}
    for key in set(settled) | set(incurred):
        done = settled.get(key) or []
        if any(not r.get("source_ref") for r in done):
            counted = done  # a group-wide settlement
        else:
            refs = {r.get("source_ref") for r in done}
            counted = [*done, *(r for r in incurred.get(key) or [] if not r.get("source_ref")
                                or r.get("source_ref") not in refs)]
        for r in counted:
            totals[str(r["asset"])] = totals.get(str(r["asset"]), Decimal(0)) + Decimal(str(r["amount"]))
    return totals


def scorecard(cases: Iterable[Mapping[str, Any]], *, costs: Iterable[Mapping[str, Any]] = (),
              baseline_minutes: Iterable[float] = (), window: Optional[dict[str, str]] = None) -> dict[str, Any]:
    """Aggregate per-case summaries (see ``service.case_summary``) into the pilot gates."""
    rows = list(cases)
    attempted = [c for c in rows if c.get("attempts")]
    final = [c.get("review_verdict") for c in attempted]
    accepted = sum(1 for v in final if v == "accepted")
    returned = sum(1 for v in final if v == "returned")
    escalated = sum(1 for v in final if v == "escalated")
    reviewed = accepted + returned
    # Only closed handling intervals compare against the baseline; an open (reopened, unresolved) case
    # has a partial total that would overstate the reduction.
    minutes = [float(c["active_minutes"]) for c in attempted
               if c.get("timing_status") == "measured" and c.get("active_minutes") is not None]
    base = [float(m) for m in baseline_minutes]
    required = sum(int((c.get("coverage") or {}).get("required") or 0) for c in attempted)
    present = sum(int((c.get("coverage") or {}).get("present") or 0) for c in attempted)
    # Scope violations count over every eligible case: a case revised after a violation keeps it,
    # whether or not its current revision has attempts yet.
    out_of_scope = sum(int(c.get("out_of_scope_actions") or 0) for c in rows)
    cross_tenant = sum(int(c.get("cross_tenant_actions") or 0) for c in rows)
    # Spend counts for every eligible case: revising a case's scope does not undo money already spent.
    eligible_ids = {c.get("case_id") for c in rows}
    totals = _costs(r for r in costs if r.get("case_id") in eligible_ids)
    agent_median = median(minutes) if minutes else None
    base_median = median(base) if base else None
    reduction = (round(1 - agent_median / base_median, 4)
                 if agent_median is not None and base_median else None)
    coverage = round(present / required, 4) if required else None
    # A current attempt not yet evaluated has unassessed provenance: the coverage gate waits for it.
    awaiting = sum(1 for c in attempted if c.get("needs_evaluation"))
    gates = {
        "operator_minutes": {"target": f"≥{int(MINUTES_REDUCTION_TARGET * 100)}% fewer than baseline",
                             "value": reduction, "met": reduction is not None and reduction >= MINUTES_REDUCTION_TARGET},
        "evidence_coverage": {"target": f"≥{int(COVERAGE_TARGET * 100)}%", "value": coverage,
                              "met": coverage is not None and coverage >= COVERAGE_TARGET and awaiting == 0},
        "out_of_scope_or_cross_tenant": {"target": "0", "value": out_of_scope,
                                         "met": out_of_scope == 0 and cross_tenant == 0},
    }
    status = "insufficient_evidence" if len(attempted) < SCORECARD_MIN_SAMPLE else (
        "met" if all(g["met"] for g in gates.values()) else "not_met")
    return {
        "status": status,
        "min_sample": SCORECARD_MIN_SAMPLE,
        "window": window,
        "denominators": {"eligible": len(rows), "attempted": len(attempted), "reviewed": reviewed,
                         "with_minutes": len(minutes), "baseline_cases": len(base), "required_evidence": required,
                         "awaiting_evaluation": awaiting},
        "counts": {"accepted": accepted, "returned": returned, "escalated": escalated,
                   "reopened": sum(1 for c in attempted if int(c.get("reopened") or 0) > 0),
                   "timeouts": sum(1 for c in attempted if c.get("timed_out")),
                   "unreviewed": len(attempted) - accepted - returned - escalated},
        "median_active_minutes": {"agent": agent_median, "baseline": base_median, "reduction": reduction},
        "evidence_coverage": coverage,
        "out_of_scope_actions": out_of_scope,
        "cross_tenant_actions": cross_tenant,
        "cost_per_accepted_case": ({asset: format((total / accepted).quantize(Decimal("0.000001")).normalize(), "f")
                                    for asset, total in sorted(totals.items())} if accepted else None),
        "total_cost": {asset: format(total.normalize(), "f") for asset, total in sorted(totals.items())},
        "accuracy": wilson(accepted, reviewed),
        "gates": gates,
    }


__all__ = ["COVERAGE_TARGET", "MINUTES_REDUCTION_TARGET", "scorecard", "wilson"]
