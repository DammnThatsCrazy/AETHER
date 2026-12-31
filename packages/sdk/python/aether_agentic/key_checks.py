"""Ask a provider what a key may do, before Aether stores it. These requests change nothing."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

from aether_agentic.http_reads import read_json
from aether_agentic.settings import settings
from aether_agentic.signing import coinbase_headers

READ_ONLY, CAN_ACT, UNKNOWN, NO_KEY = "read_only", "can_act", "unknown", "no_key"
PUBLIC = frozenset({"hyperliquid", "dydx", "lighter", "gmx"})
_KRAKEN_READS = {"query-funds", "query-open-trades", "query-closed-trades", "query-ledger", "export-data",
                 "create-ws-token"}
_COINBASE = "/api/v3/brokerage/key_permissions"


def _verdict(reads: bool, acts: bool) -> str:
    if acts:
        return CAN_ACT
    if not reads:
        raise ValueError("this key cannot read the account")
    return READ_ONLY


def _flag(value) -> bool:
    if type(value) is not bool:
        raise ValueError("unexpected key permission answer")
    return value


def _names(value) -> set[str]:
    names = value.split(",") if isinstance(value, str) else value
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ValueError("unexpected key permission answer")
    return {name.strip() for name in names if name.strip()}


def _request(provider: str):
    import httpx

    stamp = str(time.time_ns() // 1_000_000)
    if provider == "coinbase":
        return httpx.Request("GET", "https://api.coinbase.com" + _COINBASE, headers=coinbase_headers("GET", _COINBASE))
    if provider == "kraken":
        path, body = "/0/private/GetApiKeyInfo", urlencode({"nonce": stamp})
        message = path.encode() + hashlib.sha256((stamp + body).encode()).digest()
        secret = base64.b64decode(settings["KRAKEN_API_SECRET"], validate=True)
        return httpx.Request("POST", "https://api.kraken.com" + path, content=body, headers={
            "Content-Type": "application/x-www-form-urlencoded", "API-Key": settings["KRAKEN_API_KEY"],
            "API-Sign": base64.b64encode(hmac.digest(secret, message, "sha512")).decode()})
    if provider == "binance":
        params = urlencode({"timestamp": stamp})
        sign = hmac.new(settings["BINANCE_API_SECRET"].encode(), params.encode(), hashlib.sha256).hexdigest()
        return httpx.Request("GET", f"https://api.binance.com/sapi/v1/account/apiRestrictions?{params}&signature={sign}",
                             headers={"X-MBX-APIKEY": settings["BINANCE_API_KEY"]})
    if provider == "bybit":
        key = settings["BYBIT_API_KEY"]
        sign = hmac.new(settings["BYBIT_API_SECRET"].encode(), (stamp + key + "5000").encode(), hashlib.sha256).hexdigest()
        return httpx.Request("GET", "https://api.bybit.com/v5/user/query-api", headers={
            "X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": stamp, "X-BAPI-RECV-WINDOW": "5000", "X-BAPI-SIGN": sign})
    if provider == "okx":
        at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        path = "/api/v5/account/config"
        sign = hmac.digest(settings["OKX_API_SECRET"].encode(), (at + "GET" + path).encode(), "sha256")
        return httpx.Request("GET", "https://www.okx.com" + path, headers={
            "OK-ACCESS-KEY": settings["OKX_API_KEY"], "OK-ACCESS-PASSPHRASE": settings["OKX_PASSPHRASE"],
            "OK-ACCESS-TIMESTAMP": at, "OK-ACCESS-SIGN": base64.b64encode(sign).decode()})
    if provider == "kucoin":
        path, secret = "/api/v1/user/api-key", settings["KUCOIN_API_SECRET"].encode()

        def signed(text):
            return base64.b64encode(hmac.digest(secret, text.encode(), "sha256")).decode()

        return httpx.Request("GET", "https://api.kucoin.com" + path, headers={
            "KC-API-KEY": settings["KUCOIN_API_KEY"], "KC-API-TIMESTAMP": stamp, "KC-API-SIGN": signed(stamp + "GET" + path),
            "KC-API-PASSPHRASE": signed(settings["KUCOIN_PASSPHRASE"]), "KC-API-KEY-VERSION": "2"})
    if provider == "gemini":
        payload = base64.b64encode(json.dumps({"request": "/v1/roles", "nonce": stamp}).encode())
        sign = hmac.new(settings["GEMINI_API_SECRET"].encode(), payload, hashlib.sha384).hexdigest()
        return httpx.Request("POST", "https://api.gemini.com/v1/roles", headers={
            "X-GEMINI-APIKEY": settings["GEMINI_API_KEY"], "X-GEMINI-PAYLOAD": payload.decode(),
            "X-GEMINI-SIGNATURE": sign, "Cache-Control": "no-cache", "Content-Length": "0"})
    if provider == "deribit":
        # The credentials go in the body, never in an address that a log could keep.
        return httpx.Request("POST", "https://www.deribit.com/api/v2/public/auth", json={
            "jsonrpc": "2.0", "id": 1, "method": "public/auth", "params": {
                "grant_type": "client_credentials", "client_id": settings["DERIBIT_CLIENT_ID"],
                "client_secret": settings["DERIBIT_CLIENT_SECRET"]}})
    return httpx.Request("GET", "https://api.bridge.xyz/v0/api_keys/whoami", headers={"Api-Key": settings["BRIDGE_API_KEY"]})


def _read(provider: str, data) -> str:
    if provider == "coinbase":
        return _verdict(_flag(data["can_view"]), _flag(data["can_trade"]) or _flag(data["can_transfer"]))
    if provider == "kraken":
        if data["error"] != []:
            raise ValueError("key check failed")
        names = _names(data["result"]["permissions"])
        return _verdict("query-closed-trades" in names, bool(names - _KRAKEN_READS))
    if provider == "binance":
        # Every other switch lets the key act, including ones added later. The IP restriction is not a permission.
        acts = [value for name, value in data.items() if name.startswith(("enable", "permits"))
                and name not in {"enableReading", "enableFixReadOnly"}]
        if not acts:
            raise ValueError("unexpected key permission answer")
        return _verdict(_flag(data["enableReading"]), any(map(_flag, acts)))
    if provider == "bybit":
        if data["retCode"] != 0 or data["result"]["readOnly"] not in (0, 1):
            raise ValueError("key check failed")
        return _verdict(True, data["result"]["readOnly"] == 0)
    if provider == "okx":
        if data["code"] != "0" or len(data["data"]) != 1:
            raise ValueError("key check failed")
        names = _names(data["data"][0]["perm"])
        return _verdict("read_only" in names, bool(names - {"read_only"}))
    if provider == "kucoin":
        if data["code"] != "200000":
            raise ValueError("key check failed")
        names = _names(data["data"]["permission"])
        return _verdict("General" in names, bool(names - {"General"}))
    if provider == "gemini":
        acts = _flag(data["isTrader"]) or _flag(data["isFundManager"]) or _flag(data.get("isAccountAdmin", False))
        return _verdict(_flag(data["isAuditor"]), acts)
    if provider == "deribit":
        names = set(data["result"]["scope"].split())
        # Anything else ("connection", "session:…", "ip:…") describes the login, not a permission.
        return _verdict(bool(names & {"trade:read", "trade:read_write"}), any(n.endswith(":read_write") for n in names))
    names = _names(data["scopes"])
    return _verdict("transfer:read" in names or "bridge:api_unrestricted" in names,
                    any(not name.endswith(":read") for name in names))


async def _privy(client) -> str:
    import httpx
    from aether_agentic.transfer_reads import privy_headers

    # A read-only secret may use every read except this one. A full secret may use it.
    response = await client.send(httpx.Request(
        "GET", "https://api.privy.io/v1/intents", params={"limit": 1}, headers=privy_headers()))
    # Privy can refuse for other reasons, such as an address rule. Only its own code settles the question.
    if response.status_code == 403:
        return READ_ONLY if "insufficient_app_secret_permissions" in response.text[:4096] else UNKNOWN
    response.raise_for_status()
    return CAN_ACT


async def key_access(provider: str) -> str:
    """Return ``read_only``, ``can_act``, ``no_key`` or ``unknown``. Never the key or the raw answer."""
    import httpx

    if provider in PUBLIC:
        return NO_KEY
    if provider == "stripe":  # A restricted key hides its exact permissions. Its prefix rules out a full key.
        if not settings["STRIPE_READ_KEY"].startswith("rk_"):
            return CAN_ACT
        return UNKNOWN
    if provider not in {"coinbase", "kraken", "binance", "bybit", "okx", "kucoin", "gemini", "deribit", "bridge", "privy"}:
        return UNKNOWN
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        if provider == "privy":
            return await _privy(client)
        return _read(provider, await read_json(client, lambda: _request(provider)))
