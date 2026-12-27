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
``human_inactive``          the person's own events (agent work excluded)
                            were zero over the last 30 days, on a complete
                            session read
``routine_established``     the person has an established routine to compare
                            against (``routine_profile``)
=========================  =================================================

Outreach evaluates the person's quiet hours in the resolved timezone.
The operator's notification settings are independent.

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
        "requirements": ("human_inactive", "consent:marketing", "current_delegation"),
    },
    "evaluate_behavioral_drift": {"consequential": True, "requirements": ("routine_established",)},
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
    #: (tenant, subject, purpose) -> bool, or {"granted": bool, "reason": str}
    consent: Optional[Callable[[str, str, str], Awaitable[Any]]] = None
    active_delegations: Optional[Callable[[str, str], Awaitable[list[dict]]]] = None
    #: (tenant, subject) -> {"available", "complete", "person_events_30d", "routine_state"}
    activity: Optional[Callable[[str, str], Awaitable[dict]]] = None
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


def outside_quiet_hours(preference: Any, zone: str, at: datetime) -> bool:
    """Half-open local wall times, including overnight ranges and DST folds."""
    from datetime import time
    from zoneinfo import ZoneInfo

    if preference is None:
        return True
    if not isinstance(preference, dict):
        return False
    try:
        start, end = (time.fromisoformat(preference[key]) for key in ("start", "end"))
        if start.tzinfo or end.tzinfo or start == end:
            return False
        local = at.astimezone(ZoneInfo(zone)).time()
    except (KeyError, TypeError, ValueError):
        return False
    return not (start <= local < end if start < end else local >= start or local < end)


async def _check(
    requirement: str, *, tenant_id: str, subject_id: str, action: str,
    actor: ActionActor, providers: RequirementProviders, now: datetime,
    subject_kind: str = "entity",
) -> dict[str, Any]:
    out: dict[str, Any] = {"requirement": requirement}
    try:
        if requirement == "subject_timezone_known":
            if providers.timezone is None:
                return {**out, "met": False, "reason": "timezone_resolution_unavailable"}
            resolution = await providers.timezone(tenant_id, subject_id)
            state = resolution.get("state")
            from shared.temporal.zones import is_valid_iana_zone
            if state == "known" and not is_valid_iana_zone(resolution.get("zone")):
                return {**out, "met": False, "reason": "timezone_invalid"}
            if state == "known" and action == "schedule_outreach" and not outside_quiet_hours(
                    resolution.get("quiet_hours"), resolution.get("zone"), now):
                return {**out, "met": False, "reason": "subject_quiet_hours"}
            return {**out, "met": state == "known", "reason": None if state == "known" else f"timezone_{state}",
                    "zone": resolution.get("zone")}
        if requirement.startswith("consent:"):
            purpose = requirement.split(":", 1)[1]
            if providers.consent is None:
                return {**out, "met": False, "reason": "consent_unavailable"}
            granted = await providers.consent(tenant_id, subject_id, purpose)
            if isinstance(granted, dict):
                met = granted.get("granted") is True
                return {**out, "met": met,
                        "reason": None if met else (granted.get("reason") or "consent_not_granted")}
            return {**out, "met": granted is True, "reason": None if granted is True else "consent_not_granted"}
        if requirement in {"human_inactive", "routine_established"}:
            if providers.activity is None:
                return {**out, "met": False, "reason": "activity_unavailable"}
            activity = await providers.activity(tenant_id, subject_id)
            if activity.get("available") is not True:
                return {**out, "met": False, "reason": activity.get("reason") or "activity_unavailable"}
            if activity.get("complete") is not True:
                return {**out, "met": False, "reason": "activity_read_incomplete"}
            if requirement == "routine_established":
                state = activity.get("routine_state")
                return {**out, "met": state == "established",
                        "reason": None if state == "established" else f"routine_{state}"}
            events = activity.get("person_events_30d")
            if type(events) is not int or events < 0:
                return {**out, "met": False, "reason": "invalid_person_event_count"}
            return {**out, "met": events == 0, "reason": None if events == 0 else "person_recently_active",
                    "person_events_30d": events}
        if requirement == "current_delegation":
            if actor.kind != "agent":
                return {**out, "met": True, "reason": "not_agent_actor"}
            if not actor.entity_id or not actor.principal_entity_id:
                return {**out, "met": False, "reason": "agent_or_principal_unknown"}
            if providers.active_delegations is None:
                return {**out, "met": False, "reason": "delegations_unavailable"}
            rows = await providers.active_delegations(actor.entity_id, tenant_id)
            # The delegation names its resource in the subject's own namespace
            # (``agent:agent-2`` is not ``entity:agent-2``).
            resource = f"{subject_kind or 'entity'}:{subject_id}"
            for row in rows:
                if (row.get("tenant_id", tenant_id) != tenant_id
                        or row.get("grantee_entity_id") != actor.entity_id):
                    continue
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
    subject_kind: str = "entity",
) -> dict[str, Any]:
    """Each prerequisite of ``action``, checked now; ``met`` only if all are.

    ``subject_kind`` is the 360 subject's kind (``entity``, ``agent``, ...),
    the namespace a delegation's resources name it in.
    """
    preset = preset_for(action)
    actor = actor or ActionActor()
    providers = providers or default_providers()
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if preset is None:
        return {"preset": False, "met": True, "requirements": [], "evaluatedAt": now.isoformat()}
    checks = [
        await _check(req, tenant_id=tenant_id, subject_id=subject_id, action=action,
                     actor=actor, providers=providers, now=now, subject_kind=subject_kind)
        for req in preset["requirements"]
    ]
    return {
        "preset": True,
        "met": all(c["met"] for c in checks),
        "unmet": [c["requirement"] for c in checks if not c["met"]],
        "requirements": checks,
        "evaluatedAt": now.isoformat(),
    }


async def consent_across_identifiers(consent_repo: Any, tenant_id: str, subject_id: str, purpose: str,
                                    *, resolve_user_ids: Any, evaluate_receipt: Any = None) -> dict:
    """Consent for a subject recorded under its own id or its SDK user ids.

    Consent is often recorded under the SDK user id rather than the canonical
    profile id, so both are read: every SDK id that verifiably resolves to the
    subject, and the subject id itself. Each identifier is decided by the
    authoritative consent evaluator (``evaluate_consent_with_receipt``), which
    enforces revocation, expiry and recorded GPC/DNT signals; a legacy record
    that refuses the purpose also counts as a refusal. It is granted only when
    the authority allows ``purpose`` under at least one identifier and nothing
    refuses it under any. An identity read that fails or is cut short fails
    closed: consent is never assumed.
    """
    from governance.consent.authority import CONSENT_RECEIPT_MISSING
    from shared.privacy.consent_enforcement import check_consent

    if evaluate_receipt is None:
        from governance.consent.authority import evaluate_consent_with_receipt as evaluate_receipt

    try:
        ids = await resolve_user_ids(tenant_id, subject_id)
    except Exception as exc:  # noqa: BLE001 - fail closed
        return {"granted": False, "reason": f"identity_{type(exc).__name__}"}
    if not getattr(ids, "available", True):
        return {"granted": False, "reason": getattr(ids, "reason", None) or "identity_unavailable"}
    if getattr(ids, "truncated", False):
        return {"granted": False, "reason": "identity_read_incomplete"}
    identifiers = [subject_id] + [u for u in (getattr(ids, "user_ids", ()) or ()) if u and u != subject_id]
    granted = refused = False
    refusal: Optional[str] = None
    for identifier in identifiers:
        try:
            decision = await evaluate_receipt(tenant_id, identifier, None, purpose)
            if decision.allowed:
                granted = True
            elif decision.reason_code != CONSENT_RECEIPT_MISSING:
                refused, refusal = True, refusal or decision.reason_code
            record = await consent_repo.get_consent(tenant_id, identifier)
            if record and not await check_consent(consent_repo, tenant_id, identifier, purpose):
                refused, refusal = True, refusal or "legacy_consent_refused"
        except Exception as exc:  # noqa: BLE001
            return {"granted": False, "reason": f"consent_{type(exc).__name__}"}
    if refused:
        return {"granted": False, "reason": "consent_refused_under_an_identifier", "authority_reason": refusal}
    return {"granted": granted, "reason": None if granted else "consent_not_granted"}


def default_providers() -> RequirementProviders:
    """The production lookups: shared timezone, consent store, delegation store."""

    async def _timezone(tenant_id: str, subject_id: str) -> dict:
        from identity.profile.subject_timezone import resolve_subject_timezone

        from repositories.repos import EntityRepository

        resolution = await resolve_subject_timezone(tenant_id, subject_id)
        if resolution.get("state") != "known":
            return resolution
        rows, truncated = await EntityRepository().find_many_for_tenant_entity_ids(tenant_id, [subject_id])
        if truncated or len(rows) != 1 or rows[0].get("entity_type") != "human" or (
            rows[0].get("tenant_id"), rows[0].get("entity_id")
        ) != (tenant_id, subject_id):
            return {"state": "preference_unavailable"}
        return {**resolution, "quiet_hours": (rows[0].get("metadata") or {}).get("quiet_hours")}

    async def _consent(tenant_id: str, subject_id: str, purpose: str) -> dict:
        from identity.identity.profile_identity import resolved_sdk_user_ids
        from repositories.repos import ConsentRepository

        return await consent_across_identifiers(
            ConsentRepository(), tenant_id, subject_id, purpose, resolve_user_ids=resolved_sdk_user_ids)

    async def _delegations(grantee: str, tenant_id: str) -> list[dict]:
        from repositories.repos import DelegationRepository

        return await DelegationRepository().active_for(grantee, tenant_id)

    async def _activity(tenant_id: str, subject_id: str) -> dict:
        from datetime import timedelta

        from dependencies.providers import get_cache
        from identity.profile.session_activity import (
            ROUTINE_BASELINE_DAYS,
            person_events_since,
            read_entity_sessions,
            routine_profile,
        )
        from repositories.repos import AnalyticsRepository

        now = datetime.now(timezone.utc)
        read = await read_entity_sessions(AnalyticsRepository(get_cache()), tenant_id, subject_id,
                                          since=now - timedelta(days=ROUTINE_BASELINE_DAYS))
        if not read.available:
            return {"available": False, "reason": read.reason}
        cutoff = now - timedelta(days=30)
        person_events = person_events_since(read.rows, cutoff)
        return {"available": True, "complete": not read.truncated, "person_events_30d": person_events,
                "routine_state": routine_profile(read.rows, now=now)["state"]}

    return RequirementProviders(timezone=_timezone, consent=_consent, active_delegations=_delegations,
                                activity=_activity)


__all__ = [
    "ACTION_PRESETS",
    "consent_across_identifiers",
    "ActionActor",
    "RequirementProviders",
    "default_providers",
    "evaluate_action_requirements",
    "preset_for",
]
