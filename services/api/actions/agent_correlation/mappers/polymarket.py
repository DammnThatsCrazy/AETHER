"""Polymarket: system of record for event-contract trades on a tenant-linked wallet.

Input is one trade from the Data API ``/trades`` response. A trade is named by
its transaction hash, scoped to the trading (proxy) wallet, so an agent's tool
result naming that hash joins the trade exactly. The wallet is an actor
reference only: it says which wallet traded, never who holds its keys.
"""

from __future__ import annotations

from typing import Any, Mapping

from actions.agent_correlation.mappers._common import (
    MapperContext,
    MappingError,
    opt_str,
    parse_time,
    require,
    venue_ref,
    wallet_address,
)
from shared.integration_contracts.correlation import CorrelationObservation

FAMILY = "polymarket"
# One transaction can carry several token fills, and one batched settlement can
# carry identical fills for several proxy wallets; the fill identity names both.
_FILL_KEYS = ("transaction_hash", "token_id", "side", "size", "price")


def map_trade(ctx: MapperContext, record: Mapping[str, Any]) -> list[CorrelationObservation]:
    wallet = wallet_address(record.get("proxy_wallet"), field_name="proxy_wallet")
    tx_hash = opt_str(require(record, "transaction_hash"))
    if tx_hash is None:  # pragma: no cover - require rejects blanks
        raise MappingError("transaction_hash is required")
    occurred = parse_time(record.get("timestamp"), field_name="timestamp")
    binding = ctx.binding_for(FAMILY, wallet, "live")
    if binding is None:  # pragma: no cover - the wallet is always named
        raise MappingError("a polymarket wallet is required")

    fill_id = ":".join([wallet, *(str(record.get(key) or "") for key in _FILL_KEYS)])
    return [CorrelationObservation(
        tenant_id=ctx.tenant_id,
        observation_id=f"polymarket:trade:{fill_id}",
        source_role="system_of_record",
        provider_family=FAMILY,
        occurred_at=occurred,
        object_refs=(venue_ref(binding, FAMILY, "transaction", tx_hash.lower()),),
        actor_refs=(f"wallet:{wallet}",),
    )]


KINDS = {"trade": ("system_of_record", map_trade)}
