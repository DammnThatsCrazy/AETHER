"""Hyperliquid: system of record for perpetual fills on a tenant-linked wallet.

Input is one fill from the ``userFillsByTime`` info request, with the wallet it
was requested for as ``user`` (the API response does not repeat it). Both sides of
a trade carry one ``tid``, so the wallet is part of the fill's ID. A fill is
named by its order ID and its transaction hash, scoped to that wallet, so an
agent's tool result naming either joins the fill exactly. The wallet is an
actor reference only: it says which wallet traded, never who holds its keys.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from actions.agent_correlation.mappers._common import (
    MapperContext,
    MappingError,
    find_tokens,
    opt_str,
    parse_time,
    realm_mark,
    require,
    venue_ref,
    wallet_address,
)
from shared.integration_contracts.correlation import CorrelationObservation

FAMILY = "hyperliquid"
_MS_THRESHOLD = 10**12


def _fill_time(value: Any) -> datetime:
    # Hyperliquid reports epoch milliseconds.
    if isinstance(value, int) and not isinstance(value, bool) and value >= _MS_THRESHOLD:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    return parse_time(value, field_name="time")


def map_fill(ctx: MapperContext, record: Mapping[str, Any]) -> list[CorrelationObservation]:
    wallet = wallet_address(record.get("user"), field_name="user")
    fill_id = opt_str(record.get("tid")) or opt_str(record.get("hash"))
    if fill_id is None:
        raise MappingError("tid or hash is required")
    occurred = _fill_time(require(record, "time"))
    network = str(record.get("network") or "mainnet").lower()
    if network not in {"mainnet", "testnet"}:
        raise MappingError("network must be mainnet or testnet")
    binding = ctx.binding_for(FAMILY, wallet, "live" if network == "mainnet" else "test")
    if binding is None:  # pragma: no cover - the wallet is always named
        raise MappingError("a hyperliquid wallet is required")

    refs = []
    oid = opt_str(record.get("oid"))
    if oid is not None:
        refs.append(venue_ref(binding, FAMILY, "order", oid))
    tx_hash = opt_str(record.get("hash"))
    if tx_hash is not None:
        refs.append(venue_ref(binding, FAMILY, "transaction", tx_hash.lower()))

    return [CorrelationObservation(
        tenant_id=ctx.tenant_id,
        observation_id=f"hyperliquid:fill:{realm_mark(binding)}{wallet}:{fill_id}",
        source_role="system_of_record",
        provider_family=FAMILY,
        occurred_at=occurred,
        object_refs=tuple(refs),
        correlation_tokens=find_tokens(record.get("cloid")),
        actor_refs=(f"wallet:{wallet}",),
    )]


KINDS = {"fill": ("system_of_record", map_fill)}
