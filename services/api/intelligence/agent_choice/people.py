"""How far Choice 360 shows the person that an agent worked for.

``groups``     the person's segment or cohort, never the person
``work_only``  what people did around agent work (the default)
``full``       also what the person did around that time, as kinds and times

The tenant's admin sets the ceiling. A viewer may ask for less, never for more.
The rule is settled before anything is joined or counted, and one that cannot be
read shows nothing. ``full`` also needs the person's own grant to that agent, their
consent, and an entry in the audit log, written before their activity is read.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Optional

from governance.security.contracts import now_iso
from governance.security.repositories import _ScopedRepo
from identity.population.models import MembershipState, PopulationType

#: From the least shown to the most.
PEOPLE = ("groups", "work_only", "full")
DEFAULT = "work_only"
MIN_GROUP = 5
#: A person's activity is shown beside an agent's work, so both must be allowed.
CONSENTS = ("agent", "analytics")
#: Risk, anomaly and other worked-out kinds say something about a person. These two are what a tenant calls its teams.
_NAMED_KINDS = frozenset({PopulationType.SEGMENT.value, PopulationType.COHORT.value})
_PERSON_TYPES = frozenset({"user", "person", "human"})
_AROUND = timedelta(days=1)
_MAX_EVENTS = 50
_MAX_READ = 2000         # of the two days around the decision
_MAX_MEMBERS = 10_000


class AboveCeiling(ValueError):
    """The viewer asked for more than the tenant allows."""


@dataclass(frozen=True)
class PeopleRules:
    ceiling: str = DEFAULT
    group_floor: int = MIN_GROUP


class PeopleRuleRepository(_ScopedRepo):
    """One row per tenant (table: governance_choice_people_rules)."""

    def __init__(self) -> None:
        super().__init__("governance_choice_people_rules")


def _row_id(tenant_id: str) -> str:
    return f"cpr:{tenant_id}"


async def people_rules(tenant_id: str) -> PeopleRules:
    """The tenant's rule. Raises when it cannot be read; a value nobody could have set reads as the narrowest."""
    row = await PeopleRuleRepository().find_by_id(_row_id(tenant_id))
    if row is None:
        return PeopleRules()
    ceiling, floor = row.get("ceiling"), row.get("group_floor")
    return PeopleRules(ceiling if ceiling in PEOPLE else PEOPLE[0],
                       max(floor, MIN_GROUP) if isinstance(floor, int) else MIN_GROUP)


async def save_people_rules(tenant_id: str, rules: PeopleRules, *, actor_id: str) -> None:
    await PeopleRuleRepository().insert(_row_id(tenant_id), {
        "tenant_id": tenant_id, "ceiling": rules.ceiling, "group_floor": rules.group_floor,
        "set_by": actor_id, "set_at": now_iso()})


def settle(asked: Optional[str], rules: PeopleRules) -> str:
    """The setting for one read."""
    if asked is None:
        return min(DEFAULT, rules.ceiling, key=PEOPLE.index)
    if PEOPLE.index(asked) > PEOPLE.index(rules.ceiling):
        raise AboveCeiling(asked)
    return asked


async def person_group(tenant_id: str, person_ref: Optional[str], floor: int) -> dict[str, Any]:
    """The largest segment or cohort that the person is in.

    One only: several together could point at one person. A group that is too small
    reads like no group, so that the answer does not reveal it."""
    from identity.population.registry import membership_repo, population_repo

    if not person_ref:
        return {"state": "unknown", "name": None}
    sized: list[tuple[int, str]] = []
    for row in await membership_repo.active_memberships_for_subject(tenant_id, person_ref):
        population = await population_repo.find_by_id(row["population_id"])
        if (population is None or population.get("tenant_id") != tenant_id or population.get("status") != "active"
                or population.get("population_type") not in _NAMED_KINDS):
            continue
        members = await membership_repo.find_many(
            filters={"population_id": row["population_id"], "tenant_id": tenant_id}, limit=_MAX_MEMBERS)
        size = len({member["entity_id"] for member in members if member.get("entity_type") in _PERSON_TYPES
                    and member.get("membership_state", member.get("status")) == MembershipState.ACTIVE.value})
        if size >= floor:
            sized.append((size, str(population["name"])))
    if not sized:
        return {"state": "none_large_enough", "name": None}
    return {"state": "known", "name": max(sized)[1]}


def _journey(state: str, events: Optional[list[dict[str, str]]] = None, truncated: bool = False) -> dict[str, Any]:
    return {"state": state, "events": events or [], "truncated": truncated}


async def person_journey(tenant_id: str, person_ref: Optional[str], *, may_read: bool, own_grant: bool,
                         decided_at: Optional[str]) -> dict[str, Any]:
    """What the person did within a day of the decision: kinds and times, never content.

    ``not_shared`` covers every consent state, so the answer never says that one was withdrawn."""
    from dependencies.providers import get_cache
    from governance.consent.authority import evaluate_consent
    from repositories.repos import AnalyticsRepository
    from shared.temporal.instant import coerce_utc_lenient

    if not may_read:
        return _journey("withheld")
    moment = coerce_utc_lenient(decided_at) if decided_at else None
    if not person_ref or not own_grant or moment is None:
        return _journey("not_linked")
    for purpose in CONSENTS:
        if not (await evaluate_consent(tenant_id, person_ref, None, purpose))[0]:
            return _journey("not_shared")
    rows = await AnalyticsRepository(get_cache()).query_events(tenant_id, {
        "canonical_entity_id": person_ref, "start_date": (moment - _AROUND).isoformat(),
        "end_date": (moment + _AROUND).isoformat()}, limit=_MAX_READ)
    # When there are too many, those nearest to the decision stay.
    near = sorted(rows, key=lambda row: abs((coerce_utc_lenient(row["occurred_at"]) or moment + _AROUND) - moment))[:_MAX_EVENTS]
    events = sorted(({"kind": str(row.get("event_type") or "event"), "at": str(row["occurred_at"])} for row in near),
                    key=lambda event: event["at"])
    return _journey("shown", events, len(rows) > _MAX_EVENTS)
