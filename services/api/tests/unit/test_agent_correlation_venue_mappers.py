"""WO-13: Hyperliquid and Polymarket fills as system-of-record observations.

A fill is named by its transaction hash (and, on Hyperliquid, its order ID)
inside the tenant's wallet for that venue. The wallet is an actor reference:
which wallet traded, never who holds its keys.
"""

from __future__ import annotations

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
    assert obs.observation_id == f"hyperliquid:fill:{fill['tid']}"
    assert obs.actor_refs == (f"wallet:{wallet}",)
    assert obs.occurred_at == datetime.fromtimestamp(fill["time"] / 1000, tz=timezone.utc)
    refs = {(r.object_type, r.object_id, r.source_account_key, r.source_account_realm) for r in obs.object_refs}
    assert refs == {("order", str(fill["oid"]), wallet, "live"),
                    ("transaction", fill["hash"].lower(), wallet, "live")}


def test_hyperliquid_testnet_fills_are_the_test_realm() -> None:
    fill = {**HL["user_fills_by_time"][0], "user": HL["account_ref"], "network": "testnet"}
    (obs,) = map_record("hyperliquid", "fill", CTX, fill)
    assert {r.source_account_realm for r in obs.object_refs} == {"test"}


def test_polymarket_trade_is_named_by_transaction_in_its_proxy_wallet() -> None:
    trade = PM["trades"]["data"][0]
    (obs,) = map_record("polymarket", "trade", CTX, trade)
    wallet = trade["proxy_wallet"].lower()
    assert obs.source_role == "system_of_record"
    assert obs.observation_id.startswith(f"polymarket:trade:{trade['transaction_hash']}:")
    assert obs.actor_refs == (f"wallet:{wallet}",)
    (ref,) = obs.object_refs
    assert (ref.object_type, ref.object_id, ref.source_account_key) == (
        "transaction", trade["transaction_hash"].lower(), wallet)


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
