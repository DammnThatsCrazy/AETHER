"""Offline source transaction comparison only. No delivery or financial claims."""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from connectors.dune_feeder.models import DuneQueryResult

_NETWORKS = {"base": "base-mainnet", "ethereum": "ethereum-mainnet", "arbitrum": "arbitrum-mainnet"}


def source_candidates(
    result: DuneQueryResult, packets: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Compare synthetic layerzero.send rows with scoped LayerZeroV2Adapter output.

    A source transaction may contain many packets and traces. Even one match
    is only a lead. The caller supplies a single authorized cut of each source.
    """
    observed: dict[tuple[str, str, int], set[tuple[str, str, int]]] = {}
    for packet in packets:
        if packet.get("provider_id") != "layerzero_v2" or packet.get("phase") != "sent":
            continue
        endpoint = packet["endpoint_ref"]
        network = endpoint["network_id"]
        if network != packet["source_network_id"]:
            continue
        key = (network, str(endpoint["transaction_hash"]).lower(), int(endpoint["block_number"]))
        observed.setdefault(key, set()).add(
            (packet["correlation_key"], endpoint["block_hash"], endpoint["log_index"])
        )

    leads = []
    for index, row in enumerate(result.rows):
        network = _NETWORKS.get(str(row.get("blockchain")))
        tx = str(row.get("tx_hash")).lower()
        block = str(row.get("block_number"))
        valid = (
            network
            and re.fullmatch("0x[0-9a-f]{64}", tx)
            and re.fullmatch("[1-9][0-9]{0,19}", block)
        )
        matches = (
            sorted(observed.get((network, tx, int(block)), set())) if valid and network else []
        )
        leads.append(
            {
                "query": result.query_id,
                "execution": result.execution_id,
                "row": index,
                "state": (
                    "unusable"
                    if not valid
                    else "unmatched"
                    if not matches
                    else "ambiguous"
                    if len(matches) > 1
                    else "candidate"
                ),
                "source_logs": matches,
            }
        )
    return leads
