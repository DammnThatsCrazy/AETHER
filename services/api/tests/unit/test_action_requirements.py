"""An action's prerequisites beyond usable data, checked at evaluation time."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.intelligence_projections.action_requirements import (
    ActionActor,
    RequirementProviders,
    evaluate_action_requirements,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _grant(**over):
    row = {
        "delegation_id": "del-1", "grantor_entity_id": "person-1", "grantee_entity_id": "agent-1",
        "scope": {"actions": ["schedule_outreach"], "resources": ["entity:*"]},
        "starts_at": (NOW - timedelta(days=1)).isoformat(), "ends_at": None, "revoked_at": None,
    }
    row.update(over)
    return row


def _providers(*, tz="known", consent=True, grants=None, activity=None):
    async def _tz(tenant_id, subject_id):
        return {"state": tz, "zone": "America/New_York" if tz == "known" else None}

    async def _consent(tenant_id, subject_id, purpose):
        return consent

    async def _active(grantee, tenant_id):
        return list(grants or [])

    async def _activity(tenant_id, subject_id):
        return activity or {"available": True, "complete": True, "person_events_30d": 0,
                            "routine_state": "established"}

    return RequirementProviders(timezone=_tz, consent=_consent, active_delegations=_active,
                                activity=_activity)


AGENT = ActionActor(kind="agent", entity_id="agent-1", principal_entity_id="person-1")


async def _eval(action="schedule_outreach", actor=AGENT, **kw):
    return await evaluate_action_requirements(
        tenant_id="t1", subject_id="person-1", action=action, actor=actor,
        providers=_providers(**kw), now=NOW,
    )


@pytest.mark.asyncio
async def test_outreach_needs_timezone_consent_and_a_delegation_in_force_now():
    out = await _eval(grants=[_grant()])
    assert out["met"] is True and out["unmet"] == []
    [delegation] = [r for r in out["requirements"] if r["requirement"] == "current_delegation"]
    assert delegation["delegation_id"] == "del-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("tz", ["unknown", "conflicted"])
async def test_an_unresolved_timezone_blocks_outreach(tz):
    out = await _eval(tz=tz, grants=[_grant()])
    assert out["met"] is False and out["unmet"] == ["subject_timezone_known"]


@pytest.mark.asyncio
async def test_missing_consent_blocks_outreach():
    out = await _eval(consent=False, grants=[_grant()])
    assert out["unmet"] == ["consent:marketing"]


@pytest.mark.asyncio
@pytest.mark.parametrize("grant", [
    _grant(revoked_at=(NOW - timedelta(hours=1)).isoformat()),
    _grant(ends_at=(NOW - timedelta(minutes=1)).isoformat()),
    _grant(starts_at=(NOW + timedelta(hours=1)).isoformat()),
    _grant(grantor_entity_id="someone-else"),
    _grant(scope={"actions": ["adjust_spend"]}),
    _grant(scope={"actions": ["*"], "resources": ["entity:person-2"]}),
])
async def test_a_delegation_not_in_force_for_this_action_and_principal_blocks(grant):
    out = await _eval(grants=[grant])
    assert out["unmet"] == ["current_delegation"]


@pytest.mark.asyncio
async def test_an_agent_without_a_named_principal_cannot_act():
    out = await _eval(actor=ActionActor(kind="agent", entity_id="agent-1"), grants=[_grant()])
    [delegation] = [r for r in out["requirements"] if r["requirement"] == "current_delegation"]
    assert delegation["reason"] == "agent_or_principal_unknown"


@pytest.mark.asyncio
async def test_a_human_operator_needs_no_delegation():
    out = await _eval(actor=ActionActor(kind="human"))
    assert out["met"] is True


@pytest.mark.asyncio
async def test_investigations_and_unknown_actions_have_no_prerequisites():
    assert (await _eval(action="flag_suspicious"))["met"] is True
    unknown = await _eval(action="something_custom")
    assert unknown["preset"] is False and unknown["met"] is True


@pytest.mark.asyncio
async def test_a_failing_lookup_is_unmet_not_assumed():
    async def _boom(*_args):
        raise RuntimeError("store down")

    providers = _providers(grants=[_grant()])
    providers.consent = _boom
    out = await evaluate_action_requirements(
        tenant_id="t1", subject_id="person-1", action="schedule_outreach", actor=AGENT,
        providers=providers, now=NOW,
    )
    assert out["unmet"] == ["consent:marketing"]


@pytest.mark.asyncio
async def test_route_makes_a_consequential_action_ineligible_when_prerequisites_fail(monkeypatch):
    from shared.intelligence_projections import action_eligibility, action_requirements, routes

    async def _frame(body, request):
        return {"slots": [], "surfaceId": "profile360"}

    def _eligible(frame, **kwargs):
        return {"action": kwargs["action"], "eligible": True, "verdict": "use"}

    monkeypatch.setattr(routes, "_compose_governed_frame", _frame)
    monkeypatch.setattr(action_eligibility, "evaluate_action_eligibility", _eligible)
    monkeypatch.setattr(action_requirements, "default_providers", lambda: _providers(consent=False, grants=[_grant()]))
    monkeypatch.setattr(routes, "_tenant_id_for_read", lambda request: "t1")
    body = routes.Experience360EligibilityBody(
        surfaceId="profile360", subject={"kind": "entity", "id": "person-1"}, action="schedule_outreach",
        actor={"kind": "agent", "entityId": "agent-1", "principalEntityId": "person-1"},
    )
    out = await routes.post_experience360_frame_eligibility(body, request=None)
    assert out["eligible"] is False
    assert out["requirements"]["unmet"] == ["consent:marketing"]


@pytest.mark.asyncio
async def test_retention_needs_verified_human_inactivity():
    assert (await _eval(action="retention_intervention", grants=[_grant(scope={"actions": ["*"]})]))["met"] is True
    active = await _eval(action="retention_intervention", grants=[_grant(scope={"actions": ["*"]})],
                         activity={"available": True, "complete": True, "person_events_30d": 4})
    assert active["unmet"] == ["human_inactive"]
    partial = await _eval(action="retention_intervention", grants=[_grant(scope={"actions": ["*"]})],
                          activity={"available": True, "complete": False, "person_events_30d": 0})
    [check] = [r for r in partial["requirements"] if r["requirement"] == "human_inactive"]
    assert check["reason"] == "activity_read_incomplete"


@pytest.mark.asyncio
async def test_drift_needs_an_established_routine():
    out = await _eval(action="evaluate_behavioral_drift",
                      activity={"available": True, "complete": True, "routine_state": "insufficient_history"})
    assert out["unmet"] == ["routine_established"]
