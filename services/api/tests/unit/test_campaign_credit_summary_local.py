"""Local campaign credit summaries carry the run fields the SQL path joins."""

from __future__ import annotations

import pytest

from journeys.measurement.repositories import attribution_run_repo
from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository


@pytest.mark.asyncio
async def test_local_campaign_credits_carry_run_completion_and_model(monkeypatch) -> None:
    monkeypatch.setattr(attribution_run_repo, "_local_runs", {
        "run-1": {"attribution_run_id": "run-1", "tenant_id": "t1", "is_active": True,
                  "model_type": "markov", "model_version": "v2",
                  "completed_at": "2026-11-20T10:00:00+00:00"},
        "run-old": {"attribution_run_id": "run-old", "tenant_id": "t1", "is_active": False,
                    "model_type": "last_touch", "completed_at": "2026-11-01T00:00:00+00:00"},
    })
    monkeypatch.setattr(attribution_run_repo, "_local_credits", [
        {"credit_id": "c1", "tenant_id": "t1", "campaign_id": "camp", "attribution_run_id": "run-1",
         "attributed_conversion_count": "1", "attributed_gross_revenue": "40.00",
         "attributed_net_revenue": "40.00"},
        {"credit_id": "c0", "tenant_id": "t1", "campaign_id": "camp", "attribution_run_id": "run-old",
         "attributed_conversion_count": "1"},
    ])
    repo = AttributionRunRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_pool", no_pool)
    summary = await repo.campaign_credit_summary("t1", "camp")

    assert [c["credit_id"] for c in summary["credits"]] == ["c1"]
    credit = summary["credits"][0]
    assert credit["run_completed_at"] == "2026-11-20T10:00:00+00:00"
    assert credit["model_type"] == "markov"
    assert credit["model_version"] == "v2"
    # The stored credit row itself is not mutated.
    assert "run_completed_at" not in attribution_run_repo._local_credits[0]


@pytest.mark.asyncio
async def test_sql_campaign_credits_carry_the_conversion_time() -> None:
    """The attribution reader orders and windows by conversion time; without it
    in the row it would fetch every conversion one by one."""
    from contextlib import asynccontextmanager

    seen: list[str] = []

    class _Conn:
        async def fetch(self, sql, *params):
            seen.append(sql)
            return []

    class _Pool:
        @asynccontextmanager
        async def acquire(self):
            yield _Conn()

    repo = AttributionRunRepository()

    async def pool():
        return _Pool()

    repo._pool = pool  # type: ignore[method-assign]
    await repo.campaign_credit_summary("t1", "camp")
    assert "cc.occurred_at AS conversion_occurred_at" in seen[0]
