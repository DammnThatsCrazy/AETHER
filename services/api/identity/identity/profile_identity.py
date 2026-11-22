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


async def canonical_entity_for_sdk_user(
    tenant_id: str, user_id: str, *, repository: Any = None
) -> Optional[str]:
    """The one canonical entity that owns this tenant's SDK user id, if any."""
    if not tenant_id or not isinstance(user_id, str) or not user_id.strip():
        return None
    alias_hash = _user_id_hash(tenant_id, user_id.strip())
    if not alias_hash:
        return None
    entities = await _repository(repository).find_entities_by_alias(
        tenant_id, "user_id", alias_hash
    )
    owners = {entity for entity in entities if isinstance(entity, str) and entity}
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
    candidates = sorted(
        {
            row["user_id"].strip()
            for row in rows[:limit]
            if isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and isinstance(row.get("user_id"), str)
            and row["user_id"].strip()
        }
    )
    verified: list[str] = []
    for user_id in candidates:
        try:
            owner = await canonical_entity_for_sdk_user(tenant_id, user_id, repository=repo)
        except Exception as exc:  # noqa: BLE001
            return SdkUserIdsRead(available=False, reason=f"user_alias_{type(exc).__name__}")
        if owner == canonical_entity_id:
            verified.append(user_id)
    return SdkUserIdsRead(user_ids=tuple(verified), truncated=truncated)
