"""Saved what-ifs of Parallel Worlds: the question and a mark of its evidence, never the answer or who asked."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from governance.security.repositories import _ScopedRepo
from repositories.repos import canonical_utc_timestamp

TABLE = "agent_world_recipes"
MAX_RECIPES = 200           # per workspace
CHANGE = ("change", "rule", "version", "option", "allowed", "amount", "currency")
#: The fields that can hold the ID of a person or of their agent.
_NAMES = ("option", "agent", "rule")


class WorldRecipeRepository(_ScopedRepo):
    def __init__(self) -> None:
        super().__init__(TABLE)


async def count(tenant_id: str) -> int:
    return await WorldRecipeRepository().count({"tenant_id": tenant_id})


async def keep(tenant_id: str, asked: dict[str, Any], *, start: str, end: str, digest: str) -> dict[str, Any]:
    return await WorldRecipeRepository().insert(secrets.token_hex(16), {
        "tenant_id": tenant_id, **{key: asked[key] for key in (*CHANGE, "agent")}, "window_start": start, "window_end": end,
        "evidence_digest": digest, "saved_at": canonical_utc_timestamp(datetime.now(timezone.utc))})


async def newest(tenant_id: str) -> list[dict[str, Any]]:
    return await WorldRecipeRepository().find_many(filters={"tenant_id": tenant_id}, limit=MAX_RECIPES, sort_by="saved_at")


async def find(tenant_id: str, ref: str) -> Optional[dict[str, Any]]:
    row = await WorldRecipeRepository().find_by_id(ref)
    return row if row and row.get("tenant_id") == tenant_id else None


async def on_hold(row: dict[str, Any]) -> bool:
    from shared.storage.lifecycle import StorageLifecycle

    # Without a name in it, any hold on this kind of record covers it.
    for ref in [row[key] for key in _NAMES if row[key]] or [None]:
        if await StorageLifecycle().active_hold(row["tenant_id"], TABLE, ref) is not None:
            return True
    return False


async def remove(row: dict[str, Any]) -> None:
    await WorldRecipeRepository().delete(row["id"])


async def names_beside(tenant_id: str, refs: Iterable[str]) -> set[str]:
    """Every ID in the recipes that name one of ``refs``: deleting those would take these with them."""
    wanted = set(refs)
    rows = await WorldRecipeRepository().find_many(filters={"tenant_id": tenant_id}, limit=2 * MAX_RECIPES)
    return {row[key] for row in rows if wanted & {row[key] for key in _NAMES} for key in _NAMES if row[key]}


async def erase_subject(tenant_id: str, refs: Iterable[str]) -> int:
    """Delete every recipe that names one of the IDs. There are at most ``MAX_RECIPES``, give or take two saved at once."""
    wanted, deleted = set(refs), 0
    for row in await WorldRecipeRepository().find_many(filters={"tenant_id": tenant_id}, limit=2 * MAX_RECIPES):
        if wanted & {row[key] for key in _NAMES}:
            deleted += await WorldRecipeRepository().delete(row["id"])
    return deleted
