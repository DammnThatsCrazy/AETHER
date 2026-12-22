"""Which person a registered agent task belongs to.

A registered task carries the person the agent *says* it worked for. That is a
declaration, so it can never put a task on someone's timeline. Two things can:

* the task cites a grant this person made to this agent, already recorded and
  active when the task was issued; or
* it cites none, this person is the only one whose grant to this agent was
  active then, and their lineage link to the agent is verified.

Anything that points at another person with a grant to this agent, even an
unproven declaration, is ``someone_elses``: it is withheld and not counted,
because the count itself would reveal that person's activity. The rest is
``unassigned``, including a task that names someone no grant matches: an agent
may name its own person by an email or nickname Aether cannot resolve.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from actions.delegation.authority_boundary import grant_active_at
from shared.temporal.instant import coerce_utc_lenient

Tie = Literal["mine", "someone_elses", "unassigned"]


def _active(grant: dict[str, Any], issued_at: Any) -> Optional[bool]:
    """Whether the grant applied, or None when any of its times cannot be read."""
    for bound in ("starts_at", "ends_at", "revoked_at"):
        if grant.get(bound) not in (None, "") and coerce_utc_lenient(grant[bound]) is None:
            return None
    return grant_active_at(grant, issued_at)


def _proves(grant: dict[str, Any], issued_at: Any) -> bool:
    """Active, and on record by then: anyone can write an earlier start time later."""
    recorded, issued = coerce_utc_lenient(grant.get("created_at")), coerce_utc_lenient(issued_at)
    return (_active(grant, issued_at) is True
            and recorded is not None and issued is not None
            # A task's time is stored in whole seconds.
            and recorded.replace(microsecond=0) <= issued)


def tie_basis(task: dict[str, Any], grants: list[dict[str, Any]]) -> str:
    """What ties a ``mine`` task to its person, for display beside it.

    Anyone who can write grants can name any grantor, so a grant the person did
    not make themselves is accepted but labelled.
    """
    cited = task.get("delegation_id")
    if not cited:
        return "only_person_with_a_grant"
    made = any(g.get("delegation_id") == cited and g.get("made_by_grantor") is True for g in grants)
    return "cited_grant_made_by_person" if made else "cited_grant_recorded_by_another"


def task_tie(task: dict[str, Any], principal_entity_id: str, grants: Optional[list[dict[str, Any]]],
             *, verified: bool) -> Tie:
    """Tie one task to ``principal_entity_id``.

    ``grants`` are the grants made to this task's agent, or ``None`` when they
    could not all be read. A grantor of ``None`` is another agent: which person
    is behind it is not known. ``verified`` is whether this person's
    lineage link to the agent is proven.
    """
    declared = task.get("declared_principal_ref")
    names_another = bool(declared) and declared != principal_entity_id
    if grants is None:
        return "someone_elses" if names_another else "unassigned"
    known_other = names_another and any(g.get("grantor_entity_id") == declared for g in grants)
    unproven: Tie = "someone_elses" if known_other else "unassigned"

    issued_at, cited = task.get("issued_at"), task.get("delegation_id")
    if cited:
        grant = next((g for g in grants if g.get("delegation_id") == cited), None)
        if grant is None:
            return unproven
        if grant.get("grantor_entity_id") is None:
            return unproven
        if grant.get("grantor_entity_id") != principal_entity_id:
            return "someone_elses"
        return "mine" if _proves(grant, issued_at) and not names_another else "unassigned"

    active = [(g.get("grantor_entity_id"), _active(g, issued_at)) for g in grants]
    people = {person for person, state in active if state is not False}
    if names_another or not people or any(state is None for _, state in active):
        return unproven
    if people == {principal_entity_id}:
        return "mine" if verified and any(_proves(g, issued_at) for g in grants) else "unassigned"
    return "unassigned" if people & {principal_entity_id, None} else "someone_elses"
