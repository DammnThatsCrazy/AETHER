"""Exercise a restatement between report queries on a migrated test PostgreSQL."""

import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from journeys.campaign.exploration import CampaignPopulationExplorer
from journeys.measurement.repositories import report_snapshot
from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository
from journeys.measurement.repositories.spend_repo import SpendRepository
from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a migrated test PostgreSQL")
async def test_restatement_during_overview(monkeypatch):
    import asyncpg

    schema = f"report_{uuid4().hex}"
    tables = ("canonical_conversions", "attribution_runs", "attribution_credits",
              "spend_records", "silver_campaign_touchpoint_facts")
    async with asyncpg.create_pool(os.environ["TEST_PG_DSN"], min_size=2, max_size=2,
                                   server_settings={"search_path": schema}) as pool:
        monkeypatch.setattr(report_snapshot, "get_pool", AsyncMock(return_value=pool))
        async with pool.acquire() as writer:
            await writer.execute(f"CREATE SCHEMA {schema}")
            try:
                for table in tables:
                    await writer.execute(f"CREATE TABLE {table} AS SELECT * FROM public.{table} WITH NO DATA")
                await _check_versions(writer)
            finally:
                await writer.execute(f"DROP SCHEMA {schema} CASCADE")


async def _check_versions(writer):
    conversion, first, second = uuid4(), uuid4(), uuid4()
    await writer.execute("""
        INSERT INTO canonical_conversions (tenant_id, conversion_id, normalized_currency, occurred_at)
        VALUES ('t', $1, 'USD', '2026-11-01T00:00Z')
    """, conversion)
    await writer.execute("""
        INSERT INTO spend_records (tenant_id, campaign_id, billing_currency, normalized_currency,
                                   media_spend, period_start, period_end)
        VALUES ('t','c','USD','USD',90,'2026-10-31T00:00Z','2026-11-01T00:00Z')
    """)

    async def publish(run_id, amount, person):
        async with writer.transaction():
            await writer.execute("UPDATE attribution_runs SET is_active = FALSE")
            await writer.execute("""
                INSERT INTO attribution_runs (tenant_id, attribution_run_id, conversion_id, model_type, is_active)
                VALUES ('t', $1, $2, 'linear', TRUE)
            """, run_id, conversion)
            await writer.execute("""
                INSERT INTO attribution_credits (tenant_id, attribution_run_id, conversion_id, campaign_id,
                    credit_weight, attributed_conversion_count, attributed_gross_revenue, attributed_net_revenue)
                VALUES ('t', $1, $2, 'c', 1, 1, $3, $3)
            """, run_id, conversion, amount * 3)
            await writer.execute("""
                INSERT INTO silver_campaign_touchpoint_facts
                    (tenant_id, campaign_id, profile_id, occurred_at, privacy_class, touchpoint_type)
                VALUES ('t','c',$1,'2026-11-01T00:00Z','public','click')
            """, person)
            await writer.execute("DELETE FROM spend_records WHERE period_start = '2026-11-01T00:00Z'")
            await writer.execute("""
                INSERT INTO spend_records (tenant_id, campaign_id, billing_currency, normalized_currency,
                                           media_spend, period_start, period_end)
                VALUES ('t','c','USD','USD',$1,'2026-11-01T00:00Z','2026-11-02T00:00Z')
            """, amount)

    await publish(first, 10, "p1")

    class RestatingSpend(SpendRepository):
        pending = True

        async def list_by_campaign(self, *args, **kwargs):
            rows = await super().list_by_campaign(*args, **kwargs)
            if self.pending:
                self.pending = False
                await publish(second, 20, "p2")
            return rows

    explorer = CampaignPopulationExplorer(TouchpointRepository(), None, AttributionRunRepository(),
                                           None, RestatingSpend())

    async def read():
        return await explorer.get_overview("t", "c", attribution_model="linear",
                                           time_range={"start": "2026-11-01", "end": "2026-11-01"})

    for run, spend, subjects in [(first, 10, 1), (second, 20, 2)]:
        report = await read()
        assert report["data_quality"]["read_consistency"] == "repeatable_read"
        assert report["measurement_context"]["attribution_run_ids"] == (str(run),)
        assert report["credit_count"] == report["conversion_count"] == 1
        assert report["observed_count"] == report["touchpoint_count"] == subjects
        assert report["spend_usd"] == spend
        assert report["net_attributed_revenue"] == 3 * spend
        assert report["roas"] == 3

    # A recoverable statement error must not poison the next report query.
    await writer.execute("ALTER TABLE spend_records RENAME TO missing_spend")
    degraded = await read()
    assert degraded["spend_state"] == "unavailable" and degraded["roas"] is None
    assert degraded["observed_count"] == 2 and degraded["net_attributed_revenue"] == 60
    await writer.execute("ALTER TABLE attribution_credits RENAME TO missing_credits")
    failed = await read()
    assert failed["credit_state"] == "unavailable" and failed["conversion_count"] is None


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a migrated test PostgreSQL")
async def test_conversion_restatement_replaces_provider_references_with_provenance(monkeypatch):
    import asyncpg

    from journeys.campaign.attribution_proof import conversion_reference
    from journeys.measurement.repositories import conversion_repo

    async with asyncpg.create_pool(os.environ["TEST_PG_DSN"], min_size=1, max_size=1) as pool:
        monkeypatch.setattr(conversion_repo, "get_pool", AsyncMock(return_value=pool))
        async with pool.acquire() as conn:
            await conn.execute("CREATE TEMP TABLE canonical_conversions (LIKE public.canonical_conversions INCLUDING ALL)")
        repo = conversion_repo.ConversionRepository()
        common = dict(tenant_id="tenant", deduplication_key="one-order", conversion_type="purchase",
                      occurred_at="2026-11-01T03:00:00Z")
        original = dict(common, conversion_source="stripe", payment_id="pi_1Abcdefghij",
                        order_id="old-order", authority_rank=20)
        winner = dict(common, conversion_source="commerce_order_payment_ledger", order_id="new-order",
                      external_conversion_id="gid://shopify/Order/5550001", authority_rank=90,
                      provenance={"order_provider": "shopify", "payment_provider": "other"})
        await repo.upsert(original)
        await repo.upsert(winner)
        await repo.upsert(original)
        stored = await repo.get_by_dedup_key("tenant", "one-order")
        assert stored["order_id"] == "new-order" and stored["payment_id"] is None
        assert str(stored["conversion_id"]) == str(original["conversion_id"])
        assert conversion_reference(stored) == ("order_id", "shopify", "order", "5550001")


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a test PostgreSQL")
async def test_ordered_measurement_restatement_has_one_winner(monkeypatch):
    """Competing writers cannot fork the same publication or replay an older revision."""
    import asyncio

    import asyncpg

    from repositories import measurement_results_repo
    from shared.common.common import BadRequestError
    from shared.measurement.compute import build_result
    from shared.measurement.context import MeasurementContext

    schema = f"revisions_{uuid4().hex}"
    scope = MeasurementContext(tenant_id="t", campaign_id="campaign", window_start="2026-01-01",
                               window_end="2026-01-02")

    def publication(at, value):
        result = build_result(scope, metric_name="conversion_rate", numerator=value, denominator=100,
                              lineage={"source_revision_at": at})
        return result.model_dump(mode="json")

    async with asyncpg.create_pool(os.environ["TEST_PG_DSN"], min_size=2, max_size=2,
                                   server_settings={"search_path": schema}) as pool:
        monkeypatch.setattr(measurement_results_repo, "get_pool", AsyncMock(return_value=pool))
        repo = measurement_results_repo.MeasurementResultsRepository()
        await pool.execute(f"CREATE SCHEMA {schema}")
        try:
            start = await repo.insert_result(publication("2026-01-01T00:00:00Z", 10))
            prior = await repo.supersede("t", start["id"], publication("2026-01-01T01:00:00Z", 20),
                                         reason="late events")
            for replay in ["2026-01-01T00:30:00Z", "2026-01-01T03:00:00+02:00"]:
                with pytest.raises(BadRequestError, match="advance"):
                    await repo.supersede("t", prior["id"], publication(replay, 99), reason="stale revision")
            for changes in [dict(lineage={}), dict(unit="count"), dict(context_hash="other")]:
                with pytest.raises(BadRequestError):
                    await repo.supersede("t", prior["id"], {**publication("2026-01-01T02:00:00Z", 30), **changes},
                                         reason="invalid revision")
            attempts = await asyncio.gather(*(
                repo.supersede("t", prior["id"], publication("2026-01-01T02:00:00Z", value), reason="repair")
                for value in (30, 40)
            ), return_exceptions=True)
            assert sum(isinstance(row, BadRequestError) for row in attempts) == 1
            winner, = (row for row in attempts if isinstance(row, dict))
            active = await repo.get_active("t", "conversion_rate", start["metric_version"], scope.context_hash())
            assert active["id"] == winner["id"]
            chain = await repo.restatement_chain("t", active["id"])
            assert [row["id"] for row in chain] == [start["id"], prior["id"], winner["id"]]
            assert len(await repo.list_restatements("t")) == 2
        finally:
            await pool.execute(f"DROP SCHEMA {schema} CASCADE")
