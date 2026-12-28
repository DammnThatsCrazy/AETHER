"""Reconcile independently shaped views against one tenant's source evidence."""
from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from identity.profile.aggregator import Profile360Aggregator
from journeys.campaign.exploration import CampaignPopulationExplorer
from journeys.measurement.engine.journey_compiler import _sort_deterministically
from journeys.measurement.repositories import (
    attribution_run_repo as runs,
    conversion_repo as conversions,
    journey_step_repo as steps,
    spend_repo as spend,
    touchpoint_repo as touches,
)
from journeys.measurement.repositories.journey_repo import JourneyRepository

from . import test_episode360_journey_subject as episode
from . import test_memory360_provider as memory
from . import test_workflow360_provider as workflow

pytestmark = pytest.mark.asyncio


@pytest.fixture
def local(monkeypatch):
    for module in (conversions, steps, spend, touches):
        monkeypatch.setattr(module, "_local_store", {})
    for module in (conversions, steps, spend, touches, runs):
        monkeypatch.setattr(module, "get_pool", AsyncMock(return_value=None))
    monkeypatch.setattr(runs, "_local_runs", {})
    monkeypatch.setattr(runs, "_local_credits", [])


async def test_episode_order_matches_profile_after_late_arrival(local, monkeypatch):
    rows = _sort_deterministically([
        episode._step(step_id="later", occurred_at="2026-10-16T09:00:00Z"),
        episode._step(step_id="early", occurred_at="2026-10-16T10:00:00+02:00"),
    ])
    for index, row in enumerate(rows):
        row.update(step_position=index, source_classifier_version="3.0")
    journey = episode._journey(step_count=2, compiler_version="2.0")
    monkeypatch.setattr(JourneyRepository, "find_current_for_profile", AsyncMock(return_value=[journey]))
    await steps.JourneyStepRepository().bulk_create(list(reversed(rows)))
    profile = await Profile360Aggregator().unified_journey("profile-1", episode.TENANT)
    projected = await episode.Episode360Provider(
        journey_source=episode.FakeJourneySource(journey=journey, steps=rows),
        touchpoint_source=episode.FakeJourneyTouchpointSource({}),
    ).project(episode._request(), episode._context())
    timeline = episode._section(projected, "timeline").content["stageObservations"]["stageObservations"]
    assert [s["stepId"] for s in timeline] == [s["step_id"] for s in profile["steps"]] == ["early", "later"]


async def test_journey_replay_and_paged_profile_agree(local, monkeypatch):
    repo = steps.JourneyStepRepository()
    rows = [episode._step(step_id=str(i), position=i, evidence_summary={"touchpoint_id": f"t{i}"},
                          attribution_eligible=i % 2 == 0) for i in range(103)]
    rows[1].pop("attribution_eligible")
    for batch in (rows, list(reversed(rows))):
        await repo.bulk_create(batch)
    monkeypatch.setattr(JourneyRepository, "find_current_for_profile",
                        AsyncMock(return_value=[episode._journey(step_count=len(rows))]))
    profile = Profile360Aggregator()
    first = await profile.unified_journey("profile-1", episode.TENANT, steps_limit=100)
    last = await profile.unified_journey("profile-1", episode.TENANT, cursor=first["pagination"]["next_cursor"])
    combined = first["steps"] + last["steps"]
    assert [r["step_id"] for r in combined] == [str(i) for i in range(103)]
    assert combined[1]["attribution_eligible"] is None
    assert [s["touchpoint_id"] for s in combined if s["attribution_eligible"]] == [f"t{i}" for i in range(0, 103, 2)]
    assert not last["pagination"]["has_more"]


async def test_campaign_window_model_and_restatement(local):
    explorer = CampaignPopulationExplorer(touches.TouchpointRepository(), conversions.ConversionRepository(),
                                           runs.AttributionRunRepository(), None, spend.SpendRepository())
    start = "2026-12-01T00:00:00Z"
    end = "2026-12-02T00:00:00Z"
    for key, at, model, tenant in [
        ("old", start, "linear", "t"), ("current", start, "linear", "t"),
        ("other", start, "last_touch", "t"), ("late", end, "linear", "t"),
        ("foreign", start, "linear", "other"),
    ]:
        runs._local_runs[key] = dict(tenant_id=tenant, model_type=model, is_active=key != "old")
        runs._local_credits.append(dict(tenant_id=tenant, campaign_id="c", conversion_id=key, attribution_run_id=key,
                                        attributed_net_revenue=8, attributed_gross_revenue=10, attributed_conversion_count=1))
        conversions._local_store[key] = dict(tenant_id=tenant, conversion_id=key, occurred_at=at, normalized_currency="USD", profile_id=key)
        touches._local_store[key] = dict(tenant_id=tenant, campaign_id="c", profile_id=key, occurred_at=at)
        spend._local_store[key] = dict(tenant_id=tenant, campaign_id="c", period_start=at, period_end=at,
                                       billing_currency="USD", normalized_currency="USD", media_spend=2)
    window = {"start": "2026-12-01", "end": "2026-12-01"}
    report = await explorer.get_overview("t", "c", time_range=window, attribution_model="linear")
    assert report["measurement_context"]["attribution_run_ids"] == ("current",)
    assert report["touchpoint_count"] == report["observed_count"] == 3
    assert report["spend_usd"] == 6
    population = await explorer.get_population("t", "c", population="converted", time_range=window,
                                               attribution_model="linear", attribution_run_id="current")
    assert [row["entity_id"] for row in population["items"]] == ["current"]
    summary = await conversions.ConversionRepository().campaign_population_summary(
        "t", "c", model_type="linear", start_date=datetime.fromisoformat(start), end_date=datetime.fromisoformat(end))
    assert report["converted_count"] == summary["converted_count"] == 1
    assert report["net_attributed_revenue"] == summary["attributed_net_revenue"] == 8
    mismatch = await explorer.get_overview("t", "c", time_range=window, attribution_model="linear",
                                           attribution_run_id="other")
    assert mismatch["converted_count"] is None and mismatch["credit_state"] == "no_matching_run"


async def test_unpriced_fx_never_appears_as_zero_in_profile_or_campaign(local, monkeypatch):
    from uuid import uuid4

    cid = str(uuid4())
    runs._local_runs["r"] = dict(tenant_id=episode.TENANT, conversion_id=cid, is_active=True, model_type="last_touch")
    runs._local_credits.append(dict(tenant_id=episode.TENANT, campaign_id="c", attribution_run_id="r",
                                    conversion_id=cid, touchpoint_id="tp", attributed_net_revenue=None,
                                    attributed_gross_revenue=None, attributed_conversion_count=Decimal("1")))
    monkeypatch.setattr(JourneyRepository, "find_current_for_profile",
                        AsyncMock(return_value=[episode._journey(step_count=1, conversion_ids=[cid])]))
    await steps.JourneyStepRepository().bulk_create([episode._step(position=0, evidence_summary={"touchpoint_id": "tp"})])
    profile = await Profile360Aggregator().unified_journey("profile-1", episode.TENANT)
    report = await CampaignPopulationExplorer(touches.TouchpointRepository(), conversions.ConversionRepository(),
                                              runs.AttributionRunRepository(), None, spend.SpendRepository()).get_overview(
                                                  episode.TENANT, "c")
    assert report["unconverted_credit_count"] == 1 and "unpriced_revenue" in profile["degraded_dimensions"]
    assert profile["steps"][0]["attributed_net_revenue"] is report["net_attributed_revenue"] is report["roas"] is None


async def test_workflow_retry_keeps_failure_and_success_separate():
    rows = (workflow._row("first", action_id="action", status="failed"),
            workflow._row("retry", action_id="action", observed_at="2026-10-18T10:01:00Z"))
    source = workflow.FakeWorkflowSource(workflow.WorkflowRunInvocationRead(rows=rows, available=True, complete=True))
    result = await workflow.Workflow360Provider(source=source).project(workflow._request(), workflow._context())
    sections = workflow._sections(result)
    assert [r["invocationId"] for r in sections["runs"].content["aiInvocationRecords"]] == ["first", "retry"]
    failures = sections["failures"].content
    assert [r["invocationId"] for r in failures["observedAiInvocationFailures"]] == ["first"]
    assert failures["workflowFailureAuthorityState"] == "unknown"


async def test_expired_memory_excluded_from_projection_and_policy():
    evaluator = AsyncMock(return_value=(True, None))
    result = await memory.Memory360Provider(reader=memory._complete_memory_reader(status="expired"),
                                            consent_evaluator=evaluator).project(memory._request(), memory._context())
    sections = memory._sections(result)
    assert "mem-record-0001" not in str(sections["memories"].content)
    assert "mem-record-0001" not in str(sections["policy_state"].content)
    assert "Prefers low-noise" not in str(result)
    evaluator.assert_not_awaited()
