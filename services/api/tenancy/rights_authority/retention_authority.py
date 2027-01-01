"""Retention authority: real inputs for the §9 lifecycle precedence (WO-01).

``lifecycle.resolve_effective_lifecycle`` implements the blueprint §9
precedence. This module gathers the inputs it is decided on from the
authorities that already exist (no separate retention platform):

* **legal hold** (level 2): an active ``storage_legal_holds`` row covering the
  tenant, resource type and (when given) subject;
* **DataRightsGrant** (level 5): the source's grant. A revoked or expired grant
  terminates contributed source data (``delete``, blueprint §3.5
  ``contributed_source_data: delete_by_policy``); an active grant decides
  through its own ``retention_authority.lifecycle_defaults`` or
  ``termination_authority``, and is not decisive when it expresses neither;
* **event retention class** (level 7): the event registry's ``retentionClass``.
  While its window runs the event is preserved, so a ``financial_7y`` event
  outlives the one-year storage window. A window that has passed decides
  nothing, and a shorter class never removes an event earlier;
* **storage policy** (level 8): ``config/storage_policies.yaml`` for the
  resource type: ``preserve`` and the compliance-owned ``legal`` retention class
  preserve, otherwise the policy's ``delete_behavior`` (``tombstone`` /
  ``hard_delete``) once the retention window has passed.

Levels with no stored authority today (legal prohibition, contract, source
license, tenant rights profile) are reported in
``unavailable_levels`` and never invented: an absent input is not decisive.

``RIGHTS_RETENTION_ROLLOUT`` (``off`` default, ``shadow``, ``enforce``) gates
the decision in the storage retention sweep, like the read and export gates:
``shadow`` records each decision beside the sweep and changes nothing;
``enforce`` skips a deletion the decision does not allow. Stored events are
decided per source and per running event class (:func:`event_scopes`), so the
grant of one source never keeps or releases the events of another.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Iterable, Mapping, Optional

from shared.logger.logger import get_logger

logger = get_logger("aether.rights_irrl.retention_authority")

ROLLOUT_ENV_VAR = "RIGHTS_RETENTION_ROLLOUT"

#: Levels with no stored authority yet; reported, never invented.
UNAVAILABLE_LEVELS: tuple[str, ...] = (
    "legal_prohibition", "contract", "source_license", "tenant_profile",
)

#: Actions under which a retention sweep may remove or stub data.
DESTRUCTIVE_ACTIONS = frozenset({"delete", "hard_delete", "tombstone", "anonymize", "recompute"})


def rollout_mode() -> str:
    """``off``, ``shadow`` or ``enforce``; any other set value runs as ``shadow``."""
    value = (os.getenv(ROLLOUT_ENV_VAR) or "off").strip().lower()
    if value in ("", "off"):
        return "off"
    return "enforce" if value == "enforce" else "shadow"


@dataclass(frozen=True)
class RetentionDecision:
    """The effective retention action for one scope, and why."""

    tenant_id: str
    resource_type: Optional[str]
    action: str
    basis: str
    reason_codes: tuple[str, ...]
    decision_ref: Optional[str] = None
    unavailable_levels: tuple[str, ...] = UNAVAILABLE_LEVELS
    inputs: dict[str, Any] = field(default_factory=dict)

    @property
    def allows_removal(self) -> bool:
        return self.action in DESTRUCTIVE_ACTIONS

    def summary(self) -> dict[str, Any]:
        return {"action": self.action, "basis": self.basis, "reason_codes": list(self.reason_codes),
                "decision_ref": self.decision_ref, "unavailable_levels": list(self.unavailable_levels)}


def event_class_running(event_type: str, age: timedelta) -> Optional[str]:
    """The event's registry retention class while its window runs, else None."""
    from ingestion.ingestion.generated_registry import EVENT_RETENTION_CLASS

    name = EVENT_RETENTION_CLASS.get(event_type)
    if name is None or name == "permanent":
        return name
    window = re.search(r"_(\d+)([dy])$", name)
    if window is None:
        return name  # A class this code cannot read never releases the event.
    return name if age < timedelta(days=int(window[1]) * (366 if window[2] == "y" else 1)) else None


async def event_scopes(
    tenant_id: str, events: Iterable[tuple[Any, Mapping[str, Any], timedelta]],
) -> dict[tuple[Optional[str], Optional[str]], list[Any]]:
    """Group stored events (key, payload, age) by rights source and running event class."""
    from actions.agentic_observability.financial_accounts import FinancialConnectionRepository
    from actions.agentic_observability.mcp_feed import stored_rights_source

    scopes: dict[tuple[Optional[str], Optional[str]], list[Any]] = {}
    accounts: Optional[list[str]] = None
    for key, payload, age in events:
        envelope = payload.get("observation_envelope")
        rights = envelope.get("rights") if isinstance(envelope, Mapping) else None
        source = rights.get("source_id") if isinstance(rights, Mapping) else None
        if not source and isinstance((payload.get("properties") or {}), Mapping) and (
                payload.get("properties") or {}).get("mcpFeed"):
            if accounts is None:
                accounts = [row["id"] for row in await FinancialConnectionRepository().all(tenant_id)]
            source = stored_rights_source(dict(payload), accounts)
        kind = str(payload.get("event_type") or payload.get("type") or "")
        scopes.setdefault((str(source) if source else None, event_class_running(kind, age)), []).append(key)
    return scopes


def _status(grant: Any) -> str:
    status = getattr(grant, "status", None)
    return str(getattr(status, "value", status) or "").strip().lower()


def _grant_input(grant: Any) -> Any:
    """The grant's retention rule, or None when the grant is not decisive.

    * revoked / expired: contributed source data terminates (``delete``);
    * ``retention_authority.lifecycle_defaults`` naming one action: that action;
    * ``termination_authority``: the grant itself (the lifecycle resolver maps
      its §3.5 verbs);
    * otherwise not decisive: an active grant that expresses nothing about
      retention says nothing about it.
    """
    if grant is None:
        return None
    ref = getattr(grant, "data_rights_grant_id", None)
    if getattr(grant, "revoked_at", None) is not None or _status(grant) in ("revoked", "expired"):
        return {"action": "delete", "grant_ref": ref, "basis": "grant_terminated"}
    retention = getattr(grant, "retention_authority", None)
    defaults = {str(d).strip().lower() for d in (getattr(retention, "lifecycle_defaults", None) or []) if d}
    if len(defaults) == 1:
        return {"action": next(iter(defaults)), "grant_ref": ref, "basis": "grant_retention_authority"}
    if getattr(grant, "termination_authority", None) is not None:
        return grant
    return None


def _storage_input(resource_type: Optional[str]) -> Optional[dict[str, Any]]:
    if not resource_type:
        return None
    from shared.storage.manager import policy_for

    try:
        policy = policy_for(resource_type)
    except Exception:  # noqa: BLE001 - an unknown type has no storage authority here
        return None
    if policy.retention_class == "legal" or policy.delete_behavior == "preserve":
        return {"action": "preserve", "retention_class": policy.retention_class,
                "delete_behavior": policy.delete_behavior}
    return {"action": policy.delete_behavior, "retention_class": policy.retention_class,
            "delete_behavior": policy.delete_behavior}


async def _source_grant(tenant_id: str, source_id: str) -> Any:
    """The source's most recent grant whatever its status (a revoked one still decides)."""
    from connectors.integrations.data_rights.service import data_rights_service

    effective = await data_rights_service.get_effective_grant(tenant_id, source_id)
    if effective is not None:
        return effective
    grants = [g for g in await data_rights_service.list_grants(tenant_id=tenant_id)
              if str(getattr(g, "source_id", "")) == source_id]
    if not grants:
        return None
    grants.sort(key=lambda g: str(getattr(g, "revoked_at", None) or getattr(g, "granted_at", None) or ""))
    return grants[-1]


async def resolve_retention(
    tenant_id: str,
    resource_type: Optional[str] = None,
    *,
    source_id: Optional[str] = None,
    subject_ref: Optional[str] = None,
    grant: Any = None,
    event_retention_class: Optional[str] = None,
    artifact_derivation_class: Optional[str] = None,
    lifecycle: Any = None,
    persist: bool = True,
) -> RetentionDecision:
    """Decide retention for one scope from the stored authorities (§9 precedence).

    ``event_retention_class`` is a class whose window still runs (:func:`event_class_running`).
    """
    from tenancy.rights_authority.lifecycle import resolve_effective_lifecycle

    inputs: dict[str, Any] = {}
    hold = None
    if resource_type:
        if lifecycle is None:
            from shared.storage.lifecycle import StorageLifecycle

            lifecycle = StorageLifecycle()
        hold = await lifecycle.active_hold(tenant_id, resource_type, subject_ref)
    if hold:
        inputs["legal_hold"] = {"legal_hold_id": hold.get("id") or hold.get("hold_id"),
                                "scope": {k: hold.get(k) for k in ("resource_type", "subject_ref") if hold.get(k)}}
    if grant is None and source_id:
        grant = await _source_grant(tenant_id, source_id)
    grant_input = _grant_input(grant)
    if isinstance(grant_input, dict):
        inputs["grant"] = grant_input
    elif grant_input is not None:
        inputs["grant"] = {"grant_ref": getattr(grant_input, "data_rights_grant_id", None),
                           "basis": "grant_termination_authority"}
    if event_retention_class:
        inputs["event_retention_class"] = event_retention_class
    storage = _storage_input(resource_type)
    if storage:
        inputs["storage_policy"] = storage

    resolution = await resolve_effective_lifecycle(
        tenant_id=tenant_id,
        artifact_ref=resource_type,
        legal_hold={"legal_hold_id": inputs["legal_hold"]["legal_hold_id"], "active": True} if hold else None,
        grant=grant_input,
        storage_policy=storage,
        event_retention_class=event_retention_class,
        artifact_derivation_class=artifact_derivation_class,
        persist=persist,
    )
    return RetentionDecision(
        tenant_id=tenant_id, resource_type=resource_type, action=resolution.action,
        basis=resolution.basis, reason_codes=tuple(resolution.reason_codes),
        decision_ref=resolution.decision_ref, inputs=inputs,
    )


__all__ = [
    "DESTRUCTIVE_ACTIONS", "ROLLOUT_ENV_VAR", "RetentionDecision", "UNAVAILABLE_LEVELS",
    "event_class_running", "event_scopes", "resolve_retention", "rollout_mode",
]
