"""Fixed account history endpoints. Only the operator supplies credentials and account scope."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import time
from datetime import timedelta
from urllib.parse import urlencode

# A venue symbol is never used to infer commission currency.
VENUES = {
    "alpaca": {"AAPL": "AAPL", "MSFT": "MSFT", "SPY": "SPY"},
    "binance": {"BTCUSDT": "BTC-USDT", "ETHUSDT": "ETH-USDT"},
    "okx": {"BTC-USDT": "BTC-USDT", "ETH-USDT": "ETH-USDT"},
    "bybit": {"BTCUSDT": "BTC-USDT-PERP", "ETHUSDT": "ETH-USDT-PERP"},
    "hyperliquid": {"BTC": "BTC-PERP", "ETH": "ETH-PERP", "SOL": "SOL-PERP"},
}


def venue_plan(provider, symbol):
    instruments = VENUES[provider]
    instrument = instruments[symbol]
    stream = f"{provider}-{instrument}-desk-v1"
    perp = provider in {"bybit", "hyperliquid"}
    metrics = {"quantity": "/quantity", "price": "/price", "side_sign": "/side"}
    if provider != "alpaca":
        metrics["trading_commission"] = "/fee"
    if provider == "hyperliquid":
        metrics["realized_pnl"] = "/pnl"
    units = {"side_sign": "sign", "quantity": instrument.split("-")[0] if provider != "alpaca" else "shares",
             "price": "USD" if provider in {"alpaca", "hyperliquid"} else "USDT"}
    if provider == "hyperliquid":
        units["realized_pnl"] = "USDC"  # Only the original USDC-settled perpetuals above.
    dynamic = {}
    if provider in {"okx", "binance", "hyperliquid"}:
        dynamic = {"metric_unit_paths": {"trading_commission": "/fee_asset"},
                   "unit_aliases": {v: v for v in ("BTC", "ETH", "USDT", "USDC", "BNB", "OKB", "SOL")}}
    feed = dict(provider=provider, integration_id=stream, server_name="account-history",
                tool_name="read_fills", activity="fill", category="perpetuals" if perp else "exchange",
                instrument_path="/symbol", instruments={symbol: instrument}, rows="", timestamp="/at",
                id_paths=["/symbol", "/id"], fills_only=True, metrics=metrics, metric_units=units,
                correlation_namespace=stream, correlation_paths=["/symbol", "/id"], **dynamic)
    return {provider: {"reader": "account", "arguments": {"symbol": symbol}, "feed": feed}}


def venue_request(provider, symbol, start, end, cursor):
    import httpx

    def iso(at):
        return at.isoformat().replace("+00:00", "Z")

    def milliseconds(at):
        # A millisecond-resolution event belongs to [start, end) iff its stamp is in
        # [ceil(start), ceil(end)). Floor/ceil can exceed the exchange's 24h limit.
        return int(at.replace(microsecond=0).timestamp()) * 1000 + (at.microsecond + 999) // 1000

    left, right = milliseconds(start), milliseconds(end)
    if right <= left:
        raise ValueError("select a window of at least one millisecond")
    stamp = str(time.time_ns() // 1_000_000)
    if provider == "alpaca":
        return httpx.Request("GET", "https://api.alpaca.markets/v2/account/activities/FILL",
                             params={"after": iso(start - timedelta(seconds=1)), "until": iso(end), "direction": "asc",
                                     "page_size": 100, **({"page_token": cursor} if cursor else {})},
                             headers={"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"],
                                      "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"]})
    if provider == "hyperliquid":
        user = os.environ["HYPERLIQUID_USER"]
        if not re.fullmatch(r"0x[0-9a-fA-F]{40}", user):
            raise ValueError("expected a public account address")
        return httpx.Request("POST", "https://api.hyperliquid.xyz/info",
                             json={"type": "userFillsByTime", "user": user, "startTime": left,
                                   "endTime": right-1, "aggregateByTime": False})
    if provider == "binance":
        if right-left > 86400000:
            raise ValueError("use windows of 24 hours or less")
        params = urlencode({"symbol": symbol, "startTime": left, "endTime": right-1,
                            "limit": 101, "timestamp": stamp})
        sig = hmac.new(os.environ["BINANCE_API_SECRET"].encode(), params.encode(), hashlib.sha256).hexdigest()
        return httpx.Request("GET", "https://api.binance.com/api/v3/myTrades?" + params + "&signature=" + sig,
                             headers={"X-MBX-APIKEY": os.environ["BINANCE_API_KEY"]})
    if provider == "bybit":
        if right-left > 7*86400000:
            raise ValueError("use windows of seven days or less")
        params = urlencode({"category": "linear", "symbol": symbol, "startTime": left, "endTime": right-1,
                            "limit": 100, **({"cursor": cursor} if cursor else {})})
        key = os.environ["BYBIT_API_KEY"]
        message = stamp + key + "5000" + params
        sig = hmac.new(os.environ["BYBIT_API_SECRET"].encode(), message.encode(), hashlib.sha256).hexdigest()
        return httpx.Request("GET", "https://api.bybit.com/v5/execution/list?" + params,
                             headers={"X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": stamp,
                                      "X-BAPI-RECV-WINDOW": "5000", "X-BAPI-SIGN": sig})
    if provider == "okx":
        from datetime import datetime, timezone

        at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        path = "/api/v5/trade/fills-history?" + urlencode({
            "instType": "SPOT", "instId": symbol, "begin": left, "end": right-1, "limit": 100,
            **({"after": cursor} if cursor else {}),
        })
        sig = hmac.digest(os.environ["OKX_API_SECRET"].encode(), (at+"GET"+path).encode(), "sha256")
        return httpx.Request("GET", "https://www.okx.com"+path, headers={
            "OK-ACCESS-KEY": os.environ["OKX_API_KEY"], "OK-ACCESS-PASSPHRASE": os.environ["OKX_PASSPHRASE"],
            "OK-ACCESS-TIMESTAMP": at, "OK-ACCESS-SIGN": base64.b64encode(sig).decode(),
        })
    raise ValueError("unsupported venue")


def venue_page(provider, data, symbol):
    """Normalize only completed trades. Keep the original decimal text and fee denomination."""
    cursor = None
    if provider == "bybit":
        if data["retCode"] != 0 or data["result"]["category"] != "linear":
            raise ValueError("execution read failed")
        cursor = data["result"].get("nextPageCursor")
        data = data["result"]["list"]
    elif provider == "okx":
        if data["code"] != "0":
            raise ValueError("fill read failed")
        data = data["data"]
    if not isinstance(data, list):
        raise ValueError("expected a trade page")
    if len(data) >= 100 and provider in {"okx", "alpaca"}:
        cursor = data[-1]["billId" if provider == "okx" else "id"]
        if not cursor:
            raise ValueError("missing continuation")
    if provider == "hyperliquid" and len(data) >= 2000 or provider == "binance" and len(data) >= 101:
        raise ValueError("narrow the window")
    rows = []
    for trade in data:
        if provider == "alpaca":
            if trade["activity_type"] != "FILL":
                raise ValueError("unexpected brokerage activity")
            if trade["symbol"] != symbol:
                continue
            values = trade["id"], trade["transaction_time"], trade["qty"], trade["price"], trade["side"]
            extra = {}
        elif provider == "hyperliquid":
            if trade["coin"] != symbol:
                continue
            values = trade["tid"], trade["time"], trade["sz"], trade["px"], trade["side"]
            extra = dict(fee=trade["fee"], fee_asset=trade["feeToken"], pnl=trade["closedPnl"])
        elif provider == "bybit":
            if trade["symbol"] != symbol or trade["execType"] != "Trade":
                raise ValueError("unexpected execution")
            values = trade["execId"], trade["execTime"], trade["execQty"], trade["execPrice"], trade["side"]
            extra = dict(fee=trade["execFee"])
        elif provider == "binance":
            if trade["symbol"] != symbol or type(trade["isBuyer"]) is not bool:
                raise ValueError("unexpected trade")
            values = trade["id"], trade["time"], trade["qty"], trade["price"], "buy" if trade["isBuyer"] else "sell"
            extra = dict(fee=trade["commission"], fee_asset=trade["commissionAsset"])
        elif provider == "okx":
            if trade["instId"] != symbol or trade["instType"] != "SPOT":
                raise ValueError("unexpected instrument")
            values = trade["tradeId"], trade["fillTime"], trade["fillSz"], trade["fillPx"], trade["side"]
            # OKX costs are negative, rebates positive. Invert without decimal rounding.
            fee = trade["fee"]
            extra = dict(fee=fee[1:] if fee.startswith("-") else "-"+fee, fee_asset=trade["feeCcy"])
        else:
            raise ValueError("unexpected venue")
        key, at, qty, price, side = values
        sign = {"buy": 1, "b": 1, "sell": -1, "a": -1, "sell_short": -1, "buy_to_cover": 1}[side.lower()]
        rows.append(dict(id=key, symbol=symbol, at=at, quantity=qty, price=price, side=sign, **extra))
    return rows, cursor
