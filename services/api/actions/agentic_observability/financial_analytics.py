"""Deterministic analytics over accessible financial reports.

Every row names the receipts behind it. Amounts never cross units, a correction
replaces its original, and a scenario or statistical signal is labelled as one.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from statistics import median
from typing import Any

from actions.agentic_observability.mcp_feed import FeedSubject, MCPFeedObservation
from shared.graph.edge_meaning import meaning_of
from shared.graph.graph import EdgeType, VertexType, get_graph_client

# (receipt ID, report, received at)
Evidence = tuple[str, MCPFeedObservation, str]

BOOKED = frozenset({"settled", "confirmed", "filled"})
REVERSED = frozenset({"reversed", "removed", "refunded", "charged_back", "voided"})
COSTS = frozenset({
    "inference_cost", "tool_cost", "x402_cost", "infrastructure_cost", "gas_cost",
    "trading_commission", "funding_cost", "subscription_cost", "revenue", "savings",
})
ANALYTICS = ("portfolio", "liquidation", "lifecycle", "profitability", "capital", "control", "replay",
             "anomalies", "propagation", "completeness")
SECTION_LIMIT = 50
RELATIONSHIP_LIMIT = 2000
LINK_LIMIT = 200
LOOKUP_LIMIT = 500
FRAMES = 24
MAX_HOPS = 3

_HOLDINGS = frozenset({"position", "balance", "holding", "protocol_position", "prediction_position"})
_PAYMENT_STAGES = ("authorized", "captured", "settled", "refunded", "disputed", "charged_back", "voided")
_PAYMENT_ONLY = frozenset({"authorized", "captured", "refunded", "disputed", "charged_back", "voided"})
ACCOUNT = "ACCOUNT"  # the summary record of one account snapshot
_PRECISION = 2200  # preserves the full accepted decimal exponent range

METHODS = {
    "portfolio": "Latest report per account and instrument. Totals never cross units. Values are the source's own.",
    "liquidation": "Distance to the liquidation price each venue reported. The price is held fixed, although cross "
                   "margin, funding and other positions move it. Each scenario moves every price by the same percent.",
    "lifecycle": "Phases joined by an explicit payment reference. Captured money is not settled money.",
    "profitability": "Booked revenue minus booked costs in one unit. Savings and trading profit stay separate because "
                     "savings are estimates and a venue may already deduct fees from its profit figure.",
    "capital": "Booked transfers with a named payer and payee. A fill, fee or balance is not a transfer.",
    "control": "Relationships recorded in the graph. Appearing in the same report is not ownership or authority. "
               "Shared links join agents only through one exact actor.",
    "replay": "What had happened by each time, and how much of it Aether had received by then.",
    "anomalies": "Statistical differences from the same source's earlier reports. A signal is not evidence of fraud.",
    "propagation": "A what-if scenario over reported holdings, booked transfers and recorded ownership. Not a forecast. "
                   "After a provider failure, another source counts as an alternative only for the same activity.",
    "completeness": "Coverage of the reports received. A source can still hold records it never returned.",
}


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _ratio(top: Decimal, bottom: Decimal, scale: int = 100) -> str | None:
    if not bottom:
        return None
    with localcontext() as ctx:
        ctx.prec = 8
        return format((top * scale / bottom).normalize(), "f")


def _number(feed: MCPFeedObservation, *names: str) -> tuple[Decimal | None, str | None]:
    for name in names:
        if name in feed.metrics:
            return Decimal(feed.metrics[name]), feed.metric_units.get(name)
    return None, None


def _actor(subject: FeedSubject) -> str:
    return f"{subject.kind}:{subject.id}"


def _seconds(value: timedelta) -> int:
    return int(value.total_seconds())


def _instant(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


def superseded(reports: Iterable[Evidence]) -> set[str]:
    """Receipts that the same connector later corrected.

    Only the integration that made a statement can replace it, and only for a party it already named.
    """
    def scope(feed: MCPFeedObservation) -> tuple:
        return feed.provider, feed.integration_id, feed.server_name, feed.tool_name, feed.activity

    reports = list(reports)
    originals = defaultdict(list)
    for item in reports:
        originals[(*scope(item[1]), item[1].record_id)].append(item)
    replaced = set()
    for event_id, feed, received in reports:
        if not feed.supersedes_record_id:
            continue
        for old_id, old, old_received in originals.get((*scope(feed), feed.supersedes_record_id), ()):
            same_party = (feed.public_sample and old.public_sample) or feed.subjects().keys() & old.subjects().keys()
            if old_id != event_id and same_party and _instant(old_received) <= _instant(received):
                replaced.add(old_id)
    # A retry can correct one record twice. The connector's last statement stands.
    siblings = defaultdict(list)
    for item in reports:
        if item[1].supersedes_record_id:
            siblings[(*scope(item[1]), item[1].supersedes_record_id)].append(item)
    for items in siblings.values():
        for i, (_, feed, received) in enumerate(items):
            for old_id, old, old_received in items[:i] + items[i + 1:]:
                same_party = (feed.public_sample and old.public_sample) or feed.subjects().keys() & old.subjects().keys()
                if same_party and _instant(old_received) < _instant(received):
                    replaced.add(old_id)
    return replaced


def canonical_metric(report: MCPFeedObservation, key: str) -> str:
    # A rail, bridge or card fee is not a trading commission.
    if (key in {"fee", "commission"} and report.activity == "fill"
            and report.category in {"exchange", "perpetuals"}):
        return "trading_commission"
    return key


def cost_fields(report: MCPFeedObservation) -> dict[str, str]:
    return {key: canonical_metric(report, key) for key in report.metrics
            if key in COSTS or key in {"fee", "commission", "fee_atomic"}}


def _beneficiary(report: MCPFeedObservation, metric: str) -> FeedSubject | None:
    # A co-reported operator, requester or approver need not be the account holder.
    if metric in {"savings", "realized_pnl"}:
        return report.subject
    role = "payee" if metric == "revenue" else "payer"
    return report.participants.get(role, report.subject)


def _confirmed_then_settled(claims: Iterable[tuple[MCPFeedObservation, Any]]) -> set[tuple]:
    """Confirmations that the same source later reported as settled: one movement seen at two phases."""
    phases: dict = defaultdict(Counter)
    for feed, claim in claims:
        if feed.correlation_id and feed.stage in {"confirmed", "settled"}:
            phases[_phase_key(feed, claim)][feed.stage] += 1
    return {key for key, counts in phases.items() if counts["confirmed"] == counts["settled"] == 1}


def _phase_key(feed: MCPFeedObservation, claim: Any) -> tuple:
    return (feed.correlation_id, feed.provider, feed.integration_id, feed.activity,
            tuple(sorted(feed.dimensions.items())), claim)


# Paid for something that can be refunded. A stated refund amount says nothing about fees or gas.
_REFUNDABLE = frozenset({"inference_cost", "tool_cost", "x402_cost", "infrastructure_cost", "subscription_cost"})


def _refund(metric: str, unit: str | None, reports: list[MCPFeedObservation], booked: set[str]) -> Decimal | None:
    """Amount returned of one booked metric. None means the whole amount, or an unclear one."""
    returned: dict = defaultdict(Decimal)
    for report in reports:
        amount, refund_unit = _number(report, metric, "amount")
        if report.stage not in {"refunded", "charged_back"} or amount is None or metric in {"savings", "realized_pnl"}:
            return None
        if metric not in report.metrics and metric != "revenue":
            if metric not in _REFUNDABLE or "revenue" in booked:
                continue  # a fee, or what it cost to make the sale that was refunded
            if len(booked & _REFUNDABLE) > 1:
                return None
        if amount < 0 or refund_unit is None or refund_unit != unit:
            return None
        returned[report.provider, report.integration_id] += amount
    # Two sources can witness one refund. Net it only when they agree.
    amounts = set(returned.values()) or {Decimal(0)}
    return amounts.pop() if len(amounts) == 1 else None


def booked_claims(subject: FeedSubject, reports: list[tuple[str, MCPFeedObservation]],
                  accessible: list[MCPFeedObservation], fields=cost_fields) -> tuple[list, list]:
    """Return unambiguous booked amounts and every exclusion, checked against the whole accessible window."""
    def reference(report):
        return report.correlation_id, report.activity, tuple(sorted(report.dimensions.items()))

    claims, reversed_events, booked = Counter(), defaultdict(list), defaultdict(set)
    for report in accessible:
        if not report.correlation_id or report.basis != "source_reported" or subject not in report.roles().values():
            continue
        ref = reference(report)
        if report.stage in REVERSED:
            reversed_events[ref].append(report)
        elif report.stage in BOOKED:
            for metric in fields(report).values():
                if _beneficiary(report, metric) == subject:
                    claims[ref, metric] += 1
                    booked[ref].add(metric)
    accepted, exclusions = [], []
    for event_id, report in reports:
        ref = reference(report)
        named = fields(report)
        counts = Counter(named.values())
        for key, metric in named.items():
            unit = report.metric_units.get(key)
            amount = Decimal(report.metrics[key])
            returned = _refund(metric, unit, reversed_events.get(ref, []), booked[ref])
            reasons = []
            if not unit:
                reasons.append("missing_unit")
            if report.basis != "source_reported":
                reasons.append("unverified_basis")
            if report.stage not in BOOKED:
                reasons.append("unconfirmed_stage")
            if _beneficiary(report, metric) != subject:
                reasons.append("different_or_unknown_actor")
            if counts[metric] > 1:
                reasons.append("ambiguous_alias")
            elif claims[ref, metric] > 1:
                reasons.append("repeated_claim")
            if returned is None or returned >= amount > 0 or returned and amount <= 0:
                reasons.append("reversed_or_removed")
            if reasons:
                exclusions.append({"receipt": event_id, "metric": key, "reasons": reasons})
            else:
                accepted.append((event_id, report, metric, unit, amount - returned))
    return accepted, exclusions


# --- Holdings ----------------------------------------------------------------------------------

def _holds(subject: FeedSubject, feed: MCPFeedObservation) -> bool:
    return subject in (feed.subject, feed.participants.get("wallet"), feed.participants.get("principal"))


def _latest(reports: list[Evidence], holder: Callable[[MCPFeedObservation], Any],
            context: Iterable[Evidence] = ()) -> tuple[list, list, list]:
    """Return current holdings, account summaries and exclusions.

    An account snapshot lists every open position. A position absent from the
    newest one has closed, even though its last report is still on file. Reports in
    ``context`` decide only that, because they are outside the caller's filter.
    """
    unlisted = {r[0] for r in context}
    current, summaries, excluded = {}, {}, []
    ordered = sorted((r for r in reports if r[1].activity in _HOLDINGS), key=lambda r: (r[1].observed_at, r[2], r[0]))
    for item in ordered:
        feed = item[1]
        owner = holder(feed)
        if owner is None:
            if item[0] not in unlisted:
                excluded.append({"receipt": item[0], "reasons": ["different_or_unknown_actor"]})
            continue
        # One holder can have several accounts at one venue.
        reported = [_actor(a) if a else None for a in (feed.subject, feed.participants.get("wallet"))]
        account = (feed.provider, feed.integration_id, feed.activity, *reported, owner)
        if feed.dimensions.get("instrument") == ACCOUNT:
            summaries[account] = item
        else:
            current[(account, tuple(sorted(feed.dimensions.items())))] = item
    holdings = []
    for (account, _), item in current.items():
        summary = summaries.get(account)
        if item[1].stage in REVERSED:
            excluded.append({"receipt": item[0], "reasons": ["reversed_or_removed"]})
        elif summary and item[1].observed_at < summary[1].observed_at:
            excluded.append({"receipt": item[0], "reasons": ["not_in_latest_snapshot"]})
        else:
            holdings.append((account[-1], item))
    return holdings, [s for s in summaries.values() if s[0] not in unlisted], excluded


def _mark(feed: MCPFeedObservation) -> tuple[Decimal | None, str | None, str | None]:
    """The reported mark, or the one implied by notional and base quantity."""
    mark, unit = _number(feed, "mark_price")
    if mark:
        return mark, unit, "reported"
    quantity, quantity_unit = _number(feed, "quantity")
    notional, unit = _number(feed, "notional")
    if quantity and notional and quantity_unit not in (None, "contracts"):
        with localcontext() as ctx:
            ctx.prec = 28
            return abs(notional / quantity), unit, "derived_from_notional"
    return None, None, None


def _value(feed: MCPFeedObservation) -> tuple[Decimal | None, str | None]:
    value, unit = _number(feed, "notional", "value")
    if value is not None:
        return abs(value), unit
    quantity, quantity_unit = _number(feed, "quantity")
    mark, unit = _number(feed, "mark_price")
    if quantity is not None and mark is not None and quantity_unit not in (None, "contracts"):
        return abs(quantity * mark), unit
    return None, None


def _portfolio(subject: FeedSubject, reports: list[Evidence], cutoff: datetime,
               context: list[Evidence]) -> tuple[dict, list, set]:
    holdings, summaries, excluded = _latest(
        [*reports, *context], lambda f: _actor(subject) if _holds(subject, f) else None, context)
    totals: dict = defaultdict(lambda: [Decimal(0), []])
    shares: dict = defaultdict(lambda: [Decimal(0), []])
    rows, gaps = [], set()

    def add(measure: str, unit: str | None, amount: Decimal | None, receipt: str) -> bool:
        if amount is None or unit is None:
            return False
        totals[measure, unit][0] += amount
        totals[measure, unit][1].append(receipt)
        return True

    for _, (receipt, feed, _) in holdings:
        value, unit = _value(feed)
        balance, asset = _number(feed, "balance")
        quantity, quantity_unit = _number(feed, "quantity")
        rows.append({
            "provider": feed.provider, "activity": feed.activity, "instrument": feed.dimensions.get("instrument"),
            "network": feed.dimensions.get("network"),
            "quantity": _text(balance if quantity is None else quantity),
            "quantity_unit": asset if quantity is None else quantity_unit, "value": _text(value), "value_unit": unit,
            "unrealized_pnl": feed.metrics.get("unrealized_pnl"), "freshness": feed.freshness(cutoff),
            "observed_at": feed.observed_at.isoformat(), "receipts": [receipt],
        })
        if feed.freshness(cutoff) == "stale":
            gaps.add("stale_holdings")
        measured = add("gross_exposure", unit, value, receipt)
        measured |= add("balance", asset, balance, receipt)
        for name in ("unrealized_pnl", "collateral", "debt"):
            amount, unit_of = _number(feed, name)
            measured |= add(name, unit_of, amount, receipt)
        if not measured:
            excluded.append({"receipt": receipt, "reasons": ["no_value_with_a_unit"]})
        for measure, amount, unit_of in (("gross_exposure", value, unit), ("balance", balance, asset)):
            if amount and unit_of:
                for by, name in (("instrument", feed.dimensions.get("instrument")), ("provider", feed.provider)):
                    if name and not (measure == "balance" and by == "instrument"):
                        shares[measure, unit_of, by, name][0] += amount
                        shares[measure, unit_of, by, name][1].append(receipt)
    accounts = []
    for receipt, feed, _ in summaries:
        missing = Decimal(feed.metrics.get("unlisted_positions", feed.metrics.get("unlisted_assets", "0")))
        if missing:
            gaps.add("unlisted_holdings")
        value, unit = _number(feed, "account_value")
        accounts.append({
            "provider": feed.provider, "activity": feed.activity, "account_value": _text(value), "unit": unit,
            "holdings": feed.metrics.get("open_positions", feed.metrics.get("listed_assets")),
            "unlisted": _text(missing), "freshness": feed.freshness(cutoff),
            "observed_at": feed.observed_at.isoformat(), "receipts": [receipt],
        })
    concentration = [
        {"measure": measure, "by": by, "name": name, "unit": unit, "amount": _text(amount),
         "share_percent": _ratio(amount, totals[measure, unit][0]), "receipts": receipts}
        for (measure, unit, by, name), (amount, receipts) in
        sorted(shares.items(), key=lambda entry: (entry[0][:3], -entry[1][0]))
    ]
    return {"holdings": rows, "accounts": accounts, "concentration": concentration,
            "totals": [{"measure": m, "unit": u, "amount": _text(a), "receipts": r}
                       for (m, u), (a, r) in sorted(totals.items())]}, excluded, gaps


def _crosses(quantity: Decimal, price: Decimal, liquidation: Decimal) -> bool:
    return price <= liquidation if quantity > 0 else price >= liquidation


def _liquidation(subject: FeedSubject, reports: list[Evidence], shock: Decimal | None,
                 context: list[Evidence]) -> tuple[dict, list, set]:
    holdings, summaries, excluded = _latest(
        [*reports, *context], lambda f: _actor(subject) if _holds(subject, f) else None, context)
    positions, lending, models, gaps = [], [], [], set()
    for _, (receipt, feed, _) in holdings:
        health, _ = _number(feed, "health_factor")
        if health is not None:
            collateral, collateral_unit = _number(feed, "collateral")
            debt, debt_unit = _number(feed, "debt")
            lending.append({
                "provider": feed.provider, "instrument": feed.dimensions.get("instrument"),
                "health_factor": _text(health), "collateral": _text(collateral), "collateral_unit": collateral_unit,
                "debt": _text(debt), "debt_unit": debt_unit,
                # Holds only while all collateral falls together against unchanged debt.
                "collateral_drop_to_liquidation_percent": _ratio(health - 1, health) if health >= 1 else "0",
                "state": "open" if health >= 1 else "past_reported_threshold", "receipts": [receipt],
            })
            continue
        quantity, quantity_unit = _number(feed, "quantity")
        if not quantity:
            continue
        mark, mark_unit, basis = _mark(feed)
        limit, limit_unit = _number(feed, "liquidation_price")
        reasons = [reason for missing, reason in (
            (mark is None, "missing_mark_price"), (limit is None, "missing_liquidation_price"),
            (mark is not None and limit is not None and mark_unit != limit_unit, "incompatible_units")) if missing]
        if reasons:
            excluded.append({"receipt": receipt, "reasons": reasons})
        priced = mark is not None and quantity_unit not in (None, "contracts") and mark_unit is not None
        usable = mark is not None and limit is not None and mark_unit == limit_unit
        models.append((receipt, quantity, mark, limit if usable else None, mark_unit if priced else None))
        move = _ratio(limit - mark, mark) if usable else None
        positions.append({
            "provider": feed.provider, "instrument": feed.dimensions.get("instrument"),
            "side": "long" if quantity > 0 else "short", "quantity": _text(quantity), "quantity_unit": quantity_unit,
            "mark_price": _text(mark), "mark_basis": basis, "liquidation_price": _text(limit), "price_unit": mark_unit,
            "move_to_liquidation_percent": move,
            "state": "unknown" if not usable else (
                "past_reported_threshold" if _crosses(quantity, mark, limit) else "open"),
            "receipts": [receipt],
        })
    positions.sort(key=lambda row: (row["move_to_liquidation_percent"] is None,
                                    abs(Decimal(row["move_to_liquidation_percent"] or 0))))
    scenarios = []
    if models:
        for percent in [shock] if shock is not None else map(Decimal, (-30, -20, -10, -5, 5, 10, 20, 30)):
            change: dict = defaultdict(Decimal)
            crossed, unpriced = [], 0
            for receipt, quantity, mark, limit, unit in models:
                if unit is None:
                    unpriced += 1
                else:
                    change[unit] += quantity * mark * percent / 100
                if limit is not None and _crosses(quantity, mark * (1 + percent / 100), limit):
                    crossed.append(receipt)
            scenarios.append({
                "price_change_percent": _text(percent), "positions_past_liquidation": len(crossed),
                "value_change": [f"{_text(amount)} {unit}" for unit, amount in sorted(change.items())],
                "positions_without_value": unpriced, "receipts": crossed,
            })
    accounts = []
    for receipt, feed, _ in summaries:
        value, unit = _number(feed, "account_value")
        required, required_unit = _number(feed, "maintenance_margin")
        if value is not None and required is not None and unit == required_unit:
            accounts.append({"provider": feed.provider, "account_value": _text(value), "unit": unit,
                             "maintenance_margin": _text(required),
                             "margin_ratio_percent": _ratio(required, value), "receipts": [receipt]})
        if Decimal(feed.metrics.get("unlisted_positions", "0")):
            gaps.add("unlisted_holdings")
    return {"positions": positions, "lending": lending, "accounts": accounts, "scenarios": scenarios}, excluded, gaps


# --- Payments, profitability and capital ---------------------------------------------------------

def _lifecycle(reports: list[Evidence], end: datetime | None) -> tuple[dict, list, set]:
    payments, excluded = defaultdict(list), []
    for item in reports:
        feed = item[1]
        if feed.category in {"exchange", "perpetuals", "market"} or feed.stage is None:
            continue
        # A finished task or an approval is not a payment.
        if "amount" not in feed.metrics and feed.stage not in _PAYMENT_ONLY:
            continue
        if not feed.correlation_id:
            excluded.append({"receipt": item[0], "reasons": ["missing_event_reference"]})
        elif feed.basis != "source_reported":
            excluded.append({"receipt": item[0], "reasons": ["unverified_basis"]})
        else:
            payments[feed.correlation_id].append(item)
    rows = []
    for group in payments.values():
        group.sort(key=lambda r: (r[1].observed_at, r[2], r[0]))
        stages = [feed.stage for _, feed, _ in group]
        issues, units = set(), set()
        # One source may split a phase into parts. Two sources describe the same money.
        amounts: dict = defaultdict(lambda: defaultdict(Decimal))
        for _, feed, _ in group:
            amount, unit = _number(feed, "amount")
            if amount is None:
                continue
            if unit is None:
                issues.add("missing_unit")
                continue
            units.add(unit)
            amounts[unit, feed.stage][feed.provider, feed.integration_id] += amount
        for unit in units:
            # Confirmed and settled are one movement. Keep a source's later phase.
            for source, amount in amounts.pop((unit, "confirmed"), {}).items():
                amounts[unit, "settled"].setdefault(source, amount)
        if len(units) > 1:
            issues.add("mixed_units")
        for unit in sorted(units) or [None]:
            phase = {}
            for name in _PAYMENT_STAGES:
                reported = set(amounts[unit, name].values()) if (unit, name) in amounts else set()
                if len(reported) > 1:
                    issues.add("sources_disagree")
                phase[name] = reported.pop() if len(reported) == 1 else None
            taken = phase["captured"] if phase["captured"] is not None else phase["settled"]
            returned = (phase["refunded"] or 0) + (phase["charged_back"] or 0)
            if phase["authorized"] is not None and taken is not None and taken > phase["authorized"]:
                issues.add("captured_above_authorized")
            if returned and taken is None and not {"captured", "settled", "confirmed"} & set(stages):
                issues.add("returned_without_capture")
            if taken is not None and returned > taken:
                issues.add("returned_above_captured")
            if "voided" in stages and {"captured", "settled", "confirmed"} & set(stages[:stages.index("voided")]):
                issues.add("voided_after_capture")
            if "charged_back" in stages and "disputed" not in stages:
                issues.add("chargeback_without_dispute")
            if end and stages[-1] == "authorized" and end - group[-1][1].observed_at > timedelta(days=7):
                issues.add("authorization_still_open")
            rows.append({
                "providers": sorted({feed.provider for _, feed, _ in group}), "unit": unit,
                "latest_stage": stages[-1], **{name: _text(phase[name]) for name in _PAYMENT_STAGES},
                "net": None if taken is None else _text(taken - returned),
                "settlement": "reported" if {"settled", "confirmed"} & set(stages) else "not_reported",
                "issues": sorted(issues), "started_at": group[0][1].observed_at.isoformat(),
                "updated_at": group[-1][1].observed_at.isoformat(), "receipts": [r[0] for r in group],
            })
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    rows.sort(key=lambda row: not row["issues"])
    totals: dict = defaultdict(lambda: [0, *[Decimal(0)] * len(_PAYMENT_STAGES)])
    for row in rows:
        if row["unit"]:
            totals[row["unit"]][0] += 1
            for i, name in enumerate(_PAYMENT_STAGES, 1):
                totals[row["unit"]][i] += Decimal(row[name] or 0)
    return {"payments": rows, "totals": [
        {"unit": unit, "payments": count, **{n: _text(a) for n, a in zip(_PAYMENT_STAGES, values)}, "receipts": []}
        for unit, (count, *values) in sorted(totals.items())
    ]}, excluded, {"lifecycle_issues"} if any(row["issues"] for row in rows) else set()


def _profit_fields(report: MCPFeedObservation) -> dict[str, str]:
    return cost_fields(report) | ({"realized_pnl": "realized_pnl"} if "realized_pnl" in report.metrics else {})


def _profitability(subject: FeedSubject, reports: list[Evidence]) -> tuple[dict, list, set]:
    accepted, exclusions = booked_claims(
        subject, [(r[0], r[1]) for r in reports], [r[1] for r in reports], _profit_fields)

    def table(key: Callable) -> list[dict]:
        groups: dict = defaultdict(lambda: [defaultdict(Decimal), []])
        for receipt, feed, metric, unit, amount in accepted:
            column = metric if metric in {"revenue", "savings", "realized_pnl"} else "costs"
            values, receipts = groups[(*key(feed), unit)]
            values[column] += amount
            if receipt not in receipts:
                receipts.append(receipt)
        rows = []
        for name, (values, receipts) in sorted(groups.items(), key=lambda entry: str(entry[0])):
            net = values["revenue"] - values["costs"]
            rows.append((name, {
                "unit": name[-1], "revenue": _text(values["revenue"]), "costs": _text(values["costs"]),
                "net": _text(net), "margin_percent": _ratio(net, values["revenue"]),
                "estimated_savings": _text(values["savings"]), "realized_pnl": _text(values["realized_pnl"]),
                "receipts": receipts}))
        return rows

    sources = [{"provider": name[0], "activity": name[1], "instrument": name[2], **row} for name, row in
               table(lambda f: (f.provider, f.activity, f.dimensions.get("instrument")))]
    costs: dict = defaultdict(lambda: [Decimal(0), []])
    for receipt, _, metric, unit, amount in accepted:
        if metric not in {"revenue", "savings", "realized_pnl"}:
            costs[unit, metric][0] += amount
            costs[unit, metric][1].append(receipt)
    drivers = [{"cost": metric, "unit": unit, "amount": _text(amount), "receipts": receipts}
               for (unit, metric), (amount, receipts) in sorted(costs.items(), key=lambda e: (e[0][0], -e[1][0]))]
    gaps = {"excluded_cost_components"} if exclusions else set()
    return {"totals": [row for _, row in table(lambda f: ())], "sources": sources, "cost_drivers": drivers}, exclusions, gaps


def _returned(reports: list[Evidence]) -> dict[str, dict[str, Decimal] | None]:
    """Amount returned per payment and unit. None means the whole payment, or an unclear amount."""
    parts: dict = defaultdict(lambda: defaultdict(Decimal))
    whole = set()
    for _, feed, _ in reports:
        if not feed.correlation_id or feed.stage not in REVERSED:
            continue
        amount, unit = _number(feed, "amount")
        if feed.stage in {"refunded", "charged_back"} and amount is not None and unit and amount >= 0:
            parts[feed.correlation_id][unit, feed.provider, feed.integration_id] += amount
        else:
            whole.add(feed.correlation_id)
    result: dict = dict.fromkeys(whole)
    for reference, sources in parts.items():
        units = {unit for unit, *_ in sources}
        # Two sources can witness one refund. Net it only when they agree.
        if reference not in whole:
            result[reference] = dict(zip(units, set(sources.values()))) if (
                len(units) == 1 and len(set(sources.values())) == 1) else None
    return result


def _transfers(reports: list[Evidence]) -> tuple[list, list]:
    """Booked, single-claim movements between two named parties, net of partial refunds."""
    def claim(feed):
        parties = (feed.participants.get(role) for role in ("payer", "payee"))
        return *(party and _actor(party) for party in parties), *_number(feed, "amount")

    settled_later = _confirmed_then_settled(
        (f, claim(f)) for _, f, _ in reports if f.basis == "source_reported" and "amount" in f.metrics)

    def restated(feed):
        return feed.stage == "confirmed" and _phase_key(feed, claim(feed)) in settled_later

    references = Counter(f.correlation_id for _, f, _ in reports
                         if f.correlation_id and f.stage in BOOKED and "amount" in f.metrics and not restated(f))
    returned = _returned(reports)
    transfers, excluded = [], []
    for receipt, feed, _ in reports:
        payer, payee = feed.participants.get("payer"), feed.participants.get("payee")
        if "amount" not in feed.metrics or feed.stage in REVERSED:
            continue
        amount, unit = _number(feed, "amount")
        back = returned.get(feed.correlation_id, {})
        undone = back is None or back.get(unit, Decimal(0)) >= amount > 0 or bool(back.keys() - {unit})
        reasons = [reason for bad, reason in (
            (not payer or not payee or payer == payee, "missing_payer_or_payee"),
            (unit is None, "missing_unit"), (feed.stage not in BOOKED, "unconfirmed_stage"),
            (feed.basis != "source_reported", "unverified_basis"),
            (not feed.correlation_id, "missing_event_reference"),
            (restated(feed), "counted_when_settled"),
            (not restated(feed) and references[feed.correlation_id] > 1, "repeated_claim"),
            (undone, "reversed_or_removed"), (amount < 0, "negative_amount")) if bad]
        if reasons:
            excluded.append({"receipt": receipt, "reasons": reasons})
        else:
            transfers.append((receipt, feed, payer, payee, unit, amount - back.get(unit, 0)))
    return transfers, excluded


booked_transfers = _transfers


def _capital(subject: FeedSubject, reports: list[Evidence]) -> tuple[dict, list, set]:
    transfers, excluded = _transfers(reports)
    flows: dict = defaultdict(lambda: [Decimal(0), set(), []])
    attributed: dict = defaultdict(lambda: [Decimal(0), []])
    balance: dict = defaultdict(lambda: [Decimal(0), Decimal(0), []])
    for receipt, feed, payer, payee, unit, amount in transfers:
        flow = flows[_actor(payer), _actor(payee), unit]
        flow[0] += amount
        flow[1].add(feed.provider)
        flow[2].append(receipt)
        if subject in (payer, payee):
            side = balance[unit]
            side[int(payer == subject)] += amount
            side[2].append(receipt)
        for role in ("principal", "requester", "approver", "operator"):
            if role in feed.participants:
                claim = attributed[role, _actor(feed.participants[role]), _actor(payer), unit]
                claim[0] += amount
                claim[1].append(receipt)
    return {
        "movements": [{"payer": a, "payee": b, "unit": unit, "amount": _text(amount), "transfers": len(receipts),
                       "providers": sorted(providers), "receipts": receipts}
                      for (a, b, unit), (amount, providers, receipts) in
                      sorted(flows.items(), key=lambda e: (e[0][2], -e[1][0]))],
        "subject_net": [{"unit": unit, "received": _text(received), "paid": _text(paid),
                         "net": _text(received - paid), "receipts": receipts}
                        for unit, (received, paid, receipts) in sorted(balance.items())],
        "attribution": [{"role": role, "actor": actor, "payer": payer, "unit": unit, "amount": _text(amount),
                         "receipts": receipts}
                        for (role, actor, payer, unit), (amount, receipts) in sorted(attributed.items())],
        "crossings": _crossings(reports),
    }, excluded, {"excluded_movements"} if excluded else set()


def _sending_leg(ends: list[MCPFeedObservation]) -> int | None:
    """Which leg the money left from, or None. Two networks do not share a clock, so times cannot tell."""
    amounts = [_number(feed, "amount")[0] or Decimal(0) for feed in ends]
    if len(ends) == 1:
        return 0 if amounts[0] < 0 else None
    if len(ends) != 2:
        return None
    if min(amounts) < 0 < max(amounts):
        return amounts.index(min(amounts))
    # The traveller pays on one network and is paid on the other. A bridge operator does the reverse.
    found = {i for i in (0, 1) for payer in [ends[i].participants.get("payer")]
             if payer and payer.kind != "organization" and payer == ends[1 - i].participants.get("payee")}
    return found.pop() if len(found) == 1 else None


def _crossings(reports: list[Evidence]) -> list[dict]:
    """Bridge legs that name one shared event. Matching amounts or times alone never join two networks."""
    legs = defaultdict(list)
    for item in reports:
        feed = item[1]
        if (feed.activity == "bridge_leg" and feed.correlation_id and feed.basis == "source_reported"
                and "network" in feed.dimensions):
            legs[feed.correlation_id].append(item)
    rows = []
    for group in legs.values():
        group.sort(key=lambda r: (r[1].observed_at, r[0]))
        networks = sorted(dict.fromkeys(f.dimensions["network"] for _, f, _ in group))
        ends = [next(f for _, f, _ in reversed(group) if f.dimensions["network"] == n) for n in networks]
        issues = set()
        if len(networks) == 1:
            issues.add("other_side_not_reported")
        if len(networks) > 2:
            issues.add("more_than_two_networks")
        if any(f.stage in REVERSED | {"failed"} for f in ends):
            issues.add("returned_or_failed")
        elif any(f.stage not in BOOKED for f in ends):
            issues.add("not_settled")
        leaving = _sending_leg(ends)
        if leaving:
            networks.reverse()
            ends.reverse()
        known = leaving is not None
        if not known:
            issues.add("direction_not_reported")
        amounts = [(None if amount is None else abs(amount), unit) for amount, unit in (_number(f, "amount") for f in ends)]
        (first, unit), (second, other) = [*amounts, (None, None)][:2] if len(ends) < 3 else [(None, None)] * 2
        same = first is not None and second is not None and unit is not None and unit == other
        if len(ends) == 2 and not same:
            issues.add("amounts_not_comparable")
        if known and same and second > first:
            issues.add("received_above_sent")
        apart = _seconds(ends[1].observed_at - ends[0].observed_at) if len(ends) == 2 else None
        rows.append({
            "from_network": networks[0] if known else None, "to_network": networks[1] if known and len(ends) == 2 else None,
            "networks": networks, "amounts": [f"{_text(a)} {u or 'unknown unit'}" for a, u in amounts if a is not None],
            "providers": sorted({f.provider for _, f, _ in group}),
            "sent": _text(first) if known else None, "sent_unit": unit if known else None,
            "received": _text(second) if known else None, "received_unit": other if known else None,
            "difference": _text(first - second if known else abs(first - second)) if same else None,
            "seconds": apart if known or apart is None else abs(apart),
            "state": "complete" if len(ends) == 2 and not issues & {"returned_or_failed", "not_settled"} else "open",
            "issues": sorted(issues), "receipts": [r[0] for r in group],
        })
    return rows


# --- Recorded relationships ------------------------------------------------------------------------

_KINDS = {VertexType.AGENT: "agent", VertexType.USER: "human", VertexType.WALLET: "wallet",
          VertexType.ORGANIZATION: "organization"}
_RELATIONSHIPS = [
    EdgeType.OWNS, EdgeType.OWNS_AGENT, EdgeType.OWNS_WALLET, EdgeType.CONTROLS, EdgeType.BENEFICIAL_OF,
    EdgeType.DELEGATES, EdgeType.DELEGATED_TO, EdgeType.AUTHORIZED_AGENT, EdgeType.PRINCIPAL_OF, EdgeType.SUPERVISES,
    EdgeType.AGENT_ACTED_ON_BEHALF_OF, EdgeType.SPAWNED_SUBAGENT, EdgeType.FUNDS_AGENT, EdgeType.FUNDS_AGENT_WALLET,
    EdgeType.MEMBER_OF, EdgeType.EMPLOYEE_OF,
]
_OWNERSHIP = frozenset({EdgeType.OWNS, EdgeType.OWNS_AGENT, EdgeType.OWNS_WALLET, EdgeType.BENEFICIAL_OF})


def _active(props: dict, cutoff: datetime) -> bool:
    try:
        # A link that ended after the chosen time was still in force then.
        if any(_instant(props[key]) <= cutoff for key in ("revoked_at", "superseded_at") if props.get(key)):
            return False
        start = _instant(props["valid_from"]) if props.get("valid_from") else None
        end = _instant(props["valid_to"]) if props.get("valid_to") else None
        return (start is None or start <= cutoff) and (end is None or cutoff < end)
    except (TypeError, ValueError):
        return False


async def _relationships(tenant: str, seeds: list[FeedSubject], cutoff: datetime,
                         allowed: Callable[[FeedSubject], Awaitable[bool]]) -> tuple[list, bool]:
    """Recorded links within three steps. Both ends must be visible to this caller."""
    from governance.consent.authority import evaluate_consent

    graph = get_graph_client()
    edges, cut = await graph.get_edges_for_tenant(tenant, RELATIONSHIP_LIMIT, edge_types=_RELATIONSHIPS)
    if cut:
        # Keep the chosen actor's own links even when the tenant has more than one read returns.
        edges = [e for e in await graph.get_edges(seeds[0].id, direction="both")
                 if e.edge_type in _RELATIONSHIPS] + edges
    near = defaultdict(list)
    for edge in edges:
        if str(edge.properties.get("tenant_id") or edge.properties.get("tenantId")) == tenant and _active(
                edge.properties, cutoff):
            near[edge.from_vertex_id].append(edge)
            near[edge.to_vertex_id].append(edge)
    known = {s.id: s for s in seeds}
    frontier, links, seen, consent = list(known), [], set(), {}
    for hop in range(1, MAX_HOPS + 1):
        found = [e for actor in frontier for e in near[actor]]
        unknown = list(dict.fromkeys(
            v for e in found for v in (e.from_vertex_id, e.to_vertex_id) if v not in known))
        cut = cut or len(unknown) > LOOKUP_LIMIT
        for vertex in await graph.get_vertices_by_ids(tenant, unknown[:LOOKUP_LIMIT]) if unknown else []:
            if vertex.vertex_type in _KINDS:
                actor = FeedSubject(kind=_KINDS[vertex.vertex_type], id=vertex.vertex_id)
                if await allowed(actor):
                    known[actor.id] = actor
        following = []
        for edge in found:
            key = (edge.from_vertex_id, edge.edge_type, edge.to_vertex_id)
            source, target = known.get(edge.from_vertex_id), known.get(edge.to_vertex_id)
            if key in seen or not source or not target:
                continue
            seen.add(key)
            # A person's delegation needs its own consent, as the delegation recipe requires.
            people = [a.id for a in (source, target) if a.kind == "human"]
            for person in people if "agent" in (source.kind, target.kind) else []:
                if person not in consent:
                    consent[person], _ = await evaluate_consent(tenant, person, None, "agent")
            if "agent" in (source.kind, target.kind) and not all(consent[p] for p in people):
                continue
            links.append((hop, edge, source, target))
            following += [source.id, target.id]
        frontier = [a for a in dict.fromkeys(following)]
        if len(links) >= LINK_LIMIT and hop < MAX_HOPS:
            cut = True
            break
        if not found:
            break
    return links, cut


def _control(subject: FeedSubject, reports: list[Evidence], links: list) -> dict:
    recorded = [{
        "from": _actor(source), "relationship": edge.edge_type, "to": _actor(target),
        "meaning": meaning_of(edge.edge_type), "steps_from_subject": hop,
        "evidence_status": edge.properties.get("evidence_status"),
        "valid_from": edge.properties.get("valid_from"), "receipts": [],
    } for hop, edge, source, target in links]
    direct = {a.id for _, _, s, t in links if subject in (s, t) for a in (s, t)}
    together: dict = defaultdict(lambda: [set(), []])
    for receipt, feed, _ in reports:
        if subject not in feed.roles().values():
            continue
        for role, actor in feed.roles().items():
            if actor != subject:
                together[actor.id, _actor(actor)][0].add(role)
                if receipt not in together[actor.id, _actor(actor)][1]:
                    together[actor.id, _actor(actor)][1].append(receipt)
    return {"recorded": recorded, "shared": _shared(subject, reports, links), "reported_together": [
        {"actor": name, "roles": sorted(roles), "reports": len(receipts),
         "relationship": "recorded" if key in direct else "none_recorded", "receipts": receipts}
        for (key, name), (roles, receipts) in sorted(together.items(), key=lambda e: -len(e[1][1]))
    ]}


def _shared(subject: FeedSubject, reports: list[Evidence], links: list) -> list[dict]:
    """Actors that connect the subject to more than one agent: a funder, a wallet, a payee or an owner."""
    ties: dict = defaultdict(lambda: defaultdict(list))
    for _, edge, source, target in links:
        for hub, agent in ((source, target), (target, source)):
            if agent.kind == "agent":
                ties[_actor(hub), "recorded " + str(getattr(edge.edge_type, "value", edge.edge_type)).lower()][_actor(agent)] += []
    for receipt, _, payer, payee, _, _ in _transfers(reports)[0]:
        if payee.kind == "agent":
            ties[_actor(payer), "booked funding"][_actor(payee)].append(receipt)
        if payer.kind == "agent":
            ties[_actor(payee), "booked payee"][_actor(payer)].append(receipt)
    for receipt, feed, _ in reports:
        wallet = feed.participants.get("wallet")
        for actor in {_actor(a): a for a in feed.roles().values()}.values() if wallet else ():
            if actor.kind == "agent":
                ties[_actor(wallet), "wallet in the same reports"][_actor(actor)].append(receipt)
    me = _actor(subject)
    return [{
        "through": hub, "link": link, "agents": sorted(agents), "agent_count": len(agents),
        "receipts": list(dict.fromkeys(r for found in agents.values() for r in found)),
    } for (hub, link), agents in sorted(ties.items(), key=lambda t: (-len(t[1]), t[0]))
        if len(agents) > 1 and (hub == me or me in agents)]


# --- Time ------------------------------------------------------------------------------------------

def _replay(subject: FeedSubject, reports: list[Evidence]) -> tuple[dict, list]:
    from ingestion.silver.projectors.silver_graph_projector import feed_series_id

    if not reports:
        return {"changes": []}, []
    ordered = sorted(reports, key=lambda r: (r[1].observed_at, r[0]))
    times = sorted({r[1].observed_at for r in ordered})
    if len(times) > FRAMES:
        step = (times[-1] - times[0]) / (FRAMES - 1)
        times = [times[0] + step * i for i in range(FRAMES - 1)] + [times[-1]]
    frames, changes, position = [], [], 0
    seen: dict[str, bool] = {}
    for at in times:
        arrived = []
        while position < len(ordered) and ordered[position][1].observed_at <= at:
            arrived.append(ordered[position])
            position += 1
        new, active = [], []
        for _, feed, _ in arrived:
            series = feed_series_id(feed.tenant_id, feed)
            if series not in seen:
                new.append(series)
            if series not in active:
                active.append(series)
            seen[series] = feed.stage not in REVERSED
        # A later refund had not happened yet, so each moment nets only the reports up to it.
        net: dict = defaultdict(Decimal)
        for _, _, payer, payee, unit, amount in _transfers(ordered[:position])[0]:
            if subject in (payer, payee):
                net[unit] += amount if payee == subject else -amount
        frames.append({
            "at": at.isoformat(), "active": active[:SECTION_LIMIT], "new": new[:SECTION_LIMIT],
            "visible": [s for s, live in seen.items() if live][:200],
        })
        changes.append({
            "at": at.isoformat(), "reports": len(arrived), "total_reports": position, "new_series": len(new),
            # A backfill describes the past. Nobody could have acted on it then.
            "received_by_then": sum(_instant(r[2]) <= at for r in ordered[:position]),
            "net_transfers": [f"{_text(amount)} {unit}" for unit, amount in sorted(net.items())],
            "receipts": [r[0] for r in arrived[:SECTION_LIMIT]],
        })
    return {"changes": changes}, frames


def _anomalies(reports: list[Evidence], end: datetime | None) -> dict:
    signals = []

    def signal(kind: str, at: datetime, receipts: list[str], feed: MCPFeedObservation, **detail) -> None:
        signals.append({"signal": kind, "at": at.isoformat(), "provider": feed.provider, "activity": feed.activity,
                        "metric": None, "unit": None, "value": None, "typical": None, "score": None,
                        **detail, "receipts": receipts})

    ordered = sorted(reports, key=lambda r: (r[1].observed_at, r[0]))
    series, sources, phases = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in ordered:
        feed = item[1]
        sources[feed.provider, feed.integration_id, feed.tool_name, feed.activity].append(item)
        if feed.correlation_id and feed.stage:
            phases[feed.correlation_id, feed.provider, feed.activity].append(item)
        if feed.stage not in REVERSED:
            for metric in feed.metrics:
                series[feed.provider, feed.integration_id, feed.activity, feed.stage,
                       tuple(sorted(feed.dimensions.items())), metric, feed.metric_units.get(metric)].append(item)
    for (*_, metric, unit), items in series.items():
        values = [Decimal(feed.metrics[metric]) for _, feed, _ in items]
        # A market drifts, so its usual level is the last one plus the usual step.
        drifts = items[0][1].category == "market"
        steps = [b - a for a, b in zip(values, values[1:])]
        for i in range(9 if drifts else 8, len(values)):
            prior = steps[max(0, i - 51):i - 1] if drifts else values[max(0, i - 50):i]
            middle = median(prior)
            spread = median([abs(v - middle) for v in prior])
            middle += values[i - 1] if drifts else 0
            distance = abs(values[i] - middle)
            # With no usual spread, only a value at least three times the usual one stands out.
            if (spread and distance * Decimal("0.6745") > 5 * spread) or (
                    not spread and middle and distance >= 2 * abs(middle)):
                receipt, feed, _ = items[i]
                signal("unusual_value", feed.observed_at, [receipt], feed, metric=metric, unit=unit,
                       value=_text(values[i]), typical=_text(middle),
                       score=_ratio(distance * Decimal("0.6745"), spread, 1) if spread else None)
    for items in sources.values():
        feed = items[-1][1]
        times = [f.observed_at for _, f, _ in items]
        steps = [_seconds(b - a) for a, b in zip(times, times[1:]) if b > a]
        if len(steps) >= 8:
            usual = median(steps)
            pairs = [*zip(items, items[1:]), *([(items[-1], None)] if end else [])]
            for (receipt, before, _), after in pairs:
                gap = _seconds((after[1].observed_at if after else end) - before.observed_at)
                if gap > max(3600, 5 * usual):
                    signal("reporting_gap", before.observed_at, [receipt, *([after[0]] if after else [])], feed,
                           metric="seconds", value=str(gap), typical=str(int(usual)))
        hours = Counter(t.replace(minute=0, second=0, microsecond=0) for t in times)
        for i, hour in enumerate(sorted(hours)):
            earlier = [hours[h] for h in sorted(hours)[:i]]
            if len(earlier) >= 8 and hours[hour] > max(5, 4 * median(earlier)):
                signal("activity_burst", hour, [r for r, f, _ in items if f.observed_at.replace(
                    minute=0, second=0, microsecond=0) == hour][:20], feed, metric="reports_per_hour",
                    value=str(hours[hour]), typical=str(median(earlier)))
    for items in phases.values():
        for (first, a, _), (second, b, _) in zip(items, items[1:]):
            if a.stage in {"settled", "confirmed", "filled", "captured"} and b.stage in {
                    "failed", "cancelled", "denied", "pending", "submitted", "authorized", "expired"}:
                signal("stage_regression", b.observed_at, [first, second], b, value=b.stage, typical=a.stage)
    paid, recent = defaultdict(list), {}
    for receipt, feed, payer, payee, unit, amount in sorted(_transfers(reports)[0], key=lambda t: t[1].observed_at):
        earlier = paid[_actor(payer)]
        if len(earlier) >= 5 and _actor(payee) not in earlier:
            signal("new_counterparty", feed.observed_at, [receipt], feed, value=_actor(payee), unit=unit,
                   typical=f"{len(set(earlier))} known")
        earlier.append(_actor(payee))
        key = (_actor(payer), _actor(payee), unit, amount)
        if key in recent and feed.observed_at - recent[key][1] <= timedelta(minutes=10):
            signal("possible_duplicate_transfer", feed.observed_at, [recent[key][0], receipt], feed,
                   metric="amount", unit=unit, value=_text(amount))
        recent[key] = (receipt, feed.observed_at)
    return {"signals": sorted(signals, key=lambda s: s["at"], reverse=True)}


def _holder(feed: MCPFeedObservation) -> str | None:
    owner = feed.subject or feed.participants.get("wallet") or feed.participants.get("principal")
    return _actor(owner) if owner else None


def _outage(subject: FeedSubject, reports: list[Evidence], links: list, provider: str) -> tuple[dict, list, set]:
    """Who relies on one provider: what they hold there, pay through it, or read from it."""
    gaps: set = set()
    affected, reached = [], {}

    def add(actor, reliance, detail, unit, share, alternatives, receipts):
        affected.append({
            "actor": actor, "reliance": reliance, "detail": detail, "unit": unit,
            "share_percent": None if share is None else _ratio(share, Decimal(1)),
            "alternatives": sorted(alternatives), "receipts": receipts})
        weight = Decimal(1) if share is None else share
        if actor not in reached or reached[actor][1] < weight:
            reached[actor] = (0, weight)

    for owner, (receipt, feed, _) in _latest(reports, _holder)[0]:
        quantity, unit = _number(feed, "quantity", "balance", "collateral")
        if feed.provider == provider and quantity:
            add(owner, "holding", f"{_text(quantity)} {feed.dimensions.get('instrument', '')}".strip(), unit, None, (), [receipt])
    paid: dict = defaultdict(lambda: defaultdict(lambda: [Decimal(0), []]))
    for receipt, feed, payer, payee, unit, amount in _transfers(reports)[0]:
        for actor, side in ((payer, "paid"), (payee, "received")):
            total = paid[_actor(actor), side, unit][feed.provider]
            total[0] += amount
            total[1].append(receipt)
    for (actor, side, unit), sources in paid.items():
        total = sum(amount for amount, _ in sources.values())
        if provider in sources and total:
            amount, receipts = sources[provider]
            add(actor, "payments " + side, _text(amount), unit, amount / total, sources.keys() - {provider}, receipts)
    read: dict = defaultdict(lambda: defaultdict(list))
    for receipt, feed, _ in reports:
        for actor in {_actor(a) for a in feed.subjects().values()} if feed.activity not in _HOLDINGS else ():
            read[actor, feed.activity][feed.provider].append(receipt)
    for (actor, activity), sources in read.items():
        if provider in sources:
            used = sum(len(r) for r in sources.values())
            add(actor, "activity", activity, None, Decimal(len(sources[provider])) / used,
                sources.keys() - {provider}, sources[provider])
    paths = _spread(reports, links, reached)
    if not affected:
        gaps.add("no_reported_dependency")
    affected.sort(key=lambda row: (row["actor"] != _actor(subject), -Decimal(row["share_percent"] or 100), row["actor"]))
    return {"scenario": [{"provider_failure": provider, **_reach(subject, reached), "receipts": []}],
            "affected": affected, "paths": paths}, [], gaps


def _reach(subject: FeedSubject, reached: dict) -> dict:
    hop, weight = reached.get(_actor(subject), (None, None))
    return {"subject_reached": hop is not None, "steps_from_exposure": hop,
            "dependence_percent": None if weight is None else _ratio(weight, Decimal(1)), "actors_reached": len(reached)}


def _propagation(subject: FeedSubject, reports: list[Evidence], links: list, instrument: str,
                 shock: Decimal) -> tuple[dict, list, set]:
    holdings, _, _ = _latest(reports, _holder)
    direct, excluded, gaps = [], [], set()
    reached: dict[str, tuple[int, Decimal]] = {}
    for owner, (receipt, feed, _) in holdings:
        quantity, unit = _number(feed, "quantity", "balance")
        # "ETH-PERP" is exposure to ETH because the venue counts it in ETH.
        if instrument not in (feed.dimensions.get("instrument"), unit) or not quantity:
            continue
        value, value_unit = _value(feed)
        mark, mark_unit, _ = _mark(feed)
        limit, limit_unit = _number(feed, "liquidation_price")
        change = None if value is None or value_unit is None else (
            value * shock / 100 * (1 if quantity > 0 else -1))
        if change is None:
            gaps.add("unpriced_exposure")
            excluded.append({"receipt": receipt, "reasons": ["no_value_with_a_unit"]})
        crossed = (None if mark is None or limit is None or mark_unit != limit_unit
                   else _crosses(quantity, mark * (1 + shock / 100), limit))
        direct.append({
            "actor": owner, "provider": feed.provider, "instrument": feed.dimensions.get("instrument"),
            "quantity": _text(quantity), "quantity_unit": unit, "value_change": _text(change), "unit": value_unit,
            "past_reported_liquidation": crossed, "receipts": [receipt],
        })
        if change is None or change < 0 or crossed:
            reached[owner] = (0, Decimal(1))
    paths = _spread(reports, links, reached)
    summary = [{"instrument": instrument, "price_change_percent": _text(shock), **_reach(subject, reached), "receipts": []}]
    if not direct:
        gaps.add("no_reported_exposure")
    return {"scenario": summary, "direct_exposure": direct, "paths": paths}, excluded, gaps


def _spread(reports: list[Evidence], links: list, reached: dict[str, tuple[int, Decimal]]) -> list[dict]:
    """Follow income and ownership from the actors already reached, and add everyone they lead to."""
    # A payee depends on a payer by the share of its reported income that the payer provided.
    transfers, _ = _transfers(reports)
    income: dict = defaultdict(Decimal)
    flows: dict = defaultdict(lambda: [Decimal(0), []])
    for receipt, _, payer, payee, unit, amount in transfers:
        income[_actor(payee), unit] += amount
        flows[_actor(payer), _actor(payee), unit][0] += amount
        flows[_actor(payer), _actor(payee), unit][1].append(receipt)
    steps = defaultdict(list)
    for (payer, payee, unit), (amount, receipts) in flows.items():
        if amount:
            steps[payer].append((payee, "paid_by", amount / income[payee, unit], unit, amount, receipts))
    for _, edge, source, target in links:
        if edge.edge_type in _OWNERSHIP:
            steps[_actor(target)].append((_actor(source), "owns", Decimal(1), None, None, []))
    paths, frontier = [], dict(reached)
    for hop in range(1, MAX_HOPS + 1):
        following: dict[str, tuple[int, Decimal]] = {}
        for origin, (_, weight) in frontier.items():
            for target, relation, share, unit, amount, receipts in steps[origin]:
                if target in reached:
                    continue
                weighted = weight * share
                paths.append({
                    "hop": hop, "from": origin, "to": target, "through": relation, "unit": unit,
                    "booked_amount": _text(amount), "dependence_percent": _ratio(weighted, Decimal(1)),
                    "receipts": receipts})
                if target not in following or following[target][1] < weighted:
                    following[target] = (hop, weighted)
        reached.update(following)
        frontier = following
    return sorted(paths, key=lambda row: (row["hop"], -Decimal(row["dependence_percent"])))


def _completeness(reports: list[Evidence], replaced: set[str], cutoff: datetime) -> tuple[dict, set]:
    sources: dict = defaultdict(list)
    for item in reports:
        feed = item[1]
        sources[feed.provider, feed.integration_id, feed.tool_name, feed.activity].append(item)
    rows, gaps = [], set()
    for (provider, integration, tool, activity), items in sorted(sources.items()):
        times = sorted({f.observed_at for _, f, _ in items})
        steps = [_seconds(b - a) for a, b in zip(times, times[1:])]
        lags = [max(0, _seconds(_instant(at) - f.observed_at)) for _, f, at in items]
        latest = max(items, key=lambda r: r[1].observed_at)[1]
        public = latest.public_sample
        snapshot = activity in _HOLDINGS
        row = {
            "provider": provider, "integration": integration, "tool": tool, "activity": activity,
            "reports": len(items), "first_at": times[0].isoformat(), "last_at": times[-1].isoformat(),
            "typical_interval_seconds": int(median(steps)) if steps else None,
            "longest_gap_seconds": max(steps) if steps else None, "freshness": latest.freshness(cutoff),
            "typical_receipt_delay_seconds": int(median(lags)),
            "without_units": sum(bool(f.metrics.keys() - f.metric_units.keys()) for _, f, _ in items),
            "without_stage": 0 if public or snapshot else sum(f.stage is None for _, f, _ in items),
            "without_reference": 0 if public or snapshot else sum(f.correlation_id is None for _, f, _ in items),
            "not_source_reported": sum(f.basis != "source_reported" for _, f, _ in items),
            "corrected": sum(r[0] in replaced for r in items), "receipts": [items[0][0]],
        }
        issues = [name for name in ("without_units", "without_stage", "without_reference", "not_source_reported")
                  if row[name]] + (["stale"] if row["freshness"] == "stale" else [])
        rows.append({**row, "issues": issues})
        if issues:
            gaps.add("incomplete_sources")
    return {"sources": rows}, gaps


async def analyse(recipe: str, *, tenant: str, subject: FeedSubject | None, reports: list[Evidence],
                  cutoff: datetime, allowed: Callable[[FeedSubject], Awaitable[bool]],
                  instrument: str | None = None, shock: Decimal | None = None,
                  outage: str | None = None, until: datetime | None = None, continued: bool = False,
                  replaced: set[str] | None = None, context: Iterable[Evidence] = ()) -> tuple[dict, set[str]]:
    """Run one analytic recipe over every accessible report in this scan, not only the displayed page.

    ``replaced`` may name corrections outside these reports. ``context`` holds account summaries outside
    the instrument filter. On a ``continued`` page, newer reports exist, so its end is not an end of reporting.
    """
    replaced = superseded(reports) if replaced is None else replaced
    context = [r for r in context if r[0] not in replaced]
    replaced = replaced & {r[0] for r in reports}
    end = None if continued else min(cutoff, until or cutoff)
    current = [r for r in reports if r[0] not in replaced]
    excluded = [{"receipt": r, "reasons": ["corrected"]} for r in sorted(replaced)]
    gaps, frames = {"corrected_reports"} if replaced else set(), None
    more, found = [], set()
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        if recipe == "completeness":
            sections, found = _completeness(reports, replaced, cutoff)
            excluded = []
        elif recipe == "portfolio":
            sections, more, found = _portfolio(subject, current, cutoff, context)
        elif recipe == "liquidation":
            sections, more, found = _liquidation(subject, current, shock, context)
        elif recipe == "lifecycle":
            sections, more, found = _lifecycle(current, end)
        elif recipe == "profitability":
            sections, more, found = _profitability(subject, current)
        elif recipe == "capital":
            sections, more, found = _capital(subject, current)
        elif recipe == "replay":
            sections, frames = _replay(subject, current)
        elif recipe == "anomalies":
            sections = _anomalies(current, end)
    if recipe in ("control", "propagation"):
        parties = {s.id: s for _, f, _ in current for s in f.subjects().values()}
        parties.pop(subject.id, None)
        seeds = [subject] if recipe == "control" else [subject, *parties.values()]
        links, cut = await _relationships(tenant, seeds, cutoff, allowed)
        if cut:
            gaps.add("relationship_limit")
        with localcontext() as ctx:
            ctx.prec = 200
            if recipe == "control":
                sections = _control(subject, current, links)
            elif outage:
                sections, more, found = _outage(subject, current, links, outage)
            else:
                sections, more, found = _propagation(subject, current, links, instrument, Decimal(-10) if shock is None else shock)
    excluded += more
    gaps |= found
    if excluded:
        gaps.add("excluded_reports")
    if any(len(rows) > SECTION_LIMIT for rows in sections.values()) or len(excluded) > SECTION_LIMIT * 2:
        gaps.add("analysis_limit")
    result = {
        "kind": recipe, "method": METHODS[recipe], "reports_considered": len(current),
        "sections": {name: [{**row, "receipts": row["receipts"][:20]} for row in rows[:SECTION_LIMIT]]
                     for name, rows in sections.items()},
        "excluded": excluded[:SECTION_LIMIT * 2],
    }
    if frames is not None:
        result["frames"] = frames
    return result, gaps
