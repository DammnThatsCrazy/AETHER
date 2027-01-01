"""Small public reads that exercise the same mapper as MCP. None needs a credential.

These are explicitly bounded snapshots or recent windows, never historical
completeness claims. Endpoints and read arguments are fixed by the reader.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import re
from decimal import Decimal
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from aether_agentic.http_reads import ATTEMPTS, MAX_WAIT, _pause
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.settings import settings


@dataclass(frozen=True)
class PublicSource:
    url: str
    feed: MCPFeed


def _source(provider, url, activity, category, timestamp, metrics, dimensions, *, age, **kwargs):
    return PublicSource(url, MCPFeed(
        provider=provider, integration_id=f"{provider}-{activity}-v1", server_name=provider,
        tool_name=activity, category=category, activity=activity, rows=kwargs.pop("rows", ""),
        id_paths=kwargs.pop("id_paths", [timestamp]), timestamp=timestamp, metrics=metrics,
        dimensions=dimensions, public_sample=True, max_age_seconds=age, **kwargs,
    ))


PUBLIC_SOURCES = {
    "markets": _source(
        "coingecko", "https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids=bitcoin,ethereum",
        "markets", "market", "/last_updated",
        {"price": "/current_price", "market_cap": "/market_cap", "rank": "/market_cap_rank",
         "volume_24h": "/total_volume", "change_24h_pct": "/price_change_percentage_24h",
         "high_24h": "/high_24h", "low_24h": "/low_24h", "circulating_supply": "/circulating_supply"},
        {"currency": "USD"}, age=900, id_paths=["/id", "/last_updated"],
        instrument_path="/id", instruments={"bitcoin": "BTC", "ethereum": "ETH"},
    ),
    "spot": _source(
        "coinbase", "https://api.exchange.coinbase.com/products/ETH-USD/ticker",
        "ticker", "exchange", "/time",
        {"price": "/price", "best_bid": "/bid", "best_ask": "/ask", "last_size_eth": "/size",
         "volume_eth": "/volume"}, {"instrument": "ETH-USD", "currency": "USD"},
        age=300, shape="object", id_paths=["/trade_id", "/time"],
    ),
    "kraken": _source(
        "kraken", "https://api.kraken.com/0/public/Trades?pair=ETHUSD&count=1",
        "last_trade", "exchange", "/time", {"price": "/price", "size_eth": "/size"},
        {"instrument": "ETH-USD", "currency": "USD"}, age=300, id_paths=["/trade_id"],
    ),
    "binance": _source(
        "binance", "https://data-api.binance.vision/api/v3/ticker/24hr?symbol=ETHUSDT",
        "ticker", "exchange", "/closeTime",
        {"price": "/lastPrice", "bid": "/bidPrice", "ask": "/askPrice", "trades_24h": "/count"},
        {"instrument": "ETH-USDT", "currency": "USDT"}, shape="object", age=300,
    ),
    "bitstamp": _source(
        "bitstamp", "https://www.bitstamp.net/api/v2/ticker/ethusd/",
        "ticker", "exchange", "/timestamp",
        {"price": "/last", "bid": "/bid", "ask": "/ask", "volume_eth": "/volume", "vwap": "/vwap"},
        {"instrument": "ETH-USD", "currency": "USD"}, shape="object", age=300,
    ),
    "okx": _source(
        "okx", "https://www.okx.com/api/v5/market/ticker?instId=ETH-USDT",
        "ticker", "exchange", "/ts",
        {"price": "/last", "bid": "/bidPx", "ask": "/askPx", "volume_eth": "/vol24h"},
        {"instrument": "ETH-USDT", "currency": "USDT"}, rows="/data", age=300,
    ),
    "bitget": _source(
        "bitget", "https://api.bitget.com/api/v2/spot/market/tickers?symbol=ETHUSDT",
        "ticker", "exchange", "/ts",
        {"price": "/lastPr", "bid": "/bidPr", "ask": "/askPr", "volume_eth": "/baseVolume"},
        {"instrument": "ETH-USDT", "currency": "USDT"}, rows="/data", age=300,
    ),
    "kucoin": _source(
        "kucoin", "https://api.kucoin.com/api/v1/market/stats?symbol=ETH-USDT",
        "ticker", "exchange", "/time",
        {"price": "/last", "bid": "/buy", "ask": "/sell", "volume_eth": "/vol"},
        {"instrument": "ETH-USDT", "currency": "USDT"}, rows="/data", shape="object", age=300,
    ),
    "perpetual": _source(
        "deribit", "https://www.deribit.com/api/v2/public/ticker?instrument_name=ETH-PERPETUAL",
        "perpetual", "perpetuals", "/timestamp",
        {"mark_price": "/mark_price", "index_price": "/index_price", "open_interest_usd": "/open_interest",
         "funding_8h": "/funding_8h", "current_funding": "/current_funding",
         "volume_usd": "/stats/volume_usd", "high_24h": "/stats/high", "low_24h": "/stats/low"},
        {"instrument": "ETH-PERPETUAL", "currency": "USD"}, age=300, shape="object", rows="/result",
    ),
    "funding": _source(
        "hyperliquid", "https://api.hyperliquid.xyz/info", "funding", "perpetuals", "/time",
        {"funding_rate": "/fundingRate", "premium": "/premium"}, {"rail": "perpetuals"},
        age=7200, instrument_path="/coin", instruments={"ETH": "ETH-PERP"},
    ),
    "blocks": _source(
        "mempool", "https://mempool.space/api/blocks", "blocks", "blockchain", "/timestamp",
        {"height": "/height", "transactions": "/tx_count", "size_bytes": "/size", "weight": "/weight"},
        {"network": "bitcoin"}, age=7200, id_paths=["/id"],
    ),
    "liquidity": _source(
        "defillama", "https://api.llama.fi/v2/historicalChainTvl/Ethereum", "tvl", "defi", "/date",
        {"tvl_usd": "/tvl"}, {"network": "ethereum", "currency": "USD"}, age=172800,
    ),
    "stablecoins": _source(
        "defillama", "https://stablecoins.llama.fi/stablecoincharts/all", "supply", "payment", "/date",
        {"usd_pegged_circulating": "/totalCirculating/peggedUSD"},
        {"rail": "stablecoin", "currency": "USD"}, age=172800,
    ),
    "gemini": _source(
        "gemini", "https://api.gemini.com/v1/pubticker/ethusd", "ticker", "exchange", "/volume/timestamp",
        {"bid": "/bid", "ask": "/ask", "price": "/last", "volume_eth": "/volume/ETH"},
        {"instrument": "ETH-USD", "currency": "USD"}, shape="object", age=300,
    ),
    "cryptocom": _source(
        "crypto_com", "https://api.crypto.com/exchange/v1/public/get-tickers?instrument_name=ETH_USDT", "ticker", "exchange", "/t",
        {"bid": "/b", "ask": "/k", "price": "/a", "volume_eth": "/v"},
        {"instrument": "ETH-USDT", "currency": "USDT"}, rows="/result/data", age=300,
    ),
    "gate": _source(
        "gateio", "https://api.gateio.ws/api/v4/spot/tickers?currency_pair=ETH_USDT", "ticker_snapshot", "exchange", "/sample_time",
        {"bid": "/highest_bid", "ask": "/lowest_ask", "price": "/last", "volume_eth": "/base_volume"},
        {"instrument": "ETH-USDT", "currency": "USDT"}, age=300,
    ),
    "dydx": _source(
        "dydx", "https://indexer.dydx.trade/v4/candles/perpetualMarkets/ETH-USD?resolution=1HOUR&limit=3", "hourly_candle", "perpetuals", "/startedAt",
        {"open": "/open", "high": "/high", "low": "/low", "close": "/close",
         "trades": "/trades", "volume_usd": "/usdVolume", "initial_open_interest": "/startingOpenInterest"},
        {"instrument": "ETH-USD", "rail": "perpetuals", "currency": "USD"}, age=10800,
    ),
    "okx_funding": _source(
        "okx", "https://www.okx.com/api/v5/public/funding-rate?instId=ETH-USDT-SWAP", "funding", "perpetuals", "/ts",
        {"funding_rate": "/fundingRate", "interest_rate": "/interestRate"},
        {"instrument": "ETH-USDT-SWAP", "rail": "perpetuals"}, rows="/data", age=900,
    ),
    "solana": _source(
        "defillama", "https://api.llama.fi/v2/historicalChainTvl/Solana", "tvl", "defi", "/date",
        {"tvl_usd": "/tvl"}, {"network": "solana", "currency": "USD"}, age=172800,
        id_paths=["/network", "/date"],
    ),
    **{name: _source(
        "defillama", f"https://api.llama.fi/tvl/{slug}", "protocol_snapshot", "defi", "/sample_time",
        {"tvl_usd": "/value"}, {"instrument": slug, "currency": "USD"}, shape="object", age=86400,
        id_paths=["/slug", "/sample_time"],
    ) for name, slug in (("aave", "aave-v3"), ("morpho", "morpho-blue"),
                         ("uniswap", "uniswap-v3"), ("pendle", "pendle"))},
    "polymarket": _source(
        "polymarket", "https://gamma-api.polymarket.com/markets?active=true&closed=false&limit=3", "market_update", "market", "/updatedAt",
        {"volume": "/volume", "liquidity": "/liquidity"}, {}, age=86400, id_paths=["/id", "/updatedAt"],
    ),
    "kalshi": _source(
        "kalshi", "https://external-api.kalshi.com/trade-api/v2/markets?limit=3&status=open", "market_update", "market", "/updated_time",
        {"contracts": "/volume_fp", "open_interest": "/open_interest_fp", "price_usd": "/last_price_dollars"},
        {"currency": "USD"}, age=86400, id_paths=["/ticker", "/updated_time"],
    ),
    "sentiment": _source(
        "alternative_me", "https://api.alternative.me/fng/?limit=7", "sentiment", "market", "/timestamp",
        {"fear_greed_index": "/value"}, {"instrument": "BTC"}, age=172800, rows="/data",
    ),
    "fx": _source(
        "frankfurter", "https://api.frankfurter.dev/v1/latest?base=EUR&symbols=USD,GBP", "daily_fx", "market", "/day",
        {"usd_per_eur": "/rates/USD", "gbp_per_eur": "/rates/GBP"},
        {"instrument": "EUR"}, shape="object", age=345600,
    ),
    "advisories": _source(
        "github", "https://api.github.com/advisories?per_page=3", "security_advisory", "other", "/updated_at",
        {"severity_rank": "/rank"}, {}, age=604800, id_paths=["/ghsa_id", "/updated_at"],
    ),
}


def _read(build) -> bytes:
    """One bounded read. A short pause the provider asks for is waited out, a long one is reported."""
    limit = 16 * 1024 * 1024
    for attempt in range(ATTEMPTS):
        try:
            with urlopen(build(), timeout=20) as response:
                raw = response.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("public response exceeds size limit")
            return raw
        except HTTPError as error:
            error.close()
            wait = _pause(error, attempt)
            if error.code not in {429, 503} or attempt + 1 == ATTEMPTS or wait > MAX_WAIT:
                raise
        time.sleep(wait)
    raise AssertionError("unreachable")


def pull_public(name: str, *, tenant_id: str) -> list[dict[str, Any]]:
    """One snapshot, the returned Bitcoin blocks, 24 hours of funding or seven daily samples."""
    source = PUBLIC_SOURCES[name]
    body = None
    if name == "funding":
        body = json.dumps({"type": "fundingHistory", "coin": "ETH",
                           "startTime": int(time.time() - 86400) * 1000}).encode()

    def build() -> Request:
        request = Request(source.url, data=body, headers={
            "User-Agent": "Aether-observer/1.0", "Content-Type": "application/json",
        })
        if name == "advisories" and (token := settings.get("GITHUB_ADVISORIES_TOKEN")):
            # GitHub refuses or limits anonymous reads from shared addresses. Never sent after a redirect.
            request.add_unredirected_header("Authorization", "Bearer " + token)
        return request

    data = json.loads(_read(build), parse_float=Decimal)
    if name == "kraken":
        if data.get("error"):
            raise ValueError("Kraken returned an error")
        data = [{"price": r[0], "size": r[1], "time": r[2], "trade_id": r[6]}
                for r in data["result"]["XETHZUSD"]]
    if name == "dydx":
        # The most recent bar can still change. Keep only earlier complete bars.
        data = data["candles"][1:]
    if name == "fx":
        data["day"] = data["date"] + "T00:00:00Z"
    if name == "gate" or source.feed.activity == "protocol_snapshot":
        captured = datetime.now(timezone.utc).isoformat()
        data = ([dict(r, sample_time=captured) for r in data] if name == "gate" else
                {"sample_time": captured, "value": data, "slug": source.feed.dimensions["instrument"]})
    if name in {"polymarket", "kalshi", "advisories"}:
        key = {"polymarket": "id", "kalshi": "ticker", "advisories": "ghsa_id"}[name]
        if name == "kalshi":
            data = data["markets"]
        if name == "advisories":
            ranks = {"low": 1, "medium": 2, "high": 3, "critical": 4, "unknown": 0}
            data = [dict(r, rank=ranks[r["severity"]]) for r in data]
        # Only these public catalog IDs may become labels. Never forward free text.
        if len(data) > 3 or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", r[key]) for r in data):
            raise ValueError("invalid public instrument")
        feed = replace(source.feed, instrument_path="/" + key, instruments={r[key]: r[key] for r in data}) if data else None
        return feed.map_page(data, tenant_id=tenant_id, channel="rest") if feed else []
    if name in {"liquidity", "stablecoins", "solana"}:
        if not isinstance(data, list):
            raise ValueError("expected a daily series")
        data = [dict(row, date=int(row["date"]), network=source.feed.dimensions.get("network")) for row in data[-7:]]
    return source.feed.map_page(data, tenant_id=tenant_id, channel="rest")
