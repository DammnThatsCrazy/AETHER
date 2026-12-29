"""Map already authenticated provider records to read-only agent observations.

Callers supply the account integration and a stable *record* ID (e.g. transaction
plus log index). Never forward the raw response, credentials, or payment headers.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Mapping

from aether_agentic.agentic import AgentEventEnvelope, build_agent_event

# Native fields in a single account fill from each venue's REST history.
_FILL_FIELDS = {
    "hyperliquid": ("coin", "px", "sz", "side"),
    "dydx": ("market", "price", "size", "side"),
    "bybit": ("symbol", "execPrice", "execQty", "side"),
    "okx": ("instId", "fillPx", "fillSz", "side"),
    "binance": ("symbol", "price", "qty", "side"),
    "deribit": ("instrument_name", "price", "amount", "direction"),
}
_EVM_SOURCES = {"alchemy", "quicknode", "infura", "ankr"}
_TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 256 or not value.isprintable():
        raise ValueError("Expected a non-empty provider identifier")
    return value.strip()


def _decimal(value: Any) -> str:
    if isinstance(value, (bool, float)) or not isinstance(value, (str, Decimal, int)):
        raise ValueError("Expected a decimal string or integer")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal") from exc
    if not number.is_finite() or number < 0:
        raise ValueError("Expected a finite nonnegative decimal")
    return str(number)


def _atomic(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > 78:
        raise ValueError("Expected an unsigned integer in atomic units")
    return value


def _evm_transfer(log: Mapping[str, Any]) -> dict[str, str]:
    topics, data = log.get("topics"), _text(log.get("data"))
    if (log.get("removed", False) is not False or not isinstance(topics, list)
            or len(topics) != 3 or topics[0] != _TRANSFER_TOPIC
            or not all(isinstance(t, str) and re.fullmatch(r"0x0{24}[a-fA-F0-9]{40}", t) for t in topics[1:])
            or not re.fullmatch(r"0x[a-fA-F0-9]{40}", _text(log.get("address")))
            or not data.startswith("0x") or len(data) != 66
            or any(c not in "0123456789abcdefABCDEF" for c in data[2:])):
        raise ValueError("Expected a non-removed ERC-20 Transfer log")
    return {"asset": _text(log.get("address")), "amount_atomic": str(int(data, 16)), "rail": "onchain"}


def build_crypto_observation(
    *, tenant_id: str, agent_id: str, provider: str, integration_id: str,
    provider_event_id: str, record: Mapping[str, Any],
    kind: Literal["perpetual_fill", "funding", "x402_requirement", "erc20_transfer", "spl_transfer"],
    network: str | None = None, observed_at: str | None = None,
    mcp_server: str | None = None,
) -> AgentEventEnvelope:
    """Build one /v1/observability/agent/events payload for a known agent.

    Use only perpetual instrument fills with perpetual_fill. Quantity and price
    retain the venue's units. For x402 pass one accepts[] option with its own
    stable ID. SPL input is the parsed transferChecked instruction.
    """
    if record.get("execution_by_aether") or record.get("is_execution_by_aether"):
        raise ValueError("Only external observations are supported")
    event, object_type = "agent_activity_observed", "transfer"
    economics: dict[str, Any]
    if kind == "perpetual_fill" and provider in _FILL_FIELDS:
        symbol, price, size, side_key = _FILL_FIELDS[provider]
        side = _text(record.get(side_key)).lower()
        if provider == "hyperliquid":
            side = {"b": "buy", "a": "sell"}.get(side, side)
        if side not in {"buy", "sell"}:
            raise ValueError("Unknown fill side")
        event, object_type = "agent_trade_fill_observed", "trade_fill"
        economics = {
            "rail": "perpetuals", "asset": _text(record.get(symbol)), "side": side,
            "quantity": _decimal(record.get(size)), "price": _decimal(record.get(price)),
        }
    elif kind == "funding" and provider == "privy":
        economics = {
            "rail": "wallet", "asset": _text(record.get("destination_asset") or record.get("asset")),
            "amount": _decimal(record.get("destination_amount")),
        }
        network = record.get("destination_chain") or record.get("chain") or network
    elif kind == "funding" and provider == "bridge":
        source = record.get("source")
        if not isinstance(source, Mapping):
            raise ValueError("Expected a Bridge transfer source")
        economics = {
            "rail": _text(source.get("payment_rail")), "asset": _text(source.get("currency")),
            "amount": _decimal(record.get("amount")),
        }
    elif kind == "funding" and provider == "circle":
        amount = record.get("amount")
        if not isinstance(amount, Mapping):
            raise ValueError("Expected a Circle money object")
        economics = {"rail": "stablecoin", "asset": _text(amount.get("currency")),
                     "amount": _decimal(amount.get("amount"))}
    elif kind == "x402_requirement" and provider in {"x402", "coinbase_x402", "payai", "thirdweb"}:
        object_type = "x402_interaction"
        network = _text(record.get("network"))
        economics = {
            "rail": "x402", "asset": _text(record.get("asset")),
            "amount_atomic": _atomic(record.get("amount", record.get("maxAmountRequired"))),
        }
    elif kind == "erc20_transfer" and provider in _EVM_SOURCES:
        network = _text(network)
        economics = _evm_transfer(record)
    elif kind == "spl_transfer" and provider in {"helius", "quicknode", "alchemy"}:
        info = record.get("info")
        if record.get("type") != "transferChecked" or not isinstance(info, Mapping):
            raise ValueError("Expected a parsed SPL transferChecked")
        token = info.get("tokenAmount")
        if not isinstance(token, Mapping):
            raise ValueError("Expected an SPL token amount")
        network = network or "solana"
        economics = {"rail": "onchain", "asset": _text(info.get("mint")),
                     "amount_atomic": _atomic(token.get("amount"))}
    else:
        raise ValueError("Unsupported provider and observation kind")

    if network is not None:
        economics["network"] = _text(network)
    return build_agent_event(
        tenant_id=_text(tenant_id), event_name=event, observed_at=observed_at,
        actor={"actor_type": "agent", "actor_id": _text(agent_id)},
        source={"provider": provider, "integration_id": _text(integration_id),
                "provider_event_id": _text(provider_event_id)},
        object={"object_type": object_type}, action={"name": kind, "status": "observed"},
        economics=economics, mcp={"server_name": _text(mcp_server)} if mcp_server else None,
    )


def read_wallet_transfers(
    *, rpc: Callable[[str, list[Any]], Any], tenant_id: str, agent_id: str,
    provider: str, integration_id: str, wallet: str, transaction_hash: str,
    observed_at: str | None = None,
) -> list[AgentEventEnvelope]:
    """Read a successful EVM receipt via a configured JSON-RPC result callable.

    Use one integration ID per wallet. A receipt can be reorganized, so this
    reports observations only. No provider URL or credential enters the SDK.
    """
    if provider not in _EVM_SOURCES or not re.fullmatch(r"0x[0-9a-fA-F]{40}", wallet):
        raise ValueError("Expected a supported EVM source and wallet address")
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", transaction_hash):
        raise ValueError("Invalid transaction hash")
    chain = rpc("eth_chainId", [])
    if not isinstance(chain, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", chain):
        raise ValueError("Missing EVM chain ID")
    network = f"eip155:{int(chain, 16)}"
    receipt = rpc("eth_getTransactionReceipt", [transaction_hash])
    if receipt is None:
        return []
    if not isinstance(receipt, Mapping) or _text(receipt.get("transactionHash")).lower() != transaction_hash.lower():
        raise ValueError("Mismatched transaction receipt")
    if receipt.get("status") != "0x1":
        return []
    topic = "0x" + wallet[2:].lower().zfill(64)
    observations = []
    for log in receipt["logs"]:
        topics = log.get("topics")
        if (log.get("removed") or not isinstance(topics, list) or len(topics) != 3
                or topics[0] != _TRANSFER_TOPIC or topic not in (str(topics[1]).lower(), str(topics[2]).lower())):
            continue
        log_index = _text(log.get("logIndex"))
        if not re.fullmatch(r"0x[0-9a-fA-F]+", log_index):
            raise ValueError("Invalid log index")
        index = int(log_index, 16)
        observation = build_crypto_observation(
            tenant_id=tenant_id, agent_id=agent_id, provider=provider, integration_id=integration_id,
            provider_event_id=f"{network}:{transaction_hash.lower()}:{index}",
            kind="erc20_transfer", network=network, record=log, observed_at=observed_at,
        )
        if observation.economics and topics[1].lower() != topics[2].lower():
            observation.economics["direction"] = "outbound" if topic == topics[1].lower() else "inbound"
        observations.append(observation)
    return observations


def read_perpetual_fills(
    *, fetch_my_trades: Callable[..., list[Mapping[str, Any]]], tenant_id: str, agent_id: str,
    provider: str, integration_id: str, symbol: str, since_ms: int, limit: int = 100,
) -> list[AgentEventEnvelope]:
    """Read one page through a read-only CCXT client's bound fetch_my_trades.

    Use a unified perpetual swap symbol (e.g. ETH/USDC:USDC). Retain the
    native info fields to avoid converting CCXT's floating point values.
    """
    if provider not in _FILL_FIELDS or not re.fullmatch(r"[\w.]+/[\w.]+:[\w.]+", symbol):
        raise ValueError("Expected a supported venue and perpetual swap symbol")
    if not (1 <= limit <= 500) or since_ms < 0:
        raise ValueError("Invalid fill window")
    observations = []
    for trade in fetch_my_trades(symbol, since_ms, limit):
        if trade.get("symbol") != symbol or not isinstance(trade.get("info"), Mapping):
            raise ValueError("Mismatched market or missing native fill")
        fill_id = _text(trade.get("id"))
        observations.append(build_crypto_observation(
            tenant_id=tenant_id, agent_id=agent_id, provider=provider, integration_id=integration_id,
            provider_event_id=f"{symbol}:{fill_id}", observed_at=_text(trade.get("datetime")),
            kind="perpetual_fill", record=trade["info"],
        ))
    return observations
