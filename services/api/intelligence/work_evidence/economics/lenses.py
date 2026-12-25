"""Three ways to read one cut (EC-09): the operator of a team, a seller, and a buyer of agent work.

All three read the same records under the engine's rules, so a figure that
appears in two of them is the same figure. ``operator`` and the spend in
``buyer`` cover the cut's periods. ``seller`` reads each order whole: a payment
made before the first period still pays its order.

A money figure is in the cut's unit. An amount with no sourced value in that
unit is listed under ``unvalued`` in its own asset and is in no total.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Callable, Collection, Iterable, Mapping, Optional

from ..contracts import iso, parse_time
from .cash import budgets, chain_of
from .continuity import moves
from .contracts import SUPPORTED, Engagement
from .earned import earned
from .engine import GAPS, Cut, CutLine, hire_cycles, insiders, orders_of, scopes, shares, view
from .limits import limits
from .orders import (
    UNPLACED, OrderMoney, Span, asset_rows, by_order, delivery, mandate_span, native, order_money, out_of_force, payee,
    probe, sale_of,
)

ENDING_SOON = timedelta(days=14)
_CHARGED = {"hire": ("billed", "settled"), "cost": ("incurred", "settled")}
_FUNDING = ("seed", "debt", "subsidy")

HEADLINES = {
    "covered_every_period": "Independent customers covered the recorded costs in every period.",
    "shortfall": "In at least one period, independent customers paid less than the recorded costs.",
    "unknown": "The records do not settle this yet.",
}
STATES = {
    "paid_and_delivered": "The order is paid and the work was delivered.",
    "paid_not_delivered": "The order is paid, its due date has passed and no delivery is recorded.",
    "awaiting_delivery": "The order is paid and is not due yet.",
    "delivery_unknown": "The order is paid and no due date is recorded, so nobody can say that it is late.",
    "delivered_not_paid": "The work was delivered and no payment is recorded.",
    "refunded": "The payment was given back in full.",
    "disputed": "The buyer disputes the work.",
    "pending": "No payment and no delivery is recorded yet.",
}


def scope_keys(cut: Cut, scope: str) -> frozenset[str]:
    readable = scopes(cut)
    if scope not in readable:
        raise KeyError("scope_not_found")
    return readable[scope]


def _frame(cut: Cut, scope: str, keys: Iterable[str]) -> dict[str, Any]:
    return {"scope": scope, "mandates": sorted(keys), "unit": cut.unit, "decimals": cut.decimals}


# ------------------------------------------------------------------ operator

def operator(cut: Cut, scope: str, *, now: Any = None) -> dict[str, Any]:
    """Whether the scope covers its own costs, who paid, and who funds the rest.

    ``now`` is the moment the budget is read at. Without it, that is the end of the cut.
    """
    keys = scope_keys(cut, scope)
    seen = view(cut, scope, keys)
    state = seen["independent_coverage"]
    paid = _who_paid(cut, keys)
    top = next((p for p in paid if p["relation"] == "independent" and int(p["net"]) > 0), None)
    gaps = sorted({g for p in seen["periods"] for g in p["gaps"]})
    return {
        **_frame(cut, scope, keys),
        "headline": {"state": state, "text": HEADLINES[state],
                     "gaps": [{"code": g, "text": GAPS[g]} for g in gaps]},
        "view": seen,
        "who_paid": paid,
        "funding": _funding(cut, keys, seen["periods"]),
        "dependence": {
            "largest_payer": top["payer"] if top else None, "net": top["net"] if top else "0",
            "independent_total": str(sum(int(p["net"]) for p in paid if p["relation"] == "independent")),
            "periods": [{"index": p["index"], "largest_payer": p["largest_payer"], "independent": p["independent"],
                         "margin_without": p["without_largest_payer"]} for p in seen["periods"]]},
        "budget": _budget(cut, keys, now or cut.end),
        "earned": earned(cut, keys, now=parse_time(now or cut.end, "now")),
        "hire_loops": [c for c in hire_cycles(cut) if keys & set(c["mandates"])],
    }


def _who_paid(cut: Cut, keys: frozenset[str]) -> list[dict[str, Any]]:
    """Net per payer over the cut's periods. A hire inside the scope pays nobody new."""
    known = cut.by_operation()
    of: dict[tuple[str, str], list[CutLine]] = defaultdict(list)
    for line in cut.lines:
        row = line.record
        sale = sale_of(line, known)
        if sale and row.mandate in keys:
            of["sale", str(sale.record.payer)].append(line)
        elif row.line_kind == "hire" and row.supplier in keys and row.mandate not in keys:
            of["hire", row.mandate].append(line)
    out = []
    for (source, payer), lines in of.items():
        total: Counter[str] = Counter()
        for i in cut.periods:
            total.update(probe(cut, lines, keys, i).totals)
        unvalued: Counter[tuple[str, int]] = Counter()
        for x in lines:
            if x.value is None and x.period_for(keys) in cut.periods and x.record.stage in ("collected", "settled"):
                unvalued[native(x)] += x.record.money.units * (-1 if x.record.line_kind == "refund" else 1)
        net = total["independent"] + total["related"] + total["unknown"] + total["contract_income"]
        if any((net, total["refunded"], total["unproven"], unvalued)):
            out.append({"payer": payer, "relation": "related" if source == "hire" else cut.relations[payer],
                        "source": source, "net": str(net), "refunded": str(total["refunded"]),
                        "claimed": str(total["unproven"]), "unvalued": asset_rows(unvalued)})
    return sorted(out, key=lambda p: (-int(p["net"]), p["payer"], p["source"]))


def _funding(cut: Cut, keys: frozenset[str], periods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Who put in money that was not earned, next to the difference it may have filled."""
    out, inside = [], {None, *insiders(cut, keys)}
    for p in periods:
        sources: dict[tuple[str, Optional[str]], Counter[str]] = defaultdict(Counter)
        for line in cut.lines:
            row = line.record
            if line.period != p["index"] or row.mandate not in keys or row.stage in ("denied", "estimated"):
                continue
            if row.line_kind in _FUNDING:
                name: tuple[str, Optional[str]] = (row.line_kind, row.payer)
            elif row.line_kind == "cost" and row.paid_by not in inside:
                name = ("paid_by_others", row.paid_by)
            else:
                continue
            sources[name]["amount"] += line.value or 0
            sources[name]["claimed"] += 0 if line.proven else line.value or 0
        backed = sum(c["amount"] - c["claimed"] for c in sources.values())
        out.append({
            "index": p["index"], "difference": str(max(0, -int(p["independent_margin"]))),
            "sources": [{"kind": kind, "from": who, "amount": str(c["amount"]), "claimed": str(c["claimed"])}
                        for (kind, who), c in sorted(sources.items(), key=lambda x: (x[0][0], x[0][1] or ""))],
            # Unpaid bills, money kept from an earlier period, or a funder nobody recorded.
            "not_explained": str(max(0, -int(p["service_margin"]) - backed)),
            "complete": p["coverage"] != "unknown",
        })
    return out


def _budget(cut: Cut, keys: frozenset[str], at: Any) -> dict[str, Any]:
    """What is left of one mandate's limit, from the same reading as every other budget."""
    if len(keys) != 1:
        return {"state": "not_shown", "reason": "several_mandates", "budget": None,
                "text": "Limits belong to one mandate each and cannot be added together."}
    found = next((b for b in budgets(cut, at=at) if b["mandate"] in keys), None)
    if found is None:
        return {"state": "not_shown", "reason": "no_cap", "budget": None,
                "text": "No limit is recorded for this mandate."}
    return {"state": "shown", "reason": None, "budget": found, "text": "A permission to spend, not money held."}


# ------------------------------------------------------------------ seller

def seller(cut: Cut, scope: str, *, now: Any) -> dict[str, Any]:
    """Each order the scope sold: what was asked, paid and given back, and whether the work arrived."""
    keys, moment = scope_keys(cut, scope), parse_time(now, "now")
    money = order_money(cut, moment)
    rows = []
    totals = {state: Counter({"orders": 0}) for state in STATES}
    together = _shared_payers(cut, keys, moment)
    for key, e in sorted(cut.engagements.items(), key=lambda x: (parse_time(x[1].ordered_at, "ordered_at"), x[0])):
        if e.supplier not in keys or parse_time(e.ordered_at, "ordered_at") > moment:
            continue
        m = money.get(key, OrderMoney())
        state, text = _state(e, m, moment)
        if m.unplaced:
            text = f"{text} {UNPLACED}"
        shown = m.show()
        shown["collected"] = shown.pop("paid")
        shown["claimed"] = {"collected": shown["claimed"]["paid"], "refunded": shown["claimed"]["refunded"]}
        inside = e.buyer in keys
        rows.append({"order": key, "buyer": e.buyer, "supplier": e.supplier, "relation": _relation(cut, e.buyer),
                     "inside_scope": inside, "task_ref": e.task_ref, "ordered_at": e.ordered_at, "due_at": e.due_at,
                     "delivered": delivery(e, moment), "delivered_at": e.delivered_at, "acceptance": e.acceptance,
                     "ordered_units": e.ordered_units, "delivered_units": e.delivered_units,
                     **shown, "state": state, "text": text})
        if not inside:
            totals[state].update(orders=1, billed=m.value["billed"], collected=m.value["paid"], net=m.net or 0,
                                 unplaced=int(m.unplaced))
    return {
        **_frame(cut, scope, keys), "now": iso(moment), "orders": rows,
        "totals": {s: {"orders": c["orders"], **{k: str(c[k]) for k in ("billed", "collected")},
                       "net": None if c["unplaced"] else str(c["net"])}
                   for s, c in totals.items()},
        "repeat_customers": _repeat(cut, keys, moment, {a["payer"] for a in together}),
        "shared_payers": together,
        "no_order": _no_order(cut, keys, moment),
    }


def _relation(cut: Cut, party: str) -> str:
    return "related" if party in cut.mandates else cut.relations.get(party, "unknown")


def _state(e: Engagement, m: OrderMoney, now: datetime) -> tuple[str, str]:
    arrived = delivery(e, now)
    if m.was_paid and not m.held and not m.unplaced:
        state = "refunded"
    elif e.acceptance == "disputed":
        state = "disputed"
    elif m.was_paid:
        if arrived == "yes":
            state = "paid_and_delivered"
        elif arrived != "no":
            return "delivery_unknown", "The order is paid. A delivery is stated and nothing backs it."
        elif not e.due_at:
            state = "delivery_unknown"
        else:
            state = "paid_not_delivered" if now > parse_time(e.due_at, "due_at") else "awaiting_delivery"
    elif any(v > 0 for v in m.assets["claimed_paid"].values()):
        return "pending", "A payment is claimed and no provider has reported it."
    elif arrived == "yes":
        state = "delivered_not_paid"
    elif arrived != "no":
        return "pending", "No payment is recorded. A delivery is stated and nothing backs it."
    else:
        state = "pending"
    return state, STATES[state]


def _shared_payers(cut: Cut, keys: frozenset[str], now: datetime) -> list[dict[str, Any]]:
    """Payers and accounts that paid the orders of several buyers, such as a checkout or a custodian.

    The payment does not say which organization is behind it, so that stays
    unknown until a supported role on the account names the buyer.
    """
    paid: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for line, sale, _ in by_order(cut, now):
        order, row = cut.engagements.get(sale.record.order or ""), sale.record
        if line is sale and row.line_kind == "sale" and row.stage == "collected" and order and order.supplier in keys:
            paid[str(row.payer)][order.buyer].add(order.record_id)
    out = []
    for payer, buyers in sorted(paid.items()):
        if len(buyers) < 2:
            continue
        linked = {x.actor_ref for x in cut.account_links if x.account_ref == payer and x.actor_ref
                  and x.verification in SUPPORTED and x.role in ("payer", "authorized_spender", "signer")
                  and parse_time(x.valid_from, "from") <= now
                  and all(now < parse_time(t, "end") for t in (x.valid_to, x.withdrawn_at) if t)}
        out.append({"payer": payer, "buyers": sorted(buyers), "orders": sorted(o for os in buyers.values() for o in os),
                    "known": sorted(linked & set(buyers)), "not_known": sorted(set(buyers) - linked),
                    "text": f"One account paid for {len(buyers)} customers, so the payment alone does not say which"
                            " organization is behind it."})
    return out


def _repeat(cut: Cut, keys: frozenset[str], now: datetime, shared: Collection[str]) -> list[dict[str, Any]]:
    """Independent payers with proven money kept on two or more orders. A shared account is not one customer."""
    kept: dict[str, dict[str, Counter[tuple[str, int]]]] = defaultdict(lambda: defaultdict(Counter))
    net: Counter[str] = Counter()
    whole = cut.by_operation()
    unplaced: set[str] = set()
    for line, sale, placed in by_order(cut, now):
        row = line.record
        if (row.line_kind == "hire" or row.stage != "collected" or row.mandate not in keys
                or not sale.proven or not sale.record.order
                or str(sale.record.payer) in shared or cut.relations.get(str(sale.record.payer)) != "independent"):
            continue
        sign, payer = -1 if row.line_kind == "refund" else 1, str(sale.record.payer)
        kept[payer][sale.record.order][native(line)] += sign * row.money.units
        if placed:
            net[payer] += sign * (line.value or 0)
        elif line.operation not in unplaced:  # no order is known, and the payer still got it back once
            unplaced.add(line.operation)
            net[payer] -= whole[line.operation].value or 0
    paid = {p: sorted(o for o, left in orders.items() if +left) for p, orders in kept.items()}
    return [{"payer": p, "orders": o, "net": str(net[p])} for p, o in sorted(paid.items()) if len(o) > 1]


def _no_order(cut: Cut, keys: frozenset[str], now: datetime) -> dict[str, Any]:
    """Money that came in and cannot be tied to an order the scope sold."""
    rows, total = [], 0
    for line in (part for x in cut.lines for part in shares(x, cut.unit, cut.decimals)):
        row = line.record
        if (row.line_kind, row.stage) not in (("sale", "collected"), ("hire", "settled")) or payee(line) not in keys \
                or line.moved_at > now or (row.line_kind == "hire" and row.mandate in keys):
            continue
        order = cut.engagements.get(row.order or "")
        reason = ("no_order" if not row.order else "order_not_recorded" if order is None
                  else "order_names_another_supplier" if order.supplier != payee(line) else None)
        if reason is None:
            continue
        rows.append({"operation": line.operation, "order": row.order, "reason": reason, "at": iso(line.moved_at),
                     "payer": row.payer or row.mandate, "money": row.money.model_dump(),
                     "value": None if line.value is None else str(line.value), "verification": row.verification})
        total += line.value or 0 if line.proven else 0
    return {"collected": str(total), "payments": rows}


# ------------------------------------------------------------------ buyer

def buyer(cut: Cut, scope: str, *, now: Any) -> dict[str, Any]:
    """What the scope spent, on what, under which permission, and what to check."""
    keys, moment = scope_keys(cut, scope), parse_time(now, "now")
    charges = [x for x in cut.lines
               if x.record.mandate in keys and x.record.stage in _CHARGED.get(x.record.line_kind, ())]
    current = [x for x in charges if x.period in cut.periods]
    spend = [x for x in current if x.record.supplier not in keys]  # a hire inside the scope spends nothing
    spans = {k: mandate_span(m) for k, m in cut.mandates.items()}
    late = [_after_end(cut, x, spans) for x in current]

    def task(x: CutLine) -> Optional[str]:
        order = cut.engagements.get(x.record.order or "")
        return x.record.task_ref or (order.task_ref if order else None)

    return {
        **_frame(cut, scope, keys), "now": iso(moment),
        **_sum(spend),
        "by_task": _by(spend, "task", task),
        "by_mandate": _by(spend, "mandate", lambda x: x.record.mandate),
        "by_supplier": _by(spend, "supplier", lambda x: x.record.supplier or x.record.category,
                           lambda x: "supplier" if x.record.supplier else "category"),
        "by_order": _by([s for x in spend for s in shares(x, cut.unit, cut.decimals)], "order",
                        lambda x: x.record.order),
        "by_project": _by(spend, "project", lambda x: cut.mandates[x.record.mandate].project_ref),
        "by_deployment": _by(spend, "deployment", lambda x: cut.mandates[x.record.mandate].deployment_ref),
        "by_budget": _by(spend, "budget", lambda x: next(
            (k for k in chain_of(cut, x.record.mandate)[0] if cut.mandates[k].cap is not None), None)),
        "limits": [r for r in limits(cut, now=moment) if r["mandate"] in keys],
        "moves": moves(cut, keys, now=moment),
        "charged_twice": _charged_twice(charges),
        "no_order_or_task": [_charge(x) for x in spend if not orders_of(x.record) and not task(x)],
        "authority": _ending(cut, keys, moment),
        "after_authority_ended": [r for r in late if r and r["placed_after_end"]],
        "settled_late": [r for r in late if r and not r["placed_after_end"]],
    }


def _sum(lines: Iterable[CutLine]) -> dict[str, Any]:
    """Spend as the engine counts it. ``claimed`` is the part of it that no provider has reported."""
    total: Counter[str] = Counter()
    unvalued: Counter[tuple[str, int]] = Counter()
    operations = []
    for x in lines:
        operations.append(x.operation)
        if x.value is None:
            unvalued[native(x)] += x.record.money.units
        total["spend"] += x.value or 0
        total["claimed"] += 0 if x.proven else x.value or 0
    return {"spend": str(total["spend"]), "claimed": str(total["claimed"]), "unvalued": asset_rows(unvalued),
            "operations": operations}


def _by(lines: Iterable[CutLine], name: str, key: Callable[[CutLine], Optional[str]],
        kind: Optional[Callable[[CutLine], str]] = None) -> list[dict[str, Any]]:
    of: dict[tuple[Optional[str], Optional[str]], list[CutLine]] = defaultdict(list)
    for x in lines:
        of[key(x), kind(x) if kind else None].append(x)
    rows = [{name: k, **({"kind": what} if what else {}), **_sum(group)} for (k, what), group in of.items()]
    return sorted(rows, key=lambda r: (-int(r["spend"]), r[name] or "", r.get("kind", "")))


def _charge(x: CutLine) -> dict[str, Any]:
    row = x.record
    return {"operation": x.operation, "mandate": row.mandate, "supplier": row.supplier, "category": row.category,
            "order": row.order, "at": iso(x.at), "money": row.money.model_dump(),
            "value": None if x.value is None else str(x.value)}


def _charged_twice(charges: Iterable[CutLine]) -> list[dict[str, Any]]:
    of: dict[tuple[str, str, int, int], list[CutLine]] = defaultdict(list)
    for x in charges:
        if x.record.order:
            units, decimals = x.record.money.units, x.record.money.decimals
            while decimals and units % 10 == 0:  # 5.00 and 5.000000 are one amount
                units, decimals = units // 10, decimals - 1
            of[x.record.order, x.record.money.asset, units, decimals].append(x)
    return [{"order": key[0], "state": "review", "charges": [_charge(x) for x in group],
             "text": "One order carries the same amount more than once. These may be installments or one charge "
                     "recorded twice. The records do not say which."}
            for key, group in sorted(of.items()) if len(group) > 1]


def _ending(cut: Cut, keys: Iterable[str], now: datetime) -> list[dict[str, Any]]:
    rows = []
    for key in keys:
        m, span = cut.mandates[key], mandate_span(cut.mandates[key])
        expires = parse_time(m.credential_expires_at, "credential_expires_at") if m.credential_expires_at else None
        for what, at in (("mandate", span.end), ("credential", expires)):
            if at is None or at > now + ENDING_SOON:
                continue
            ended = at <= now
            how = "was revoked" if what == "mandate" and span.ended_by == "revoked" else "ended"
            text = f"The {what} {how}." if ended else f"The {what} ends within 14 days."
            rows.append({"mandate": key, "what": what, "at": iso(at), "state": "ended" if ended else "ending",
                         "text": text})
    return sorted(rows, key=lambda r: (r["at"], r["mandate"], r["what"]))


def _after_end(cut: Cut, x: CutLine, spans: Mapping[str, Span]) -> Optional[dict[str, Any]]:
    """A charge dated after its authority ended, and whether the order behind it was placed in time."""
    bad = out_of_force(spans, x.record.mandate, x.at)
    if bad is None or bad[1] == "not_started":
        return None
    order = cut.engagements.get(x.record.order or "")
    before = order is not None and out_of_force(
        spans, x.record.mandate, parse_time(order.ordered_at, "ordered_at")) is None
    return {**_charge(x), "ended": bad[0].id, "ended_at": iso(bad[0].end) if bad[0].end else None,
            "placed_after_end": not before,
            "text": "The order was placed while the permission was in force. A late payment is not a new action."
            if before else "This was spent after the permission ended." if order is None
            else "The order was placed when the permission was not in force."}


__all__ = ["HEADLINES", "STATES", "buyer", "operator", "scope_keys", "seller"]
