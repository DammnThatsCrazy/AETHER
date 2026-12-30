"""Exercise the campaign wallet read against migrated PostgreSQL, inside a rollback."""

import json
import os
from datetime import timedelta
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


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a migrated test PostgreSQL")
@pytest.mark.parametrize("switch", [False, True])
async def test_validated_events_through_persisted_bridge_and_campaign_api(monkeypatch, switch):
    """Isolated copies preserve migrated types and unique indexes on the write path."""
    import asyncpg
    import httpx

    from repositories import repos
    from tests.integration.test_campaign_registry_api import _build_app

    schema = f"web3_report_{uuid4().hex}"
    tables = (
        "identity_verification_evidence",
        "semantic_facts",
        "campaigns",
        "campaign_aliases",
        "campaign_external_refs",
        "silver_campaign_touchpoint_facts",
        "touchpoint_source_classification_revisions",
        "canonical_activity",
        "silver_web3_transaction_facts",
        "web3_observations",
        "interop_messages",
        "interop_message_events",
        "registry_assets",
        "registry_meta",
        "registry_asset_aliases",
        "registry_asset_deployments",
        "registry_asset_capabilities",
        "registry_fiat_currencies",
        "tenant_value_policies",
        "valuation_price_observations",
        "valuation_snapshots",
        "spend_records",
        "attribution_model_configs",
        "canonical_conversions",
        "attribution_runs",
        "attribution_credits",
    )
    async with asyncpg.create_pool(
        os.environ["TEST_PG_DSN"], min_size=1, max_size=4, server_settings={"search_path": schema}
    ) as pool:
        monkeypatch.setattr(repos, "_pool", pool)
        await pool.execute(f"CREATE SCHEMA {schema}")
        try:
            for table in tables:
                await pool.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=_build_app()), base_url="http://test"
            ) as client:
                await _check_campaign_pipeline(client, pool, monkeypatch, switch)
        finally:
            await pool.execute(f"DROP SCHEMA {schema} CASCADE")


async def _check_campaign_pipeline(client, pool, monkeypatch, switch):
    from graph.interop.correlation import CorrelationEngine
    from graph.interop.providers.debridge import DebridgeAdapter
    from graph.onchain.rpc_gateway import RPCGateway
    from ingestion.ingestion.workers import _silver_fact_projector
    from journeys.measurement.refresh_web3 import refresh_window
    from journeys.measurement.web3_receipts import ReceiptWorker
    from shared.events.events import Event, Topic
    from value.valuation.service import ValuationService
    from .test_web3_campaign import START, END, TX, EFFECTIVE, ROUTE, WALLET, RPC
    from ..valuation._persistence_helpers import make_registry, USD, USDC, usdc_observation

    tenant = "test-tenant"
    response = await client.post(
        "/v1/campaigns", json={"name": "Web3 QA", "channel": "email", "start_date": "2026-01-01"}
    )
    assert response.status_code == 200, response.text
    campaign = response.json()["data"]["campaign_id"]
    path = f"/v1/campaigns/{campaign}/overview"

    async def report(start=START.isoformat()):
        response = await client.get(path, params={"time_start": start, "time_end": END.isoformat()})
        assert response.status_code == 200, response.text
        return response.json()["data"]["web3"]

    def wallet(action, network):
        return {"action": action, "address": WALLET, "chainId": network, "vm": "evm"}

    events = [("click", {}), ("wallet", wallet("connect", 8453 if switch else 1))]
    if switch:
        events.append(("wallet", wallet("switch_chain", 1)))
    events.append(("transaction", {"txHash": TX, "chainId": 1, "vm": "evm"}))
    for index, (kind, props) in enumerate(events):
        context = {
            "surface": "web",
            "tenantId": "untrusted",
            "page": {"url": "https://SHOP.example.org/user/123?token=private"},
        }
        if kind == "click":
            context["campaign"] = {"canonicalCampaignId": campaign}
        payload = {
            "event_id": str(uuid4()),
            "tenant_id": tenant,
            "event_type": kind,
            "user_id": "person",
            "anonymous_id": "anon",
            "session_id": "same-session",
            "timestamp": EFFECTIVE
            if kind == "transaction"
            else (START + timedelta(seconds=index)).isoformat(),
            "context": context,
            "properties": props,
        }
        event = Event(topic=Topic.SDK_EVENTS_VALIDATED, tenant_id=tenant, payload=payload)
        assert await _silver_fact_projector(event)
        assert await _silver_fact_projector(event)
    assert (
        await pool.fetchval("SELECT COUNT(*) FROM silver_web3_transaction_facts") == len(events) - 1
    )
    assert (
        await pool.fetchval("SELECT COUNT(*) FROM canonical_activity WHERE activity_family='web3'")
        == len(events) - 1
    )
    assert (await report())["excluded"] == {"awaiting_receipt": 1}
    assert (await client.get(path, headers={"x-test-tenant": "other"})).status_code == 404

    clients = {chain: RPC(chain) for chain in ("1", "8453")}

    async def endpoint(tenant_id, chain_id, **kwargs):
        assert tenant_id == tenant and chain_id in clients
        return "https://fixture.invalid", None

    async def rpc(self, chain_id, method, params, vm_type):
        return await clients[chain_id].execute(chain_id, method, params)

    monkeypatch.setattr(RPCGateway, "resolve_tenant_rpc_endpoint", staticmethod(endpoint))
    monkeypatch.setattr(RPCGateway, "_execute_via_http", rpc)
    await make_registry(USD, USDC)
    await ValuationService().record_price_observation(usdc_observation("1"))
    engine = CorrelationEngine()
    worker = ReceiptWorker(tenant, ROUTE)
    for chain in clients:
        observation = DebridgeAdapter().decode_log(clients[chain].row["logs"][1])
        await engine.ingest_observation(tenant, observation)
        if chain == "1":
            assert await refresh_window(worker, START, END) == {"pending": 1}
            assert (await report())["volume_usd"] is None
    for _ in range(2):
        assert await refresh_window(worker, START, END) == {"finalized": 1}
        result = await report()
        assert result["volume_usd"] == "100.00"
        assert (
            result["cross_chain_actions"]
            == result["connected_wallets"]
            == result["active_wallets"]
            == 1
        )
        assert result["breakdown"][0]["app"] == "shop.example.org"
        assert result["cost_per_active_usd"] is None
    narrow = await report(EFFECTIVE)
    assert narrow["connected_wallets"] == narrow["sessions"] == 0
    assert narrow["actions"] == 1 and narrow["volume_usd"] == "100.00"
    assert await pool.fetchval("SELECT COUNT(*) FROM valuation_snapshots") == 1
    await _check_wallet_api(tenant, campaign, WALLET, switch)
    clients["8453"].block = TX
    assert await refresh_window(worker, START, END) == {"reorged": 1}
    assert (await report())["volume_usd"] is None


async def _check_wallet_api(tenant, campaign, address, switch):
    from decimal import Decimal

    import httpx
    from fastapi import FastAPI
    from identity.identity.hashing import hash_wallet
    from identity.identity.verification_repository import VerificationEvidenceRepository
    from identity.profile.aggregator import Profile360Aggregator
    from identity.profile.routes import _get_aggregator, router
    from repositories.repos import WalletRepository
    from shared.auth.auth import TenantContext

    await WalletRepository().link_wallet("linked", "person", tenant, "ethereum", address)
    await VerificationEvidenceRepository().insert(
        str(uuid4()),
        {
            "tenant_id": tenant,
            "canonical_entity_id": "person",
            "identifier_type": "wallet",
            "evidence_type": "wallet_ownership_verified",
            "status": "active",
            "verification_method": "wallet_signature",
            "metadata": {"chain_namespace": "eip155:1"},
            "identifier_hash": hash_wallet(address, "eip155:1"),
            "verified_at": "2024-01-01T00:00:00Z",
        },
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[_get_aggregator] = lambda: Profile360Aggregator()

    @app.middleware("http")
    async def inject_tenant(request, call_next):
        permissions = ["read"]
        if request.headers.get("x-test-campaigns"):
            permissions.append("campaign:read")
        request.state.tenant = TenantContext(tenant_id=tenant, permissions=permissions)
        return await call_next(request)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        path = "/v1/profile/person/wallets"
        response = await client.get(path, headers={"x-test-campaigns": "yes"})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["summary"]["activity_state"] == "available"
        wallet = data["items"][0]
        assert wallet["ownership_verified_at"].startswith("2024-01-01")
        assert wallet["connection_history"][0]["action"] == ("switched" if switch else "connected")
        tx = wallet["recent_transactions"][0]
        assert tx["campaign_id"] == campaign and Decimal(tx["value_usd"]) == 100
        restricted = (await client.get(path)).json()["data"]["items"][0]
        assert "campaign_id" not in restricted["recent_transactions"][0]
