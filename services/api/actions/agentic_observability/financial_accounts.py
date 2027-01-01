"""Accounts a workspace connects so that Aether reads them itself.

Every read uses a fixed, reviewed reader of the Python SDK, scoped to the values of one
connection. Nothing here can trade, sign or move money, and a key that could is refused
wherever the provider says what a key may do. Credentials live in the credential platform.
They are never returned, logged or stored with the connection.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx

import actions.agentic_observability.sdk_path  # noqa: F401 - makes the next imports possible in a checkout
from aether_agentic import chain_reads
from aether_agentic.account_reads import ACCOUNTS, SUPPORTED, account_plan
from aether_agentic.feed_workflows import read_source
from aether_agentic.http_reads import RateLimited
from aether_agentic.key_checks import CAN_ACT, NO_KEY, UNKNOWN, key_access
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.payment_reads import payment_plan
from aether_agentic.position_reads import BALANCES, POSITIONS, position_plan
from aether_agentic.settings import use_settings
from aether_agentic.transfer_reads import PRIVY_ASSETS, transfer_plan
from aether_agentic.venue_reads import VENUES
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from actions.agentic_observability.mcp_feed import FeedSubject, MCPFeedObservation, account_feed, account_rights_source
from graph.onchain.rpc_gateway import RPCGateway
from ingestion.ingestion.feed_rights import current_source_rights
from repositories.lake import BronzeRepository
from repositories.repos import AdminRepository, TenantOwnedRepository
from shared.credentials.service import credential_service
from shared.credentials.types import ApiKeyCredential
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.agentic_observability.financial_accounts")

TABLE = "financial_connections"
MAX_CONNECTIONS = 50
TICK_S = 60.0
#: A scheduled pass and one that a person waits for. Both keep what they read and continue later.
PASS_S, REQUEST_S = 300.0, 40.0
CLAIM = timedelta(minutes=10)
INTERVAL = timedelta(hours=1)
SMALLEST = timedelta(minutes=1)
SOLANA = "solana:mainnet"


@dataclass(frozen=True)
class Value:
    name: str
    label: str
    secret: bool = False
    choices: tuple[str, ...] = ()
    #: Names the account itself, so another value is another account and not a new key.
    identity: bool = False


@dataclass(frozen=True)
class Provider:
    label: str
    values: tuple[Value, ...]
    #: What to choose at the provider so that the key can only read.
    key_help: str = ""
    step: timedelta = timedelta(hours=24)
    #: How long a provider may take to make a record final.
    lag: timedelta = timedelta(minutes=2)
    #: How far a pass reaches back over what it already read, for records that arrive late.
    overlap: timedelta = timedelta(minutes=10)
    chain: str = ""
    #: How far back the provider answers at all.
    keeps: timedelta = timedelta(days=3650)
    #: The provider can only be read from now backwards, so a smaller window is not a smaller read.
    newest_first: bool = False


def _key(prefix: str, *, passphrase: bool = False) -> tuple[Value, ...]:
    return (Value(prefix + "_API_KEY", "API key", True), Value(prefix + "_API_SECRET", "API secret", True),
            *((Value(prefix + "_PASSPHRASE", "Passphrase", True),) if passphrase else ()))


def _wallet(label: str, chain: str, step: int) -> Provider:
    return Provider(label, (Value("ACCOUNT_WALLET", "Wallet address", identity=True),), step=timedelta(hours=step),
                    lag=timedelta(minutes=45), chain=chain)


PROVIDERS: dict[str, Provider] = {
    "coinbase": Provider("Coinbase", (Value("COINBASE_KEY_NAME", "Key name"),
                                      Value("COINBASE_PRIVATE_KEY", "Private key", True)), "Choose only View."),
    "kraken": Provider("Kraken", _key("KRAKEN"), "Choose only the Query permissions."),
    "robinhood": Provider("Robinhood Crypto", (Value("ROBINHOOD_API_KEY", "API key", True),
                                               Value("ROBINHOOD_PRIVATE_KEY", "Private key", True)),
                          "Choose only the read permissions."),
    "alpaca": Provider("Alpaca", _key("ALPACA"), "Alpaca keys can trade. Use a read-only OAuth key if you have one."),
    "binance": Provider("Binance", _key("BINANCE"), "Choose only Enable Reading."),
    "bybit": Provider("Bybit", _key("BYBIT"), "Choose Read-Only."),
    "okx": Provider("OKX", _key("OKX", passphrase=True), "Choose only Read."),
    "gemini": Provider("Gemini", _key("GEMINI"), "Choose the Auditor role."),
    "bitget": Provider("Bitget", _key("BITGET", passphrase=True), "Choose Read-only."),
    "kucoin": Provider("KuCoin", _key("KUCOIN", passphrase=True), "Choose only General."),
    "gateio": Provider("Gate", _key("GATEIO"), "Choose Read Only for each product."),
    "deribit": Provider("Deribit", (Value("DERIBIT_CLIENT_ID", "Client ID"),
                                    Value("DERIBIT_CLIENT_SECRET", "Client secret", True)), "Choose only read scopes."),
    "hyperliquid": Provider("Hyperliquid", (Value("HYPERLIQUID_USER", "Account address", identity=True),)),
    "dydx": Provider("dYdX", (Value("DYDX_ADDRESS", "Account address", identity=True),)),
    "lighter": Provider("Lighter", (Value("LIGHTER_ACCOUNT", "Account index", identity=True),), newest_first=True),
    "gmx": Provider("GMX on Arbitrum", (Value("GMX_ACCOUNT", "Account address", identity=True),)),
    "stripe": Provider("Stripe", (Value("STRIPE_READ_KEY", "Restricted key", True),),
                       "Create a restricted key that can only read events and charges.", keeps=timedelta(days=29)),
    "privy": Provider("Privy wallet", (Value("PRIVY_APP_ID", "App ID", identity=True), Value("PRIVY_APP_SECRET", "App secret", True),
                                       Value("PRIVY_WALLET_ID", "Wallet ID", identity=True),
                                       Value("WALLET_TYPE", "Wallet type", choices=("ethereum", "solana"), identity=True)),
                      # A transfer keeps its creation time, so a later confirmation is found by reading again.
                      "Create a read-only app secret.", overlap=timedelta(hours=24)),
    "bridge": Provider("Bridge", (Value("BRIDGE_API_KEY", "API key", True),), "Choose only read scopes."),
    "circle": Provider("Circle Wallets", (Value("CIRCLE_API_KEY", "API key", True),),
                       "Create a restricted key and choose Read."),
    "fireblocks": Provider("Fireblocks", (Value("FIREBLOCKS_API_KEY", "API user ID"),
                                          Value("FIREBLOCKS_PRIVATE_KEY", "Private key", True),
                                          Value("FIREBLOCKS_REGION", "Region", choices=("us", "eu", "eu2"))),
                           "Give the API user the Viewer role."),
    "ethereum": _wallet("Ethereum wallet (USDC)", "1", 6),
    "base": _wallet("Base wallet (USDC)", "8453", 1),
    "optimism": _wallet("Optimism wallet (USDC)", "10", 1),
    "polygon": _wallet("Polygon wallet (USDC)", "137", 1),
    "solana": _wallet("Solana wallet (SOL)", SOLANA, 24),
}
#: Providers that do not say what a key may do. The person who connects has to confirm it.
UNCHECKED = frozenset({"robinhood", "alpaca", "bitget", "gateio", "stripe", "circle", "fireblocks"})


class ConnectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(max_length=32)
    label: str = Field(min_length=1, max_length=80)
    subject: FeedSubject
    values: dict[str, SecretStr] = Field(max_length=6)
    history_days: int = Field(7, strict=True, ge=1, le=30)
    #: Needed only where the provider does not say what the key may do.
    read_only_confirmed: bool = False

    @field_validator("label")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("expected a name")
        return value.strip()


class ChangeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "paused"] | None = None
    values: dict[str, SecretStr] | None = Field(None, max_length=6)
    read_only_confirmed: bool = False


class FinancialConnectionRepository(TenantOwnedRepository):
    def __init__(self) -> None:
        super().__init__(TABLE)

    async def read(self, tenant: str, connection: str) -> dict | None:
        return await self.for_tenant(tenant).find_by_id(connection)

    async def all(self, tenant: str) -> list[dict]:
        return await self.for_tenant(tenant).find_many(limit=MAX_CONNECTIONS + 1, sort_by="created_at", sort_order="asc")


def credential_ref(connection: str) -> str:
    return f"financial_account:{connection}"


def catalogue() -> list[dict]:
    return [{"id": name, "label": item.label, "key_help": item.key_help, "key_checked": name not in UNCHECKED,
             "needs_key": any(value.secret for value in item.values),
             "values": [{"name": v.name, "label": v.label, "secret": v.secret, "choices": list(v.choices)}
                        for v in item.values]} for name, item in PROVIDERS.items()]


def shown(row: dict) -> dict:
    return {name: row.get(name) for name in (
        "id", "provider", "label", "subject", "access", "status", "history_days", "created_at", "created_by",
        "checked_at", "state", "sources")}


def _given(provider: str, values: dict[str, SecretStr]) -> dict[str, str]:
    """Exactly the values the provider needs. An error names a field and never repeats its content."""
    fields = {value.name: value for value in PROVIDERS[provider].values}
    if values.keys() != fields.keys():
        raise HTTPException(status_code=422, detail="Expected: " + ", ".join(sorted(fields)))
    given = {}
    for name, secret in values.items():
        text = secret.get_secret_value().strip()
        if not text or len(text) > 8192 or "\0" in text or (fields[name].choices and text not in fields[name].choices):
            raise HTTPException(status_code=422, detail=f"Check the value of {fields[name].label}")
        given[name] = text
    return given


async def _access(provider: str, given: dict[str, str], confirmed: bool) -> str:
    if PROVIDERS[provider].chain:
        return NO_KEY
    try:
        async with asyncio.timeout(REQUEST_S):
            with use_settings(given):
                access = await key_access(provider)
    except RateLimited:
        raise HTTPException(status_code=503, detail="The provider is busy. Try again in a few minutes.") from None
    except httpx.HTTPStatusError as error:
        refused = error.response.status_code in {400, 401, 403}
        raise HTTPException(status_code=422 if refused else 502, detail=(
            "The provider refused this key." if refused else "The provider did not answer.")) from None
    except (httpx.HTTPError, TimeoutError):
        raise HTTPException(status_code=502, detail="The provider did not answer.") from None
    except (ValueError, KeyError, TypeError):
        # The reason could quote a value, so it stays out of the answer.
        raise HTTPException(status_code=422, detail="This key could not be checked. Check its values and permissions.") from None
    if access == CAN_ACT:
        raise HTTPException(status_code=422, detail="This key can trade or move money. Connect a key that can only read.")
    if access == UNKNOWN and not confirmed:
        raise HTTPException(status_code=409, detail=(
            "This provider does not say what the key may do. Confirm that it can only read."))
    return access


async def _store(tenant: str, connection: str, given: dict[str, str]) -> None:
    secret = ApiKeyCredential(api_key=SecretStr(json.dumps(given)))
    await credential_service.rotate(tenant, credential_ref(connection), secret)
    # Somebody may have disconnected the account in the meantime. A key never outlives its connection.
    if await FinancialConnectionRepository().read(tenant, connection) is None:
        await credential_service.delete(tenant, credential_ref(connection))
        raise HTTPException(status_code=409, detail="This account was disconnected.")


def _same_account(provider: str, old: dict[str, str], new: dict[str, str]) -> bool:
    """A provider that names the account only through its key cannot be told apart here."""
    def spelled(value: str) -> str:
        return value.lower() if value[:2].lower() == "0x" else value

    return all(spelled(old[v.name]) == spelled(new[v.name]) for v in PROVIDERS[provider].values if v.identity)


async def _allowed(tenant: str, subject: FeedSubject) -> str | None:
    if not await subject.exists_in(tenant):
        return "subject_missing"
    return None if await subject.permits_link(tenant) else "consent_missing"


async def connect(tenant: str, given: ConnectInput, actor: str) -> dict:
    if given.provider not in PROVIDERS:
        raise HTTPException(status_code=422, detail="Unknown provider")
    values = _given(given.provider, given.values)
    refusal = await _allowed(tenant, given.subject)
    if refusal == "subject_missing":
        raise HTTPException(status_code=422, detail="Unknown subject for this tenant and kind")
    if refusal:
        raise HTTPException(status_code=403, detail="Financial activity consent required")
    repository = FinancialConnectionRepository()
    if len(await repository.all(tenant)) >= MAX_CONNECTIONS:
        raise HTTPException(status_code=409, detail=f"A workspace can connect {MAX_CONNECTIONS} accounts")
    access = await _access(given.provider, values, given.read_only_confirmed)
    connection = uuid.uuid4().hex
    row = {
        "tenant_id": tenant, "provider": given.provider, "label": given.label, "subject": given.subject.model_dump(),
        # A flat copy, so that erasing a person finds the connection.
        "subject_id": given.subject.id, "access": access, "status": "active", "history_days": given.history_days,
        "created_by": actor, "updated_by": actor, "revision": 1, "claimed_until": None, "checked_at": None,
        "state": "new", "sources": {}}
    # The row comes first: a credential must never exist without a connection that can remove it.
    if not await repository.insert_if_absent(connection, row, tenant):
        raise HTTPException(status_code=409, detail="Try again")
    try:
        await _store(tenant, connection, values)
    except BaseException:
        # The key goes first. If that fails, the connection stays so that somebody can still remove both.
        await credential_service.delete(tenant, credential_ref(connection))
        await repository.delete(connection)
        raise
    metrics.increment("financial_account_connected_total", labels={"provider": given.provider})
    return row


async def change(tenant: str, connection: str, given: ChangeInput, actor: str) -> dict | None:
    repository = FinancialConnectionRepository()
    row = await repository.read(tenant, connection)
    if row is None:
        return None
    # A pass that is running stops at its next save, because it holds the old revision.
    changed = {**row, "revision": row["revision"] + 1, "claimed_until": None, "updated_by": actor}
    if given.status:
        changed["status"] = given.status
    if given.values is not None:
        values = _given(row["provider"], given.values)
        stored = await credential_service.reveal(tenant, credential_ref(connection))
        if stored is None:
            changed["sources"] = {}  # Nothing says which account was read before, so start again.
        elif not _same_account(row["provider"], json.loads(stored), values):
            raise HTTPException(status_code=409, detail="This is another account. Connect it as a new one.")
        changed["access"] = await _access(row["provider"], values, given.read_only_confirmed)
        changed["state"], changed["checked_at"] = "new", None
    if not await repository.replace_if_matches(connection, changed, tenant, {"revision": row["revision"]}):
        raise HTTPException(status_code=409, detail="The connection changed. Read it again.")
    if given.values is not None:
        await _store(tenant, connection, values)
    return changed


async def disconnect(tenant: str, connection: str) -> bool:
    """Remove the key and the connection. Reports already received stay, like any other evidence."""
    repository = FinancialConnectionRepository()
    if await repository.read(tenant, connection) is None:
        return False
    await credential_service.delete(tenant, credential_ref(connection))
    removed = await repository.delete(connection)
    # A new key may have been stored between the two.
    await credential_service.delete(tenant, credential_ref(connection))
    return removed


async def disconnect_all(tenant: str) -> int:
    """Remove every account of a workspace that is being erased. A repeated call continues."""
    repository, removed = FinancialConnectionRepository(), 0
    while rows := await repository.all(tenant):
        for row in rows:
            removed += await disconnect(tenant, row["id"])
    return removed


def sources(row: dict, values: dict[str, str]) -> dict[str, dict]:
    """The reviewed readers of one connection, by a short stable name."""
    provider, found = row["provider"], {}
    if provider in SUPPORTED:
        symbols = VENUES[provider] if provider in VENUES else ACCOUNTS[provider]["feed"]["instruments"]
        found |= {f"fills-{symbol}": account_plan(None, provider, symbol)[provider] for symbol in symbols}
        for kind, group in (("positions", POSITIONS), ("balances", BALANCES)):
            if provider in group:
                found[kind] = position_plan(provider, kind)[f"{provider}_{kind}"]
    elif provider == "stripe":
        found["payments"] = payment_plan("stripe")["stripe_payments"]
    elif provider == "privy":
        solana = values["WALLET_TYPE"] == "solana"
        for chain, assets in PRIVY_ASSETS.items():
            if (chain == "solana") == solana:
                found |= {f"transfers-{chain}-{asset}": next(iter(transfer_plan("privy", chain, asset).values()))
                          for asset in assets}
    elif PROVIDERS[provider].chain:
        found["transfers"] = chain_reads.chain_plan(provider, "ACCOUNT")[provider]
    else:
        found["transfers"] = next(iter(transfer_plan(provider).values()))
    return found


async def _wallet_rows(tenant: str, provider: str, case: dict, address: str, window) -> list[dict]:
    """Read a wallet through the workspace's own node, or the platform's. Never an address a caller chose."""
    chain = PROVIDERS[provider].chain
    gateway = await RPCGateway.for_tenant(tenant, chain)

    async def rpc(method, params):
        solana = provider == "solana"
        answer = await gateway.execute(chain, "sol_" + method if solana else method, params, "svm" if solana else "evm")
        if answer.get("result") is None:
            raise ValueError("incomplete RPC response")
        return answer["result"]

    try:
        if provider == "solana":
            rows = await chain_reads._solana(rpc, address, window)
        else:
            rows = await chain_reads._evm(rpc, provider, address, None, None, window)
    finally:
        await gateway.close()
    if len(rows) > 100 or len({row["event"] for row in rows}) != len(rows):
        raise ValueError("narrow the wallet window")
    return MCPFeed(**case["feed"]).map_page(rows, channel="rpc", tenant_id=tenant)


async def _read(row: dict, values: dict[str, str], case: dict, window) -> list[dict]:
    if PROVIDERS[row["provider"]].chain:
        return await _wallet_rows(row["tenant_id"], row["provider"], case, values["ACCOUNT_WALLET"], window)
    with use_settings(values):
        return [item async for item in read_source(case, tenant_id=row["tenant_id"], window=window)]


async def _windows(row: dict, values: dict[str, str], case: dict, start: datetime, end: datetime
                   ) -> AsyncIterator[tuple[datetime, list[dict] | None]]:
    """Read forward in complete windows. A busy one is halved until it fits, or given as None if it never does."""
    provider = PROVIDERS[row["provider"]]
    step = provider.step
    while start < end:
        until = min(start + step, end)
        while True:
            try:
                found = await _read(row, values, case, (start, until))
                break
            except ValueError as error:
                if str(error) == "Solana page limit":
                    # Too much happened since. Give up the oldest half, because only later windows are within reach.
                    found = None
                    if (until - start) / 2 >= SMALLEST:
                        until = start + (until - start) / 2
                    break
                if not str(error).startswith("narrow"):
                    raise
                if provider.newest_first or (until - start) / 2 < SMALLEST:
                    found = None
                    break
                until = start + (until - start) / 2
        yield until, found
        # A busy stretch is rarely alone, so grow back slowly.
        step = min(provider.step, (until - start) * 2)
        start = until


async def _corrected(tenant: str, feed: str, records: list[str]) -> dict[str, MCPFeedObservation]:
    """The last correction of each of these records that this connection already sent."""
    latest: dict[str, MCPFeedObservation] = {}
    for at in range(0, len(records), 100):
        before = None
        while True:
            rows = await BronzeRepository("sdk_events").find_feed_page(
                tenant, before=before, limit=1000, corrects=records[at:at + 100])
            for row in rows:  # Newest first.
                data = (row["payload"].get("properties") or {}).get("mcpFeed") or {}
                if data.get("integration_id") == feed:
                    latest.setdefault(data["supersedes_record_id"], MCPFeedObservation.model_validate(data))
            if len(rows) < 1000:
                break
            before = (rows[-1]["created_at"], rows[-1]["id"])
    return latest


async def _submit(row: dict, source: str, found: list[dict]) -> None:
    from actions.agentic_observability.routes import accept_observation

    # Two connected accounts can hold both sides of one trade, so each connection is its own series.
    feed = account_feed(row["id"], source)
    governed_by = account_rights_source(row["id"])
    corrected = await _corrected(row["tenant_id"], feed, sorted({item["record_id"] for item in found}))
    for item in found:
        report = {**item, "integration_id": feed, "subject": row["subject"]}
        last = corrected.get(report["record_id"])
        if last is None:
            try:
                await accept_observation(row["tenant_id"], MCPFeedObservation(**report), rights_source=governed_by)
                continue
            except HTTPException as error:
                if error.status_code != 409:
                    raise
        # The provider now says something else about a record, maybe what it said at first.
        # Naming the statement before it keeps a value that returns apart from its first report.
        content = json.dumps([report, last and last.record_id], sort_keys=True, separators=(",", ":"))
        changed = MCPFeedObservation(**{
            **report, "record_id": hashlib.sha256(content.encode()).hexdigest(),
            "supersedes_record_id": report["record_id"]})
        if last is None or changed.model_copy(update={"record_id": last.record_id}) != last:
            await accept_observation(row["tenant_id"], changed, rights_source=governed_by)


def _state(error: Exception) -> str:
    from actions.agentic_observability.routes import SourceRightsRefused

    if isinstance(error, RateLimited):
        return "busy"
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return "refused" if code in {401, 403} else "busy" if code == 429 else "unavailable"
    if isinstance(error, SourceRightsRefused):
        return "rights_missing"
    if isinstance(error, HTTPException):
        return "consent_missing" if error.status_code == 403 else "not_accepted"
    if isinstance(error, (httpx.HTTPError, RuntimeError, OSError)):
        return "unavailable"
    # Anything else went wrong on our side, so the provider is not blamed for it.
    return "unreadable" if isinstance(error, (ValueError, LookupError, TypeError, ArithmeticError)) else "failed"


def _due(row: dict, now: datetime) -> bool:
    if row["status"] != "active":
        return False
    checked = row.get("checked_at")
    return not checked or row.get("state") == "continues" or now - datetime.fromisoformat(checked) >= INTERVAL


async def sync(tenant: str, connection: str, *, now: datetime | None = None, seconds: float = REQUEST_S,
               only_due: bool = False) -> dict | None:
    """Read what is new. Returns None when there is nothing to do or another pass holds the connection."""
    now, repository = now or datetime.now(timezone.utc), FinancialConnectionRepository()
    row = await repository.read(tenant, connection)
    if not row or row["status"] != "active" or (only_due and not _due(row, now)):
        return None
    held = row.get("claimed_until")
    if held and datetime.fromisoformat(held) > now:
        return None
    mine = {**row, "claimed_until": (now + CLAIM).isoformat(), "sources": dict(row.get("sources") or {})}
    if not await repository.replace_if_matches(connection, mine, tenant, {"revision": row["revision"], "claimed_until": held}):
        return None
    holder = {"revision": row["revision"], "claimed_until": mine["claimed_until"]}

    async def save() -> bool:
        return await repository.replace_if_matches(connection, mine, tenant, holder)

    states: list[str] = []
    try:
        states = await _pass(tenant, mine, save, now, seconds)
    except Exception as error:  # noqa: BLE001 - one connection never stops the next
        logger.warning("financial account check failed: %s", type(error).__name__)
        metrics.increment("financial_account_sync_errors_total")
        states = ["failed"]
    mine["state"] = next((s for s in ("continues", *states) if s in states and s != "current"), "current")
    mine["checked_at"], mine["claimed_until"] = now.isoformat(), None
    await save()
    return mine


def _gap(known: dict, start: datetime, end: datetime) -> None:
    """Say which time could not be read, instead of stopping there for good or passing over it."""
    if start < end:
        known["gaps"] = [*known.get("gaps", ()), {"from": start.isoformat(), "until": end.isoformat()}][-20:]


def _turn(known: dict) -> tuple[bool, str]:
    """What is unfinished goes first, and the one that went first longest ago before the others.

    A source that got nowhere with a whole pass to itself only takes its turn among all the others.
    """
    return known.get("state") != "continues" or "yields" in known, known.get("led") or ""


async def _pass(tenant: str, row: dict, save, now: datetime, seconds: float) -> list[str]:
    refusal = await _allowed(tenant, FeedSubject(**row["subject"]))
    if refusal:
        return [refusal]
    if not (await current_source_rights(tenant, account_rights_source(row["id"]))).allowed:
        return ["rights_missing"]  # Nothing is read from the provider either.
    secret = await credential_service.reveal(tenant, credential_ref(row["id"]))
    if secret is None:
        return ["key_missing"]
    values, provider, states = json.loads(secret), PROVIDERS[row["provider"]], []
    deadline = asyncio.get_running_loop().time() + seconds
    first = datetime.fromisoformat(row["created_at"]) - timedelta(days=row["history_days"])
    leads = True
    for name, case in sorted(sources(row, values).items(), key=lambda item: _turn(row["sources"].get(item[0]) or {})):
        known = dict(row["sources"].get(name) or {"through": None, "reports": 0})
        stuck = False
        try:
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError
            async with asyncio.timeout_at(deadline):
                if case["reader"] == "position":
                    taken = known["through"] and now - datetime.fromisoformat(known["through"])
                    if row["state"] == "continues" and taken and taken < INTERVAL:
                        continue
                if leads:
                    known["led"], leads, stuck = datetime.now(timezone.utc).isoformat(), False, True
                if case["reader"] == "position":
                    found = await _read(row, values, case, None)
                    await _submit(row, name, found)
                    known["reports"] += len(found)
                    known["through"] = now.isoformat()
                else:
                    through = datetime.fromisoformat(known["through"]) if known["through"] else None
                    start = max(first, through - provider.overlap) if through else first
                    if known.get("resume"):  # The last pass stopped here, maybe inside the overlap.
                        start = max(start, datetime.fromisoformat(known["resume"]))
                    kept = now - provider.keeps
                    if start < kept:
                        _gap(known, through or first, kept)
                        start = kept
                    async for until, found in _windows(row, values, case, start, now - provider.lag):
                        if found is None:
                            _gap(known, through or start, until)
                        await _submit(row, name, found or [])
                        # Progress counts only after every report of the window was accepted.
                        if through is None or until > through:
                            known["through"] = until.isoformat()
                            # Reports inside the overlap were counted before.
                            known["reports"] += sum(through is None or datetime.fromisoformat(item["observed_at"]) >= through
                                                    for item in found or ())
                            through = until
                        known["resume"], stuck = until.isoformat(), False
                        known.pop("yields", None)
                        row["sources"] = {**row["sources"], name: known}
                        if not await save():
                            return ["changed"]
                        if until < now - provider.lag and asyncio.get_running_loop().time() >= deadline:
                            raise TimeoutError
                    known.pop("resume", None)
            known["state"] = "gaps" if known.get("gaps") else "current"
            known.pop("yields", None)
        except TimeoutError:
            known["state"] = "continues"
            if stuck:
                known["yields"] = True
        except Exception as error:  # noqa: BLE001 - one source never stops the next
            known["state"] = _state(error)
            metrics.increment("financial_account_sync_errors_total")
            logger.warning("financial account source %s of %s: %s", name, row["provider"], type(error).__name__)
        row["sources"] = {**row["sources"], name: known}
        states.append(known["state"])
    return states


async def known_accounts(tenant: str) -> list[str]:
    """Every account a stored report may come from: those connected now, and those a grant was ever given for.

    Disconnecting an account removes its row but keeps its reports, and a withdrawn grant still governs them.
    """
    from connectors.integrations.data_rights.service import data_rights_service

    prefix = account_rights_source("")
    granted = [grant.source_id for grant in await data_rights_service.list_grants(tenant_id=tenant)]
    return list(dict.fromkeys([
        *(row["id"] for row in await FinancialConnectionRepository().all(tenant)),
        *(source.removeprefix(prefix) for source in granted if source.startswith(prefix))]))


async def subject_connections(tenant: str, refs) -> list[str]:
    return [row["id"] for row in await FinancialConnectionRepository().all(tenant) if row["subject_id"] in refs]


async def forget_keys(tenant: str, connections: list[str]) -> None:
    """Remove stored keys during an erasure. The erasure plane removes the rows."""
    for connection in connections:
        await credential_service.delete(tenant, credential_ref(connection))


async def sync_due(now: datetime | None = None) -> int:
    done, repository = 0, FinancialConnectionRepository()
    for tenant in await repository.distinct_tenant_ids():
        if await AdminRepository().is_suspended(tenant):
            continue
        for row in await repository.all(tenant):
            # Earlier accounts can take minutes, so each claim starts at its own time.
            if _due(row, now or datetime.now(timezone.utc)):
                done += await sync(tenant, row["id"], now=now, seconds=PASS_S, only_due=True) is not None
    return done


async def run_financial_account_loop(interval_seconds: float = TICK_S) -> None:
    while True:
        try:
            await sync_due()
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - a loop must never die on one pass
            logger.warning("financial account pass failed: %s", type(error).__name__)
            metrics.increment("financial_account_sync_errors_total")
        await asyncio.sleep(interval_seconds)
