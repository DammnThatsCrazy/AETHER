"""Bounded WebSocket captures and a resumable follower. No order or signing messages."""
from __future__ import annotations

import asyncio
import json
import re
from collections import OrderedDict
from decimal import Decimal

from aether_agentic.assets import resolve_market
from aether_agentic.http_reads import RateLimited, auth_headers, authorize, https_target
from aether_agentic.mcp_feed import MCPFeed, _key, _read
from aether_agentic.settings import settings

MAX_MESSAGE = 1_048_576
_SECRET = re.compile(r"password|secret|passphrase|private_?key|api_?key|signature|bearer|mnemonic", re.I)
_ACTIONS = {"subscribe", "sub", "eth_subscribe", "public/subscribe", "private/subscribe"}


class StreamGap(ValueError):
    """The source skipped a contiguous sequence value."""


def _coinbase(symbol):
    return {"type": "subscribe", "product_ids": [symbol], "channels": ["matches"]}


def _kraken(symbol):
    return {"method": "subscribe", "params": {"channel": "trade", "symbol": [symbol], "snapshot": False}}


def _hyperliquid(symbol):
    return {"method": "subscribe", "subscription": {"type": "trades", "coin": symbol}}


def _bybit(symbol):
    return {"op": "subscribe", "args": [f"allLiquidation.{symbol}"]}


# Fixed public streams. None identifies an account.
STREAMS = {
    "coinbase": ("wss://ws-feed.exchange.coinbase.com", _coinbase, {"/type": ["match", "last_match"]}, "/trade_id"),
    "kraken": ("wss://ws.kraken.com/v2", _kraken, {"/channel": ["trade"], "/type": ["update", "snapshot"]}, "/trade_id"),
    "hyperliquid": ("wss://api.hyperliquid.xyz/ws", _hyperliquid, {"/channel": ["trades"]}, None),
    # Forced closures. The venue reports the bankruptcy price, not the price of each fill.
    "bybit_liquidations": ("wss://stream.bybit.com/v5/public/linear", _bybit, {"/type": ["snapshot"]}, None),
}


def _market(venue, symbol):
    if venue == "hyperliquid":
        return resolve_market(venue, symbol, "perp")
    if venue == "bybit_liquidations":
        return resolve_market("bybit", symbol, "perp")
    return resolve_market("coinbase", symbol.replace("/", "-"))


def stream_plan(venue: str, symbol: str) -> dict:
    """A public trade or liquidation capture. The accounts behind it stay unknown."""
    if venue not in STREAMS or not (market := _market(venue, symbol)):
        raise ValueError("choose a supported public stream and market")
    if venue == "bybit_liquidations":
        feed = {
            "provider": "bybit", "integration_id": "bybit-liquidations-v1", "server_name": "stream-reader",
            "tool_name": "public_liquidations", "category": "perpetuals", "activity": "liquidation",
            # The source gives no ID, so two identical liquidations in one millisecond count once.
            "rows": "/data", "shape": "list", "id_paths": ["/s", "/T", "/S", "/v", "/p"], "timestamp": "/T",
            "public_sample": True, "instrument_path": "/s", "instruments": {symbol: market["instrument"]},
            "metrics": {"quantity": "/v", "bankruptcy_price": "/p"},
            "metric_units": {"quantity": market["base"], "bankruptcy_price": market["quote"]}, "max_age_seconds": 300,
        }
        return {f"{venue}_stream": {"reader": "stream", "stream": venue, "symbol": symbol, "seconds": 60,
                                    "max_records": 50, "feed": feed}}
    paths = {"coinbase": ("", "object", "/product_id", "/trade_id", "/time", "/size", "/price"),
             "kraken": ("/data", "list", "/symbol", "/trade_id", "/timestamp", "/qty", "/price"),
             "hyperliquid": ("/data", "list", "/coin", "/tid", "/time", "/sz", "/px")}[venue]
    rows, shape, name, key, at, size, price = paths
    feed = {
        "provider": venue, "integration_id": f"{venue}-trades-v1", "server_name": "stream-reader",
        "tool_name": "public_trades", "category": "perpetuals" if venue == "hyperliquid" else "exchange",
        "activity": "market_trade", "rows": rows, "shape": shape, "id_paths": [name, key], "timestamp": at,
        "public_sample": True, "instrument_path": name, "instruments": {symbol: market["instrument"]},
        "metrics": {"quantity": size, "price": price},
        "metric_units": {"quantity": market["base"], "price": market["quote"]}, "max_age_seconds": 300,
    }
    return {f"{venue}_stream": {"reader": "stream", "stream": venue, "symbol": symbol, "seconds": 20,
                                "max_records": 50, "feed": feed}}


def _setup(case: dict):
    """Return the endpoint, headers and messages without opening a connection."""
    seconds, limit = case.get("seconds", 20), case.get("max_records", 50)
    if type(seconds) is not int or not 1 <= seconds <= 300 or type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("capture 1-300 seconds and 1-1000 records")
    feed = MCPFeed(**case["feed"])
    if "stream" in case:
        venue, symbol = case["stream"], case["symbol"]
        expected = stream_plan(venue, symbol)[f"{venue}_stream"]
        if case["feed"] != expected["feed"] or "env" in case or "subscribe" in case:
            raise ValueError("use the reviewed public stream mapping")
        url, subscribe, match, sequence = STREAMS[venue]
        return feed, url, {}, [subscribe(symbol)], match, sequence, seconds, limit
    url = https_target(case["env"], scheme="wss")
    subscribe, match, sequence = case["subscribe"], case["match"], case.get("sequence_path")
    # Subscription text comes from a reviewed plan. Credentials and actions never belong in it.
    actions = [subscribe[key] for key in ("method", "op", "type", "action", "event", "cmd")
               if key in subscribe] if isinstance(subscribe, dict) else []
    if (not actions or not all(isinstance(value, str) and value.lower() in _ACTIONS for value in actions)
            or _SECRET.search(json.dumps(subscribe))):
        raise ValueError("review the subscription message and keep credentials in the environment")
    if (not isinstance(match, dict) or not 1 <= len(match) <= 8
            or any(not isinstance(k, str) or not k.startswith("/") or not isinstance(v, list) or not v
                   for k, v in match.items())):
        raise ValueError("name the message fields that carry records")
    messages = [subscribe]
    if login := settings.get(case["env"] + "_LOGIN"):
        messages.insert(0, json.loads(login))
    return feed, url, auth_headers(case["env"], {}), messages, match, sequence, seconds, limit


def _matches(message, match) -> bool:
    for path, allowed in match.items():
        try:
            if _read(message, path) not in allowed:
                return False
        except ValueError:
            return False
    return True


def _failed(message) -> bool:
    return isinstance(message, dict) and (
        message.get("success") is False or message.get("channel") == "error" or message.get("type") == "error"
        or message.get("event") == "error" or bool(message.get("error")))


def _connect(url, headers):
    from websockets.asyncio.client import connect
    # The session's own proxy applies only when the operator allows it.
    proxy = True if settings.get("AETHER_STREAM_TRUST_ENV") == "1" else None
    return connect(url, additional_headers=headers, max_size=MAX_MESSAGE, open_timeout=15, close_timeout=5, proxy=proxy)


class _Reader:
    """Mapping, replay suppression and sequence checks shared by both modes."""

    def __init__(self, case, scope):
        self.feed, self.url, self.headers, self.messages, self.match, self.sequence, self.seconds, self.limit = _setup(case)
        self.scope, self.seen, self.last = scope, OrderedDict(), {}
        self.env = case.get("env")

    async def prepare(self):
        """Exchange OAuth credentials before each connection, because a long follow outlives one token."""
        if self.env and settings.get(self.env + "_OAUTH_URL"):
            import httpx
            async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
                self.headers = await authorize(client, self.env, {})

    async def open(self, socket):
        for message in self.messages:
            await socket.send(json.dumps(message))

    def rows(self, raw) -> tuple[list[dict], int]:
        """Return new observations and the number of missing sequence values."""
        if not isinstance(raw, str):
            raise ValueError("expected JSON text messages")
        message = json.loads(raw, parse_float=Decimal)
        if _failed(message):
            raise ValueError("stream subscription failed")
        if not _matches(message, self.match):
            return [], 0
        mapped, fresh, missing = self.feed.map_page(message, channel="sdk", **self.scope), [], 0
        source = _read(message, self.feed.rows)
        if self.feed.shape == "values":
            source = list(source.values())
        elif self.feed.shape == "object":
            source = [source]
        for row, original in zip(mapped, source):
            digest = json.dumps(row, sort_keys=True)
            if (old := self.seen.get(row["record_id"])) is not None:
                if old != digest:
                    raise ValueError("stream changed an earlier record")
                continue
            if self.sequence:
                value = _read(original, self.sequence)
                if type(value) is not int:
                    raise ValueError("expected an integer sequence")
                series = row["dimensions"].get("instrument", "")
                previous = self.last.get(series)
                if previous is not None and value > previous + 1:
                    missing += value - previous - 1
                self.last[series] = max(value, previous or value)
            self.seen[row["record_id"]] = digest
            if len(self.seen) > 20_000:
                self.seen.popitem(last=False)
            fresh.append(row)
        return fresh, missing


async def capture_stream(case, scope, *, connect=_connect) -> list[dict]:
    """Capture one bounded sample. A disconnect or sequence gap fails the whole sample."""
    reader, rows = _Reader(case, scope), []
    loop = asyncio.get_running_loop()
    await reader.prepare()
    async with connect(reader.url, reader.headers) as socket:
        await reader.open(socket)
        deadline = loop.time() + reader.seconds
        while len(rows) < reader.limit and (left := deadline - loop.time()) > 0:
            try:
                raw = await asyncio.wait_for(socket.recv(), left)
            except asyncio.TimeoutError:
                break
            fresh, missing = reader.rows(raw)
            if missing:
                raise StreamGap("stream skipped records")
            rows += fresh
    return rows[:reader.limit]


async def _token(reader) -> None:
    """Report a token endpoint that is briefly unavailable as a lost connection. A refusal stays an error."""
    if not reader.env or not settings.get(reader.env + "_OAUTH_URL"):
        return
    import httpx

    try:
        await reader.prepare()
    except (httpx.TransportError, RateLimited) as error:
        raise ConnectionError("token endpoint unavailable") from error
    except httpx.HTTPStatusError as error:
        if error.response.status_code < 500:
            raise
        raise ConnectionError("token endpoint unavailable") from error


async def follow_stream(case, scope, *, on_event=lambda event: None, connect=_connect, flush: float = 2.0,
                        max_reconnects: int = 20, sleep=asyncio.sleep, stable: float = 60.0):
    """Yield batches and reconnect with backoff. Gaps are reported, never filled in.

    A connection that stayed up for ``stable`` seconds starts the count of failures again.
    """
    from websockets.exceptions import WebSocketException

    reader, failures = _Reader(case, scope), 0
    loop = asyncio.get_running_loop()
    while True:
        batch, missing, opened = [], 0, None
        try:
            await _token(reader)
            async with connect(reader.url, reader.headers) as socket:
                await reader.open(socket)
                opened = loop.time()
                due = loop.time() + flush
                while True:
                    try:
                        raw = await asyncio.wait_for(socket.recv(), max(0.01, due - loop.time()))
                    except asyncio.TimeoutError:
                        raw = None
                    if raw is not None:
                        fresh, skipped = reader.rows(raw)
                        batch += fresh
                        missing += skipped
                        failures = 0 if fresh else failures
                    if len(batch) >= reader.limit or loop.time() >= due:
                        if missing:
                            on_event({"event": "sequence_gap", "missing": missing})
                        if batch:
                            yield batch
                        batch, missing, due = [], 0, loop.time() + flush
        except (OSError, WebSocketException, asyncio.TimeoutError) as error:
            if missing:
                on_event({"event": "sequence_gap", "missing": missing})
            if batch:
                yield batch
            if opened is not None and loop.time() - opened >= stable:
                failures = 0
            failures += 1
            on_event({"event": "disconnected", "error": type(error).__name__, "attempt": failures})
            if failures > max_reconnects:
                raise ValueError("stream unavailable") from None
            await sleep(min(60, 2 ** min(failures - 1, 6)))
