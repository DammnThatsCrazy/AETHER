"""Orders and the subcontracts under them (EC-04).

An order says who bought, who sold, who gave the task out and who did it. A
subcontract points at the order it helps to fill, so the orders form trees.
Aether reads the trees and reports what does not fit. It never approves,
stops or repeats an order.

* An order is judged by the authority in force when it was placed. A payment
  that settles after a permission ended is not a new action.
* A loop of parents is reported once and cut, so every order appears exactly once.
* A payment counts for an order only when it names the order and pays its supplier.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Iterable, Iterator, Mapping, Optional

from ..contracts import iso, parse_time
from .contracts import SUPPORTED, Engagement, Mandate
from .engine import Cut, CutLine, Tally, shares, tally, value_in

UNPLACED = "A refund was given on a payment for several orders, and no record says which order it was for."
_BY_ORDER_TIME = "This is judged by when the order was placed, not by when it was paid."
Asset = tuple[str, int]  # asset and decimals


def asset_rows(amounts: Mapping[Asset, int]) -> list[dict[str, Any]]:
    return [{"asset": a, "decimals": d, "amount": str(v)} for (a, d), v in sorted(amounts.items()) if v]


def native(line: CutLine) -> Asset:
    return line.record.money.asset, line.record.money.decimals


def probe(cut: Cut, lines: Iterable[CutLine], keys: Iterable[str], period: int) -> Tally:
    """What the engine makes of these lines alone. Its coverage gaps say nothing about the scope."""
    lines = tuple(lines)
    touched = {x for line in lines for x in (line.record.mandate, line.record.supplier) if x}
    return tally(replace(cut, lines=lines, coverage=(), quarantined=(), inputs_digest=""), touched & set(keys), period)


def sale_of(line: CutLine, known: Mapping[str, CutLine]) -> Optional[CutLine]:
    """The sale itself, or the sale that a refund gives back."""
    found = known.get(line.record.original or "") if line.record.line_kind == "refund" else line
    return found if found and found.record.line_kind == "sale" else None


def with_original(line: CutLine, known: Mapping[str, CutLine]) -> list[CutLine]:
    """The line, after the sale it refunds if it is a refund."""
    sale = sale_of(line, known)
    return [sale, line] if sale and sale is not line else [line]


# ------------------------------------------------------------------ authority

@dataclass(frozen=True)
class Span:
    """When one mandate or grant was in force, and which one it was made under."""

    kind: str  # mandate | grant
    id: str
    start: datetime
    end: Optional[datetime]
    ended_by: str  # ended | revoked
    parent: Optional[str]

    def state_at(self, at: datetime) -> str:
        return "not_started" if at < self.start else self.ended_by if self.end and at >= self.end else "active"


def _span(kind: str, key: str, start: str, end: Optional[str], revoked: Optional[str], parent: Optional[str]) -> Span:
    ends = [(parse_time(t, "end"), word) for t, word in ((revoked, "revoked"), (end, "ended")) if t]
    first = min(ends, key=lambda x: x[0]) if ends else (None, "ended")
    return Span(kind, key, parse_time(start, "start"), first[0], first[1], parent)


def mandate_span(m: Mandate) -> Span:
    return _span("mandate", m.record_id, m.valid_from, m.valid_to, m.revoked_at, m.parent_mandate)


def _grant_span(g: Mapping[str, Any]) -> Span:
    return _span("grant", g["grant_id"], g["issued_at"], g.get("expires_at"), g.get("revoked_at"),
                 g.get("parent_grant_id"))


def lineage(spans: Mapping[str, Span], key: str) -> tuple[list[Span], str]:
    """A mandate or grant and everything above it, and why the walk stopped: ``root``, ``missing`` or ``loop``."""
    chain: list[Span] = []
    seen: set[str] = set()
    at: Optional[str] = key
    while at is not None:
        if at in seen:
            return chain, "loop"
        if at not in spans:
            return chain, "missing"
        seen.add(at)
        chain.append(spans[at])
        at = spans[at].parent
    return chain, "root"


def out_of_force(spans: Mapping[str, Span], key: str, at: datetime) -> Optional[tuple[Span, str]]:
    """The nearest mandate or grant in the chain that was not in force at ``at``, and its state."""
    return next(((s, s.state_at(at)) for s in lineage(spans, key)[0] if s.state_at(at) != "active"), None)


STATE_WORDS = {"not_started": "before {} started", "ended": "after {} ended", "revoked": "after {} was revoked"}


# ------------------------------------------------------------------ money on an order

@dataclass
class OrderMoney:
    """What the records say was asked for and paid on one order."""

    value: Counter[str] = field(default_factory=Counter)  # in the cut's unit
    assets: dict[str, Counter[Asset]] = field(default_factory=lambda: defaultdict(Counter))  # in each line's own asset
    unvalued: dict[str, Counter[Asset]] = field(default_factory=lambda: defaultdict(Counter))
    operations: list[str] = field(default_factory=list)

    def add(self, what: str, line: CutLine, sign: int = 1) -> None:
        units = sign * line.record.money.units
        self.assets[what][native(line)] += units
        if line.value is None:
            self.unvalued[what][native(line)] += units
        else:
            self.value[what] += sign * line.value

    @property
    def was_paid(self) -> bool:
        return any(v > 0 for v in self.assets["paid"].values())

    @property
    def held(self) -> Counter[Asset]:
        """What is surely still paid: proven payments less every proven refund that may belong here.

        A refund that is only claimed has not given anything back.
        """
        left = Counter(self.assets["paid"])
        left.subtract(self.assets["refunded"])
        left.update(self.assets["claimed_refunded"])
        left.subtract(self.assets["unplaced"])
        return +left

    @property
    def unplaced(self) -> bool:
        """A refund may belong to this order, and no record says how much of it does."""
        return any(v > 0 for a in ("unplaced", "claimed_unplaced") for v in self.assets[a].values())

    @property
    def net(self) -> Optional[int]:
        return None if self.unplaced else self.value["paid"] - self.value["refunded"]

    def show(self) -> dict[str, Any]:
        v = self.value
        return {
            "quoted": str(v["quoted"]), "billed": str(v["billed"]), "paid": str(v["paid"]),
            "refunded": str(v["refunded"]), "net": None if self.net is None else str(self.net),
            "claimed": {"paid": str(v["claimed_paid"]), "refunded": str(v["claimed_refunded"])},
            "unvalued": [{"what": what, **r} for what, a in sorted(self.unvalued.items()) for r in asset_rows(a)],
            "operations": self.operations,
        }


def payee(line: CutLine) -> Optional[str]:
    return line.record.supplier if line.record.line_kind == "hire" else line.record.mandate


def order_money(cut: Cut, until: Optional[datetime] = None) -> dict[str, OrderMoney]:
    """Money per order. ``quoted`` and ``billed`` hold only what has not moved on to the next stage.

    As in the engine, a claimed refund is taken off the net and a claimed payment is not added to it.
    """
    out: dict[str, OrderMoney] = defaultdict(OrderMoney)
    for line, sale, placed in by_order(cut, until):
        _pay(out, cut, line, sale, placed)
    return out


def by_order(cut: Cut, until: Optional[datetime] = None) -> Iterator[tuple[CutLine, CutLine, bool]]:
    """Each sale, refund and hire as one part per order, with the sale behind it.

    The last value is False when a refund may belong to several orders and no
    record says which. Its part is then the most that can belong to this order.
    """
    known = cut.by_operation()
    split: dict[str, list[CutLine]] = defaultdict(list)
    for line in cut.lines:
        sale = line if line.record.line_kind == "hire" else sale_of(line, known)
        if sale is None or (until and line.moved_at > until):
            continue
        if not sale.record.allocations:
            yield line, sale, True
        elif sale is line:
            for part in shares(line, cut.unit, cut.decimals):
                yield part, part, True
        elif line.record.stage == "collected":
            split[sale.operation].append(line)
    for operation, refunds in split.items():
        yield from _split_refunds(cut, known[operation], refunds)


def _split_refunds(cut: Cut, sale: CutLine, refunds: list[CutLine]) -> Iterator[tuple[CutLine, CutLine, bool]]:
    """Refunds of a payment that covered several orders.

    A refund that names its orders goes there. The rest is certain only when one
    order is left, or when together it gives back everything that is left.
    """
    parts = {p.record.order: p for p in shares(sale, cut.unit, cut.decimals)}
    left = {order: p.record.money.units for order, p in parts.items()}
    rest: list[CutLine] = []
    for line in refunds:
        for share in shares(line, cut.unit, cut.decimals):
            order = share.record.order
            if order is None or order not in parts:
                rest.append(share)
                continue
            left[order] -= share.record.money.units
            yield share, parts[order], True
    left = {order: units for order, units in left.items() if units > 0}
    whole = sum(x.record.money.units for x in rest) == sum(left.values()) and len({x.proven for x in rest}) == 1
    sure = whole or len(left) == 1
    for line in rest:
        due = line.record.money.units
        for order in list(left):
            units = min(due, left[order])
            if not units:
                continue
            yield _part(cut, line, order, units), parts[order], sure
            if sure:
                due -= units
                left[order] -= units


def _part(cut: Cut, line: CutLine, order: Optional[str], units: int) -> CutLine:
    row = line.record
    if units == row.money.units:
        return replace(line, record=row.model_copy(update={"order": order}))
    part = row.model_copy(update={"order": order, "reporting": None,
                                  "money": row.money.model_copy(update={"amount": str(units)})})
    return replace(line, record=part, value=value_in(part, cut.unit, cut.decimals))


def _pay(out: dict[str, OrderMoney], cut: Cut, line: CutLine, sale: CutLine, placed: bool) -> None:
    order, row = cut.engagements.get(sale.record.order or ""), line.record
    if order is None or order.supplier != payee(sale):
        return
    money = out[order.record_id]
    money.operations.append(line.operation)
    if row.line_kind == "refund":
        if row.stage != "collected":
            return
        if not sale.proven:
            if placed:
                money.add("claimed_paid", line, -1)
            return
        if not placed:
            money.add("unplaced" if line.proven else "claimed_unplaced", line)
            return
        money.add("refunded", line)
        if not line.proven:
            money.add("claimed_refunded", line)
    elif row.stage == "promised":
        money.add("quoted", line)
    elif row.stage == "billed":
        money.add("billed", line)
    elif row.stage in ("collected", "settled"):
        money.add("paid" if line.proven else "claimed_paid", line)


def delivery(e: Engagement, now: Optional[datetime] = None) -> str:
    """``yes``, ``no``, or ``claimed`` / ``failed`` when the delivery is stated and not supported."""
    if not e.delivered_at or (now and parse_time(e.delivered_at, "delivered_at") > now):
        return "no"
    return "yes" if e.verification in SUPPORTED else e.verification


# ------------------------------------------------------------------ findings

def _loops(parent_of: Mapping[str, Optional[str]]) -> list[list[str]]:
    seen: set[str] = set()
    out = []
    for start in sorted(parent_of):
        path: dict[str, int] = {}
        at: Optional[str] = start
        while at is not None and at in parent_of and at not in seen and at not in path:
            path[at] = len(path)
            at = parent_of[at]
        if at is not None and at in path:
            out.append(sorted(list(path)[path[at]:]))
        seen.update(path)
    return sorted(out)


def order_findings(cut: Cut, *, now: Any, grants: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """What does not fit, as of ``now``. Each finding is a reason to look, never proof of wrongdoing.

    ``grants`` are observed grants as plain dicts. Without them only mandates are checked.
    """
    return _findings(cut, parse_time(now, "now"), grants)


def _findings(cut: Cut, now: Optional[datetime], grants: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def add(code: str, kind: str, subject: str, text: str, refs: Iterable[str] = (), **more: Any) -> None:
        found.append({"code": code, "kind": kind, "subject": subject, "text": text, "refs": list(refs), **more})

    mandates = {k: mandate_span(m) for k, m in cut.mandates.items()}
    granted = {g["grant_id"]: _grant_span(g) for g in grants}
    parents = {"order": {k: e.parent_order for k, e in cut.engagements.items()},
               "mandate": {k: s.parent for k, s in mandates.items()},
               "grant": {k: s.parent for k, s in granted.items()}}
    for kind, parent_of in parents.items():
        for loop in _loops(parent_of):
            for key in loop:
                add("parent_loop", kind, key, f"This {kind} is its own parent through a loop, so no top one is known.",
                    [k for k in loop if k != key])
        for key, parent in parent_of.items():
            if parent is not None and parent not in parent_of:
                add("missing_parent", kind, key, f"The parent {kind} it names is not in these records.", [parent])
    for spans in (mandates, granted):
        for s in spans.values():
            up = spans.get(s.parent or "")
            if up and (s.start < up.start or (up.end and (s.end is None or s.end > up.end))):
                add("child_outlives_parent", s.kind, s.id,
                    f"This {s.kind} is in force at a time when the {s.kind} above it is not.", [up.id])

    money = order_money(cut, now)
    for key, e in cut.engagements.items():
        ordered = parse_time(e.ordered_at, "ordered_at")
        if now and ordered > now:
            continue
        for text, ref in _authority_problems(cut, e, ordered, mandates, granted):
            add("ordered_outside_authority", "order", key, text, [ref])
        if e.due_at and e.delivered_at and delivery(e, now) != "no" and (
                parse_time(e.delivered_at, "delivered_at") > parse_time(e.due_at, "due_at")):
            add("delivered_after_due", "order", key, "The work was delivered after its due date.")
        if key in money and money[key].unplaced:
            add("refund_not_placed", "order", key, UNPLACED, money[key].operations)
        held = money[key].held if key in money else None
        if not held:
            continue
        accepted = e.acceptance == "accepted" and not (
            now and e.accepted_at and parse_time(e.accepted_at, "accepted_at") > now)
        if e.acceptance == "returned":
            text = "The work was returned and the payment has not been given back in full."
            if money[key].assets["claimed_refunded"]:
                text += " A refund is claimed, and no provider has reported it."
            add("returned_but_paid", "order", key, text, money[key].operations, amounts=asset_rows(held))
        elif not accepted or e.verification not in SUPPORTED:
            text = ("The order is paid, and its acceptance is not backed by a provider." if accepted
                    else "The order is paid and the buyer disputes the work." if e.acceptance == "disputed"
                    else "The order is paid and no acceptance is recorded.")
            add("paid_unaccepted", "order", key, text, money[key].operations, amounts=asset_rows(held))
    return sorted(found, key=lambda f: (f["kind"], f["subject"], f["code"], f["refs"]))


def _authority_problems(cut: Cut, e: Engagement, ordered: datetime, mandates: Mapping[str, Span],
                        granted: Mapping[str, Span]) -> list[tuple[str, str]]:
    named: dict[tuple[str, str], str] = {}  # what was out of force → sentence
    sides = [(side, key) for side, key in (("buyer", e.buyer), ("supplier", e.supplier)) if key in mandates]
    checks = [(mandates, key, f"the {side}'s mandate") for side, key in sides]
    checks += [(granted, key, whose) for key, whose in
               [(e.grant_id, "the order's grant"),
                *((cut.mandates[k].grant_id, f"the {side}'s grant") for side, k in sides)] if key]
    for spans, key, whose in checks:
        bad = out_of_force(spans, key, ordered)
        if bad is None:
            continue
        span, state = bad
        what = whose if span.id == key else f"a {span.kind} above {whose}"
        named.setdefault((span.kind, span.id), f"The order was placed {STATE_WORDS[state].format(what)}. "
                                               f"{_BY_ORDER_TIME}")
    return [(text, key) for (_, key), text in named.items()]


# ------------------------------------------------------------------ trees

def order_tree(cut: Cut) -> dict[str, Any]:
    """Every order once, each parent before its subcontracts.

    ``orders`` is a flat list with a ``depth`` and the ids of the ``children``,
    so a tree of any depth can be read and sent. ``issues`` holds the codes
    :func:`order_findings` gives without grants.
    """
    loops = _loops({k: e.parent_order for k, e in cut.engagements.items()})
    looped = {key for loop in loops for key in loop}
    children: dict[str, list[str]] = defaultdict(list)
    roots = []
    for key, e in sorted(cut.engagements.items(), key=lambda x: (parse_time(x[1].ordered_at, "ordered_at"), x[0])):
        if key in looped or e.parent_order not in cut.engagements:
            roots.append(key)
        else:
            children[str(e.parent_order)].append(key)
    issues: dict[str, set[str]] = defaultdict(set)
    for f in _findings(cut, None, ()):
        if f["kind"] == "order":
            issues[f["subject"]].add(f["code"])
    money = order_money(cut)
    shown = []
    todo = [(key, 0) for key in reversed(roots)]
    while todo:
        key, depth = todo.pop()
        e = cut.engagements[key]
        shown.append({
            "order_id": key, "buyer": e.buyer, "supplier": e.supplier, "parent_order": e.parent_order,
            "task_ref": e.task_ref, "attempt_id": e.attempt_id, "grant_id": e.grant_id,
            "commissioned_by": e.commissioned_by, "executed_by": e.executed_by, "ordered_at": e.ordered_at,
            "due_at": e.due_at, "delivered_at": e.delivered_at, "accepted_at": e.accepted_at,
            "acceptance": e.acceptance, "verification": e.verification,
            **money.get(key, OrderMoney()).show(),
            "depth": depth, "children": children[key], "issues": sorted(issues[key]),
        })
        todo += [(child, depth + 1) for child in reversed(children[key])]
    return {"unit": cut.unit, "decimals": cut.decimals, "start": iso(cut.bounds[0]), "end": iso(cut.end),
            "roots": roots, "loops": loops, "orders": shown}


__all__ = ["STATE_WORDS", "UNPLACED", "OrderMoney", "Span", "asset_rows", "by_order", "delivery", "lineage",
           "mandate_span", "native",
           "order_findings", "order_money", "order_tree", "out_of_force", "payee", "probe", "sale_of", "with_original"]
