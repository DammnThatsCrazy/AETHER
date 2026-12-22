"""Paid conversions link to the session episodes their own source events built."""

from __future__ import annotations

import pytest

from graph.operational_intelligence.models import EntityRef
from journeys.measurement.episodes import conversion_linker
from journeys.measurement.episodes.reference_linker import EpisodeSourceEventIndex
from shared.backend_interpretation.primitives import OutcomeTruthRecord

TENANT = "tenant-a"


def _buyer_outcome() -> OutcomeTruthRecord:
    return OutcomeTruthRecord(
        outcome_id="conversion:c-1",
        tenant_id=TENANT,
        definition_ref="purchase_conversion",
        subject=EntityRef(kind="user", id="entity-1"),
        state="reversible",
        observed_at="2026-11-01T10:00:00Z",
        source_event_ids=["evt-order"],
    )


class Engine:
    def __init__(self) -> None:
        self.outcomes: list[tuple] = []
        self.credits: list[tuple] = []

    async def link_outcome(self, tenant_id, episode_id, outcome_id):
        self.outcomes.append((tenant_id, episode_id, outcome_id))

    async def link_attribution_credit(self, tenant_id, episode_id, outcome_id, conversion_id, run_id, credit_id):
        self.credits.append((episode_id, outcome_id, conversion_id, run_id, credit_id))


@pytest.fixture
def persisted(monkeypatch):
    written: list = []

    async def persist(record, **_):
        written.append(record)
        return record

    from journeys.measurement.outcome import truth_recorder

    monkeypatch.setattr(truth_recorder, "persist_outcome_truth", persist)

    async def no_run(self, tenant_id, conversion_id):
        return None

    from journeys.measurement.repositories import attribution_run_repo

    monkeypatch.setattr(attribution_run_repo.AttributionRunRepository, "get_active_run", no_run)
    return written


async def test_conversion_scopes_to_the_episode_that_recorded_its_event(persisted) -> None:
    await EpisodeSourceEventIndex().record(TENANT, "evt-order", "ep-1")
    engine = Engine()

    links = await conversion_linker.link_conversion_episodes(
        TENANT, _buyer_outcome(), "c-1", ["evt-order", "evt-unindexed"], engine=engine,
    )

    assert links == [{"episode_id": "ep-1", "outcome_id": "conversion:c-1:episode:ep-1"}]
    assert engine.outcomes == [(TENANT, "ep-1", "conversion:c-1:episode:ep-1")]
    (record,) = persisted
    assert (record.subject.kind, record.subject.id) == ("episode", "ep-1")
    assert record.source_event_ids == ["evt-order"] and record.claim_type == "observed"


async def test_no_indexed_event_links_nothing(persisted) -> None:
    engine = Engine()
    assert await conversion_linker.link_conversion_episodes(
        TENANT, _buyer_outcome(), "c-2", ["evt-elsewhere"], engine=engine,
    ) == []
    assert persisted == [] and engine.outcomes == []


async def test_active_run_credits_link_to_each_episode_outcome(persisted, monkeypatch) -> None:
    await conversion_linker.EpisodeConversionOutcomeIndex().record(
        TENANT, "c-3", [{"episode_id": "ep-3", "outcome_id": "conversion:c-3:episode:ep-3"}],
    )
    from journeys.measurement.repositories import attribution_run_repo

    async def credits(self, tenant_id, run_id, limit=101):
        return [
            {"credit_id": "cr-1", "conversion_id": "c-3"},
            {"credit_id": "cr-other", "conversion_id": "c-other"},
        ]

    monkeypatch.setattr(attribution_run_repo.AttributionRunRepository, "list_credits_for_run", credits)
    engine = Engine()
    run = {"attribution_run_id": "run-1", "status": "complete", "is_active": True}

    assert await conversion_linker.link_conversion_attribution(TENANT, "c-3", run=run, engine=engine) == 1
    assert engine.credits == [("ep-3", "conversion:c-3:episode:ep-3", "c-3", "run-1", "cr-1")]


async def test_incomplete_run_links_no_credit(persisted) -> None:
    await conversion_linker.EpisodeConversionOutcomeIndex().record(
        TENANT, "c-4", [{"episode_id": "ep-4", "outcome_id": "conversion:c-4:episode:ep-4"}],
    )
    engine = Engine()
    run = {"attribution_run_id": "run-2", "status": "running", "is_active": True}
    assert await conversion_linker.link_conversion_attribution(TENANT, "c-4", run=run, engine=engine) == 0
    assert engine.credits == []
