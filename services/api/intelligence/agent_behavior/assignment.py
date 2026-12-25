"""Whom one decision was for, and the grant it cited, as both stood when it was made.

Only what the decision's own facts name counts, then what the same task names. A
grant that nobody cited names nobody, however well it would fit. When the facts name
more than one person the decision is ``ambiguous`` and belongs to none of them.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from intelligence.agent_behavior import contracts as c
from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_behavior.work_scope import WorkLinks

APPLIED = "applied"
NOT_CITED = "not_cited"
#: The answers about a cited grant, worst first.
_WORST = ("for_another_agent", "not_in_force", "not_on_record", "unknown", APPLIED)


def _grant_state(fact: AgentFact, grant: Optional[dict[str, Any]]) -> str:
    from actions.delegation.authority_boundary import grant_active_at

    if grant is None:
        return "not_on_record"
    if grant.get("grantee_entity_id") != fact.agent_ref:
        return "for_another_agent"
    return {True: APPLIED, False: "not_in_force", None: "unknown"}[grant_active_at(grant, fact.occurred_at)]


def _named(facts: Iterable[AgentFact], by_id: dict[str, dict[str, Any]]) -> dict[str, dict[str, list[str]]]:
    """Each person the facts name: declared on a fact, or the giver of a grant that applied then."""
    people: dict[str, dict[str, list[str]]] = {}
    for f in facts:
        if f.principal_id:
            people.setdefault(f.principal_id, {}).setdefault(c.DECLARED, []).append(f.event_id)
        grant = by_id.get(f.delegation_id or "")
        if grant and grant.get("grantor_entity_id") and _grant_state(f, grant) == APPLIED:
            people.setdefault(str(grant["grantor_entity_id"]), {}).setdefault(c.RESOLVED, []).append(f.event_id)
    return people


def _evidence(people: dict[str, dict[str, list[str]]]) -> list[str]:
    return list(dict.fromkeys(ref for bases in people.values() for refs in bases.values() for ref in refs))


def _grant(group: list[AgentFact], by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    cited = [f for f in group if f.delegation_id]
    if not cited:
        return {"state": NOT_CITED, "ref": None, "evidence": []}
    evidence = [f.event_id for f in cited]
    refs = {f.delegation_id for f in cited}
    if len(refs) > 1:
        return {"state": "several", "ref": None, "evidence": evidence}
    states = {_grant_state(f, by_id.get(f.delegation_id or "")) for f in cited}
    return {"state": next(state for state in _WORST if state in states), "ref": refs.pop(), "evidence": evidence}


def _grant_terms(group: list[AgentFact], by_id: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Whom the person gave the grant for, and what for. Both are the grantor's own words, so they are declared,
    and neither says who the person is. Grants that say different things name nobody."""
    applied = [(f, g) for f in group if (g := by_id.get(f.delegation_id or "")) and _grant_state(f, g) == APPLIED]
    terms = {}
    for name, key in (("represented", "on_behalf_of_entity_id"), ("purpose", "purpose")):
        said = {g.get(key) or None for _, g in applied}
        if len(said) == 1 and None not in said:
            claim = c.Claim(said.pop(), c.DECLARED, tuple(f.event_id for f, _ in applied))
        else:
            claim = c.unknown("no grant that applied then was cited" if not applied else
                              "the cited grant does not say" if said == {None} else "the cited grants say different things")
        terms[name] = claim.to_dict()
    return terms


def decision_assignment(group: Iterable[AgentFact], facts: Iterable[AgentFact],
                        grants: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """``state``: ``bound``, ``ambiguous`` or ``unassigned``. ``group``: the decision's facts, out of ``facts``."""
    group, facts = sorted(group, key=fact_order), list(facts)
    by_id = {str(ref): g for g in grants if (ref := g.get("delegation_id") or g.get("id"))}
    people = _named(group, by_id)
    on_task = not people
    if on_task:
        links, own = WorkLinks(facts), {f.event_id for f in group}
        tasks = [f for f in group if f.task_ref]
        people = _named((f for f in sorted(facts, key=fact_order) if f.event_id not in own and f.task_ref
                         and any(f.task_ref == g.task_ref and links.same_work(f, g) for g in tasks)), by_id)
    grant = {"grant": _grant(group, by_id), **_grant_terms(group, by_id)}
    if len(people) > 1:
        person = {**c.unknown("the facts name more than one person").to_dict(), "evidence": _evidence(people)}
        return {"state": "ambiguous", "person": person, **grant}
    if not people:
        return {"state": "unassigned", "person": c.unknown("no fact of this work names a person").to_dict(), **grant}
    [(ref, bases)] = people.items()
    basis = c.DERIVED if on_task else c.RESOLVED if c.RESOLVED in bases else c.DECLARED
    return {"state": "bound", "person": c.Claim(ref, basis, tuple(_evidence(people))).to_dict(), **grant}
