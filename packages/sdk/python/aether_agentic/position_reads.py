"""Point-in-time positions, margin and balances. A snapshot cannot be backfilled.

Every read also reports how many positions or assets it saw. A later report can
then show that an earlier position is gone, instead of leaving it open forever.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode

from aether_agentic.assets import ASSETS, CASH, CODES, markets, resolve_asset
from aether_agentic.http_reads import read_json
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.settings import settings
from aether_agentic.signing import coinbase_headers

POSITIONS = ("hyperliquid", "binance", "bybit", "okx", "deribit", "dydx", "alpaca", "lighter")
BALANCES = ("coinbase", "kraken", "binance", "bybit", "okx", "alpaca")
SUMMARY = "ACCOUNT"
_POSITION = ("quantity", "entry_price", "mark_price", "liquidation_price", "notional", "margin_used",
             "maintenance_margin", "unrealized_pnl", "leverage", "open_positions", "unlisted_positions",
             "account_value")
_BALANCE = ("balance", "available", "hold", "listed_assets", "unlisted_assets")


def _instruments(provider: str) -> dict[str, str]:
    if provider == "alpaca":
        return {symbol: symbol for symbol in ("AAPL", "MSFT", "SPY")}
    return {symbol: market["instrument"] for symbol, market in markets(provider, "perp").items()}


def position_plan(provider: str, kind: str) -> dict:
    """Generate a snapshot plan. Unlisted instruments are counted and never guessed."""
    if (kind, provider) not in {*(("positions", p) for p in POSITIONS), *(("balances", p) for p in BALANCES)}:
        raise ValueError("choose a supported account snapshot")
    positions = kind == "positions"
    names = _POSITION if positions else _BALANCE
    counts = {"open_positions", "unlisted_positions", "listed_assets", "unlisted_assets"}
    units = {name: "count" for name in names if name in counts}
    if positions:
        units["leverage"] = "ratio"
    dynamic = {name: "/quantity_unit" if name == "quantity" else "/unit" for name in names if name not in units}
    instruments = _instruments(provider) if positions else {code: code for code in sorted(CODES)}
    codes = {*ASSETS, *CASH, *CODES} | ({"shares", "contracts"} if positions else set())
    feed = dict(
        provider=provider, integration_id=f"{provider}-{kind}-v1", server_name="account-snapshot",
        tool_name=f"read_{kind}", activity="position" if positions else "balance",
        category=("exchange" if provider == "alpaca" else "perpetuals") if positions else "wallet", rows="",
        timestamp="/at", id_paths=["/snapshot", "/symbol"], instrument_path="/symbol",
        instruments={SUMMARY: SUMMARY, **instruments}, metrics={name: "/" + name for name in names},
        optional_metrics=list(names), metric_units=units, metric_unit_paths=dynamic,
        unit_aliases={code: code for code in sorted(codes)}, max_age_seconds=900)
    return {f"{provider}_{kind}": {"reader": "position", "kind": kind, "feed": feed}}


def _env(provider: str, suffix: str) -> str:
    return settings[f"{provider.upper()}_{suffix}"]


def _signed(provider: str, path: str, params: dict):
    """One signed GET. Each attempt builds a new timestamp and signature."""
    import httpx

    stamp = str(time.time_ns() // 1_000_000)
    if provider == "binance":
        host = "https://fapi.binance.com" if path.startswith("/fapi/") else "https://api.binance.com"
        query = urlencode({**params, "timestamp": stamp})
        sig = hmac.new(_env(provider, "API_SECRET").encode(), query.encode(), hashlib.sha256).hexdigest()
        return httpx.Request("GET", f"{host}{path}?{query}&signature={sig}",
                             headers={"X-MBX-APIKEY": _env(provider, "API_KEY")})
    query = urlencode(params)
    if provider == "bybit":
        key = _env(provider, "API_KEY")
        sig = hmac.new(_env(provider, "API_SECRET").encode(), (stamp + key + "5000" + query).encode(),
                       hashlib.sha256).hexdigest()
        return httpx.Request("GET", f"https://api.bybit.com{path}?{query}", headers={
            "X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": stamp, "X-BAPI-RECV-WINDOW": "5000", "X-BAPI-SIGN": sig})
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    target = path + ("?" + query if query else "")
    sig = hmac.digest(_env("okx", "API_SECRET").encode(), (at + "GET" + target).encode(), "sha256")
    return httpx.Request("GET", "https://www.okx.com" + target, headers={
        "OK-ACCESS-KEY": _env("okx", "API_KEY"), "OK-ACCESS-PASSPHRASE": settings["OKX_PASSPHRASE"],
        "OK-ACCESS-TIMESTAMP": at, "OK-ACCESS-SIGN": base64.b64encode(sig).decode()})


def _address(name: str, pattern: str) -> str:
    value = settings[name]
    if not re.fullmatch(pattern, value):
        raise ValueError("expected a public account address")
    return value


# Bybit answers one settlement group at a time. A snapshot needs all of them.
_PARTS = {("bybit", "positions"): (
    {"category": "linear", "settleCoin": "USDT"}, {"category": "linear", "settleCoin": "USDC"}, {"category": "inverse"})}


def _request(provider: str, kind: str, cursor: str | None, part: dict):
    import httpx

    if provider == "hyperliquid":
        return httpx.Request("POST", "https://api.hyperliquid.xyz/info", json={
            "type": "clearinghouseState", "user": _address("HYPERLIQUID_USER", r"0x[0-9a-fA-F]{40}")})
    if provider == "dydx":
        address = _address("DYDX_ADDRESS", r"dydx1[02-9ac-hj-np-z]{38}")
        return httpx.Request("GET", f"https://indexer.dydx.trade/v4/addresses/{address}")
    if provider == "lighter":
        return httpx.Request("GET", "https://mainnet.zklighter.elliot.ai/api/v1/account",
                             params={"by": "index", "value": _address("LIGHTER_ACCOUNT", r"0|[1-9][0-9]{0,18}")})
    if provider == "deribit":
        pair = f"{_env(provider, 'CLIENT_ID')}:{_env(provider, 'CLIENT_SECRET')}"
        return httpx.Request("GET", "https://www.deribit.com/api/v2/private/get_positions",
                             params={"currency": "any"},
                             headers={"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()})
    if provider == "alpaca":
        path = "/v2/positions" if kind == "positions" else "/v2/account"
        return httpx.Request("GET", "https://api.alpaca.markets" + path, headers={
            "APCA-API-KEY-ID": _env(provider, "API_KEY"), "APCA-API-SECRET-KEY": _env(provider, "API_SECRET")})
    if provider == "coinbase":
        return httpx.Request("GET", "https://api.coinbase.com/api/v3/brokerage/accounts",
                             params={"limit": 250, **({"cursor": cursor} if cursor else {})},
                             headers=coinbase_headers("GET", "/api/v3/brokerage/accounts"))
    if provider == "kraken":
        # A POST by Kraken convention. This endpoint only reads balances.
        path, nonce = "/0/private/BalanceEx", str(time.time_ns() // 1_000_000)
        body = urlencode({"nonce": nonce})
        secret = base64.b64decode(settings["KRAKEN_API_SECRET"], validate=True)
        sig = hmac.digest(secret, path.encode() + hashlib.sha256((nonce + body).encode()).digest(), "sha512")
        return httpx.Request("POST", "https://api.kraken.com" + path, content=body, headers={
            "Content-Type": "application/x-www-form-urlencoded", "API-Key": settings["KRAKEN_API_KEY"],
            "API-Sign": base64.b64encode(sig).decode()})
    path, params = {
        ("binance", "positions"): ("/fapi/v3/positionRisk", {}),
        ("binance", "balances"): ("/api/v3/account", {"omitZeroBalances": "true"}),
        ("bybit", "positions"): ("/v5/position/list", {**part, "limit": 200, **({"cursor": cursor} if cursor else {})}),
        ("bybit", "balances"): ("/v5/account/wallet-balance", {"accountType": "UNIFIED"}),
        ("okx", "positions"): ("/api/v5/account/positions", {"instType": "SWAP"}),
        ("okx", "balances"): ("/api/v5/account/balance", {}),
    }[provider, kind]
    return _signed(provider, path, params)


def _signless(value, negative: bool) -> str:
    text = str(value).lstrip("+-")
    return "-" + text if negative else text


def dydx_subaccounts(data) -> list[dict]:
    """Every subaccount of the address, or the one named in DYDX_SUBACCOUNT."""
    chosen = settings.get("DYDX_SUBACCOUNT")
    found = [s for s in data["subaccounts"] if not chosen or str(s["subaccountNumber"]) == chosen]
    if not found:
        raise ValueError("the address has no such subaccount")
    return found


def _positive(value):
    """Venues use zero, a blank or null when no liquidation price applies."""
    return value if value not in (None, "") and Decimal(str(value)) > 0 else None


def _positions(provider: str, data, market: dict) -> tuple[list[dict], dict, str | None]:
    """Normalize rows without rounding. Return rows, account fields and a continuation."""
    rows, account, cursor = [], {}, None

    def add(symbol, quantity, **values):
        if Decimal(str(quantity)) == 0:
            return
        found = market.get(symbol, {})
        rows.append({"symbol": symbol, "quantity": quantity, "unit": found.get("quote"),
                     "quantity_unit": found.get("base"), **values})

    if provider == "hyperliquid":
        for item in data["assetPositions"]:
            p = item["position"]
            add(p["coin"], p["szi"], entry_price=p["entryPx"], liquidation_price=_positive(p["liquidationPx"]),
                notional=p["positionValue"], margin_used=p["marginUsed"], unrealized_pnl=p["unrealizedPnl"],
                leverage=p["leverage"]["value"])
        account = {"account_value": data["marginSummary"]["accountValue"], "unit": "USD",
                   "margin_used": data["marginSummary"]["totalMarginUsed"],
                   "maintenance_margin": data["crossMaintenanceMarginUsed"]}
    elif provider == "dydx":
        states = dydx_subaccounts(data)
        for state in states:
            for p in state["openPerpetualPositions"].values():
                if p["status"] != "OPEN":
                    raise ValueError("unexpected closed position")
                add(p["market"], p["size"], entry_price=p["entryPrice"], unrealized_pnl=p["unrealizedPnl"])
        equity = sum((Decimal(str(state["equity"])) for state in states), Decimal(0))
        account = {"account_value": f"{equity:f}", "unit": "USDC"}
    elif provider == "binance":
        for p in data:
            add(p["symbol"], p["positionAmt"], entry_price=p["entryPrice"], mark_price=p["markPrice"],
                liquidation_price=_positive(p["liquidationPrice"]), notional=str(p["notional"]).lstrip("-"),
                margin_used=p["initialMargin"], maintenance_margin=p["maintMargin"],
                unrealized_pnl=p["unRealizedProfit"])
    elif provider == "bybit":
        if data["retCode"] != 0 or data["result"]["category"] not in {"linear", "inverse"}:
            raise ValueError("position read failed")
        cursor = data["result"].get("nextPageCursor") or None
        for p in data["result"]["list"]:
            add(p["symbol"], _signless(p["size"], p["side"] == "Sell"), entry_price=p["avgPrice"],
                mark_price=p["markPrice"], liquidation_price=_positive(p["liqPrice"]), notional=p["positionValue"],
                margin_used=p["positionIM"], maintenance_margin=p["positionMM"],
                unrealized_pnl=p["unrealisedPnl"], leverage=p["leverage"])
    elif provider == "okx":
        if data["code"] != "0":
            raise ValueError("position read failed")
        for p in data["data"]:
            if p["instType"] != "SWAP" or p["posSide"] not in {"long", "short", "net"}:
                raise ValueError("unexpected position")
            size = _signless(p["pos"], True) if p["posSide"] == "short" else p["pos"]
            # OKX sizes swaps in contracts and reports notional in USD. Neither converts here.
            add(p["instId"], size, entry_price=p["avgPx"], mark_price=p["markPx"], leverage=p["lever"],
                liquidation_price=_positive(p["liqPx"]), unrealized_pnl=p["upl"], margin_used=p["imr"],
                maintenance_margin=p["mmr"])
            if rows and rows[-1]["symbol"] == p["instId"]:
                rows[-1]["quantity_unit"] = "contracts"
    elif provider == "deribit":
        for p in data["result"]:
            if p["instrument_name"] not in market:
                add(p["instrument_name"], p["size"])  # counted as unlisted
                continue
            # For futures, "size" is the value in quote currency. "size_currency" is the coin quantity.
            add(p["instrument_name"], _signless(p["size_currency"], p["direction"] == "sell"), entry_price=p["average_price"], mark_price=p["mark_price"],
                liquidation_price=_positive(p.get("estimated_liquidation_price")),
                unrealized_pnl=p["floating_profit_loss"], margin_used=p["initial_margin"],
                maintenance_margin=p["maintenance_margin"], leverage=p.get("leverage"))
    elif provider == "lighter":
        if data["code"] != 200 or len(data["accounts"]) != 1:
            raise ValueError("position read failed")
        state = data["accounts"][0]
        for p in state["positions"]:
            add(p["symbol"], _signless(p["position"], p["sign"] == -1), entry_price=p["avg_entry_price"],
                liquidation_price=_positive(p["liquidation_price"]), notional=p["position_value"],
                unrealized_pnl=p["unrealized_pnl"])
        account = {"account_value": state["total_asset_value"], "unit": "USD",
                   "maintenance_margin": state["cross_maintenance_margin_requirement"]}
    elif provider == "alpaca":
        for p in data:
            add(p["symbol"], _signless(p["qty"], p["side"] == "short"), entry_price=p["avg_entry_price"],
                mark_price=p["current_price"], notional=str(p["market_value"]).lstrip("-"), unrealized_pnl=p["unrealized_pl"])
            if rows and rows[-1]["symbol"] == p["symbol"]:
                rows[-1].update(unit="USD", quantity_unit="shares")
    return rows, account, cursor


def _balances(provider: str, data) -> tuple[list[tuple], str | None]:
    """Return (venue code, total, available, held) and a continuation."""
    if provider == "coinbase":
        rows = [(a["currency"], None, a["available_balance"]["value"], a["hold"]["value"]) for a in data["accounts"]]
        if not data["has_next"]:
            return rows, None
        if not data["cursor"]:
            raise ValueError("missing continuation")
        return rows, data["cursor"]
    if provider == "kraken":
        if data["error"] != []:
            raise ValueError("balance read failed")
        return [(code, b["balance"], None, b.get("hold_trade")) for code, b in data["result"].items()], None
    if provider == "binance":
        return [(b["asset"], None, b["free"], b["locked"]) for b in data["balances"]], None
    if provider == "bybit":
        if data["retCode"] != 0 or len(data["result"]["list"]) != 1:
            raise ValueError("balance read failed")
        return [(c["coin"], c["walletBalance"], None, c.get("locked") or None)
                for c in data["result"]["list"][0]["coin"]], None
    if provider == "okx":
        if data["code"] != "0" or len(data["data"]) != 1:
            raise ValueError("balance read failed")
        return [(c["ccy"], c["cashBal"], c["availBal"] or None, c["frozenBal"] or None)
                for c in data["data"][0]["details"]], None
    if data.get("currency") != "USD":
        raise ValueError("unexpected account currency")
    return [("USD", data["cash"], None, None)], None


async def position_snapshot(case, scope) -> list[dict]:
    """Return one complete account snapshot, or fail before returning any row."""
    import httpx

    feed, kind = MCPFeed(**case["feed"]), case["kind"]
    provider = feed.provider
    expected = position_plan(provider, kind)[f"{provider}_{kind}"]["feed"]
    if {k: v for k, v in case["feed"].items() if k not in ("subject_alias", "role_paths")} != expected:
        raise ValueError("use the reviewed snapshot mapping")
    pages = []
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        for part in _PARTS.get((provider, kind), ({},)):
            cursor, seen = None, set()
            for _ in range(10):
                data = await read_json(client, lambda: _request(provider, kind, cursor, part))
                if kind == "positions":
                    rows, account, cursor = _positions(
                        provider, data, {} if provider == "alpaca" else markets(provider, "perp"))
                else:
                    (rows, cursor), account = _balances(provider, data), {}
                pages += rows
                if not cursor:
                    break
                if cursor in seen:
                    raise ValueError("repeated snapshot cursor")
                seen.add(cursor)
            else:
                raise ValueError("incomplete account snapshot")
    # Most venues omit a snapshot time. Report when the complete answer arrived.
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    result, unlisted = [], 0
    if kind == "positions":
        for row in pages:
            if row["symbol"] not in feed.instruments or not row["unit"]:
                unlisted += 1
                continue
            result.append({**row, "at": at, "snapshot": at})
        summary = {"open_positions": len(pages), "unlisted_positions": unlisted, **account}
    else:
        totals = {}
        for code, *amounts in pages:
            if not any(Decimal(str(value or 0)) for value in amounts):
                continue
            asset = resolve_asset(provider, code)
            if asset is None:
                unlisted += 1
                continue
            # One asset can sit in several wallets. Add exact decimals within this venue only.
            previous = totals.setdefault(asset, [None, None, None])
            for i, value in enumerate(amounts):
                if value not in (None, ""):
                    previous[i] = Decimal(str(value)) + (previous[i] or 0)
        for asset, (total, available, held) in totals.items():
            if total is None:
                total = (available or 0) + (held or 0)
            result.append({"symbol": asset, "unit": asset, "at": at, "snapshot": at, "balance": f"{total:f}",
                           "available": None if available is None else f"{available:f}",
                           "hold": None if held is None else f"{held:f}"})
        summary = {"listed_assets": len(result), "unlisted_assets": unlisted}
    if len({row["symbol"] for row in result}) != len(result):
        if provider == "dydx":
            raise ValueError("two dYdX subaccounts hold one market. Set DYDX_SUBACCOUNT and read them one at a time")
        raise ValueError("hedged positions need a separate mapping per side")
    result.append({"symbol": SUMMARY, "at": at, "snapshot": at, **summary})
    if len(result) > 100:
        raise ValueError("narrow the snapshot to 100 records")
    return feed.map_page(result, channel="rest", **scope)
