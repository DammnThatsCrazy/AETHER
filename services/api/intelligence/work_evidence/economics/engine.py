"""Work out what a tenant's economic records support (EC-05, EC-08, EC-09).

``build_cut`` turns stored records into one consistent cut: every operation
counted once, every bad line set aside with a reason, every payer relationship
resolved or marked unknown. ``project`` then reads the cut by mandate, actor,
organization and authorized group.

The rules that matter:

* Only money collected from a payer independent of the whole tenant counts as
  earned. Seed money, debt, sponsor money, transfers, prepaid credit and claims
  never do.
* An internal hire cancels when both sides are inside the scope being read.
* A missing bill, an unproven receipt, an unknown payer or an amount in another
  currency makes the result ``unknown``. Partial sums are still shown.
* Nothing here says that a team is solvent, or will be next month.

Amounts are ints inside this module and atomic integer strings in anything it returns.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from fractions import Fraction
from functools import cached_property
from graphlib import CycleError, TopologicalSorter
from typing import Any, Collection, Iterable, Mapping, Optional

from ..contracts import iso, parse_time, sha256_digest
from .contracts import (
    SUPPORTED, AccountLink, Balance, Commitment, Coverage, Decision, Engagement, Line, Mandate, Money, Move,
    ReportingGroup, Rights, RouteLeg, record_digest,
)

ENGINE_VERSION = "agent-economics-1"
_RANK = {"promised": 0, "estimated": 0, "billed": 1, "incurred": 1, "collected": 2, "settled": 2, "denied": 3}

GAPS: dict[str, str] = {
    "missing_costs": "Nobody has confirmed that this period's bills are complete.",
    "missing_receipts": "Nobody has confirmed that this period's receipts are complete.",
    "unknown_payer": "A payer may be related to the team.",
    "unproven_receipts": "A sale is only claimed. No provider has reported it.",
    "unproven_costs": "A cost or refund is only claimed, so the true figure may differ.",
    "unsupported_valuation": "An amount is in another asset and has no sourced rate, or its rates disagree.",
    "quarantined_lines": "A line was set aside because the records disagree or do not add up.",
    "no_cost_basis": "No costs are recorded, so there is nothing to cover.",
}


@dataclass(frozen=True)
class CutLine:
    """One operation, resolved: its winning report, its period and its value in the cut's unit."""

    record: Line
    period: int
    at: datetime
    value: Optional[int]  # None when the amount has no value in the cut's unit
    reports: tuple[str, ...]  # every record that reported this operation, corroborating ones included
    paid_in: Optional[int] = None  # the period of the report shown, when it is not ``period``

    @property
    def operation(self) -> str:
        return self.record.operation

    @property
    def proven(self) -> bool:
        return self.record.verification in SUPPORTED

    @property
    def moved_at(self) -> datetime:
        """When the stage shown was reached: for a paid bill, the payment and not the bill."""
        return parse_time(self.record.at, "at")

    def period_for(self, keys: Collection[str]) -> int:
        """A bill is the buyer's expense when it is owed, and the supplier's income when it is paid."""
        earning = self.record.line_kind == "hire" and self.record.mandate not in keys
        return self.paid_in if earning and self.paid_in is not None else self.period


@dataclass(frozen=True)
class Cut:
    tenant: str
    unit: str
    decimals: int
    bounds: tuple[datetime, ...]  # period starts, then the final end
    mandates: Mapping[str, Mandate]
    lines: tuple[CutLine, ...]
    relations: Mapping[str, str]  # payer → independent | related | unknown
    quarantined: tuple[dict[str, Any], ...] = ()
    engagements: Mapping[str, Engagement] = field(default_factory=dict)
    account_links: tuple[AccountLink, ...] = ()
    coverage: tuple[Coverage, ...] = ()
    balances: tuple[Balance, ...] = ()
    commitments: tuple[Commitment, ...] = ()
    route_legs: tuple[RouteLeg, ...] = ()
    groups: Mapping[str, ReportingGroup] = field(default_factory=dict)
    rights: tuple[Rights, ...] = ()
    decisions: tuple[Decision, ...] = ()
    moves: tuple[Move, ...] = ()
    inputs_digest: str = ""

    @property
    def periods(self) -> range:
        return range(len(self.bounds) - 1)

    @property
    def end(self) -> datetime:
        return self.bounds[-1]

    @cached_property
    def _operations(self) -> dict[str, CutLine]:
        return {line.operation: line for line in self.lines}

    def by_operation(self) -> Mapping[str, CutLine]:
        """Read only: one index serves every read of this cut."""
        return self._operations

    def with_lines(self, lines: Iterable[CutLine]) -> "Cut":
        """The same cut over other lines. For scenarios only: the inputs digest no longer applies."""
        return replace(self, lines=tuple(lines), inputs_digest="")


def value_in(line: Line, unit: str, decimals: int) -> Optional[int]:
    """The line's exact value in ``unit``, or None. Never rounds and never looks up a rate."""
    for money in (line.money, line.reporting):
        if money is None or money.asset != unit:
            continue
        if money.decimals <= decimals:
            return int(money.units * 10 ** (decimals - money.decimals))
        whole, rest = divmod(money.units, 10 ** (money.decimals - decimals))
        if rest == 0:
            return int(whole)
    return None


def _material(line: Line) -> tuple[Any, ...]:
    """What two reports of one stage must agree on to be the same fact."""
    return (line.line_kind, line.mandate, line.money.amount, line.money.asset, line.money.decimals, line.supplier,
            line.payer, line.original, line.category, line.order,
            tuple(sorted((a.order, a.amount) for a in line.allocations or ())))


def _same_scale(lines: Iterable[Line]) -> list[Line]:
    """Reports of one payment and its refunds with the same decimals, so "100.00" and "100.000" are one amount."""
    lines, scale = list(lines), Counter[tuple[str, str]]()
    for x in lines:
        key = (x.original or x.operation, x.money.asset)
        scale[key] = max(scale[key], x.money.decimals)
    return [_scaled(x, scale[(x.original or x.operation, x.money.asset)] - x.money.decimals) for x in lines]


def _scaled(line: Line, places: int) -> Line:
    if not places:
        return line
    by = 10 ** places
    parts = [a.model_copy(update={"amount": str(int(a.amount) * by)}) for a in line.allocations or ()]
    money = {"amount": str(line.money.units * by), "decimals": line.money.decimals + places}
    return line.model_copy(update={"money": line.money.model_copy(update=money), "allocations": parts or None})


def orders_of(row: Line) -> list[str]:
    """Every order a line names, whether it names one or is split across several."""
    return [a.order for a in row.allocations] if row.allocations else [row.order] if row.order else []


def shares(line: CutLine, unit: str, decimals: int) -> list[CutLine]:
    """One line per order it pays for, plus what is left without an order. A line that is not split stays whole.

    Each share is valued only when the payment is in the cut's own unit: a rate
    given for the whole payment is not split.
    """
    row = line.record
    if not row.allocations:
        return [line]
    parts = [(a.order, int(a.amount)) for a in row.allocations if int(a.amount)]
    left = row.money.units - sum(units for _, units in parts)
    out = []
    for order, units in [*parts, *([(None, left)] if left else [])]:
        part = row.model_copy(update={"order": order, "allocations": None, "reporting": None,
                                      "money": row.money.model_copy(update={"amount": str(units)})})
        out.append(replace(line, record=part, value=value_in(part, unit, decimals)))
    return out


def _dropped(legs: Iterable[RouteLeg], lines: Iterable[Line]) -> set[str]:
    """Operations whose payment the network took back and nobody has seen again.

    A route can take away a payment's finality. It can never add a payment.
    """
    payouts = [x for x in legs if x.leg == "destination_payout" and x.verification in SUPPORTED
               and x.state in ("final", "reorged")]
    replaced = {x.replaces for x in payouts if x.replaces != x.record_id}
    of: dict[str, list[RouteLeg]] = defaultdict(list)
    for leg in payouts:
        if leg.record_id not in replaced:
            of[leg.operation].append(leg)
    return {x.operation for x in lines if x.operation in of and _taken_back(of[x.operation], x.money)}


def _taken_back(payouts: list[RouteLeg], owed: Money) -> bool:
    """Whether a reorg took back part of a payment that neither the same transaction nor another made good."""
    known: dict[str, set[str]] = defaultdict(set)
    for leg in payouts:
        if leg.tx_ref:
            known[leg.network].add(leg.tx_ref)
    by_tx: dict[tuple[str, str], list[RouteLeg]] = defaultdict(list)
    for leg in payouts:
        about = [leg.tx_ref] if leg.tx_ref else sorted(known[leg.network]) or [""]
        if len(about) == 1 or leg.state == "reorged":
            for tx in about:
                by_tx[leg.network, tx].append(leg)
    lost, standing = False, []
    for reports in by_tx.values():
        last = max((parse_time(x.at, "at") for x in reports if x.state == "reorged"), default=None)
        after = _by_place(x for x in reports if last is None or parse_time(x.at, "at") > last)
        before = _by_place(x for x in reports if last is not None and parse_time(x.at, "at") <= last)
        was, now = _worth(before, owed.asset), _worth(after, owed.asset)
        lost |= len(after) < len(before) if was is None or now is None else now < was
        standing += after
    total = _worth(standing, owed.asset)
    return lost and (total is None or total < owed.exact)


def _by_place(legs: Iterable[RouteLeg]) -> list[RouteLeg]:
    """One leg per movement. A report without a position adds none when others name theirs."""
    at = {x.position or "": x for x in sorted(legs, key=lambda x: x.state != "reorged")}
    return [x for place, x in at.items() if place or len(at) == 1]


def _worth(legs: list[RouteLeg], asset: str) -> Optional[Fraction]:
    if any(x.money is None or x.money.asset != asset for x in legs):
        return None
    return sum((x.money.exact for x in legs if x.money), Fraction(0))


def _reused(by_operation: Mapping[str, list[Line]]) -> set[str]:
    """Operations whose evidence is also given for another one.

    Nothing says which of them it proves, so all are set aside. A mere claim
    cannot take the evidence away from an operation that a source supports.
    """
    users: dict[tuple[str, str], dict[str, bool]] = defaultdict(dict)
    for operation, reports in by_operation.items():
        for x in reports:
            held = users[x.source_system, x.source_ref]
            held[operation] = held.get(operation, False) or x.verification in SUPPORTED
    out: set[str] = set()
    for held in users.values():
        if len(held) > 1:
            backed = {operation for operation, supported in held.items() if supported}
            out |= set(held) if len(backed) != 1 else set(held) - backed
    return out


def _as_good(best: Line, reports: Iterable[Line]) -> list[Line]:
    """The reports that may add to the line shown. A mere claim adds nothing to a supported one."""
    return [x for x in reports if x.verification in SUPPORTED or best.verification not in SUPPORTED]


def _agreed(best: Line, reports: Iterable[Line], unit: str) -> Optional[Line]:
    """The line with who funded it and at what rate, as its reports say, whichever report is shown.

    A report that leaves a field out says nothing about it. Two that name different
    funders disagree on the fact, so there is no line. Two rates leave it without a value.
    """
    peers = [x for x in _as_good(best, reports) if x.stage == best.stage]
    said: dict[str, Any] = {}
    for name in ("paid_by", "credit_pool"):
        names = {getattr(x, name) for x in peers} - {None}
        if len(names) > 1:
            return None
        said[name] = next(iter(names), None)
    rates = {x.reporting.exact: x.reporting for x in peers if x.reporting and x.reporting.asset == unit}
    if rates:
        said["reporting"] = next(iter(rates.values())) if len(rates) == 1 else None
    return best.model_copy(update=said)


def insiders(cut: Cut, keys: Iterable[str]) -> frozenset[str]:
    """Every name a payer inside this scope can have: a permission, its actor or its organization."""
    held = [cut.mandates[k] for k in keys if k in cut.mandates]
    return frozenset(keys) | {m.actor_ref for m in held} | {m.organization for m in held}


def build_cut(records: Iterable[Any], *, tenant: str, start: Any, periods: int = 3, days: int = 30,
              unit: str = "USD", decimals: int = 2) -> Cut:
    """Build one cut from records already limited to one tenant and one point of knowledge."""
    if not 1 <= periods <= 24 or not 1 <= days <= 366:
        raise ValueError("a cut covers 1 to 24 periods of 1 to 366 days")
    origin = parse_time(start, "start")
    bounds = tuple(origin + timedelta(days=days * i) for i in range(periods + 1))
    rows = sorted(records, key=lambda r: (r.kind, r.record_id))
    of: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        of[row.kind].append(row)
    mandates = {m.record_id: m for m in of["mandate"]}
    quarantined: list[dict[str, Any]] = []

    def set_aside(line: Line, reason: str) -> None:
        at = parse_time(line.at, "at")
        quarantined.append({"operation": line.operation, "record_id": line.record_id, "mandate": line.mandate,
                            "supplier": line.supplier, "reason": reason, "period": _period(at, bounds)})

    dropped = _dropped(of["route_leg"], of["line"])
    by_operation: dict[str, list[Line]] = defaultdict(list)
    for line in _same_scale(of["line"]):
        if line.mandate not in mandates:
            set_aside(line, "unknown_mandate")
        elif line.verification == "failed":
            set_aside(line, "failed_verification")
        elif line.operation in dropped:
            set_aside(line, "payment_dropped")
        else:
            by_operation[line.operation].append(line)

    reused = _reused(by_operation)
    winners: list[CutLine] = []
    counted: list[Line] = []  # every report behind a winner: a dispute must not hang on which one is shown
    for operation, reports in sorted(by_operation.items()):
        stages: dict[str, set[tuple[Any, ...]]] = defaultdict(set)
        for line in reports:
            stages[line.stage].add(_material(line))
        # Stages of one operation may differ in amount (an estimate, then the bill), never in who or what.
        parties = {(m[0], m[1], m[5], m[6], m[7], m[9]) for ms in stages.values() for m in ms}
        if any(len(ms) > 1 for ms in stages.values()) or len(parties) > 1:
            for line in reports:
                set_aside(line, "conflicting_operation")
            continue
        if operation in reused:
            for line in reports:
                set_aside(line, "reused_evidence")
            continue
        best = max(reports, key=lambda x: (_RANK[x.stage], x.verification == "verified",
                                           x.verification == "provider_reported",
                                           -parse_time(x.at, "at").timestamp(), x.record_id))
        settled = _agreed(best, reports, unit)
        if settled is None:
            for line in reports:
                set_aside(line, "conflicting_operation")
            continue
        best = settled
        # An expense belongs to the period it was incurred in, whenever it was paid.
        first = min((x for x in _as_good(best, reports) if x.stage in ("incurred", "billed", best.stage)),
                    key=lambda x: (_RANK[x.stage], parse_time(x.at, "at")))
        at = parse_time((first if best.line_kind in ("cost", "hire") else best).at, "at")
        counted += reports
        winners.append(CutLine(best, _period(at, bounds), at, value_in(best, unit, decimals),
                               tuple(sorted(x.record_id for x in reports)),
                               _period(parse_time(best.at, "at"), bounds)))

    lines = _check_refunds(winners, set_aside)
    relations = _relations(counted, mandates, {a.account_ref for a in of["account_link"] if a.actor_ref or a.mandate})
    return Cut(
        tenant=tenant, unit=unit, decimals=decimals, bounds=bounds, mandates=mandates,
        lines=tuple(sorted(lines, key=lambda x: (x.at, x.record.line_kind == "refund", x.operation))),
        relations=relations, quarantined=tuple(quarantined),
        engagements={e.record_id: e for e in of["engagement"]}, account_links=tuple(of["account_link"]),
        coverage=tuple(of["coverage"]), balances=tuple(of["balance"]), commitments=tuple(of["commitment"]),
        route_legs=tuple(of["route_leg"]), groups={g.record_id: g for g in of["group"]}, rights=tuple(of["rights"]),
        decisions=tuple(of["decision"]), moves=tuple(of["move"]),
        inputs_digest=sha256_digest([record_digest(r) for r in rows]),
    )


def _period(at: datetime, bounds: tuple[datetime, ...]) -> int:
    """The period index, or -1 before the cut and ``len(periods)`` after it."""
    if at < bounds[0]:
        return -1
    return next((i for i in range(len(bounds) - 1) if at < bounds[i + 1]), len(bounds) - 1)


def _check_refunds(lines: list[CutLine], set_aside: Any) -> list[CutLine]:
    known = {x.operation: x for x in lines}
    refunded: Counter[str] = Counter()
    kept: list[CutLine] = []
    for line in sorted(lines, key=lambda x: (x.record.line_kind == "refund", x.at, x.operation)):
        row = line.record
        if row.line_kind != "refund" or row.stage != "collected":
            kept.append(line)
            continue
        sale = known.get(row.original or "")
        if sale is None or sale.record.line_kind != "sale" or sale.record.mandate != row.mandate or line.at < sale.at:
            set_aside(row, "missing_original")
            continue
        same = row.money.asset == sale.record.money.asset
        if not same or refunded[sale.operation] + row.money.units > sale.record.money.units:
            set_aside(row, "excess_refund" if same else "refund_in_another_asset")
            continue
        refunded[sale.operation] += row.money.units
        kept.append(line)
    return kept


def _relations(reports: Iterable[Line], mandates: Mapping[str, Mandate], own: Iterable[str]) -> dict[str, str]:
    """One relationship per payer. An insider is related whatever a line says; a disagreement is unknown.

    A payer named by one of the team's own recorded accounts is never independent. An account
    alone does not say who paid, so it reads unknown, not related.
    """
    insiders = set(mandates) | {m.actor_ref for m in mandates.values()} | {m.organization for m in mandates.values()}
    said: dict[str, set[str]] = defaultdict(set)
    for line in reports:
        if line.payer and line.relation:
            said[line.payer].add(line.relation)
    for payer in set(said) & set(own):
        said[payer].add("unknown")
    return {payer: "related" if payer in insiders else next(iter(values)) if len(values) == 1 else "unknown"
            for payer, values in said.items()}


# ------------------------------------------------------------------ scopes

def scopes(cut: Cut) -> dict[str, frozenset[str]]:
    """Every scope that may be read, by name.

    An actor who works for two organizations gets one combined view only when an
    supported group record covers both. Otherwise each organization is read alone.
    """
    out: dict[str, set[str]] = defaultdict(set)
    allowed: list[set[str]] = []
    for key, group in cut.groups.items():
        if group.verification not in SUPPORTED or parse_time(group.valid_from, "from") > cut.bounds[0] or (
                group.valid_to and parse_time(group.valid_to, "to") < cut.end):
            continue
        allowed.append(set(group.organizations))
        members = {k for k, m in cut.mandates.items() if m.organization in group.organizations}
        if members:
            out[f"group/{key}"] = members
    works_for: dict[str, set[str]] = defaultdict(set)
    for m in cut.mandates.values():
        works_for[m.actor_ref].add(m.organization)
    for key, m in cut.mandates.items():
        out[f"mandate/{key}"].add(key)
        out[f"org/{m.organization}"].add(key)
        orgs = works_for[m.actor_ref]
        joined = len(orgs) == 1 or any(orgs <= group_orgs for group_orgs in allowed)
        # No name can hold a space, so this can never read as the name of another actor.
        out[f"actor/{m.actor_ref}" if joined else f"actor/{m.actor_ref} @ {m.organization}"].add(key)
    return {name: frozenset(keys) for name, keys in sorted(out.items())}


# ------------------------------------------------------------------ tallies

@dataclass
class Tally:
    """One scope in one period, as ints in the cut's unit."""

    totals: Counter[str] = field(default_factory=Counter)
    costs: Counter[str] = field(default_factory=Counter)
    payers: Counter[str] = field(default_factory=Counter)  # net, independent only
    gaps: set[str] = field(default_factory=set)
    operations: list[str] = field(default_factory=list)

    @property
    def spend(self) -> int:
        return sum(self.costs.values()) + self.totals["outsourced"]

    @property
    def independent(self) -> int:
        return self.totals["independent"]

    @property
    def margin(self) -> int:
        return self.independent - self.spend

    @property
    def largest_payer(self) -> Optional[tuple[str, int]]:
        paying = [(value, payer) for payer, value in self.payers.items() if value > 0]
        if not paying:
            return None
        value, payer = max(paying, key=lambda x: (x[0], x[1]))
        return payer, value

    @property
    def coverage(self) -> str:
        return "unknown" if self.gaps else "covered" if self.margin >= 0 else "shortfall"


def covered_by(cut: Cut, mandate: str, period: int, what: str) -> bool:
    """Whether supported ``coverage`` records together span the part of the period the mandate was in force."""
    m = cut.mandates[mandate]
    lo = max(cut.bounds[period], parse_time(m.valid_from, "from"))
    ends = [parse_time(t, "to") for t in (m.valid_to, m.revoked_at) if t]
    hi = min([cut.bounds[period + 1], *ends])
    if lo >= hi:
        return True  # the mandate was not in force, so there is nothing to confirm
    # A later "not complete" must not be outvoted by an overlapping "complete", so even a claimed one counts.
    rows = [(parse_time(c.period_start, "start"), parse_time(c.period_end, "end"), bool(getattr(c, what)))
            for c in cut.coverage if c.mandate == mandate and c.verification != "failed"
            and (c.verification in SUPPORTED or not getattr(c, what))]
    if any(not ok and start < hi and end > lo for start, end, ok in rows):
        return False
    for start, end, ok in sorted(rows):
        if ok and start <= lo < end:
            lo = end
        if lo >= hi:
            return True
    return False


def tally(cut: Cut, keys: Iterable[str], period: int) -> Tally:
    keys, out = frozenset(keys), Tally()
    known, inside = cut.by_operation(), insiders(cut, keys)
    for key in keys:
        if not covered_by(cut, key, period, "bills_complete"):
            out.gaps.add("missing_costs")
        if not covered_by(cut, key, period, "receipts_complete"):
            out.gaps.add("missing_receipts")
    if any(q["period"] == period and (q["mandate"] in keys or q["supplier"] in keys) for q in cut.quarantined):
        out.gaps.add("quarantined_lines")
    for line in cut.lines:
        row = line.record
        buying, supplying = row.mandate in keys, row.supplier in keys
        if not (buying or supplying) or line.period_for(keys) != period:
            continue
        out.operations.append(line.operation)
        if row.stage == "denied":
            out.totals["denied"] += line.value or 0
            continue
        if line.value is None:
            out.gaps.add("unsupported_valuation")
            continue
        _add(out, cut, known, line, buying, supplying)
        if row.line_kind == "cost" and row.stage != "estimated" and row.paid_by not in {None, *inside}:
            out.totals["paid_by_others"] += line.value
    if not out.spend:
        out.gaps.add("no_cost_basis")
    return out


def _add(out: Tally, cut: Cut, known: Mapping[str, CutLine], line: CutLine, buying: bool, supplying: bool) -> None:
    row, value = line.record, line.value or 0
    if row.line_kind == "hire":
        if row.stage == "promised":
            out.totals["promised"] += value
        elif buying and supplying:
            out.totals["eliminated"] += value
        elif buying:  # a bill is owed whether or not it has been paid
            out.totals["outsourced"] += value
            if not line.proven:
                out.gaps.add("unproven_costs")
        elif row.stage == "settled" and line.proven:
            out.totals["contract_income"] += value
        else:
            out.totals["receivable"] += value
    elif row.line_kind == "cost":
        if row.stage == "estimated":
            out.totals["estimated"] += value
            return
        out.costs[str(row.category)] += value
        if not line.proven:
            out.gaps.add("unproven_costs")
    elif row.line_kind in ("sale", "refund"):
        _add_sale(out, cut, known, line, value)
    else:
        out.totals[row.line_kind] += value


def _add_sale(out: Tally, cut: Cut, known: Mapping[str, CutLine], line: CutLine, value: int) -> None:
    row = line.record
    if row.stage != "collected":
        out.totals["receivable" if row.stage == "billed" else "promised"] += value if row.line_kind == "sale" else 0
        return
    sale = known.get(row.original or "") if row.line_kind == "refund" else line
    if sale is None:
        return
    payer = sale.record.payer or ""
    relation = cut.relations.get(payer, "unknown")
    if not sale.proven:
        # The sale never counted, so neither does its refund.
        out.totals["unproven"] += value if row.line_kind == "sale" else -value
        out.gaps.add("unproven_receipts")
        return
    signed = value if row.line_kind == "sale" else -value
    if row.line_kind == "refund":
        out.totals["refunded"] += value
        if not line.proven:
            out.gaps.add("unproven_costs")
    out.totals[relation] += signed
    if relation == "independent":
        out.payers[payer] += signed
    elif relation == "unknown":
        out.gaps.add("unknown_payer")


# ------------------------------------------------------------------ views

_SHOWN = ("independent", "related", "unknown", "unproven", "contract_income", "refunded", "receivable", "promised",
          "denied", "seed", "debt", "subsidy", "transfer", "prepay", "outsourced", "eliminated", "estimated",
          "paid_by_others")


def show_tally(cut: Cut, t: Tally, period: int) -> dict[str, Any]:
    top = t.largest_payer
    return {
        "index": period, "start": iso(cut.bounds[period]), "end": iso(cut.bounds[period + 1]),
        **{name: str(t.totals[name]) for name in _SHOWN},
        "spend": str(t.spend), "costs": {k: str(v) for k, v in sorted(t.costs.items())},
        "service_margin": str(t.independent + t.totals["related"] + t.totals["contract_income"] - t.spend),
        "independent_margin": str(t.margin),
        "largest_payer": {"payer": top[0], "amount": str(top[1])} if top else None,
        "without_largest_payer": str(t.margin - (top[1] if top else 0)),
        "coverage": t.coverage, "gaps": sorted(t.gaps), "operations": t.operations,
    }


def overall(states: Iterable[str]) -> str:
    seen = set(states)
    return ("unknown" if "unknown" in seen or not seen else "shortfall" if "shortfall" in seen
            else "covered_every_period")


def view(cut: Cut, name: str, keys: Iterable[str]) -> dict[str, Any]:
    keys = sorted(keys)
    shown = [show_tally(cut, tally(cut, keys, i), i) for i in cut.periods]
    return {"scope": name, "mandates": keys, "periods": shown,
            "independent_coverage": overall(p["coverage"] for p in shown)}


def hire_cycles(cut: Cut) -> list[dict[str, Any]]:
    """Periods in which mandates hired each other in a loop. A reason to look, never proof of abuse."""
    found = []
    for period in cut.periods:
        graph: TopologicalSorter[str] = TopologicalSorter()
        for line in cut.lines:
            if line.period == period and line.record.line_kind == "hire" and line.record.stage != "denied":
                graph.add(line.record.mandate, str(line.record.supplier))
        try:
            graph.prepare()
        except CycleError as exc:
            found.append({"period": period, "mandates": sorted(set(exc.args[1]))})
    return found


def project(cut: Cut, names: Optional[Iterable[str]] = None) -> dict[str, Any]:
    """The full read: every scope (or ``names``), with what was set aside and the digests to replay it."""
    readable = scopes(cut)
    wanted = list(names) if names is not None else list(readable)
    if any(name not in readable for name in wanted):
        raise KeyError("scope_not_found")
    out = {
        "engine": ENGINE_VERSION, "unit": cut.unit, "decimals": cut.decimals,
        "basis": "synthetic" if _synthetic(cut) else "observed",
        "boundaries": [iso(b) for b in cut.bounds], "inputs_digest": cut.inputs_digest,
        "views": {name: view(cut, name, readable[name]) for name in wanted},
        "hire_cycles": hire_cycles(cut),
        "quarantined": [{k: v for k, v in q.items() if v is not None} for q in cut.quarantined],
        "gap_text": GAPS,
    }
    return {**out, "digest": sha256_digest(out)}


def _synthetic(cut: Cut) -> bool:
    return any(line.record.basis == "synthetic" for line in cut.lines)


__all__ = ["Cut", "CutLine", "ENGINE_VERSION", "GAPS", "Tally", "build_cut", "covered_by", "hire_cycles", "orders_of", "overall",
           "project", "scopes", "shares", "show_tally", "tally", "value_in", "view"]
