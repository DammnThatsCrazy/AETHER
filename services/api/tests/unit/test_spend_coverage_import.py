"""Spend imports attest campaign-wide coverage only when every record landed."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from journeys.measurement.repositories.spend_coverage_repo import (
    SpendCoverageRepository,
    attestation_id,
    parse_bound,
)
from journeys.measurement.routes import spend as routes
from shared.common.common import BadRequestError


class _Spend:
    def __init__(self, fail_on: set[str] | None = None) -> None:
        self.rows: list[dict] = []
        self.fail_on = fail_on or set()

    async def upsert(self, row: dict) -> dict:
        if row.get("source_record_id") in self.fail_on:
            raise ValueError("ledger write failed")
        self.rows.append(row)
        return row


class _Coverage:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def attest(self, tenant_id, campaign_id, **kwargs) -> dict:
        self.calls.append({"tenant_id": tenant_id, "campaign_id": campaign_id, **kwargs})
        return {
            "id": "spend_cov_x",
            "covered_from": kwargs["covered_from"].isoformat(),
            "covered_through": kwargs["covered_through"].isoformat(),
        }


def _request():
    return SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id="tenant-a")))


def _body(records, coverage):
    return routes.SpendImportRequest(records=records, coverage=coverage)


def _record(source_record_id: str, campaign_id: str = "camp-1") -> dict:
    return {
        "platform": "meta", "campaign_id": campaign_id, "source_record_id": source_record_id,
        "period_start": "2026-11-01T00:00:00Z", "period_end": "2026-11-02T00:00:00Z",
        "media_spend": "40.00",
    }


COVERAGE = [{"campaign_id": "camp-1", "covered_from": "2026-11-01T00:00:00Z",
             "covered_through": "2026-12-01T00:00:00Z"}]


@pytest.mark.asyncio
async def test_a_clean_import_records_the_attested_campaign_coverage(monkeypatch) -> None:
    spend, coverage = _Spend(), _Coverage()
    monkeypatch.setattr(routes, "_spend_repo", spend)
    monkeypatch.setattr(routes, "_spend_coverage", coverage)

    result = await routes.import_spend(_request(), _body([_record("r1"), _record("r2")], COVERAGE))

    data = result["data"]
    assert data["imported"] == 2
    assert data["coverage"]["state"] == "attested"
    assert coverage.calls[0]["tenant_id"] == "tenant-a"
    assert coverage.calls[0]["campaign_id"] == "camp-1"
    assert coverage.calls[0]["spend_record_count"] == 2
    assert coverage.calls[0]["source"] == "spend_import"


@pytest.mark.asyncio
async def test_a_partial_import_cannot_attest_coverage(monkeypatch) -> None:
    spend, coverage = _Spend(fail_on={"r2"}), _Coverage()
    monkeypatch.setattr(routes, "_spend_repo", spend)
    monkeypatch.setattr(routes, "_spend_coverage", coverage)

    result = await routes.import_spend(_request(), _body([_record("r1"), _record("r2")], COVERAGE))

    assert result["data"]["coverage"] == {"state": "rejected_incomplete_import", "attestations": []}
    assert coverage.calls == []


@pytest.mark.asyncio
async def test_coverage_needs_timezone_aware_ordered_bounds(monkeypatch) -> None:
    monkeypatch.setattr(routes, "_spend_repo", _Spend())
    monkeypatch.setattr(routes, "_spend_coverage", _Coverage())
    for bad in (
        {"campaign_id": "camp-1", "covered_from": "2026-11-01T00:00:00",
         "covered_through": "2026-12-01T00:00:00Z"},
        {"campaign_id": "camp-1", "covered_from": "2026-12-01T00:00:00Z",
         "covered_through": "2026-11-01T00:00:00Z"},
    ):
        with pytest.raises(BadRequestError):
            await routes.import_spend(_request(), _body([_record("r1")], [bad]))


@pytest.mark.asyncio
async def test_the_repository_keeps_attestations_per_tenant(monkeypatch) -> None:
    repo = SpendCoverageRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_ensure_pool", no_pool)
    start = parse_bound("2026-11-01T00:00:00Z")
    end = parse_bound("2026-12-01T00:00:00Z")
    row = await repo.attest("tenant-a", "camp-1", covered_from=start, covered_through=end,
                            source="spend_import", spend_record_count=1)
    assert row["id"] == attestation_id("tenant-a", "camp-1", start, end)
    assert row["scope"] == "campaign_all_platforms"
    assert [r["id"] for r in await repo.list_for_campaign("tenant-a", "camp-1", limit=10)] == [row["id"]]
    assert await repo.list_for_campaign("tenant-b", "camp-1", limit=10) == []
    with pytest.raises(ValueError):
        await repo.attest("tenant-a", "camp-1", covered_from=end, covered_through=start,
                          source="spend_import", spend_record_count=1)


@pytest.mark.asyncio
async def test_coverage_reads_page_past_the_first_page(monkeypatch) -> None:
    """Windows attested after the first page of attestations are still read."""
    repo = SpendCoverageRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_ensure_pool", no_pool)
    ids = set()
    for day in range(1, 8):
        start = parse_bound(f"2026-10-{day:02d}T00:00:00Z")
        end = parse_bound(f"2026-10-{day + 1:02d}T00:00:00Z")
        row = await repo.attest("tenant-page", "camp-page", covered_from=start, covered_through=end,
                                source="spend_import", spend_record_count=1)
        ids.add(row["id"])
    rows = await repo.list_for_campaign("tenant-page", "camp-page", limit=3)
    assert {r["id"] for r in rows} == ids
    assert len(await repo.list_for_campaign("tenant-page", "camp-page", limit=3, max_rows=4)) == 4
