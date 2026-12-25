"""Work that was agreed with somebody outside: the bids, the accepted terms, and what each side reported after.

Only steps that name the same ``commitmentId`` belong together. Delivery, acceptance, dispute and
settlement are read apart, and none is concluded from another. What the worker says of its own work is
``claimed``; it is ``confirmed`` when the step names somebody else who checked it. An agent's profile
card proves nothing here. Of the parties only whether each is on record is shown.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.held import outcome_of
from intelligence.agent_choice.weather import code_of

ROLES = ("creator", "worker", "signer", "payer", "beneficiary")
MAX_COMMITMENTS = 100


def _part(state: str, facts: Iterable[AgentFact] = ()) -> dict[str, Any]:
    facts = list(facts)
    return {"state": state, "at": facts[-1].occurred_at if facts else None, "evidence": [f.event_id for f in facts]}


def _checked(group: list[AgentFact], kinds: tuple[str, ...], outcome: Optional[str], workers: set[str]) -> dict[str, Any]:
    said = [f for f in group if f.event_type in kinds or outcome and outcome_of(f) == outcome]
    checked = [f for f in said if isinstance(by := f.attr("verifiedBy", "verified_by"), str) and by.strip()
               and by not in {f.agent_ref, *workers}]
    return _part("confirmed", checked) if checked else _part("claimed", said) if said else _part("not_recorded")


def _latest(group: list[AgentFact], words: dict[str, str]) -> dict[str, Any]:
    """The newest verdict of these, in the program's words."""
    found = [f for f in group if outcome_of(f) in words]
    return _part(words[outcome_of(found[-1]) or ""], found[-1:]) if found else _part("not_recorded")


def _commitment(name: str, group: list[AgentFact]) -> dict[str, Any]:
    offers: dict[str, list[Optional[str]]] = defaultdict(list)
    taken = set()
    parties: dict[str, set[str]] = defaultdict(set)
    for f in group:
        offer, version = code_of(f.attr("offerId", "offer_id")), code_of(f.attr("offerVersion", "offer_version"))
        if offer and f.event_type == "agent_quote_received" and version not in offers[offer]:
            offers[offer].append(version)
        if offer and f.event_type == "agent_action_selected":
            taken.add((offer, version))
        for role in ROLES:
            party = f.attr(f"{role}Ref", f"{role}_ref")
            if isinstance(party, str) and party.strip():
                parties[role].add(party.strip())
    offer = next(iter(taken)) if len(taken) == 1 else None
    return {
        "name": name, "first": group[0].occurred_at, "last": group[-1].occurred_at,
        "bids": len(offers), "revised": sum(len(versions) > 1 for versions in offers.values()),
        "accepted_offer": {"offer": offer[0], "version": offer[1]} if offer else None, "conflict": len(taken) > 1,
        "delivery": _checked(group, ("agent_execution_succeeded",), "delivered", parties["worker"]),
        "acceptance": _latest(group, {"accepted": "accepted", "rejected": "rejected"}),
        "dispute": _latest(group, {"disputed": "open", "dispute_resolved": "resolved"}),
        "settlement": _checked(group, ("agent_transaction_settled",), None, parties["worker"]),
        "roles": {role: "several" if len(parties[role]) > 1 else "recorded" if parties[role] else "not_recorded" for role in ROLES},
    }


def commitments(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str]) -> dict[str, Any]:
    first, last = moment(start), moment(end)
    groups: dict[str, list[AgentFact]] = defaultdict(list)
    for f in sorted(facts, key=fact_order):
        name = code_of(f.attr("commitmentId", "commitment_id"))
        if name:
            groups[name].append(f)
    made = [_commitment(name, group) for name, group in groups.items() if first <= moment(group[0].occurred_at) <= last]
    made.sort(key=lambda one: (moment(one["last"]), one["name"]), reverse=True)
    return {"commitments": made[:MAX_COMMITMENTS], "commitments_total": len(made)}
