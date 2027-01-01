"""Each tenant's approved campaign actions, and the job that rechecks the chain for them.

An administrator stores the policy. The job rereads a rolling window of the
tenant's own SDK transactions and replaces their evidence. It only reads chains.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field

from journeys.measurement.refresh_web3 import refresh_window
from journeys.measurement.web3_receipts import Policy, ReceiptWorker
from repositories.repos import AdminRepository, TenantOwnedRepository
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.measurement.web3_policy")

TICK_S = 60.0
#: One tenant's pass. A longer one stops, keeps what it stored and continues at the next check.
PASS_S = 600.0


class PolicyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: Policy
    enabled: bool = True
    window_hours: int = Field(24, strict=True, ge=1, le=168)
    interval_minutes: int = Field(60, strict=True, ge=15, le=1440)


class Web3PolicyRepository(TenantOwnedRepository):
    """One row per tenant, stored under the tenant's own ID."""

    def __init__(self) -> None:
        super().__init__("web3_campaign_policies")

    async def read(self, tenant: str) -> dict | None:
        return await self.for_tenant(tenant).find_by_id(tenant)

    async def save(self, tenant: str, given: PolicyInput, actor: str) -> dict | None:
        """The stored row, or None when somebody else saved at the same moment."""
        row = await self.read(tenant)
        values = {**given.model_dump(mode="json"), "tenant_id": tenant, "updated_by": actor}
        if row is None:
            values |= {"revision": 1, "checked_at": None}
            return values if await self.insert_if_absent(tenant, values, tenant) else None
        # A changed policy is checked at the next pass, and evidence from the old one is read again.
        values = {**row, **values, "revision": row["revision"] + 1, "checked_at": None}
        return values if await self.replace_if_matches(tenant, values, tenant, {"revision": row["revision"]}) else None

    async def forget(self, tenant: str) -> bool:
        return await self.read(tenant) is not None and await self.delete(tenant)


def shown(row: dict) -> dict:
    return {name: row.get(name) for name in (
        "policy", "enabled", "window_hours", "interval_minutes", "revision", "updated_by", "updated_at",
        "checked_at", "last_check")}


def _due(row: dict, now: datetime) -> bool:
    if not row.get("enabled"):
        return False
    checked = row.get("checked_at")
    return not checked or now - datetime.fromisoformat(checked) >= timedelta(minutes=row["interval_minutes"])


async def check_tenant(tenant: str, now: datetime, *, repository=None, worker=ReceiptWorker) -> dict | None:
    """One due pass, or None when it is not due or another process took it."""
    repository = repository or Web3PolicyRepository()
    row = await repository.read(tenant)
    if not row or not _due(row, now):
        return None
    before = {"revision": row["revision"], "checked_at": row["checked_at"]}
    mine = {**row, "checked_at": now.isoformat()}
    if not await repository.replace_if_matches(tenant, mine, tenant, before):
        return None
    result: dict = {"started_at": now.isoformat()}
    job = worker(tenant, Policy.model_validate(row["policy"]))
    # What was pending at the last check is read once more, however long ago that was within a week.
    since = now - timedelta(hours=row["window_hours"])
    if row["checked_at"]:
        since = min(since, max(datetime.fromisoformat(row["checked_at"]), now - timedelta(days=7)))
    since -= timedelta(minutes=row["interval_minutes"])
    try:
        async with asyncio.timeout(PASS_S):
            result["counts"] = await refresh_window(
                job, since, now, scheduled=True)
        result["state"] = "partial" if result["counts"].keys() & {"unavailable", "malformed"} else "complete"
    except TimeoutError:
        result["state"] = "continues"
    except ValueError:
        result["state"] = "window_too_large"
    except Exception as exc:  # noqa: BLE001 - one tenant never stops the next
        logger.warning("web3 campaign check failed: %s", type(exc).__name__)
        metrics.increment("web3_campaign_check_errors_total")
        result["state"] = "failed"
    result["finished_at"] = datetime.now(timezone.utc).isoformat()
    # An administrator who saved during the pass wins.
    await repository.replace_if_matches(
        tenant, {**mine, "last_check": result}, tenant,
        {"revision": row["revision"], "checked_at": mine["checked_at"]})
    return result


async def check_once(now: datetime | None = None, **options) -> int:
    done = 0
    for tenant in await Web3PolicyRepository().distinct_tenant_ids():
        if await AdminRepository().is_suspended(tenant):
            continue
        # Earlier tenants can take minutes, so each check starts at its own time.
        done += await check_tenant(tenant, now or datetime.now(timezone.utc), **options) is not None
    return done


async def run_web3_campaign_loop(interval_seconds: float = TICK_S) -> None:
    while True:
        try:
            await check_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one pass
            logger.warning("web3 campaign pass failed: %s", type(exc).__name__)
            metrics.increment("web3_campaign_check_errors_total")
        await asyncio.sleep(interval_seconds)
