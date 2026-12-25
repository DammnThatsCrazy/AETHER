"""Contract B: keep observed information apart from inferred intelligence.

A recommendation's lineage reads the decision loop's existing records
(recommendation, decisions, actions, dispatches, outcomes) and the evidence
behind them, and lays them out as stages, each in one layer and with one
claim, linked to the stages it was derived from:

======================  ===============================================  ==============
Layer                   Example                                          Claim
======================  ===============================================  ==============
observed_fact           a payment request occurred at 04:00 UTC          observed
resolved_context        an agent executed it on behalf of a customer     resolved
geographic_context      the agent ran in Virginia                        resolved
economic_outcome        the payment settled for $100                     observed
behavioral_inference    the agent often executes overnight               inferred
recommendation          review the agent's overnight spending policy     recommended
authorized_action       adjust the policy after approval                 authorized /
                                                                         executed / ...
measured_outcome        spending outside the window decreased            measured
======================  ===============================================  ==============

A stage never changes claim on its way up: an inference stays ``inferred``
however many stages cite it. ``integrity`` lists where the stored loop breaks
the order (a decision before its recommendation, an action without an approved
decision, an outcome measured on an action that never ran, a recommendation
resting only on inferences). The lineage is read-only and adds no new facts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

LINEAGE_VERSION = "lineage/v1"

LAYERS = (
    "observed_fact",
    "resolved_context",
    "geographic_context",
    "economic_outcome",
    "behavioral_inference",
    "recommendation",
    "authorized_action",
    "measured_outcome",
)

#: Recommendation evidence ``source_type`` -> (layer, claim).
EVIDENCE_LAYERS: dict[str, tuple[str, str]] = {
    "event": ("observed_fact", "observed"),
    "entity": ("resolved_context", "resolved"),
    "edge": ("resolved_context", "resolved"),
    "policy": ("resolved_context", "resolved"),
    "economic_state": ("economic_outcome", "observed"),
    "profile_signal": ("behavioral_inference", "inferred"),
    "ml_prediction": ("behavioral_inference", "inferred"),
    "attribution_path": ("behavioral_inference", "inferred"),
}

_EXECUTED_DISPATCH = {"dispatched", "delivered"}

#: How cautious each claim is; evidence may lower its source type's claim,
#: never raise it.
_CLAIM_CAUTION = {"observed": 0, "resolved": 1, "inferred": 2}
#: ``source_id`` prefixes of evidence that is an estimate whatever its source
#: type (records stored before evidence carried its own ``claim``).
_INFERRED_SOURCE_PREFIXES = ("ai_efficiency:",)


def evidence_layer_and_claim(item: dict[str, Any]) -> tuple[str, str]:
    """The (layer, claim) of one recommendation evidence item.

    The source type gives the default; the item's own ``claim`` (or a known
    estimate's ``source_id``) can only make it more cautious, so a detector's
    estimated savings never stands as an observed outcome.
    """
    layer, claim = EVIDENCE_LAYERS.get(str(item.get("source_type")), ("behavioral_inference", "inferred"))
    stated = item.get("claim")
    source_id = str(item.get("source_id") or "")
    if stated not in _CLAIM_CAUTION and source_id.startswith(_INFERRED_SOURCE_PREFIXES):
        stated = "inferred"
    if stated in _CLAIM_CAUTION and _CLAIM_CAUTION[stated] > _CLAIM_CAUTION[claim]:
        claim = stated
    return layer, claim


def _instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _stage(layer: str, claim: str, record_type: str, record_id: Any, *, at: Any = None,
           derived_from: Optional[list[str]] = None, summary: Optional[str] = None,
           **detail: Any) -> dict[str, Any]:
    return {
        "stage_id": f"{record_type}:{record_id}",
        "layer": layer,
        "claim": claim,
        "record_type": record_type,
        "record_id": record_id,
        "at": at,
        "derived_from": list(derived_from or []),
        "summary": summary,
        **{k: v for k, v in detail.items() if v is not None},
    }


def _issue(code: str, stage_id: str, severity: str = "violation", **detail: Any) -> dict[str, Any]:
    return {"code": code, "stage_id": stage_id, "severity": severity, **detail}


def _event_context_stages(event_stage_id: str, event_id: str, context: dict[str, Any]) -> list[dict]:
    stages: list[dict] = []
    actor = context.get("actor")
    if isinstance(actor, dict):
        performer = actor.get("performer") or {}
        principal = actor.get("principal") or {}
        stages.append(_stage(
            "resolved_context", "resolved", "event_actor", event_id,
            derived_from=[event_stage_id],
            summary=f"{performer.get('kind') or 'unknown'} performed it"
            + (" for its principal" if principal and principal != performer else ""),
            automation=actor.get("automation"), basis=actor.get("basis"),
            performer=performer or None, principal=principal or None,
        ))
    for fact in context.get("locations") or []:
        if not isinstance(fact, dict):
            continue
        # The canonical ``LocationFact`` shape: the place it resolved to is
        # ``place`` (finest) or ``region``, the legal one ``jurisdiction``.
        place = fact.get("place") if isinstance(fact.get("place"), dict) else {}
        region = fact.get("region") if isinstance(fact.get("region"), dict) else {}
        jurisdiction = fact.get("jurisdiction") if isinstance(fact.get("jurisdiction"), dict) else {}
        name = place.get("name") or region.get("name")
        subject = fact.get("subject_type") or "entity"
        role = fact.get("role") or "location"
        stages.append(_stage(
            "geographic_context", "resolved", "location_fact", fact.get("location_id"),
            at=fact.get("observed_at"), derived_from=[event_stage_id],
            summary=f"{subject} {role}" + (f" in {name}" if name else ""),
            role=fact.get("role"), subject_type=fact.get("subject_type"),
            place_name=name,
            region_type=(place.get("region_type") or region.get("region_type") or fact.get("region_type")),
            country_code=place.get("country_code") or region.get("country_code"),
            region_id=region.get("region_id"),
            jurisdiction=jurisdiction.get("name"),
            precision=fact.get("precision_class"),
            provider=fact.get("provider"),
            confidence=fact.get("confidence"),
        ))
    return stages


def build_lineage(
    recommendation: dict[str, Any],
    decisions: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    dispatches: list[dict[str, Any]],
    outcomes: list[dict[str, Any]],
    event_context: Optional[dict[str, dict[str, Any]]] = None,
    completeness: Optional[dict[str, bool]] = None,
) -> dict[str, Any]:
    """Lay one recommendation's loop out as layered, linked stages."""
    event_context = event_context or {}
    cut = completeness or {}
    # A partial read cannot prove an absence: an outcome's action may be one
    # the bounded read left out, and an action's run may be in an unread
    # dispatch. Those become ``*_unresolved`` warnings, never violations.
    actions_partial = bool(cut.get("decisions") or cut.get("actions"))
    dispatches_partial = bool(actions_partial or cut.get("dispatches"))
    stages: list[dict] = []
    issues: list[dict] = []
    rec_id = recommendation.get("recommendation_id") or recommendation.get("id")
    rec_at = recommendation.get("computed_at") or recommendation.get("created_at")
    rec_instant = _instant(rec_at)

    evidence_stage_ids: list[str] = []
    claims_seen: list[str] = []
    for item in recommendation.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        layer, claim = evidence_layer_and_claim(item)
        record_type = f"evidence_{item.get('source_type') or 'unknown'}"
        # The evidence item, not its source, is the stage: several findings can
        # cite one source reference (every finding of one detector shares
        # ``ai_efficiency:<detector>``), so the unique ``evidence_id`` keys it
        # and the source stays a field of its own.
        stage = _stage(layer, claim, record_type, item.get("evidence_id") or item.get("source_id"),
                       at=item.get("observed_at"), summary=item.get("summary"),
                       evidence_id=item.get("evidence_id"), source_id=item.get("source_id"),
                       weight=item.get("weight"))
        taken = {s["stage_id"] for s in stages}
        if stage["stage_id"] in taken:  # no evidence_id and a repeated source
            n = 2
            while f"{stage['stage_id']}#{n}" in taken:
                n += 1
            stage["stage_id"] = f"{stage['stage_id']}#{n}"
        stages.append(stage)
        evidence_stage_ids.append(stage["stage_id"])
        claims_seen.append(claim)
        observed = _instant(item.get("observed_at"))
        if observed and rec_instant and observed > rec_instant:
            issues.append(_issue("evidence_after_recommendation", stage["stage_id"],
                                 observed_at=item.get("observed_at"), computed_at=rec_at))
        if item.get("source_type") == "event" and item.get("source_id") in event_context:
            context_stages = _event_context_stages(stage["stage_id"], item["source_id"],
                                                   event_context[item["source_id"]])
            for context_stage in context_stages:
                # One place can be where several cited events happened: one
                # stage per fact, derived from every one of them, so stage
                # ids stay unique.
                earlier = next((s for s in stages if s["stage_id"] == context_stage["stage_id"]), None)
                if earlier is not None:
                    for parent in context_stage["derived_from"]:
                        if parent not in earlier["derived_from"]:
                            earlier["derived_from"].append(parent)
                    continue
                stages.append(context_stage)
                evidence_stage_ids.append(context_stage["stage_id"])

    finding_id = recommendation.get("finding_id")
    if finding_id:
        finding_stage = _stage("behavioral_inference", "inferred", "finding", finding_id,
                               summary="finding the recommendation was promoted from",
                               investigation_id=recommendation.get("investigation_id"))
        stages.append(finding_stage)
        evidence_stage_ids.append(finding_stage["stage_id"])

    action = recommendation.get("recommended_action") or {}
    rec_stage = _stage(
        "recommendation", "recommended", "recommendation", rec_id, at=rec_at,
        derived_from=evidence_stage_ids,
        summary=action.get("label") if isinstance(action, dict) else None,
        recommendation_type=recommendation.get("recommendation_type"),
        expected_outcome=recommendation.get("expected_outcome"),
        confidence=(recommendation.get("confidence") or {}).get("overall"),
        data_freshness=(recommendation.get("data_freshness") or {}).get("status"),
    )
    stages.append(rec_stage)
    if "observed" not in claims_seen:
        issues.append(_issue("recommendation_without_observed_evidence", rec_stage["stage_id"],
                             evidence_claims=sorted(set(claims_seen))))
    if (recommendation.get("data_freshness") or {}).get("status") == "stale":
        issues.append(_issue("stale_evidence", rec_stage["stage_id"], severity="warning"))

    decision_by_id: dict[str, dict] = {}
    for decision in decisions:
        status = decision.get("decision_status")
        claim = "authorized" if status == "approved" else (status or "unknown")
        selected = decision.get("selected_action") or {}
        stage = _stage("authorized_action", claim, "decision", decision.get("decision_id"),
                       at=decision.get("created_at"), derived_from=[rec_stage["stage_id"]],
                       summary=selected.get("label") if isinstance(selected, dict) else None,
                       decided_by=decision.get("actor_id"), reason=decision.get("reason"))
        stages.append(stage)
        decision_by_id[str(decision.get("decision_id"))] = decision
        decided = _instant(decision.get("created_at"))
        if decided and rec_instant and decided < rec_instant:
            issues.append(_issue("decision_before_recommendation", stage["stage_id"]))

    dispatches_by_action: dict[str, list[dict]] = {}
    for dispatch in dispatches:
        dispatches_by_action.setdefault(str(dispatch.get("action_id")), []).append(dispatch)

    action_by_id: dict[str, dict] = {}
    action_ran: dict[str, bool] = {}
    #: When each action first ran: its earliest dispatch that ran, so a queued
    #: action delivered days later is judged by its delivery, not its creation.
    action_ran_at: dict[str, datetime] = {}
    for item in actions:
        action_id = str(item.get("action_id"))
        decision = decision_by_id.get(str(item.get("decision_id")))
        status = item.get("status") or "planned"
        claim = "executed" if status == "executed" else status
        stage = _stage("authorized_action", claim, "action", action_id, at=item.get("created_at"),
                       derived_from=[f"decision:{item.get('decision_id')}"],
                       summary=item.get("action_type"), performed_by=item.get("actor_type"),
                       system=item.get("system"))
        stages.append(stage)
        action_by_id[action_id] = item
        ran = status == "executed"
        if decision is None or decision.get("decision_status") != "approved":
            issues.append(_issue("action_without_approved_decision", stage["stage_id"],
                                 decision_status=(decision or {}).get("decision_status")))
        acted = _instant(item.get("created_at"))
        decided = _instant((decision or {}).get("created_at"))
        if acted and decided and acted < decided:
            issues.append(_issue("action_before_decision", stage["stage_id"]))
        for dispatch in dispatches_by_action.get(action_id, []):
            d_status = dispatch.get("status") or "queued"
            d_stage = _stage("authorized_action", "executed" if d_status in _EXECUTED_DISPATCH else d_status,
                             "dispatch", dispatch.get("dispatch_id"),
                             at=dispatch.get("dispatched_at") or dispatch.get("created_at"),
                             derived_from=[stage["stage_id"]], summary=dispatch.get("target_type"))
            stages.append(d_stage)
            ran = ran or d_status in _EXECUTED_DISPATCH
            delivered = _instant(dispatch.get("dispatched_at")) if d_status in _EXECUTED_DISPATCH else None
            if delivered and (action_id not in action_ran_at or delivered < action_ran_at[action_id]):
                action_ran_at[action_id] = delivered
        action_ran[action_id] = ran

    for outcome in outcomes:
        action_id = str(outcome.get("action_id"))
        window = outcome.get("observed_window") or {}
        stage = _stage("measured_outcome", "measured", "outcome", outcome.get("outcome_id"),
                       at=outcome.get("computed_at"), derived_from=[f"action:{action_id}"],
                       summary=outcome.get("outcome_type"), label=outcome.get("label"),
                       value=outcome.get("value"), currency=outcome.get("currency"),
                       observed_window=window or None, provenance=outcome.get("provenance"))
        stages.append(stage)
        if action_id not in action_by_id:
            if actions_partial:
                issues.append(_issue("outcome_action_unresolved", stage["stage_id"], severity="warning"))
            else:
                issues.append(_issue("outcome_without_known_action", stage["stage_id"]))
            continue
        if outcome.get("label") in {"success", "failure"} and not action_ran.get(action_id):
            issues.append(_issue(
                "outcome_action_run_unresolved" if dispatches_partial else "outcome_on_unexecuted_action",
                stage["stage_id"], severity="warning" if dispatches_partial else "violation",
                action_status=action_by_id[action_id].get("status")))
        window_end = _instant(window.get("end") if isinstance(window, dict) else None)
        acted = action_ran_at.get(action_id) or _instant(action_by_id[action_id].get("created_at"))
        if window_end and acted and window_end < acted:
            issues.append(_issue("outcome_window_before_action", stage["stage_id"]))

    order = {layer: index for index, layer in enumerate(LAYERS)}
    stages.sort(key=lambda s: order[s["layer"]])
    by_claim: dict[str, int] = {}
    by_layer: dict[str, int] = {layer: 0 for layer in LAYERS}
    for stage in stages:
        by_claim[stage["claim"]] = by_claim.get(stage["claim"], 0) + 1
        by_layer[stage["layer"]] += 1
    violations = [i for i in issues if i["severity"] == "violation"]
    completeness = completeness or {}
    return {
        "version": LINEAGE_VERSION,
        "recommendation_id": rec_id,
        "layers": list(LAYERS),
        "stages": stages,
        "integrity": issues,
        "summary": {
            "by_claim": by_claim,
            "by_layer": by_layer,
            "measured": by_layer["measured_outcome"] > 0,
            "consistent": not violations,
        },
        "completeness": {"complete": not any(completeness.values()), "truncated": completeness},
    }
