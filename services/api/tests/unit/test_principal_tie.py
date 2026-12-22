"""Whose agent task is it? Only a recorded grant can say; a declaration never can."""
from __future__ import annotations

import pytest

from actions.agent_attribution.principal_tie import task_tie

ISSUED = "2026-12-10T12:00:00Z"
BEFORE, AFTER = "2026-12-09T00:00:00Z", "2026-12-11T00:00:00Z"


def grant(ref: str, person: str, **window) -> dict:
    return {"delegation_id": ref, "grantor_entity_id": person, "grantee_entity_id": "agent",
            "starts_at": "2026-12-01T00:00:00Z", "created_at": "2026-12-01T00:00:00Z", **window}


G_A, G_B = grant("g-a", "A"), grant("g-b", "B")


def tie(grants, *, verified=True, **task):
    return task_tie({"task_ref": "t", "issued_at": ISSUED, **task}, "A", grants, verified=verified)


@pytest.mark.parametrize("grants, task, expected", [
    # A cited grant decides, by the person who made it and when it applied.
    ([G_A, G_B], {"delegation_id": "g-a"}, "mine"),
    ([G_A, G_B], {"delegation_id": "g-b"}, "someone_elses"),
    ([G_A, G_B], {"delegation_id": "g-a", "declared_principal_ref": "B"}, "unassigned"),
    ([grant("g-a", "A", ends_at=BEFORE), G_B], {"delegation_id": "g-a"}, "unassigned"),
    ([grant("g-a", "A", revoked_at=BEFORE), G_B], {"delegation_id": "g-a"}, "unassigned"),
    ([grant("g-a", "A", revoked_at=AFTER), G_B], {"delegation_id": "g-a"}, "mine"),
    ([G_A, grant("g-b", "B", ends_at=BEFORE)], {"delegation_id": "g-b"}, "someone_elses"),
    ([G_A], {"delegation_id": "g-missing"}, "unassigned"),
    # An end that cannot be read is not an open-ended grant.
    ([grant("g-a", "A", ends_at="soon")], {"delegation_id": "g-a"}, "unassigned"),
    ([grant("g-a", "A", ends_at="soon")], {}, "unassigned"),
    # Uncited: only when one person could have asked.
    ([G_A, G_B], {"declared_principal_ref": "A"}, "unassigned"),
    ([G_A, G_B], {"declared_principal_ref": "B"}, "someone_elses"),
    ([G_A, G_B], {}, "unassigned"),
    ([G_A], {}, "mine"),
    ([G_A, grant("g-a2", "A")], {}, "mine"),
    ([G_A, grant("g-b", "B", ends_at=BEFORE)], {}, "mine"),
    ([G_A, grant("g-b", "B", ends_at="soon")], {}, "unassigned"),
    ([G_B], {}, "someone_elses"),
    ([], {}, "unassigned"),
    # A grant recorded after the task is no proof, however early it says it began.
    ([grant("g-a", "A", starts_at="2020-01-01T00:00:00Z", created_at=AFTER)], {}, "unassigned"),
    ([grant("g-a", "A", created_at=AFTER)], {"delegation_id": "g-a"}, "unassigned"),
    ([grant("g-a", "A", created_at=AFTER), grant("g-b", "B", ends_at=BEFORE)], {}, "unassigned"),
    ([grant("g-a", "A", created_at=None)], {}, "unassigned"),
    # Someone else's late record still means more than one person is possible.
    ([G_A, grant("g-b", "B", created_at=AFTER)], {}, "unassigned"),
    # A grant from an agent: which person is behind it is not known.
    ([G_A, grant("g-x", None)], {}, "unassigned"),
    ([grant("g-x", None)], {}, "unassigned"),
    ([G_A, grant("g-x", None)], {"delegation_id": "g-x"}, "unassigned"),
    # A name no grant matches is not known to be anyone's, so it is counted.
    ([G_A], {"declared_principal_ref": "alice@example.com"}, "unassigned"),
    ([G_A, grant("g-b", "B", ends_at=BEFORE)], {"declared_principal_ref": "B"}, "someone_elses"),
    # Grants that could not be read say nothing about the owner.
    (None, {"declared_principal_ref": "A"}, "unassigned"),
    (None, {"delegation_id": "g-a"}, "unassigned"),
    (None, {"declared_principal_ref": "B"}, "someone_elses"),
])
def test_task_tie(grants, task, expected):
    assert tie(grants, **task) == expected


def test_a_link_that_is_not_verified_never_claims_an_uncited_task():
    # Someone who grants themselves access to another person's agent.
    assert tie([G_A], verified=False) == "unassigned"


def test_a_grant_recorded_in_the_same_second_came_first():
    # A task's time is stored in whole seconds, a grant's is not.
    same = grant("g-a", "A", created_at=ISSUED[:19] + ".900000Z", starts_at=ISSUED)
    assert tie([same], delegation_id="g-a") == "mine"


@pytest.mark.parametrize("issued", [None, "", "yesterday"])
def test_a_task_without_a_readable_time_is_unassigned(issued):
    assert tie([G_A], delegation_id="g-a", issued_at=issued) == "unassigned"
