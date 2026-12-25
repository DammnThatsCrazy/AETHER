"""What may still be spent, what can be spent today, and for how long (EC-08).

Three separate reads that must not be mixed. ``budgets`` is permission.
``liquidity`` is money that is really there. ``runway`` is the pace so far. Room
in a budget says nothing about cash, and a grant to a child adds no money: the
child spends from its parent's room, so room is never added up.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Iterable, Iterator, Mapping, Optional

from ..contracts import iso, parse_time
from .bills import atomic, credit_pools, explain, places, shown
from .contracts import SUPPORTED, Balance, Commitment, Mandate, Money
from .engine import GAPS, Cut, CutLine, covered_by, insiders

COMPUTE = frozenset({"model", "compute", "hosting"})
COMPUTE_RISE = 50  # percent, for the dearer compute reading
PACE = "At the pace seen so far. This is not a forecast."
REASONS: dict[str, str] = {
    **{code: GAPS[code] for code in ("missing_costs", "missing_receipts", "quarantined_lines")},
    "not_active": "This permission is not active now.",
    "parent_not_active": "A permission above this one is not active now.",
    "missing_parent": "The permission above this one is not on record.",
    "parent_loop": "The permissions point at each other in a loop.",
    "claimed_permission": "A permission in this chain is only claimed. No provider has reported it.",
    "other_asset": "Some spending or a promise is in another asset and carries no sourced rate.",
    "cap_in_another_asset": "A permission above this one has its limit in another asset.",
    "claimed_balance": "This balance is only claimed. No provider has reported it.",
    "conflicting_balances": "Two reports give different balances for the same moment.",
    "no_earlier_balance": "There is only one balance, so there is nothing to check it against.",
    "line_without_account": "A payment in this asset does not name its account.",
    "transfer_direction": "A transfer does not say whether money came in or went out.",
    "internal_receipt": "A payment between permissions does not name the account that received it.",
    "claimed_lines": "Some payments are only claimed. No provider has reported them.",
    "no_finished_period": "No period has finished yet, so there is no pace to read.",
    "no_balance": "No balance is on record for this asset.",
    "unknown_balance": "The amount left is not certain.",
}
_IN, _OUT = frozenset({"sale", "seed", "debt", "subsidy"}), frozenset({"refund", "hire", "cost", "prepay"})


def _open(commitments: Iterable[Commitment], at: datetime) -> Iterator[Commitment]:
    for c in commitments:
        closed = c.closed_at and parse_time(c.closed_at, "closed_at") <= at
        if c.verification != "failed" and parse_time(c.made_at, "made_at") <= at and not closed:
            yield c


# ------------------------------------------------------------------ permission

def budgets(cut: Cut, *, at: Any) -> list[dict[str, Any]]:
    """Every permission with a limit, and the most it may still spend.

    Expenses count: hires and costs, claimed ones included. A credit top-up does
    not, because its use does. A payment between permissions under the same limit
    cancels, as it does in the engine. ``remaining`` takes off the use of every
    permission below. ``usable`` is the least ``remaining`` up the parent chain.
    """
    now = parse_time(at, "at")
    book = Book(cut, now)
    return [_budget(book, key) for key, m in sorted(cut.mandates.items()) if m.cap is not None]


class Book:
    """The cut's spending and promises, indexed by mandate, as seen at one moment."""

    def __init__(self, cut: Cut, now: datetime) -> None:
        self.cut, self.now, self.scale = cut, now, places(cut)
        self.lines: dict[str, list[CutLine]] = defaultdict(list)
        self.promises: dict[str, list[Commitment]] = defaultdict(list)
        self.children: dict[str, list[str]] = defaultdict(list)
        for line in cut.lines:
            row = line.record
            if line.at <= now and (row.line_kind, row.stage) in (
                    ("hire", "billed"), ("hire", "settled"), ("cost", "incurred"), ("cost", "settled")):
                self.lines[row.mandate].append(line)
        for c in _open(cut.commitments, now):
            self.promises[c.mandate].append(c)
        for key, m in cut.mandates.items():
            if m.parent_mandate:
                self.children[m.parent_mandate].append(key)
        started = sum(b <= now for b in cut.bounds) - 1
        self.aside = {q["mandate"] for q in cut.quarantined if q["period"] <= started}

    def below(self, key: str) -> set[str]:
        seen, todo = {key}, [key]
        while todo:
            fresh = [c for c in self.children[todo.pop()] if c not in seen]
            seen.update(fresh)
            todo += fresh
        return seen

    def use(self, key: str) -> dict[str, Any]:
        """What was spent and promised under one limit, in the limit's own asset."""
        m = self.cut.mandates[key]
        assert m.cap is not None
        asset, tree, why = m.cap.asset, self.below(key), set()
        sums = dict.fromkeys(("spent", "spent_below", "committed", "committed_below", "spent_outside"), 0)
        start, ends = parse_time(m.valid_from, "from"), [parse_time(t, "to") for t in (m.valid_to, m.revoked_at) if t]
        for member in sorted(tree):
            for line in self.lines[member]:
                if line.record.supplier in tree:
                    continue
                inside = start <= line.at and all(line.at < end for end in ends)
                money = in_asset((line.record.money, line.record.reporting), asset)
                if money is None:
                    if inside:
                        why.add("other_asset")
                elif inside:
                    sums["spent" if member == key else "spent_below"] += atomic(money, self.scale)
                elif member == key:
                    sums["spent_outside"] += atomic(money, self.scale)
            for c in self.promises[member]:
                if c.money.asset != asset:
                    why.add("other_asset")
                else:
                    sums["committed" if member == key else "committed_below"] += atomic(c.money, self.scale)
        if tree & self.aside:
            why.add("quarantined_lines")
        if m.verification not in SUPPORTED:
            why.add("claimed_permission")
        used = sum(v for k, v in sums.items() if k != "spent_outside")
        return {**sums, "remaining": atomic(m.cap, self.scale) - used, "why": why}


def in_asset(moneys: Iterable[Optional[Money]], asset: str) -> Optional[Money]:
    return next((m for m in moneys if m is not None and m.asset == asset), None)


def _state(m: Mandate, now: datetime) -> str:
    def passed(value: Optional[str]) -> bool:
        return value is not None and parse_time(value, "time") <= now

    return ("revoked" if passed(m.revoked_at) else "not_started" if not passed(m.valid_from)
            else "expired" if passed(m.valid_to) else "credential_expired" if passed(m.credential_expires_at)
            else "active")


def chain_of(cut: Cut, key: str) -> tuple[list[str], Optional[str]]:
    chain, parent = [key], cut.mandates[key].parent_mandate
    while parent:
        if parent in chain:
            return chain, "parent_loop"
        if parent not in cut.mandates:
            return chain, "missing_parent"
        chain.append(parent)
        parent = cut.mandates[parent].parent_mandate
    return chain, None


def _budget(book: Book, key: str) -> dict[str, Any]:
    cut, scale, m = book.cut, book.scale, book.cut.mandates[key]
    assert m.cap is not None
    asset, own = m.cap.asset, book.use(key)
    chain, problem = chain_of(cut, key)
    why, ended, room = set(own["why"]), set(), [(own["remaining"], key)]
    if problem:
        why.add(problem)
    state = _state(m, book.now)
    if state != "active":
        ended.add("not_active")
    for parent in chain[1:]:
        above = cut.mandates[parent]
        if _state(above, book.now) != "active":
            ended.add("parent_not_active")
        if above.verification not in SUPPORTED:
            why.add("claimed_permission")
        if above.cap is None:
            continue
        if above.cap.asset != asset:
            why.add("cap_in_another_asset")
            continue
        use = book.use(parent)
        why |= use["why"]
        room.append((use["remaining"], parent))
    least, limited_by = min(room, key=lambda x: x[0])
    # An ended permission allows nothing, whatever else is unknown about it.
    usable = "0" if ended else None if why else str(max(least, 0))
    return {
        "mandate": key, "actor_ref": m.actor_ref, "organization": m.organization, "state": state,
        "asset": asset, "decimals": scale[asset], "cap": str(atomic(m.cap, scale)),
        **{name: str(own[name]) for name in ("spent", "spent_below", "committed", "committed_below", "spent_outside",
                                             "remaining")},
        "parents": chain[1:], "usable": usable, "limited_by": None if usable is None or ended else limited_by,
        "valid_to": m.valid_to, "credential_expires_at": m.credential_expires_at,
        "reasons": explain(why | ended, REASONS),
    }


# ------------------------------------------------------------------ money that is there

def liquidity(cut: Cut, *, at: Any) -> list[dict[str, Any]]:
    """Every account and asset at its latest balance. Service credit is a separate row, never money.

    Locked, reserved and due promises on the account each come off once. A record
    cannot say that a reserve already holds a promise, so both come off. A promise
    that names no account is shown on every row of its asset and taken off none.
    """
    now, scale = parse_time(at, "at"), places(cut)
    held: dict[tuple[str, str, str], list[Balance]] = defaultdict(list)
    for b in cut.balances:
        if b.verification != "failed" and parse_time(b.at, "at") <= now:
            held[(b.credit_pool or "", b.account_ref, b.total.asset)].append(b)
    promises = list(_open(cut.commitments, now))
    return [_account(cut, key, rows, promises, now, scale) for key, rows in sorted(held.items())]


def _account(cut: Cut, key: tuple[str, str, str], rows: list[Balance], promises: list[Commitment], now: datetime,
             scale: Mapping[str, int]) -> dict[str, Any]:
    pool, account, asset = key
    supported = [b for b in rows if b.verification in SUPPORTED]
    series = _series(supported or rows, scale)
    last_at, last = series[-1]
    total, locked, reserved = min(last)
    mine = [c for c in promises if not pool and c.money.asset == asset and c.account_ref in (account, None)]

    def owed(ref: Optional[str], due: bool) -> int:
        return sum(atomic(c.money, scale) for c in mine if c.account_ref == ref
                   and (c.due_at is None or parse_time(c.due_at, "due_at") <= now) is due)

    due = owed(account, True)
    why = ([] if supported else ["claimed_balance"]) + (["conflicting_balances"] if len(last) > 1 else [])
    return {
        "kind": "service_credit" if pool else "money", "account_ref": account, "asset": asset,
        "decimals": scale[asset], "credit_pool": pool or None, "as_of": iso(last_at), "age_days": (now - last_at).days,
        "total": str(total), "locked": str(locked), "reserved": str(reserved), "due": str(due),
        "due_later": str(owed(account, False)), "due_without_account": str(owed(None, True)),
        "spendable": None if why else str(total - locked - reserved - due),
        "checks": _flows(cut, key, series, bool(supported), scale), "reasons": explain(why, REASONS),
    }


def _series(rows: list[Balance], scale: Mapping[str, int]) -> list[tuple[datetime, set[tuple[int, int, int]]]]:
    """Distinct (total, locked, reserved) by moment. More than one at a moment is a conflict."""
    out: dict[datetime, set[tuple[int, int, int]]] = defaultdict(set)
    for b in rows:
        up = 10 ** (scale[b.total.asset] - b.total.decimals)
        out[parse_time(b.at, "at")].add((b.total.units * up, int(b.locked) * up, int(b.reserved) * up))
    return sorted(out.items())


def _flows(cut: Cut, key: tuple[str, str, str], series: list[tuple[datetime, set[tuple[int, int, int]]]],
           supported: bool, scale: Mapping[str, int]) -> list[dict[str, Any]]:
    """Opening plus money in less money out, against closing, between each two balances."""
    if len(series) < 2:
        return [{"state": "not_checkable", "reasons": explain(["no_earlier_balance"], REASONS)}]
    out = []
    for (start, first), (end, second) in zip(series, series[1:]):
        came, went, why = _moved(cut, key, start, end, scale)
        if not supported:
            why.add("claimed_balance")
        if len(first) > 1 or len(second) > 1:
            why.add("conflicting_balances")
        opening, closing = min(first)[0], min(second)[0]
        gap = closing - (opening + came - went)
        out.append({
            "from": iso(start), "to": iso(end), "opening": str(opening), "in": str(came), "out": str(went),
            "closing": str(closing), "difference": None if why else str(gap),
            "state": "not_checkable" if why else "difference" if gap else "reconciled",
            "reasons": explain(why, REASONS)})
    return out


def _moved(cut: Cut, key: tuple[str, str, str], start: datetime, end: datetime,
           scale: Mapping[str, int]) -> tuple[int, int, set[str]]:
    pool, account, asset = key
    came, went, why = 0, 0, set()
    for line in cut.lines:
        row = line.record
        when = line.at if pool else parse_time(row.at, "at")  # credit goes when used, money when paid
        if row.money.asset != asset or not start < when <= end:
            continue
        units = atomic(row.money, scale)
        if pool:
            if row.credit_pool != pool or row.stage not in ("incurred", "settled"):
                continue
            came, went = (came + units, went) if row.line_kind == "prepay" else (came, went + units)
        else:
            if row.stage not in ("collected", "settled") or (row.line_kind == "cost" and row.credit_pool):
                continue
            if row.line_kind == "hire" and _may_receive(cut, str(row.supplier), account):
                why.add("internal_receipt")
            if row.account_ref is None:
                why.add("line_without_account")
                continue
            if row.account_ref != account:
                continue
            if row.line_kind == "transfer":
                why.add("transfer_direction")
            came, went = (came + units, went) if row.line_kind in _IN else (came, went + units)
        if not line.proven:
            why.add("claimed_lines")
    if any(q["period"] in _touched(cut, start, end) for q in cut.quarantined):
        why.add("quarantined_lines")
    return came, went, why


def _may_receive(cut: Cut, supplier: str, account: str) -> bool:
    """Whether a payment to ``supplier`` could have landed here. A hire names only the paying account."""
    if supplier not in cut.mandates:
        return False
    linked = {link.account_ref for link in cut.account_links if link.mandate == supplier}
    return not linked or account in linked


def _touched(cut: Cut, start: datetime, end: datetime) -> range:
    """Period indexes between two moments, with -1 before the cut and one past its end."""
    return range(sum(b <= start for b in cut.bounds) - 1, sum(b <= end for b in cut.bounds))


# ------------------------------------------------------------------ pace

def runway(cut: Cut, *, at: Any) -> list[dict[str, Any]]:
    """Days left for each asset and each credit pool at the pace of the finished periods.

    Pace is what was paid or is owed, less sales and sponsor money received.
    Seed money and debt are one-time and never slow it. Payments between this
    tenant's own permissions cancel. ``without_sponsor`` reads the same money
    with sponsor receipts gone and sponsor-paid costs added. ``without_largest_payer``
    takes out the customer who paid the most, and ``dearer_compute`` adds half
    again to model and compute costs.

    All accounts of an asset are read together. That does not mean money in one
    account may be spent for another.
    """
    now, scale = parse_time(at, "at"), places(cut)
    done = sum(b <= now for b in cut.bounds[1:])
    days = (cut.bounds[done] - cut.bounds[0]).days
    gaps = set() if done else {"no_finished_period"}
    for what, code in (("bills_complete", "missing_costs"), ("receipts_complete", "missing_receipts")):
        if not all(covered_by(cut, m, i, what) for m in cut.mandates for i in range(done)):
            gaps.add(code)
    if any(0 <= q["period"] < done for q in cut.quarantined):
        gaps.add("quarantined_lines")

    rows = liquidity(cut, at=now)
    inside = insiders(cut, cut.mandates)
    burns: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    received: dict[str, Counter[str]] = defaultdict(Counter)
    known_lines = cut.by_operation()
    claimed: set[tuple[str, str]] = set()
    for line in cut.lines:
        row, units = line.record, atomic(line.record.money, scale)
        pool = row.credit_pool if row.line_kind == "cost" else None
        moved = _burn(cut, line, units, inside)
        # A bill belongs to the day it arose. Paying it later must not change the pace that was seen.
        if moved is None or not cut.bounds[0] <= line.at < cut.bounds[done]:
            continue
        key = (pool or "", row.money.asset)
        now_pace, no_sponsor = moved
        dearer = units * COMPUTE_RISE // 100 if row.line_kind == "cost" and row.category in COMPUTE else 0
        burns[key]["pace"] += now_pace
        burns[key]["without_sponsor"] += no_sponsor
        burns[key]["dearer_compute"] += now_pace + (dearer if now_pace else 0)
        sale = known_lines.get(row.original or "") if row.line_kind == "refund" else line
        if sale and sale.record.line_kind == "sale":
            received[row.money.asset][str(sale.record.payer)] -= now_pace
        if not line.proven:
            claimed.add(key)

    for asset, payers in received.items():
        payer, paid = max(payers.items(), key=lambda x: (x[1], x[0]))
        if paid > 0:
            burns[("", asset)]["largest_payer_paid"] = paid
    out = []
    for asset in sorted({r["asset"] for r in rows if r["kind"] == "money"} | {a for p, a in burns if not p}):
        mine = [r for r in rows if r["kind"] == "money" and r["asset"] == asset]
        known = bool(mine) and all(r["spendable"] is not None for r in mine)
        left = sum(int(r["spendable"]) for r in mine) - int(mine[0]["due_without_account"]) if known else None
        why = gaps | (set() if known else {"unknown_balance" if mine else "no_balance"})
        out.append({"kind": "money", "asset": asset, "credit_pool": None, "decimals": scale[asset],
                    "as_of": min((r["as_of"] for r in mine), default=None),
                    **_days(left, burns[("", asset)], days, why | _claims(("", asset), claimed))})
    ledger = {(p["credit_pool"], p["asset"]): p for p in credit_pools(cut, at=now)}
    reported = defaultdict(list)
    for r in rows:
        if r["kind"] == "service_credit":
            reported[(r["credit_pool"], r["asset"])].append(r)
    for key in sorted(ledger.keys() | reported.keys()):
        # One provider balance beats our own sum. Several would be the same credit seen twice.
        said = reported[key][0] if len(reported[key]) == 1 and reported[key][0]["spendable"] is not None else None
        sums = ledger.get(key)
        left = int(said["spendable"]) if said else (
            int(sums["unused"]) if sums and sums["overdrawn"] is not None else None)
        why = (gaps - {"missing_receipts"}) | (set() if left is not None else {"unknown_balance"})
        out.append({"kind": "service_credit", "asset": key[1], "credit_pool": key[0], "decimals": scale[key[1]],
                    "as_of": said["as_of"] if said else iso(now),
                    **_days(left, burns[key], days, why | _claims(key, claimed))})
    return out


def _claims(key: tuple[str, str], claimed: set[tuple[str, str]]) -> set[str]:
    return {"claimed_lines"} if key in claimed else set()


def _burn(cut: Cut, line: CutLine, units: int, inside: frozenset[str]) -> Optional[tuple[int, int]]:
    """What one line adds to the pace: as it happened, and with every sponsor gone. None when it is not money."""
    row = line.record
    if row.stage in ("denied", "promised", "estimated") or (row.line_kind == "hire" and row.supplier in cut.mandates):
        return None
    if row.line_kind == "subsidy":
        return -units, 0
    if row.line_kind == "sale":
        return (-units, -units) if row.stage == "collected" else None
    if row.line_kind not in _OUT:
        return None
    from_credit = row.line_kind == "cost" and row.credit_pool  # whoever bought the credit, it is used up the same
    sponsored = row.paid_by is not None and row.paid_by not in inside and not from_credit
    return (0 if sponsored else units), units


def _days(left: Optional[int], burn: Mapping[str, int], days: int, why: set[str]) -> dict[str, Any]:
    def read(pace: int) -> tuple[str, Optional[int]]:
        if left is not None and left <= 0:
            return "nothing_left", 0
        if why or left is None:
            return "unknown", None
        return ("not_burning", None) if pace <= 0 else ("burning", left * days // pace)

    def case(pace: int) -> dict[str, Any]:
        state, count = read(pace)
        return {"burn": str(pace), "state": state, "days_left": count}

    pace = burn.get("pace", 0)
    state, count = read(pace)
    return {"left": None if left is None else str(left), "burn": {"amount": str(pace), "days": days},
            "state": state, "days_left": count,
            "without_sponsor": case(burn.get("without_sponsor", 0)),
            "without_largest_payer": case(pace + burn.get("largest_payer_paid", 0)),
            "dearer_compute": {**case(burn.get("dearer_compute", 0)), "rise_percent": COMPUTE_RISE},
            "label": PACE, "reasons": explain(why, REASONS)}


__all__ = ["COMPUTE_RISE", "Book", "PACE", "REASONS", "budgets", "chain_of", "in_asset", "liquidity", "runway"]
