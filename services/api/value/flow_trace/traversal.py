"""Flow-of-Funds Trace — BFS traversal engine.

Follows every transfer from an anchor entity by its own ID and asset. Totals
count each transfer once and never add assets together. Paths are the routes
the transfers form, listed in the direction the money moved. A transfer's time
is when Aether recorded it, so a path never claims the order of payment.
"""

from __future__ import annotations

import uuid
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Context, Decimal, InvalidOperation
from typing import Any, Optional

from repositories.repos import AssetRepository, TransferRepository
from shared.logger.logger import get_logger
from value.flow_trace.models import (
    UNKNOWN,
    FlowTraceNode,
    FlowTracePath,
    FlowTraceStep,
    PatternTag,
)

logger = get_logger("aether.service.flow_trace")

#: Transfers read for one entity in one direction; more make the trace partial.
MAX_TRANSFERS_PER_ENTITY = 200
#: Paths kept for one trace; more make the trace partial.
MAX_PATHS = 500

#: Amounts beyond this many digits either side of the point are not readable.
_MAX_DIGITS = 100
_EXACT = Context(prec=3 * _MAX_DIGITS)
_USD = "USD"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _amount(value: Any) -> Optional[Decimal]:
    """The exact amount, or ``None`` when it is not a readable, non-negative number."""
    if isinstance(value, bool) or value is None or len(str(value)) > _MAX_DIGITS:
        return None
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or abs(amount.adjusted()) > _MAX_DIGITS:
        return None
    return amount


def _asset(value: Any) -> str:
    """The asset's own ID; short currency codes match in any letter case."""
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return UNKNOWN
    return text.upper() if text.isalpha() and len(text) <= 5 else text


def _text(amount: Optional[Decimal]) -> str:
    if amount is None:
        return UNKNOWN
    text = format(amount, "f")
    return (text.rstrip("0").rstrip(".") or "0") if "." in text else text


@dataclass(frozen=True)
class _Transfer:
    id: str
    src: str
    dst: str
    asset: str
    amount: Optional[Decimal]


@dataclass
class _Flow:
    """What one entity received or sent, per asset; ``None`` is unknown."""

    by_asset: dict[str, Optional[Decimal]] = field(default_factory=dict)

    def add(self, transfer: _Transfer) -> None:
        known = self.by_asset.get(transfer.asset, Decimal(0))
        self.by_asset[transfer.asset] = (
            None if known is None or transfer.amount is None else _EXACT.add(known, transfer.amount)
        )

    @property
    def moved(self) -> bool:
        return any(total is None or total > 0 for total in self.by_asset.values())

    @property
    def usd(self) -> Optional[float]:
        """USD only. Unknown while an amount or the asset it is in is unknown."""
        if UNKNOWN in self.by_asset:
            return None
        total = self.by_asset.get(_USD, Decimal(0))
        return None if total is None else float(total)

    def as_text(self) -> dict[str, str]:
        return {asset: _text(total) for asset, total in sorted(self.by_asset.items())}


def _dominates(larger: _Flow, smaller: _Flow) -> bool:
    """``larger`` is more than twice ``smaller`` in every asset either one holds."""
    if not larger.moved:
        return False
    if not smaller.moved:
        return True
    for asset in {**larger.by_asset, **smaller.by_asset}:
        big, small = larger.by_asset.get(asset, Decimal(0)), smaller.by_asset.get(asset, Decimal(0))
        if big is None or small is None or not big > small * 2:
            return False
    return True


def _ratios(received: _Flow, sent: _Flow) -> Iterable[Decimal]:
    """Received over sent, for each asset the entity both received and sent."""
    for asset, got in received.by_asset.items():
        gave = sent.by_asset.get(asset)
        if got and gave:
            yield got / gave


class FlowTraceEngine:
    """BFS-based flow-of-funds traversal over the transfer ledger."""

    def __init__(self, transfer_repo: TransferRepository, asset_repo: Optional[AssetRepository] = None) -> None:
        self._transfers = transfer_repo
        self._assets = asset_repo

    async def _resolve(self, tenant_id: str, asset: str, known: dict[str, str]) -> str:
        """The code of a currency the tenant registered, else the asset's own ID.

        Only an asset registered as a currency counts: anyone can name a token USD."""
        if self._assets is None or asset == UNKNOWN or asset.isalpha() and len(asset) <= 5:
            return asset
        if asset not in known:
            row = await self._assets.find_by_id(asset) or {}
            code = str(row.get("symbol") or "").strip().upper()
            currency = (row.get("tenant_id") == tenant_id and row.get("asset_type") == "fiat"
                        and not row.get("chain") and len(code) == 3 and code.isalpha() and code.isascii())
            known[asset] = code if currency else asset
        return known[asset]

    async def trace(
        self,
        tenant_id: str,
        anchor_entity_id: str,
        direction: str = "downstream",
        max_hops: int = 6,
        min_amount_usd: Optional[float] = None,
    ) -> dict[str, Any]:
        """Run a full BFS traversal and return a structured trace result.

        Returns a dict with:
            nodes, paths, source_nodes, sink_nodes, aggregation_points,
            cycle_detected, cycle_nodes, pattern_tags, partial, partial_reasons
        """
        trace_id = str(uuid.uuid4())
        reasons: set[str] = set()
        minimum = None if min_amount_usd is None else Decimal(str(min_amount_usd))
        sides = [side for side in ("downstream", "upstream") if direction in (side, "both")]

        # Discover the entities, reading each one's transfers once per side.
        hops = {anchor_entity_id: 0}
        steps: dict[tuple[str, str], list[_Transfer]] = {}
        seen: dict[str, _Transfer] = {}
        codes: dict[str, str] = {}  # each asset ID already looked up
        unread: set[str] = set()  # reached at the hop limit; where its money went is not known
        frontier = deque([anchor_entity_id])
        while frontier:
            entity_id = frontier.popleft()
            if hops[entity_id] >= max_hops:
                unread.add(entity_id)
                reasons.add("hop_limit")
                continue
            for side in sides:
                found = await self._read(tenant_id, entity_id, side, minimum, reasons, codes)
                steps[(side, entity_id)] = found
                for transfer in found:
                    seen[transfer.id] = transfer
                    other = transfer.dst if side == "downstream" else transfer.src
                    if other not in hops:
                        hops[other] = hops[entity_id] + 1
                        frontier.append(other)

        received = {entity_id: _Flow() for entity_id in hops}
        sent = {entity_id: _Flow() for entity_id in hops}
        for transfer in seen.values():
            received[transfer.dst].add(transfer)
            sent[transfer.src].add(transfer)
            if transfer.amount is None:
                reasons.add("amount_unreadable")
            if transfer.asset == UNKNOWN:
                reasons.add("asset_not_stated")

        others = [entity_id for entity_id in hops if entity_id != anchor_entity_id and entity_id not in unread]
        # Source: sends far more than it receives. Sink: receives far more than it sends.
        source_nodes = [e for e in others if _dominates(sent[e], received[e])]
        sink_nodes = [e for e in others if _dominates(received[e], sent[e])]
        # Aggregation point: about as much of an asset leaves as arrives.
        aggregation_points = [
            e for e in hops if any(Decimal("0.5") < r < 2 for r in _ratios(received[e], sent[e]))
        ]
        layered = {
            e for e in others if any(abs(1 - 1 / r) < Decimal("0.05") for r in _ratios(received[e], sent[e]))
        }

        routes = self._routes(anchor_entity_id, sides, steps, max_hops, reasons)
        paths: list[FlowTracePath] = []
        cycle_nodes: dict[str, None] = {}
        for route, cycle in routes:
            path_nodes = [route[0].src, *(t.dst for t in route)]
            cycle_nodes.update(dict.fromkeys(cycle))
            inner = [e for e in dict.fromkeys(path_nodes) if e != anchor_entity_id]
            through_sink = any(e in sink_nodes for e in inner)
            tags: list[PatternTag] = []
            if cycle:
                tags.append("round_trip")
            if through_sink:
                tags.append("mule_chain")
            if any(e in source_nodes and (sent[e].usd or 0) > 10_000 for e in inner):
                tags.append("dispersion")
            if any(e in layered for e in inner):
                tags.append("layering")
            paths.append(FlowTracePath(
                id=str(uuid.uuid4()),
                trace_id=trace_id,
                path_nodes=path_nodes,
                path_edges=[t.id for t in route],
                amounts=[
                    FlowTraceStep(transfer_id=t.id, asset_id=t.asset, amount=_text(t.amount))
                    for t in route
                ],
                hop_count=len(route),
                total_amount_usd=_usd_total(route),
                pattern_tags=tags,
                contains_cycle=bool(cycle),
                passes_through_sink=through_sink,
                passes_through_source=any(e in source_nodes for e in inner),
                discovered_at=_utc_now(),
            ))

        return {
            "trace_id": trace_id,
            "nodes": [
                FlowTraceNode(
                    id=str(uuid.uuid4()),
                    entity_id=entity_id,
                    entity_type="user",
                    hop=hop,
                    is_source=entity_id in source_nodes,
                    is_sink=entity_id in sink_nodes,
                    is_aggregation_point=entity_id in aggregation_points,
                    received_by_asset=received[entity_id].as_text(),
                    sent_by_asset=sent[entity_id].as_text(),
                    total_received_usd=received[entity_id].usd,
                    total_sent_usd=sent[entity_id].usd,
                )
                for entity_id, hop in hops.items()
            ],
            "paths": paths,
            "source_nodes": source_nodes,
            "sink_nodes": sink_nodes,
            "aggregation_points": aggregation_points,
            "cycle_detected": bool(cycle_nodes),
            "cycle_nodes": list(cycle_nodes),
            "pattern_tags": sorted({tag for p in paths for tag in p.pattern_tags}),
            "partial": bool(reasons),
            "partial_reasons": sorted(reasons),
        }

    async def _read(
        self,
        tenant_id: str,
        entity_id: str,
        side: str,
        minimum: Optional[Decimal],
        reasons: set[str],
        codes: dict[str, str],
    ) -> list[_Transfer]:
        """One entity's outgoing (downstream) or incoming (upstream) transfers."""
        own = "from_entity_id" if side == "downstream" else "to_entity_id"
        rows = await self._transfers.find_many(
            filters={own: entity_id, "tenant_id": tenant_id},
            limit=MAX_TRANSFERS_PER_ENTITY + 1,
        )
        if len(rows) > MAX_TRANSFERS_PER_ENTITY:
            reasons.add("transfers_per_entity_limit")
        found: dict[str, _Transfer] = {}
        for row in rows[:MAX_TRANSFERS_PER_ENTITY]:
            transfer_id = row.get("transfer_id") or row.get("id")
            src, dst = row.get("from_entity_id"), row.get("to_entity_id")
            if not (transfer_id and src and dst):
                reasons.add("transfer_incomplete")
                continue
            transfer = _Transfer(
                str(transfer_id), src, dst, await self._resolve(tenant_id, _asset(row.get("asset_id")), codes),
                _amount(row.get("amount")))
            # Only a readable USD amount can be compared with a USD minimum.
            if (
                minimum is not None and transfer.asset == _USD
                and transfer.amount is not None and transfer.amount < minimum
            ):
                continue
            found[transfer.id] = transfer
        return sorted(found.values(), key=lambda t: t.id)

    def _routes(
        self,
        anchor_id: str,
        sides: list[str],
        steps: dict[tuple[str, str], list[_Transfer]],
        max_hops: int,
        reasons: set[str],
    ) -> list[tuple[list[_Transfer], list[str]]]:
        """Every route from (or to) the anchor, with the cycle it closes, if any.

        A route ends where no further transfer was found, at ``max_hops``, or on
        the transfer that returns to an entity already on it. Money in and money
        out are followed apart, so no route joins two payers of one entity.
        """
        done: dict[tuple[str, ...], tuple[list[_Transfer], list[str]]] = {}
        # A route, its entities from the anchor outwards, and the cycle it closed.
        pending: deque[tuple[str, list[_Transfer], list[str], list[str]]] = deque(
            (side, [], [anchor_id], []) for side in sides
        )
        while pending:
            side, route, entities, cycle = pending.popleft()
            onward = [] if cycle or len(route) >= max_hops else steps.get((side, entities[-1]), [])
            if not onward:
                if route:
                    ordered = route if side == "downstream" else route[::-1]
                    done.setdefault(tuple(t.id for t in ordered), (ordered, cycle))
                continue
            # Every pending route becomes at least one finished route, so this
            # bounds the work as well as the result.
            room = MAX_PATHS - len(done) - len(pending)
            if len(onward) > room:
                reasons.add("path_limit")
            for transfer in onward[:room]:
                other = transfer.dst if side == "downstream" else transfer.src
                closed = entities[entities.index(other):] if other in entities else []
                pending.append((side, [*route, transfer], [*entities, other], closed))
        return list(done.values())


def _usd_total(route: list[_Transfer]) -> Optional[float]:
    """The route's step amounts added together, only when every step is known USD."""
    total = Decimal(0)
    for transfer in route:
        if transfer.asset != _USD or transfer.amount is None:
            return None
        total = _EXACT.add(total, transfer.amount)
    return float(total)
