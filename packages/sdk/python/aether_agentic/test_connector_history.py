import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from aether_agentic.account_reads import account_plan
from aether_agentic.chain_reads import EVM, TRANSFER, _bitcoin, _evm, _solana, chain_plan
from aether_agentic.feed_sync import connector_status, sync_windows
from aether_agentic.feed_workflows import graph_preview, instant, read_source
from aether_agentic.mcp_feed import MCPFeed

ROOT = Path(__file__).parents[1] / "examples/mcp"
NOW = datetime.now(timezone.utc) - timedelta(minutes=5)
MS = int(NOW.timestamp()*1000)


@pytest.mark.parametrize("venue,symbol,host,data,fee", [
    ("alpaca", "AAPL", "api.alpaca.markets", [
        dict(activity_type="FILL", transaction_time=NOW.isoformat(), id="a", qty="1.1", price="42",
             symbol="AAPL", side="buy")], None),
    ("binance", "ETHUSDT", "api.binance.com", [
        dict(id=17, symbol="ETHUSDT", qty="1.1", time=MS, price="42", isBuyer=True,
             commission="0.5", commissionAsset="BNB")], "BNB"),
    ("okx", "ETH-USDT", "www.okx.com", dict(code="0", data=[
        dict(instType="SPOT", instId="ETH-USDT", fillTime=MS, fillSz="1.1", fillPx="42", side="buy",
             tradeId=9, fee="-0.5", feeCcy="ETH")]), "ETH"),
    ("bybit", "ETHUSDT", "api.bybit.com", dict(retCode=0, result=dict(category="linear", list=[
        dict(execId="9", execTime=str(MS), symbol="ETHUSDT", execQty="1.1", execPrice="42",
             side="Buy", execType="Trade", execFee="0.5")])), None),
    ("hyperliquid", "ETH", "api.hyperliquid.xyz", [
        dict(tid=33, coin="ETH", time=MS, side="B", sz="1.1", px="42", closedPnl="0",
             fee="0.5", feeToken="USDC")], "USDC"),
])
def test_private_venue(monkeypatch, venue, symbol, host, data, fee):
    for suffix in ("API_KEY", "API_SECRET", "PASSPHRASE"):
        monkeypatch.setenv(venue.upper()+"_"+suffix, "local-test-secret")
    monkeypatch.setenv("HYPERLIQUID_USER", "0x"+"1"*40)
    case = account_plan({}, venue, symbol)[venue]
    calls = []

    async def send(client, request, *, stream):
        assert stream and not client.follow_redirects and request.url.host == host
        if venue == "hyperliquid":
            assert json.loads(request.content)["type"] == "userFillsByTime"
        else:
            assert request.method == "GET" and "local-test-secret" in str(request.headers)
        calls.append(1)
        return httpx.Response(200, request=request, json=data)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    row, = asyncio.run(graph_preview(venue, case, base=ROOT))
    assert len(calls) == 1 and row["stage"] == "filled" and not row["public_sample"]
    assert row["metrics"]["quantity"] == "1.1" and row["metrics"]["side_sign"] == "1"
    assert row["metric_units"].get("trading_commission") == fee
    if venue == "hyperliquid":
        assert row["metric_units"]["realized_pnl"] == "USDC"
    if venue != "alpaca":
        assert row["metrics"]["trading_commission"] == "0.5"
    assert "local-test-secret" not in str(row) and "1"*40 not in str(row)


@pytest.mark.parametrize("network", list(EVM))
def test_transfer_direction_and_finality(network):
    address = "0x"+"a"*40
    topic = "0x"+"0"*24+address[2:]
    block = dict(number="0x7", timestamp="0x68000000", hash="0x"+"1"*64)
    chain, token = EVM[network]
    log = dict(address=token, topics=[TRANSFER,topic,"0x"+"0"*64], data="0x"+hex(1450011)[2:].zfill(64),
               blockNumber="0x7", blockHash=block["hash"], logIndex="0x4", transactionHash="0x"+"f"*64)

    async def rpc(method, params):
        if method == "eth_chainId":
            return hex(chain)
        if method == "eth_getBlockByNumber":
            return block
        assert method == "eth_getLogs" and params[0]["address"] == token
        return [log] if params[0]["topics"][1] else []

    rows = asyncio.run(_evm(rpc, network, address, 5, 7, None))
    feed = MCPFeed(**chain_plan(network, "MY")[network]["feed"])
    report, = feed.map_page(rows, tenant_id="t")
    assert report["metrics"]["net_flow"] == "-1.450011" and address not in str(report)
    log["removed"] = True
    with pytest.raises(ValueError, match="removed"):
        asyncio.run(_evm(rpc, network, address, 5, 7, None))
    with pytest.raises(ValueError, match="finalized"):
        asyncio.run(_evm(rpc, network, address, 5, 8, None))


def test_bitcoin_change_and_confirmations():
    address = "1"+"2"*33

    async def get(path):
        if path == "/block-height/0":
            return "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"
        if path == "/blocks/tip/height":
            return 105
        return [dict(txid=str(i)*64, status=dict(confirmed=True, block_height=100+i,
                     block_time=MS//1000, block_hash="b"*64),
                     vin=[dict(is_coinbase=False, prevout=dict(scriptpubkey_address=address, value=300))],
                     vout=[dict(scriptpubkey_address=address, value=50)]) for i in (0, 1)]

    row, = asyncio.run(_bitcoin(get, address, None))
    assert row["delta"] == -250


def test_solana_account_index_and_finalized_signature():
    address = "1"*32

    async def rpc(method, params):
        if method == "getGenesisHash":
            return "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"
        assert params[-1]["commitment"] == "finalized"
        if method == "getSignaturesForAddress":
            return [dict(signature="ref", slot=6, confirmationStatus="finalized", blockTime=MS//1000)]
        return dict(slot=6, blockTime=MS//1000, transaction=dict(signatures=["ref"], message=dict(
                    accountKeys=[dict(pubkey="other"), dict(pubkey=address)])),
                    meta=dict(preBalances=[20, 1], postBalances=[8, 12]))

    row, = asyncio.run(_solana(rpc, address, None))
    assert row["delta"] == 11


def test_solana_window_behind_many_later_transactions_is_reached():
    address, newer, asked = "1"*32, 2500, []

    async def rpc(method, params):
        if method == "getGenesisHash":
            return "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"
        if method == "getSlot":
            return 9000
        if method == "getBlockTime":
            return MS//1000 + newer
        if method == "getSignaturesForAddress":
            first = int(params[1]["before"]) + 1 if "before" in params[1] else 0
            asked.append(params[1]["limit"])
            return [dict(signature=str(i), slot=i, confirmationStatus="finalized", blockTime=MS//1000 + newer - i)
                    for i in range(first, min(first + params[1]["limit"], newer + 50))]
        i = int(params[0])
        return dict(slot=i, blockTime=MS//1000 + newer - i, transaction=dict(signatures=[params[0]], message=dict(
                    accountKeys=[dict(pubkey=address)])), meta=dict(preBalances=[1], postBalances=[2]))

    start = datetime.fromtimestamp(MS//1000, timezone.utc)
    rows = asyncio.run(_solana(rpc, address, (start, start + timedelta(seconds=10))))
    assert [row["event"] for row in rows] == [str(i) for i in range(newer - 9, newer + 1)] and asked == [1000] * 3


def test_rest_never_follows_next_link_or_forwards_secrets(monkeypatch):
    case = json.loads((ROOT/"sample.plan.json").read_text())["custom"]
    case.update(reader="rest", env="TEST")
    case["feed"].update(next_cursor="/next", cursor_arg="after")
    monkeypatch.setenv("TEST_URL", "https://example.test/resource")
    monkeypatch.setenv("TEST_TOKEN", "dummy")
    calls = []

    async def send(client, request, **kwargs):
        calls.append(request)
        assert request.url.host == "example.test" and not client.follow_redirects
        assert request.headers["Authorization"] == "Bearer dummy"
        data = json.loads((ROOT/"sample-fills.json").read_text())
        data["result"]["fills"][0]["execution"] = len(calls)
        data["next"] = "https://foreign.test" if len(calls) == 1 else None
        return httpx.Response(200, request=request, json=data)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    rows = asyncio.run(graph_preview("custom", case, base=ROOT))
    assert len(rows) == 2 and calls[1].url.params["after"] == "https://foreign.test"
    assert "dummy" not in str(rows)
    monkeypatch.setenv("TEST_URL", "http://example.test/resource")
    with pytest.raises(ValueError):
        asyncio.run(graph_preview("custom", case, base=ROOT))


def test_history_detects_gaps_corrections_late_arrivals_and_pause(tmp_path):
    cases = json.loads((ROOT/"sample.plan.json").read_text())
    file = tmp_path/"sample-fills.json"
    state = tmp_path/"history.db"
    data = json.loads((ROOT/file.name).read_text())
    rows = data["result"]["fills"]
    rows[0]["at"] = "2026-06-01T12:45:00Z"
    start = instant("2026-06-01T12:00:00Z")
    calls = []

    async def collect(name, case, window, batch):
        calls.append(len(batch))
        return True

    def run(hours=2, recheck=False):
        file.write_text(json.dumps(data))
        summary, = asyncio.run(sync_windows(state, cases, collect, base=tmp_path, start=start,
                               stop=start+timedelta(hours=hours), hours=1, overlap_seconds=1800,
                               tenant="test", destination=None, audit=True, recheck=recheck))
        return summary["state"]

    assert run(1) == "current"
    connector_status(state, cases, pause="custom")
    assert run() == "paused" and calls == [1]
    connector_status(state, cases, resume="custom")
    row = rows.pop()
    assert run() == "missing_record"
    rows.append(dict(row, size="1.0"))
    assert run() == "changed_record" and calls == [1]
    assert connector_status(state, cases)[0]["failures"] == 2
    rows[:] = [row, dict(row, execution="late")]
    assert run() == "current"
    health, = connector_status(state, cases)
    assert health["late"] == 1 and health["failures"] == 0 and calls == [1, 2, 0]
    assert b"synthetic-17" not in state.read_bytes()

    with pytest.raises(ValueError):
        connector_status(state, {"custom": {"reader": "different"}}, pause="custom")
    rows.append(dict(row, execution="new", at="2026-06-01T13:01:00Z"))
    assert run() == "current" and len(calls) == 3
    assert run(recheck=True) == "current" and calls[-1] == 1
    assert connector_status(state, cases)[0]["late"] == 2
    rows.pop()
    assert run(recheck=True) == "missing_record" and len(calls) == 4


@pytest.mark.parametrize("expectation", [{"require_nonempty": True}, {"expected_counts": {}}, {"expected_counts": 3}])
def test_window_control_fails_closed(tmp_path, expectation):
    cases = json.loads((ROOT/"sample.plan.json").read_text())
    cases["custom"].update(expectation)
    start = instant("2020-01-01T00:00:00Z")
    summary, = asyncio.run(sync_windows(tmp_path/"state.db", cases, None, base=ROOT, start=start,
                           stop=start+timedelta(hours=1), hours=1, tenant="test", destination=None, audit=True))
    assert summary["state"] == ("unexpected_empty" if "require_nonempty" in expectation else "count_mismatch")
    assert summary["completed_windows"] == 0


def test_the_guide_states_the_limits_the_readers_have():
    import re

    from aether_agentic.catalog import reader_catalog
    from aether_agentic.position_reads import BALANCES, POSITIONS
    from aether_agentic.venue_reads import VENUES

    guide = (Path(__file__).parents[4] / "docs/product/public/developers/mcp-feeds.md").read_text()
    text = " ".join(guide.split())
    kinds = [item["kind"] for item in reader_catalog()]
    assert f"{kinds.count('public_snapshot')} public reads" in text
    assert f"{kinds.count('account_history')} experimental account history readers" in text
    assert kinds.count("chain_history") == 7 and "seven blockchain readers" in text
    assert kinds.count("public_stream") == 4 and "three live trade streams and one liquidation stream" in text
    assert len({*POSITIONS, *BALANCES}) == 10 and "account snapshots for ten venues" in text
    for name, venues in (("positions", POSITIONS), ("balances", BALANCES)):
        row, = re.findall(rf"^\| `{name}` \| (.+) \|$", guide, re.M)
        assert sorted(part.strip().lower() for part in re.split(r",| and ", row)) == sorted(venues)
    # One BTC and one ETH market, SOL on the public accounts, and three listed shares.
    for venue, markets in VENUES.items():
        expected = ({"AAPL", "MSFT", "SPY"} if venue == "alpaca" else {"BTC", "ETH", "SOL"}
                    if venue in {"hyperliquid", "dydx", "lighter", "gmx"} else {"BTC", "ETH"})
        assert {name.split("-")[0] for name in markets.values()} == expected, venue
    assert "reject windows over 100 records or ten pages" in text


@pytest.mark.parametrize(("pages", "per_page", "outcome"), [
    (10, 10, 100), (11, 1, "ten pages"), (3, 50, "100 records"),
])
def test_an_account_window_ends_at_ten_pages_or_a_hundred_records(monkeypatch, pages, per_page, outcome):
    """Too much history is refused whole. A cut window would look complete."""
    monkeypatch.setenv("BYBIT_API_KEY", "k")
    monkeypatch.setenv("BYBIT_API_SECRET", "s")
    case = account_plan({}, "bybit", "ETHUSDT")["bybit"]
    asked = []

    async def send(client, request, *, stream):
        page = len(asked)
        asked.append(request)
        fills = [dict(execId=f"{page}-{n}", execTime=str(MS - n), symbol="ETHUSDT", execQty="1", execPrice="42",
                      side="Buy", execType="Trade", execFee="0") for n in range(per_page)]
        return httpx.Response(200, request=request, json=dict(retCode=0, result=dict(
            category="linear", list=fills, nextPageCursor=f"p{page}" if page + 1 < pages else "")))

    monkeypatch.setattr(httpx.AsyncClient, "send", send)

    async def read():
        window = NOW - timedelta(hours=1), NOW + timedelta(seconds=1)
        return [row async for row in read_source(case, tenant_id="t", window=window)]

    if isinstance(outcome, int):
        assert len(asyncio.run(read())) == outcome and len(asked) == pages
    else:
        with pytest.raises(ValueError, match=outcome):
            asyncio.run(read())
