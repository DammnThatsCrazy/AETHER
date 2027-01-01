"""Unit tests — JourneyCompiler durable journey building and rebuilds."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest

pytest.importorskip("fastapi", reason="Backend deps not installed (pip install -e '.[backend]')")

from datetime import datetime, timezone
from uuid import uuid4


def _ts(offset_seconds: int = 0) -> str:
    from datetime import timedelta
    t = datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)
    return t.isoformat()


def _make_touchpoint(offset: int = 0, channel: str = "paid_search") -> dict:
    return {
        "touchpoint_id": str(uuid4()),
        "tenant_id": "tenant-a",
        "profile_id": "profile-001",
        "channel": channel,
        "touchpoint_type": "click",
        "occurred_at": _ts(offset),
        "idempotency_key": str(uuid4()),
    }


async def _seed_activity(tenant_id: str) -> str:
    """Record one page view for a new profile and return the profile's ID."""
    from journeys.measurement.contracts import ActivityFamily, ActivityStatus, CanonicalActivity
    from journeys.measurement.repositories.activity_repo import ActivityRepository

    profile_id = f"profile-{uuid4()}"
    now = datetime.now(timezone.utc)
    await ActivityRepository().upsert(CanonicalActivity(
        tenant_id=tenant_id, profile_id=profile_id, activity_family=ActivityFamily.web2,
        activity_type="page_view", activity_status=ActivityStatus.observed, occurred_at=now,
        server_received_at=now, source_event_id=str(uuid4()), idempotency_key=str(uuid4()),
        privacy_class="behavioral",
    ).model_dump())
    return profile_id


class TestJourneyCompilerLocal:
    """JourneyCompiler tests against local in-memory store."""

    @pytest.mark.asyncio
    async def test_compile_is_tenant_scoped(self):
        """Compiling one profile ID for two tenants reads only that tenant's activity."""
        from journeys.measurement.engine.journey_compiler import JourneyCompiler

        profile_id = await _seed_activity("tenant-a")
        compiler = JourneyCompiler()
        mine = await compiler.compile_for_profile("tenant-a", profile_id)
        other = await compiler.compile_for_profile("tenant-b", profile_id)
        assert (mine["tenant_id"], mine["step_count"]) == ("tenant-a", 1)
        assert (other["tenant_id"], other["step_count"]) == ("tenant-b", 0)

    @pytest.mark.asyncio
    async def test_an_identity_change_rebuilds_that_profile(self):
        from journeys.measurement.engine.journey_compiler import JourneyCompiler

        profile_id = await _seed_activity("tenant-a")
        (version,) = await JourneyCompiler().rebuild_affected_by_identity_change("tenant-a", profile_id)
        assert (version["profile_id"], version["step_count"]) == (profile_id, 1)

    @pytest.mark.asyncio
    async def test_a_touchpoint_rebuilds_the_profile_that_owns_it(self):
        from journeys.measurement.engine.journey_compiler import JourneyCompiler
        from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository

        profile_id = await _seed_activity("tenant-a")
        touchpoint = {**_make_touchpoint(), "profile_id": profile_id}
        await TouchpointRepository().upsert(touchpoint)
        compiler = JourneyCompiler()
        (version,) = await compiler.rebuild_affected_by_touchpoint("tenant-a", touchpoint["touchpoint_id"])
        assert (version["profile_id"], version["step_count"]) == (profile_id, 1)
        # Another tenant cannot rebuild from it, and an unknown one rebuilds nothing.
        assert await compiler.rebuild_affected_by_touchpoint("tenant-b", touchpoint["touchpoint_id"]) == []
        assert await compiler.rebuild_affected_by_touchpoint("tenant-a", str(uuid4())) == []


def test_source_noise_is_counted_but_not_emitted_as_eligible_steps():
    from journeys.measurement.engine.journey_compiler import _partition_source_noise

    activities = [
        {"activity_id": "human", "attribution_eligible": True, "journey_role": "entry"},
        {"activity_id": "crawler", "attribution_eligible": False, "journey_role": "excluded"},
        {"activity_id": "preview", "attribution_eligible": "false"},
    ]
    eligible, excluded_count = _partition_source_noise(activities)

    assert [activity["activity_id"] for activity in eligible] == ["human"]
    assert excluded_count == 2


def test_journey_touchpoint_ids_are_precise_ordered_and_unique():
    from journeys.measurement.engine.journey_compiler import _touchpoint_ids

    touchpoint_id = str(uuid4())
    activities = [
        {"silver_table": "silver_campaign_touchpoint_facts", "silver_fact_id": touchpoint_id},
        {"silver_table": "silver_campaign_touchpoint_facts", "silver_fact_id": touchpoint_id},
        {"silver_table": "silver_conversion_facts", "silver_fact_id": str(uuid4())},
    ]

    assert _touchpoint_ids(activities) == [touchpoint_id]


def test_journey_steps_snapshot_source_classification_dimensions():
    from journeys.measurement.engine.journey_compiler import _build_steps

    activity_id = str(uuid4())
    classification_id = str(uuid4())
    link_id = str(uuid4())
    steps = _build_steps(
        activities=[{
            "activity_id": activity_id,
            "occurred_at": _ts(),
            "activity_family": "campaign",
            "activity_type": "click",
            "source_class": "ai_referral",
            "referral_mediation_type": "ai_mediated_human_referral",
            "ai_provider": "openai",
            "ai_product": "chatgpt",
            "actor_type": "human",
            "journey_role": "entry",
            "evidence_confidence": 0.92,
            "verification_level": "domain_verified",
            "source_classifier_version": "2.0",
            "source_classification_id": classification_id,
            "verified_referral_link_id": link_id,
            "attribution_eligible": True,
        }],
        transitions=[None],
        tenant_id="tenant-a",
        journey_id=str(uuid4()),
        journey_version_id=str(uuid4()),
        profile_id="profile-001",
    )

    step = steps[0]
    assert step["ai_provider"] == "openai"
    assert step["ai_product"] == "chatgpt"
    assert step["actor_type"] == "human"
    assert step["source_classification_id"] == classification_id
    assert step["verified_referral_link_id"] == link_id
    assert step["attribution_eligible"] is True
    assert step["schema_version"] == 2
