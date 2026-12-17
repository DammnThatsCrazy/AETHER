"""Cadence scheduler (``FEATURE_AI_VISIBILITY_SCHEDULER``).

Every interval, for every tenant that has question sets, start and execute the
sets whose cadence has elapsed. Each run goes through the same entitlement,
estimate, cap and metering path as a manual run; a refused run is recorded and
the loop moves on.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from .probes import ProbeService
from .store import QuestionSetRepository

logger = logging.getLogger("aether.ai_visibility.scheduler")


async def sweep(service: Optional[ProbeService] = None) -> dict[str, Any]:
    service = service or ProbeService()
    tenants = await QuestionSetRepository().distinct_tenant_ids()
    out: dict[str, Any] = {}
    for tenant_id in tenants:
        try:
            out[tenant_id] = [{"set_id": r.get("set_id"), "state": r.get("state"), "refused": r.get("refused")}
                              for r in await service.run_due(tenant_id)]
        except Exception:  # one tenant must not stop the sweep
            logger.exception("AI visibility: scheduled sweep failed for one tenant")
            out[tenant_id] = "error"
    return out


async def run_forever(interval_seconds: int, service: Optional[ProbeService] = None) -> None:
    interval = max(300, int(interval_seconds))
    while True:
        try:
            await sweep(service)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — the loop survives one bad tick
            logger.exception("AI visibility: scheduler tick failed")
        await asyncio.sleep(interval)


__all__ = ["run_forever", "sweep"]
