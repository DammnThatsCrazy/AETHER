"""The canonical entity id is the one profile id; SDK user ids join to it."""

from __future__ import annotations

import pytest

from identity.identity.profile_identity import (
    canonical_entity_for_sdk_user,
    resolved_sdk_user_ids,
)


class _Store:
    def __init__(self, rows):
        self.rows = rows

    async def find_many(self, filters, limit):
        return [
            row for row in self.rows
            if all(row.get(key) == value for key, value in filters.items())
        ][:limit]


class _Repo:
    """Aliases keyed by the real tenant-scoped user_id hash."""

    def __init__(self, aliases, sources):
        self.aliases = aliases  # {(tenant, hash): [entity, ...]}
        self._source_identities = _Store(sources)

    async def find_entities_by_alias(self, tenant_id, alias_type, alias_value_hash):
        assert alias_type == "user_id"
        return list(self.aliases.get((tenant_id, alias_value_hash), []))


def _hash(tenant, user_id):
    from identity.identity.profile_identity import _user_id_hash

    return _user_id_hash(tenant, user_id)


@pytest.mark.asyncio
async def test_sdk_user_resolves_to_its_single_canonical_entity():
    repo = _Repo({("t1", _hash("t1", "u-1")): ["ent-1"]}, [])
    assert await canonical_entity_for_sdk_user("t1", "u-1", repository=repo) == "ent-1"
    # Unresolved, wrong tenant, or ambiguous ownership never guesses.
    assert await canonical_entity_for_sdk_user("t1", "u-2", repository=repo) is None
    assert await canonical_entity_for_sdk_user("t2", "u-1", repository=repo) is None
    ambiguous = _Repo({("t1", _hash("t1", "u-1")): ["ent-1", "ent-2"]}, [])
    assert await canonical_entity_for_sdk_user("t1", "u-1", repository=ambiguous) is None


@pytest.mark.asyncio
async def test_resolved_sdk_user_ids_reverify_live_aliases():
    sources = [
        {"tenant_id": "t1", "canonical_entity_id": "ent-1", "user_id": "u-1"},
        # Stale source identity: its alias moved to ent-2 after a split.
        {"tenant_id": "t1", "canonical_entity_id": "ent-1", "user_id": "u-moved"},
        # Anonymous-only source identity is not a profile id.
        {"tenant_id": "t1", "canonical_entity_id": "ent-1", "anonymous_id": "anon-1"},
        {"tenant_id": "t2", "canonical_entity_id": "ent-1", "user_id": "u-other-tenant"},
    ]
    aliases = {
        ("t1", _hash("t1", "u-1")): ["ent-1"],
        ("t1", _hash("t1", "u-moved")): ["ent-2"],
    }
    read = await resolved_sdk_user_ids("t1", "ent-1", repository=_Repo(aliases, sources))
    assert read.available is True
    assert read.user_ids == ("u-1",)


def _scoped_hash(tenant, namespace, user_id):
    # The ingestion worker hashes the SDK user id scoped by the server-stamped
    # identity namespace (identity.identity.signals.extract_signals).
    return _hash(tenant, f"{namespace}:{user_id}")


@pytest.mark.asyncio
async def test_worker_namespaced_aliases_resolve_both_ways():
    """/v1/batch identify resolves under tenant:/site: namespaces; the profile
    join must find those aliases, learning site namespaces from the tenant's
    own source identities."""
    sources = [
        {"tenant_id": "t1", "canonical_entity_id": "ent-1", "user_id": "u-1",
         "source_namespace": "tenant:t1"},
        {"tenant_id": "t1", "canonical_entity_id": "ent-3", "user_id": "u-site",
         "source_namespace": "site:shop.example"},
    ]
    aliases = {
        ("t1", _scoped_hash("t1", "tenant:t1", "u-1")): ["ent-1"],
        ("t1", _scoped_hash("t1", "site:shop.example", "u-site")): ["ent-3"],
    }
    repo = _Repo(aliases, sources)
    assert await canonical_entity_for_sdk_user("t1", "u-1", repository=repo) == "ent-1"
    assert await canonical_entity_for_sdk_user("t1", "u-site", repository=repo) == "ent-3"
    assert (await resolved_sdk_user_ids("t1", "ent-1", repository=repo)).user_ids == ("u-1",)
    assert (await resolved_sdk_user_ids("t1", "ent-3", repository=repo)).user_ids == ("u-site",)


@pytest.mark.asyncio
async def test_same_user_id_owned_by_two_entities_across_namespaces_is_ambiguous():
    sources = [
        {"tenant_id": "t1", "canonical_entity_id": "ent-a", "user_id": "u-1",
         "source_namespace": "site:a.example"},
        {"tenant_id": "t1", "canonical_entity_id": "ent-b", "user_id": "u-1",
         "source_namespace": "site:b.example"},
    ]
    aliases = {
        ("t1", _scoped_hash("t1", "site:a.example", "u-1")): ["ent-a"],
        ("t1", _scoped_hash("t1", "site:b.example", "u-1")): ["ent-b"],
    }
    repo = _Repo(aliases, sources)
    # Two apps' user u-1 are different people: no single profile, never a guess.
    assert await canonical_entity_for_sdk_user("t1", "u-1", repository=repo) is None
    # Neither profile is handed the raw id: journey versions join on the raw
    # user id within the tenant (not its namespace), so both profiles would
    # read each other's journeys.
    assert (await resolved_sdk_user_ids("t1", "ent-a", repository=repo)).user_ids == ()
    assert (await resolved_sdk_user_ids("t1", "ent-b", repository=repo)).user_ids == ()
