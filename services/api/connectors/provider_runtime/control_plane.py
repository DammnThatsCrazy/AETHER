"""Provider connections as managed integrations (Reconciled Control Plane).

A connection is a durable thing a tenant owns with a state that can go wrong, so
the control plane should see it. This module is the whole of that seam, and it
points one way: it depends on the plane, and nothing under
``connectors.managed_integrations`` imports it. ``workers/runtime/specs.py``
hands these three functions to the reconcile loop.

* :func:`register_missing_connections` gives every connection a registration and
  an open admission record. Neither grants anything (CP-03).
* :func:`connection_evidence` reads the connection as it stands now, desired
  beside observed. Credentials are never read, only whether a reference exists.
* :class:`ConnectionRecovery` is the one change the plane may ask for: test a
  ``failed`` connection again, through the runtime's own orchestrator. It runs
  only for an approved ChangeSet. The runtime keeps every credential and every
  state move.

Which states are a problem, and whose:

* ``failed`` with a credential can be tested again, so it reads as a missing
  ``verified_connection`` capability and plans a ``provider_runtime_change``;
* a state only a person can clear (``reauthorization_required``,
  ``permission_missing`` and the rest of :data:`NEEDS_A_PERSON`) reads as
  ``degraded`` health and becomes an ActionRequired;
* a connection in setup, or one that was switched off or revoked on purpose, is
  not drift;
* a deleted connection has no observation.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from connectors.provider_runtime.connection import (
    ConnectionOrchestrator,
    ProviderConnection,
    ProviderConnectionRepository,
)
from shared.integration_contracts.lifecycle import ConnectionState
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.provider_runtime.control_plane")

INTEGRATION_KIND = "provider_runtime_connection"
VERIFIED_CONNECTION = "verified_connection"
REGISTER_BATCH = 500
NEEDS_A_PERSON = frozenset({
    ConnectionState.DEGRADED, ConnectionState.TOKEN_EXPIRING, ConnectionState.PERMISSION_MISSING,
    ConnectionState.REAUTHORIZATION_REQUIRED, ConnectionState.WEBHOOK_INVALID, ConnectionState.SYNC_FAILED,
})


async def register_missing_connections(*, limit: int = REGISTER_BATCH) -> int:
    """Register connections the plane does not know yet. Returns how many."""
    from connectors.managed_integrations import flags
    from connectors.managed_integrations.admission import IntegrationAdmissionFacts, admit
    from connectors.managed_integrations.repository import get_managed_integration_repository

    if not flags.enabled():
        return 0
    registry, registered = get_managed_integration_repository(), 0
    for row in await ProviderConnectionRepository().unregistered(registry, limit=limit):
        connection_id, tenant_id = str(row["id"]), str(row["tenant_id"])
        environment_id = str(row.get("environment") or "unknown")  # never a guessed one
        try:
            # Admission first: a registration without one would never be retried.
            await admit(IntegrationAdmissionFacts(
                managed_integration_ref=connection_id, tenant_id=tenant_id, environment_id=environment_id,
                source_ref=connection_id, integration_kind=INTEGRATION_KIND, source_origin="provider",
            ), actor="provider-runtime")
            await registry.register(
                managed_integration_id=connection_id, tenant_id=tenant_id, environment_id=environment_id,
                integration_kind=INTEGRATION_KIND, source_ref=connection_id, source_origin="provider",
                source_owner="tenant", provider_ref=str(row.get("provider_identity") or "") or None)
            registered += 1
        except Exception as exc:  # noqa: BLE001 - one connection must not stop the rest
            metrics.increment("provider_connection_registration_failed_total")
            logger.warning("connection not registered with the control plane tenant=%s connection=%s: %s",
                           tenant_id, connection_id, type(exc).__name__)
    return registered


async def connection_evidence(row: dict[str, Any], now: datetime) -> Optional[tuple[Any, Any, Optional[dict[str, str]]]]:
    """Desired and observed state for one registration; ``None`` for other kinds."""
    if row.get("integration_kind") != INTEGRATION_KIND:
        return None
    from connectors.managed_integrations.desired_policy import build_desired_state
    from connectors.managed_integrations.sensors import observed_from_provider_connection

    ref, tenant_id = str(row["managed_integration_id"]), str(row["tenant_id"])
    environment_id = str(row["environment_id"])
    connection = await ProviderConnectionRepository().find(ref)
    if connection is not None and connection.tenant_id != tenant_id:
        raise ValueError("the connection belongs to another tenant")
    recoverable = bool(connection and connection.state == ConnectionState.FAILED and connection.credential_ref)
    needs_person = bool(connection and not recoverable
                        and (connection.state in NEEDS_A_PERSON or connection.state == ConnectionState.FAILED))
    desired = build_desired_state(
        managed_integration_id=ref, tenant_id=tenant_id, environment_id=environment_id,
        desired_state_id=row.get("desired_state_ref") or f"rcds_{ref}",
        minimum_capabilities=[(VERIFIED_CONNECTION, "available")] if recoverable else None)
    observed = observed_from_provider_connection(
        managed_integration_ref=ref, tenant_id=tenant_id, environment_id=environment_id,
        connection_state=connection.state.value if connection else None,
        provider_identity=connection.provider_identity if connection else None,
        credential_ref=connection.credential_ref or None if connection else None,
        last_successful_sync_at=connection.last_successful_sync_at if connection else None,
        last_verified_at=connection.last_verified_at if connection else None,
        health_status="degraded" if needs_person else None,
        observed_at=now)
    return desired, observed, {VERIFIED_CONNECTION: "missing"} if recoverable else None


class ConnectionRecovery:
    """Applies an approved ``provider_runtime_change``: test a failed connection again."""

    def __init__(self, orchestrator: Optional[ConnectionOrchestrator] = None, registry: Any = None) -> None:
        self._orchestrator = orchestrator or ConnectionOrchestrator()
        self._registry = registry

    async def _connection(self, change: Any) -> Optional[ProviderConnection]:
        return await self._orchestrator.connections.find(str(change.target_ref))

    async def apply(self, change: Any, _actuator: Any) -> Any:
        from connectors.managed_integrations.actuators import ActuatorApplyResult

        connection = await self._connection(change)
        if connection is None or connection.state != ConnectionState.FAILED:
            # Deleted, or already moved on: whatever it is now is not ours to undo.
            return ActuatorApplyResult(outcome="not_applied", detail="the connection is no longer failed")
        registry = self._registry
        if registry is None:
            from connectors.provider_runtime.registry import provider_registry as registry
        plugin = registry.get(connection.provider_identity)
        if plugin is None:
            return ActuatorApplyResult(outcome="not_applied", detail="the provider plugin is not installed")
        connection = self._orchestrator.transition(connection, ConnectionState.AVAILABLE)
        try:
            result = await self._orchestrator.test_connection(connection, plugin=plugin)
        except Exception as exc:  # noqa: BLE001 - nothing was stored, so it still reads failed
            return ActuatorApplyResult(outcome="not_applied", detail=f"the test could not run: {type(exc).__name__}")
        return ActuatorApplyResult(outcome="applied",
                                   detail="verified" if result.success else "the provider still refuses it")

    async def verify(self, change: Any, _actuator: Any) -> Any:
        from connectors.managed_integrations.actuators import ActuatorVerifyResult

        connection = await self._connection(change)
        ok = connection is not None and connection.state != ConnectionState.FAILED
        return ActuatorVerifyResult(technical="passed" if ok else "failed", semantic="passed" if ok else "failed",
                                    note=f"connection is {connection.state.value if connection else 'gone'}")

    async def rollback(self, change: Any, _actuator: Any) -> Any:
        from connectors.managed_integrations.actuators import ActuatorApplyResult

        # A refused test leaves the connection ``failed``, which is where it started.
        return ActuatorApplyResult(outcome="applied", detail="the connection is failed, as before")


__all__ = ["ConnectionRecovery", "INTEGRATION_KIND", "connection_evidence", "register_missing_connections"]
