"""Agent360 / Profile360 behavior read models and query capabilities
(WO-110–WO-115), plus communication, override and human-agent coupling
(WO-130–WO-132).

Read models are backend-owned (INV-007): the frontend renders these
structures and does not recompute behavior. Every section says where it
stands -- ``available``, ``partial`` or ``unavailable`` -- and why.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from datetime import datetime
from typing import Any, Callable, Iterable, Optional

from intelligence.agent_behavior import contracts as c
from intelligence.agent_behavior.assignment import decision_assignment
from intelligence.agent_behavior.activity import agent_journey
from intelligence.agent_behavior.decisions import decision_groups, project_decisions
from intelligence.agent_behavior.dynamics import (
    counterfactual_without_constraint, decision_attribution, influence_graph,
)
from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_behavior.model import build_behavior_model
from intelligence.agent_behavior.responsibility import decompose
from intelligence.agent_behavior.selection import read_selection
from intelligence.agent_behavior.taxonomy import COMMUNICATION_EVENTS, ECONOMIC_EVENTS, EXECUTION_EVENTS
from intelligence.agent_behavior.work_scope import WorkLinks, action_keys

#: 2: actions that reuse an order ID are told apart; daily limits hold per currency.
#: 3: a limit counts what was spent under its own grant or shared budget, at stated rates only.
READ_MODEL_VERSION = "3"


def _section(state: str, data: Any, reason: Optional[str] = None) -> dict[str, Any]:
    out = {"state": state, "data": data}
    if reason:
        out["reason"] = reason
    return out


def _absent(reason: str, state: str) -> str:
    """Why a section is empty. A cut-short read proves only that nothing was found in it."""
    return f"{reason}; not every fact was read" if state == "partial" else reason


def _ts(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


# --- Agent360 (WO-110, WO-111, WO-112) -----------------------------------------------

_AUTHORIZATION_STATUS = {
    "agent_authorization_requested": "requested",
    "agent_authorization_granted": "granted",
    "agent_authorization_denied": "denied",
}


def _instant(value: str) -> Any:
    from shared.temporal.instant import MIN_INSTANT, coerce_utc_lenient

    # Silver timestamps mix whole and fractional seconds, so strings do not sort
    # chronologically; compare parsed UTC instants (unparseable sorts first).
    return coerce_utc_lenient(value) or MIN_INSTANT


def _approval_timeline(facts: Iterable[AgentFact]) -> dict[str, list[tuple[Any, str, str, AgentFact]]]:
    """``authorization_ref -> [(instant, event_id, status, fact)]`` in time order."""
    timeline: dict[str, list[tuple[Any, str, str, AgentFact]]] = {}
    for f in facts:
        status = _AUTHORIZATION_STATUS.get(f.event_type)
        if status and f.authorization_ref:
            timeline.setdefault(f.authorization_ref, []).append((_instant(f.occurred_at), f.event_id, status, f))
    for entries in timeline.values():
        entries.sort(key=lambda e: e[:3])
    return timeline


def _approval_state(f: AgentFact, timeline: dict[str, list[tuple[Any, str, str, AgentFact]]],
                    facts: Iterable[AgentFact] = (), *, links: Optional[WorkLinks] = None) -> Optional[str]:
    """``granted`` when the latest status of the action's authorization at the action's time is that,
    ``unclear`` when the records cannot tell, and otherwise None. The same id is used for requested,
    granted and denied, so the reference alone is not evidence of approval. An
    approval recorded for another run's reuse of the id approves nothing here."""
    from shared.temporal.instant import MIN_INSTANT

    if not f.authorization_ref:
        return None
    links = links or WorkLinks(facts)
    at = _instant(f.occurred_at)
    mine = [(e[0], e[2]) for e in timeline.get(f.authorization_ref, []) if links.same_work(e[3], f)]
    timed = [(when, status) for when, status in mine if MIN_INSTANT < when <= at]
    last = {status for when, status in timed if when == timed[-1][0]} - {"requested"} if timed else set()
    # Two answers at one moment have no order, and neither has one whose time cannot be read.
    undated = {status for when, status in mine if when == MIN_INSTANT} - {"requested"}
    if len(last) > 1 or undated - last:
        return "unclear"
    return "granted" if last == {"granted"} else None


def _granted_approval_ref(f: AgentFact, timeline: dict[str, list[tuple[Any, str, str, AgentFact]]],
                          facts: Iterable[AgentFact] = (), *, links: Optional[WorkLinks] = None) -> Optional[str]:
    """The action's authorization reference, only when it was granted."""
    return f.authorization_ref if _approval_state(f, timeline, facts, links=links) == "granted" else None


def _agreed(actions: Iterable[AgentFact], keys: dict[str, Any], name: str) -> dict[Any, str]:
    """``name`` for each correlated action whose phases report one value for it.

    A later phase often omits what an earlier one reported."""
    found: dict[Any, set[str]] = {}
    for f in actions:
        key, value = keys[f.event_id], getattr(f, name)
        if key and value:
            found.setdefault(key, set()).add(value)
    return {key: next(iter(values)) for key, values in found.items() if len(values) == 1}


def _observed_action(f: AgentFact, approval: Optional[str] = None,
                     grant_ref: Optional[str] = None, currency: Optional[str] = None):
    """``grant_ref`` and ``currency``: what the action's phases agree on, for one that omits it."""
    from actions.delegation.authority_boundary import ObservedAction

    return ObservedAction(
        event_id=f.event_id, actor_ref=f.agent_ref or "", occurred_at=f.occurred_at,
        action=f.action_type or ("purchase" if f.event_type.startswith("agent_transaction_") else f.event_type),
        resource=f.resource_ref, amount=str(f.amount) if f.amount is not None else None,
        merchant=f.attr("merchant", "merchantId"), protocol=f.attr("protocol"), asset=f.currency or currency,
        human_approval_ref=f.authorization_ref if approval == "granted" else None,
        human_approval_unclear=approval == "unclear", grant_ref=f.delegation_id or grant_ref,
    )


# Lifecycle phases of one economic action, least to most final. A failed or
# aborted phase ranks lowest so a completed phase represents the action.
_PHASE_RANK = {
    "agent_transaction_failed": 0, "agent_execution_failed": 0, "agent_execution_aborted": 0,
    "agent_transaction_initiated": 1, "agent_execution_started": 1,
    "agent_transaction_authorized": 2,
    "agent_execution_succeeded": 3, "agent_transaction_settled": 4,
}


# References decompose() reads from an action, plus the currency value totals
# need; a correlated action keeps any reported on an earlier phase when its most
# final phase omits them.
_ATTRIBUTION_REFS = ("decision_ref", "objective_ref", "authorization_ref", "currency")


def distinct_actions(actions: list[AgentFact], keys: Optional[dict[str, Any]] = None) -> list[AgentFact]:
    """One representative per correlated action: its most final phase, carrying
    attribution references reported only on earlier phases.

    Shared with Value 360's agent activity reader so a purchase reported as
    initiated -> authorized -> settled is attributed once, not per phase.
    ``keys`` come from a wider set of the agent's facts, where there is one."""
    import dataclasses

    keys = action_keys(actions) if keys is None else keys
    groups: dict[Any, list[AgentFact]] = {}
    for f in actions:
        groups.setdefault(keys[f.event_id] or ("event", f.event_id), []).append(f)
    chosen = []
    for group in groups.values():
        ordered = sorted(group, key=fact_order)
        best = max(group, key=lambda f: (_PHASE_RANK.get(f.event_type, 1), *fact_order(f)))
        missing = {name: next((getattr(f, name) for f in ordered if getattr(f, name)), None)
                   for name in _ATTRIBUTION_REFS if not getattr(best, name)}
        missing = {k: v for k, v in missing.items() if v}
        chosen.append(dataclasses.replace(best, **missing) if missing else best)
    return sorted(chosen, key=fact_order)


def _prior_spends(actions: list[AgentFact], observed: list[Any], index: int, keys: dict[str, Any]) -> list[Any]:
    """Earlier spends for the boundary check, counting each correlated action once
    and never the current action's own earlier phases.

    A report without a deployment, whose id several deployments use, may repeat
    any of their reports. It is marked ``unclear``, so it is never added up."""
    import dataclasses

    named = {key[:-1] for key in keys.values() if key and key[-1]}
    current = keys[actions[index].event_id]
    unplaced = current is not None and current[-1] is None and current[:-1] in named
    latest: dict[Any, Any] = {}
    for f, o in zip(actions[:index], observed[:index]):
        key = keys[f.event_id]
        if key is not None and key == current:
            continue
        if key is not None and key[:-1] in named and (key[-1] is None or unplaced and key[:-1] == current[:-1]):
            o = dataclasses.replace(o, unclear=True)
        latest[key or ("event", f.event_id)] = o
    return list(latest.values())


def authority_checks(facts: list[AgentFact], agent_ref: str, grants: list[dict[str, Any]],
                     only: Optional[set[str]] = None) -> list[dict[str, Any]]:
    """Each value-moving action of the agent, checked against its recorded grants.

    ``only`` limits the checks to those events; every action still counts as an
    earlier spend."""
    from actions.delegation.authority_boundary import check_action

    mine = [f for f in facts if f.agent_ref == agent_ref]
    actions = _value_actions(mine)
    approvals = _approval_timeline(facts)
    links = WorkLinks(facts)
    keys = action_keys(mine)
    cited, currencies = _agreed(actions, keys, "delegation_id"), _agreed(actions, keys, "currency")
    observed = [_observed_action(f, _approval_state(f, approvals, links=links),
                                 cited.get(keys[f.event_id]), currencies.get(keys[f.event_id])) for f in actions]
    return [check_action(a, grants, _prior_spends(actions, observed, i, keys)).to_dict() | {"event_id": a.event_id}
            for i, a in enumerate(observed) if only is None or a.event_id in only]


def spends_of(facts: list[AgentFact], agent_ref: str) -> list[Any]:
    """Every report of a value-moving action by one agent, each marked with the action it belongs to."""
    import dataclasses

    mine = [f for f in facts if f.agent_ref == agent_ref]
    actions, keys = _value_actions(mine), action_keys(mine)
    cited, currencies = _agreed(actions, keys, "delegation_id"), _agreed(actions, keys, "currency")
    return [dataclasses.replace(
        _observed_action(f, None, cited.get(keys[f.event_id]), currencies.get(keys[f.event_id])),
        same_as=(agent_ref, keys[f.event_id]) if keys[f.event_id] else None) for f in actions]


def _value_actions(mine: Iterable[AgentFact]) -> list[AgentFact]:
    """What moved value, also when the reported amount cannot be read."""
    return [f for f in mine if (f.amount is not None or f.attr("amount") is not None) and (
        f.event_type.startswith("agent_transaction_") or f.event_type.startswith("agent_execution_"))]


def _governance(facts: list[AgentFact], agent_ref: str, model: dict[str, Any],
                grants: list[dict[str, Any]],
                queued_reviews: Optional[list[dict[str, Any]]] = None, *, known: str = "available") -> dict[str, dict[str, Any]]:
    """Identity, authority, Value, Risk, Trust and market sections from their
    owning domains (WO-013, WO-020, WO-092–WO-094, WO-144, WO-161). This module
    only composes; each owner decides its own meaning. ``known`` is the state of a
    section built from these facts: ``partial`` when the read was cut short."""
    from identity.identity.agent_identity import (
        agent_continuity, agent_identity, agent_identity_claims, continuity_hypotheses,
    )
    from intelligence.agent_behavior.population import adversarial_signals, market_compatibility
    from intelligence.risk360.agent_behavior_signals import (
        signals_from_adversarial, signals_from_authority_checks, signals_from_behavior_model,
    )
    from intelligence.risk360.agent_trust import reputation_profile, trust_profile
    from value.attribution.agent_behavior_value import attribute

    tenant = facts[0].tenant_id if facts else ""
    mine = [f for f in facts if f.agent_ref == agent_ref]
    actions, keys = _value_actions(mine), action_keys(mine)
    checks = authority_checks(facts, agent_ref, grants)
    value = attribute(
        [{"event_id": f.event_id, "amount": str(f.amount) if f.amount is not None else None, "currency": f.currency,
          "roles": decompose(f, facts, grants=grants)} for f in distinct_actions(actions, keys)],
        agent_refs={f.agent_ref for f in facts if f.agent_ref},
    )
    adversarial = adversarial_signals(mine, checks)
    signals = (signals_from_behavior_model(tenant, model) + signals_from_authority_checks(tenant, agent_ref, checks)
               + signals_from_adversarial(tenant, agent_ref, adversarial)) if tenant else []
    claims = [cl for cl in agent_identity_claims(tenant, facts) if cl["identifier_value"] == agent_ref]
    return {
        "identity": _section(known, {
            "agent": agent_identity(tenant_id=tenant, agent_ref=agent_ref, facts=facts).to_dict(),
            "continuity": agent_continuity(tenant_id=tenant, agent_ref=agent_ref, facts=facts),
            "resolver_claims": claims,
            "review_items": [h for h in continuity_hypotheses(tenant, facts) if h["subject"] == agent_ref],
            "queued_reviews": [r for r in (queued_reviews or []) if r.get("status") == "open"],
            # A reviewer's judgement, not an Aether resolution: nothing is merged,
            # bound or relinked, and the agent refs stay source-reported.
            "continuity_decisions": [
                {"review_id": r.get("id"), "decision": (r.get("decision") or {}).get("decision") or r.get("status"),
                 "decided_by": (r.get("decision") or {}).get("decided_by"),
                 "decided_at": (r.get("decision") or {}).get("decided_at"),
                 "basis": "reviewer_asserted", "merge_performed": False,
                 "binding_resolution": r.get("binding_resolution", "incomplete"),
                 "deployment_ids": r.get("deployment_ids", []), "scope_complete": r.get("scope_complete", False),
                 "source_identity_ids": sorted({str(i) for i in (r.get("candidate_source_identity_ids") or [])}
                                               | {str(r.get("identify_source_identity_id"))}),
                 "claim": ("reviewer judged the deployments report one logical agent"
                           if r.get("status") == "confirmed"
                           else "reviewer judged the deployments report distinct agents")}
                for r in (queued_reviews or []) if r.get("status") in {"confirmed", "rejected"}
            ],
        }) if mine else _section("unavailable", None, _absent("no facts for this agent", known)),
        "authority": _section(known if checks else "unavailable", checks,
                              None if checks else _absent("no value-moving actions observed", known)),
        "value": _section(known if actions else "unavailable", value,
                          None if actions else _absent("no value-moving actions observed", known)),
        "risk": _section(known, {
            "signals": [sig.model_dump(mode="json") for sig in signals],
            "adversarial": adversarial,
            "note": "Risk signals for the Risk360 pipeline; not findings.",
        }),
        "trust": _section(known if mine else "unavailable", {
            "trust": trust_profile(model, checks), "reputation": reputation_profile(agent_ref, []),
        }),
        "market": _section(known if mine else "unavailable", market_compatibility(mine)),
    }


def agent360_behavior(facts: list[AgentFact], agent_ref: str, *, identity: Optional[dict[str, Any]] = None,
                      handoffs: Iterable[dict[str, Any]] = (), truncated: bool = False,
                      grants: Iterable[dict[str, Any]] = (),
                      queued_reviews: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    model = build_behavior_model(facts, agent_ref, identity=identity)
    partial = "partial" if truncated else "available"
    governance = _governance(facts, agent_ref, model, list(grants), queued_reviews, known=partial)
    decisions = [d for d in project_decisions([f for f in facts if f.agent_ref == agent_ref])["decisions"]
                 if d["decision_actor"].get("value") == agent_ref]
    overrides = human_overrides(facts)
    have = bool(model["evidence"]["facts"])
    return {
        "agent_ref": agent_ref,
        "read_model_version": READ_MODEL_VERSION,
        "model": model["model"],
        "source_truncated": truncated,
        "sections": {
            "identity": (_section("available", identity) if identity else governance["identity"]),
            "behavior": _section(partial if have else "unavailable", {
                "what_it_usually_does": model["what_it_usually_does"],
                "features": model["features"],
                "capabilities": model["capabilities"],
                "competencies": model["competencies"],
                "preferences": model["preferences"],
                "failure_resolution": model["failure_resolution"],
            }, None if have else _absent("no facts for this agent", partial)),
            "decisions": _section(partial if decisions else "unavailable", [{
                "decision_id": d["decision_id"], "status": d["status"],
                "disposition": d["disposition"]["disposition"],
                "objective": d["objective"].get("value"), "opened_at": d["opened_at"],
                "missing": d["missing"], "evidence": list(d["evidence"])[:25], "scope": d["scope"],
                # What a person changed on this decision, and whether a result of
                # the same work is on record. An unlinked result stays open.
                "overrides": [o for o in overrides if o["event_id"] in set(d["evidence"])],
            } for d in decisions], None if decisions else _absent("no decisions reconstructed", partial)),
            "journey": _section(partial if have else "unavailable",
                                agent_journey(facts, agent_ref, handoffs=handoffs) if have else None),
            "influence": _section(partial if have else "unavailable", influence_graph(facts, subject=agent_ref) if have else None),
            "authority": governance["authority"],
            "value": governance["value"],
            "risk": governance["risk"],
            "trust": governance["trust"],
            "market": governance["market"],
            "observability": _section(partial, {
                **model["observability"], "what_aether_cannot_see": model["what_aether_cannot_see"],
            }),
        },
    }


#: What people did with finished work. None of it changes what the agent's own work ended as.
_LATER = ("accepted", "refunded", "reopened")


_PRICE_EVENTS = frozenset({"agent_quote_received", "agent_price_evaluated"})


def _stated_reason(env: dict[str, Any], group: list[AgentFact]) -> Optional[dict[str, Any]]:
    """Why the agent said it chose its last option, and whether its own list can bear that out.

    Only "cheapest" is recognized. Any other text is not repeated, as an agent can write anything there."""
    said = [f for f in group if f.event_type == "agent_action_selected" and f.attr("selectionReason")]
    if not said:
        return None
    claim = said[-1]
    if claim.attr("selectionReason") != "cheapest":
        return {"category": "other", "verdict": "unproven", "evidence": [claim.event_id]}
    prices = [f for f in group if f.event_type in _PRICE_EVENTS]
    if env["opportunity"]["completeness"] != "complete" or len(env["opportunity"]["available"]) != 1 or len(prices) > 1:
        return {"category": "cheapest", "verdict": "unproven", "evidence": [claim.event_id]}
    shown = [f.event_id for f in group if f.event_type == "agent_candidate_considered"
             or f.attr("candidateSetComplete", "candidate_set_complete") is True]
    return {"category": "cheapest", "verdict": "contradicted", "evidence": sorted({claim.event_id, *shown})}


def _refund(fact: AgentFact) -> dict[str, Optional[str]]:
    """The amount, only when both parts can be one. An agent can write anything into either."""
    amount, currency = fact.amount, fact.currency or ""
    if amount is None or not amount.is_finite() or not 0 < amount < 10**15 or not re.fullmatch("[A-Z]{3,5}", currency):
        return {"amount": None, "currency": None}
    return {"amount": f"{amount:f}", "currency": currency}


def _permission(facts: list[AgentFact], actor: str, grants: list[dict[str, Any]], of_decision: set[str]) -> Optional[dict[str, Any]]:
    """The worst answer among the decision's payments, or None when it moved no value."""
    checks = authority_checks(facts, actor, grants, only=of_decision)
    for status in ("outside", "unknown", "inside"):
        found = [check for check in checks if check["status"] == status]
        if found:
            return {"status": status, "reasons": sorted({reason for check in found for reason in check["reasons"]}),
                    "evidence": sorted(check["event_id"] for check in found)}
    return None


def _own_grant(person: Optional[dict[str, Any]], group: list[AgentFact], grants: list[dict[str, Any]]) -> bool:
    """Whether the decision cites a grant that the person gave themselves and that applied then.

    An agent can name anybody as the person it works for, and any writer can name any grantor. Only a grant
    that the grantor is known to have made (``made_by_grantor``) shows that the person chose the agent."""
    from actions.delegation.authority_boundary import grant_active_at

    ref = (person or {}).get("value")
    own = {str(grant["delegation_id"]): grant for grant in grants
           if ref and grant.get("grantor_entity_id") == ref and grant.get("made_by_grantor") is True}
    return any(f.delegation_id in own and grant_active_at(own[f.delegation_id], f.occurred_at) is True for f in group)


_SWITCH_REASONS = frozenset({"cost", "failed", "instructed", "missing_capability", "not_permitted", "quality", "slow"})


def _switches(group: list[AgentFact]) -> list[dict[str, Any]]:
    """Each time the agent said that one option took another's place. Choosing the new one again is the same switch."""
    found: list[dict[str, Any]] = []
    for f in sorted(group, key=fact_order):
        if f.event_type == "agent_tool_switched":
            left, taken = f.previous_tool_name, f.tool_name
        elif f.event_type == "agent_action_selected":
            left, taken = f.attr("replacesCandidateId", "replaces_candidate_id"), f.object_ref
        else:
            continue
        if not (isinstance(left, str) and left and taken) or found and (found[-1]["from"], found[-1]["to"]) == (left, taken):
            continue
        reason = f.attr("reasonCode", "reason_code")
        found.append({"from": left, "to": taken, "evidence": f.event_id,
                      "reason": reason if isinstance(reason, str) and reason in _SWITCH_REASONS else None})
    return found


def decision_parts(group: list[AgentFact]) -> dict[str, Any]:
    """What the facts of one decision say beyond its envelope."""
    return {
        # What each fact names, so that a run or a check is never credited to another option.
        "named_options": {f.event_id: {"object": f.object_ref, "candidate": f.candidate_ref}
                          for f in group},
        "switches": _switches(group),
        "later": [{"outcome": f.outcome, "at": f.occurred_at, **_refund(f), "evidence": [f.event_id]}
                  for f in sorted(group, key=fact_order) if f.event_type == "agent_outcome_recorded" and f.outcome in _LATER],
    }


def decision_detail(facts: list[AgentFact], decision_id: str, *,
                    grants: Iterable[dict[str, Any]] = (), agent_ref: Optional[str] = None,
                    run_id: Optional[str] = None, deployment_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    """One decision with its attribution. A decision id reused by several runs is
    ``ambiguous`` until the caller names the run; evidence is never merged."""
    found = [d for d in project_decisions(facts)["decisions"] if d["decision_id"] == decision_id
             and (agent_ref is None or d["decision_actor"].get("value") == agent_ref)
             and (run_id is None or d["scope"]["run_id"] == run_id)
             and (deployment_id is None or d["scope"]["deployment_id"] == deployment_id)]
    if not found:
        return None
    if len(found) > 1:
        return {"state": "ambiguous", "reason": "decision_id_reused_across_runs", "decision_id": decision_id,
                "envelope": None, "candidates": [{**d["scope"], "opened_at": d["opened_at"]} for d in found]}
    env = found[0]
    actor = env["decision_actor"].get("value")
    model = build_behavior_model(facts, actor) if actor else None
    action_fact = next((f for f in reversed(facts) if f.event_id in set(env["evidence"])
                        and (f.amount is not None or f.event_type == "agent_action_selected")), None)
    of_decision = set(env["evidence"])
    group = [f for f in facts if f.event_id in of_decision]
    grants = list(grants)
    responsibility = decompose(action_fact, facts, grants=grants) if action_fact else None
    parts = decision_parts(group)
    assignment = decision_assignment(group, facts, grants)
    return {
        "state": "available",
        "envelope": env,
        "assignment": assignment,
        "own_grant": _own_grant(assignment["person"], group, grants),
        **parts,
        "selection": read_selection(env, sorted(group, key=fact_order), parts["switches"]),
        "stated_reason": _stated_reason(env, group),
        "permission": _permission(facts, actor, grants, of_decision) if actor else None,
        "attribution": decision_attribution(env, facts),
        "responsibility": responsibility,
        "counterfactual": counterfactual_without_constraint(env, facts, model["preferences"] if model else []),
    }


# --- Profile360 human-agent reconciliation (WO-113) -----------------------------------

_ACT_EVENTS = EXECUTION_EVENTS | (ECONOMIC_EVENTS - _PRICE_EVENTS)


def _distinct_acts(facts: list[AgentFact], links: WorkLinks) -> int:
    """Acts, not reports of them: phases sharing an action id are one act, and a
    selection is the same act as the execution its decision led to."""
    acts = [f for f in facts if f.event_type in _ACT_EVENTS or f.event_type == "agent_action_selected"]
    by_action: dict[str, list[AgentFact]] = defaultdict(list)
    for f in acts:
        if f.action_ref:
            by_action[f.action_ref].append(f)
    count = sum(len(links.split(group)) for group in by_action.values())
    rest = [f for f in acts if not f.action_ref]
    by_decision: dict[str, list[AgentFact]] = defaultdict(list)
    for f in rest:
        if f.decision_ref:
            by_decision[f.decision_ref].append(f)
    for ref, group in by_decision.items():
        numbered = [f for f in acts if f.action_ref and f.decision_ref == ref]
        count += sum(1 for part in links.split(group)
                     if not any(links.same_work(f, n) for f in part for n in numbered))
    return count + sum(1 for f in rest if not f.decision_ref)


def work_under_grants(human_entity_id: str, facts: list[AgentFact], grants: Iterable[dict[str, Any]],
                      links: Optional[WorkLinks] = None) -> list[AgentFact]:
    """Facts recorded under one of this person's grants, active when they happened.

    A fact that cites the grant is attributed directly. Others are attributed
    only through the same decision, action or task, and never when the fact, or
    anything else in that work, names another person or another grant.
    """
    from actions.delegation.authority_boundary import grant_active_at

    links = links or WorkLinks(facts)
    mine = {str(g.get("delegation_id") or g.get("id")): g for g in grants
            if g.get("grantor_entity_id") == human_entity_id and (g.get("delegation_id") or g.get("id"))}

    def cites(f: AgentFact) -> bool:
        grant = mine.get(f.delegation_id or "")
        return bool(grant) and grant.get("grantee_entity_id") == f.agent_ref \
            and grant_active_at(grant, f.occurred_at) is True

    def someone_elses(f: AgentFact) -> bool:
        return (f.delegation_id or None) is not None or f.principal_id not in (None, human_entity_id)

    kept = {id(f) for f in facts if cites(f)}
    works: list[list[AgentFact]] = []
    for name in ("decision_ref", "action_ref", "task_ref"):
        shared: dict[str, list[AgentFact]] = defaultdict(list)
        for f in facts:
            if getattr(f, name):
                shared[getattr(f, name)].append(f)
        works.extend(group for same in shared.values() for group in links.split(same))
    works = [w for w in works if not any(id(f) not in kept and someone_elses(f) for f in w)]
    grew = bool(kept)
    while grew:
        grew = False
        for work in works:
            missing = [id(f) for f in work if id(f) not in kept]
            if missing and len(missing) < len(work):
                kept.update(missing)
                grew = True
    return [f for f in facts if id(f) in kept]


def profile360_agents(human_entity_id: str, facts: list[AgentFact],
                      grants: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Agents acting for a person, and the work each did under that person's grants.

    The roster and the work are separate questions. An agent is on the roster
    by a recorded grant or a declared beneficiary; that alone claims none of its
    work, because the same agent can also work for someone else. Every number
    counts only facts :func:`work_under_grants` ties to this person.
    A revoked grant lists nobody; it still attributes earlier work of an agent
    that another active grant (or declaration) keeps on the roster.
    """
    grants = list(grants)
    granted = sorted({g["grantee_entity_id"] for g in grants
                      if g.get("grantor_entity_id") == human_entity_id and g.get("grantee_entity_id")
                      and not g.get("revoked_at")})
    named = [f for f in facts if f.principal_id == human_entity_id and f.agent_ref]
    roster = sorted(set(granted) | {f.agent_ref for f in named})
    links = WorkLinks(facts)
    work = work_under_grants(human_entity_id, facts, grants, links)
    agents = []
    for ref in roster:
        model = build_behavior_model(work, ref)
        agents.append({
            "agent_ref": ref,
            "link_basis": "recorded_grant" if ref in granted else "declared_beneficiary",
            "usual_disposition": model["what_it_usually_does"]["usual_disposition"],
            "decisions": model["evidence"]["decisions"],
        })
    human_direct = sum(1 for f in facts if f.agent_ref is None and f.principal_id == human_entity_id)
    return {
        "human_entity_id": human_entity_id,
        "agents": agents,
        "identity_merge": "not_performed",
        "agent_mediated_actions": _distinct_acts([f for f in work if f.agent_ref in set(roster)], links),
        "agent_mediated_actions_basis": "applicable_grant",
        # The agent's own claim about who an act was for; never proof of a grant.
        "declared_beneficiary_actions": _distinct_acts(named, links),
        "human_direct_actions_observed": human_direct,
        "coupling": human_agent_coupling(human_entity_id, work, roster),
    }


# --- communication, override, coupling (WO-130, WO-131, WO-132) --------------------------

def communications(facts: Iterable[AgentFact], agent_ref: str) -> dict[str, Any]:
    msgs = [f for f in facts if f.agent_ref == agent_ref and f.event_type in COMMUNICATION_EVENTS]
    counts: dict[str, int] = defaultdict(int)
    threads = set()
    for f in msgs:
        counts[f.event_type] += 1
        if f.attr("threadId", "thread_id"):
            threads.add(f.attr("threadId", "thread_id"))
    return {"agent_ref": agent_ref, "by_type": dict(sorted(counts.items())), "threads": len(threads),
            "content": "not_stored", "evidence": [f.event_id for f in msgs][:25]}


def _result_of(f: AgentFact) -> Optional[str]:
    if f.event_type == "agent_human_override_observed":
        return None
    return f.outcome or (f.event_type if f.event_type.endswith(("_succeeded", "_failed")) else None)


# Agents name results in their own words; these are the ones whose meaning is plain.
# Any other word stands for itself, so it agrees only with the same word.
_RESULT_WORDS = {
    **dict.fromkeys(("success", "successful", "succeeded", "ok", "completed", "complete", "done", "passed",
                     "settled", "approved", "allowed"), "success"),
    **dict.fromkeys(("failure", "failed", "fail", "error", "errored", "denied", "rejected", "declined", "blocked",
                     "aborted", "cancelled", "canceled", "timeout", "timed_out"), "failure"),
    **dict.fromkeys(("pending", "in_progress", "started", "queued"), "pending"),
}


def _result_meaning(f: AgentFact) -> str:
    """``success``, ``failure``, ``pending``, or the reported word itself."""
    word = "_".join((f.outcome or "").strip().lower().replace("-", " ").split())
    if word in _RESULT_WORDS:
        return _RESULT_WORDS[word]
    if word.endswith("_failed") or f.event_type.endswith("_failed"):
        return "failure"
    if f.event_type.endswith("_succeeded"):
        return "success"
    return "pending" if word.startswith("pending_") else word


_OVERRIDE_REFS = ("action_ref", "decision_ref", "task_ref", "run_id")


def _same_target(override: AgentFact, result: AgentFact) -> bool:
    """The result names the override's most specific reference, and contradicts none of the others.

    One decision can hold several actions, so a result that names no action does
    not answer an override of one."""
    name = next((n for n in _OVERRIDE_REFS if getattr(override, n)), None)
    return name is not None and getattr(result, name) == getattr(override, name) and not any(
        getattr(override, n) and getattr(result, n) and getattr(override, n) != getattr(result, n)
        for n in _OVERRIDE_REFS[:2])


def _override_outcome(override: AgentFact, facts: list[AgentFact], links: WorkLinks) -> dict[str, Any]:
    """The result recorded for the overridden work itself.

    Matched on the most specific reference the override reports, inside its own
    work. Nothing matching, or only results still pending, leaves it ``open``;
    results that disagree in meaning, or that belong to several pieces of work,
    are ``ambiguous``. Being next in time is never a match."""
    at = _instant(override.occurred_at)
    after = sorted((
        g for g in facts if g is not override and _same_target(override, g) and _result_of(g)
        and _result_meaning(g) != "pending" and _instant(g.occurred_at) > at
        and links.same_work(override, g)), key=fact_order)
    evidence = [g.event_id for g in after]
    if not after:
        return {"outcome_state": "open", "outcome_after": None, "outcome_evidence": []}
    if len({_result_meaning(g) for g in after}) > 1 or len(links.split(after)) > 1:
        return {"outcome_state": "ambiguous", "outcome_after": None, "outcome_evidence": evidence[:25]}
    return {"outcome_state": "linked", "outcome_after": _result_of(after[0]), "outcome_evidence": evidence[:1]}


def human_overrides(facts: Iterable[AgentFact]) -> list[dict[str, Any]]:
    facts = list(facts)
    links = WorkLinks(facts)
    return [{
        "event_id": f.event_id, "agent_ref": f.agent_ref, "decision": f.decision_ref,
        "overridden_by": c.declared(f.attr("overriddenBy", "overridden_by"), [f.event_id]).to_dict()
        if f.attr("overriddenBy", "overridden_by") else c.unknown("overriding human not reported").to_dict(),
        "override_kind": f.attr("overrideKind", "override_kind") or "unspecified",
        **_override_outcome(f, facts, links),
    } for f in facts if f.event_type == "agent_human_override_observed" or f.human_override]


def human_agent_coupling(human_entity_id: str, facts: Iterable[AgentFact], agents: Iterable[str]) -> dict[str, Any]:
    agents = set(agents)
    facts = [f for f in facts if f.agent_ref in agents]
    links = WorkLinks(facts)
    asks: dict[str, list[AgentFact]] = defaultdict(list)
    for f in facts:
        key = f.authorization_ref or f.decision_ref
        if f.event_type == "agent_authorization_requested" and key:
            asks[key].append(f)
    requests = [(key, part) for key, group in asks.items() for part in links.split(group)]
    latencies = []
    for f in facts:
        if f.event_type not in {"agent_authorization_granted", "agent_authorization_denied"}:
            continue
        key = f.authorization_ref or f.decision_ref
        matched = [part for ref, part in requests if ref == key and any(links.same_work(ask, f) for ask in part)]
        if len(matched) == 1:
            a, b = _ts(matched[0][-1].occurred_at), _ts(f.occurred_at)
            if a and b:
                latencies.append((b - a).total_seconds())
    escalations = sum(1 for f in facts if f.event_type == "agent_escalated_to_human")
    overrides = len(human_overrides(facts))
    decisions = len(decision_groups([f for f in facts if f.decision_ref]))
    return {
        "human_entity_id": human_entity_id,
        "agents": sorted(agents),
        "approval_requests": len(requests),
        "approval_latency_seconds_median": statistics.median(latencies) if latencies else None,
        "escalations": escalations,
        "overrides": overrides,
        "override_rate": round(overrides / decisions, 4) if decisions else None,
        "basis": c.DERIVED,
    }


# --- query orchestration capabilities (WO-115) --------------------------------------------

#: Closed read-capability list for Noesis / Access Kit. Each maps to one owner
#: function; there is no free-form behavioral query.
QUERY_CAPABILITIES: dict[str, dict[str, Any]] = {
    "agent_behavior.summary": {"returns": "Agent360 behavior read model", "args": ["agent_ref"]},
    "agent_behavior.decision": {"returns": "DecisionEnvelope + attribution + responsibility", "args": ["decision_id"]},
    "agent_behavior.lineage": {"returns": "spawn lineage tree", "args": ["root_agent_ref"]},
    "agent_behavior.human_agents": {"returns": "Profile360 agent reconciliation", "args": ["human_entity_id"]},
}


def run_capability(name: str, facts: list[AgentFact], args: dict[str, Any],
                   grants: Iterable[dict[str, Any]] = ()) -> Any:
    handlers: dict[str, Callable[[], Any]] = {
        "agent_behavior.summary": lambda: agent360_behavior(facts, args["agent_ref"]),
        "agent_behavior.decision": lambda: decision_detail(facts, args["decision_id"], grants=grants),
        "agent_behavior.human_agents": lambda: profile360_agents(args["human_entity_id"], facts, grants),
    }
    if name not in QUERY_CAPABILITIES:
        raise ValueError(f"unknown capability {name!r}")
    if name not in handlers:
        raise ValueError(f"{name} is served by its owning route")
    missing = [a for a in QUERY_CAPABILITIES[name]["args"] if not args.get(a)]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    return handlers[name]()
