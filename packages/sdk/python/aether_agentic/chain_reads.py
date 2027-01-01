"""Read a monitored address locally. Store amounts and opaque references, never raw addresses."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.settings import settings

# Native USDC contracts only. Bridged assets are distinct.
EVM = {
    "ethereum": (1, "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"),
    "base": (8453, "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"),
    "arbitrum": (42161, "0xaf88d065e77c8cc2239327c5edb3a432268e5831"),
    "optimism": (10, "0x0b2c639c533813f4aa9d7837caf62653d097ff85"),
    "polygon": (137, "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359"),
}
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def chain_plan(network: str, alias: str):
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", alias):
        raise ValueError("expected a local environment prefix")
    if network in EVM:
        provider, asset, unit = "evm_rpc", "USDC", "USDC"
    elif network == "bitcoin":
        provider, asset, unit = "esplora", "BTC", "satoshi"
    elif network == "solana":
        provider, asset, unit = "solana_rpc", "SOL", "lamport"
    else:
        raise ValueError("unknown chain")
    feed = dict(provider=provider, integration_id=f"{network}-{alias}-v1", server_name="chain-reader",
                tool_name="wallet_history", category="blockchain", activity="transfer" if network in EVM else "balance_delta",
                dimensions={"network": network, "instrument": asset}, rows="", timestamp="/time",
                id_paths=["/event", "/block"], correlation_namespace=network+"-event-v1", correlation_paths=["/event"],
                metrics={"net_flow": "/delta", "block_height" if network != "solana" else "slot": "/height"},
                metric_units={"net_flow": unit, "block_height" if network != "solana" else "slot": "count"},
                stage_path="/stage", stages={"confirmed": "confirmed", "removed": "removed"})
    return {network: dict(reader="chain", env=alias, feed=feed)}


async def _json(client, method, url, **kwargs):
    async with client.stream(method, url, **kwargs) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > 8_388_608:
                raise ValueError("narrow chain response")
    return json.loads(body)


async def _evm(rpc, network, address, start, end, window):
    chain, token = EVM[network]
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", address) or int(await rpc("eth_chainId", []), 16) != chain:
        raise ValueError("check address and network")
    topic = "0x" + address[2:].lower().zfill(64)
    finalized = await rpc("eth_getBlockByNumber", ["finalized", False])
    tip = int(finalized["number"], 16)
    cache = {tip: finalized}

    async def block(n):
        if n not in cache:
            cache[n] = await rpc("eth_getBlockByNumber", [hex(n), False])
        value = cache[n]
        if int(value["number"], 16) != n:
            raise ValueError("wrong block response")
        return value

    async def boundary(at):
        """The first block at or after a time. Guess from the block rate, so a node is asked a few times, not dozens."""
        async def seconds(n):
            return int((await block(n))["timestamp"], 16)

        # The answer is above lo and at most hi. Step back from the tip: many nodes refuse very old blocks.
        target, hi, high, stride = at.timestamp(), tip, await seconds(tip), 64
        while True:
            lo = max(-1, hi-stride)
            if lo < 0:
                break
            low = await seconds(lo)
            if low < target:
                break
            stride = max(stride*2, int((low-target) * (hi-lo) / max(high-low, 1) * 1.02) + 2)
            hi, high = lo, low
        halve = lo < 0
        while hi-lo > 1:
            mid = (lo+hi)//2 if halve else lo + int((target-low) * (hi-lo) / max(high-low, 1))
            mid = min(max(mid, lo+1), hi-1)
            if (found := await seconds(mid)) < target:
                lo, low = mid, found
            else:
                hi, high = mid, found
            halve = lo < 0 or not halve
        return hi

    if window:
        if int(finalized["timestamp"], 16) < window[1].timestamp():
            raise ValueError("window has not finalized")
        start, end = await boundary(window[0]), await boundary(window[1])-1
        if end < start:
            return []
    else:
        end = tip if end is None else end
        start = max(0, end-49) if start is None else start
    if not 0 <= start <= end <= tip or end-start >= 2000:
        raise ValueError("narrow the window to 1–2000 finalized blocks")
    events = {}
    for direction in (1, 2):
        topics = [TRANSFER, None, None]
        topics[direction] = topic
        logs = await rpc("eth_getLogs", [{"address": token, "topics": topics, "fromBlock": hex(start),
                                         "toBlock": hex(end)}])
        if not isinstance(logs, list) or len(logs) > 100:
            raise ValueError("narrow transfer history")
        for log in logs:
            fields = [v.lower() for v in log["topics"]]
            tx, block_hash = log["transactionHash"].lower(), log["blockHash"].lower()
            height = int(log["blockNumber"], 16)
            if (not start <= height <= end or log["address"].lower() != token or len(fields) != 3
                    or fields[0] != TRANSFER or fields[direction] != topic
                    or not all(re.fullmatch("0x[0-9a-f]{64}", v) for v in (*fields, tx, block_hash))
                    or not re.fullmatch("0x[0-9a-fA-F]{64}", log["data"])
                    or log.get("removed", False) is not False):
                raise ValueError("invalid or removed transfer")
            header = await block(height)
            if header["hash"].lower() != block_hash:
                raise ValueError("transfer block changed")
            event = tx + ":" + str(int(log["logIndex"], 16))
            value = int(log["data"], 16) * ((fields[2] == topic) - (fields[1] == topic))
            delta = ("-" if value < 0 else "") + f"{abs(value)//1000000}.{abs(value)%1000000:06}"
            row = dict(event=event, height=height, block=block_hash, delta=delta,
                       stage="confirmed", time=int(header["timestamp"], 16))
            if event in events and (fields[1] != fields[2] or events[event] != row):
                raise ValueError("inconsistent transfer identity")
            events[event] = row
    return list(events.values())


async def _solana(rpc, address, window):
    if not re.fullmatch("[1-9A-HJ-NP-Za-km-z]{32,44}", address):
        raise ValueError("invalid Solana address")
    if await rpc("getGenesisHash", []) != "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d":
        raise ValueError("expected Solana mainnet")
    if window:
        tip = await rpc("getSlot", [{"commitment": "finalized"}])
        if await rpc("getBlockTime", [tip]) < window[1].timestamp():
            raise ValueError("wait for finalized slot")
    # Signatures come newest first, so an older window passes over all the later ones.
    result, before, size = [], None, 1000 if window else 100
    for _ in range(10):
        opts = {"commitment": "finalized", "limit": size}
        if before:
            opts["before"] = before
        page = await rpc("getSignaturesForAddress", [address, opts])
        for sig in page:
            if sig["confirmationStatus"] != "finalized" or type(sig["blockTime"]) is not int:
                raise ValueError("incomplete finalized history")
            if window and sig["blockTime"] < window[0].timestamp():
                return result
            if window and sig["blockTime"] >= window[1].timestamp():
                continue
            tx = await rpc("getTransaction", [sig["signature"], {"commitment": "finalized",
                           "encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}])
            if (tx["slot"] != sig["slot"] or tx["blockTime"] != sig["blockTime"]
                    or tx["transaction"]["signatures"][0] != sig["signature"]):
                raise ValueError("unexpected Solana transaction")
            index = [a["pubkey"] for a in tx["transaction"]["message"]["accountKeys"]].index(address)
            meta = tx["meta"]
            delta = meta["postBalances"][index] - meta["preBalances"][index]
            result.append(dict(event=sig["signature"], block=tx["slot"], height=tx["slot"], delta=delta,
                               time=sig["blockTime"], stage="confirmed"))
            if len(result) > 100:
                raise ValueError("narrow Solana window")
        if len(page) < size or not window:
            return result
        before = page[-1]["signature"]
    raise ValueError("Solana page limit")


async def _bitcoin(get, address, window):
    if not re.fullmatch(r"(?:bc1|[13])[A-Za-z0-9]{22,87}", address):
        raise ValueError("invalid bitcoin address")
    if await get("/block-height/0") != "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f":
        raise ValueError("expected Bitcoin mainnet")
    tip = int(await get("/blocks/tip/height"))
    if window:
        stable = await get("/block-height/" + str(tip-5))
        if not re.fullmatch("[0-9a-f]{64}", stable):
            raise ValueError("invalid block")
        if (await get("/block/"+stable))["timestamp"] < window[1].timestamp():
            raise ValueError("window needs six confirmations")
    result, cursor = [], ""
    # Bitcoin timestamps are not strictly ordered. Scan to exhaustion for historical windows.
    for _ in range(10):
        page = await get(f"/address/{address}/txs/chain{cursor}")
        for tx in page:
            status = tx["status"]
            if not status["confirmed"] or not re.fullmatch("[0-9a-f]{64}", tx["txid"]):
                raise ValueError("unconfirmed bitcoin transaction")
            if window and not window[0].timestamp() <= status["block_time"] < window[1].timestamp():
                continue
            if tip-status["block_height"] < 5:
                if window:
                    raise ValueError("wait for six confirmations")
                continue
            incoming = sum(v["value"] for v in tx["vout"] if v.get("scriptpubkey_address") == address)
            spent = sum(v["prevout"]["value"] for v in tx["vin"]
                        if not v["is_coinbase"] and v["prevout"].get("scriptpubkey_address") == address)
            result.append(dict(event=tx["txid"], block=status["block_hash"], height=status["block_height"],
                               time=status["block_time"], delta=incoming-spent, stage="confirmed"))
        if len(page) < 25 or not window:
            return result
        cursor = "/" + page[-1]["txid"]
    raise ValueError("Bitcoin history exceeds 250 transactions")


async def chain_history(case, scope, window=None):
    import httpx

    feed = MCPFeed(**case["feed"])
    network, prefix = feed.dimensions["network"], case["env"]
    expected = chain_plan(network, prefix)[network]["feed"]
    if {k:v for k,v in case["feed"].items() if k not in ("subject_alias", "role_paths")} != expected:
        raise ValueError("use the reviewed chain mapping")
    address, url = settings[prefix+"_WALLET"], settings[prefix+"_URL"]
    if not url.startswith("https://"):
        raise ValueError("use a trusted HTTPS node")
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=settings.get("AETHER_CHAIN_TRUST_ENV") == "1") as client:
        async def rpc(method, params):
            data = await _json(client, "POST", url, json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
            if data.get("id") != 1 or data.get("error") or data.get("result") is None:
                raise ValueError("incomplete RPC response")
            return data["result"]

        async def get(path):
            if path.startswith("/block-height/"):
                async with client.stream("GET", url.rstrip("/") + path) as response:
                    response.raise_for_status()
                    digest = ""
                    async for part in response.aiter_text():
                        digest += part
                        if len(digest) > 128:
                            raise ValueError("invalid block hash")
                    return digest.strip()
            return await _json(client, "GET", url.rstrip("/") + path)

        if network == "bitcoin":
            rows = await _bitcoin(get, address, window)
        elif network == "solana":
            rows = await _solana(rpc, address, window)
        else:
            rows = await _evm(rpc, network, address, case.get("from_block"), case.get("to_block"), window)
    if len(rows) > 100 or len({row["event"] for row in rows}) != len(rows):
        raise ValueError("oversized or overlapping chain response")
    return feed.map_page(rows, channel="rpc" if network != "bitcoin" else "rest", **scope)
