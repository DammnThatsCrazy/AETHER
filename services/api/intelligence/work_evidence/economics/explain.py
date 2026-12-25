"""Explain this dollar: everything the records say about one operation.

The answer is a trail. Who was allowed to act, through which account, for which
order, with whom, on whose word, what came back, and how it travelled. Then
what the engine counts it as, in which readings, and what is missing.

A step that rests on a claim is ``unknown``. The claim is still shown.
What an operation counts as is read from the engine, never worked out again here.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from ..contracts import iso, parse_time
from .accounts import MISSING as ACCOUNT_GAPS
from .accounts import links_for
from .contracts import SUPPORTED, Line
from .engine import GAPS, Cut, CutLine, Tally, scopes
from .orders import STATE_WORDS, delivery, lineage, mandate_span, out_of_force, probe, with_original

COUNTS_AS: dict[str, str] = {
    "independent": "Money collected from an independent payer. This is the only money that counts as earned.",
    "related": "Money from a related payer. It is income to the service and never counts as earned.",
    "unknown": "Money from a payer whose relation is not known. It is not counted as earned.",
    "unproven": "A sale that is only claimed. It is not counted.",
    "contract_income": "Income from another mandate of the same tenant. It is not independent money.",
    "eliminated": "Work bought and sold inside this reading. The two sides cancel out.",
    "outsourced": "A cost: work bought from someone outside this reading.",
    "cost": "A cost of running the work.",
    "paid_by_others": "Someone else paid this cost. It still counts as a cost.",
    "refunded": "Money given back. It is taken off what the payer paid.",
    "receivable": "Money asked for and not proven to be paid. It is not income yet.",
    "promised": "A promise. Nothing has moved.",
    "estimated": "An estimate. It is not counted as a cost.",
    "denied": "It was refused, so nothing is counted.",
    "seed": "Starting money. It is not income.",
    "debt": "Borrowed money. It is not income.",
    "subsidy": "Sponsor money. It is not income.",
    "transfer": "Money moved between accounts. It is neither income nor cost.",
    "prepay": "Credit bought in advance. It becomes a cost when it is used.",
    "no_value": "The amount has no sourced value in this unit, so it is in no total.",
    "set_aside": "It was set aside and is in no total. The result stays unknown until it is settled.",
}
SET_ASIDE: dict[str, str] = {
    "unknown_mandate": "It names a mandate that is not in these records.",
    "failed_verification": "The check of this record failed.",
    "conflicting_operation": "Two reports of it disagree about who, what or how much.",
    "reused_evidence": "Its evidence is also given for another operation.",
    "missing_original": "It refunds a sale that is not in these records.",
    "payment_dropped": "The network took the payment back, and no record shows it again.",
    "excess_refund": "It would give back more than was paid.",
    "refund_in_another_asset": "It is in another asset than the sale it refunds.",
}
MISSING: dict[str, str] = {
    "authority_not_recorded": "No mandate in these records covers this operation.",
    "authority_unproven": "The mandate is only claimed.",
    "parent_authority_not_recorded": "A mandate above this one is missing, or the mandates form a loop.",
    "account_not_named": "The line does not name the account it used.",
    "account_role_not_recorded": "No record shows a proven role on that account for this mandate at that time.",
    "order_not_named": "The line names no order and no task.",
    "order_not_recorded": "The order it names is not in these records.",
    "parent_order_not_recorded": "An order above this one is missing, or the orders form a loop.",
    "order_unproven": "The order is only claimed.",
    "delivery_not_recorded": "No supported record says that the work was delivered.",
    "acceptance_not_recorded": "No supported record says that the buyer accepted the work.",
    "payer_relation": "Nobody has settled whether the payer is independent.",
    "provider_report": "No provider has reported this operation. It is only claimed.",
    "sourced_rate": GAPS["unsupported_valuation"],
    "report_details": "The details of some reports were not loaded, so only their ids are shown.",
    "matching_records": "Records that agree about this operation are needed before it can count.",
    "outside_period": "It falls outside the periods being read.",
    "route_not_final": "No final record shows that the payment arrived on the last network.",
}
_FAILED = {"ended": "expired", "revoked": "withdrawn", "not_started": "unknown"}


class _Trail:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self.missing: list[str] = []

    def add(self, step: str, state: str, text: str, refs: Iterable[Optional[str]] = (), *missing: str) -> None:
        self.steps.append({"step": step, "state": state, "text": text, "refs": [r for r in refs if r]})
        self.missing += [code for code in missing if code not in self.missing]


def explain(cut: Cut, operation: str, *, records: Iterable[Any] = ()) -> dict[str, Any]:
    """The trail behind one operation. Raises ``KeyError("operation_not_found")``.

    A cut keeps the full record of the winning report and only the ids of the
    others. Pass the ``records`` the cut was built from to show every report
    in full, including those of an operation that was set aside.
    """
    known = cut.by_operation()
    line = known.get(operation)
    aside = [q for q in cut.quarantined if q["operation"] == operation]
    if line is None and not aside:
        raise KeyError("operation_not_found")
    ids = sorted({*(line.reports if line else ()), *(q["record_id"] for q in aside)})
    held = {r.record_id: r for r in records if r.kind == "line" and r.operation == operation and r.record_id in ids}
    if line:
        held[line.record.record_id] = line.record
    row = line.record if line else held[min(held)] if held else None
    trail = _Trail()
    if row is None:
        # Set aside, and only its ids are left in the cut.
        mandate = aside[0]["mandate"]
        trail.add("authority", "unknown", "The time of the operation is not loaded, so its authority is not checked.",
                  [mandate if mandate in cut.mandates else None],
                  *(() if mandate in cut.mandates else ("authority_not_recorded",)))
    else:
        at = line.at if line else parse_time(row.at, "at")
        sale = known.get(row.original or "")
        sale = sale if sale and sale.record.line_kind == "sale" else None
        about = sale.record if sale else row
        _authority(trail, cut, row, about, at)
        _account(trail, cut, row, parse_time(row.at, "at"))
        _order(trail, cut, about)
        _counterparty(trail, cut, about)
    _reports(trail, ids, held, line, aside)
    if row is not None:
        _refunds(trail, cut, row, line)
    _route(trail, cut, operation)
    counts, counted_in = _counts(cut, line, known, aside)
    if line and line.value is None and row and row.stage != "denied":
        trail.missing.append("sourced_rate")
    if line and not {line.period, line.paid_in} & set(cut.periods):
        trail.missing.append("outside_period")
    return {
        "operation": operation, "kind": row.line_kind if row else None, "stage": row.stage if row else None,
        "at": row.at if row else None, "mandate": row.mandate if row else aside[0]["mandate"],
        "money": row.money.model_dump() if row else None,
        "value": str(line.value) if line and line.value is not None else None,
        "unit": cut.unit, "decimals": cut.decimals,
        "set_aside": [{"record_id": q["record_id"], "reason": q["reason"], "text": SET_ASIDE[q["reason"]]}
                      for q in aside],
        "reports": [_report(i, held.get(i), {q["record_id"] for q in aside}) for i in ids],
        "steps": trail.steps, "counts_as": counts, "counted_in": counted_in,
        "missing": [{"code": code, "text": MISSING[code]} for code in trail.missing],
    }


def _report(record_id: str, r: Optional[Line], aside: set[str]) -> dict[str, Any]:
    return {"record_id": record_id, "set_aside": record_id in aside,
            **{k: getattr(r, k) if r else None for k in ("stage", "at", "verification", "source_system", "source_ref")},
            "money": r.money.model_dump() if r else None}


# ------------------------------------------------------------------ steps

def _authority(trail: _Trail, cut: Cut, row: Line, about: Line, at: datetime) -> None:
    if row.mandate not in cut.mandates:
        trail.add("authority", "unknown", MISSING["authority_not_recorded"], [], "authority_not_recorded")
        return
    order = cut.engagements.get(about.order or "")
    spending = row.line_kind == "hire" and order is not None
    when = parse_time(order.ordered_at, "ordered_at") if spending and order else at
    spans = {k: mandate_span(m) for k, m in cut.mandates.items()}
    chain, stop = lineage(spans, row.mandate)
    refs = [s.id for s in chain]
    judged = "when the order was placed" if spending else "at that time"
    bad = out_of_force(spans, row.mandate, when)
    grades = {cut.mandates[k].verification for k in refs}
    if "failed" in grades:
        trail.add("authority", "disputed", "The check of a mandate behind this failed.", refs)
    elif bad:
        span, state = bad
        which = "the mandate" if span.id == row.mandate else "a mandate above it"
        trail.add("authority", _FAILED[state], f"This was done {STATE_WORDS[state].format(which)}.", refs)
    elif not grades <= SUPPORTED:
        trail.add("authority", "unknown", f"A mandate is claimed {judged}, and nothing backs it.", refs,
                  "authority_unproven")
    elif stop != "root":
        trail.add("authority", "unknown", f"The mandate was in force {judged}. The one above it cannot be followed.",
                  refs, "parent_authority_not_recorded")
    else:
        above = " So was every mandate above it." if len(chain) > 1 else ""
        trail.add("authority", "observed", f"The mandate was in force {judged}.{above}", refs)


def _account(trail: _Trail, cut: Cut, row: Line, at: datetime) -> None:
    if row.account_ref is None:
        trail.add("account", "unknown", MISSING["account_not_named"], [], "account_not_named")
        return
    m = cut.mandates.get(row.mandate)
    # A link with no mandate still speaks for the actor it names. A role held for another mandate does not.
    recorded = links_for(cut, row)
    links = [x for x in recorded if (
        x.mandate == row.mandate or (x.mandate is None and m is not None and x.actor_ref == m.actor_ref))]
    if len({x.network for x in recorded}) > 1:
        trail.add("account", "unknown", ACCOUNT_GAPS["network_not_known"], [row.account_ref, *(x.record_id for x in links)],
                  "account_role_not_recorded")
        return
    live, over = [], []
    for x in links:
        ends = [(parse_time(t, "end"), word) for t, word in ((x.withdrawn_at, "withdrawn"), (x.valid_to, "expired"))
                if t]
        end = min(ends, key=lambda e: e[0]) if ends else None
        if parse_time(x.valid_from, "from") <= at:
            if end and end[0] <= at:
                over.append((end, x))
            else:
                live.append(x)
    proven = [x for x in live if x.verification in SUPPORTED]
    if proven:
        roles = ", ".join(sorted({x.role.replace("_", " ") for x in proven}))
        trail.add("account", "observed", f"Role on the account at that time: {roles}. A role does not show who "
                                         "approved this payment.", [row.account_ref, *(x.record_id for x in proven)])
    elif any(x.verification == "failed" for x in live):
        trail.add("account", "disputed", "The check of the role on this account failed.",
                  [row.account_ref, *(x.record_id for x in live)], "account_role_not_recorded")
    elif over and not live:
        (_, word), last = max(over, key=lambda x: (x[0][0], x[1].record_id))
        trail.add("account", word, f"The role on this account had {'ended' if word == 'expired' else 'been withdrawn'} "
                                   "by then.", [row.account_ref, last.record_id], "account_role_not_recorded")
    else:
        text = "A role on the account is claimed, and nothing backs it." if live else (
            MISSING["account_role_not_recorded"])
        trail.add("account", "unknown", text, [row.account_ref, *(x.record_id for x in live)],
                  "account_role_not_recorded")


def _order(trail: _Trail, cut: Cut, about: Line) -> None:
    if about.allocations:
        named = [a.order for a in about.allocations]
        lost = [o for o in named if o not in cut.engagements]
        trail.add("order", "unknown" if lost else "observed", f"The payment is split across {len(named)} orders.", named,
                  *(("order_not_recorded",) if lost else ()))
        return
    needed = about.line_kind in ("sale", "hire", "cost")
    if about.order is None:
        text = "It names a task and no order." if about.task_ref else MISSING["order_not_named"]
        trail.add("order", "observed" if about.task_ref and about.verification in SUPPORTED else "unknown", text,
                  [about.task_ref], *(("order_not_named",) if needed and not about.task_ref else ()))
        return
    e = cut.engagements.get(about.order)
    if e is None:
        trail.add("order", "unknown", MISSING["order_not_recorded"], [about.order], "order_not_recorded")
        return
    refs, at, broken = [e.record_id], e.parent_order, False
    while at is not None and not broken:
        broken = at in refs or at not in cut.engagements
        if not broken:
            refs.append(at)
            at = cut.engagements[at].parent_order
    missing = ["parent_order_not_recorded"] if broken else []
    if delivery(e) != "yes":
        missing.append("delivery_not_recorded")
    if e.acceptance in ("pending", "unknown") or (e.acceptance == "accepted" and e.verification not in SUPPORTED):
        missing.append("acceptance_not_recorded")
    delivered = "The work is recorded as delivered" if e.delivered_at else "No delivery is recorded"
    accepted = {"accepted": "accepted", "returned": "returned", "disputed": "disputed"}.get(e.acceptance)
    text = f"{delivered} and {accepted}." if accepted and e.delivered_at else (
        f"{delivered}. The buyer's answer is {accepted}." if accepted else f"{delivered}. No acceptance is recorded.")
    if len(refs) > 1:
        text += " It is a subcontract of the orders listed after it."
    if e.verification == "claimed":
        text, missing = f"{text} The order is only claimed.", [*missing, "order_unproven"]
    state = ("disputed" if e.acceptance in ("disputed", "returned") or e.verification == "failed"
             else "observed" if e.verification in SUPPORTED else "unknown")
    trail.add("order", state, text, [*refs, about.task_ref or e.task_ref], *missing)


def _counterparty(trail: _Trail, cut: Cut, about: Line) -> None:
    backed = "observed" if about.verification in SUPPORTED else "unknown"
    if about.line_kind == "sale":
        payer = str(about.payer)
        said = {x.record.relation for x in cut.lines if x.record.payer == payer and x.record.relation}
        relation = cut.relations.get(payer, "unknown")
        if relation == "unknown":
            clash = len(said) > 1
            trail.add("counterparty", "disputed" if clash else "unknown",
                      "The records disagree about whether this payer is independent." if clash
                      else GAPS["unknown_payer"], [payer], "payer_relation")
        else:
            inside = relation == "related" and said != {"related"}
            trail.add("counterparty", backed, f"The payer is recorded as {relation}." if not inside
                      else "The payer is one of this tenant's own parties, so it is related.", [payer])
    elif about.line_kind == "hire":
        inside = about.supplier in cut.mandates
        trail.add("counterparty", backed, "The supplier is another mandate of this tenant." if inside
                  else "The supplier is an outside party.", [about.supplier])
    elif about.line_kind in ("cost", "prepay") and about.paid_by and about.paid_by != about.mandate:
        trail.add("counterparty", backed, "Someone else paid this.", [about.category, about.paid_by])
    elif about.line_kind == "cost":
        trail.add("counterparty", backed, "It is a running cost. Nobody else is recorded as paying it.",
                  [about.category])
    elif about.line_kind == "refund":
        trail.add("counterparty", "unknown", SET_ASIDE["missing_original"], [about.original])
    elif about.payer:
        trail.add("counterparty", backed, "The records name who put the money in.", [about.payer])
    else:
        trail.add("counterparty", "unknown", "No other party is named.")


def _reports(trail: _Trail, ids: list[str], held: Mapping[str, Line], line: Optional[CutLine],
             aside: list[dict[str, Any]]) -> None:
    missing = ["report_details"] if set(ids) - set(held) else []
    if aside:
        reasons = " ".join(SET_ASIDE[r] for r in sorted({q["reason"] for q in aside}))
        trail.add("set_aside", "disputed", reasons, sorted({q["record_id"] for q in aside}), "matching_records")
    if line is None:
        trail.add("reports", "disputed", "None of its reports is counted.", ids, *missing)
        return
    sources = {held[i].source_system for i in line.reports if i in held and held[i].verification in SUPPORTED}
    more = " It is reported more than once and counts once." if len(line.reports) > 1 else ""
    if not line.proven:
        trail.add("reports", "unknown", MISSING["provider_report"] + more, line.reports, "provider_report", *missing)
    elif len(sources) > 1:
        trail.add("reports", "corroborated", "Separate sources report it, and it counts once.", line.reports, *missing)
    else:
        trail.add("reports", "observed", "A provider reported it." + more, line.reports, *missing)


def _refunds(trail: _Trail, cut: Cut, row: Line, line: Optional[CutLine]) -> None:
    if row.line_kind != "sale":
        return
    back = [x for x in cut.lines if x.record.original == row.operation and x.record.stage == "collected"]
    if back:
        full = sum(x.record.money.units for x in back) == row.money.units
        proven = all(x.proven for x in back)
        text = f"The payment was given back {'in full' if full else 'in part'}."
        trail.add("refunds", "observed" if proven else "unknown",
                  text if proven else "A refund is claimed, and no provider has reported all of it.",
                  [x.operation for x in back])
    elif line is not None:
        trail.add("refunds", "unknown", "No refund is recorded. That does not prove that there was none.")


def _route(trail: _Trail, cut: Cut, operation: str) -> None:
    legs = sorted((x for x in cut.route_legs if x.operation == operation),
                  key=lambda x: (parse_time(x.at, "at"), x.record_id))
    replaced = {x.replaces for x in legs}
    final = False
    for leg in legs:
        backed = leg.verification in SUPPORTED
        state = ("withdrawn" if leg.state == "reorged" or leg.record_id in replaced
                 else "disputed" if leg.state in ("failed", "held") or leg.verification == "failed"
                 else "observed" if backed and leg.state == "final" else "unknown")
        final |= state == "observed" and leg.leg == "destination_payout"
        words = {"reorged": "was removed from its chain", "failed": "failed", "held": "is held", "final": "is final",
                 "reported": "is reported and not final"}[leg.state]
        if leg.record_id in replaced:
            words = "was replaced by a later record"
        elif not backed:
            words += ", by a claim that nothing backs"
        trail.add("route", state, f"{leg.leg.replace('_', ' ').capitalize()} on {leg.network} {words}. "
                                  "It is transport and adds no money.", [leg.record_id, leg.tx_ref, leg.position])
    if legs and not final:
        trail.missing.append("route_not_final")


# ------------------------------------------------------------------ what it counts as

def _effect(cut: Cut, line: CutLine, known: Mapping[str, CutLine], keys: frozenset[str]) -> dict[str, int]:
    """What the engine's totals gain from this line alone, by name."""
    def named(t: Tally) -> dict[str, int]:
        return {**t.totals, "cost": sum(t.costs.values())}

    lines, period = with_original(line, known), line.period_for(keys)
    after, before = named(probe(cut, lines, keys, period)), named(probe(cut, lines[:-1], keys, period))
    change = {k: v - before.get(k, 0) for k, v in after.items()}
    return {k: v for k, v in change.items() if v}


def _counts(cut: Cut, line: Optional[CutLine], known: Mapping[str, CutLine],
            aside: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    where: dict[str, list[str]] = defaultdict(list)
    counted: list[dict[str, Any]] = []
    for name, keys in scopes(cut).items():
        if any(q["mandate"] in keys or q["supplier"] in keys for q in aside):
            where["set_aside"].append(name)
        if line is None or not keys & {line.record.mandate, line.record.supplier}:
            continue
        period = line.period_for(keys)
        if period not in cut.periods:
            continue
        effect = _effect(cut, line, known, keys)
        if line.value is None and line.record.stage != "denied":
            where["no_value"].append(name)
        for kind in effect:
            where[kind].append(name)
        if effect:
            counted.append({"scope": name, "period": period, "start": iso(cut.bounds[period]),
                            "end": iso(cut.bounds[period + 1]),
                            "amounts": {k: str(v) for k, v in sorted(effect.items())}})
    return ([{"as": kind, "text": text, "scopes": where[kind]} for kind, text in COUNTS_AS.items() if kind in where],
            counted)


__all__ = ["COUNTS_AS", "MISSING", "SET_ASIDE", "explain"]
