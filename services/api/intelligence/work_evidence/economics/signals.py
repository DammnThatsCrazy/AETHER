"""Nine things worth a person's review (report only).

A signal names the operation or account, the records behind it, what is
missing and the next step. It is never a verdict: each one can have an ordinary
explanation. When a feed is down, silence proves nothing, so the signal is
about the feed and not about the supplier.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from ..contracts import iso, parse_time, sha256_digest
from .accounts import changes, mandate_state
from .contracts import SUPPORTED, Engagement, Mandate
from .engine import Cut, CutLine, orders_of
from .limits import limits
from .rules import rule_changes

# kind → title, next step
KINDS: dict[str, tuple[str, str]] = {
    "changed_payee": ("The payee changed",
                      "Compare the old and new payee. Check that the seller confirmed the new one."),
    "wider_authority": ("An account has a new signer or wider authority",
                        "Compare recipients, networks, limits and approvers with the earlier rules."),
    "looser_rules": ("An agent's spending rules got looser",
                     "Compare payees, networks, limits and approvals with the earlier rules, and ask who approved it."),
    "action_after_revocation": ("An action came after its permission ended",
                                "Compare the decision time with the execution time, and ask the principal to review."),
    "possible_duplicate_charge": ("Two charges may cover one purchase",
                                  "Compare both charges with the contract."),
    "paid_not_delivered": ("Paid, and no delivery is recorded",
                           "Ask the supplier for a delivery record, then open a reconciliation case."),
    "unexplained_income": ("Money came in with no matching job",
                           "Leave it unclassified. Look for an internal transfer, a refund, an incentive or a related "
                           "payer before calling it earnings."),
    "limit_breach": ("A purchase went past a recorded limit",
                     "Compare the purchase with the rule in force that day, and ask the provider why it was signed."),
    "coverage_loss": ("Evidence has stopped or cannot be checked",
                      "Treat affected results as out of date. Restore the source, then rebuild from the last good "
                      "point."),
}
_SPEND = frozenset({"cost", "hire", "transfer", "prepay", "refund"})
_CHARGE = frozenset({"cost", "hire", "sale"})
_FINAL = frozenset({"collected", "settled"})
_CHANGE_PROOF = {"changed_payee": frozenset({"provider_record", "registry_entry", "onchain_policy"}),
                 "wider_authority": frozenset({"provider_record", "onchain_policy"})}


def _signal(kind: str, first_seen: datetime, summary: str, evidence: Iterable[tuple[str, str]],
            missing: Iterable[str], *, state: str = "review", key: str = "", **subject: Any) -> dict[str, Any]:
    """``key`` tells two signals about one subject apart. It is a record id, a rule or a time, never a person."""
    title, step = KINDS[kind]
    named = [subject.get(k) for k in ("operation", "order", "mandate", "source_system")]
    return {
        # No account or actor goes into the id: a hash of one would let an erased name be guessed.
        "signal_id": "sig_" + sha256_digest([kind, named, key])[7:31], "kind": kind, "state": state, "title": title, "summary": summary,
        **{k: subject.get(k) for k in ("operation", "account_ref", "network", "order", "mandate", "source_system")},
        "evidence": [{"kind": k, "record_id": r} for k, r in sorted(set(evidence))],
        "missing": list(missing), "review": step, "first_seen": iso(first_seen),
    }


def signals(cut: Cut, *, now: datetime,
            feeds: Optional[Mapping[str, Mapping[str, Any]]] = None,
            history: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Every signal that the records support at ``now``, oldest first.

    ``history`` holds every stored revision. The cut knows only the latest, so a
    changed rule cannot be seen without it.

    ``feeds`` maps a source system to ``{"healthy": bool, "last_seen": time}``. A
    source that is not listed counts as unknown, never as healthy.
    """
    feeds = feeds or {}
    lines = [x for x in cut.lines if x.proven and x.at <= now and x.record.stage != "denied"]
    out = [*_role_changes(cut, now), *_looser(history, now), *_after_revocation(cut, lines), *_duplicates(lines),
           *_undelivered(cut, lines, now, feeds), *_unexplained(cut, lines),
           *_breaches(cut, now), *_coverage(cut, now, feeds)]
    return sorted(out, key=lambda s: (parse_time(s["first_seen"], "first_seen"), s["kind"],
                                      [str(s[k]) for k in ("operation", "account_ref", "order", "mandate",
                                                           "source_system")], str(s["evidence"])))


def _role_changes(cut: Cut, now: datetime) -> list[dict[str, Any]]:
    out = []
    for change in changes(cut):
        kind = {"new_payee": "changed_payee", "new_signer": "wider_authority",
                "wider_authority": "wider_authority"}.get(change["label"])
        at = parse_time(change["at"], "at")
        if (kind is None or at > now or change["verification"] not in SUPPORTED
                or change["proof"] not in _CHANGE_PROOF[kind]):
            continue
        earlier = [p for p in change["previous"] if p["verification"] in SUPPORTED]
        if kind == "changed_payee" and not earlier:
            continue  # a first payee replaces nobody
        who = change["actor_ref"] or "Someone not named"
        if kind == "changed_payee":
            summary, missing = f"{who} became a payee of this account.", ["Whether the seller confirmed the new payee."]
        else:
            summary = f"{who} gained the role {change['role'].replace('_', ' ')} on this account."
            missing = ["Who approved the change."]
        if any(p["still_in_force"] for p in earlier):
            missing.append("Whether the earlier holder was meant to keep the role.")
        out.append(_signal(kind, at, summary, [("account_link", change["record_id"]),
                                               *(("account_link", p["record_id"]) for p in earlier)], missing,
                           account_ref=change["account_ref"], network=change["network"], mandate=change["mandate"],
                           key=change["record_id"]))
    return out


def _looser(history: Iterable[Mapping[str, Any]], now: datetime) -> list[dict[str, Any]]:
    out = []
    for change in rule_changes(history, now=now):
        missing = ["Who approved the change."]
        if not change["new_version"]:
            missing.append("A new rule version. " + (f"It still says {change['version']}." if change["version"]
                                                     else "None is recorded."))
        out.append(_signal("looser_rules", parse_time(change["at"], "at"), " ".join(change["texts"]),
                           [("mandate", change["mandate"]), ("mandate", change["before"])], missing,
                           state="review" if change["new_version"] else "unexplained", mandate=change["mandate"],
                           source_system=change["source_system"], key=change["key"]))
    return out


def _revocation(cut: Cut, mandate: Mandate) -> tuple[Optional[tuple[datetime, str]], bool]:
    """The earliest revocation on the mandate or any ancestor, and whether the whole lineage is on record."""
    found: list[tuple[datetime, str]] = []
    seen: set[str] = set()
    at: Optional[Mandate] = mandate
    while at is not None and at.record_id not in seen and at.verification in SUPPORTED:
        seen.add(at.record_id)
        if at.revoked_at:
            found.append((parse_time(at.revoked_at, "revoked_at"), at.record_id))
        if at.parent_mandate is None:
            return min(found, default=None), True
        at = cut.mandates.get(at.parent_mandate)
    return min(found, default=None), False


def _order(cut: Cut, line: CutLine) -> Optional[Engagement]:
    """The first supported order the line names."""
    found = (cut.engagements.get(o) for o in orders_of(line.record))
    return next((o for o in found if o is not None and o.verification in SUPPORTED), None)


def _after_revocation(cut: Cut, lines: list[CutLine]) -> list[dict[str, Any]]:
    out = []
    for line in lines:
        row = line.record
        if row.line_kind not in _SPEND:
            continue
        revoked, whole = _revocation(cut, cut.mandates[row.mandate])
        if revoked is None or line.at <= revoked[0]:
            continue
        order = _order(cut, line)
        # A bill or a settlement can come long after the action. Only the time a cost arose, or the hire's order, dates it.
        arose = row.stage == "incurred" or line.at != line.moved_at
        acted = ((parse_time(order.ordered_at, "ordered_at") if order else None) if row.line_kind == "hire"
                 else line.at if arose else None)
        if acted is not None and acted <= revoked[0]:
            continue
        ended = f"The permission ended at {iso(revoked[0])}."
        summary = (f"{ended} The action is dated {iso(acted)}." if acted
                   else f"{ended} The payment settled after that. No record says when the action began.")
        missing = [*([] if acted else ["When the action began. It may be an earlier action that settled late."]),
                   *([] if whole else ["The full chain of permissions above this one."]),
                   "How closely the two clocks agree."]
        evidence = [*(("line", r) for r in line.reports), ("mandate", row.mandate), ("mandate", revoked[1]),
                    *([("engagement", order.record_id)] if order else [])]
        out.append(_signal("action_after_revocation", min(acted, line.at) if acted else line.at, summary, evidence,
                           missing, state="review" if acted else "pending_settlement", operation=row.operation,
                           account_ref=row.account_ref, order=row.order, mandate=row.mandate))
    return out


def _refunded(lines: list[CutLine]) -> set[str]:
    """Sales whose whole amount was returned."""
    back: dict[str, int] = defaultdict(int)
    for line in lines:
        if line.record.line_kind == "refund" and line.record.stage == "collected":
            back[str(line.record.original)] += line.record.money.units
    return {x.operation for x in lines if x.operation in back and back[x.operation] >= x.record.money.units}


def _duplicates(lines: list[CutLine]) -> list[dict[str, Any]]:
    """Distinct final charges on one order, between the same parties, for the same amount.

    The order joins them. The amount only sets aside instalments of different
    sizes, and metered usage is left out because equal readings are ordinary.
    """
    same: dict[tuple[Any, ...], list[CutLine]] = defaultdict(list)
    undone = _refunded(lines)
    for line in lines:
        row = line.record
        if (row.line_kind in _CHARGE and row.stage in _FINAL and row.order and row.quantity is None
                and line.operation not in undone):
            same[(row.order, row.line_kind, row.mandate, row.supplier or "", row.payer or "", row.category or "",
                  row.money.asset, row.money.exact)].append(line)
    out = []
    for _, group in sorted(same.items()):
        if len(group) < 2:
            continue
        first, *rest = sorted(group, key=lambda x: (x.at, x.operation))
        for line in rest:
            out.append(_signal(
                "possible_duplicate_charge", line.at,
                f"This charge has the same order, parties and amount as {first.operation}.",
                [("line", r) for x in (first, line) for r in x.reports],
                ["Whether the contract allows instalments or repeat charges."], operation=line.operation,
                account_ref=line.record.account_ref, order=line.record.order, mandate=line.record.mandate))
    return out


def _undelivered(cut: Cut, lines: list[CutLine], now: datetime,
                 feeds: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    paid: dict[str, list[CutLine]] = defaultdict(list)
    undone = _refunded(lines)
    for line in lines:
        row = line.record  # a cost on an order is what it took to fill it, not the price paid for it
        if row.line_kind in ("hire", "sale") and row.stage in _FINAL and line.moved_at <= now \
                and line.operation not in undone:
            for order in orders_of(row):
                paid[order].append(line)
    out = []
    for key, order in sorted(cut.engagements.items()):
        if key not in paid or order.verification not in SUPPORTED or order.due_at is None:
            continue
        due = parse_time(order.due_at, "due_at")
        arrived = order.delivered_at and parse_time(order.delivered_at, "delivered_at") <= now
        if due >= now or arrived or order.acceptance in ("accepted", "returned"):
            continue
        feed, line = feeds.get(order.source_system, {}), paid[key][0]
        last = feed.get("last_seen")
        # A feed that went quiet before the deadline could not have shown the delivery.
        current = feed.get("healthy") is True and bool(last) and parse_time(last, "last_seen") >= due
        evidence = [("engagement", key), *(("line", r) for x in paid[key] for r in x.reports)]
        subject: dict[str, Any] = {"operation": line.operation, "order": key, "mandate": line.record.mandate,
                   "account_ref": line.record.account_ref, "source_system": order.source_system}
        if current:
            out.append(_signal("paid_not_delivered", max(due, line.moved_at),
                               f"Delivery was due at {iso(due)}. The payment is final and no delivery is recorded.",
                               evidence, ["A delivery record from the supplier or the buyer."], **subject))
        else:
            out.append(_signal("coverage_loss", max(due, line.moved_at),
                               f"Delivery was due at {iso(due)}. The source that would report it is not known to be "
                               "working, so this may be a missing record.",
                               evidence, [f"A working feed from {order.source_system} since the deadline."], **subject))
    return out


def _unexplained(cut: Cut, lines: list[CutLine]) -> list[dict[str, Any]]:
    out = []
    for line in lines:
        row = line.record
        if row.line_kind != "sale" or row.stage != "collected" or row.task_ref or _order(cut, line):
            continue
        missing = ("A job, an invoice or an approved funding record for this payment." if not orders_of(row)
                   else "A supported record of the order that this payment names.")
        out.append(_signal("unexplained_income", line.at, "A payment arrived and no supported job explains it.",
                           [("line", r) for r in line.reports], [missing], operation=row.operation,
                           account_ref=row.account_ref, order=row.order, mandate=row.mandate))
    return out


def _breaches(cut: Cut, now: datetime) -> list[dict[str, Any]]:
    known, out = cut.by_operation(), []
    for rule in limits(cut, now=now):
        for b in rule["breaches"]:
            missing = ["The rule that the provider had in force at that moment, and any approved exception."]
            if b["rule"] == "per_period":
                missing.append("The clock the provider uses for the limit period.")
            out.append(_signal(
                "limit_breach", parse_time(b["at"], "at"), b["text"],
                [("mandate", rule["mandate"]), *(("line", r) for r in known[b["operation"]].reports)], missing,
                operation=b["operation"], mandate=rule["mandate"], network=b.get("found") if b["rule"] == "network"
                else None, key=b["rule"]))
    return out


def _coverage(cut: Cut, now: datetime, feeds: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for system, feed in sorted(feeds.items()):
        if feed.get("healthy") is True:
            continue
        last = feed.get("last_seen")
        seen = min(parse_time(last, "last_seen"), now) if last else now
        summary = (f"The feed from {system} is not healthy. It was last seen at {iso(seen)}." if last
                   else f"The feed from {system} is not healthy. No record says when it was last seen.")
        out.append(_signal("coverage_loss", seen, summary, [], [f"Everything {system} would have reported since then."],
                           source_system=system, key=iso(seen) if last else ""))
    for key, mandate in sorted(cut.mandates.items()):
        expired = mandate.credential_expires_at and parse_time(mandate.credential_expires_at, "expires")
        if not expired or expired > now or mandate.verification not in SUPPORTED:
            continue
        # Only worth a review while the mandate itself still runs.
        if mandate_state(mandate.model_copy(update={"credential_expires_at": None}), now) != "in_force":
            continue
        out.append(_signal("coverage_loss", expired, f"A credential for this mandate expired at {iso(expired)}.",
                           [("mandate", key)], ["A renewed credential, or a record that the work has ended."],
                           mandate=key, source_system=mandate.source_system, key=iso(expired)))
    return out


__all__ = ["KINDS", "signals"]
