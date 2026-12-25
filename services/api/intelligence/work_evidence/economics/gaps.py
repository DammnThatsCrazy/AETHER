"""Next best evidence: the single record that would help most.

For each reason a scope is ``unknown``, this names the one record that would
settle it, who can send it, and what the period would become under each possible
answer. Every "would become" is a new run of the engine over a changed cut.

An amount nobody has reported has no value here. The period's margin so far is
given instead, because that is what the missing amount could change.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Iterable, Literal, Optional

from ..contracts import iso
from .contracts import Coverage, Line, Money
from .engine import GAPS, Cut, CutLine, Tally, covered_by, tally
from .explain import SET_ASIDE
from .lenses import scope_keys
from .orders import probe, with_original

ASKS: dict[str, tuple[str, str]] = {  # kind → what to send, who can send it
    "confirm_bills": ("Confirm that this mandate's bills for the period are complete, or send the missing one.",
                      "The operator of the mandate, or its billers."),
    "confirm_receipts": ("Confirm that this mandate's receipts for the period are complete, or send the missing one.",
                         "The operator of the mandate, or its payment provider."),
    "confirm_bills_and_receipts": ("Confirm that this mandate's bills and receipts for the period are complete, or "
                                   "send what is missing.",
                                   "The operator of the mandate, with its billers and payment provider."),
    "payer_relation": ("Record whether this payer is independent of the team.",
                       "The operator, or the payer."),
    "prove_receipt": ("Send the payment provider's record of this sale.", "The payment provider or the merchant."),
    "prove_cost": ("Send the biller's or provider's record of this amount.", "The biller, supplier or provider."),
    "sourced_rate": ("Send the value of this amount in the reporting unit, with the source of the rate.",
                     "The operator's finance desk, or the provider that converted it."),
    "settle_records": ("Send one corrected record for this operation, or withdraw it.",
                       "The system that sent the record."),
    "first_bill": ("Send the first bill for the period. No cost is recorded.",
                   "The operator of the scope, or its billers."),
}


def next_evidence(cut: Cut, scope: str, *, limit: int = 10) -> list[dict[str, Any]]:
    """The most useful missing records first. Empty when every period of the scope is settled."""
    keys = scope_keys(cut, scope)
    found: list[dict[str, Any]] = []
    for period in cut.periods:
        found += _Period(cut, keys, period).asks()
    found.sort(key=lambda a: (("always", "sometimes", "never").index(a["settles_period"]),
                              -int(a["amount_at_stake"]["value"] or 0) if a["amount_at_stake"] else 1,
                              a["period"], a["id"]))
    return found[:limit]


class _Period:
    """One scope in one period, and what it would read if one thing changed."""

    def __init__(self, cut: Cut, keys: frozenset[str], period: int) -> None:
        self.whole, self.keys, self.period = cut, keys, period
        self.known = cut.by_operation()
        self.touching = [x for x in cut.lines
                         if {x.record.mandate, x.record.supplier} & keys and x.period_for(keys) == period]
        wanted = {y.operation for x in self.touching for y in with_original(x, self.known)}
        # A smaller cut with the same reading: a refund still needs its sale.
        self.cut = replace(cut, lines=tuple(x for x in cut.lines if x.operation in wanted), inputs_digest="",
                           coverage=tuple(c for c in cut.coverage if c.mandate in keys))
        self.now = tally(self.cut, keys, period)
        self.margin = self.now.margin

    def asks(self) -> list[dict[str, Any]]:
        if not self.now.gaps:
            return []
        out = [*self._coverage(), *self._lines(), *self._set_aside()]
        if "no_cost_basis" in self.now.gaps:
            mandate = min(self.keys)
            out.append(self._ask("first_bill", "scope", self._amounts(self.cut, self._made_up(mandate, "cost"), "bill"),
                                 mandate=mandate if len(self.keys) == 1 else None))
        return out

    # -------------------------------------------------------------- what-ifs

    def _read(self, cut: Cut) -> Tally:
        return tally(cut, self.keys, self.period)

    def _answer(self, answer: str, text: str, cut: Cut) -> dict[str, Any]:
        t = self._read(cut)
        return {"answer": answer, "text": text, "becomes": "still_unknown" if t.gaps else t.coverage,
                "remains": [{"code": g, "text": GAPS[g]} for g in sorted(t.gaps)]}

    def _with(self, cut: Cut, line: CutLine) -> Cut:
        return cut.with_lines([*(x for x in cut.lines if x.operation != line.operation), line])

    def _without(self, line: CutLine) -> Cut:
        return self.cut.with_lines(x for x in self.cut.lines if x.operation != line.operation)

    def _made_up(self, mandate: str, kind: Literal["cost", "sale"]) -> CutLine:
        """A stand-in for a record nobody has sent. It lives only inside one what-if."""
        unit = Money(amount="1", asset=self.whole.unit, decimals=self.whole.decimals)
        at = self.whole.bounds[self.period]
        name = f"what-if:{kind}"
        payer = "what-if:payer"
        parties: dict[str, Any] = ({"category": "unreported"} if kind == "cost"
                                   else {"payer": payer, "relation": "independent"})
        row = Line(kind="line", record_id=name, source_system="what-if", source_ref=name, verification="verified",
                   operation=name, line_kind=kind, stage="incurred" if kind == "cost" else "collected",
                   mandate=mandate, at=iso(at), money=unit, **parties)
        return CutLine(row, self.period, at, 1, (name,))

    def _amounts(self, cut: Cut, line: CutLine, noun: str) -> list[dict[str, Any]]:
        """The answers for an amount nobody has stated: one if every amount reads the same, else two and a limit."""
        if line.record.line_kind == "sale":
            cut = replace(cut, relations={"what-if:payer": "independent", **cut.relations})
        base = self._read(cut).margin

        def at(value: int) -> Cut:
            return self._with(cut, replace(line, value=value))

        rises = self._read(at(1)).margin > base
        # The last amount that leaves the reading as it is, or the first that lifts it to zero.
        limit = -base if rises else base
        low, high = (limit - 1, limit) if rises else (limit, limit + 1)
        if low < 1 or self._read(at(low)).coverage == self._read(at(high)).coverage:
            return [self._answer(f"any_{noun}", f"A {noun} of any amount arrives.", at(max(1, high)))]
        small, large = (("below", "at least") if rises else ("up to", "above"))
        return [{**self._answer(f"small_{noun}", f"The {noun} is {small} the limit.", at(low)), "limit": str(limit)},
                {**self._answer(f"large_{noun}", f"The {noun} is {large} the limit.", at(high)), "limit": str(limit)}]

    # -------------------------------------------------------------- reasons

    def _coverage(self) -> Iterable[dict[str, Any]]:
        for key in sorted(self.keys):
            bills = covered_by(self.cut, key, self.period, "bills_complete")
            receipts = covered_by(self.cut, key, self.period, "receipts_complete")
            if bills and receipts:
                continue
            lo, hi = self.cut.bounds[self.period], self.cut.bounds[self.period + 1]
            fixed = {"bills_complete": True} if receipts else {"receipts_complete": True} if bills else {
                "bills_complete": True, "receipts_complete": True}
            said = Coverage(kind="coverage", record_id="what-if", source_system="what-if", source_ref="what-if",
                            verification="provider_reported", mandate=key, period_start=iso(lo), period_end=iso(hi),
                            bills_complete=True, receipts_complete=True)
            # The new statement replaces an earlier "not complete" for the same mandate.
            held = tuple(c.model_copy(update=fixed) if c.mandate == key else c for c in self.cut.coverage)
            done = replace(self.cut, coverage=(*held, said))
            answers = [self._answer("complete", "Nothing is missing.", done)]
            if not bills:
                answers += self._amounts(done, self._made_up(key, "cost"), "bill")
            if not receipts:
                answers += self._amounts(done, self._made_up(key, "sale"), "receipt")
            kind = "confirm_bills" if receipts else "confirm_receipts" if bills else "confirm_bills_and_receipts"
            yield self._ask(kind, key, answers, mandate=key)

    def _lines(self) -> Iterable[dict[str, Any]]:
        payers: set[str] = set()
        sales: set[str] = set()
        for line in self.touching:
            pair = with_original(line, self.known)
            sale = pair[0]
            # Ask the engine which reasons this line alone gives.
            why = probe(self.cut, pair, self.keys, self.period).gaps
            if "unknown_payer" in why and (payer := str(sale.record.payer)) not in payers:
                payers.add(payer)
                yield self._payer(payer)
            if "unproven_receipts" in why and sale.operation not in sales:
                sales.add(sale.operation)
                yield self._claimed("prove_receipt", sale, "The sale was not paid.")
            if "unproven_costs" in why:
                yield self._claimed("prove_cost", line, "The amount was never owed or paid.")
            if line.value is None and "unsupported_valuation" in why:
                yield self._ask("sourced_rate", line.operation, self._amounts(self.cut, line, "value"),
                                line=line, mandate=line.record.mandate)

    def _payer(self, payer: str) -> dict[str, Any]:
        def told(relation: str) -> Cut:
            return replace(self.cut, relations={**self.cut.relations, payer: relation})

        mine = [x for x in self.cut.lines
                if with_original(x, self.known)[0].record.payer == payer]
        net = probe(self.cut, mine, self.keys, self.period).totals["unknown"]
        return self._ask("payer_relation", payer, [
            self._answer("independent", "The payer is independent.", told("independent")),
            self._answer("related", "The payer is related to the team.", told("related")),
        ], payer=payer, value=net)

    def _claimed(self, kind: str, line: CutLine, denied: str) -> dict[str, Any]:
        proven = replace(line, record=line.record.model_copy(update={"verification": "provider_reported"}))
        return self._ask(kind, line.operation, [
            self._answer("confirmed", "The provider confirms the amount.", self._with(self.cut, proven)),
            self._answer("denied", denied, self._without(line)),
        ], line=line, mandate=line.record.mandate)

    def _set_aside(self) -> Iterable[dict[str, Any]]:
        rows = [q for q in self.cut.quarantined if q["period"] == self.period and (
            q["mandate"] in self.keys or q["supplier"] in self.keys)]
        for operation in sorted({q["operation"] for q in rows}):
            mine = [q for q in rows if q["operation"] == operation]
            without = replace(self.cut, quarantined=tuple(q for q in self.cut.quarantined if q not in mine))
            yield self._ask("settle_records", operation, [
                self._answer("withdrawn", "The record is withdrawn.", without),
                {"answer": "corrected", "text": "A corrected record arrives. The result depends on its amount.",
                 "becomes": "still_unknown",
                 "remains": [{"code": "corrected_amount", "text": "The corrected amount is not known yet."}]},
            ], mandate=mine[0]["mandate"], operation=operation,
                reason=" ".join(SET_ASIDE[r] for r in sorted({q["reason"] for q in mine})))

    def _ask(self, kind: str, subject: str, answers: list[dict[str, Any]], *, mandate: Optional[str] = None,
             payer: Optional[str] = None, operation: Optional[str] = None, line: Optional[CutLine] = None,
             value: Optional[int] = None, reason: Optional[str] = None) -> dict[str, Any]:
        ask, who = ASKS[kind]
        settled = [a["becomes"] != "still_unknown" for a in answers]
        stake: Optional[dict[str, Any]] = None
        if line:
            stake = {**line.record.money.model_dump(), "value": None if line.value is None else str(line.value)}
        elif value is not None:
            stake = {"amount": str(value), "asset": self.whole.unit, "decimals": self.whole.decimals,
                     "value": str(value)}
        return {
            "id": f"{kind}/{subject}/{self.period}", "kind": kind, "ask": ask, "reason": reason, "mandate": mandate,
            "operation": line.operation if line else operation, "payer": payer, "period": self.period,
            "start": iso(self.whole.bounds[self.period]), "end": iso(self.whole.bounds[self.period + 1]),
            "amount_at_stake": stake,  # None: nobody has reported an amount
            "margin_so_far": str(self.margin),
            "settles": answers,
            "settles_period": "always" if all(settled) else "sometimes" if any(settled) else "never",
            "who_can_supply": who,
        }


__all__ = ["ASKS", "next_evidence"]
