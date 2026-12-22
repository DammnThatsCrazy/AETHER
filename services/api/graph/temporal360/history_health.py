"""Graph history health for operators (C2 / WO-10).

What an operator needs to judge whether a tenant's history is the truth its
projection serves, in one read:

* **gateway**: the global mutation-gateway mode, the tenant's effective mode
  (``enforce`` once auto-promoted while the global mode is ``shadow``) and
  whether auto-enforcement is on;
* **last parity run**: recorded by the ``graph.history_parity`` job for every
  run, passing or not (``graph_history_parity_status``, one row per tenant), so
  a tenant that fails before it was ever promoted is still visible with why;
* **promotion**: when it was promoted, when it was last verified, and the last
  failed run after promotion (which means something wrote around the gateway);
* **checkpoints**: replay checkpoint descriptors, newest first;
* **ready**: the tenant meets ``historical_reconstruction_ready``: effective
  ``enforce``, and the last run verified parity and digest without truncation.

Nothing here reads graph payloads; it reports digests, counts and states.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository


class ParityStatusRepository(BaseRepository):
    """The latest parity run per tenant (``graph_history_parity_status``)."""

    def __init__(self) -> None:
        super().__init__("graph_history_parity_status")


_STATUS_FIELDS = ("ledger_rows", "last_offset", "ledger_digest", "projection_digest",
                  "parity_verified", "digest_verified", "truncated", "checkpoint_id")


async def record_parity_status(result: dict[str, Any], *,
                               repo: Optional[ParityStatusRepository] = None) -> dict[str, Any]:
    """Keep the latest parity run for the tenant, passing or failing."""
    repo = repo or ParityStatusRepository()
    tenant_id = str(result.get("tenant_id") or "")
    if not tenant_id:
        raise ValueError("parity result has no tenant_id")
    existing = await repo.find_by_id(tenant_id) or {}
    passed = bool(result.get("parity_verified") and result.get("digest_verified")
                  and not result.get("truncated"))
    row = {
        "tenant_id": tenant_id,
        **{k: result.get(k) for k in _STATUS_FIELDS},
        "passed": passed,
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "runs": int(existing.get("runs") or 0) + 1,
        "consecutive_failures": 0 if passed else int(existing.get("consecutive_failures") or 0) + 1,
        "promoted": bool((result.get("enforcement") or {}).get("promoted")),
    }
    await (repo.update(tenant_id, row) if existing else repo.insert(tenant_id, row))
    return row


async def tenant_history_health(tenant_id: str, *, status_repo: Any = None, promotions: Any = None,
                                checkpoints: Any = None) -> dict[str, Any]:
    from config.settings import settings
    from graph.temporal360.enforcement import GatewayPromotionRepository, effective_mode
    from graph.temporal360.history_checkpoints import HistoryCheckpointStore

    observatory = settings.temporal_observatory
    global_mode = observatory.mutation_gateway_mode
    effective = await effective_mode(global_mode, tenant_id, auto_enforce=observatory.auto_enforce_on_parity)
    last = await (status_repo or ParityStatusRepository()).find_by_id(tenant_id)
    promotion = await (promotions or GatewayPromotionRepository()).find_by_id(tenant_id)
    try:
        saved = await (checkpoints or HistoryCheckpointStore()).list_for_tenant(tenant_id)
    except Exception as exc:  # noqa: BLE001 - a read gap is reported, not hidden
        saved, checkpoint_error = [], type(exc).__name__
    else:
        checkpoint_error = None
    ready = bool(effective == "enforce" and last and last.get("passed"))
    blocking = []
    if effective != "enforce":
        blocking.append(f"gateway_{effective}")
    if not last:
        blocking.append("no_parity_run")
    elif not last.get("passed"):
        blocking.append("last_parity_failed" if not last.get("truncated") else "parity_truncated")
    return {
        "tenant_id": tenant_id,
        "gateway": {"global_mode": global_mode, "effective_mode": effective,
                    "auto_enforce_on_parity": bool(observatory.auto_enforce_on_parity)},
        "last_parity": last,
        "promotion": promotion,
        "checkpoints": saved,
        "checkpoint_read_error": checkpoint_error,
        "ready": ready,
        "blocking": blocking,
    }


async def fleet_history_health(*, limit: int = 500, status_repo: Any = None, promotions: Any = None) -> dict[str, Any]:
    """Every tenant with a parity run or a promotion, failing ones first."""
    from graph.temporal360.enforcement import GatewayPromotionRepository

    runs = {r["tenant_id"]: r for r in await (status_repo or ParityStatusRepository()).find_many(limit=limit)
            if r.get("tenant_id")}
    promoted = {r["tenant_id"]: r for r in await (promotions or GatewayPromotionRepository()).find_many(limit=limit)
                if r.get("tenant_id")}
    tenants = []
    for tenant_id in sorted(set(runs) | set(promoted)):
        run, promotion = runs.get(tenant_id) or {}, promoted.get(tenant_id)
        tenants.append({
            "tenant_id": tenant_id,
            "promoted": promotion is not None,
            "promoted_at": (promotion or {}).get("promoted_at"),
            "failed_after_promotion": bool((promotion or {}).get("last_parity_failed")),
            "last_run_at": run.get("ran_at"),
            "last_run_passed": run.get("passed"),
            "consecutive_failures": run.get("consecutive_failures", 0),
            "truncated": run.get("truncated"),
        })
    tenants.sort(key=lambda t: (not t["failed_after_promotion"], t["last_run_passed"] is not False,
                                t["tenant_id"]))
    return {
        "tenants": tenants,
        "totals": {
            "tenants": len(tenants),
            "promoted": sum(1 for t in tenants if t["promoted"]),
            "failing": sum(1 for t in tenants if t["last_run_passed"] is False),
            "failed_after_promotion": sum(1 for t in tenants if t["failed_after_promotion"]),
        },
    }


__all__ = [
    "ParityStatusRepository",
    "fleet_history_health",
    "record_parity_status",
    "tenant_history_health",
]
