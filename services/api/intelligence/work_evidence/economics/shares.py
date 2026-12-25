"""Orders that two customers of Aether agree to look at together (EC-10).

Neither reads the other's records. They agree on named orders under a
reference they both know, and each sees the other's side of those orders:
dates, acceptance, units and what was paid. No person, account, cost, margin,
permission or payment id is on it.

Each side keeps its own agreement among its own records, and a look needs both
to stand at that moment. Nothing is copied, so when either side ends it, the
other has nothing left to open.

1. One side offers and gets a code, shown once, to hand over itself.
2. The other reads the offer with the code and answers it with its own order ids.
3. The first side sees who answered and confirms. A code in the wrong hands opens nothing.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Any, Mapping, Optional

from ..contracts import iso, parse_time, sha256_digest
from .contracts import Engagement
from .engine import Cut
from .orders import OrderMoney, asset_rows, order_money

SYSTEM = "aether_shares"
CODE_LASTS = timedelta(days=7)
LONGEST = timedelta(days=366)
SOON = timedelta(days=7)
STATES: dict[str, str] = {
    "offered": "The code has not been used yet.",
    "confirm": "They answered. Confirm that it is them, and you both see the orders.",
    "waiting": "Waiting for them to confirm that it is you.",
    "open": "You both see each other's side of these orders.",
    "ended": "You ended it. Neither side sees the other's orders any more.",
    "ended_by_them": "It is no longer open on their side.",
    "expired": "Its time is over.",
}


# No name is in these: an alert cannot be erased the way a record can.
_ALERTS: dict[str, tuple[str, str]] = {
    "answered": ("Someone answered your shared orders", "Check who it is. Nothing opens until you confirm."),
    "open": ("Shared orders are open", "The other company confirmed. You can both look at the orders now."),
    "ended": ("Shared orders were ended", "The other company ended it. Neither side sees the other's orders any more."),
    "soon": ("Shared orders end within a week", "Agree on new ones if you both still need them."),
}


def alert(share_id: str, what: str) -> dict[str, Any]:
    title, body = _ALERTS[what]
    return {"key": f"agent-economics:{share_id}:{what}", "severity": "P2" if what == "answered" else "P3", "title": title,
            "body": body, "unknown": "", "evidence": [f"share/{share_id}"], "link": "/agent-economics?tab=shared"}


def new_code(tenant_id: str, share_id: str) -> tuple[str, str]:
    """The code to hand over, and the digest to keep. The code itself is never stored."""
    secret = secrets.token_urlsafe(32)
    raw = json.dumps([tenant_id, share_id, secret], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("="), sha256_digest(secret)


def read_code(code: str) -> Optional[tuple[str, str, str]]:
    try:
        parts = json.loads(base64.urlsafe_b64decode(code.strip() + "=" * (-len(code.strip()) % 4)))
    except (ValueError, binascii.Error):
        return None
    return tuple(parts) if isinstance(parts, list) and len(parts) == 3 and all(isinstance(p, str) for p in parts) else None


def opens(offer: Optional[Mapping[str, Any]], secret: str, now: datetime) -> bool:
    return bool(offer and status(offer, None, now) == "offered"
                and hmac.compare_digest(offer["code_digest"], sha256_digest(secret)))


def status(own: Mapping[str, Any], peer: Optional[Mapping[str, Any]], now: datetime) -> str:
    """Where it stands for the side that holds ``own``. ``peer`` is the other side's agreement, if it names this one."""
    if own["state"] == "ended":
        return "ended"
    if parse_time(own["until"], "until") <= now:
        return "expired"
    if own["state"] == "offered":
        return "offered" if now < parse_time(own["opened_at"], "opened_at") + CODE_LASTS else "expired"
    if peer is None or peer["state"] == "ended":
        return "ended_by_them"
    if own["state"] == "answered":
        return "confirm"
    return "open" if peer["state"] == "active" else "waiting"


def shown(own: Mapping[str, Any], state: str, peer: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """The other side's name is read from its own half each time. A copy would outlive an erasure there."""
    name = peer["own_name"] if peer and own.get("peer") else None
    name = None if name and name.startswith("erased:") else name
    return {"share_id": own["record_id"], "state": state, "text": STATES[state], "their_name": name,
            **{k: own.get(k) for k in ("own_name", "purpose", "until", "orders", "opened_at", "opened_by", "ended_at")}}


# ------------------------------------------------------------------ one side of one order

def sides(cut: Cut, orders: Mapping[str, str]) -> dict[str, Optional[dict[str, Any]]]:
    """This tenant's side of each shared order, by reference. ``None`` where it has no such order now."""
    money = order_money(cut)
    return {ref: _side(cut, cut.engagements[key], money.get(key) or OrderMoney()) if key in cut.engagements else None
            for ref, key in orders.items()}


def _side(cut: Cut, e: Engagement, money: OrderMoney) -> dict[str, Any]:
    """Every field is named here on purpose: a new field on an order must not start to travel by itself."""
    buys, sells = e.buyer in cut.mandates, e.supplier in cut.mandates
    paid: Counter[tuple[str, int]] = Counter(money.assets["paid"])
    paid.subtract(money.assets["refunded"])
    return {
        "role": "both" if buys and sells else "buyer" if buys else "seller" if sells else "neither",
        "ordered_at": e.ordered_at, "due_at": e.due_at, "delivered_at": e.delivered_at,
        "acceptance": e.acceptance, "accepted_at": e.accepted_at,
        "ordered_units": e.ordered_units, "delivered_units": e.delivered_units,
        "verification": e.verification, "basis": e.basis,
        "paid": None if money.unplaced else asset_rows(paid),
        "claimed": asset_rows(money.assets["claimed_paid"]),
        "billed": asset_rows(money.assets["billed"]),
    }


def _day(value: Optional[str]) -> Optional[str]:
    return iso(parse_time(value, "at"))[:10] if value else None


def _amounts(rows: Optional[list[dict[str, Any]]]) -> Optional[dict[str, Fraction]]:
    """Totals by asset. The two sides may write one asset with different decimals."""
    if not rows:
        return None
    out: dict[str, Fraction] = Counter()  # type: ignore[assignment]
    for r in rows:
        out[r["asset"]] += Fraction(int(r["amount"]), 10 ** r["decimals"])
    return dict(out)


_CHECKS = (("paid", "Money paid", lambda s: _amounts(s["paid"])), ("ordered", "Day ordered", lambda s: _day(s["ordered_at"])),
           ("delivered", "Day delivered", lambda s: _day(s["delivered_at"])),
           ("acceptance", "Acceptance", lambda s: None if s["acceptance"] == "unknown" else s["acceptance"]),
           ("units", "Units delivered", lambda s: s["delivered_units"]))


def compare(mine: Optional[Mapping[str, Any]], theirs: Optional[Mapping[str, Any]]) -> list[dict[str, str]]:
    """What the two sides say about one order. A difference is a question for both, and says nothing about who is right."""
    if mine is None or theirs is None:
        return []
    out = []
    if {mine["role"], theirs["role"]} != {"buyer", "seller"}:
        out.append({"what": "role", "label": "Who buys and who sells", "state": "different"})
    for what, label, read in _CHECKS:
        a, b = read(mine), read(theirs)
        if a is not None or b is not None:
            out.append({"what": what, "label": label, "state": "same" if a == b else "only_you" if b is None
                        else "only_them" if a is None else "different"})
    return out


__all__ = ["CODE_LASTS", "LONGEST", "SOON", "STATES", "SYSTEM", "alert", "compare", "new_code", "opens", "read_code", "shown", "sides", "status"]
