"""Retention sweep background worker.

Runs daily (configurable via RETENTION_SWEEP_INTERVAL_HOURS) and calls
DataRetentionService.sweep() to age out expired records per tenant policy.

FT-8 (object-backed Bronze): the same sweep additionally applies the
storage-plane lifecycle — policy-driven retention from
config/storage_policies.yaml (retention_class / delete_behavior) over
externalized objects, their descriptor index, AND Bronze rows, with active
legal holds blocking every deletion — when
STORAGE_LIFECYCLE_RETENTION_ENABLED is true (default OFF).
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Optional

from shared.logger.logger import get_logger, metrics
from governance.security.retention import data_retention_service

logger = get_logger("aether.security.retention.worker")

_INTERVAL_HOURS = int(os.getenv("RETENTION_SWEEP_INTERVAL_HOURS", "24"))


async def storage_lifecycle_retention_pass() -> Optional[dict]:
    """FT-8: retention for externalized objects + Bronze rows (flag-gated).

    Returns the per-resource-type report, or None when
    STORAGE_LIFECYCLE_RETENTION_ENABLED is off (the default) — the sweep is
    then a pure no-op so the FT-7-era behavior is unchanged.
    """
    from config.settings import settings  # lazy — avoids import cycles

    if not settings.storage_plane.lifecycle_retention_enabled:
        return None
    from shared.storage.lifecycle import StorageLifecycle  # lazy

    return await StorageLifecycle().apply_retention_sweep()


async def support_case_retention_pass() -> int:
    """Hard-delete expired support cases and their cascading event evidence."""
    from journeys.support360.cases import SupportCaseRepository

    return await SupportCaseRepository().purge_expired()


async def agent_session_retention_pass(*, now: Optional[datetime] = None) -> int:
    """Hard-delete imported agent sessions 90 days after their last event."""
    from actions.agent_sessions.store import AgentSessionStore

    return await AgentSessionStore().purge_expired(now=now or datetime.now(timezone.utc))


async def agent_economics_retention_pass() -> int:
    """Hard-delete economic records past the retention their tenant set."""
    from intelligence.work_evidence.economics.store import purge_expired

    return await purge_expired()


async def agent_economics_refresh_pass() -> int:
    """Bring new source records into the ledger of every tenant that has asked for it once, then tell each what stands out."""
    from intelligence.work_evidence.economics.service import alert_all, refresh_all

    done = await refresh_all()
    await alert_all()
    return done


async def retention_sweep_loop(interval_hours: int = _INTERVAL_HOURS) -> None:
    """Background task: run retention sweep on a daily schedule."""
    logger.info(f"Retention sweep worker started: interval={interval_hours}h")
    while True:
        try:
            summary = await data_retention_service.sweep()
            logger.info(f"Retention sweep complete: {summary}")
        except Exception as e:
            logger.error(f"Retention sweep failed: {e}")
            metrics.increment("retention_sweep_loop_error")
        try:
            purged_cases = await support_case_retention_pass()
            logger.info(f"Support case retention complete: purged={purged_cases}")
        except Exception as e:
            logger.error(f"Support case retention failed: {e}")
            metrics.increment("retention_sweep_loop_error")
        try:
            purged_sessions = await agent_session_retention_pass()
            logger.info(f"Agent session retention complete: purged={purged_sessions}")
        except Exception as e:
            logger.error(f"Agent session retention failed: {e}")
            metrics.increment("retention_sweep_loop_error")
        try:
            purged_economics = await agent_economics_retention_pass()
            logger.info(f"Agent economics retention complete: purged={purged_economics}")
        except Exception as e:
            logger.error(f"Agent economics retention failed: {e}")
            metrics.increment("retention_sweep_loop_error")
        try:
            refreshed_economics = await agent_economics_refresh_pass()
            logger.info(f"Agent economics refresh complete: tenants={refreshed_economics}")
        except Exception as e:
            logger.error(f"Agent economics refresh failed: {e}")
            metrics.increment("retention_sweep_loop_error")
        try:
            lifecycle_report = await storage_lifecycle_retention_pass()
            if lifecycle_report is not None:
                logger.info(
                    f"Storage lifecycle retention complete: {lifecycle_report}"
                )
        except Exception as e:
            logger.error(f"Storage lifecycle retention failed: {e}")
            metrics.increment("retention_sweep_loop_error")
        await asyncio.sleep(interval_hours * 3600)
