"""Small, credential-free public reads that exercise the same mapper as MCP.

These are explicitly bounded snapshots or recent windows, never historical
completeness claims. Endpoints and read arguments are fixed by the reader.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.request import Request, urlopen

from aether_agentic.mcp_feed import MCPFeed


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
}


def pull_public(name: str, *, tenant_id: str) -> list[dict[str, Any]]:
    """One snapshot, the returned Bitcoin blocks, 24 hours of funding or seven daily samples."""
    source = PUBLIC_SOURCES[name]
    body = None
    if name == "funding":
        body = json.dumps({"type": "fundingHistory", "coin": "ETH",
                           "startTime": int(time.time() - 86400) * 1000}).encode()
    request = Request(source.url, data=body, headers={
        "User-Agent": "Aether-observer/1.0", "Content-Type": "application/json",
    })
    limit = 16 * 1024 * 1024
    with urlopen(request, timeout=20) as response:
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("public response exceeds size limit")
    data = json.loads(raw, parse_float=Decimal)
    if name == "kraken":
        if data.get("error"):
            raise ValueError("Kraken returned an error")
        data = [{"price": r[0], "size": r[1], "time": r[2], "trade_id": r[6]}
                for r in data["result"]["XETHZUSD"]]
    if name in {"liquidity", "stablecoins"}:
        if not isinstance(data, list):
            raise ValueError("expected a daily series")
        data = [dict(row, date=int(row["date"])) for row in data[-7:]]
    return source.feed.map_page(data, tenant_id=tenant_id, channel="rest")
