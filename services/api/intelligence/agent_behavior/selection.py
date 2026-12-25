"""How the first option of one tracked decision came to be used, and what replaced it.

An agent can report who selected (``selectionActor``), on what basis (``routeBasis``), whose
default it was (``defaultOwner``) and, for each option, its offer and whether a check found it
eligible (``eligibility`` with ``eligibilityRef``). All are optional. Only the words below are
read; any other text is the agent's own and counts as not recorded.

* A refusal outweighs a claim of a free choice.
* No refusal is not a permission: an option is eligible only when a check from before the choice says so.
* A retry is never a switch.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from intelligence.agent_behavior.facts import AgentFact

#: An identifier. Anything else is the agent's own text and is not repeated.
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")
ACTORS = ("agent", "host", "policy", "person")
ROUTES = ("discretionary", "default", "required", "only_option", "fallback")
OWNERS = ("host", "tenant", "provider", "person")
REASONS = frozenset({"cheapest", "cost", "failed", "instructed", "missing_capability", "not_permitted", "quality", "slow"})
#: How an option came first. Only ``discretionary`` is the agent's own choice.
BASES = ("discretionary", "forced", "default", "only_eligible", "fallback", "unknown")
_ALLOW = frozenset({"allow", "allowed", "approve", "approved", "permit", "permitted"})
_ENDED_WELL = ("_succeeded", "_settled")


def _word(fact: Optional[AgentFact], allowed: Any, *keys: str) -> Optional[str]:
    said = fact.attr(*keys) if fact else None
    return said if isinstance(said, str) and said in allowed else None


def _code(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and CODE.fullmatch(value) else None


def _offers(group: list[AgentFact], options: list[str]) -> dict[str, dict[str, Any]]:
    """The offer that each option was shown with, the latest version that names one."""
    offers: dict[str, dict[str, Any]] = {}
    for f in group:
        offer = _code(f.attr("offerId", "offer_id"))
        name = f.option_in(options)
        if f.event_type == "agent_candidate_considered" and name and offer:
            offers[name] = {"offer": offer, "version": _code(f.attr("offerVersion", "offer_version")),
                                    "sponsored": f.attr("sponsored") is True, "evidence": [f.event_id]}
    return offers


def _eligible(before: list[AgentFact], options: list[str], blocked: dict[str, list[str]]) -> dict[str, list[str]]:
    """Options that a check found eligible before the choice, with the check. A refusal by any check wins."""
    found: dict[str, list[str]] = {}
    refused = set(options) if blocked.get("*") else set(blocked)
    for f in before:
        verdict, about = f.attr("eligibility"), f.option_in(options)
        if about and verdict == "ineligible":
            refused.add(about)
        elif about and verdict == "eligible" and _code(f.attr("eligibilityRef", "eligibility_ref")):
            found.setdefault(about, []).append(f.event_id)
        elif f.event_type == "agent_policy_evaluated" and (f.policy_decision or "").lower() in _ALLOW:
            for name in [about] if about else [] if f.object_ref else options:
                found.setdefault(name, []).append(f.event_id)
    return {name: evidence for name, evidence in found.items() if name not in refused}


def _attempts(group: list[AgentFact], options: list[str]) -> dict[str, int]:
    """How often each option was tried: the first time and every retry, never a report of the same try."""
    retries: dict[str, int] = {}
    tries: dict[str, set[str]] = {}
    numbers: dict[str, int] = {}
    for f in group:
        name = f.option_in(options) or f.object_ref or f.tool_name
        if name is None or not f.event_type.startswith(("agent_tool_", "agent_execution_", "agent_transaction_")) or f.event_type == "agent_tool_switched":
            continue
        retries[name] = retries.get(name, 0) + (f.event_type == "agent_tool_retried")
        tries.setdefault(name, set()).update({f.action_ref} if f.action_ref else ())
        numbers[name] = max(numbers.get(name, 0), f.attempt or 0)
    return {name: max(1 + retries[name], len(tries[name]), numbers[name]) for name in retries}


def _fulfilled(group: list[AgentFact], options: list[str]) -> dict[str, list[str]]:
    """Options whose success somebody other than the agent itself confirmed."""
    confirmed: dict[str, list[str]] = {}
    for f in group:
        name = f.option_in(options)
        if f.event_type.endswith(_ENDED_WELL) and name and f.other_checker:
            confirmed.setdefault(name, []).append(f.event_id)
    return confirmed


def read_selection(envelope: dict[str, Any], group: list[AgentFact], switches: list[dict[str, Any]]) -> dict[str, Any]:
    """``group``: the decision's facts in order. ``switches``: from ``read_models.decision_parts``."""
    opportunity = envelope["opportunity"]
    picks = [f for f in group if f.event_type == "agent_action_selected" and f.object_ref]
    first = picks[0] if picks else None
    options = list(dict.fromkeys([*opportunity["available"], *(f.object_ref for f in picks)]))
    moves = [{"from": item["from"], "to": item["to"], "reason": item["reason"], "evidence": [item["evidence"]]}
             for item in switches if item["from"] != item["to"]]
    abstained = first is None and envelope["disposition"]["disposition"] == "abstained"
    #: Who decided speaks for itself on the choice, or on the end of a decision that chose nothing.
    teller = first or next((f for f in reversed(group) if abstained and f.outcome), None)
    before = group[:group.index(teller)] if teller else group
    # A refusal that came after the choice did not limit it.
    known = {f.event_id for f in before}
    blocked = {name: refs for name, refs in opportunity["blocked"].items() if not known.isdisjoint(refs)}
    eligible = _eligible(before, options, blocked)
    left = [name for name in options if name not in blocked]
    actor = _word(teller, ACTORS, "selectionActor", "selection_actor")
    route = _word(teller, ROUTES, "routeBasis", "route_basis")
    if route == "required" or actor in ("host", "policy") and route != "default":
        basis = "forced"
    elif route == "default":
        basis = "default"
    elif route == "only_option" or blocked and len(left) < 2:
        basis = "only_eligible"
    elif route == "fallback":
        basis = "fallback"
    elif actor == "agent" and route == "discretionary":
        basis = "discretionary"
    else:
        basis = "unknown"
    moved_to = {move["to"] for move in moves}
    failed = {f.option_in(options) for f in group if f.event_type.endswith(("_failed", "_aborted"))}
    chosen = list(dict.fromkeys(f.object_ref for f in picks))
    several = len([name for name in chosen if name not in moved_to and not (failed & set(chosen[:chosen.index(name)]))]) > 1
    return {
        "first": first.object_ref if first else None, "basis": basis, "actor": actor,
        "default_owner": _word(teller, OWNERS, "defaultOwner", "default_owner"),
        "reason": _word(teller, REASONS, "reasonCode", "reason_code"),
        "eligible": sorted(eligible), "eligible_evidence": sorted({ref for refs in eligible.values() for ref in refs}),
        "offers": _offers(group, options), "attempts": _attempts(group, options), "switches": moves,
        "excluded": _excluded(envelope, first, abstained, basis, several, eligible),
        "fulfilled": _fulfilled(group, options),
    }


def _excluded(envelope: dict[str, Any], first: Optional[AgentFact], abstained: bool, basis: str, several: bool,
              eligible: dict[str, list[str]]) -> Optional[str]:
    """Why this decision says nothing about what the agent prefers, or None when it does."""
    if first is None and not abstained:
        return "not_decided"
    if several:
        return "several_chosen"
    if basis != "discretionary":
        return "basis_not_recorded" if basis == "unknown" else basis
    if envelope["candidates"]["completeness"] != "complete":
        return "list_not_complete"
    if len(eligible) < 2 or first is not None and first.object_ref not in eligible:
        return "eligibility_not_recorded"
    return None
