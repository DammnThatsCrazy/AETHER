"""Two people seen on one device from independent surfaces share risk context."""

from __future__ import annotations

import pytest

from intelligence.risk360 import shared_device_context as sdc


def _row(event_id: str, user_id: str, surface: str | None, device: str = "dev-1",
         kind: str = "login_succeeded") -> dict:
    return {"tenant_id": "t-1", "device_id": device, "source_event_id": event_id, "event_kind": kind,
            "user_id": user_id, "surface": surface, "occurred_at": "2026-12-09T10:00:00Z"}


class _Signals:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    async def upsert_scoped(self, tenant_id, natural_id, data):
        self.rows[natural_id] = data
        return data


@pytest.fixture
def wired(monkeypatch):
    state = {"rows": [], "owners": {"u-a": "person-a", "u-b": "person-b"}, "projected": [],
             "signals": _Signals()}

    async def query_silver(self, table, filters, limit=50):
        assert table == "silver_identity_evidence_facts"
        return [r for r in state["rows"] if all(r.get(k) == v for k, v in filters.items())]

    async def owner(tenant_id, user_id, **kwargs):
        return state["owners"].get(user_id)

    async def project(assertion, **kwargs):
        state["projected"].append(assertion)
        return "projected"

    monkeypatch.setattr("repositories.repos.AnalyticsRepository.query_silver", query_silver)
    monkeypatch.setattr("identity.identity.profile_identity.canonical_entity_for_sdk_user", owner)
    monkeypatch.setattr("shared.relationship_spine.promotion.project_assertion", project)
    monkeypatch.setattr("intelligence.risk360.store.RiskSignalRepository", lambda: state["signals"])
    return state


@pytest.mark.asyncio
async def test_two_people_on_one_device_from_two_surfaces_share_risk_context(wired) -> None:
    wired["rows"] = [_row("ev-1", "u-a", "web"), _row("ev-2", "u-b", "ios")]
    counts = await sdc.infer_shared_device_context("t-1", "dev-1")
    assert counts["promoted"] == 1 and counts["signals"] == 2
    [assertion] = wired["projected"]
    assert (assertion.predicate, assertion.source_entity_id, assertion.target_entity_id) == (
        "SHARES_RISK_CONTEXT_WITH", "person-a", "person-b")
    assert sorted(assertion.evidence_refs) == ["ev-1", "ev-2"]
    subjects = {row["subject_id"]: row for row in wired["signals"].rows.values()}
    assert set(subjects) == {"person-a", "person-b"}
    for row in subjects.values():
        # Each signal cites exactly the edge's own sightings, as event evidence.
        assert {ref["id"] for ref in row["evidence_refs"]} == {"ev-1", "ev-2"}
        assert {ref["type"] for ref in row["evidence_refs"]} == {"event"}
        assert row["risk_dimension"] == "identity"
        assert row["claim_state"] == "inferred"


@pytest.mark.asyncio
async def test_one_surface_is_not_independent_and_promotes_nothing(wired) -> None:
    wired["rows"] = [_row("ev-1", "u-a", "web"), _row("ev-2", "u-b", "web")]
    counts = await sdc.infer_shared_device_context("t-1", "dev-1")
    assert counts == {"pairs": 1, "promoted": 0, "below_floor": 1, "signals": 0}
    assert wired["projected"] == [] and wired["signals"].rows == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("rows", [
    [_row("ev-1", "u-a", "web"), _row("ev-2", "u-a", "ios")],          # one person
    [_row("ev-1", "u-a", "web"), _row("ev-2", "u-unbound", "ios")],    # unresolved user
    [_row("ev-1", "u-a", "web"), _row("ev-2", "u-b", None)],           # no surface
    [_row("ev-1", "u-a", "web"), _row("ev-2", "u-b", "ios", kind="login_failed")],
])
async def test_unresolved_single_person_or_unattributed_sightings_are_not_evidence(wired, rows) -> None:
    wired["rows"] = rows
    counts = await sdc.infer_shared_device_context("t-1", "dev-1")
    assert counts["promoted"] == 0 and wired["signals"].rows == {}


@pytest.mark.asyncio
async def test_signal_ids_are_stable_so_reinference_converges(wired) -> None:
    wired["rows"] = [_row("ev-1", "u-a", "web"), _row("ev-2", "u-b", "android")]
    await sdc.infer_shared_device_context("t-1", "dev-1")
    first = set(wired["signals"].rows)
    await sdc.infer_shared_device_context("t-1", "dev-1")
    assert set(wired["signals"].rows) == first and len(first) == 2


@pytest.mark.asyncio
async def test_writer_hook_failure_never_fails_ingestion(monkeypatch) -> None:
    async def boom(tenant_id, device_id):
        raise RuntimeError("down")

    monkeypatch.setattr(sdc, "infer_shared_device_context", boom)
    await sdc.infer_for_rows([_row("ev-1", "u-a", "web"), {"tenant_id": "t-1"}])


@pytest.mark.asyncio
async def test_native_postgres_uuid_and_timestamptz_sightings_are_evidence(wired) -> None:
    import uuid
    from datetime import datetime, timezone

    ev_a, ev_b = uuid.UUID(int=1), uuid.UUID(int=2)
    when = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    wired["rows"] = [
        {**_row("x", "u-a", "web"), "source_event_id": ev_a, "occurred_at": when},
        {**_row("y", "u-b", "ios"), "source_event_id": ev_b, "occurred_at": when},
    ]
    counts = await sdc.infer_shared_device_context("t-1", "dev-1")
    assert counts["promoted"] == 1
    [assertion] = wired["projected"]
    assert sorted(assertion.evidence_refs) == sorted([str(ev_a), str(ev_b)])


@pytest.mark.asyncio
async def test_naive_timestamps_are_not_evidence(wired) -> None:
    from datetime import datetime

    naive = datetime(2026, 12, 9, 10, 0)
    wired["rows"] = [
        {**_row("ev-1", "u-a", "web"), "occurred_at": naive},
        {**_row("ev-2", "u-b", "ios"), "occurred_at": naive},
    ]
    counts = await sdc.infer_shared_device_context("t-1", "dev-1")
    assert counts["pairs"] == 0 and wired["projected"] == []


def test_identity_evidence_surface_column_is_migrated() -> None:
    from pathlib import Path

    migration = Path(__file__).resolve().parents[2] / "alembic" / "versions" / (
        "20261212_silver_identity_evidence_surface.py"
    )
    text = migration.read_text()
    assert "ALTER TABLE silver_identity_evidence_facts ADD COLUMN IF NOT EXISTS surface TEXT" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("persisted, expected_refs", [
    ((["ev-old-1", "ev-old-2"], "2026-11-01T09:00:00+00:00"), {"ev-old-1", "ev-old-2"}),  # edge's own evidence
    (None, None),                                                                      # unreadable: keep prior
    ((["ev-old-1"], None), None),                                                      # edge time missing: keep prior
    ((["ev-old-1"], "2026-11-01T09:00:00"), None),                                     # naive edge time: keep prior
])
async def test_an_existing_edge_keeps_its_signals_on_its_own_evidence(
    wired, monkeypatch, persisted, expected_refs,
) -> None:
    """New sightings past the bounded read never rebind the signals away from the edge's facts."""
    async def existing(assertion, **kwargs):
        return "skipped_existing"

    async def edge_evidence(assertion, **kwargs):
        return persisted

    monkeypatch.setattr("shared.relationship_spine.promotion.project_assertion", existing)
    monkeypatch.setattr("shared.relationship_spine.promotion.persisted_edge_evidence", edge_evidence)
    wired["rows"] = [_row("ev-new-1", "u-a", "web"), _row("ev-new-2", "u-b", "ios")]
    counts = await sdc.infer_shared_device_context("t-1", "dev-1")
    rows = list(wired["signals"].rows.values())
    if expected_refs is None:
        assert rows == [] and counts["signals"] == 0
    else:
        assert len(rows) == 2
        for row in rows:
            assert {ref["id"] for ref in row["evidence_refs"]} == expected_refs
            assert row["observed_at"].startswith("2026-11-01T09:00:00")
