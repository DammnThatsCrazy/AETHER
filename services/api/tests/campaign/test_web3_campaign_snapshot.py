"""Exercise the campaign wallet read against migrated PostgreSQL, inside a rollback."""

import json
import os
from uuid import uuid4

import pytest

from journeys.measurement.repositories.report_snapshot import ReportSnapshot
from journeys.measurement.web3_campaign import campaign_wallets
from journeys.measurement.web3_receipts import evidence_id


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a migrated test PostgreSQL")
async def test_snapshot_joins_only_the_reporting_tenant():
    import asyncpg

    tenant = str(uuid4())
    wallet, tx = "0x" + "a" * 40, "0x" + "b" * 64
    key = evidence_id(tenant, "1", tx)
    conn = await asyncpg.connect(os.environ["TEST_PG_DSN"])
    transaction = conn.transaction()
    await transaction.start()
    try:
        for table in (
            "web3_observations",
            "silver_campaign_touchpoint_facts",
            "canonical_activity",
            "attribution_model_configs",
        ):
            await conn.execute(
                f"CREATE TEMP TABLE {table} AS SELECT * FROM public.{table} WITH NO DATA"
            )
        await conn.execute(
            """
            INSERT INTO silver_campaign_touchpoint_facts
                (tenant_id,session_id,profile_id,touchpoint_type,campaign_id,occurred_at,attribution_eligible)
            VALUES ($1,'s','p','click','c','2026-03-01T00:00Z',TRUE),
                   ('other','s','p','click','another','2026-03-01T00:01Z',TRUE)
        """,
            tenant,
        )
        await conn.execute(
            """
            INSERT INTO canonical_activity
                (tenant_id,session_id,profile_id,activity_type,activity_family,occurred_at,chain_id,tx_hash,wallet_address)
            VALUES ($1,'s','p','transaction','web3','2026-03-01T00:02Z','0x1',$2,$3)
        """,
            tenant,
            tx,
            wallet,
        )
        await conn.execute(
            """
            INSERT INTO web3_observations (id,tenant_id,data) VALUES ($1,$2,$3::jsonb)
        """,
            key,
            tenant,
            json.dumps(
                {
                    "tenant_id": tenant,
                    "observation_id": key,
                    "observation_type": "campaign_erc20_receipt",
                    "observation": {
                        "sender": wallet,
                        "chain": "1",
                        "tx": tx,
                        "usd": "20.01",
                        "goal": True,
                        "status": "finalized",
                        "time": "2026-03-01T00:02Z",
                    },
                }
            ),
        )
        result = await campaign_wallets(
            tenant, "c", None, None, ReportSnapshot(conn), 5, "last_touch", None
        )
        assert result["volume_usd"] == "20.01"
        assert result["active_wallets"] == 1
        await conn.execute("UPDATE web3_observations SET tenant_id='other'")
        result = await campaign_wallets(
            tenant, "c", None, None, ReportSnapshot(conn), 5, "last_touch", None
        )
        assert result["volume_usd"] is None
    finally:
        await transaction.rollback()
        await conn.close()
