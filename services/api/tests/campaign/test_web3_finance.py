"""Campaign wallets joined to financial reports. Reports enter through the real intake."""

from dataclasses import replace
from datetime import timedelta

import pytest

from actions.agentic_observability.mcp_feed import MCPFeedObservation
from actions.agentic_observability.routes import accept_observation
from config.settings import settings
from journeys.campaign import web3_finance
from journeys.campaign.web3_finance import campaign_finance, event_reference
from journeys.measurement.web3_actions import SOLANA
from repositories.repos import WalletRepository
from shared.graph.graph import _InMemoryGraphBackend, Edge, EdgeType, Vertex, VertexType, get_graph_client

from .test_web3_campaign import END, NOW, START, TX, WALLET, activity_repo, setup_worker
from .test_web3_campaign import stores  # noqa: F401 - autouse isolation

SPENDING = {"kind": "wallet", "id": "treasury-wallet"}
SELLER = {"kind": "organization", "id": "seller"}
BOT = {"kind": "agent", "id": "bot"}


@pytest.fixture(autouse=True)
async def world(monkeypatch):
    monkeypatch.setattr(settings, "agentic_observability", replace(settings.agentic_observability, mcp_enabled=True))
    graph = get_graph_client()
    monkeypatch.setattr(graph, "_backend", _InMemoryGraphBackend())
    consent = {"person"}

    async def evaluate(tenant, subject, _anonymous, purpose, **_):
        assert purpose == "financial_activity"
        return tenant == "tenant" and subject in consent, None

    monkeypatch.setattr(web3_finance, "evaluate_consent", evaluate)
    monkeypatch.setattr("governance.consent.authority.evaluate_consent", evaluate)
    await WalletRepository().link_wallet("treasury-wallet", "person", "tenant", "ethereum", WALLET)
    for kind, name in ((VertexType.WALLET, "treasury-wallet"), (VertexType.ORGANIZATION, "seller"),
                       (VertexType.AGENT, "bot"), (VertexType.USER, "stranger")):
        await graph.add_vertex(Vertex(vertex_type=kind, vertex_id=name, properties={"tenant_id": "tenant"}))
    return consent


async def report(number, *, at=NOW + timedelta(days=1), **fields):
    base = {
        "tenant_id": "tenant", "provider": "ledger", "integration_id": "main", "server_name": "ledger",
        "tool_name": "history", "record_id": f"{number:064x}", "correlation_id": f"{number:064x}",
        "observed_at": at.isoformat(), "activity": "payment", "category": "payment", "channel": "rest",
        "metrics": {"amount": "5"}, "metric_units": {"amount": "USDC"}, "stage": "settled",
        "participants": {"payer": SPENDING, "payee": SELLER},
    }
    return (await accept_observation("tenant", MCPFeedObservation.model_validate({**base, **fields}))).observation_id


async def read(**options):
    return await campaign_finance("tenant", "campaign", START, END, **options)


@pytest.fixture
async def campaign():
    _, worker = await setup_worker()
    await worker.refresh(TX)


@pytest.mark.asyncio
async def test_later_spending_and_funded_agents_follow_the_first_verified_action(campaign):
    kept = await report(1)
    await report(2, participants={"payer": SPENDING, "payee": BOT}, metrics={"amount": "7.5"})
    await report(3, participants={"payer": SELLER, "payee": SPENDING})
    await report(4, at=NOW - timedelta(days=1))  # before the campaign
    await report(5, at=END + timedelta(days=40))  # after the follow-up
    await report(6, participants={"payer": SELLER, "payee": BOT})  # not this wallet
    found = await read()
    assert found["state"] == "available" and found["execution_by_aether"] is False
    assert found["wallets"] == {"verified": 1, "consented": 1, "linked": 1, "with_later_activity": 1}
    assert found["later"]["reports"] == 3
    assert found["later"]["paid"] == [{"unit": "USDC", "amount": "12.5", "transfers": 2}]
    assert found["later"]["received"] == [{"unit": "USDC", "amount": "5", "transfers": 1}]
    assert found["agents"] == [
        {"id": "bot", "reports": 1, "funded": [{"unit": "USDC", "amount": "7.5", "transfers": 1}]}]
    assert kept in {row["id"] for row in found["reports"]}
    assert (await read(followup_days=60))["later"]["reports"] == 4
    assert (await campaign_finance("another", "campaign", START, END)) == {"state": "empty"}


@pytest.mark.asyncio
async def test_a_wallet_without_consent_is_counted_and_nothing_else_is_shown(campaign, world):
    await report(1)
    world.discard("person")
    found = await read()
    assert found["gaps"] == ["consent_missing"] and found["wallets"]["consented"] == 0
    assert found["later"]["reports"] == 0 and not found["reports"] and WALLET not in str(found)
    # An unidentified visitor cannot have agreed.
    world.add("person")
    for row in activity_repo._local_store.values():
        row.update(profile_id=None, anonymous_id="visitor")
    assert await read() == {"state": "empty"}


@pytest.mark.asyncio
async def test_a_report_naming_someone_who_did_not_agree_stays_out(campaign, world):
    world.add("stranger")
    await report(1, participants={"payer": SPENDING, "payee": {"kind": "human", "id": "stranger"}})
    assert (await read())["later"]["reports"] == 1
    world.discard("stranger")
    assert (await read())["later"]["reports"] == 0


@pytest.mark.asyncio
async def test_a_report_of_the_campaign_transfer_confirms_it_and_is_not_later_spending(campaign):
    reference = event_reference({"chain": "1", "tx": TX, "index": 1})
    chain = dict(provider="evm_rpc", activity="transfer", category="blockchain", channel="rpc", stage="confirmed",
                 at=NOW, participants={}, subject=SPENDING, correlation_id=reference)
    await report(1, **chain, metrics={"net_flow": "-100"}, metric_units={"net_flow": "USDC"})
    found = await read()
    assert found["verified_actions"] == {
        "total": 1, "by_kind": {"bridge": 1}, "also_reported": 1, "different_amounts": 0}
    assert found["later"]["reports"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,different", [("transfer", 1), ("swap", 0), ("mint", 0)])
async def test_an_amount_net_of_refunds_is_not_compared_with_one_of_its_transfers(campaign, kind, different):
    from graph.web3.registries import Web3ObservationRepository
    from journeys.measurement.web3_receipts import evidence_id

    repository, key = Web3ObservationRepository().for_tenant("tenant"), evidence_id("tenant", "1", TX)
    row = await repository.find_by_id(key)
    await repository.upsert(key, {**row, "observation": {**row["observation"], "kind": kind}}, "tenant")
    await report(1, provider="evm_rpc", activity="transfer", category="blockchain", channel="rpc", stage="confirmed",
                 at=NOW, participants={}, subject=SPENDING, metrics={"net_flow": "-120"}, metric_units={"net_flow": "USDC"},
                 correlation_id=event_reference({"chain": "1", "tx": TX, "index": 1}))
    found = (await read())["verified_actions"]
    assert found["also_reported"] == 1 and found["different_amounts"] == different


@pytest.mark.asyncio
@pytest.mark.parametrize("chain,address,found", [("1", "0x" + "ab" * 20, True),
                                                 (SOLANA, "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU", False)])
async def test_only_evm_addresses_match_in_another_spelling(chain, address, found):
    await WalletRepository().link_wallet("treasury-wallet", "seller", "tenant", chain,
                                         "0x" + address[2:].upper() if found else address.swapcase())
    seen = {address: {"chains": {chain}, "actors": set(), "first_at": NOW}}
    known = await web3_finance._identities("tenant", seen)
    assert {wallet: where for wallet, (where, _) in known.items()} == ({"treasury-wallet": address} if found else {})


@pytest.mark.asyncio
async def test_wallets_are_found_through_the_person_who_linked_them(campaign):
    await WalletRepository().delete("treasury-wallet")
    await report(1)
    assert (await read())["gaps"] == ["wallet_not_linked"]
    graph = get_graph_client()
    await graph.add_vertex(Vertex(vertex_type=VertexType.USER, vertex_id="person", properties={"tenant_id": "tenant"}))
    await graph.add_vertex(Vertex(vertex_type=VertexType.WALLET, vertex_id="treasury-wallet",
                                  properties={"tenant_id": "tenant", "address": WALLET.upper().replace("X", "x")}))
    await graph.add_edge(Edge(edge_type=EdgeType.OWNS, from_vertex_id="person", to_vertex_id="treasury-wallet",
                              properties={"tenant_id": "tenant"}))
    found = await read()
    assert found["state"] == "available" and found["later"]["reports"] == 1


def test_event_references_match_the_blockchain_reader():
    import hashlib
    import json

    expected = hashlib.sha256(json.dumps(["ethereum-event-v1", TX + ":1"], separators=(",", ":")).encode()).hexdigest()
    assert event_reference({"chain": "1", "tx": TX, "index": 1}) == expected
    assert event_reference({"chain": SOLANA, "tx": "signature"})
    assert event_reference({"chain": "1", "tx": TX, "index": None}) is None
    assert event_reference({"chain": "324", "tx": TX, "index": 1}) is None


@pytest.mark.asyncio
async def test_a_wallet_with_more_reports_than_one_page_says_so(campaign):
    for number in range(web3_finance.REPORTS):
        await report(number + 1)
    assert "report_limit" not in (await read())["gaps"]
    await report(5000)
    found = await read()
    assert "report_limit" in found["gaps"] and found["state"] != "available"
