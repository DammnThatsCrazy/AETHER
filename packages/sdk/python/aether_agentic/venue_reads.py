"""Fixed account history endpoints. Only the operator supplies credentials and account scope."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

# A venue symbol is never used to infer commission currency.
VENUES = {
    "alpaca": {"AAPL": "AAPL", "MSFT": "MSFT", "SPY": "SPY"},
    "binance": {"BTCUSDT": "BTC-USDT", "ETHUSDT": "ETH-USDT"},
    "okx": {"BTC-USDT": "BTC-USDT", "ETH-USDT": "ETH-USDT"},
    "bybit": {"BTCUSDT": "BTC-USDT-PERP", "ETHUSDT": "ETH-USDT-PERP"},
    "hyperliquid": {"BTC": "BTC-PERP", "ETH": "ETH-PERP", "SOL": "SOL-PERP"},
    "gemini": {"BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD"},
    "bitget": {"BTCUSDT": "BTC-USDT", "ETHUSDT": "ETH-USDT"},
    "kucoin": {"BTC-USDT": "BTC-USDT", "ETH-USDT": "ETH-USDT"},
    "gateio": {"BTC_USDT": "BTC-USDT", "ETH_USDT": "ETH-USDT"},
    "deribit": {"BTC_USDC-PERPETUAL": "BTC-USDC-PERP", "ETH_USDC-PERPETUAL": "ETH-USDC-PERP"},
    "dydx": {"BTC-USD": "BTC-PERP", "ETH-USD": "ETH-PERP", "SOL-USD": "SOL-PERP"},
}
PERPETUALS = frozenset({"bybit", "hyperliquid", "deribit", "dydx"})
# Readers scoped by a public address. A checkpoint binds to it instead of a credential.
ADDRESSES = {"hyperliquid": "HYPERLIQUID_USER", "dydx": "DYDX_ADDRESS"}
_QUOTES = {"alpaca": "USD", "hyperliquid": "USD", "gemini": "USD", "dydx": "USD", "deribit": "USDC"}


def venue_plan(provider, symbol):
    instruments = VENUES[provider]
    instrument = instruments[symbol]
    stream = f"{provider}-{instrument}-desk-v1"
    perp = provider in PERPETUALS
    metrics = {"quantity": "/quantity", "price": "/price", "side_sign": "/side"}
    if provider != "alpaca":
        metrics["trading_commission"] = "/fee"
    if provider == "hyperliquid":
        metrics["realized_pnl"] = "/pnl"
    units = {"side_sign": "sign", "quantity": instrument.split("-")[0] if provider != "alpaca" else "shares",
             "price": _QUOTES.get(provider, "USDT")}
    if provider == "hyperliquid":
        units["realized_pnl"] = "USDC"  # Only the original USDC-settled perpetuals above.
    dynamic = {}
    if provider == "dydx":
        units["trading_commission"] = "USDC"  # The indexer reports every fee in the USDC quote.
    elif provider not in {"alpaca", "bybit"}:
        codes = ("BTC", "ETH", "USD", "USDT", "USDC", "BNB", "OKB", "SOL", "BGB", "KCS", "GT")
        dynamic = {"metric_unit_paths": {"trading_commission": "/fee_asset"}, "unit_aliases": {v: v for v in codes}}
    feed = dict(provider=provider, integration_id=stream, server_name="account-history",
                tool_name="read_fills", activity="fill", category="perpetuals" if perp else "exchange",
                instrument_path="/symbol", instruments={symbol: instrument}, rows="", timestamp="/at",
                id_paths=["/symbol", "/id"], fills_only=True, metrics=metrics, metric_units=units,
                correlation_namespace=stream, correlation_paths=["/symbol", "/id"], **dynamic)
    return {provider: {"reader": "account", "arguments": {"symbol": symbol}, "feed": feed}}


def venue_parts(provider, start, now):
    """The separate reads that one window needs, each with its own pages."""
    if provider != "deribit":
        return (None,)
    # Deribit moves trades to a second set after 24 hours, with a short delay. An older window needs both.
    return ("false",) if start >= now - timedelta(hours=23) else ("true", "false")


def venue_request(provider, symbol, start, end, cursor, part=None):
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
    if provider == "gemini":
        payload = base64.b64encode(json.dumps({
            "request": "/v1/mytrades", "nonce": stamp, "symbol": symbol.lower(), "limit_trades": 1 if cursor else 500,
            "timestamp": left // 1000}).encode())
        sig = hmac.new(os.environ["GEMINI_API_SECRET"].encode(), payload, hashlib.sha384).hexdigest()
        # A POST by Gemini convention. This endpoint only reads past trades.
        return httpx.Request("POST", "https://api.gemini.com/v1/mytrades", headers={
            "X-GEMINI-APIKEY": os.environ["GEMINI_API_KEY"], "X-GEMINI-PAYLOAD": payload.decode(),
            "X-GEMINI-SIGNATURE": sig, "Cache-Control": "no-cache", "Content-Length": "0"})
    if provider in {"bitget", "kucoin"}:
        if right-left > 7*86400000:
            raise ValueError("use windows of seven days or less")
        kucoin = provider == "kucoin"
        path = ("/api/v1/hf/fills?" if kucoin else "/api/v2/spot/trade/fills?") + urlencode({
            "symbol": symbol, **({"startAt": left, "endAt": right-1} if kucoin else {"startTime": left, "endTime": right-1}),
            "limit": 100, **({"lastId" if kucoin else "idLessThan": cursor} if cursor else {})})
        prefix = "KC-API-" if kucoin else "ACCESS-"
        secret, phrase = (os.environ[provider.upper() + k] for k in ("_API_SECRET", "_PASSPHRASE"))

        def signed(text):
            return base64.b64encode(hmac.digest(secret.encode(), text.encode(), "sha256")).decode()

        host = "https://api.kucoin.com" if kucoin else "https://api.bitget.com"
        return httpx.Request("GET", host + path, headers={
            prefix + "KEY": os.environ[provider.upper() + "_API_KEY"], prefix + "TIMESTAMP": stamp,
            prefix + "SIGN": signed(stamp + "GET" + path), prefix + "PASSPHRASE": signed(phrase) if kucoin else phrase,
            **({"KC-API-KEY-VERSION": "2"} if kucoin else {})})
    if provider == "gateio":
        path = "/api/v4/spot/my_trades"
        query = urlencode({"currency_pair": symbol, "from": left // 1000, "to": -(-right // 1000), "limit": 100,
                           "page": cursor or "1"})
        seconds = str(int(stamp) // 1000)
        message = "\n".join(("GET", path, query, hashlib.sha512(b"").hexdigest(), seconds))
        sig = hmac.new(os.environ["GATEIO_API_SECRET"].encode(), message.encode(), hashlib.sha512).hexdigest()
        return httpx.Request("GET", f"https://api.gateio.ws{path}?{query}", headers={
            "KEY": os.environ["GATEIO_API_KEY"], "Timestamp": seconds, "SIGN": sig})
    if provider == "deribit":
        pair = os.environ["DERIBIT_CLIENT_ID"] + ":" + os.environ["DERIBIT_CLIENT_SECRET"]
        return httpx.Request("GET", "https://www.deribit.com/api/v2/private/get_user_trades_by_instrument_and_time",
                             params={"instrument_name": symbol, "start_timestamp": left, "end_timestamp": right-1,
                                     "count": 100, "sorting": "asc", "historical": part},
                             headers={"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()})
    if provider == "dydx":
        address = os.environ["DYDX_ADDRESS"]
        if not re.fullmatch(r"dydx1[02-9ac-hj-np-z]{38}", address):
            raise ValueError("expected a public account address")
        return httpx.Request("GET", "https://indexer.dydx.trade/v4/fills", params={
            "address": address, "subaccountNumber": part, "market": symbol, "marketType": "PERPETUAL", "limit": 100,
            "page": cursor or "1", "createdBeforeOrAt": iso(end)})
    raise ValueError("unsupported venue")


def _full_page(data, page):
    """Page-numbered venues return a short page at the end."""
    return str(int(page or "1") + 1) if len(data) >= 100 else None


def _negated(value) -> str:
    text = str(value)
    return text[1:] if text.startswith("-") else "-" + text


def _gemini_page(data, page, end):
    """Check that a full page starts at the window, because the request cannot state an end."""
    times = [int(trade["timestampms"]) for trade in data]
    if page:
        # The same request for one trade. It must return the oldest one, not the newest.
        if times != [int(page)]:
            raise ValueError("Gemini returned only newer trades, so this window cannot be read")
        return [], None
    if len(data) < 500:
        return data, None
    if end is None or max(times) < end.timestamp() * 1000:
        raise ValueError("narrow the window")
    return data, str(min(times))


def venue_page(provider, data, symbol, page=None, start=None, end=None):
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
    elif provider == "bitget":
        if data["code"] != "00000":
            raise ValueError("fill read failed")
        data = data["data"]
        cursor = data[-1]["tradeId"] if len(data) >= 100 else None
    elif provider == "kucoin":
        if data["code"] != "200000":
            raise ValueError("fill read failed")
        cursor = str(data["data"]["lastId"]) if len(data["data"]["items"]) >= 100 else None
        data = data["data"]["items"]
    elif provider == "deribit":
        if data["result"]["has_more"] is not False:
            raise ValueError("narrow the window")
        data = data["result"]["trades"]
    elif provider == "dydx":
        data = data["fills"]
        cursor = _full_page(data, page)
        # Newest first. Stop after the page that crosses the start of the window.
        if data and start and datetime.fromisoformat(data[-1]["createdAt"].replace("Z", "+00:00")) < start:
            cursor = None
    if provider == "gateio":
        cursor = _full_page(data, page)
    if not isinstance(data, list):
        raise ValueError("expected a trade page")
    if provider == "gemini":
        data, cursor = _gemini_page(data, page, end)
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
            extra = dict(fee=_negated(fee), fee_asset=trade["feeCcy"])
        elif provider == "gemini":
            if trade.get("break"):
                raise ValueError("a broken trade needs review")
            values = trade["tid"], trade["timestampms"], trade["amount"], trade["price"], trade["type"]
            extra = dict(fee=trade["fee_amount"], fee_asset=trade["fee_currency"])
        elif provider == "bitget":
            if trade["symbol"] != symbol:
                raise ValueError("unexpected instrument")
            values = trade["tradeId"], trade["cTime"], trade["size"], trade["priceAvg"], trade["side"]
            extra = dict(fee=_negated(trade["feeDetail"]["totalFee"]), fee_asset=trade["feeDetail"]["feeCoin"])
        elif provider == "kucoin":
            if trade["symbol"] != symbol:
                raise ValueError("unexpected instrument")
            values = trade["tradeId"], trade["createdAt"], trade["size"], trade["price"], trade["side"]
            extra = dict(fee=trade["fee"], fee_asset=trade["feeCurrency"])
        elif provider == "gateio":
            if trade["currency_pair"] != symbol:
                raise ValueError("unexpected instrument")
            values = (trade["id"], int(str(trade["create_time_ms"]).split(".")[0]), trade["amount"], trade["price"],
                      trade["side"])
            extra = dict(fee=trade["fee"], fee_asset=trade["fee_currency"])
        elif provider == "deribit":
            # This is the state of the order. Every row is a completed trade, also when the order stayed open.
            if trade["instrument_name"] != symbol or trade["state"] not in {"open", "filled", "cancelled", "archive"}:
                raise ValueError("unexpected trade")
            values = trade["trade_id"], trade["timestamp"], trade["amount"], trade["price"], trade["direction"]
            extra = dict(fee=trade["fee"], fee_asset=trade["fee_currency"])
        elif provider == "dydx":
            if trade["market"] != symbol or trade["marketType"] != "PERPETUAL":
                raise ValueError("unexpected market")
            values = trade["id"], trade["createdAt"], trade["size"], trade["price"], trade["side"]
            extra = dict(fee=trade["fee"])
        else:
            raise ValueError("unexpected venue")
        key, at, qty, price, side = values
        sign = {"buy": 1, "b": 1, "sell": -1, "a": -1, "sell_short": -1, "buy_to_cover": 1}[side.lower()]
        rows.append(dict(id=key, symbol=symbol, at=at, quantity=qty, price=price, side=sign, **extra))
    return rows, cursor
