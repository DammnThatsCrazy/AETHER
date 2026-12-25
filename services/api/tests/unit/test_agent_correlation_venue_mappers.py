"""WO-13: Hyperliquid and Polymarket fills as system-of-record observations.

A fill is named by its transaction hash (and, on Hyperliquid, its order ID)
inside the tenant's wallet for that venue. The wallet is an actor reference:
which wallet traded, never who holds its keys.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from actions.agent_correlation.mappers import AccountBinding, MapperContext, MappingError, map_record
from actions.agent_correlation.mappers._common import find_object_refs
from actions.agent_correlation.mcp_server import handle_jsonrpc
from tests.agent_correlation.conftest import SECRET_B64, RecordingProjector

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "provider_payloads" / "derivatives"
HL = json.loads((FIXTURES / "hyperliquid_live_capture.json").read_text())
PM = json.loads((FIXTURES / "polymarket_live_capture.json").read_text())
CTX = MapperContext(tenant_id="t1")


@pytest.fixture
def correlation():
    """A correlation service with a test keyring; returns it and a fresh tenant."""
    import uuid

    from actions.agent_correlation.keys import parse_keyring
    from actions.agent_correlation.service import CorrelationService

    svc = CorrelationService(keyring=parse_keyring([f"k1:{SECRET_B64}"]))
    svc.engine._projector = RecordingProjector()  # noqa: SLF001 - test seam
    return svc, f"tenant_{uuid.uuid4().hex[:12]}"


def test_hyperliquid_fill_is_named_by_order_and_transaction_in_its_wallet() -> None:
    fill = {**HL["user_fills_by_time"][0], "user": HL["account_ref"].upper().replace("0X", "0x")}
    (obs,) = map_record("hyperliquid", "fill", CTX, fill)
    wallet = HL["account_ref"].lower()
    assert obs.source_role == "system_of_record"
    assert obs.observation_id == f"hyperliquid:fill:{wallet}:{fill['tid']}"
    assert obs.actor_refs == (f"wallet:{wallet}",)
    assert obs.occurred_at == datetime.fromtimestamp(fill["time"] / 1000, tz=timezone.utc)
    refs = {(r.object_type, r.object_id, r.source_account_key, r.source_account_realm) for r in obs.object_refs}
    assert refs == {("order", str(fill["oid"]), wallet, "live"),
                    ("transaction", fill["hash"].lower(), wallet, "live")}


def test_hyperliquid_testnet_fills_are_the_test_realm() -> None:
    fill = {**HL["user_fills_by_time"][0], "user": HL["account_ref"], "network": "testnet"}
    (obs,) = map_record("hyperliquid", "fill", CTX, fill)
    assert {r.source_account_realm for r in obs.object_refs} == {"test"}


def test_one_trade_number_on_two_networks_or_for_two_wallets_is_never_one_fill() -> None:
    # Both sides of a trade carry the same number, and testnet counts from its own start.
    fill = {**HL["user_fills_by_time"][0], "user": HL["account_ref"]}
    other = {**fill, "user": "0x" + "ab" * 20}
    ids = [map_record("hyperliquid", "fill", CTX, record)[0].observation_id for record in (fill, {**fill, "network": "testnet"}, other)]
    assert len(set(ids)) == 3


def test_polymarket_trade_is_named_by_transaction_in_its_proxy_wallet() -> None:
    trade = PM["trades"]["data"][0]
    (obs,) = map_record("polymarket", "trade", CTX, trade)
    wallet = trade["proxy_wallet"].lower()
    assert obs.source_role == "system_of_record"
    assert obs.observation_id.startswith(f"polymarket:trade:{wallet}:{trade['transaction_hash']}:")
    assert obs.actor_refs == (f"wallet:{wallet}",)
    (ref,) = obs.object_refs
    assert (ref.object_type, ref.object_id, ref.source_account_key) == (
        "transaction", trade["transaction_hash"].lower(), wallet)


def test_identical_polymarket_fills_for_two_proxy_wallets_stay_distinct() -> None:
    """One batched settlement can carry the same fill for several proxy wallets;
    each wallet's fill keeps its own observation."""
    trade = PM["trades"]["data"][0]
    other = {**trade, "proxy_wallet": "0x" + "9" * 40}
    ctx = MapperContext(tenant_id=CTX.tenant_id)
    (a,) = map_record("polymarket", "trade", ctx, trade)
    (b,) = map_record("polymarket", "trade", ctx, other)
    assert a.observation_id != b.observation_id


@pytest.mark.parametrize("provider, kind, record", [
    ("hyperliquid", "fill", {"tid": 1, "time": 1794229373257, "user": "not-a-wallet"}),
    ("hyperliquid", "fill", {"time": 1794229373257, "user": "0x" + "1" * 40}),
    ("hyperliquid", "fill", {"tid": 1, "time": 1794229373257, "user": "0x" + "1" * 40, "network": "devnet"}),
    ("polymarket", "trade", {"proxy_wallet": "0x" + "1" * 40, "timestamp": 1795109483}),
    ("polymarket", "trade", {"proxy_wallet": "0x" + "1" * 40, "transaction_hash": "0xab"}),
])
def test_venue_records_that_cannot_be_interpreted_are_rejected(provider, kind, record) -> None:
    with pytest.raises(MappingError):
        map_record(provider, kind, CTX, record)


def test_a_wallet_outside_the_verified_ones_is_rejected() -> None:
    verified = AccountBinding("0x" + "2" * 40, verification_ref="link_1")
    ctx = MapperContext(tenant_id="t1", verified_accounts={("polymarket", "live", "0x" + "2" * 40): verified})
    with pytest.raises(MappingError, match="not a verified connection"):
        map_record("polymarket", "trade", ctx, PM["trades"]["data"][0])


def test_agent_text_names_a_venue_transaction_only_inside_a_bound_wallet() -> None:
    tx = "0x" + "ab" * 32
    assert find_object_refs(CTX, f"filled in {tx}") == ()
    ctx = MapperContext(tenant_id="t1", account_bindings={"hyperliquid": AccountBinding("0x" + "3" * 40)})
    (ref,) = find_object_refs(ctx, {"result": f"Order filled, tx {tx.upper().replace('0X', '0x')}"})
    assert (ref.provider_family, ref.object_type, ref.object_id) == ("hyperliquid", "transaction", tx)


@pytest.mark.asyncio
async def test_claude_task_joins_a_polymarket_trade_by_its_transaction(correlation) -> None:
    """Claude reports the trade it placed; the venue's own record later names the same transaction."""
    service, tenant_id = correlation
    trade = PM["trades"]["data"][0]
    wallet = trade["proxy_wallet"].lower()
    await service.bindings.put(tenant_id, "polymarket", wallet, "live")
    t0 = datetime.fromtimestamp(trade["timestamp"], tz=timezone.utc)

    async def mcp(name, arguments):
        reply = await handle_jsonrpc(service, tenant_id, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        assert reply["result"]["isError"] is False, reply
        return reply["result"]["structuredContent"]

    task = await mcp("aether_register_task", {
        "agent_platform": "anthropic_claude", "agent_ref": "claude_trader_1", "principal_ref": "alice",
        "description": "Buy the BTC down contract"})
    await mcp("aether_report_tool_call", {
        "correlation_token": task["correlation_token"], "agent_platform": "anthropic_claude",
        "call_id": "call_pm_1", "tool_name": "polymarket.place_order", "input": {"side": "BUY"},
        "output": {"status": "matched", "transactionHash": trade["transaction_hash"]},
        "occurred_at": (t0 - timedelta(seconds=2)).isoformat()})

    result = await service.ingest_record(tenant_id, "polymarket", "trade", trade)
    link = next(l for l in result[0]["links"]
                if l["other_observation_id"] == "aether_mcp:tool_call:anthropic_claude:call_pm_1")
    # The wallet rests on the tenant's declaration here, so the shared
    # transaction is a declared-scope match, not a deterministic binding.
    assert link["key_kind"] == "declared_object_ref"
    assert link["evidence_class"] == "TENANT_DECLARED"
    assert link["status"] != "linked"


# --- verified wallet scope from wallet-signature proofs ----------------------


class _Links:
    def __init__(self, links=None, *, broken: bool = False) -> None:
        self.links = links or []
        self.broken = broken

    async def list_links(self, tenant_id, *, venue=None, subject_id=None, active_only=True):
        if self.broken:
            raise RuntimeError("link store down")
        return [link for link in self.links if link.venue == venue]


class _Evidence:
    def __init__(self, rows) -> None:
        self.rows = rows

    async def get_for_tenant(self, tenant_id, evidence_id):
        return self.rows.get((tenant_id, evidence_id))


def _wallet_proof(tenant_id: str, wallet: str, *, subject: str = "person-1", status: str = "active",
                  evidence_status: str = "active", evidence_subject: str = "person-1",
                  evidence_wallet: str = ""):
    from identity.identity.hashing import encrypt_wallet_subject_binding, hash_wallet
    from value.derivatives.account_links import LinkMethod, LinkStatus, VenueAccountLink

    link = VenueAccountLink(
        link_id="vl_1", tenant_id=tenant_id, subject_id=subject, venue="polymarket", account_ref=wallet,
        method=LinkMethod.WALLET_PROOF, consent_receipt_id="cr_1", status=LinkStatus(status),
        chain_namespace="eip155", proof_evidence_id="ev_1",
    )
    evidence = {(tenant_id, "ev_1"): {
        "evidence_type": "wallet_ownership_verified", "status": evidence_status,
        "identifier_hash": hash_wallet(evidence_wallet or wallet, "eip155"),
        "subject_hint_ciphertext": encrypt_wallet_subject_binding(evidence_subject, tenant_id),
    }}
    return link, evidence


async def _ingest_claude_trade(service, tenant_id):
    trade = PM["trades"]["data"][0]
    t0 = datetime.fromtimestamp(trade["timestamp"], tz=timezone.utc)

    async def mcp(name, arguments):
        reply = await handle_jsonrpc(service, tenant_id, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        assert reply["result"]["isError"] is False, reply
        return reply["result"]["structuredContent"]

    task = await mcp("aether_register_task", {
        "agent_platform": "anthropic_claude", "agent_ref": "claude_trader_1", "principal_ref": "alice",
        "description": "Buy the BTC down contract"})
    await mcp("aether_report_tool_call", {
        "correlation_token": task["correlation_token"], "agent_platform": "anthropic_claude",
        "call_id": "call_pm_1", "tool_name": "polymarket.place_order", "input": {"side": "BUY"},
        "output": {"status": "matched", "transactionHash": trade["transaction_hash"]},
        "occurred_at": (t0 - timedelta(seconds=2)).isoformat()})
    result = await service.ingest_record(tenant_id, "polymarket", "trade", trade)
    return next(l for l in result[0]["links"]
                if l["other_observation_id"] == "aether_mcp:tool_call:anthropic_claude:call_pm_1")


@pytest.mark.asyncio
async def test_a_wallet_signature_proof_makes_the_venue_join_deterministic(correlation) -> None:
    from actions.agent_correlation.bindings import BindingResolver

    service, tenant_id = correlation
    wallet = PM["trades"]["data"][0]["proxy_wallet"].lower()
    link, evidence = _wallet_proof(tenant_id, wallet)
    service.resolver = BindingResolver(declared=service.bindings, venue_links=_Links([link]),
                                       evidence=_Evidence(evidence))
    found = await service.resolver.verified_accounts(tenant_id)
    assert found[("polymarket", "live", wallet)].verification_ref == "venue_account_link:vl_1"
    described = (await service.resolver.resolve(tenant_id)).describe()
    assert {"provider_family": "polymarket", "source_account_realm": "live", "verified": True,
            "binding_source": "wallet_proof"} in described

    link_row = await _ingest_claude_trade(service, tenant_id)
    assert link_row["key_kind"] == "shared_object_ref"
    assert link_row["evidence_class"] == "DETERMINISTIC_BINDING"
    assert link_row["status"] == "linked"


@pytest.mark.parametrize("kwargs", [
    {"status": "revoked"},
    {"evidence_status": "revoked"},
    {"evidence_subject": "someone-else"},
    {"evidence_wallet": "0x" + "9" * 40},
])
def test_a_proof_that_no_longer_holds_verifies_nothing(kwargs) -> None:
    from actions.agent_correlation.bindings import BindingResolver

    wallet = "0x" + "4" * 40
    link, evidence = _wallet_proof("t-proof", wallet, **kwargs)
    resolver = BindingResolver(venue_links=_Links([link]), evidence=_Evidence(evidence))
    assert asyncio.run(resolver.wallet_proven_accounts("t-proof")) == {}


def test_an_unreadable_link_store_verifies_nothing() -> None:
    from actions.agent_correlation.bindings import BindingResolver

    resolver = BindingResolver(venue_links=_Links(broken=True), evidence=_Evidence({}))
    assert asyncio.run(resolver.wallet_proven_accounts("t-proof")) == {}
