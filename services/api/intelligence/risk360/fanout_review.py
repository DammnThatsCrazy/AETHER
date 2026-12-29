"""Descriptive behavioral review, independent of risk publication and adjudication."""
from __future__ import annotations

from typing import Any

from .fanout import ELEVATED_RATE, MIN_EVENTS, MIN_POPULATION, _shifted, validated_hour_totals

VERSION = "lineage_review/1"
MIN_RECENT_DENIALS = 3
MIN_POINTS = 5


def _counts(data: dict, keys: tuple[str, ...]) -> bool:
    return all(type(data.get(k)) is int and data[k] >= 0 for k in keys)


def _consistent(context: dict, activity: dict, volume: int, denied: int) -> bool:
    if not _counts(context, ("active_agents", "denied_agents", "repeat_agents",
                             "out_of_scope_denied_agents", "largest_denied_sibling_group")):
        return False
    active = context["active_agents"]
    affected = context["denied_agents"]
    repeated = context["repeat_agents"]
    overlap = context["out_of_scope_denied_agents"]
    return (
        0 < active <= min(volume, activity["agent_count"])
        and affected <= min(active, denied)
        and bool(affected) == bool(denied)
        and active - affected <= volume - denied
        and repeated <= min(affected, denied - affected)
        and bool(repeated) == (denied > affected)
        and context["largest_denied_sibling_group"] <= affected
        and overlap <= min(affected, activity["out_of_scope_agents"])
        and affected - overlap <= activity["agent_count"] - activity["out_of_scope_agents"]
    )


def behavioral_review(summary: dict[str, Any], triggers: set[str]) -> dict[str, Any]:
    """Compare two recent UTC hours to preceding, non-overlapping hours for this principal.

    Points describe observed patterns, not independent trials or intent probabilities.
    An incomplete review abstains even when a separate policy signal must be published.
    """
    result = dict(version=VERSION, shadow=True, policy_alert=bool(triggers), points=None,
                  threshold=MIN_POINTS, reasons=[], additional_review=None, baseline=None, recent=None)
    a = summary.get("activity") or {}
    if (not _counts(a, ("event_count", "denied_event_count", "agent_count",
                        "out_of_scope_agents", "revoked_agent_activity"))
            or a["denied_event_count"] > a["event_count"]
            or max(a["out_of_scope_agents"], a["revoked_agent_activity"]) > a["agent_count"]):
        return {**result, "coverage": "invalid_counts"}
    hours = a.get("decision_hours")
    if validated_hour_totals(hours, summary.get("disclosure"), a["event_count"], a["denied_event_count"]) is None:
        return {**result, "coverage": "missing_or_incomplete_history"}
    prior_n = sum(row["events"] for row in hours[:-2])
    prior_d = sum(row["denied"] for row in hours[:-2])
    populated = sum(row["events"] > 0 for row in hours[:-2])
    n = hours[-1]["events"] + hours[-2]["events"]
    d = hours[-1]["denied"] + hours[-2]["denied"]
    result["baseline"] = dict(start=hours[0]["start"], end=hours[-2]["start"], populated_hours=populated,
                              events=prior_n, denied=prior_d, rate=prior_d / prior_n if prior_n else None)
    result["recent"] = dict(start=hours[-2]["start"], events=n, denied=d, rate=d / n if n else None)
    if not n or prior_n < MIN_EVENTS or populated < 2:
        return {**result, "coverage": "insufficient_history"}
    ctx = a.get("recent_denial_context")
    if ctx is None:
        return {**result, "coverage": "missing_graph_context"}
    if not isinstance(ctx, dict) or not _consistent(ctx, a, n, d):
        return {**result, "coverage": "inconsistent_graph_context"}
    if a["agent_count"] < MIN_POPULATION:
        return {**result, "coverage": "small_population"}

    pressure = d >= MIN_RECENT_DENIALS and d / n >= ELEVATED_RATE
    increase = d / n > prior_d / prior_n and _shifted(n, d, prior_n, prior_d)
    spread = ctx["denied_agents"] >= 2
    evidence = {
        "recent_denial_pressure": pressure,
        "above_personal_baseline": increase,
        "multiple_denied_agents": spread,
        "shared_verified_parent": ctx["largest_denied_sibling_group"] >= 2,
        "denials_in_both_hours": all(row["denied"] for row in hours[-2:]),
        "repeated_on_agent": ctx["repeat_agents"] > 0,
        "scope_and_denial_on_same_agent": ctx["out_of_scope_denied_agents"] > 0,
    }
    reasons = [key for key, observed in evidence.items() if observed]
    candidate = pressure and increase and spread and len(reasons) >= MIN_POINTS
    return {**result, "coverage": "complete", "points": len(reasons), "reasons": reasons,
            "additional_review": candidate and not triggers}
