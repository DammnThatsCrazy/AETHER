"""Every packaged financial reader, in one list.

The readers run at the tenant and only send reports. This list lets Aether's own
capability registry show them next to the integrations it hosts. It is built
from the readers' tables, so a reader cannot be added without appearing here.
"""
from __future__ import annotations

from aether_agentic.account_reads import SUPPORTED
from aether_agentic.chain_reads import EVM
from aether_agentic.payment_reads import PAYMENTS
from aether_agentic.position_reads import BALANCES, POSITIONS
from aether_agentic.public_feeds import PUBLIC_SOURCES
from aether_agentic.stream_reads import STREAMS
from aether_agentic.transfer_reads import TRANSFERS
from aether_agentic.venue_reads import ADDRESSES

#: Chains read through their own API and not as EVM logs.
OTHER_CHAINS = ("bitcoin", "solana")


def reader_catalog() -> list[dict[str, str]]:
    """``access`` is ``public``, ``address`` (a public account address) or ``credential`` (kept at the tenant)."""
    def reader(kind: str, name: str, provider: str, access: str) -> dict[str, str]:
        return {"reader": f"{kind}:{name}", "kind": kind, "provider": provider, "access": access}

    def account(kind: str, names) -> list[dict[str, str]]:
        return [reader(kind, name, name, "address" if name in ADDRESSES else "credential") for name in names]

    return sorted([
        *(reader("public_snapshot", name, source.feed.provider, "public") for name, source in PUBLIC_SOURCES.items()),
        *(reader("public_stream", name, name.split("_")[0], "public") for name in STREAMS),
        *account("account_history", SUPPORTED), *account("positions", POSITIONS), *account("balances", BALANCES),
        *account("payment_history", PAYMENTS), *account("transfer_history", TRANSFERS),
        *(reader("chain_history", name, name, "address") for name in (*EVM, *OTHER_CHAINS)),
    ], key=lambda item: item["reader"])
