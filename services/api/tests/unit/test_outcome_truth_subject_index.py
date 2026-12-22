"""Outcome truth is read per subject through a bounded index, never a tenant scan."""

from __future__ import annotations

import pytest

import shared.backend_interpretation.stores as truth_stores
from graph.operational_intelligence.models import EntityRef
from journeys.measurement.outcome import provider as outcome_provider
from shared.backend_interpretation.primitives import OutcomeTruthRecord
from shared.backend_interpretation.stores import OutcomeTruthStore, OutcomeTruthStoreReader
from shared.intelligence_projections import ProjectionSubject
from shared.store import InMemoryStore


@pytest.fixture
def store(monkeypatch) -> OutcomeTruthStore:
    backings: dict[str, InMemoryStore] = {}
    monkeypatch.setattr(
        truth_stores, "_kv", lambda name: backings.setdefault(name, InMemoryStore(f"t-{name}"))
    )
    return OutcomeTruthStore()


def _record(outcome_id: str, subject_id: str, *, tenant: str = "tenant-a") -> OutcomeTruthRecord:
    return OutcomeTruthRecord(
        outcome_id=outcome_id,
        tenant_id=tenant,
        definition_ref="purchase_conversion",
        subject=EntityRef(kind="user", id=subject_id),
        state="final",
        observed_at="2026-11-01T10:00:00Z",
        updated_at="2026-11-01T10:00:01Z",
    )


async def test_subject_read_uses_the_index_and_never_scans_the_tenant(store, monkeypatch) -> None:
    await store.upsert(_record("o-1", "person-1"))
    await store.upsert(_record("o-2", "person-2"))
    await store.upsert(_record("o-3", "person-1", tenant="tenant-b"))

    async def no_scan(*_a, **_k):
        raise AssertionError("subject reads must not scan the tenant")

    monkeypatch.setattr(store, "list_by_tenant", no_scan)
    monkeypatch.setattr(store, "_find_docs", no_scan)
    records, truncated = await store.list_for_subject_id("tenant-a", "person-1")
    assert [r.outcome_id for r in records] == ["o-1"] and truncated is False


async def test_index_follows_subject_moves_and_deletes(store) -> None:
    await store.upsert(_record("o-1", "person-1"))
    await store.upsert(_record("o-1", "person-2"))  # the outcome moved subject
    assert (await store.list_for_subject_id("tenant-a", "person-1"))[0] == []
    assert [r.outcome_id for r in (await store.list_for_subject_id("tenant-a", "person-2"))[0]] == ["o-1"]
    assert await store.delete("tenant-a", "o-1") is True
    assert (await store.list_for_subject_id("tenant-a", "person-2"))[0] == []


async def test_subject_read_over_the_bound_reports_truncation(store) -> None:
    for i in range(3):
        await store.upsert(_record(f"o-{i}", "person-1"))
    records, truncated = await store.list_for_subject_id("tenant-a", "person-1", limit=2)
    assert len(records) == 2 and truncated is True


async def test_truncated_reader_degrades_outcome360_sections(store, monkeypatch) -> None:
    monkeypatch.setattr(truth_stores, "OUTCOME_TRUTH_SUBJECT_READ_LIMIT", 1)
    for i in range(2):
        await store.upsert(_record(f"o-{i}", "person-1"))

    reader = OutcomeTruthStoreReader(store=store)

    async def bounded(tenant_id, subject_id, *, limit=1):
        return await OutcomeTruthStore.list_for_subject_id(store, tenant_id, subject_id, limit=1)

    monkeypatch.setattr(store, "list_for_subject_id", bounded)
    outcomes, truncated = await reader.list_outcomes_bounded(
        "tenant-a", ProjectionSubject(kind="entity", id="person-1")
    )
    assert len(outcomes) == 1 and truncated is True

    provider = outcome_provider.Outcome360Provider(outcome_store=reader)
    from shared.intelligence_projections import ProjectionContext, ProjectionRequest

    result = await provider.project(
        ProjectionRequest(
            projectionId="outcome360",
            tenantId="tenant-a",
            subject=ProjectionSubject(kind="entity", id="person-1"),
        ),
        ProjectionContext(
            projectionId="outcome360", tenantId="tenant-a", registryState="in_flight",
            dependencyState=[], warnings=[],
        ),
    )
    summary = next(s for s in result.sections if s.id == "summary")
    assert summary.state == "degraded"
    assert "outcome_truth_subject_read_truncated" in (summary.warnings or [])


async def test_records_written_before_the_index_are_backfilled_on_first_read(store, monkeypatch) -> None:
    await store.upsert(_record("o-1", "person-1"))
    await store.upsert(_record("o-2", "person-1"))
    # Simulate rows persisted before the subject index existed.
    await store._subject_index.delete(store._subject_key("tenant-a", "person-1"))

    records, _ = await store.list_for_subject_id("tenant-a", "person-1")
    assert [r.outcome_id for r in records] == ["o-1", "o-2"]

    async def no_scan(*_a, **_k):
        raise AssertionError("after backfill the index serves the read")

    # A subject with no outcomes is indexed as empty, so it is not rescanned.
    assert (await store.list_for_subject_id("tenant-a", "nobody"))[0] == []
    assert await store._subject_index.get(store._subject_key("tenant-a", "nobody")) is not None

    monkeypatch.setattr(store, "list_by_tenant", no_scan)
    records, _ = await store.list_for_subject_id("tenant-a", "person-1")
    assert [r.outcome_id for r in records] == ["o-1", "o-2"]
    assert (await store.list_for_subject_id("tenant-a", "nobody"))[0] == []
