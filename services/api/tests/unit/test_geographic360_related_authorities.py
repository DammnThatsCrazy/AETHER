"""Location360 cross-authority joins must use exact persisted references."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from graph.geographic360.related_authorities import (
    RepositoryGeographicRelatedAuthorityReader,
)
from graph.geographic360.provider import (
    Geographic360Provider,
    GeographicPosture,
    GeographicView,
    LocationRow,
)
from shared.intelligence_projections.contracts import ProjectionRequest, ProjectionSubject
from shared.intelligence_projections.registry import ProviderRegistry

TENANT = "tenant_location_related"
ENTITY = "entity-location-related"
EVENT = "location-observation-exact-1"


def _scope(**overrides):
    values = {
        "tenant_id": TENANT,
        "subject_kind": "entity",
        "subject_id": ENTITY,
        "source_observation_id": EVENT,
        "as_of": None,
    }
    values.update(overrides)
    return values


@pytest.mark.asyncio
async def test_campaign_slot_joins_only_exact_tenant_source_event(monkeypatch):
    from journeys.measurement.repositories import touchpoint_repo

    class FakeTouchpoints:
        async def list_by_source_event(self, tenant_id, source_event_id, *, limit):
            assert (tenant_id, source_event_id) == (TENANT, EVENT)
            assert limit == 101
            return [
                {
                    "tenant_id": TENANT,
                    "source_event_id": EVENT,
                    "campaign_id": "campaign-exact",
                    "touchpoint_id": "touchpoint-exact",
                    "occurred_at": "2026-10-24T10:00:00+00:00",
                    "channel": "email",
                    "privacy_class": "behavioral",
                }
            ]

    monkeypatch.setattr(touchpoint_repo, "TouchpointRepository", FakeTouchpoints)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    campaign = slots["campaigns"]
    assert campaign["state"] == "available"  # exact, complete join; limits disclosed on reasonCode
    assert campaign["content"]["locationSpecific"] is True
    assert campaign["content"]["joinBasis"].endswith(
        "touchpoint.source_event_id_equals_location.source_observation_id"
    )
    assert campaign["content"]["records"][0]["campaignId"] == "campaign-exact"
    assert {ref["id"] for ref in campaign["evidenceRefs"]} == {
        "touchpoint-exact",
        EVENT,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra_campaign_id,expected",
    [(None, "available"), ("", "unknown")],
)
async def test_organic_touchpoints_are_skipped_but_malformed_campaigns_stay_invalid(
    monkeypatch, extra_campaign_id, expected
):
    """The touchpoint projector writes campaign_id None for organic touchpoints."""
    from journeys.measurement.repositories import touchpoint_repo

    class FakeTouchpoints:
        async def list_by_source_event(self, tenant_id, source_event_id, *, limit):
            base = {
                "tenant_id": TENANT,
                "source_event_id": EVENT,
                "occurred_at": "2026-10-24T10:00:00+00:00",
                "channel": "web",
                "privacy_class": "behavioral",
            }
            return [
                {**base, "campaign_id": "campaign-exact", "touchpoint_id": "touchpoint-campaign"},
                {**base, "campaign_id": extra_campaign_id, "touchpoint_id": "touchpoint-other"},
            ]

    monkeypatch.setattr(touchpoint_repo, "TouchpointRepository", FakeTouchpoints)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    campaign = slots["campaigns"]
    assert campaign["state"] == expected
    if expected == "available":
        assert [r["touchpointId"] for r in campaign["content"]["records"]] == ["touchpoint-campaign"]
    else:
        assert campaign["reasonCode"] == "campaign_touchpoint_record_invalid"


@pytest.mark.asyncio
async def test_an_organic_only_observation_has_no_campaign_touchpoint(monkeypatch):
    from journeys.measurement.repositories import touchpoint_repo

    class FakeTouchpoints:
        async def list_by_source_event(self, tenant_id, source_event_id, *, limit):
            return [{
                "tenant_id": TENANT, "source_event_id": EVENT, "campaign_id": None,
                "touchpoint_id": "touchpoint-organic", "occurred_at": "2026-10-24T10:00:00+00:00",
                "privacy_class": "behavioral",
            }]

    monkeypatch.setattr(touchpoint_repo, "TouchpointRepository", FakeTouchpoints)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())
    assert slots["campaigns"]["reasonCode"] == "no_campaign_touchpoint_for_exact_location_observation"


@pytest.mark.asyncio
async def test_campaign_slot_rejects_a_foreign_tenant_result(monkeypatch):
    from journeys.measurement.repositories import touchpoint_repo

    class ForeignTouchpoints:
        async def list_by_source_event(self, tenant_id, source_event_id, *, limit):
            return [
                {
                    "tenant_id": "tenant-foreign",
                    "source_event_id": EVENT,
                    "campaign_id": "campaign-foreign",
                    "touchpoint_id": "touchpoint-foreign",
                }
            ]

    monkeypatch.setattr(touchpoint_repo, "TouchpointRepository", ForeignTouchpoints)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    assert slots["campaigns"]["state"] == "unknown"
    assert slots["campaigns"]["reasonCode"] == "campaign_touchpoint_scope_mismatch"


@pytest.mark.asyncio
async def test_journey_slot_requires_explicit_event_membership(monkeypatch):
    from journeys.measurement.repositories import journey_repo

    class FakeJourneys:
        async def find_current_for_profile(self, tenant_id, profile_id, *, identity_type, limit):
            assert (tenant_id, profile_id, identity_type) == (TENANT, ENTITY, "profile")
            assert limit == 101
            return [
                {
                    "tenant_id": TENANT,
                    "profile_id": ENTITY,
                    "journey_id": "journey-1",
                    "journey_version_id": "journey-version-1",
                    "is_current": True,
                    "event_ids": [EVENT],
                    "journey_type": "profile",
                    "journey_state": "open",
                    "computed_at": "2026-10-24T10:00:00+00:00",
                },
                {
                    "tenant_id": TENANT,
                    "profile_id": ENTITY,
                    "journey_id": "journey-2",
                    "journey_version_id": "journey-version-2",
                    "is_current": True,
                    "event_ids": ["different-event"],
                    "computed_at": "2026-10-24T10:00:00+00:00",
                },
            ]

    monkeypatch.setattr(journey_repo, "JourneyRepository", FakeJourneys)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    journey = slots["journeys"]
    assert journey["state"] == "available"  # exact, complete join; limits disclosed on reasonCode
    assert [item["journeyId"] for item in journey["content"]["records"]] == ["journey-1"]
    assert journey["content"]["records"][0]["matchedEventId"] == EVENT


def _journey_row(profile_id, journey_id, event_ids):
    return {
        "tenant_id": TENANT,
        "profile_id": profile_id,
        "journey_id": journey_id,
        "journey_version_id": f"{journey_id}-v1",
        "is_current": True,
        "event_ids": event_ids,
        "computed_at": "2026-10-24T10:00:00+00:00",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("alias_read", "state", "reason"),
    [
        ({"user_ids": ("sdk-user-1",)}, "available", None),
        ({"user_ids": ("sdk-user-1",), "truncated": True}, "degraded",
         "journey_profile_alias_read_partial"),
        ({"available": False, "reason": "source_identities_Outage"}, "unknown",
         "journey_profile_alias_read_partial"),
    ],
)
async def test_journey_slot_reads_the_entitys_resolved_sdk_user_journeys(
    monkeypatch, alias_read, state, reason
):
    """Journeys compile per SDK user id; the entity reads them through live aliases."""
    from identity.identity import profile_identity
    from journeys.measurement.repositories import journey_repo

    async def resolved(tenant_id, entity_id):
        assert (tenant_id, entity_id) == (TENANT, ENTITY)
        return profile_identity.SdkUserIdsRead(**alias_read)

    reads = []

    class FakeJourneys:
        async def find_current_for_profile(self, tenant_id, profile_id, *, identity_type, limit):
            reads.append(profile_id)
            if profile_id == "sdk-user-1":
                return [_journey_row("sdk-user-1", "journey-sdk", [EVENT])]
            return []

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", resolved)
    monkeypatch.setattr(journey_repo, "JourneyRepository", FakeJourneys)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    journey = slots["journeys"]
    assert journey["state"] == state
    assert reads == [ENTITY, *alias_read.get("user_ids", ())]
    if reason:
        assert journey["reasonCode"] == reason
    if state != "unknown":
        assert [item["journeyId"] for item in journey["content"]["records"]] == ["journey-sdk"]


@pytest.mark.asyncio
async def test_journey_slot_rejects_rows_outside_the_scope_it_read(monkeypatch):
    from identity.identity import profile_identity
    from journeys.measurement.repositories import journey_repo

    async def resolved(tenant_id, entity_id):
        return profile_identity.SdkUserIdsRead(user_ids=("sdk-user-1",))

    class FakeJourneys:
        async def find_current_for_profile(self, tenant_id, profile_id, *, identity_type, limit):
            # A row for another person under the alias read must not join.
            return [_journey_row("someone-else", "journey-x", [EVENT])] if profile_id == "sdk-user-1" else []

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", resolved)
    monkeypatch.setattr(journey_repo, "JourneyRepository", FakeJourneys)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())
    assert slots["journeys"]["state"] == "unknown"
    assert slots["journeys"]["reasonCode"] == "journey_subject_scope_mismatch"


@pytest.mark.asyncio
async def test_profile_slot_uses_only_exact_entity_identity(monkeypatch):
    from identity.profile import profile360_provider

    class FakeProfileSource:
        async def canonical_entity(self, tenant_id, subject):
            return profile360_provider.CanonicalEntityRead(
                record={"tenant_id": TENANT, "entity_id": ENTITY},
                available=True,
                scope_known=True,
            )

        async def identity_record(self, tenant_id, subject):
            return profile360_provider.ProfileRead(
                record={
                    "tenant_id": TENANT,
                    "user_id": ENTITY,
                    "updated_at": "2026-10-24T10:00:00+00:00",
                    "email": "sensitive@example.invalid",
                },
                available=True,
                scope_known=True,
            )

    monkeypatch.setattr(profile360_provider, "RepositoryProfile360Source", FakeProfileSource)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    profile = slots["profiles"]
    assert profile["state"] == "available"  # exact, complete join; limits disclosed on reasonCode
    assert profile["content"]["locationSpecific"] is False
    assert profile["content"]["entityId"] == ENTITY
    assert "sensitive@example.invalid" not in str(profile)


@pytest.mark.asyncio
async def test_risk_and_value_require_exact_source_event_evidence(monkeypatch):
    from intelligence.risk360 import store as risk_store
    from value.economic import economic360_provider

    class FakeRiskSignals:
        async def list_by_subject(self, tenant_id, subject_kind, subject_id, *, limit):
            assert (tenant_id, subject_kind, subject_id) == (TENANT, "entity", ENTITY)
            return [
                {
                    "tenant_id": TENANT,
                    "subject_kind": "entity",
                    "subject_id": ENTITY,
                    "signal_id": "risk-event-linked",
                    "risk_dimension": "identity",
                    "claim_state": "inferred",
                    "source": "risk.detector",
                    "observed_at": "2026-10-24T10:00:00+00:00",
                    "evidence_refs": [
                        {"id": EVENT, "type": "event", "source": "canonical.events"}
                    ],
                },
                {
                    "tenant_id": TENANT,
                    "subject_kind": "entity",
                    "subject_id": ENTITY,
                    "signal_id": "risk-unlinked",
                    "risk_dimension": "geographic",
                    "claim_state": "inferred",
                    "source": "risk.detector",
                    "evidence_refs": [
                        {"id": "other-event", "type": "event", "source": "canonical.events"}
                    ],
                },
            ]

    class FakeEconomicReader:
        async def records(self, *, tenant_id, subject):
            assert tenant_id == TENANT
            assert subject.kind == "entity" and subject.id == ENTITY
            return [
                {
                    "tenant_id": TENANT,
                    "_source": "economic-source",
                    "_evidence_id": EVENT,
                    "_evidence_type": "event",
                    "_evidence_source": "canonical.events",
                    "amount": "12.50",
                    "currency": "USD",
                    "_metric_name": "observed_value",
                },
                {
                    "tenant_id": TENANT,
                    "_source": "economic-source",
                    "_evidence_id": "other-event",
                    "_evidence_type": "event",
                    "amount": "900.00",
                    "currency": "USD",
                },
            ]

    monkeypatch.setattr(risk_store, "RiskSignalRepository", FakeRiskSignals)
    monkeypatch.setattr(economic360_provider, "RepositoryEconomicSourceReader", FakeEconomicReader)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    risk = slots["risk"]
    assert risk["state"] == "available"  # exact, complete join; limits disclosed on reasonCode
    assert [row["signalId"] for row in risk["content"]["signals"]] == ["risk-event-linked"]
    assert risk["content"]["locationSpecific"] is True
    value = slots["value"]
    assert value["state"] == "available"  # exact, complete join; limits disclosed on reasonCode
    assert [row["evidenceId"] for row in value["content"]["records"]] == [EVENT]
    # This plane is money-free: the value stays with economic360, reached by evidence id.
    assert "amount" not in value["content"]["records"][0]
    assert value["content"]["valuesOwnedBy"] == "economic360"


def _conversion(profile_id, conversion_id, source_event_id, tenant_id=TENANT):
    return {
        "tenant_id": tenant_id,
        "profile_id": profile_id,
        "conversion_id": conversion_id,
        "conversion_type": "purchase",
        "source_event_id": source_event_id,
        "occurred_at": "2026-10-24T11:00:00+00:00",
        "revenue": "30.00",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("alias_read", "rows", "state", "reason"),
    [
        # The purchase's own event recorded the place: value recorded there.
        ({"user_ids": ("sdk-user-1",)},
         [_conversion("sdk-user-1", "conv-here", EVENT), _conversion("sdk-user-1", "conv-elsewhere", "other")],
         "available", None),
        # A purchase from another event is not value recorded at this place.
        ({"user_ids": ("sdk-user-1",)}, [_conversion("sdk-user-1", "conv-elsewhere", "other")],
         "unknown", "no_economic_fact_cites_exact_location_observation"),
        # A partial alias read keeps a found purchase degraded.
        ({"user_ids": ("sdk-user-1",), "truncated": True}, [_conversion("sdk-user-1", "conv-here", EVENT)],
         "degraded", "economic_fact_source_incomplete"),
        # A row outside the profile it was read under is never linked.
        ({"user_ids": ("sdk-user-1",)}, [_conversion("sdk-user-2", "conv-here", EVENT)],
         "unknown", "economic_fact_source_incomplete"),
        ({"user_ids": ("sdk-user-1",)}, [_conversion("sdk-user-1", "conv-here", EVENT, tenant_id="other")],
         "unknown", "economic_fact_source_incomplete"),
    ],
)
async def test_value_joins_a_purchase_whose_own_event_recorded_the_place(
    monkeypatch, alias_read, rows, state, reason
):
    from identity.identity import profile_identity
    from journeys.measurement.repositories import conversion_repo
    from value.economic import economic360_provider

    async def resolved(tenant_id, entity_id):
        assert (tenant_id, entity_id) == (TENANT, ENTITY)
        return profile_identity.SdkUserIdsRead(**alias_read)

    class NoEconomicFacts:
        async def records(self, *, tenant_id, subject):
            return []

    reads = []

    class FakeConversions:
        async def list_by_profile(self, tenant_id, profile_id, *, identity_type, limit):
            assert (tenant_id, identity_type) == (TENANT, "profile")
            reads.append(profile_id)
            return list(rows) if profile_id == "sdk-user-1" else []

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", resolved)
    monkeypatch.setattr(economic360_provider, "RepositoryEconomicSourceReader", NoEconomicFacts)
    monkeypatch.setattr(conversion_repo, "ConversionRepository", FakeConversions)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())

    value = slots["value"]
    assert reads == [ENTITY, "sdk-user-1"]
    assert value["state"] == state, value
    if reason:
        assert value["reasonCode"] == reason
    if state != "unknown":
        records = value["content"]["records"]
        assert [row["conversionId"] for row in records] == ["conv-here"]
        assert "revenue" not in records[0]
        refs = {(ref["id"], ref["type"]) for ref in value["evidenceRefs"]}
        assert ("conv-here", "transaction") in refs and (EVENT, "event") in refs


@pytest.mark.asyncio
async def test_value_stays_unknown_when_the_purchase_read_fails(monkeypatch):
    from journeys.measurement.repositories import conversion_repo
    from value.economic import economic360_provider

    class NoEconomicFacts:
        async def records(self, *, tenant_id, subject):
            return []

    class BrokenConversions:
        async def list_by_profile(self, *args, **kwargs):
            raise RuntimeError("store down")

    monkeypatch.setattr(economic360_provider, "RepositoryEconomicSourceReader", NoEconomicFacts)
    monkeypatch.setattr(conversion_repo, "ConversionRepository", BrokenConversions)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())
    assert slots["value"]["state"] == "unknown"
    assert slots["value"]["reasonCode"] == "economic_fact_source_incomplete"


@pytest.mark.asyncio
async def test_location_risk_assessment_requires_exact_subject_and_event_evidence(monkeypatch):
    from intelligence.risk360 import store as risk_store

    calls = []

    class FakeRiskSignals:
        async def list_by_subject(self, tenant_id, subject_kind, subject_id, *, limit):
            return []

    class FakeRiskAssessments:
        async def list_by_subject(self, tenant_id, subject_kind, subject_id, *, limit):
            calls.append((tenant_id, subject_kind, subject_id, limit))
            return [
                {
                    "assessment_id": "location-assessment-1",
                    "tenant_id": TENANT,
                    "subject_kind": "entity",
                    "subject_id": ENTITY,
                    "dimensions": ["geographic"],
                    "vector": {"components": []},
                    "claim_state": "derived",
                    "assessed_at": "2026-10-24T10:10:00Z",
                    "evidence_refs": [
                        {
                            "id": EVENT,
                            "type": "event",
                            "source": "canonical.events",
                            "observedAt": "2026-10-24T10:00:00Z",
                        }
                    ],
                },
                {
                    "assessment_id": "unlinked-assessment",
                    "tenant_id": TENANT,
                    "subject_kind": "entity",
                    "subject_id": ENTITY,
                    "vector": {"components": []},
                    "assessed_at": "2026-10-24T10:11:00Z",
                    "evidence_refs": [
                        {"id": "other-event", "type": "event", "source": "canonical.events"}
                    ],
                },
            ]

    monkeypatch.setattr(risk_store, "RiskSignalRepository", FakeRiskSignals)
    monkeypatch.setattr(risk_store, "RiskAssessmentRepository", FakeRiskAssessments)
    risk = await RepositoryGeographicRelatedAuthorityReader()._risk(
        TENANT, "entity", ENTITY, EVENT
    )

    assert calls == [(TENANT, "entity", ENTITY, 101)]
    assert risk["state"] == "available"  # exact, complete join; limits disclosed on reasonCode
    assert risk["content"]["signals"] == []
    assert [item["assessmentId"] for item in risk["content"]["assessments"]] == [
        "location-assessment-1"
    ]
    assert risk["content"]["assessments"][0]["claimState"] == "derived"
    assert risk["content"]["producerCoverageState"] == "unknown"
    assert "unlinked-assessment" not in str(risk)


@pytest.mark.asyncio
async def test_location_risk_assessment_rejects_foreign_scope(monkeypatch):
    from intelligence.risk360 import store as risk_store

    class FakeRiskSignals:
        async def list_by_subject(self, tenant_id, subject_kind, subject_id, *, limit):
            return []

    class FakeRiskAssessments:
        async def list_by_subject(self, tenant_id, subject_kind, subject_id, *, limit):
            return [{
                "assessment_id": "foreign-assessment",
                "tenant_id": "other-tenant",
                "subject_kind": "entity",
                "subject_id": ENTITY,
                "vector": {"components": []},
            }]

    monkeypatch.setattr(risk_store, "RiskSignalRepository", FakeRiskSignals)
    monkeypatch.setattr(risk_store, "RiskAssessmentRepository", FakeRiskAssessments)
    risk = await RepositoryGeographicRelatedAuthorityReader()._risk(
        TENANT, "entity", ENTITY, EVENT
    )

    assert risk["state"] == "unknown"
    assert risk["content"]["dimensionStates"]["riskAssessments"] == "unknown"
    assert "foreign-assessment" not in str(risk)


@pytest.mark.asyncio
async def test_a_failed_risk_part_keeps_the_location_join_degraded(monkeypatch):
    from intelligence.risk360 import store as risk_store

    class FakeRiskSignals:
        async def list_by_subject(self, tenant_id, subject_kind, subject_id, *, limit):
            return [{
                "tenant_id": TENANT, "subject_kind": "entity", "subject_id": ENTITY,
                "signal_id": "risk-linked", "risk_dimension": "geographic",
                "claim_state": "inferred", "source": "risk.detector",
                "observed_at": "2026-10-24T10:00:00+00:00",
                "evidence_refs": [{"id": EVENT, "type": "event", "source": "canonical.events"}],
            }]

    class BrokenRiskAssessments:
        async def list_by_subject(self, *_args, **_kwargs):
            raise RuntimeError("assessment store down")

    monkeypatch.setattr(risk_store, "RiskSignalRepository", FakeRiskSignals)
    monkeypatch.setattr(risk_store, "RiskAssessmentRepository", BrokenRiskAssessments)
    risk = await RepositoryGeographicRelatedAuthorityReader()._risk(TENANT, "entity", ENTITY, EVENT)

    # Matching signals with a failed assessment read is an incomplete join.
    assert risk["state"] == "degraded"
    assert risk["reasonCode"] == "risk_assessment_authority_unavailable"
    assert [row["signalId"] for row in risk["content"]["signals"]] == ["risk-linked"]
    assert risk["content"]["dimensionStates"]["riskAssessments"] == "unknown"


@pytest.mark.asyncio
async def test_historical_related_reads_remain_unknown_without_bitemporal_sources():
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(
        **_scope(as_of=datetime(2026, 10, 1, tzinfo=timezone.utc))
    )

    assert all(slots[slot]["state"] == "unknown" for slot in slots)
    assert slots["campaigns"]["reasonCode"] == "campaign_touchpoints_not_bitemporal"
    assert slots["risk"]["reasonCode"] == "risk_signals_not_bitemporal"


@pytest.mark.asyncio
async def test_provider_places_related_slots_in_required_slot_contract():
    fact = LocationRow(
        location_id="location-contract-1",
        role="primary_residence",
        precision_class="city",
        country_code="US",
        city="Boston",
        precision_state="full",
        observed_at="2026-10-24T10:00:00+00:00",
        source_observation_id=EVENT,
    )
    view = GeographicView(
        kind="entity",
        id=ENTITY,
        posture=GeographicPosture("entity", ENTITY, (fact,)),
        missing_reason=None,
    )

    class FakeLocationReader:
        async def view(self, *, tenant_id, subject_kind, subject_id):
            assert tenant_id == TENANT
            return view

    class FakeRelatedReader:
        async def related_slots(self, **kwargs):
            assert kwargs["tenant_id"] == TENANT
            assert kwargs["source_observation_id"] == EVENT
            return {
                slot_id: {
                    "state": "degraded",
                    "reasonCode": f"{slot_id}_test_source_freshness_unknown",
                    "content": {"exactJoin": True},
                    "evidenceRefs": [],
                    "freshness": {"state": "unknown"},
                    "policy": {"state": "not_evaluated_by_projection_provider"},
                    "canonicalAuthorities": [f"{slot_id}_authority"],
                }
                for slot_id in ("campaigns", "journeys", "profiles", "risk", "value")
            }

    request = ProjectionRequest(
        projectionId="geographic360",
        tenantId=TENANT,
        subject=ProjectionSubject(kind="entity", id=ENTITY),
        temporalMode="window",
    )
    context = await ProviderRegistry().build_context("geographic360", request)
    result = await Geographic360Provider(
        reader=FakeLocationReader(),
        related_authority_reader=FakeRelatedReader(),
    ).project(request, context)

    sections = {section.id: section for section in result.sections}
    state = sections["state"]
    related = ("campaigns", "journeys", "profiles", "risk", "value")
    # Each related slot renders in its own section citing only its authority;
    # the shared state section (bound by every location slot) cites none of them.
    assert all(sections[slot_id].content["content"] == {"exactJoin": True} for slot_id in related)
    for slot_id in related:
        assert f"{slot_id}_authority" in sections[slot_id].canonicalAuthorityRefs
        others = {f"{other}_authority" for other in related if other != slot_id}
        assert not others & set(sections[slot_id].canonicalAuthorityRefs)
    assert not set(state.content["requiredSlots"]) & set(related)
    assert not {f"{slot_id}_authority" for slot_id in related} & set(state.canonicalAuthorityRefs)


@pytest.mark.asyncio
async def test_a_truncated_campaign_read_stays_degraded(monkeypatch):
    """Only an exact, complete join reads available: more touchpoints than the
    read cap means the population is partial, so the slot stays degraded."""
    from journeys.measurement.repositories import touchpoint_repo

    class ManyTouchpoints:
        async def list_by_source_event(self, tenant_id, source_event_id, *, limit):
            return [
                {
                    "tenant_id": TENANT, "source_event_id": EVENT,
                    "campaign_id": f"campaign-{index}", "touchpoint_id": f"touchpoint-{index}",
                    "occurred_at": "2026-10-24T10:00:00+00:00", "channel": "email",
                    "privacy_class": "behavioral",
                }
                for index in range(limit)
            ]

    monkeypatch.setattr(touchpoint_repo, "TouchpointRepository", ManyTouchpoints)
    slots = await RepositoryGeographicRelatedAuthorityReader().related_slots(**_scope())
    assert slots["campaigns"]["state"] == "degraded"
    assert slots["campaigns"]["reasonCode"] == "campaign_touchpoint_read_truncated"
