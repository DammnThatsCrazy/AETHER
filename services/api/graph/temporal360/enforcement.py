"""Automatic gateway enforcement on verified parity (C2 decision, 2026-11-24).

When the global mutation-gateway mode is ``shadow``, a tenant is promoted to
``enforce`` as soon as a parity run proves its history is the truth the
projection serves: the full ledger replay equals the live projected graph,
the replay digest reproduces, and the ledger was read without truncation.
Until then its writes keep the shadow behaviour.

A later failed parity run does not silently demote a promoted tenant: it is
recorded (``last_parity_failed``) for operators to investigate, because a
mismatch after promotion means something wrote around the gateway, and
enforce is the safer state for that.

The gateway reads promotions through a short in-process cache so the write
path never waits on a database read.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS

CACHE_SECONDS = 60.0


class GatewayPromotionRepository(BaseRepository):
    """One row per promoted tenant (``graph_gateway_promotions``)."""

    def __init__(self) -> None:
        super().__init__("graph_gateway_promotions")


# -inf, not 0.0: the monotonic clock counts from boot, so 0.0 looks fresh on a machine just started.
_cache: dict[str, Any] = {"loaded_at": float("-inf"), "tenants": frozenset()}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parity_passed(result: dict[str, Any]) -> bool:
    return bool(result.get("parity_verified") and result.get("digest_verified")
                and not result.get("truncated"))


async def record_parity_result(result: dict[str, Any], *, repo: Optional[GatewayPromotionRepository] = None
                               ) -> dict[str, Any]:
    """Promote on a passing run; record a failure without demoting."""
    repo = repo or GatewayPromotionRepository()
    tenant_id = str(result.get("tenant_id") or "")
    if not tenant_id:
        raise ValueError("parity result has no tenant_id")
    existing = await repo.find_by_id(tenant_id)
    if parity_passed(result):
        row = {
            "tenant_id": tenant_id,
            "promoted_at": (existing or {}).get("promoted_at") or _now(),
            "last_verified_at": _now(),
            "ledger_digest": result.get("ledger_digest"),
            "checkpoint_id": result.get("checkpoint_id"),
            "ledger_rows": result.get("ledger_rows"),
            "last_parity_failed": None,
        }
        await (repo.update(tenant_id, row) if existing else repo.insert(tenant_id, row))
        invalidate_cache()
        return {"promoted": True, "newly_promoted": existing is None, **row}
    if existing:
        failure = {"at": _now(), "ledger_digest": result.get("ledger_digest"),
                   "projection_digest": result.get("projection_digest"),
                   "truncated": bool(result.get("truncated"))}
        await repo.update(tenant_id, {**existing, "last_parity_failed": failure})
        return {"promoted": True, "newly_promoted": False, "last_parity_failed": failure}
    return {"promoted": False, "newly_promoted": False}


async def promoted_tenants(*, repo: Optional[GatewayPromotionRepository] = None,
                           force: bool = False) -> frozenset[str]:
    if not force and time.monotonic() - _cache["loaded_at"] < CACHE_SECONDS:
        return _cache["tenants"]
    repo = repo or GatewayPromotionRepository()
    try:
        rows = await repo.find_many(filters=None, limit=ALL_ROWS)
        tenants = frozenset(str(r.get("tenant_id")) for r in rows if r.get("tenant_id"))
    except Exception:  # an unreadable store keeps the last known set
        tenants = _cache["tenants"]
    _cache.update(loaded_at=time.monotonic(), tenants=tenants)
    return tenants


def invalidate_cache() -> None:
    _cache["loaded_at"] = float("-inf")


async def effective_mode(global_mode: str, tenant_id: Optional[str], *, auto_enforce: bool) -> str:
    """``enforce`` for a promoted tenant while the global mode is ``shadow``."""
    if global_mode != "shadow" or not auto_enforce or not tenant_id:
        return global_mode
    return "enforce" if str(tenant_id) in await promoted_tenants() else global_mode


__all__ = [
    "GatewayPromotionRepository",
    "effective_mode",
    "invalidate_cache",
    "parity_passed",
    "promoted_tenants",
    "record_parity_result",
]
