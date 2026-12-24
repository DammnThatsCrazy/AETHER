"""Follow a payment across networks, and compare two indexes of the same messages (EC-06).

A route explains how money travelled. It never adds, removes or changes a
dollar: totals come from lines alone. Legs join only by their exact operation.
A shared payment instrument is shown beside a route and never merges two.
"""
from __future__ import annotations

import hashlib
import hmac
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping, Optional

from connectors.dune_feeder.models import DuneQueryResult

from ..contracts import ContractError, canonical_json, instant_key, parse_time
from ..economy_sources import _NETWORKS, source_candidates
from .contracts import SUPPORTED, RouteLeg
from .engine import Cut, CutLine

STATES: dict[str, str] = {
    "offered": "Terms or claims are recorded. No provider has confirmed a movement.",
    "pending": "Money or a message is on its way. The merchant's payment is not confirmed.",
    "delivered": "The destination payment is final. Whether the service was delivered is a separate question.",
    "partial": "Part of the payment arrived, or part of the route did not finish.",
    "refunded": "The route reports a return to the refund address. That address does not identify the payer.",
    "held": "The route reports funds on hold. No refund is established.",
    "failed": "The route failed. No refund is established.",
    "reorged": "The network dropped the recorded movement, so it no longer counts.",
    "conflicting": "The records of this route disagree. Hold it for review.",
}
NOTES: dict[str, str] = {
    "deposit_is_not_payment": "A deposit is not a payment to the merchant.",
    "difference_is_not_a_fee": "The deposit and the payment differ. The records do not say how much was a fee.",
    "buffer_return": "Unused buffer went back to the buyer after the payment. The sale stands.",
    "funds_outstanding": "A deposit is final, and no payment or refund is recorded for it.",
    "message_is_not_payment": "A message was delivered. That alone does not show a payment.",
    "instrument_reused": "Another operation names the same payment instrument. Check for a second payment.",
}
_SUMS = {"origin_deposit": "deposited", "destination_payout": "paid_out", "refund_return": "returned",
         "buffer_return": "buffer_returned"}


def _identify(leg: RouteLeg, places: Mapping[tuple[str, str], Mapping[str, set[str]]]) -> list[tuple[str, ...]]:
    """The movements a report may be about. One transaction can hold several, told apart by position.

    A report with no transaction, or no position, belongs to the only one on record.
    Otherwise it could be any of them.
    """
    known = places.get((leg.leg, leg.network), {})
    txs = [leg.tx_ref] if leg.tx_ref else sorted(known) or [""]
    return [(leg.leg, leg.network, tx, position) for tx in txs
            for position in ([leg.position] if leg.position else sorted(known.get(tx, ())) or [""])]


def _resolve(reports: list[RouteLeg]) -> tuple[str, RouteLeg, list[RouteLeg]]:
    """One state for one leg, the report that shows it best, and the reports a reorg has not withdrawn."""
    last = max((parse_time(r.at, "at") for r in reports if r.state == "reorged"), default=None)
    # A reorg withdraws what was reported up to then. The same transaction may be included again later.
    live = [r for r in reports if r.state != "reorged" and (last is None or parse_time(r.at, "at") > last)]
    if not live:
        return "reorged", reports[-1], []
    states = {r.state for r in live}
    amounts = {(r.money.amount, r.money.asset, r.money.decimals) for r in live if r.money}
    if len(amounts) > 1 or {"final", "failed"} <= states:
        return "conflicting", live[-1], live
    state = next(s for s in ("final", "failed", "held", "reported") if s in states)
    best = max((r for r in live if r.state == state), key=lambda r: (r.money is not None, r.record_id))
    return state, best, live


def _amounts(legs: Iterable[RouteLeg]) -> list[dict[str, Any]]:
    """Sums per network and asset. The same symbol on two networks stays two amounts."""
    sums: Counter[tuple[str, str, int]] = Counter()
    for leg in legs:
        if leg.money:
            sums[(leg.network, leg.money.asset, leg.money.decimals)] += leg.money.units
    return [{"network": n, "asset": a, "decimals": d, "amount": str(v)} for (n, a, d), v in sorted(sums.items())]


def _against_sale(line: Optional[CutLine], payouts: list[RouteLeg]) -> Optional[int]:
    """Paid out compared with the sale it fills: -1 below, 0 equal, 1 above, None when they cannot be compared."""
    if line is None or line.record.line_kind != "sale" or any(p.money is None for p in payouts):
        return None
    owed, paid = line.record.money, [p.money for p in payouts if p.money]
    if any((m.asset, m.decimals) != (owed.asset, owed.decimals) for m in paid):
        return None
    total = sum(m.units for m in paid)
    return (total > owed.units) - (total < owed.units)


def _state(line: Optional[CutLine], of: Mapping[tuple[str, str], list[RouteLeg]]) -> str:
    if any(state == "conflicting" for state, _ in of):
        return "conflicting"
    payouts, refunds = of.get(("final", "destination_payout"), []), of.get(("final", "refund_return"), [])
    if payouts:
        fit = _against_sale(line, payouts)
        if fit == 1:
            return "conflicting"
        returned, deposited = _amounts(refunds), _amounts(of.get(("final", "origin_deposit"), []))
        if returned and returned == deposited:
            return "conflicting"  # the whole deposit cannot be both paid out and returned
        unfinished = any(of.get((s, "destination_payout")) for s in ("reported", "failed", "held"))
        return "partial" if fit == -1 or refunds or (unfinished and fit is None) else "delivered"
    if refunds:
        return "refunded"
    for state in ("held", "failed"):
        if any(s == state and leg != "buffer_return" for s, leg in of):
            return state
    if any(s in ("final", "reported") for s, _ in of):
        return "pending"
    return "reorged" if of else "offered"


def routes(cut: Cut) -> list[dict[str, Any]]:
    """One entry per operation that has route legs. Claimed legs are listed and never move the state."""
    by_operation: dict[str, list[RouteLeg]] = defaultdict(list)
    instruments: dict[str, set[str]] = defaultdict(set)
    for leg in sorted(cut.route_legs, key=lambda x: (parse_time(x.at, "at"), x.record_id)):
        by_operation[leg.operation].append(leg)
        if leg.instrument:
            instruments[leg.instrument].add(leg.operation)
    lines = cut.by_operation()
    return [_route(lines.get(key), key, legs, instruments) for key, legs in sorted(by_operation.items())]


def _route(line: Optional[CutLine], operation: str, legs: list[RouteLeg],
           instruments: Mapping[str, set[str]]) -> dict[str, Any]:
    supported = [x for x in legs if x.verification in SUPPORTED]
    replaced = {x.replaces for x in supported if x.replaces and x.replaces != x.record_id}
    places: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for leg in supported:
        if leg.tx_ref:
            places[(leg.leg, leg.network)][leg.tx_ref].update({leg.position} if leg.position else ())
    use = {x.record_id: "claimed_only" if x.verification == "claimed" else "failed_verification"
           for x in legs if x.verification not in SUPPORTED}
    events: dict[tuple[str, ...], list[RouteLeg]] = defaultdict(list)
    for leg in supported:
        about = _identify(leg, places)
        if leg.record_id in replaced:
            use[leg.record_id] = "replaced"
        elif len(about) == 1 or (leg.state == "reorged" and leg.tx_ref):  # a reorg drops the whole transaction
            for key in about:
                events[key].append(leg)
        else:
            use[leg.record_id] = "movement_unknown"
    of: dict[tuple[str, str], list[RouteLeg]] = defaultdict(list)
    for _, reports in sorted(events.items()):
        found, best, live = _resolve(reports)
        of[(found, best.leg)].append(best)
        if found == "final" and live[-1].state == "held":
            of[("held", best.leg)].append(best)  # a final deposit can be held afterwards
        for leg in reports:
            use[leg.record_id] = ("reorged" if leg not in live else "conflicting" if found == "conflicting"
                                  else "counted" if leg is best else "corroborating")
    state = _state(line, of)
    amounts = {name: _amounts(of.get(("final", leg), [])) for leg, name in _SUMS.items()}
    refs = sorted({x.instrument for x in legs if x.instrument})
    shared = sorted({other for ref in refs for other in instruments[ref]} - {operation})
    paid = bool(of.get(("final", "destination_payout")))
    deposited = bool(of.get(("final", "origin_deposit")))
    notes = [code for code, on in (
        ("deposit_is_not_payment", any(x.leg == "origin_deposit" for x in legs) and not paid),
        ("difference_is_not_a_fee", paid and deposited and _differ(amounts["deposited"], amounts["paid_out"])),
        ("buffer_return", paid and bool(amounts["buffer_returned"])),
        ("funds_outstanding", deposited and not paid and state in ("failed", "held")),
        ("message_is_not_payment", not paid and bool(of.get(("final", "message_delivered")))),
        ("instrument_reused", bool(shared)),
    ) if on]
    return {
        "operation": operation, "state": state, "text": STATES[state], "protocols": sorted({x.protocol for x in legs}),
        "deposit_is_not_payment": "deposit_is_not_payment" in notes, "payout_final": paid, **amounts,
        "instruments": refs, "same_instrument": shared,
        "notes": [{"code": code, "text": NOTES[code]} for code in notes],
        "legs": [{
            "record_id": x.record_id, "leg": x.leg, "network": x.network, "protocol": x.protocol, "at": x.at,
            "reported_state": x.state, "verification": x.verification,
            "money": x.money.model_dump() if x.money else None, "tx_ref": x.tx_ref, "position": x.position,
            "replaces": x.replaces, "use": use[x.record_id],
        } for x in legs],
    }


def _differ(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    def plain(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return [(x["asset"], x["decimals"], x["amount"]) for x in rows]

    return plain(a) != plain(b)


# ------------------------------------------------------------------ two indexes

INDEPENDENCE = ("Both sources read the same network event. When they agree, that is one piece of evidence seen twice. "
                "It is not independent proof.")
DISAGREEMENTS: dict[str, str] = {
    "query_mismatch": "The result came from another query, version or run than the one that was approved.",
    "row_unusable": "A row has no usable network, transaction or block.",
    "row_without_packet": "A row has no matching message in the logs.",
    "several_packets": "One transaction sent several messages, so the row could be any of them.",
    "duplicate_row": "The same row appears more than once.",
    "packet_without_row": "A message in the logs has no row, and the query should have had it by then.",
    "seen_after_pull": "The message was seen after the query was pulled, so the row may still arrive.",
    "network_not_covered": "The query does not cover the message's network.",
    "missing_delivery": "The message was sent, and no delivery is recorded.",
    "reorged": "The network dropped the block that held the message.",
    "clock_order": "The query says it was pulled before the row's own time.",
}
_PINS = ("query_id", "query_version", "execution_id")


def _when(value: Any) -> Optional[datetime]:
    """Dune writes ``2026-01-01 00:00:00.000 UTC``."""
    try:
        return parse_time(str(value).replace(" UTC", "+00:00"), "time")
    except ContractError:
        return None


def _seconds(later: Optional[datetime], earlier: Optional[datetime]) -> Optional[int]:
    return None if later is None or earlier is None else (later - earlier) // timedelta(seconds=1)


def compare_sources(dune: DuneQueryResult | Mapping[str, Any], packets: Iterable[Mapping[str, Any]], *,
                    expected: Optional[Mapping[str, str]] = None) -> dict[str, Any]:
    """Compare a Dune result with decoded LayerZero logs and name every disagreement.

    ``expected`` pins ``query_id``, ``query_version`` and ``execution_id``. A match is
    a lead to check by hand. It never confirms a payment or a delivery.
    """
    dune_result = dune if isinstance(dune, DuneQueryResult) else DuneQueryResult.model_validate(dune)
    if unknown := sorted(set(expected or ()) - set(_PINS)):
        raise ValueError(f"expected may pin only {', '.join(_PINS)} (got {', '.join(unknown)})")
    differences = [{"field": f, "expected": str(expected[f]), "found": getattr(dune_result, f)}
                   for f in _PINS if expected and f in expected and str(expected[f]) != getattr(dune_result, f)]
    pulled = _when(dune_result.pulled_at)
    found: Counter[str] = Counter({"query_mismatch": len(differences)} if differences else {})

    rows = [_checked(p) for p in packets if p.get("provider_id") == "layerzero_v2"]
    forks = [p for p in rows if p.get("phase") == "reorged"]
    live = [p for p in rows if p.get("phase") != "reorged"]
    kept = [p for p in live if not _forked(p, forks)]
    sent = {str(p["correlation_key"]): p for p in sorted(kept, key=_place) if p.get("phase") == "sent"}
    dropped = sorted({str(p["correlation_key"]) for p in live if p.get("phase") == "sent"} - set(sent))
    delivered = {str(p["correlation_key"]) for p in kept if p.get("phase") == "delivered"}

    leads, matched, before = [], set(), set()
    for lead, row in zip(source_candidates(dune_result, kept), dune_result.rows, strict=True):
        lag = _seconds(pulled, _when(row.get("block_time")))
        same = canonical_json(row)
        reasons = [code for code, on in (
            ("row_unusable", lead["state"] == "unusable"), ("row_without_packet", lead["state"] == "unmatched"),
            ("several_packets", lead["state"] == "ambiguous"), ("duplicate_row", same in before),
            ("clock_order", lag is not None and lag < 0)) if on]
        before.add(same)
        matched |= {key for key, _, _ in lead["source_logs"]}
        found.update(reasons)
        leads.append({"row": lead["row"], "state": lead["state"], "lag_seconds": lag, "reasons": reasons,
                      "source_logs": [{"message": k, "block_hash": b, "log_index": i}
                                      for k, b, i in lead["source_logs"]]})

    unlisted = []
    for key, packet in sorted(sent.items()):
        if key in matched:
            continue
        seen = _when(packet.get("observed_at"))
        network = str(packet["source_network_id"])
        reason = ("network_not_covered" if network not in _NETWORKS.values()
                  else "seen_after_pull" if pulled and seen and seen > pulled else "packet_without_row")
        found[reason] += 1
        unlisted.append({"message": key, "network": network, "reason": reason,
                         "transaction": packet["endpoint_ref"]["transaction_hash"]})
    undelivered = sorted(set(sent) - delivered)
    found.update({"missing_delivery": len(undelivered), "reorged": len(dropped)})
    lags = [x["lag_seconds"] for x in leads if x["lag_seconds"] is not None and x["lag_seconds"] >= 0]
    return {
        "query": dune_result.query_id, "query_version": dune_result.query_version,
        "execution": dune_result.execution_id, "pulled_at": dune_result.pulled_at,
        "pinned": {"state": "mismatch" if differences else "match" if expected else "not_checked",
                   "differences": differences},
        "rows": leads, "packets_without_row": unlisted, "missing_delivery": undelivered, "reorged": dropped,
        "lag_seconds": {"smallest": min(lags), "largest": max(lags)} if lags else None,
        "counts": {"rows": len(leads), "packets_sent": len(sent),
                   "packets_delivered": len(delivered & set(sent)),
                   **{s: sum(x["state"] == s for x in leads)
                      for s in ("candidate", "ambiguous", "unmatched", "unusable")}},
        "disagreements": [{"reason": code, "count": found[code], "text": text}
                          for code, text in DISAGREEMENTS.items() if found[code]],
        "independent": False, "independence": INDEPENDENCE,
    }


def _checked(packet: Mapping[str, Any]) -> Mapping[str, Any]:
    """Refuse a packet that is not decoded adapter output, before anything reads it."""
    try:
        if packet.get("phase") == "reorged":
            int(packet["from_block"]), packet["network_id"]
        else:
            place = packet["endpoint_ref"]
            int(place["block_number"]), int(place["log_index"]), place["network_id"], place["block_hash"]
            place["transaction_hash"], packet["correlation_key"], packet["source_network_id"]
    except (KeyError, TypeError, ValueError):
        raise ValueError("a packet is missing a field or is not decoded adapter output") from None
    return packet


def _place(packet: Mapping[str, Any]) -> tuple[str, int]:
    return str(packet["endpoint_ref"]["block_hash"]), int(packet["endpoint_ref"]["log_index"])


def _forked(packet: Mapping[str, Any], forks: list[Mapping[str, Any]]) -> bool:
    """Whether a later reorg notice covers the block this log was read from."""
    place = packet["endpoint_ref"]
    return any(f["network_id"] == place["network_id"] and int(place["block_number"]) >= int(f["from_block"])
               and instant_key(packet.get("observed_at")) <= instant_key(f.get("observed_at")) for f in forks)


def instrument_ref(tenant_id: str, network: str, deposit_address: str, memo: Optional[str], *, key: bytes) -> str:
    """An opaque reference to one payment instrument, made where the raw values already are.

    It cannot be turned back into the address without the key, and two tenants
    never get the same one. An empty memo and no memo are the same instrument.
    """
    if len(key) < 32:
        raise ValueError("the key must be at least 32 bytes")
    if not (tenant_id and network and deposit_address):
        raise ValueError("tenant, network and deposit address are required")
    text = canonical_json(["payment-instrument-1", tenant_id, network, deposit_address, memo or None])
    return "inst_" + hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


__all__ = ["DISAGREEMENTS", "INDEPENDENCE", "NOTES", "STATES", "compare_sources", "instrument_ref", "routes"]
