"""One profile id: the canonical entity id identity resolution assigns.

Compiled journeys and canonical activity are keyed by the SDK ``userId`` a
tenant sends. Identity resolution keys a person by the canonical entity id and
records the SDK user id as a tenant-scoped ``user_id`` alias (stored only as a
hash) plus a source identity that keeps the raw value. These helpers join the
two id spaces through that evidence, at read time:

* :func:`canonical_entity_for_sdk_user` resolves an SDK user id to the single
  canonical entity whose active alias owns it (``None`` when unresolved or
  ambiguous; never a guess).
* :func:`resolved_sdk_user_ids` lists the SDK user ids that currently resolve to
  a canonical entity. Each candidate from the entity's source identities is
  re-verified against the live alias, so a split or merge that moved the alias
  takes the SDK id (and its journeys) with it.

Nothing is re-keyed or copied: merges and splits stay governed by identity
resolution. Anonymous ids are never treated as profiles.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

MAX_SDK_USER_IDS = 50


@dataclass(frozen=True)
class SdkUserIdsRead:
    user_ids: tuple[str, ...] = ()
    truncated: bool = False
    available: bool = True
    reason: Optional[str] = None


def _repository(repository: Any = None) -> Any:
    if repository is not None:
        return repository
    from identity.identity.repository import IdentityResolutionRepository

    return IdentityResolutionRepository()


def _user_id_hash(tenant_id: str, user_id: str) -> str:
    from identity.identity.models import IdentitySignalType
    from identity.identity.resolver import _hash_signal

    return _hash_signal(IdentitySignalType.USER_ID, user_id, tenant_id)[0]


def _scoped_user_id(namespace: str, user_id: str) -> str:
    """The user id value the resolver hashes for one identity namespace.

    Mirrors ``identity.identity.signals.extract_signals``: SDK user ids are
    app-local, so events carrying a server-stamped ``identity_namespace``
    (``site:<site>`` or ``tenant:<tenant>``) resolve ``<namespace>:<user_id>``.
    An empty namespace is the bare id the explicit resolve route records.
    """
    return f"{namespace}:{user_id}" if namespace else user_id


async def _namespaces_for_sdk_user(repo: Any, tenant_id: str, user_id: str) -> set[str]:
    """Namespaces this tenant's SDK user id may be resolved under.

    The tenant namespace and the bare id always; plus every namespace recorded
    on the tenant's own source identities for this raw user id (site
    namespaces), so a site-scoped person resolves without guessing sites.
    """
    namespaces = {f"tenant:{tenant_id}", ""}
    try:
        rows = await repo._source_identities.find_many(
            filters={"tenant_id": tenant_id, "user_id": user_id}, limit=MAX_SDK_USER_IDS
        )
    except Exception:  # noqa: BLE001 - the default namespaces still apply
        rows = []
    for row in rows:
        if isinstance(row, dict) and row.get("tenant_id") == tenant_id:
            namespace = row.get("source_namespace")
            if isinstance(namespace, str) and namespace.strip():
                namespaces.add(namespace.strip())
    return namespaces


async def _owners_under(
    repo: Any, tenant_id: str, user_id: str, namespaces: set[str]
) -> set[str]:
    owners: set[str] = set()
    for namespace in sorted(namespaces):
        alias_hash = _user_id_hash(tenant_id, _scoped_user_id(namespace, user_id))
        if not alias_hash:
            continue
        entities = await repo.find_entities_by_alias(tenant_id, "user_id", alias_hash)
        owners.update(entity for entity in entities if isinstance(entity, str) and entity)
    return owners


async def canonical_entity_for_sdk_user(
    tenant_id: str, user_id: str, *, repository: Any = None
) -> Optional[str]:
    """The one canonical entity that owns this tenant's SDK user id, if any.

    Checked under every namespace the id may be resolved in; the same raw id
    owned by different entities in different apps is ambiguous (``None``).
    """
    if not tenant_id or not isinstance(user_id, str) or not user_id.strip():
        return None
    repo = _repository(repository)
    value = user_id.strip()
    owners = await _owners_under(
        repo, tenant_id, value, await _namespaces_for_sdk_user(repo, tenant_id, value)
    )
    return next(iter(owners)) if len(owners) == 1 else None


async def resolved_sdk_user_ids(
    tenant_id: str,
    canonical_entity_id: str,
    *,
    limit: int = MAX_SDK_USER_IDS,
    repository: Any = None,
) -> SdkUserIdsRead:
    """SDK user ids that currently resolve to ``canonical_entity_id``."""
    if not tenant_id or not canonical_entity_id:
        return SdkUserIdsRead(available=True)
    repo = _repository(repository)
    try:
        rows = await repo._source_identities.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            limit=limit + 1,
        )
    except Exception as exc:  # noqa: BLE001 - typed degradation, never a guess
        return SdkUserIdsRead(available=False, reason=f"source_identities_{type(exc).__name__}")
    truncated = len(rows) > limit
    # Each candidate is re-verified under the namespace its own source identity
    # was resolved in, so a site-scoped id is checked against that site's alias
    # and a merge or split that moved the alias takes the id with it.
    candidates: dict[str, set[str]] = {}
    for row in rows[:limit]:
        if not (
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and isinstance(row.get("user_id"), str)
            and row["user_id"].strip()
        ):
            continue
        namespace = row.get("source_namespace")
        scopes = candidates.setdefault(row["user_id"].strip(), set())
        if isinstance(namespace, str) and namespace.strip():
            scopes.add(namespace.strip())
        else:
            scopes.update({"", f"tenant:{tenant_id}"})
    verified: list[str] = []
    for user_id in sorted(candidates):
        try:
            owners = await _owners_under(repo, tenant_id, user_id, candidates[user_id])
        except Exception as exc:  # noqa: BLE001
            return SdkUserIdsRead(available=False, reason=f"user_alias_{type(exc).__name__}")
        if owners != {canonical_entity_id}:
            continue
        # Downstream joins (journey versions) key on the raw user id within the
        # tenant, not its namespace. An id another entity also holds under a
        # different namespace (two sites reusing one user id for different
        # people) would let both profiles read each other's journeys, so it is
        # ambiguous here and withheld.
        try:
            holders = await repo._source_identities.find_many(
                filters={"tenant_id": tenant_id, "user_id": user_id},
                limit=MAX_SDK_USER_IDS + 1,
            )
        except Exception as exc:  # noqa: BLE001
            return SdkUserIdsRead(available=False, reason=f"source_identities_{type(exc).__name__}")
        if any(
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("canonical_entity_id") not in (None, canonical_entity_id)
            for row in holders
        ):
            continue
        verified.append(user_id)
    return SdkUserIdsRead(user_ids=tuple(verified), truncated=truncated)
