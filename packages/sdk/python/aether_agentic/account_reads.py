"""Local, private account history. Never accept endpoint URLs or keys from a plan."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from aether_agentic.http_reads import read_json
from aether_agentic.position_reads import _request as positions_request, dydx_subaccounts
from aether_agentic.venue_reads import PERPETUALS, VENUES, venue_page, venue_parts, venue_plan, venue_request

SUPPORTED = ("coinbase", "kraken", "robinhood", *VENUES)
MAX_ROWS = 100


def account_plan(accounts: dict, provider: str, symbol: str) -> dict:
    """Generate a reviewable plan from a packaged account mapping without opening an account."""
    if provider in VENUES:
        if symbol not in VENUES[provider]:
            raise ValueError("choose a supported instrument")
        return venue_plan(provider, symbol)
    if provider not in SUPPORTED:
        raise ValueError("unsupported account history provider")
    feed = dict(accounts[provider]["feed"])
    if symbol not in feed["instruments"]:
        raise ValueError("choose a reviewed account instrument")
    # Real fill endpoints do not promise a separate fee asset in every response.
    # Retain the amount without a unit until the operator verifies the denomination.
    feed.pop("metric_unit_paths", None)
    feed.pop("unit_aliases", None)
    feed["server_name"] = "account-history"
    return {provider: {"reader": "account", "feed": feed, "arguments": {"symbol": symbol}}}


def _request(provider, symbol, start, end, cursor, part=None):
    import httpx

    if provider in VENUES:
        return venue_request(provider, symbol, start, end, cursor, part)

    def iso(at):
        return at.isoformat().replace("+00:00", "Z")

    page = {"cursor": cursor} if cursor else {}
    if provider == "coinbase":
        return httpx.Request(
            "GET", "https://api.coinbase.com/api/v3/brokerage/orders/historical/fills",
            params={"product_ids": symbol, "start_sequence_timestamp": iso(start - timedelta(seconds=1)),
                    "end_sequence_timestamp": iso(end), "limit": MAX_ROWS, **page},
            headers={"Authorization": "Bearer " + os.environ["COINBASE_VIEW_JWT"]},
        )
    if provider == "kraken":
        path = "/0/private/TradesHistory"
        # Kraken uses POST even for this read-only history request.
        nonce = str(time.time_ns() // 1_000_000)
        body = urlencode({"nonce": nonce, "pair": symbol, "start": int(start.timestamp()) - 1,
                          "end": int(end.timestamp()) + 1, "with_cursor": "true",
                          "consolidate_taker": "false", "limit": MAX_ROWS, **page})
        message = path.encode() + hashlib.sha256((nonce + body).encode()).digest()
        secret = base64.b64decode(os.environ["KRAKEN_API_SECRET"], validate=True)
        signature = base64.b64encode(hmac.digest(secret, message, "sha512")).decode()
        return httpx.Request(
            "POST", "https://api.kraken.com" + path, content=body,
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "API-Key": os.environ["KRAKEN_API_KEY"], "API-Sign": signature},
        )
    if provider != "robinhood":
        raise ValueError("unknown account reader")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = os.environ["ROBINHOOD_API_KEY"]
    private = Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ["ROBINHOOD_PRIVATE_KEY"], validate=True))
    stamp = str(int(time.time()))
    request = httpx.Request(
        "GET", "https://trading.robinhood.com/api/v1/crypto/trading/orders/",
        params={"symbol": symbol, "state": "filled", "updated_at_start": iso(start - timedelta(seconds=1)),
                "updated_at_end": iso(end), "limit": MAX_ROWS, **page},
    )
    message = key.encode() + stamp.encode() + request.url.raw_path + b"GET"
    request.headers.update({"x-api-key": key, "x-timestamp": stamp,
                            "x-signature": base64.b64encode(private.sign(message)).decode()})
    return request


def _next(provider, data):
    if provider == "kraken":
        if data.get("error") != []:
            raise ValueError("Kraken history read failed")
        result = data["result"]
        # Do not mistake an older response without cursor support for complete coverage.
        page = result.get("cursor") or data.get("cursor") or {}
        return page.get("next")
    if provider == "robinhood":
        from urllib.parse import parse_qs, urlsplit
        if not data.get("next"):
            return None
        # Use only the opaque cursor. The next request always targets the fixed endpoint.
        tokens = parse_qs(urlsplit(data["next"]).query).get("cursor", [])
        if len(tokens) != 1:
            raise ValueError("invalid orders cursor")
        return tokens[0]
    if data.get("proof_token_required"):
        raise ValueError("Coinbase requires additional verification")
    return data.get("cursor")


async def account_history(feed, arguments, scope, window=None):
    """Return a whole bounded window or fail before any row is yielded."""
    import httpx

    provider = feed.provider
    symbol = arguments.get("symbol")
    expected = "perpetuals" if provider in PERPETUALS else "exchange"
    if (provider not in SUPPORTED or feed.public_sample or feed.category != expected
            or (provider in VENUES and symbol not in VENUES[provider])
            or set(arguments) != {"symbol"} or symbol not in feed.instruments
            or feed.activity != ("order" if provider == "robinhood" else "fill")):
        raise ValueError("review the private account reader and instrument")
    now = datetime.now(timezone.utc)
    start, end = window or (now - timedelta(days=1), now)
    if start.tzinfo is None or end.tzinfo is None or not start < end:
        raise ValueError("expected an ordered timezone-aware interval")
    seen, rows = {}, []
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        if provider == "dydx":
            listing = await read_json(client, lambda: positions_request("dydx", "positions", None, {}))
            parts = [state["subaccountNumber"] for state in dydx_subaccounts(listing)]
            if len(parts) > 50:
                raise ValueError("choose one subaccount with DYDX_SUBACCOUNT")
        else:
            parts = venue_parts(provider, start, now)
        for part in parts:
            await _read_part(client, feed, symbol, scope, start, end, part, seen, rows)
    return rows


async def _read_part(client, feed, symbol, scope, start, end, part, seen, rows):
    provider, cursor, cursors = feed.provider, None, set()
    for _ in range(10):
        page = cursor
        data = await read_json(client, lambda: _request(provider, symbol, start, end, page, part))
        if provider in VENUES:
            data, cursor = venue_page(provider, data, symbol, page, start, end)
        else:
            cursor = _next(provider, data)
        if provider == "coinbase" and any(f["trade_type"] != "FILL" for f in data["fills"]):
            raise ValueError("expected completed Coinbase fills")
        for row in feed.map_page(data, channel="rest", **scope):
            if row["dimensions"].get("instrument") != feed.instruments[symbol] or row.get("stage") != "filled":
                raise ValueError("unexpected or repeated account record")
            if (earlier := seen.get(row["record_id"])) is not None:
                # Deribit can hold one trade in both of its sets. Nothing else may repeat.
                if provider == "deribit" and earlier[0] != part and earlier[1] == row:
                    continue
                raise ValueError("unexpected or repeated account record")
            seen[row["record_id"]] = part, row
            if start <= datetime.fromisoformat(row["observed_at"]) < end:
                rows.append(row)
            if len(rows) > MAX_ROWS:
                raise ValueError("narrow account history to 100 records")
        if cursor is None or cursor == "":
            if provider == "kraken" and data["result"].get("count", 0) > len(seen):
                raise ValueError("incomplete Kraken history")
            return
        if not isinstance(cursor, str) or len(cursor) > 4096 or cursor in cursors:
            raise ValueError("invalid account cursor")
        cursors.add(cursor)
    raise ValueError("narrow history to at most ten pages")
