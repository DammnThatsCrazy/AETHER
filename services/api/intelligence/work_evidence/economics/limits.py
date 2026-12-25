"""Spending that went past a recorded limit (EC-03, EC-10).

A limit is what a wallet or card provider says its signer enforces. Aether
compares the recorded spending with it, after the fact, and never stops a
payment. A limit covers the mandate that carries it and every mandate below.
A payment that names no payee or network cannot be checked against that rule,
so it is counted as unchecked and never as a breach.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from ..contracts import iso, parse_time
from .bills import atomic
from .cash import Book, in_asset
from .contracts import SUPPORTED, Mandate, Money
from .engine import Cut, CutLine

RULES: dict[str, str] = {
    "per_purchase": "One purchase was larger than the limit for a single purchase.",
    "per_period": "Purchases in one limit period added up to more than the limit.",
    "total": "Purchases added up to more than the whole limit.",
    "payee": "The payee is not on the approved list.",
    "network": "The payment used a network that is not on the approved list.",
}
_LIMITS = ("cap", "per_purchase", "per_period", "allowed_payees", "allowed_networks")


def network_of(cut: Cut, line: CutLine) -> Optional[str]:
    """The network the line names, or the only one its account is recorded on."""
    if line.record.network:
        return line.record.network
    known = {x.network for x in cut.account_links if line.record.account_ref
             and x.account_ref == line.record.account_ref and x.verification in SUPPORTED}
    return known.pop() if len(known) == 1 else None


def limits(cut: Cut, *, now: datetime) -> list[dict[str, Any]]:
    """Each supported mandate with a limit: the rules, what broke them, and what could not be checked."""
    book = Book(cut, now)
    return [_check(book, m) for _, m in sorted(cut.mandates.items())
            if m.verification in SUPPORTED and any(getattr(m, f) is not None for f in _LIMITS)]


def _check(book: Book, m: Mandate) -> dict[str, Any]:
    cut, tree = book.cut, book.below(m.record_id)
    start = parse_time(m.valid_from, "from")
    ends = [parse_time(t, "to") for t in (m.valid_to, m.revoked_at) if t]
    lines = sorted((x for key in tree for x in book.lines[key] if x.proven and x.record.supplier not in tree
                    and x.at >= start and all(x.at < end for end in ends)), key=lambda x: (x.at, x.operation))
    unchecked: Counter[str] = Counter()
    found: list[dict[str, Any]] = []

    def broke(rule: str, line: CutLine, **detail: Any) -> None:
        found.append({"rule": rule, "text": RULES[rule], "operation": line.operation, "mandate": line.record.mandate,
                      "at": iso(line.at), **detail})

    for x in lines:
        if m.per_purchase:
            spent = _amount(book, x, m.per_purchase)
            if spent is None:
                unchecked["per_purchase"] += 1
            elif spent > atomic(m.per_purchase, book.scale):
                broke("per_purchase", x, **_money(book, m.per_purchase, spent))
        if m.allowed_payees and x.record.supplier not in m.allowed_payees:
            if x.record.supplier:
                broke("payee", x, found=x.record.supplier)
            else:
                unchecked["payee"] += 1
        if m.allowed_networks:
            network = network_of(cut, x)
            if network is None:
                unchecked["network"] += 1
            elif network not in m.allowed_networks:
                broke("network", x, found=network)
    if m.per_period and m.period_days:
        window = timedelta(days=m.period_days)
        periods: dict[int, list[CutLine]] = {}
        for x in lines:
            periods.setdefault((x.at - start) // window, []).append(x)
        for _, group in sorted(periods.items()):
            _running(book, "per_period", m.per_period, group, unchecked, broke)
    if m.cap:
        _running(book, "total", m.cap, lines, unchecked, broke)
    return {
        "mandate": m.record_id, "actor_ref": m.actor_ref, "policy_version": m.policy_version,
        "source_system": m.source_system,
        **{f: v.model_dump() if isinstance(v := getattr(m, f), Money) else v for f in _LIMITS},
        "period_days": m.period_days, "checked": len(lines),
        "breaches": sorted(found, key=lambda b: (b["at"], b["operation"], b["rule"])),
        "unchecked": dict(sorted(unchecked.items())),
        "note": "Limit periods are counted from the start of the permission. The provider may use another clock."
        if m.per_period else None,
    }


def _amount(book: Book, line: CutLine, limit: Money) -> Optional[int]:
    money = in_asset((line.record.money, line.record.reporting), limit.asset)
    return None if money is None else atomic(money, book.scale)


def _money(book: Book, limit: Money, units: int) -> dict[str, str]:
    return {"asset": limit.asset, "decimals": str(book.scale[limit.asset]), "amount": str(units),
            "limit": str(atomic(limit, book.scale))}


def _running(book: Book, rule: str, limit: Money, lines: Iterable[CutLine], unchecked: Counter[str],
             broke: Any) -> None:
    """Report the purchase that crossed the limit, once."""
    total, most, crossed = 0, atomic(limit, book.scale), None
    for x in lines:
        spent = _amount(book, x, limit)
        if spent is None:
            unchecked[rule] += 1
            continue
        total += spent
        crossed = crossed or (x if total > most else None)
    if crossed:
        broke(rule, crossed, **_money(book, limit, total))


__all__ = ["RULES", "limits", "network_of"]
