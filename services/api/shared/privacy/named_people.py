"""The fields of an event that can name a person other than its own user.

An agent's event may say who signed, paid, checked, approved or was worked for. Each store that keeps
events matches on these when it erases a person, and a replay or late delivery is held back by them.
A field is matched whole: a list or a longer text that merely contains an ID is not read here.
"""
from __future__ import annotations

from typing import Any, Mapping

PERSON_KEYS = (
    "creatorRef", "workerRef", "signerRef", "payerRef", "beneficiaryRef", "verifiedBy", "recommendedBy", "overriddenBy",
    "modifiedBy", "ownerActorId", "approverActorId", "beneficiaryActorId", "principalId",
)
#: Who did the work and for whom, in the event's ``actor_context``.
ACTOR_KEYS = ("principal", "reportedPrincipalRef", "initiator", "executor", "operator", "beneficiary")
#: A financial report keeps its parties in ``properties.mcpFeed``: one subject, and one participant per role.
FEED_ROLES = ("requester", "approver", "operator", "payer", "payee", "wallet", "principal")


def _both(names: tuple[str, ...]) -> tuple[str, ...]:
    """Each name in camelCase and in snake_case."""
    snake = ("".join(f"_{c.lower()}" if c.isupper() else c for c in name) for name in names)
    return tuple(dict.fromkeys([*names, *snake]))


PROPERTY_FIELDS, ACTOR_FIELDS = _both(PERSON_KEYS), _both(ACTOR_KEYS)
_ACTOR_BLOCKS = ("actor_context", "actorContext")


def _named(holder: Any, fields: tuple[str, ...]) -> set[str]:
    if not isinstance(holder, Mapping):
        return set()
    return {value for field in fields if isinstance(value := holder.get(field), str) and value}


def named_in_feed(properties: Any) -> set[str]:
    """The parties of a financial report."""
    feed = properties.get("mcpFeed") if isinstance(properties, Mapping) else None
    if not isinstance(feed, Mapping):
        return set()
    roles = feed.get("participants")
    parties = [feed.get("subject"), *(roles.get(role) for role in FEED_ROLES if isinstance(roles, Mapping))]
    return set().union(*(_named(party, ("id",)) for party in parties))


def named_in_properties(properties: Any) -> set[str]:
    return _named(properties, PROPERTY_FIELDS) | named_in_feed(properties)


def named_people(event: Any) -> set[str]:
    """Everyone an event names in these fields, in the shape the intake stores it."""
    if not isinstance(event, Mapping):
        return set()
    context = event.get("context")
    found = named_in_properties(event.get("properties")) | named_in_properties(context)
    for holder in (event, context):
        if isinstance(holder, Mapping):
            for block in _ACTOR_BLOCKS:
                found |= _named(holder.get(block), ACTOR_FIELDS)
    return found


def _any_of(holder: str, fields: tuple[str, ...], refs: str) -> str:
    names = ", ".join(f"'{field}'" for field in fields)
    return f"EXISTS (SELECT 1 FROM unnest(ARRAY[{names}]) AS field WHERE {holder}->>field = ANY({refs}))"


def feed_names_sql(properties: str, refs: str) -> str:
    """:func:`named_in_feed` as a predicate."""
    paths = ["{mcpFeed,subject,id}", *(f"{{mcpFeed,participants,{role},id}}" for role in FEED_ROLES)]
    paths = ", ".join(f"'{path}'" for path in paths)
    # EXISTS, because comparing a field that is absent gives NULL instead of false.
    return f"EXISTS (SELECT 1 FROM unnest(ARRAY[{paths}]) AS path WHERE ({properties})#>>path::text[] = ANY({refs}))"


def properties_name_sql(properties: str, refs: str) -> str:
    """:func:`named_in_properties` as a predicate. ``properties`` is a JSONB expression, ``refs`` a text[] one."""
    return f"({_any_of(f'({properties})', PROPERTY_FIELDS, refs)} OR {feed_names_sql(properties, refs)})"


def event_names_sql(event: str, refs: str) -> str:
    """:func:`named_people` as a predicate over a JSONB event."""
    parts = [properties_name_sql(f"{event}->'properties'", refs), properties_name_sql(f"{event}->'context'", refs)]
    parts += [_any_of(f"({holder}->'{block}')", ACTOR_FIELDS, refs)
              for holder in (event, f"{event}->'context'") for block in _ACTOR_BLOCKS]
    return "(" + " OR ".join(parts) + ")"
