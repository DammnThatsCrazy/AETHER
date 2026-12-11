"""Tenant surfaces in the readiness chain (WO-15 step 2f).

A separate block of ``GET /v1/activation/readiness``. It does not change the
chain's stages or ``overall``: a tenant can be ready to collect data while a
surface still waits for confirmation. Every blocker names its next action.

``None`` when ``FEATURE_TENANT_SURFACES`` is off, so the response is unchanged.
"""
from __future__ import annotations

from typing import Any, Optional


def _blocker(code: str, next_action: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "next_action": next_action, **extra}


def surfaces_readiness(registry: Any, backfill: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Pure composition from the registry and the backfill status."""
    confirmed = [s for s in registry.surfaces if s.state == "confirmed"]
    proposed = [s for s in registry.surfaces if s.state == "proposed"]
    blockers: list[dict[str, Any]] = []
    for surface in sorted(proposed, key=lambda s: s.tenant_surface_id):
        identifiers = [f"{i.identifier_type}:{i.value}" for i in surface.identifiers]
        blockers.append(_blocker(
            "surface_awaiting_confirmation",
            f"Confirm or retire {surface.display_name} "
            f"(POST /v1/tenant-surfaces/{surface.tenant_surface_id}/confirm or /retire)",
            tenant_surface_id=surface.tenant_surface_id, identifiers=identifiers))
    if not confirmed and not proposed:
        blockers.append(_blocker(
            "no_surfaces_registered",
            "Send SDK events with a bound site key, or propose a surface (POST /v1/tenant-surfaces/proposals)"))

    if backfill is None:
        backfill_out: dict[str, Any] = {"state": "unknown", "reason": "backfill_status_unavailable"}
        blockers.append(_blocker("backfill_status_unavailable", "Retry; the backfill checkpoint could not be read"))
    else:
        checkpoint = backfill.get("checkpoint") or {}
        if backfill.get("current"):
            state = "current"
        elif checkpoint.get("mapping_version") == backfill.get("mapping_version") and \
                checkpoint.get("state") not in (None, "complete"):
            state = "running"
        else:
            state = "not_current"
        backfill_out = {"state": state, "mapping_version": backfill.get("mapping_version"),
                        "checkpoint_mapping_version": checkpoint.get("mapping_version"),
                        "events_corrected": (checkpoint.get("counts") or {}).get("corrected")}
        if state == "not_current" and confirmed:
            blockers.append(_blocker(
                "backfill_not_current",
                f"Re-assign history under mapping {backfill.get('mapping_version')} "
                "(POST /v1/tenant-surfaces/backfill)"))

    state = "ready" if not blockers else "needs_action"
    return {
        "state": state,
        "registered": len(confirmed),
        "awaiting_confirmation": [s.tenant_surface_id for s in sorted(proposed, key=lambda s: s.tenant_surface_id)],
        "mapping_version": registry.mapping_version,
        "policy_version": registry.policy.policy_version,
        "backfill": backfill_out,
        "blockers": blockers,
    }


async def tenant_surfaces_readiness(tenant_id: str) -> Optional[dict[str, Any]]:
    """The readiness block, or ``None`` when the feature is off."""
    from tenancy.surfaces.assignment import surfaces_enabled
    from tenancy.surfaces.backfill import backfill_status
    from tenancy.surfaces.registry import TenantSurfaceStore

    if not surfaces_enabled():
        return None
    try:
        registry = await TenantSurfaceStore().load(tenant_id)
    except Exception as exc:  # noqa: BLE001 - reported, never hidden
        return {"state": "unknown", "reason": f"registry_unreadable:{type(exc).__name__}",
                "blockers": [_blocker("registry_unreadable", "Retry; the surface registry could not be read")]}
    try:
        backfill = await backfill_status(tenant_id)
    except Exception:  # noqa: BLE001 - the block says the status is unknown
        backfill = None
    return surfaces_readiness(registry, backfill)
