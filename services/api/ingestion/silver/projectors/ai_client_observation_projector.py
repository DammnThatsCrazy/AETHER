"""Silver projector for ``ai_invocation_client_observed`` (Workstream E).

A client app's report of a model call is kept in its own store,
``ai_client_observations``, and is never promoted to a canonical
``ai_execution_facts`` row:

- the tenant is the envelope's authenticated tenant; a payload claim must match;
- the installation is resolved from the registry within that tenant
  (``resolved``, ``revoked`` or ``unresolved``), never trusted from the payload;
- one record per (tenant, invocation): an identical replay is skipped, a
  changed digest is quarantined in ``ai_client_observations_conflicts`` and
  metered, and the first record stays;
- a record waits as ``server_fact_state: "pending"`` until a server fact for the
  same invocation exists; ``link_late_parents`` links it exactly once;
- its grade is ``declared`` and nothing here ever raises it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Iterable, Optional

from pydantic import ValidationError

from config.settings import settings
from ingestion.silver.projectors.ai_invocation_projector import AI_EXECUTION_FACTS_STORE, fact_key
from ingestion.silver.projectors.base import BaseProjector, ProjectionResult
from shared.logger.logger import get_logger, metrics
from shared.store import get_store
from shared.temporal.clock import SystemClock
from value.economic.ai_models import AIInvocationClientObserved

logger = get_logger("aether.silver.ai_client_observation_projector")

AI_CLIENT_OBSERVATIONS_STORE = "ai_client_observations"
CONFLICTS_STORE = AI_CLIENT_OBSERVATIONS_STORE + "_conflicts"
EVENT_TYPE = "ai_invocation_client_observed"

DISPOSITION_WRITTEN = "written"
DISPOSITION_DUPLICATE = "skipped_duplicate"
DISPOSITION_CONFLICT = "rejected_conflict"
DISPOSITION_INVALID = "rejected_invalid"
DISPOSITION_FLAG_OFF = "skipped_flag_disabled"

_CLOCK = SystemClock()


def _payload(event: dict[str, Any]) -> dict[str, Any]:
    payload = dict(event.get("properties") or {})
    ctx = event.get("context") or {}
    tenant = str(ctx.get("tenantId") or event.get("tenantId") or "")
    if not tenant:
        raise ValueError("no authenticated tenant on the envelope")
    if payload.get("tenant_id") not in (None, "", tenant):
        raise ValueError("tenant_id does not match the authenticated tenant")
    payload["tenant_id"] = tenant
    return payload


def _digest(observed: AIInvocationClientObserved) -> str:
    body = observed.model_dump(mode="json", exclude={"tenant_id"})
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def _installation_state(tenant_id: str, installation_id: str) -> str:
    from repositories.installation_repo import get_installation_repository

    row = await get_installation_repository().get(f"t:{tenant_id}", installation_id)
    if not row or row.get("tenant_scope") != f"t:{tenant_id}":
        return "unresolved"
    if row.get("revoked_at") or row.get("trust_state") == "revoked":
        return "revoked"
    return "resolved"


async def _already_reported(
    observed: AIInvocationClientObserved, key: str, digest: str, existing: dict
) -> tuple[str, Optional[dict]]:
    if existing.get("digest") == digest:
        metrics.increment("ai_client_observation_duplicate_total")
        return DISPOSITION_DUPLICATE, None
    await get_store(CONFLICTS_STORE).set(f"{key}:{digest}", {
        "tenant_id": observed.tenant_id, "invocation_id": observed.invocation_id,
        "digest": digest, "existing_digest": existing.get("digest"),
        "received_at": _CLOCK.now().isoformat(),
    })
    metrics.increment("ai_client_observation_conflict_total")
    logger.warning("ai_client_observation_conflict tenant=%s invocation=%s quarantined",
                   observed.tenant_id, observed.invocation_id)
    return DISPOSITION_CONFLICT, None


async def write_client_observation(observed: AIInvocationClientObserved) -> tuple[str, Optional[dict]]:
    store = get_store(AI_CLIENT_OBSERVATIONS_STORE)
    key = fact_key(observed.tenant_id, observed.invocation_id)
    digest = _digest(observed)
    existing = await store.get(key)
    if existing is not None:
        return await _already_reported(observed, key, digest, existing)

    server_fact = await get_store(AI_EXECUTION_FACTS_STORE).get(key)
    record = {
        **observed.model_dump(mode="json"),
        "digest": digest,
        "evidence_grade": "declared",
        "installation_state": await _installation_state(observed.tenant_id, observed.installation_id),
        "server_fact_state": "matched" if server_fact else "pending",
        "received_at": _CLOCK.now().isoformat(),
    }
    # Another report of this call may have been stored since the read above; the
    # first one stays, and this one is then a duplicate or a conflict.
    earlier: Optional[dict] = None

    def _insert(current: Optional[dict]) -> dict:
        nonlocal earlier
        earlier = current
        return record if current is None else current

    await store.atomic_update(key, _insert)
    if earlier is not None:
        return await _already_reported(observed, key, digest, earlier)
    metrics.increment("ai_client_observation_written_total",
                      labels={"installation_state": record["installation_state"]})
    return DISPOSITION_WRITTEN, record


async def project_client_observation(event: dict[str, Any]) -> tuple[str, Optional[dict]]:
    """Validate a Bronze event and keep the client's report."""
    if not settings.ai_economics.execution_facts_enabled:
        return DISPOSITION_FLAG_OFF, None
    try:
        observed = AIInvocationClientObserved.model_validate(_payload(event))
    except (ValidationError, ValueError) as exc:
        metrics.increment("ai_client_observation_rejected_total", labels={"reason": "invalid_payload"})
        logger.warning("ai_invocation_client_observed rejected: %s", type(exc).__name__)
        return DISPOSITION_INVALID, None
    return await write_client_observation(observed)


async def client_observations_for(tenant_id: str, invocation_ids: Iterable[str]) -> list[dict]:
    store = get_store(AI_CLIENT_OBSERVATIONS_STORE)
    rows = await asyncio.gather(*(store.get(fact_key(tenant_id, i)) for i in dict.fromkeys(invocation_ids)))
    return [r for r in rows if r and r.get("tenant_id") == tenant_id]


async def client_observations_for_action(tenant_id: str, action_id: str) -> list[dict]:
    rows = await get_store(AI_CLIENT_OBSERVATIONS_STORE).find(tenant_id=tenant_id, action_id=action_id)
    return [r for r in rows if r.get("tenant_id") == tenant_id]


async def link_late_parents(tenant_id: str) -> int:
    """Mark pending reports whose server fact now exists. Idempotent; returns how many linked."""
    store = get_store(AI_CLIENT_OBSERVATIONS_STORE)
    facts = get_store(AI_EXECUTION_FACTS_STORE)
    linked = 0
    for row in await store.find(tenant_id=tenant_id, server_fact_state="pending"):
        key = fact_key(tenant_id, row["invocation_id"])
        if await facts.get(key) is None:
            continue
        await store.set(key, {**row, "server_fact_state": "matched"})
        metrics.increment("ai_client_observation_linked_total")
        linked += 1
    return linked


class AIClientObservationProjector(BaseProjector):
    """Dispatcher-facing projector for ``ai_invocation_client_observed`` only."""

    handles = frozenset({EVENT_TYPE})

    def project(self, event: dict[str, Any]) -> ProjectionResult | None:
        if event.get("type") not in self.handles:
            return None
        if not settings.ai_economics.execution_facts_enabled:
            return ProjectionResult(table=AI_CLIENT_OBSERVATIONS_STORE, rows=[], skipped=True,
                                    skip_reason="ai_execution_facts_disabled")
        try:
            observed = AIInvocationClientObserved.model_validate(_payload(event))
        except (ValidationError, ValueError):
            metrics.increment("ai_client_observation_rejected_total", labels={"reason": "invalid_payload"})
            return ProjectionResult(table=AI_CLIENT_OBSERVATIONS_STORE, rows=[], skipped=True,
                                    skip_reason="invalid_payload")
        self._schedule_write(observed)
        row = {"id": fact_key(observed.tenant_id, observed.invocation_id), "tenant_id": observed.tenant_id,
               "installation_id": observed.installation_id, "status": observed.status}
        return ProjectionResult(table=AI_CLIENT_OBSERVATIONS_STORE, rows=[row])

    @staticmethod
    def _schedule_write(observed: AIInvocationClientObserved) -> None:
        async def _safe_write() -> None:
            try:
                await write_client_observation(observed)
            except Exception as exc:  # noqa: BLE001 - never propagate into the event loop
                logger.warning("ai_client_observation write failed: %s", type(exc).__name__)

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(_safe_write())
            else:
                loop.run_until_complete(_safe_write())
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("ai_client_observation scheduling failed: %s", type(exc).__name__)
