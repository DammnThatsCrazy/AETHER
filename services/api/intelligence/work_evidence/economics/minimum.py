"""The least data that keeps the answers right (EC-12).

One group of fields is left out at a time and every answer is worked out
again. An answer can be kept, lost (it now reads unknown) or wrong (it now
says something else). Lost is honest. Wrong is the reason to keep a group.

The same reading is then made with every name replaced by a token, and once
more without any trace of the records the tenant withdrew.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, Optional

from ..contracts import ContractError
from .accounts import who_acted
from .continuity import who_chose
from .contracts import PERSON_FIELDS, SUPPORTED, parse_record
from .engine import Cut, build_cut, tally
from .lenses import seller
from .limits import limits
from .store import as_records, standing

MAX_SCOPES = 60  # answers are worked out about a dozen times, so a large ledger reads this many permissions
Body = dict[str, Any]
_LINE_ORDER = ("order", "allocations", "task_ref")
_RULES = ("cap", "per_purchase", "per_period", "period_days", "allowed_payees", "allowed_networks", "approvals_needed",
          "policy_version")


def _without(kinds: Iterable[str], *fields: str) -> Callable[[Body], Optional[Body]]:
    kinds = set(kinds)
    return lambda r: {k: v for k, v in r.items() if k not in fields} if r["kind"] in kinds else r


def _drop(*kinds: str, then: Callable[[Body], Optional[Body]] = lambda r: r) -> Callable[[Body], Optional[Body]]:
    return lambda r: None if r["kind"] in kinds else then(r)


def _hide_payers(r: Body) -> Body:
    return {**r, "payer": "not_given", "relation": "unknown"} if r["kind"] == "line" and r["line_kind"] == "sale" else r


GROUPS: dict[str, tuple[str, Callable[[Body], Optional[Body]]]] = {
    "accounts": ("Wallets, accounts and balances",
                 _drop("account_link", "balance", then=_without(["line", "commitment"], "account_ref"))),
    "networks": ("The network of each payment", _drop("route_leg", then=_without(["line"], "network"))),
    "customers": ("Who each customer is", _hide_payers),
    "orders": ("Orders, deliveries and tasks", _drop("engagement", then=_without(["line"], *_LINE_ORDER))),
    "statements": ("Statements that the bills are complete", _drop("coverage")),
    "rules": ("Spending rules and limits", _without(["mandate"], *_RULES)),
    "choices": ("Who chose and approved each payment", _drop("decision")),
    "moves": ("Changes of model, host or signer", _drop("move")),
    "projects": ("Projects and deployments", _without(["mandate"], "project_ref", "deployment_ref")),
}


def answers(cut: Cut, *, now: datetime) -> dict[str, tuple[Any, bool]]:
    """Each answer the product gives, and whether it is a settled one."""
    out: dict[str, tuple[Any, bool]] = {}
    keys = sorted(cut.mandates)[:MAX_SCOPES]
    for key in keys:
        for i in cut.periods:
            t = tally(cut, [key], i)
            settled = t.coverage != "unknown"
            out[f"coverage/{key}/{i}"] = ((t.coverage, t.margin) if settled else "unknown", settled)
        for o in seller(cut, f"mandate/{key}", now=now)["orders"]:
            settled = o["state"] not in ("pending", "delivery_unknown")
            out[f"order/{o['order']}"] = ((o["state"], o["net"]) if settled else "unknown", settled)
    for line in cut.lines:
        if line.record.mandate in keys:
            who = who_acted(cut, line.operation)
            sure = who["result"] == "resolved" and "account_role" in who["basis"]
            out[f"actor/{line.operation}"] = (who["actor_ref"] if sure else "unknown", sure)
            chose = who_chose(cut, line.operation)
            out[f"choice/{line.operation}"] = ((chose["chosen_by"], chose["approval"]), chose["chosen_by"] is not None)
    for rule in limits(cut, now=now):
        broke = tuple(sorted((b["rule"], b["operation"]) for b in rule["breaches"]))
        out[f"rules/{rule['mandate']}"] = ((broke, rule["policy_version"]), True)
    for move in cut.moves:
        out[f"move/{move.record_id}"] = ((move.what, move.at), move.verification in SUPPORTED)
    for key in keys:
        m = cut.mandates[key]
        out[f"project/{key}"] = ((m.project_ref, m.deployment_ref), bool(m.project_ref or m.deployment_ref))
    return out


def minimum(rows: Iterable[Mapping[str, Any]], *, tenant: str, now: datetime, **options: Any) -> dict[str, Any]:
    """``rows`` are the stored revisions of one tenant, and ``options`` the window of ``build_cut``."""
    rows = list(rows)
    bodies = [r["body"] for r in standing(rows)]

    def read(held: Iterable[Body]) -> dict[str, tuple[Any, bool]]:
        return answers(build_cut([parse_record(b) for b in held], tenant=tenant, **options), now=now)

    full = read(bodies)
    settled = {k: v for k, (v, sure) in full.items() if sure}
    groups = []
    for code, (label, change) in GROUPS.items():
        left = [b for b in (change(dict(b)) for b in bodies) if b is not None]
        if left != bodies:
            groups.append({"group": code, "label": label, "in_use": True, **_compare(settled, read(left))})
        else:
            groups.append({"group": code, "label": label, "in_use": False, "kept": len(settled), "lost": 0, "wrong": 0})
    names = tokens(bodies)
    return {
        "answers": len(settled), "permissions_read": min(MAX_SCOPES, sum(b["kind"] == "mandate" for b in bodies)),
        "groups": groups,
        # A group that is on record and changes no answer is one the tenant could stop sending.
        "not_needed": [g["group"] for g in groups if g["in_use"] and g["kept"] == len(settled)],
        "with_tokens": {"names": len(names), **_compare(
            {k: names.get(v, v) if isinstance(v, str) else v for k, v in settled.items()},
            read(rename(b, names) for b in bodies))},
        "deletion": deletion(rows, tenant=tenant, **options),
    }


def _compare(settled: Mapping[str, Any], found: Mapping[str, tuple[Any, bool]]) -> dict[str, int]:
    def state(key: str, value: Any) -> str:
        now, sure = found.get(key, (None, False))
        return "lost" if not sure else "kept" if now == value else "wrong"

    seen = Counter(state(k, v) for k, v in settled.items())
    return {name: seen[name] for name in ("kept", "lost", "wrong")}


# ------------------------------------------------------------------ tokens and deletion

def tokens(bodies: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """One token per name. The same name gets the same token everywhere, so exact joins still work."""
    ids = {b["record_id"] for b in bodies if b["kind"] in ("mandate", "engagement")}
    named = {v for b in bodies for f in PERSON_FIELDS.get(b["kind"], ()) for v in _values(b.get(f))} - ids
    return {name: f"party-{i}" for i, name in enumerate(sorted(named), 1)}


def rename(b: Mapping[str, Any], names: Mapping[str, str]) -> Body:
    def swap(v: Any) -> Any:
        return [names.get(x, x) for x in v] if isinstance(v, list) else names.get(v, v) if isinstance(v, str) else v

    return {k: swap(v) if k in PERSON_FIELDS.get(b["kind"], ()) else v for k, v in b.items()}


def _values(value: Any) -> list[str]:
    return [] if value is None else value if isinstance(value, list) else [value]


def deletion(rows: Iterable[Mapping[str, Any]], *, tenant: str, **options: Any) -> dict[str, Any]:
    """Whether a withdrawn record is really gone: no copy of what it said, and the reading of a ledger without it."""
    rows = list(rows)
    gone = {r["key"] for r in rows if r["state"] == "withdrawn"}
    never = [r for r in rows if r["key"] not in gone]
    try:
        with_it, without = (build_cut(as_records(standing(x)), tenant=tenant, **options) for x in (rows, never))
        same = with_it == without
    except ContractError:
        same = False
    left = len({r["key"] for r in rows if r["key"] in gone and r.get("body")})
    return {"withdrawn": len(gone), "still_holding_content": left, "same_as_never_sent": same}


__all__ = ["GROUPS", "MAX_SCOPES", "answers", "deletion", "minimum", "rename", "tokens"]
