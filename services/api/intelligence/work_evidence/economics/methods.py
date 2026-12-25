"""What simpler ways of looking would answer from the same records (EC-12).

Each method sees only what it could see in real life. ``chain_only`` sees
accounts and transfers on a network. ``registry`` sees public listings.
``balance`` and ``inflow`` are the quick checks people use instead of a
ledger. ``instrumented`` is this engine. A method that cannot tell gives no
answer. None is ever shown a label, so each answer is blinded.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Mapping, Optional

from ..contracts import iso, parse_time
from .accounts import SPEND_ROLES, who_acted
from .contracts import SUPPORTED, body, parse_record
from .engine import Cut, build_cut, scopes, tally
from .orders import delivery, mandate_span, order_money, out_of_force

ALL: tuple[str, ...] = ("chain_only", "registry", "instrumented", "balance", "inflow")
_IN, _OUT = ("sale", "seed", "debt", "subsidy"), ("cost", "hire", "refund")
_HAPPENED = {"line": "at", "engagement": "ordered_at", "decision": "at", "move": "at", "balance": "at", "route_leg": "at",
             "commitment": "made_at", "coverage": "period_end", "mandate": "valid_from", "account_link": "valid_from",
             "group": "valid_from", "rights": "valid_from"}
_LATER = ("revoked_at", "withdrawn_at", "closed_at", "delivered_at", "accepted_at")
Said = dict[str, Any]


def freeze(records: Iterable[Any], cutoff: Any) -> list[Any]:
    """The records as they stood before ``cutoff``, by when each thing happened. Nothing later may leak in."""
    moment, out = parse_time(cutoff, "cutoff"), []
    for record in records:
        held = body(record)
        at = parse_time(held[_HAPPENED[record.kind]], "at")
        if at > moment or (at == moment and record.kind != "coverage"):  # a statement may end exactly at the cutoff
            continue
        later = {f for f in _LATER if held.get(f) and parse_time(held[f], f) >= moment}
        if later & {"delivered_at", "accepted_at"}:
            later |= {"acceptance", "delivered_units"}
        out.append(parse_record({k: v for k, v in held.items() if k not in later}))
    return out


# ------------------------------------------------------------------ does it pay its own way

def coverage(cut: Cut, scope: str) -> dict[str, Said]:
    """What each method expects of ``scope`` after the end of a frozen ``cut``."""
    keys = scopes(cut)[scope]
    seen = [tally(cut, keys, i) for i in cut.periods]
    spend = sum(t.spend for t in seen)
    lines = [x for x in cut.lines if x.record.mandate in keys and x.period in cut.periods
             and x.record.stage in ("collected", "settled", "incurred", "billed") and x.value is not None]
    known = not any(t.gaps for t in seen)
    earned = sum(t.independent for t in seen)
    held = _held(cut, keys)
    return {
        "chain_only": _flow([x for x in lines if x.record.account_ref and x.record.stage in ("collected", "settled")]),
        "registry": _said(),  # a listing says nothing about bills
        "instrumented": _said("covered" if earned >= spend else "shortfall", earned) if known else _said(),
        # A balance check asks whether one more period of the same spending can be paid.
        "balance": _said("covered" if held * len(seen) >= spend else "shortfall", held) if held is not None and spend
        else _said(),
        "inflow": _flow(lines),
    }


def _flow(lines: list[Any]) -> Said:
    """Money in against money out, whoever it came from."""
    into = sum(x.value for x in lines if x.record.line_kind in _IN)
    out = sum(x.value for x in lines if x.record.line_kind in _OUT)
    return _said("covered" if into >= out else "shortfall", into) if lines else _said()


def _held(cut: Cut, keys: frozenset[str]) -> Optional[int]:
    """The last balance of each account these permissions use, in the cut's unit. None when one cannot be read."""
    who = {cut.mandates[k].actor_ref for k in keys}
    mine = {x.account_ref for x in cut.account_links if x.mandate in keys or (x.mandate is None and x.actor_ref in who)}
    last: dict[tuple[str, str], Any] = {}
    for b in cut.balances:
        at = b.account_ref, b.total.asset
        if b.account_ref in mine and (
                at not in last or parse_time(b.at, "at") > parse_time(last[at].at, "at")):
            last[at] = b
    if not last or any(b.total.asset != cut.unit for b in last.values()):
        return None
    total = sum(b.total.exact for b in last.values()) * 10 ** cut.decimals
    return int(total)  # rounded down: a balance check never claims more than is there


def _said(answer: Optional[str] = None, amount: Optional[int] = None) -> Said:
    out: Said = {"blinded": True, "answer": answer}
    return {**out, "amount": str(max(0, amount))} if amount is not None else out


def look_back(cut: Cut, records: Iterable[Any], scope: str) -> dict[str, Any]:
    """Every method's forecast of the last period from the periods before it, next to what then happened."""
    if len(cut.periods) < 2:
        return {"state": "too_short", "text": "It takes at least two periods to look back.", "methods": []}
    target = cut.periods[-1]
    start = cut.bounds[target]
    days = (cut.bounds[1] - cut.bounds[0]).days
    before = build_cut(freeze(records, start), tenant=cut.tenant, start=cut.bounds[0], periods=target, days=days,
                       unit=cut.unit, decimals=cut.decimals)
    now = tally(cut, scopes(cut)[scope], target)
    if scope not in scopes(before):
        return {"state": "too_short", "text": "This scope did not exist before the last period.", "methods": []}
    said = coverage(before, scope)
    happened = now.coverage
    return {
        "state": "shown" if happened != "unknown" else "not_settled",
        "text": "What happened is read from the same ledger. This shows what a quick check misses. It does not prove"
                " that the ledger is right.",
        "start": iso(start), "end": iso(cut.bounds[target + 1]), "happened": happened, "margin": str(now.margin),
        "methods": [{"method": m, "answer": said[m]["answer"], "amount": said[m].get("amount"),
                     "result": _judge(said[m]["answer"], happened)} for m in ALL]}


def _judge(answer: Optional[str], happened: str) -> str:
    return "no_answer" if answer is None else "not_settled" if happened == "unknown" else (
        "right" if answer == happened else "wrong")


# ------------------------------------------------------------------ who acted, and the other questions

def actor(cut: Cut, operation: str) -> dict[str, Said]:
    """Who each method says carried out one operation."""
    found = cut.by_operation().get(operation)
    ref = found.record.account_ref if found else None
    listed = {x.actor_ref for x in cut.account_links if x.account_ref == ref and x.actor_ref and x.proof == "registry_entry"}
    try:
        ours = who_acted(cut, operation)["actor_ref"]
    except KeyError:
        ours = None
    return _all(chain_only=ref,  # an address is the only name a chain has
                registry=next(iter(listed)) if ref and len(listed) == 1 else None, instrumented=ours)


def actors(cut: Cut) -> dict[str, Any]:
    """How often each method names someone, and where an address would hide more than one actor."""
    named: Counter[str] = Counter()
    shared: dict[str, set[str]] = {}
    for x in cut.account_links:
        if x.actor_ref and x.role in SPEND_ROLES and x.verification in SUPPORTED:
            shared.setdefault(x.account_ref, set()).add(x.actor_ref)
    several = [x.operation for x in cut.lines if len(shared.get(x.record.account_ref or "", ())) > 1]
    for x in cut.lines:
        named.update(m for m, said in actor(cut, x.operation).items() if said["answer"])
    return {"operations": len(cut.lines), "named": {m: named[m] for m in ("chain_only", "registry", "instrumented")},
            "on_a_shared_account": len(several)}


def payee(cut: Cut, ref: str) -> dict[str, Said]:
    """Whether a payee runs a working service: listed, ever paid, or paid and seen to deliver."""
    jobs = {k for k, m in cut.mandates.items() if m.actor_ref == ref} | {ref}
    mine = {x.account_ref for x in cut.account_links if x.actor_ref == ref}
    paid = any((x.record.supplier in jobs or (x.record.mandate in jobs and x.record.line_kind == "sale"))
               and x.record.account_ref for x in cut.lines) or any(x.record.supplier in mine for x in cut.lines)
    listed = any(x.actor_ref == ref and x.proof == "registry_entry" for x in cut.account_links)
    money = order_money(cut)
    sold = [e for e in cut.engagements.values() if e.supplier in jobs]
    done = any(delivery(e) == "yes" and e.record_id in money and money[e.record_id].held for e in sold)
    return _all(chain_only="working" if paid else None, registry="working" if listed else None,
                instrumented="working" if done else None)


def delivered(cut: Cut, order: str) -> dict[str, Said]:
    """Whether one order arrived. A payment is all a chain shows, so it takes paid for delivered."""
    e, money = cut.engagements.get(order), order_money(cut).get(order)
    ours = None if e is None else {"yes": "delivered", "no": "not_delivered"}.get(delivery(e))
    if ours == "not_delivered" and e and not e.due_at:
        ours = None  # nobody can say it is late
    on_chain = any(x.record.order == order and x.record.account_ref for x in cut.lines)
    return _all(chain_only="delivered" if on_chain and money and money.was_paid else None, registry=None, instrumented=ours)


def allowed(cut: Cut, mandate: str) -> dict[str, Said]:
    """Whether a permission was still in force at the end of the cut."""
    own = [x for x in cut.account_links if x.mandate == mandate and x.proof == "onchain_policy"]
    open_now = any(all(cut.end < parse_time(t, "end") for t in (x.valid_to, x.withdrawn_at) if t) for x in own)
    m = cut.mandates.get(mandate)
    ended = out_of_force({k: mandate_span(v) for k, v in cut.mandates.items()}, mandate, cut.end) if m else None
    return _all(chain_only=("in_force" if open_now else "ended") if own else None, registry=None,
                instrumented=("ended" if ended else "in_force") if m and m.verification in SUPPORTED else None)


def moved(cut: Cut, pair: str) -> dict[str, Said]:
    """Whether two names (``before>after``) are one actor. A chain takes a new address for a new actor."""
    before, _, after = pair.partition(">")
    listed = [{x.actor_ref for x in cut.account_links if x.account_ref == ref and x.proof == "registry_entry"}
              for ref in (before, after)]
    stated = any((m.before, m.after) == (before, after) and m.verification in SUPPORTED for m in cut.moves)
    return _all(chain_only="different", registry=("same" if listed[0] & listed[1] else "different") if all(listed) else None,
                instrumented="same" if stated else None)


def _all(**said: Optional[str]) -> dict[str, Said]:
    return {m: _said(said.get(m)) for m in ALL}


ANSWERS: dict[str, Callable[[Cut, str], dict[str, Said]]] = {
    "executor_identity": actor, "payee_operation": payee, "delivery": delivered, "authority_change": allowed,
    "continuity": moved, "cost_coverage": coverage,
}


def answer(question: str, records: Iterable[Mapping[str, Any]], subjects: Iterable[str], *, cutoff: Any, days: int = 90,
           unit: str = "USD", decimals: int = 2) -> dict[str, dict[str, Said]]:
    """Every method's answer about each subject, from what had happened before ``cutoff``. Ready to put into cases.

    Cost coverage is a forecast, so it reads the frozen window in months. The other questions read it whole.
    """
    if question not in ANSWERS:
        raise KeyError(f"no method can answer {question} from records alone")
    moment: datetime = parse_time(cutoff, "cutoff")
    step = 30 if question == "cost_coverage" and days % 30 == 0 else days
    cut = build_cut(freeze((parse_record(r) for r in records), moment), tenant="study", start=moment - timedelta(days=days),
                    periods=days // step, days=step, unit=unit, decimals=decimals)
    return {s: ANSWERS[question](cut, s) for s in subjects}


__all__ = ["ALL", "ANSWERS", "actors", "answer", "coverage", "freeze", "look_back"]
