"""An action's prerequisites beyond usable data, checked at evaluation time."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.intelligence_projections.action_requirements import (
    ACTION_PRESETS,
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
    _grant(ends_at="2026-12-20T11:59:00"),  # without a zone it is UTC
    _grant(ends_at="some day"),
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
        return {"slots": [], "surfaceId": "profile360", "state": "ready",
                "policyDisposition": {"state": "allowed"}}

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


class _Ids:
    def __init__(self, user_ids=(), available=True, truncated=False, reason=None):
        self.user_ids, self.available, self.truncated, self.reason = tuple(user_ids), available, truncated, reason


class _Consents:
    def __init__(self, records):
        self.records = records

    async def get_consent(self, tenant_id, user_id):
        return self.records.get(user_id)


def _grant_record(granted=True):
    return {"granted": granted, "purposes": ["marketing"] if granted else []}


def _authority(decisions):
    """A stand-in for evaluate_consent_with_receipt: identifier -> reason (None = allowed)."""
    from governance.consent.authority import CONSENT_RECEIPT_MISSING, ConsentEvaluation

    async def _evaluate(tenant_id, subject_id, anonymous_id, purpose):
        reason = decisions.get(subject_id, CONSENT_RECEIPT_MISSING)
        return ConsentEvaluation(reason is None, reason)

    return _evaluate


@pytest.mark.asyncio
async def test_consent_recorded_under_the_sdk_user_id_counts_for_the_canonical_profile():
    from shared.intelligence_projections.action_requirements import consent_across_identifiers

    async def _resolve(tenant_id, subject_id):
        return _Ids(["sdk-1"])

    repo = _Consents({"sdk-1": _grant_record()})
    granted = _authority({"sdk-1": None})
    assert (await consent_across_identifiers(repo, "t1", "ent-1", "marketing", resolve_user_ids=_resolve,
                                             evaluate_receipt=granted))["granted"] is True
    # A refusal under any identifier wins over a grant under another.
    repo = _Consents({"sdk-1": _grant_record(), "ent-1": _grant_record(False)})
    out = await consent_across_identifiers(repo, "t1", "ent-1", "marketing", resolve_user_ids=_resolve,
                                           evaluate_receipt=granted)
    assert out["granted"] is False and out["reason"] == "consent_refused_under_an_identifier"

    async def _down(tenant_id, subject_id):
        return _Ids(available=False, reason="source_identities_Timeout")

    async def _cut(tenant_id, subject_id):
        return _Ids(["sdk-1"], truncated=True)

    repo = _Consents({"sdk-1": _grant_record()})
    assert (await consent_across_identifiers(repo, "t1", "ent-1", "marketing", resolve_user_ids=_down,
                                             evaluate_receipt=granted)) == {
        "granted": False, "reason": "source_identities_Timeout"}
    assert (await consent_across_identifiers(repo, "t1", "ent-1", "marketing", resolve_user_ids=_cut,
                                             evaluate_receipt=granted))["reason"] == \
        "identity_read_incomplete"


@pytest.mark.asyncio
@pytest.mark.parametrize("frame,slots", [
    ({"state": "suppressed", "policyDisposition": {"state": "denied"}}, {}),
    ({"state": "ready", "policyDisposition": {"state": "unknown"}}, {}),
    ({"state": "ready", "policyDisposition": {"state": "allowed"}}, {"identity": {"use": "do_not_use"}}),
])
async def test_route_reads_no_prerequisite_when_the_frame_read_was_not_allowed(monkeypatch, frame, slots):
    from shared.intelligence_projections import action_eligibility, action_requirements, routes

    async def _frame(body, request):
        return {"slots": [], "surfaceId": "profile360", **frame}

    def _eligible(frame, **kwargs):
        return {"action": kwargs["action"], "eligible": False, "verdict": "do_not_use", "slots": slots}

    def _no_reads():
        raise AssertionError("a prerequisite was read for a frame the caller may not read")

    monkeypatch.setattr(routes, "_compose_governed_frame", _frame)
    monkeypatch.setattr(action_eligibility, "evaluate_action_eligibility", _eligible)
    monkeypatch.setattr(action_requirements, "default_providers", _no_reads)
    monkeypatch.setattr(routes, "_tenant_id_for_read", lambda request: "t1")
    body = routes.Experience360EligibilityBody(
        surfaceId="profile360", subject={"kind": "entity", "id": "person-1"}, action="schedule_outreach",
    )
    out = await routes.post_experience360_frame_eligibility(body, request=None)
    assert out["eligible"] is False
    assert out["requirements"] == {"preset": None, "evaluated": False, "met": False, "unmet": [],
                                   "requirements": [], "reason": "frame_read_not_allowed"}


@pytest.mark.asyncio
async def test_a_delegation_is_matched_in_the_subjects_own_namespace():
    grant = _grant(scope={"actions": ["adjust_spend"], "resources": ["agent:agent-2"]})

    async def _run(kind):
        return await evaluate_action_requirements(
            tenant_id="t1", subject_id="agent-2", action="adjust_spend", actor=AGENT,
            providers=_providers(grants=[grant]), now=NOW, subject_kind=kind)

    assert (await _run("agent"))["met"] is True
    # The same id in another namespace is not what the principal delegated.
    entity = await _run("entity")
    assert entity["unmet"] == ["current_delegation"]


@pytest.mark.asyncio
async def test_a_caller_cannot_relax_a_consequential_preset(monkeypatch):
    """schedule_outreach with consequential=false and denied consent is still ineligible."""
    from shared.intelligence_projections import action_eligibility, action_requirements, routes

    async def _frame(body, request):
        return {"slots": [], "surfaceId": "profile360", "state": "ready",
                "policyDisposition": {"state": "allowed"}}

    seen = {}

    def _eligible(frame, **kwargs):
        seen.update(kwargs)
        return {"action": kwargs["action"], "eligible": not kwargs["consequential"], "verdict": "use"}

    monkeypatch.setattr(routes, "_compose_governed_frame", _frame)
    monkeypatch.setattr(action_eligibility, "evaluate_action_eligibility", _eligible)
    monkeypatch.setattr(action_requirements, "default_providers", lambda: _providers(consent=False, grants=[_grant()]))
    monkeypatch.setattr(routes, "_tenant_id_for_read", lambda request: "t1")
    actor = {"kind": "agent", "entityId": "agent-1", "principalEntityId": "person-1"}
    body = routes.Experience360EligibilityBody(
        surfaceId="profile360", subject={"kind": "entity", "id": "person-1"}, action="schedule_outreach",
        consequential=False, actor=actor,
    )
    out = await routes.post_experience360_frame_eligibility(body, request=None)
    assert seen["consequential"] is True
    assert out["eligible"] is False and out["consequential_source"] == "action_preset"
    assert "consent:marketing" in out["requirements"]["unmet"]
    # A non-consequential preset may still be read as an investigation.
    body = routes.Experience360EligibilityBody(
        surfaceId="profile360", subject={"kind": "entity", "id": "person-1"}, action="flag_suspicious",
        consequential=False, actor=actor,
    )
    out = await routes.post_experience360_frame_eligibility(body, request=None)
    assert seen["consequential"] is False and out["eligible"] is True


@pytest.mark.asyncio
async def test_an_expired_or_revoked_receipt_is_not_consent_even_when_the_legacy_record_grants():
    """The receipt authority decides: a legacy granted record cannot outlive an expired receipt."""
    from shared.intelligence_projections.action_requirements import consent_across_identifiers

    async def _resolve(tenant_id, subject_id):
        return _Ids(["sdk-1"])

    repo = _Consents({"sdk-1": _grant_record()})
    for reason in ("consent_expired", "consent_revoked", "gpc_suppressed"):
        out = await consent_across_identifiers(repo, "t1", "ent-1", "marketing", resolve_user_ids=_resolve,
                                               evaluate_receipt=_authority({"sdk-1": reason}))
        assert out["granted"] is False and out["authority_reason"] == reason
    # A legacy grant with no receipt at all is not consent either.
    out = await consent_across_identifiers(repo, "t1", "ent-1", "marketing", resolve_user_ids=_resolve,
                                           evaluate_receipt=_authority({}))
    assert out == {"granted": False, "reason": "consent_not_granted"}


@pytest.mark.asyncio
async def test_outreach_respects_individual_quiet_hours_at_both_dst_folds():
    async def timezone_for_subject(tenant, subject):
        return {"zone": "America/New_York", "state": "known", "quiet_hours": {"start": "22:00", "end": "07:00"}}

    providers = _providers()
    providers.timezone = timezone_for_subject
    for hour, expected in [(5, False), (6, False), (12, True)]:
        result = await evaluate_action_requirements(
            tenant_id="t1", subject_id="p", action="schedule_outreach", providers=providers,
            now=datetime(2026, 11, 1, hour, tzinfo=timezone.utc))
        assert result["met"] is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("prior_currency,complete,met", [("USD", True, True), ("EUR", True, False), ("USD", False, False)])
@pytest.mark.parametrize("window,prior_start,prior_end", [
    ({"from": "2025-10-01T00:00:00Z", "to": "2025-10-08T00:00:00Z"},
     "2025-09-24T00:00:00+00:00", "2025-10-01T00:00:00+00:00"),
    ({"from": "2025-10-01", "to": "2025-10-07", "timezone": "America/New_York"},
     "2025-09-24T04:00:00+00:00", "2025-10-01T04:00:00+00:00"),
    # The local day when DST ends covers 25 hours. Compare equal elapsed durations.
    ({"from": "2025-11-02", "to": "2025-11-02", "timezone": "America/New_York"},
     "2025-11-01T03:00:00+00:00", "2025-11-02T04:00:00+00:00"),
])
async def test_spend_comparison_needs_complete_same_currency_periods(
    monkeypatch, prior_currency, complete, met, window, prior_start, prior_end,
):
    from shared.intelligence_projections import routes

    def frame(currency, complete):
        money = {"state": "available", "byCurrency": {currency: "20.50"}}
        performance = {
            "state": "available", "spendObservations": {"complete": complete, "totalsByCurrency": {currency: 10}},
            "attributedOutcome": {"state": "available", "conversionCount": 2, "creditCount": 3,
                                  "netRevenue": money, "grossRevenue": money},
        }
        section = {"projectionId": "campaign360", "sectionId": "performance", "state": "available",
                   "content": performance}
        return {"surfaceId": "campaign360", "state": "ready", "policyDisposition": {"state": "allowed"},
                "slots": [{"id": "performance", "state": "available", "content": {"sections": [section]},
                           "freshness": {"state": "fresh"}, "quality": {"state": "adequate"}}]}

    async def prior(body, request):
        assert complete
        assert body.timeRange.from_ == prior_start
        assert body.timeRange.to == prior_end
        assert body.timeRange.timezone == window.get("timezone")
        return frame(prior_currency, True)

    monkeypatch.setattr(routes, "_compose_governed_frame", prior)
    body = routes.Experience360EligibilityBody(
        surfaceId="campaign360", subject={"kind": "campaign", "id": "c"}, action="adjust_spend",
        timeRange=window)
    result = await routes._spend_comparison(body, None, frame("USD", complete))
    assert result["met"] is met


@pytest.mark.asyncio
async def test_untyped_or_incomplete_authorities_cannot_satisfy_presets():
    for grant in (_grant(tenant_id="other"), _grant(grantee_entity_id="other")):
        assert not (await _eval(grants=[grant]))["met"]
    assert not (await _eval(consent="denied", grants=[_grant()]))["met"]
    bad = {"available": True, "complete": True, "person_events_30d": False}
    assert not (await _eval(action="retention_intervention", actor=ActionActor(), activity=bad))["met"]
    bad.update(complete=False, routine_state="established")
    assert not (await _eval(action="evaluate_behavioral_drift", activity=bad))["met"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ACTION_PRESETS)
async def test_preset_cannot_bypass_catalog_with_narrow_read(monkeypatch, action):
    from shared.intelligence_projections import action_requirements, routes

    async def narrow(body, request):
        return {
            "state": "ready", "policyDisposition": {"state": "allowed"},
            "slots": [{"id": body.requestedSlotIds[0], "state": "available", "requirement": "optional",
                       "quality": {"state": "adequate"}, "freshness": {"state": "fresh"}}],
        }

    monkeypatch.setattr(routes, "_compose_governed_frame", narrow)
    monkeypatch.setattr(routes, "_tenant_id_for_read", lambda req: "t1")
    monkeypatch.setattr(action_requirements, "default_providers", _providers)
    for sid, surface in routes.PRODUCT_360_SURFACE_DEFINITIONS.items():
        slots = surface["domainSlots"]
        optional = next((s["id"] for s in slots if s["requirement"] != "required"), slots[-1]["id"])
        for kind in surface["subjectKinds"]:
            body = routes.Experience360EligibilityBody(
                surfaceId=sid, subject={"kind": kind, "id": "subject"}, action=action,
                requestedSlotIds=[optional], actionSlotIds=[], consequential=False)
            decision = await routes.post_experience360_frame_eligibility(body, None)
            assert decision["eligible"] is not ACTION_PRESETS[action]["consequential"], (sid, kind)
