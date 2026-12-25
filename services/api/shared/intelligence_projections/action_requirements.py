"""What an intended action needs beyond usable 360 data.

``action_eligibility`` answers whether the data an action depends on is
usable. That is necessary, not sufficient: contacting a person also needs
their timezone known and their consent, and an agent acting for someone
needs that person's delegation to be in force *now*, not when the plan was
made. This module names those prerequisites per action and checks them at
evaluation time.

Requirements:

=========================  =================================================
``subject_timezone_known``  the person's shared timezone resolution is
                            ``known`` (``identity.profile.subject_timezone``)
``consent:<purpose>``       the person granted ``<purpose>``
``current_delegation``      when an agent acts, an active delegation from the
                            principal to the agent covers this action on this
                            subject at evaluation time
=========================  =================================================

Unknown actions have no preset: only their data is judged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

#: action -> (consequential, requirements). Investigations read freely.
ACTION_PRESETS: dict[str, dict[str, Any]] = {
    "schedule_outreach": {
        "consequential": True,
        "requirements": ("subject_timezone_known", "consent:marketing", "current_delegation"),
    },
    "retention_intervention": {
        "consequential": True,
        "requirements": ("consent:marketing", "current_delegation"),
    },
    "adjust_spend": {"consequential": True, "requirements": ("current_delegation",)},
    "flag_suspicious": {"consequential": False, "requirements": ()},
    "evaluate_profitability": {"consequential": False, "requirements": ()},
    "evaluate_geographic_expansion": {"consequential": False, "requirements": ()},
}


@dataclass
class ActionActor:
    """Who would act: a human operator, or an agent acting for a principal."""

    kind: str = "human"
    entity_id: Optional[str] = None
    principal_entity_id: Optional[str] = None


@dataclass
class RequirementProviders:
    """Lookups the checks read; injected so the checks stay testable."""

    timezone: Optional[Callable[[str, str], Awaitable[dict]]] = None
    consent: Optional[Callable[[str, str, str], Awaitable[bool]]] = None
    active_delegations: Optional[Callable[[str, str], Awaitable[list[dict]]]] = None
    extras: dict[str, Any] = field(default_factory=dict)


def preset_for(action: str) -> Optional[dict[str, Any]]:
    return ACTION_PRESETS.get(action)


def _delegation_covers(row: dict, *, action: str, resource: str, principal: str, now: datetime) -> bool:
    from actions.delegation.engine import DelegationEngine

    if row.get("grantor_entity_id") != principal or row.get("revoked_at"):
        return False
    for bound, after in (("starts_at", False), ("ends_at", True)):
        raw = row.get(bound)
        if not raw:
            continue
        try:
            at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return False
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if (after and now >= at) or (not after and now < at):
            return False
    scope = row.get("scope") or {}
    actions = scope.get("actions") or []
    resources = scope.get("resources") or []
    if action not in actions and "*" not in actions:
        return False
    return not resources or any(DelegationEngine._resource_matches(p, resource) for p in resources)


async def _check(
    requirement: str, *, tenant_id: str, subject_id: str, action: str,
    actor: ActionActor, providers: RequirementProviders, now: datetime,
) -> dict[str, Any]:
    out: dict[str, Any] = {"requirement": requirement}
    try:
        if requirement == "subject_timezone_known":
            if providers.timezone is None:
                return {**out, "met": False, "reason": "timezone_resolution_unavailable"}
            resolution = await providers.timezone(tenant_id, subject_id)
            state = resolution.get("state")
            return {**out, "met": state == "known", "reason": None if state == "known" else f"timezone_{state}",
                    "zone": resolution.get("zone")}
        if requirement.startswith("consent:"):
            purpose = requirement.split(":", 1)[1]
            if providers.consent is None:
                return {**out, "met": False, "reason": "consent_unavailable"}
            granted = await providers.consent(tenant_id, subject_id, purpose)
            return {**out, "met": bool(granted), "reason": None if granted else "consent_not_granted"}
        if requirement == "current_delegation":
            if actor.kind != "agent":
                return {**out, "met": True, "reason": "not_agent_actor"}
            if not actor.entity_id or not actor.principal_entity_id:
                return {**out, "met": False, "reason": "agent_or_principal_unknown"}
            if providers.active_delegations is None:
                return {**out, "met": False, "reason": "delegations_unavailable"}
            rows = await providers.active_delegations(actor.entity_id, tenant_id)
            resource = f"entity:{subject_id}"
            for row in rows:
                if _delegation_covers(row, action=action, resource=resource,
                                      principal=actor.principal_entity_id, now=now):
                    return {**out, "met": True, "reason": None,
                            "delegation_id": row.get("delegation_id") or row.get("id")}
            return {**out, "met": False, "reason": "no_current_delegation_for_action"}
    except Exception as exc:  # noqa: BLE001 - an unreadable prerequisite is unmet
        return {**out, "met": False, "reason": f"check_failed_{type(exc).__name__}"}
    return {**out, "met": False, "reason": "unknown_requirement"}


async def evaluate_action_requirements(
    *,
    tenant_id: str,
    subject_id: str,
    action: str,
    actor: Optional[ActionActor] = None,
    providers: Optional[RequirementProviders] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Each prerequisite of ``action``, checked now; ``met`` only if all are."""
    preset = preset_for(action)
    actor = actor or ActionActor()
    providers = providers or default_providers()
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if preset is None:
        return {"preset": False, "met": True, "requirements": [], "evaluatedAt": now.isoformat()}
    checks = [
        await _check(req, tenant_id=tenant_id, subject_id=subject_id, action=action,
                     actor=actor, providers=providers, now=now)
        for req in preset["requirements"]
    ]
    return {
        "preset": True,
        "met": all(c["met"] for c in checks),
        "unmet": [c["requirement"] for c in checks if not c["met"]],
        "requirements": checks,
        "evaluatedAt": now.isoformat(),
    }


def default_providers() -> RequirementProviders:
    """The production lookups: shared timezone, consent store, delegation store."""

    async def _timezone(tenant_id: str, subject_id: str) -> dict:
        from identity.profile.subject_timezone import resolve_subject_timezone

        return await resolve_subject_timezone(tenant_id, subject_id)

    async def _consent(tenant_id: str, subject_id: str, purpose: str) -> bool:
        from repositories.repos import ConsentRepository
        from shared.privacy.consent_enforcement import check_consent

        return await check_consent(ConsentRepository(), tenant_id, subject_id, purpose)

    async def _delegations(grantee: str, tenant_id: str) -> list[dict]:
        from repositories.repos import DelegationRepository

        return await DelegationRepository().active_for(grantee, tenant_id)

    return RequirementProviders(timezone=_timezone, consent=_consent, active_delegations=_delegations)


__all__ = [
    "ACTION_PRESETS",
    "ActionActor",
    "RequirementProviders",
    "default_providers",
    "evaluate_action_requirements",
    "preset_for",
]
