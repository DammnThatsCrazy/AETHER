"""Hourly: erase the workspaces whose recovery window has ended.

Runs in every environment and has no off switch. A customer who asked for
deletion has lost access to the workspace, so nothing else can finish it.
"""
from __future__ import annotations

import asyncio

from shared.logger.logger import get_logger, metrics
from tenancy.account_lifecycle.service import account_lifecycle_service

logger = get_logger("aether.account_lifecycle.worker")


async def run_account_deletion_loop(interval_seconds: float = 3600.0) -> None:
    while True:
        try:
            counts = await account_lifecycle_service.run_due()
            for outcome, count in counts.items():
                if count:
                    metrics.increment("account_deletions_total", value=count, labels={"outcome": outcome})
            if any(counts.values()):
                logger.info("account deletions: %s", counts)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one tick
            logger.error("account deletion pass failed: %s", type(exc).__name__)
            metrics.increment("account_deletion_pass_errors_total")
        await asyncio.sleep(interval_seconds)
