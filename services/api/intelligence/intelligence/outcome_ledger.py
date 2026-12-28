"""Outcome ledger aggregation helpers for tenant and Kyber views."""
from __future__ import annotations

from collections import defaultdict
from math import isfinite
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from shared.temporal.instant import coerce_utc_lenient, parse_instant_strict


def _parse_dt(value: str | None) -> datetime | None:
    return coerce_utc_lenient(value)


def _sum(values: list[float | int | None]) -> float | None:
    if not values or None in values:
        return None
    try:
        total = sum(Decimal(str(v)) for v in values)
        return float(round(total, 2)) if total.is_finite() and isfinite(float(total)) else None
    except (InvalidOperation, ValueError, OverflowError):
        return None


def _amount(rows: list[dict], *, expected: bool = False) -> float | None:
    currencies = {(row.get("recommended_action") or {}).get("currency") if expected else row.get("currency")
                  for row in rows}
    if len(currencies) != 1 or (len(rows) > 1 and not all(currencies)):
        return None
    return _sum([row.get("expected_value" if expected else "value") for row in rows])


def _compare_claim(rec: dict, decisions: list, actions: list, outcomes: list) -> dict:
    """Only an explicitly additive claim permits combining separate observations."""
    unknown = {"state": "unknown", "causal": False, "difference": None}
    if not outcomes:
        return {**unknown, "reason": "no_observations"}
    candidate = rec.get("recommended_action") or {}
    window = candidate.get("expected_window")
    checks = [_compare_one(rec, decisions, actions, row) for row in outcomes]
    for check in checks:
        if check["state"] != "observed":
            return check
    if len({c["action_id"] for c in checks}) != 1:
        return {**unknown, "reason": "multiple_executions"}
    action_id = checks[0]["action_id"]
    decision_id = next(a["decision_id"] for a in actions if a.get("action_id") == action_id)
    selected = next(d["selected_action"] for d in decisions if d.get("decision_id") == decision_id)
    if len(outcomes) == 1 and window is None and selected.get("expected_window") is None:
        return checks[0]
    if not window or window != selected.get("expected_window"):
        return {**unknown, "reason": "claim_window_unverified"}
    if len(outcomes) > 1 and (candidate.get("value_aggregation") != "sum" or selected.get("value_aggregation") != "sum"):
        return {**unknown, "reason": "aggregation_unverified"}
    try:
        start, end = (parse_instant_strict(window[key]) for key in ("start", "end"))
    except (KeyError, TypeError, ValueError):
        return {**unknown, "reason": "invalid_claim_window"}
    ordered = sorted(outcomes, key=lambda row: parse_instant_strict(row["observed_window"]["start"]))
    cursor = start
    total = Decimal(0)
    for row in ordered:
        interval = row["observed_window"]
        if parse_instant_strict(interval["start"]) != cursor:
            return {**unknown, "reason": "gap_or_overlap"}
        cursor = parse_instant_strict(interval["end"])
        total += Decimal(str(row["value"]))
    if cursor != end:
        return {**unknown, "reason": "incomplete_window"}
    return {**checks[0], "outcome_id": ordered[0]["outcome_id"] if len(ordered) == 1 else None,
            "outcome_ids": [row["outcome_id"] for row in ordered],
            "observed": str(total), "difference": str(total - Decimal(str(rec["expected_value"])))}


def _compare_one(rec: dict, decisions: list, actions: list, outcome: dict) -> dict:
    """Align a single priced observation with the actual accepted recommendation."""
    unknown = {"state": "unknown", "causal": False, "difference": None}
    linked = [a for a in actions if a.get("action_id") and a["action_id"] == outcome.get("action_id")]
    if len(linked) != 1 or linked[0].get("status") != "executed":
        return {**unknown, "reason": "execution_unverified"}
    action = linked[0]
    matches = [d for d in decisions if d.get("decision_id") and d["decision_id"] == action.get("decision_id")]
    if len(matches) != 1 or matches[0].get("decision_status") != "approved":
        return {**unknown, "reason": "approval_unverified"}
    decision = matches[0]
    candidate = rec.get("recommended_action") or {}
    selected = decision.get("selected_action") or {}
    tenant = rec.get("tenant_id")
    subject = (rec.get("entity_id"), rec.get("population_id"))
    if (not tenant or not outcome.get("outcome_id")
            or selected.get("action_type") != candidate.get("action_type")
            or any(r.get("tenant_id") != tenant for r in (decision, action, outcome))
            or not any(subject) or subject != (outcome.get("entity_id"), outcome.get("population_id"))
            or not candidate.get("action_key") or selected.get("action_key") != candidate["action_key"]
            or action.get("recommendation_id") not in (None, rec.get("recommendation_id"))
            or not candidate.get("action_type") or candidate["action_type"] != action.get("action_type")
            or not outcome.get("outcome_type") or outcome["outcome_type"] != rec.get("recommendation_type")):
        return {**unknown, "reason": "scope_mismatch"}
    currency = candidate.get("currency")
    if not currency or currency != outcome.get("currency") or selected.get("currency") != currency:
        return {**unknown, "reason": "currency_unverified"}
    try:
        window = outcome["observed_window"]
        if not (parse_instant_strict(rec["computed_at"]) <= parse_instant_strict(decision["created_at"])
                <= parse_instant_strict(action["created_at"]) <= parse_instant_strict(window["start"])
                < parse_instant_strict(window["end"]) <= parse_instant_strict(outcome["computed_at"])):
            return {**unknown, "reason": "window_mismatch"}
        expected, observed = Decimal(str(rec["expected_value"])), Decimal(str(outcome["value"]))
        if any(row.get("expected_value") is not None and Decimal(str(row["expected_value"])) != expected
               for row in (candidate, selected)):
            return {**unknown, "reason": "expected_value_mismatch"}
        if not expected.is_finite() or not observed.is_finite():
            return {**unknown, "reason": "value_missing"}
    except (ValueError, TypeError, KeyError, InvalidOperation):
        return {**unknown, "reason": "invalid_or_missing_evidence"}
    return {"state": "observed", "causal": False, "currency": currency,
            "expected": str(expected), "observed": str(observed), "difference": str(observed - expected), "action_id": action["action_id"],
            "outcome_id": outcome.get("outcome_id")}


class OutcomeLedgerAggregator:
    def __init__(self, stale_after_days: int = 30) -> None:
        self.stale_after = timedelta(days=stale_after_days)

    def build(self, recommendations: list[dict[str, Any]], decisions: list[dict[str, Any]], actions: list[dict[str, Any]], outcomes: list[dict[str, Any]], feedback: list[dict[str, Any]] | None = None, playbooks: list[dict[str, Any]] | None = None, runs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        tenants = {r.get("tenant_id") for r in recommendations}
        if len(tenants) > 1:
            raise ValueError("a ledger must belong to a single tenant")
        if tenants:
            tenant = next(iter(tenants))
            def scoped(rows):
                return [r for r in rows if r.get("tenant_id") in (None, tenant)]
            decisions, actions, outcomes = scoped(decisions), scoped(actions), scoped(outcomes)
            feedback, playbooks, runs = scoped(feedback or []), scoped(playbooks or []), scoped(runs or [])
        # Identical deliveries are one observation. Conflicts for the same ID
        # invalidate the associated claims, regardless of arrival order.
        unique, anonymous, conflicts = {}, [], set()
        for outcome in outcomes:
            oid = outcome.get("outcome_id")
            if not oid:
                anonymous.append(outcome)
            elif unique.setdefault(oid, outcome) != outcome:
                conflicts.update((outcome.get("recommendation_id"), unique[oid].get("recommendation_id")))
        outcomes = [*unique.values(), *anonymous]
        if conflicts:
            outcomes = [o for o in outcomes if o.get("recommendation_id") not in conflicts]
        feedback = feedback or []
        playbooks = playbooks or []
        runs = runs or []
        decisions_by_rec: dict[str, list[dict[str, Any]]] = defaultdict(list)
        actions_by_decision: dict[str, list[dict[str, Any]]] = defaultdict(list)
        outcomes_by_rec: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for decision in decisions:
            decisions_by_rec[decision.get("recommendation_id", "")].append(decision)
        for action in actions:
            actions_by_decision[action.get("decision_id", "")].append(action)
        for outcome in outcomes:
            outcomes_by_rec[outcome.get("recommendation_id", "")].append(outcome)

        now = datetime.now(timezone.utc)
        viewed = [r for r in recommendations if r.get("status") in {"viewed", "decided"}]
        success = [o for o in outcomes if o.get("label") == "success"]
        failure = [o for o in outcomes if o.get("label") == "failure"]
        neutral = [o for o in outcomes if o.get("label") == "neutral"]
        stale_loops = []
        incomplete_loops = []
        failed_loops = []
        ledger_items = []
        for rec in recommendations:
            rid = rec.get("recommendation_id") or rec.get("id")
            rec_decisions = decisions_by_rec.get(rid, [])
            rec_actions = [a for d in rec_decisions for a in actions_by_decision.get(d.get("decision_id", ""), [])]
            rec_outcomes = outcomes_by_rec.get(rid, [])
            rec_created = _parse_dt(rec.get("created_at") or rec.get("computed_at"))
            is_stale = bool(rec_created and now - rec_created > self.stale_after and not rec_outcomes)
            is_incomplete = not rec_decisions or not rec_actions or not rec_outcomes
            if is_stale:
                stale_loops.append(rid)
            if is_incomplete:
                incomplete_loops.append(rid)
            if any(o.get("label") == "failure" for o in rec_outcomes):
                failed_loops.append(rid)
            comparison = _compare_claim(rec, rec_decisions, rec_actions, rec_outcomes)
            if rid in conflicts:
                comparison = {"state": "unknown", "reason": "conflicting_revision",
                              "difference": None, "causal": False}
            ledger_items.append({
                "recommendation_id": rid,
                "entity_id": rec.get("entity_id"),
                "recommendation_type": rec.get("recommendation_type"),
                "expected_value": rec.get("expected_value"),
                "observed_value": _amount(rec_outcomes),
                "claim_comparison": comparison,
                "decision_count": len(rec_decisions),
                "action_count": len(rec_actions),
                "outcome_count": len(rec_outcomes),
                "status": "failed" if rid in failed_loops else "stale" if is_stale else "incomplete" if is_incomplete else "complete",
            })

        confidence_deltas = [float(f.get("confidence_delta", 0.0)) for f in feedback]
        summary = {
            "recommendations_generated": len(recommendations),
            "recommendations_viewed": len(viewed),
            "decisions_recorded": len(decisions),
            "actions_logged": len(actions),
            "outcomes_observed": len(outcomes),
            "success_rate": round(len(success) / len(outcomes), 4) if outcomes else None,
            "failure_rate": round(len(failure) / len(outcomes), 4) if outcomes else None,
            "neutral_rate": round(len(neutral) / len(outcomes), 4) if outcomes else None,
            "expected_value": _amount(recommendations, expected=True),
            "observed_value": _amount(outcomes),
            "outcome_capture_rate": round(len({o.get("recommendation_id") for o in outcomes}) / len(recommendations), 4) if recommendations else None,
            "stale_loops": len(stale_loops),
            "incomplete_loops": len(incomplete_loops),
            "failed_loops": len(failed_loops),
            "confidence_delta_total": round(sum(confidence_deltas), 4),
        }
        return {
            "summary": summary,
            "items": ledger_items,
            "by_recommendation_type": self.group_by(recommendations, outcomes, "recommendation_type"),
            "by_entity": self.group_by(recommendations, outcomes, "entity_id"),
            "by_playbook": self.group_by_playbook(recommendations, outcomes, playbooks, runs),
            "confidence_deltas_over_time": feedback,
            "stale_loop_ids": stale_loops,
            "incomplete_loop_ids": incomplete_loops,
            "failed_loop_ids": failed_loops,
        }

    def group_by(self, recommendations: list[dict[str, Any]], outcomes: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
        rec_by_id = {r.get("recommendation_id") or r.get("id"): r for r in recommendations}
        expected, observed = defaultdict(list), defaultdict(list)
        for rec in recommendations:
            expected[str(rec.get(field) or "unknown")].append(rec)
        for outcome in outcomes:
            rec = rec_by_id.get(outcome.get("recommendation_id"), {})
            observed[str(rec.get(field) or outcome.get(field) or "unknown")].append(outcome)
        return [{"key": key, "recommendations": len(expected[key]), "outcomes": len(observed[key]),
                 "expected_value": _amount(expected[key], expected=True), "observed_value": _amount(observed[key])}
                for key in sorted(expected.keys() | observed.keys())]

    def group_by_playbook(self, recommendations: list[dict[str, Any]], outcomes: list[dict[str, Any]], playbooks: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rec_ids_by_run = {rid for run in runs for rid in run.get("recommendation_ids", [])}
        playbook_by_id = {p.get("playbook_id") or p.get("id"): p for p in playbooks}
        result = []
        for run in runs:
            rec_ids = set(run.get("recommendation_ids", []))
            run_recs = [r for r in recommendations if (r.get("recommendation_id") or r.get("id")) in rec_ids]
            run_outcomes = [o for o in outcomes if o.get("recommendation_id") in rec_ids]
            playbook = playbook_by_id.get(run.get("playbook_id"), {})
            result.append({
                "playbook_id": run.get("playbook_id"),
                "playbook_name": playbook.get("name", "unknown"),
                "run_id": run.get("run_id"),
                "recommendations": len(run_recs),
                "expected_value": _amount(run_recs, expected=True),
                "observed_value": _amount(run_outcomes),
                "stale": bool(run.get("status") in {"queued", "running"} and (_parse_dt(run.get("started_at")) or datetime.now(timezone.utc)) < datetime.now(timezone.utc) - self.stale_after),
            })
        if not result and rec_ids_by_run:
            return []
        return result
