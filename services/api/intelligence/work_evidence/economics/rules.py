"""Whether an agent's spending rules got looser (EC-03).

The new rules are compared with the ones on record before them: an earlier
revision of the same permission, or an earlier permission under the same
``grant_id``. A change that cannot be shown to be at least as tight counts as
looser. A looser rule can be meant, so it is a reason to look and no more.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from ..contracts import instant_key, iso, parse_time
from .contracts import SUPPORTED, Mandate, Money, parse_record

_AMOUNTS = (("total", "cap", "whole limit"), ("per_purchase", "per_purchase", "limit for one purchase"))
_LISTS = (("payee", "allowed_payees", "approved payees"), ("network", "allowed_networks", "approved networks"))


def shown(money: Money) -> str:
    """The exact amount in its own asset, worked out on digits."""
    whole = str(money.units).rjust(money.decimals + 1, "0")
    text = f"{whole[:-money.decimals]}.{whole[-money.decimals:]}" if money.decimals else whole
    if money.decimals > 2:
        head, _, tail = text.partition(".")
        text = f"{head}.{tail.rstrip('0').ljust(2, '0')}"
    return f"{text} {money.asset}"


def looser(old: Mandate, new: Mandate) -> dict[str, str]:
    """Each rule that ``new`` does not keep at least as tight as ``old``, with a sentence."""
    out: dict[str, str] = {}
    for code, name, label in _AMOUNTS:
        was, now = getattr(old, name), getattr(new, name)
        if was and (now is None or now.asset != was.asset or now.exact > was.exact):
            out[code] = _changed(label, shown(was), shown(now) if now else None)
    if old.per_period and old.period_days:
        now, days = new.per_period, new.period_days or 1
        # In one old period the new rule may start this many times.
        times = -(-old.period_days // days)
        if now is None or now.asset != old.per_period.asset or now.exact * times > old.per_period.exact:
            out["per_period"] = _changed("limit per period", f"{shown(old.per_period)} in {old.period_days} days",
                                         f"{shown(now)} in {days} days" if now else None)
    for code, name, label in _LISTS:
        listed, now_listed = getattr(old, name), getattr(new, name)
        if listed and now_listed is None:
            out[code] = f"The list of {label} was removed."
        elif listed and set(now_listed) - set(listed):
            out[code] = f"The list of {label} has {len(set(now_listed) - set(listed))} more."
    if old.approvals_needed and (new.approvals_needed or 0) < old.approvals_needed:
        out["approvals"] = f"A payment needed {old.approvals_needed} approvals and now needs {new.approvals_needed or 0}."
    if old.revoked_at and (not new.revoked_at or instant_key(new.revoked_at) > instant_key(old.revoked_at)):
        out["restored"] = "The permission had been revoked and is open again."
    if old.parent_mandate and new.parent_mandate != old.parent_mandate:
        out["parent"] = "It no longer sits under the same permission, so that one's limits stopped applying."
    return out


def _changed(label: str, was: str, now: Optional[str]) -> str:
    return f"The {label} went from {was} to {now}." if now else f"The {label} of {was} was removed."


def rule_changes(rows: Iterable[Mapping[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """Every loosening still in effect at ``now`` on a permission still in force.

    ``rows`` are stored revisions. Claimed ones are left out on both sides: a
    claim neither sets a rule nor changes one.
    """
    rows = [r for r in rows if r["kind"] == "mandate"]
    gone = {r["key"] for r in rows if r["state"] != "active"}
    held: dict[str, list[tuple[Mapping[str, Any], Mandate]]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: int(r["revision"])):
        if r["key"] in gone or not r.get("body") or instant_key(r["recorded_at"]) > now:
            continue
        record = parse_record(r["body"])
        if record.verification in SUPPORTED:
            held[r["key"]].append((r, record))
    out = []
    for steps in held.values():
        current = steps[-1][1]
        if not _in_force(current, now):
            continue
        for (_, old), (row, new) in zip(steps, steps[1:], strict=False):
            still = looser(old, current)  # a change since undone needs no review
            found = {code: text for code, text in looser(old, new).items() if code in still}
            if found:
                out.append(_change(old, new, found, row["recorded_at"], f"{row['key']}|{row['revision']}"))
    out += _successors([steps[-1][1] for steps in held.values()], now)
    return sorted(out, key=lambda c: (instant_key(c["at"]), c["key"]))


def _successors(mandates: Iterable[Mandate], now: datetime) -> list[dict[str, Any]]:
    under: dict[tuple[str, str], list[Mandate]] = defaultdict(list)
    for m in mandates:
        if m.grant_id:
            under[m.grant_id, m.actor_ref].append(m)
    out = []
    for group in under.values():
        group.sort(key=lambda m: (parse_time(m.valid_from, "from"), m.record_id))
        for old, new in zip(group, group[1:], strict=False):
            if parse_time(old.valid_from, "from") == parse_time(new.valid_from, "from") or not _in_force(new, now):
                continue
            # A new permission after a revoked one is a new start, so only its rules are compared.
            found = {k: v for k, v in looser(old, new).items() if k != "restored"}
            if found:
                out.append(_change(old, new, found, new.valid_from, f"{old.record_id}|{new.record_id}"))
    return out


def _in_force(m: Mandate, now: datetime) -> bool:
    return parse_time(m.valid_from, "from") <= now and all(
        now < parse_time(t, "end") for t in (m.valid_to, m.revoked_at) if t)


def _change(old: Mandate, new: Mandate, found: Mapping[str, str], at: str, key: str) -> dict[str, Any]:
    return {"mandate": new.record_id, "before": old.record_id, "actor_ref": new.actor_ref, "at": iso(parse_time(at, "at")),
            "key": key, "rules": list(found), "texts": list(found.values()), "source_system": new.source_system,
            "version_before": old.policy_version, "version": new.policy_version,
            "new_version": new.policy_version is not None and new.policy_version != old.policy_version}


__all__ = ["looser", "rule_changes", "shown"]
