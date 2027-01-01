"""Transfers from wallet and stablecoin payment providers, through fixed read-only endpoints.

Each report states one phase of one transfer. A provider that converts between assets reports
what left and what arrived as separate amounts. An asset outside the reviewed list is counted,
never named or priced.
"""
from __future__ import annotations

import base64
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from aether_agentic.assets import CODES, resolve_token
from aether_agentic.http_reads import read_json
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.settings import settings
from aether_agentic.signing import fireblocks_headers
from aether_agentic.venue_reads import _scaled

TRANSFERS = ("privy", "bridge", "circle", "fireblocks")
PRIVY_ASSETS = {
    "ethereum": ("eth", "usdc", "usdt"), "base": ("eth", "usdc"), "arbitrum": ("eth", "usdc"),
    "optimism": ("eth", "usdc"), "polygon": ("pol", "usdc"), "solana": ("sol", "usdc"),
}
MAX_ROWS = 100
# These providers filter by creation time only. Look this far back for a later change of state.
LOOKBACK = timedelta(days=7)
_CHAIN_IDS = {"ETH": 1, "BASE": 8453, "ARB": 42161, "OP": 10, "MATIC": 137}
_NATIVE = {"ETH": "ETH", "BASE": "ETH", "ARB": "ETH", "OP": "ETH", "MATIC": "POL", "SOL": "SOL", "AVAX": "AVAX"}
_STAGES = {
    "privy": {"pending": "pending", "broadcasted": "submitted", "confirmed": "confirmed", "finalized": "settled",
              "failed": "failed", "execution_reverted": "failed", "provider_error": "failed", "replaced": "cancelled"},
    "bridge": {"awaiting_funds": "requested", "in_review": "pending", "kyc_required": "pending",
               "kyc_in_review": "pending", "developer_kyb_required": "pending", "funds_received": "pending",
               "payment_submitted": "submitted", "payment_processed": "settled", "undeliverable": "failed",
               "returned": "reversed", "missing_return_policy": "reversed", "refund_in_flight": "reversed",
               "refund_failed": "reversed", "refunded": "reversed", "canceled": "cancelled", "error": "failed"},
    "circle": {"INITIATED": "requested", "QUEUED": "pending", "CLEARED": "approved", "SENT": "submitted",
               "STUCK": "pending", "CONFIRMED": "pending", "COMPLETE": "confirmed", "FAILED": "failed",
               "DENIED": "denied", "CANCELLED": "cancelled"},
    "fireblocks": {"SUBMITTED": "requested", "PENDING_AML_SCREENING": "pending", "PENDING_ENRICHMENT": "pending",
                   "PENDING_AUTHORIZATION": "pending", "QUEUED": "pending", "PENDING_SIGNATURE": "pending",
                   "SIGNED": "approved",
                   "PENDING_3RD_PARTY_MANUAL_APPROVAL": "pending", "PENDING_3RD_PARTY": "pending",
                   "BROADCASTING": "submitted", "CONFIRMING": "pending", "COMPLETED": "confirmed",
                   "CANCELLING": "pending", "CANCELLED": "cancelled", "BLOCKED": "denied", "REJECTED": "denied",
                   "FAILED": "failed"},
}


def transfer_plan(provider: str, chain: str | None = None, asset: str | None = None) -> dict:
    """Generate a reviewable plan. Only Privy asks for a network and an asset, because its history needs both."""
    if provider not in TRANSFERS:
        raise ValueError("unsupported transfer provider")
    if provider == "privy":
        if asset not in PRIVY_ASSETS.get(chain, ()):
            raise ValueError("choose a supported network and asset")
        name, arguments, dimensions = f"privy-{chain}-{asset}", {"chain": chain, "asset": asset}, {"network": chain}
    elif chain or asset:
        raise ValueError("this provider reports every network and asset")
    else:
        name, arguments, dimensions = provider, {}, {}
    metrics = {"amount": "/amount", "received": "/received", "net_flow": "/net_flow", "fee": "/fee",
               "unlisted_asset": "/unlisted"}
    feed = dict(
        provider=provider, integration_id=f"{name}-transfers-v1", server_name="transfer-history",
        tool_name="read_transfers", category="payment", activity="transfer", rows="", timestamp="/at",
        id_paths=["/id", "/state"], correlation_namespace=f"{name}-transfer-v1", correlation_paths=["/id"],
        dimensions=dimensions, metrics=metrics, optional_metrics=list(metrics), metric_units={"unlisted_asset": "count"},
        metric_unit_paths={"amount": "/unit", "received": "/received_unit", "net_flow": "/unit", "fee": "/fee_unit"},
        unit_aliases={code: code for code in sorted(CODES)}, stage_path="/state", stages=_STAGES[provider])
    return {name.replace("-", "_") + "_transfers": {"reader": "transfer", "arguments": arguments, "feed": feed}}


def _row(key, state, at, unit, amount=None, *, direction=None, received=None, received_unit=None,
         fee=None, fee_unit=None) -> dict:
    """Keep an amount only when its asset is known. Direction is set only where the provider states it."""
    row = {"id": key, "state": state, "at": at}
    if unit in CODES and amount not in (None, ""):
        if str(amount).startswith("-"):
            raise ValueError("expected an unsigned transfer amount")
        row |= {"unit": unit, "amount": amount}
        if direction:
            row["net_flow"] = amount if direction > 0 else "-" + str(amount)
    else:
        row["unlisted"] = 1
    if received_unit in CODES and received not in (None, ""):
        row |= {"received": received, "received_unit": received_unit}
    if fee_unit in CODES and fee not in (None, ""):
        row |= {"fee": fee, "fee_unit": fee_unit}
    return row


def _code(value) -> str | None:
    code = value.upper() if isinstance(value, str) else None
    return code if code in CODES else None


def _identifier(name: str) -> str:
    value = settings[name]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("expected a provider identifier")
    return value


def _milliseconds(at: datetime) -> int:
    return int(at.replace(microsecond=0).timestamp()) * 1000 + at.microsecond // 1000


def privy_headers() -> dict[str, str]:
    app = _identifier("PRIVY_APP_ID")
    pair = f"{app}:{settings['PRIVY_APP_SECRET']}"
    return {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode(), "privy-app-id": app}


async def _pages(client, build, take, limit: int = 20):
    """Follow a fixed endpoint. ``take`` returns the items and the next cursor of one page."""
    cursor, seen = None, set()
    for _ in range(limit):
        page = cursor
        items, cursor = take(await read_json(client, lambda: build(page)))
        yield items
        if not cursor:
            return
        if not isinstance(cursor, str) or len(cursor) > 4096 or cursor in seen:
            raise ValueError("invalid transfer cursor")
        seen.add(cursor)
    raise ValueError("narrow the transfer window")


async def _privy(client, arguments, start, end) -> list[dict]:
    import httpx

    wallet, chain, asset = _identifier("PRIVY_WALLET_ID"), arguments["chain"], arguments["asset"]
    url, headers = f"https://api.privy.io/v1/wallets/{quote(wallet, safe='')}/transactions", privy_headers()

    def build(cursor):
        return httpx.Request("GET", url, headers=headers, params={
            "chain": chain, "asset": asset, "limit": 100, **({"cursor": cursor} if cursor else {})})

    rows, latest = [], None
    async for items in _pages(client, build, lambda data: (data["transactions"], data["next_cursor"])):
        for item in items:
            at = int(item["created_at"])
            # Stopping early is safe only while the answer runs from newest to oldest.
            if item["wallet_id"] != wallet or (latest is not None and at > latest):
                raise ValueError("unexpected wallet history")
            latest = at
            detail = item["details"]
            if detail is None or not start.timestamp() * 1000 <= at < end.timestamp() * 1000:
                continue
            if detail["type"] not in {"transfer_sent", "transfer_received"} or detail["asset"] != asset:
                raise ValueError("unexpected wallet transfer")
            key = item["privy_transaction_id"] or item["transaction_hash"]
            sent = detail["type"] == "transfer_sent"
            # A transfer between two wallets of one app appears in both histories. Each side is its own report.
            rows.append(_row(f"{wallet}:{key}:{'out' if sent else 'in'}", item["status"], at, _code(asset),
                             _scaled(detail["raw_value"], int(detail["raw_value_decimals"])), direction=-1 if sent else 1))
        if latest is not None and latest < start.timestamp() * 1000:
            break
    return rows


async def _bridge(client, start, end) -> list[dict]:
    import httpx

    headers = {"Api-Key": settings["BRIDGE_API_KEY"]}

    def build(cursor):
        # The bounds are exclusive.
        return httpx.Request("GET", "https://api.bridge.xyz/v0/transfers", headers=headers, params={
            "updated_after_ms": _milliseconds(start) - 1, "updated_before_ms": _milliseconds(end) + 1, "limit": 100,
            **({"starting_after": cursor} if cursor else {})})

    def take(data):
        items = data["data"]
        return items, items[-1]["id"] if len(items) >= 100 else None

    rows = []
    async for items in _pages(client, build, take):
        for item in items:
            receipt = item.get("receipt") or {}
            source, target = _code(item["source"]["currency"]), _code(item["destination"]["currency"])
            delivered = item["state"] == "payment_processed"
            rows.append(_row(
                item["id"], item["state"], item["updated_at"], source, receipt.get("initial_amount") or item["amount"],
                received=receipt.get("final_amount") if delivered else None,
                received_unit=_code(receipt["final_amount_currency"]) if receipt.get("final_amount_currency") else target,
                fee=receipt.get("exchange_fee"), fee_unit=_code(receipt.get("exchange_fee_currency"))))
    return rows


async def _circle_asset(client, headers, item, known) -> str | None:
    """Resolve a token by its contract, because any contract can choose the symbol USDC."""
    import httpx

    token = item.get("tokenId")
    if not token:
        return None
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", token):
        raise ValueError("unexpected token reference")
    if token not in known:
        if len(known) >= 50:
            raise ValueError("narrow the transfer window")
        data = await read_json(client, lambda: httpx.Request(
            "GET", f"https://api.circle.com/v1/w3s/tokens/{token}", headers=headers))
        found = data["data"]["token"]
        network = found["blockchain"]
        if found["isNative"]:
            known[token] = _NATIVE.get(network)
        elif network in _CHAIN_IDS and re.fullmatch(r"0x[0-9a-fA-F]{40}", found.get("tokenAddress") or ""):
            contract = resolve_token(_CHAIN_IDS[network], found["tokenAddress"])
            known[token] = _code(contract["asset"]) if contract and contract["form"] == "native" else None
        else:
            known[token] = None
    return known[token]


async def _circle(client, start, end) -> list[dict]:
    import httpx

    headers = {"Authorization": "Bearer " + settings["CIRCLE_API_KEY"]}

    def iso(at):
        return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def build(cursor):
        return httpx.Request("GET", "https://api.circle.com/v1/w3s/transactions", headers=headers, params={
            "from": iso(start - LOOKBACK), "to": iso(end), "order": "DESC", "pageSize": 50, "operation": "TRANSFER",
            **({"pageAfter": cursor} if cursor else {})})

    def take(data):
        items = data["data"]["transactions"]
        return items, items[-1]["id"] if len(items) >= 50 else None

    rows, known = [], {}
    async for items in _pages(client, build, take, 40):
        for item in items:
            at = datetime.fromisoformat(item["updateDate"].replace("Z", "+00:00"))
            if not start <= at < end:
                continue
            amounts = item.get("amounts") or []
            unit = await _circle_asset(client, headers, item, known) if len(amounts) == 1 else None
            rows.append(_row(item["id"], item["state"], item["updateDate"], unit, amounts[0] if unit else None,
                             direction={"INBOUND": 1, "OUTBOUND": -1}[item["transactionType"]],
                             fee=item.get("networkFee"), fee_unit=_NATIVE.get(item["blockchain"])))
    return rows


async def _fireblocks(client, start, end) -> list[dict]:
    import httpx

    host = settings.get("FIREBLOCKS_REGION", "us")
    host = {"us": "api", "eu": "eu-api", "eu2": "eu2-api"}[host]
    first, seen, rows = _milliseconds(start - LOOKBACK) - 1, set(), []

    def build(cursor):
        target = "/v1/transactions?" + urlencode({
            "after": first, "before": cursor or _milliseconds(end) + 1, "orderBy": "createdAt", "sort": "DESC",
            "limit": 200})
        return httpx.Request("GET", f"https://{host}.fireblocks.io{target}", headers=fireblocks_headers(target))

    def take(items):
        # The continuation is a response header. The oldest creation time gives the same place without one.
        return items, str(int(items[-1]["createdAt"]) + 1) if len(items) >= 200 else None

    async for items in _pages(client, build, take):
        for item in items:
            at = int(item["lastUpdated"])
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            if item["operation"] != "TRANSFER" or not start.timestamp() * 1000 <= at < end.timestamp() * 1000:
                continue
            unit, info, fee = item["assetId"], item.get("amountInfo") or {}, item.get("feeInfo") or {}
            rows.append(_row(item["id"], item["status"], at, unit if unit in CODES else None, info.get("amount"),
                             received=info.get("netAmount"), received_unit=unit if unit in CODES else None,
                             fee=fee.get("networkFee"), fee_unit=item.get("feeCurrency")))
    return rows


async def transfer_history(case, scope, window=None) -> list[dict]:
    """Read one complete window, or fail before returning any row."""
    import httpx

    feed, arguments = MCPFeed(**case["feed"]), case.get("arguments") or {}
    if set(arguments) - {"chain", "asset"}:
        raise ValueError("review the transfer reader")
    expected = next(iter(transfer_plan(feed.provider, **arguments).values()))["feed"]
    if {k: v for k, v in case["feed"].items() if k not in ("subject_alias", "role_paths")} != expected:
        raise ValueError("use the reviewed transfer mapping")
    now = datetime.now(timezone.utc)
    start, end = window or (now - timedelta(days=1), now)
    if start.tzinfo is None or end.tzinfo is None or not start < end:
        raise ValueError("expected an ordered timezone-aware interval")
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        if feed.provider == "privy":
            rows = await _privy(client, arguments, start, end)
        else:
            rows = await {"bridge": _bridge, "circle": _circle, "fireblocks": _fireblocks}[feed.provider](client, start, end)
    mapped = [row for row in feed.map_page(rows, channel="rest", **scope)
              if start <= datetime.fromisoformat(row["observed_at"]) < end] if rows else []
    if len({row["record_id"] for row in mapped}) != len(mapped):
        raise ValueError("repeated transfer")
    if len(mapped) > MAX_ROWS:
        raise ValueError("narrow the transfer window to 100 records")
    return mapped
