"""Campaign receipt pilot. All provider responses are in-process fixtures."""

from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from graph.interop.correlation import CorrelationEngine
from graph.interop.providers.debridge import (
    DebridgeAdapter,
    TOPIC_CLAIMED,
    TOPIC_SENT,
    encode_claimed_data,
    encode_sent_data,
)
from ingestion.silver.projectors.web3_transaction_projector import Web3TransactionProjector
from journeys.campaign.exploration import CampaignPopulationExplorer
from journeys.measurement.refresh_web3 import refresh_window
from journeys.measurement.repositories import activity_repo, touchpoint_repo
from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository
from journeys.measurement.repositories.conversion_repo import ConversionRepository
from journeys.measurement.repositories.journey_repo import JourneyRepository
from journeys.measurement.repositories.spend_repo import SpendRepository
from journeys.measurement.silver_adapters import adapt_web3_transaction
from journeys.measurement.web3_campaign import campaign_wallets, summarize, wallet_history
from journeys.measurement.web3_receipts import Network, ReceiptWorker, Route, TRANSFER, evidence_id
from repositories.repos import reset_in_memory_stores
from repositories.typed_repo import reset_typed_in_memory_stores
from ..valuation._persistence_helpers import (
    EFFECTIVE,
    USD,
    USDC,
    make_registry,
    usdc_observation,
)
from value.valuation.service import ValuationService

NOW = datetime.fromisoformat(EFFECTIVE)
START, END = NOW - timedelta(minutes=2), NOW + timedelta(minutes=2)
WALLET, TOKEN, GATE, TARGET, OTHER = ["0x" + c * 40 for c in "12345"]
TX, DELIVERY, BLOCK = ["0x" + c * 64 for c in "abc"]
ROUTE = Route(
    source=Network(chain=1, token=TOKEN, gateway=GATE, confirmations=12),
    destination=Network(chain=8453, token=OTHER, gateway=TARGET, confirmations=3),
    asset_id=USDC,
    decimals=6,
    fee_units=10**6,
    bridge_goal=True,
    recipients={OTHER: False},
)


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    monkeypatch.setattr(activity_repo, "_local_store", {})
    monkeypatch.setattr(touchpoint_repo, "_local_store", {})
    reset_in_memory_stores()
    reset_typed_in_memory_stores()
    yield
    reset_in_memory_stores()
    reset_typed_in_memory_stores()


def click(**values):
    return {
        "tenant_id": "tenant",
        "campaign_id": "campaign",
        "profile_id": "person",
        "session_id": "session",
        "touchpoint_type": "click",
        "occurred_at": START.isoformat(),
        "attribution_eligible": True,
        **values,
    }


def event(kind="transaction", *, action="connect", network=1, **values):
    row = (
        Web3TransactionProjector()
        .project(
            {
                "type": kind,
                "timestamp": EFFECTIVE,
                "messageId": "event-" + kind,
                "sessionId": "session",
                "context": {"tenantId": "tenant", "walletId": "wallet", "dappId": "shop"},
                "userId": "person",
                "properties": {
                    "txHash": TX if kind == "transaction" else None,
                    "action": action,
                    "chainId": network,
                    "walletAddress": WALLET,
                    "value": "9999999999999999999999",
                    "campaign_id": "forged",
                },
            }
        )
        .rows[0]
    )
    return {**adapt_web3_transaction(row), **values}


def word(v):
    return "0x" + v[2:].zfill(64)


def leg(source=True):
    network = ROUTE.source if source else ROUTE.destination
    tx = TX if source else DELIVERY
    sender, recipient = (WALLET, GATE) if source else (TARGET, WALLET)
    units = 100_000_000 if source else 99_000_000
    submission = bytes(range(32))
    topic = TOPIC_SENT if source else TOPIC_CLAIMED
    data = (
        encode_sent_data(submission, units, 1) if source else encode_claimed_data(submission, units)
    )
    ref = {"transactionHash": tx, "blockNumber": "0x10", "blockHash": BLOCK}
    return {
        **ref,
        "from": sender,
        "status": "0x1",
        "logs": [
            {
                **ref,
                "logIndex": "0x1",
                "address": network.token,
                "topics": [TRANSFER, word(sender), word(recipient)],
                "data": word(hex(units)),
            },
            {
                **ref,
                "logIndex": "0x2",
                "address": network.gateway,
                "topics": [topic, TX, word(hex(8453 if source else 1))],
                "data": data,
            },
        ],
    }


class RPC:
    def __init__(self, chain):
        self.chain = chain
        self.row = leg(chain == "1")
        self.tip = 30
        self.block = BLOCK

    async def execute(self, chain, method, params):
        assert chain == self.chain
        if method == "eth_getTransactionReceipt":
            assert params == [TX if chain == "1" else DELIVERY]
        return {
            "result": {
                "eth_getTransactionReceipt": self.row,
                "eth_chainId": hex(int(chain)),
                "eth_blockNumber": hex(self.tip),
                "eth_getBlockByNumber": {
                    "hash": self.block,
                    "number": "0x10",
                    "timestamp": hex(int(NOW.timestamp())),
                },
            }[method]
        }

    async def close(self):
        pass


async def setup_worker(*, reverse=False, priced=True):
    clients = {chain: RPC(chain) for chain in ("1", "8453")}

    async def gateway(tenant, chain):
        assert tenant == "tenant"
        return clients[chain]

    engine = CorrelationEngine()
    for chain in ("8453", "1") if reverse else ("1", "8453"):
        observation = DebridgeAdapter().decode_log(clients[chain].row["logs"][1])
        await engine.ingest_observation("tenant", observation)
    valuations = ValuationService(registry=await make_registry(USD, USDC))
    if priced:
        await valuations.record_price_observation(usdc_observation("1"))
    worker = ReceiptWorker("tenant", ROUTE, gateway=gateway, valuations=valuations)
    for row in (event("wallet"), event()):
        await activity_repo.ActivityRepository().upsert(row)
    await touchpoint_repo.TouchpointRepository().upsert(
        click(touchpoint_id="tp", idempotency_key="click")
    )
    return clients, worker


async def overview():
    service = CampaignPopulationExplorer(
        touchpoint_repo.TouchpointRepository(),
        ConversionRepository(),
        AttributionRunRepository(),
        JourneyRepository(),
        SpendRepository(),
    )
    return (await service.get_overview("tenant", "campaign"))["web3"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse", [False, True])
async def test_projector_to_overview_replay_and_reorg(reverse):
    clients, worker = await setup_worker(reverse=reverse)
    assert (await overview())["excluded"] == {"awaiting_receipt": 1}
    for _ in range(2):
        assert await refresh_window(worker, START, END) == {"finalized": 1}
        report = await overview()
        assert report["active_wallets"] == report["connected_wallets"] == report["sessions"] == 1
        assert report["volume_usd"] == "100.00"
        assert report["routes"][0]["destination"] == "8453"
        assert report["breakdown"][0]["app"] == "shop"
        assert report["conversion_rate"] == report["price_coverage"] == 1
    items = [{"address": WALLET, "chain": "evm", "metadata": {"tenant_id": "tenant"}}]
    await wallet_history("tenant", "person", items, True)
    assert items[0]["recent_transactions"][0]["campaign_id"] == "campaign"
    assert items[0]["connection_history"][0]["action"] == "connected"
    await wallet_history("tenant", "person", items, False)
    assert "campaign_id" not in items[0]["recent_transactions"][0]
    clients["8453"].block = TX
    assert await refresh_window(worker, START, END) == {"reorged": 1}
    report = await overview()
    assert report["actions"] == 0 and report["volume_usd"] is None
    assert report["excluded"] == {"reorged": 1}


@pytest.mark.asyncio
async def test_hash_only_history_requires_receipt_sender_and_same_session_connection():
    _, worker = await setup_worker()
    items = [{"address": WALLET, "chain": "evm", "metadata": {"tenant_id": "tenant"}}]
    tx = next(r for r in activity_repo._local_store.values() if r.get("tx_hash"))
    tx["wallet_address"] = None
    await wallet_history("tenant", "person", items, True)
    assert items[0]["recent_transactions"] == []
    await worker.refresh(TX)
    await wallet_history("tenant", "person", items, True)
    assert items[0]["recent_transactions"][0]["campaign_id"] == "campaign"
    assert (await overview())["actions"] == 1
    tx["session_id"] = "different"
    await wallet_history("tenant", "person", items, True)
    assert items[0]["recent_transactions"] == []


@pytest.mark.asyncio
async def test_direct_unpriced_and_failure_states():
    clients, worker = await setup_worker(priced=False)
    direct = clients["1"].row["logs"]
    direct.pop()
    direct[0]["topics"][2] = word(OTHER)
    await worker.refresh(TX)
    report = await overview()
    assert report["unpriced_count"] == 1 and report["volume_usd"] is None
    assert Decimal(report["unpriced_native"][USDC]) == 100
    assert report["conversion_rate"] == 0 and report["cross_chain_actions"] == 0
    clients["1"].tip = 17
    assert (await worker.refresh(TX))["status"] == "pending"
    clients["1"].row["status"] = "0x0"
    assert (await worker.refresh(TX))["status"] == "failed"
    clients["1"].execute = AsyncMock(side_effect=TimeoutError)
    assert (await worker.refresh(TX))["status"] == "unavailable"
    assert (await overview())["actions"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault", ["recipient", "amount", "key", "asset", "sender", "duplicate", "removed", "status"]
)
async def test_disputed_receipts_never_contribute(fault):
    clients, worker = await setup_worker()
    dest = clients["8453"].row["logs"]
    if fault == "recipient":
        dest[0]["topics"][2] = word(OTHER)
    if fault == "amount":
        dest[0]["data"] = word(hex(98_000_000))
    if fault == "key":
        dest[1]["data"] = encode_claimed_data(bytes(32), 99_000_000)
    if fault == "asset":
        dest[1]["topics"][1] = BLOCK
    if fault == "sender":
        clients["1"].row["from"] = OTHER
    if fault == "duplicate":
        dest.append(dest[0])
    if fault == "removed":
        dest[0]["removed"] = True
    if fault == "status":
        del clients["1"].row["status"]
    await worker.refresh(TX)
    report = await overview()
    assert report["active_wallets"] == 0 and report["volume_usd"] is None


@pytest.mark.asyncio
async def test_eligibility_window_tenant_and_competing_clicks():
    _, worker = await setup_worker()
    await worker.refresh(TX)

    async def read(tenant="tenant", campaign="campaign", start=START, end=END, model="last_touch"):
        return await campaign_wallets(
            tenant, campaign, start, end, None, Decimal("20"), model, None
        )

    assert (await read())["cost_per_active_usd"] == "20.00"
    assert (await read("outsider"))["state"] == "empty"
    assert (await read(end=NOW))["state"] == "empty"
    assert (await read(model="linear"))["state"] == "unsupported_scope"
    for row in activity_repo._local_store.values():
        row["activity_status"] = "consent_restricted"
    assert (await read())["actions"] == 0
    for row in activity_repo._local_store.values():
        row["activity_status"] = "observed"
    touchpoint_repo._local_store["later"] = click(campaign_id="later", occurred_at=NOW)
    assert (await read())["actions"] == 0 and (await read(campaign="later"))["actions"] == 1
    touchpoint_repo._local_store["later"]["attribution_eligible"] = False
    assert (await read())["actions"] == 1
    touchpoint_repo._local_store["later"] = click(campaign_id="tie")
    assert (await read())["actions"] == 0


def test_hundred_actions_twenty_wallets_repeated_across_networks():
    rows, proofs = [], {}
    for i in range(100):
        wallet = f"0x{i + 1:040x}" if i < 20 else f"0x{i % 20 + 1:040x}"
        tx = f"0x{i:064x}"
        chain = "1" if (i // 20) % 2 else "8453"
        rows.extend(
            [
                event("wallet", wallet_address=wallet, chain_id=chain),
                event(wallet_address=wallet, chain_id=chain, tx_hash=tx),
            ]
        )
        proofs[evidence_id("tenant", chain, tx)] = {
            "time": EFFECTIVE,
            "sender": wallet,
            "tx": tx,
            "status": "finalized",
            "chain": chain,
            "goal": i % 2 == 0,
            "usd": "1.005",
            "message": str(i),
            "destination_chain": "2",
            "destination_tx": tx,
            "destination_index": 1,
        }
    report = summarize("tenant", "campaign", rows + rows, [click()], proofs, 100)
    assert report["active_wallets"] == 20 and report["converting_wallets"] == 10
    assert report["volume_usd"] == "100.50" and report["actions"] == 100
    assert report["cost_per_converting_usd"] == "10.00"
    assert report["cross_chain_actions"] == 100
    assert len(report["routes"]) == 2


@pytest.mark.asyncio
async def test_proof_of_control_is_bound_to_one_profile_and_chain():
    from identity.identity.hashing import hash_wallet
    from identity.identity.verification_repository import VerificationEvidenceRepository
    from journeys.measurement.web3_campaign import ownership

    repo = VerificationEvidenceRepository()
    for i in range(20):
        await repo.insert(
            str(i),
            {
                "tenant_id": "tenant",
                "canonical_entity_id": str(i),
                "identifier_type": "wallet",
                "evidence_type": "wallet_ownership_verified",
                "status": "active",
                "verification_method": "wallet_signature",
                "metadata": {"chain_namespace": "eip155:1"},
                "identifier_hash": hash_wallet(WALLET, "eip155:1"),
                "verified_at": "2024-01-01T00:00:00Z",
            },
        )
        items = [
            {"address": WALLET, "metadata": {"tenant_id": "tenant"}, "chain": name}
            for name in ("ethereum", "base", "evm")
        ]
        await ownership("tenant", str(i), items)
        assert ["ownership_verified_at" in item for item in items] == [True, False, False]
        await repo.revoke("tenant", str(i))
        fresh = [{"address": WALLET, "metadata": {"tenant_id": "tenant"}, "chain": "ethereum"}]
        await ownership("tenant", str(i), fresh)
        assert "ownership_verified_at" not in fresh[0]


@pytest.mark.asyncio
async def test_late_receipt_cannot_attribute_an_old_transfer_to_a_new_click():
    clients, worker = await setup_worker()
    clients["1"].row["logs"] = clients["1"].row["logs"][:1]
    clients["1"].row["logs"][0]["topics"][2] = word(OTHER)
    await worker.refresh(TX)
    assert (await overview())["volume_usd"] == "100.00"
    for row in activity_repo._local_store.values():
        row["occurred_at"] = END.isoformat()
    for row in touchpoint_repo._local_store.values():
        row["occurred_at"] = (NOW + timedelta(seconds=30)).isoformat()
    assert (await overview())["excluded"] == {"outside_attribution_window": 1}


@pytest.mark.asyncio
async def test_platform_overview_requires_campaign_read_and_uses_tenant(monkeypatch):
    from types import SimpleNamespace
    from intelligence.analytics_automation.routes import get_platform_overview
    import shared.common.common as common

    _, worker = await setup_worker()
    await worker.refresh(TX)
    monkeypatch.setattr(common, "utc_now", lambda: END)
    tenant = SimpleNamespace(tenant_id="tenant", has_permission=lambda permission: False)
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))
    assert (await get_platform_overview(request, 24, tenant)).web3 is None
    tenant.has_permission = lambda permission: permission == "campaign:read"
    assert (await get_platform_overview(request, 24, tenant)).web3["volume_usd"] == "100.00"
    tenant.tenant_id = "another"
    assert (await get_platform_overview(request, 24, tenant)).web3 == {"state": "empty"}


@pytest.mark.asyncio
async def test_replayed_event_in_a_later_period_does_not_repeat_principal():
    _, worker = await setup_worker()
    await worker.refresh(TX)
    assert (
        await campaign_wallets("tenant", "campaign", START, END, None, None, "last_touch", None)
    )["volume_usd"] == "100.00"
    for row in activity_repo._local_store.values():
        row["occurred_at"] = END.isoformat()
    replay = await campaign_wallets(
        "tenant", "campaign", END, END + timedelta(hours=1), None, None, "last_touch", None
    )
    assert replay["excluded"] == {"outside_reporting_window": 1}
    assert replay["volume_usd"] is None


@pytest.mark.asyncio
async def test_browser_ids_replay_and_failed_activity_write_is_retryable(monkeypatch):
    from ingestion.silver.dispatcher import SilverDispatcher

    dispatcher = SilverDispatcher()
    base = {
        "context": {
            "tenantId": "tenant",
            "page": {"url": "https://host.example:1234/cart?value=private"},
        },
        "sessionId": "session",
        "timestamp": EFFECTIVE,
        "userId": "person",
    }
    wallet = {
        **base,
        "id": "wallet-browser-id",
        "type": "wallet",
        "properties": {"address": WALLET, "action": "connect", "chainId": 1},
    }
    tx = {
        **base,
        "id": "tx-browser-id",
        "type": "transaction",
        "properties": {"txHash": TX, "chainId": 1},
    }
    with monkeypatch.context() as failure:
        failure.setattr(
            activity_repo.ActivityRepository,
            "upsert",
            AsyncMock(side_effect=RuntimeError("db offline")),
        )
        outcome = await dispatcher.project_with_outcome(wallet)
        assert "Web3TransactionProjector" in outcome.failed_projectors
    for raw in (wallet, tx, tx):
        assert not (await dispatcher.project_with_outcome(raw)).failed_projectors
    rows = list(activity_repo._local_store.values())
    assert len(rows) == 2
    assert {r["source_event_id"] for r in rows} == {"wallet-browser-id", "tx-browser-id"}
    assert all(r["app_id"] == "host.example" for r in rows)


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://[bad", "https://bad host/", None])
def test_browser_app_label_rejects_invalid_hosts_and_prioritizes_explicit_ids(url):
    raw = {
        "id": "browser",
        "messageId": "preferred",
        "type": "wallet",
        "context": {"page": {"url": url}},
    }
    row = Web3TransactionProjector().project(raw).rows[0]
    assert row["source_event_id"] == row["idempotency_key"] == "preferred"
    assert adapt_web3_transaction(row)["app_id"] is None
    raw["context"].update(appId="shop", page={"url": "https://other.example/"})
    assert (
        adapt_web3_transaction(Web3TransactionProjector().project(raw).rows[0])["app_id"] == "shop"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["later_connection", "different_actor", "disconnected"])
async def test_hash_only_transfer_requires_active_same_actor_connection(fault):
    _, worker = await setup_worker()
    proof = await worker.refresh(TX)
    tx = event(wallet_address=None)
    connection = event("wallet", occurred_at=START.isoformat())
    rows = [tx, connection]
    clicks = [click()]
    if fault == "later_connection":
        connection["occurred_at"] = END.isoformat()
    elif fault == "different_actor":
        connection["profile_id"] = "other"
        clicks.append(click(profile_id="other"))
    else:
        rows.append(
            event(
                "wallet",
                activity_type="wallet_disconnection",
                occurred_at=(NOW - timedelta(seconds=1)).isoformat(),
            )
        )
    report = summarize(
        "tenant", "campaign", rows, clicks, {evidence_id("tenant", "1", TX): proof}, None
    )
    assert report["excluded"] == {"wallet_mismatch": 1}
    assert report["volume_usd"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("disconnect", [False, True])
async def test_hash_only_connection_survives_campaign_change_until_disconnect(disconnect):
    _, worker = await setup_worker()
    await worker.refresh(TX)
    for row in activity_repo._local_store.values():
        if row["activity_type"] == "wallet_connection":
            row["occurred_at"] = (START + timedelta(seconds=10)).isoformat()
        else:
            row["wallet_address"] = None
    touchpoint_repo._local_store["second"] = click(
        campaign_id="second", occurred_at=(NOW - timedelta(seconds=30)).isoformat()
    )
    if disconnect:
        activity_repo._local_store["disconnect"] = event(
            "wallet",
            activity_type="wallet_disconnection",
            occurred_at=(NOW - timedelta(seconds=5)).isoformat(),
        )

    async def read(campaign):
        return await campaign_wallets(
            "tenant", campaign, START, END, None, None, "last_touch", None
        )

    first, second, platform = await read("campaign"), await read("second"), await read(None)
    assert first["connected_wallets"] == platform["connected_wallets"] == 1
    assert first["actions"] == 0 and first["volume_usd"] is None
    assert second["connected_wallets"] == second["sessions"] == 0
    assert second["activation_rate"] is None
    for report in (second, platform):
        assert report["excluded"] == ({"wallet_mismatch": 1} if disconnect else {})
        assert report["active_wallets"] == report["cross_chain_actions"] == (0 if disconnect else 1)
        assert report["volume_usd"] == (None if disconnect else "100.00")


@pytest.mark.asyncio
async def test_gate_claim_uses_two_unindexed_words():
    clients, worker = await setup_worker()
    # Build the registered Claimed ABI independently of the adapter encoder.
    claim = clients["8453"].row["logs"][1]
    claim["data"] = "0x" + bytes(range(32)).hex() + f"{99_000_000:064x}"
    assert (await worker.refresh(TX))["status"] == "finalized"
    assert (await overview())["volume_usd"] == "100.00"


@pytest.mark.asyncio
@pytest.mark.parametrize("network,words", [("1", 2), ("1", 4), ("8453", 1), ("8453", 3)])
async def test_gate_rejects_short_or_padded_data(network, words):
    clients, worker = await setup_worker()
    log = clients[network].row["logs"][1]
    log["data"] = log["data"][: 2 + words * 64].ljust(2 + words * 64, "0")
    assert (await worker.refresh(TX))["status"] == "disputed"
    assert (await overview())["actions"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "switched",
        "old_network",
        "no_connect",
        "disconnect_first",
        "disconnect_tie",
        "other_actor",
        "other_session",
        "other_app",
        "other_wallet",
        "late_switch",
    ],
)
async def test_network_switch_moves_only_an_active_connection(case):
    _, worker = await setup_worker()
    await worker.refresh(TX)
    rows = activity_repo._local_store
    rows.clear()
    # The transaction arrives first. Only event time establishes connection state.
    rows["tx"] = event(wallet_address=None)
    previous = 1 if case == "old_network" else 8453
    target = 8453 if case == "old_network" else 1
    switch_time = NOW + timedelta(seconds=1 if case == "late_switch" else -5)
    switch = event(
        "wallet", action="switch_chain", network=hex(target), occurred_at=switch_time.isoformat()
    )
    if case == "other_actor":
        switch["profile_id"] = "another"
    if case == "other_session":
        switch["session_id"] = "another"
    if case == "other_app":
        switch["dapp_id"] = "another"
    if case == "other_wallet":
        switch["wallet_address"] = OTHER
    rows["switch"] = switch
    if case != "no_connect":
        rows["connect"] = event(
            "wallet", network=previous, occurred_at=(NOW - timedelta(seconds=15)).isoformat()
        )
    if case.startswith("disconnect"):
        rows["disconnect"] = event(
            "wallet",
            action="disconnect",
            network=previous,
            occurred_at=(
                NOW - timedelta(seconds=10 if case == "disconnect_first" else 5)
            ).isoformat(),
        )
    report = await overview()
    accepted = case == "switched"
    assert report["connected_wallets"] == int(case != "no_connect")
    assert report["actions"] == int(accepted)
    assert report["excluded"] == ({} if accepted else {"wallet_mismatch": 1})
    items = [{"address": WALLET, "chain": "evm", "metadata": {"tenant_id": "tenant"}}]
    await wallet_history("tenant", "person", items, True)
    assert len(items[0]["recent_transactions"]) == int(accepted)
    if accepted:
        assert items[0]["recent_transactions"][0]["campaign_id"] == "campaign"
        assert report["volume_usd"] == "100.00"
        assert any(
            e["action"] == "switched" and e["chain"] == "1" for e in items[0]["connection_history"]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["none", "disconnect", "switch_away", "switch_back"])
async def test_pre_window_state_is_evidence_only(change):
    _, worker = await setup_worker()
    await worker.refresh(TX)
    rows = activity_repo._local_store
    rows.clear()
    rows["tx"] = event(wallet_address=None)
    rows["connect"] = event("wallet", occurred_at=(NOW - timedelta(seconds=50)).isoformat())
    if change != "none":
        rows["change"] = event(
            "wallet",
            action="disconnect" if change == "disconnect" else "switch_chain",
            network=1 if change == "disconnect" else 8453,
            occurred_at=(NOW - timedelta(seconds=40)).isoformat(),
        )
    if change == "switch_back":
        rows["return"] = event(
            "wallet", action="switch_chain", occurred_at=(NOW - timedelta(seconds=30)).isoformat()
        )
    rows["foreign"] = event(
        "wallet",
        action="disconnect",
        tenant_id="other",
        occurred_at=(NOW - timedelta(seconds=10)).isoformat(),
    )
    for campaign in ("campaign", None):
        report = await campaign_wallets(
            "tenant", campaign, NOW, END, None, None, "last_touch", None
        )
        assert report["connected_wallets"] == report["sessions"] == 0
        assert report["activation_rate"] is None
        accepted = change in {"none", "switch_back"}
        assert report["actions"] == int(accepted)
        assert report["volume_usd"] == ("100.00" if accepted else None)
        assert report["excluded"] == ({} if accepted else {"wallet_mismatch": 1})
