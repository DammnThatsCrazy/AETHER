"""From a signal to a person: the review of it, and the alert that tells the workspace (EC-10).

A review says who is looking at a signal and how it ended. It decides nothing
about money, and no figure reads it. A repeated charge on one order is also a
payment exception, so its review opens a Work Evidence case.

An alert names what is affected, the records, what is missing and the next
step. It names no person and no account, because an alert cannot be erased the
way a record can. It appears once, only inside Aether.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import quote

from ..contracts import instant_key, parse_time

SYSTEM = "aether_reviews"
CATEGORY = "agent-economics"
RECENT = timedelta(days=7)  # an older finding was there before anyone asked to be told
MOST = 20  # alerts written for one tenant in one run; one more says how many are left
OUTCOMES: dict[str, str] = {
    "explained": "There was an ordinary explanation.",
    "records_fixed": "The records were wrong and have been put right.",
    "loss_confirmed": "Money or control was lost.",
}
CASE_CLASS = {"possible_duplicate_charge": "duplicate_charge"}  # signals that are also a payment exception
_URGENT = frozenset({"looser_rules", "action_after_revocation", "limit_breach"})
_SUBJECT = (("operation", "Payment"), ("order", "Order"), ("mandate", "Permission"), ("source_system", "Source"))


def attach(signals: Iterable[Mapping[str, Any]], reviews: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Each signal with its review, and the reviews whose signal is no longer raised."""
    of = {r["record_id"]: r for r in reviews}
    shown = [{**s, "case": _case(of.pop(s["signal_id"], None))} for s in signals]
    left = sorted(of.values(), key=lambda r: (instant_key(r["opened_at"]), r["record_id"]), reverse=True)
    return {"signals": shown, "settled": [
        {"signal_id": r["record_id"], "kind": r["signal_kind"], **{k: r.get(k) for k in ("operation", "order", "mandate")},
         "case": _case(r)} for r in left]}


def _case(review: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    if review is None:
        return None
    return {**{k: review.get(k) for k in ("state", "opened_at", "opened_by", "outcome", "closed_at", "case_id")},
            "text": OUTCOMES.get(review.get("outcome") or "", "Someone is looking at this.")}


def opened(signal: Mapping[str, Any], *, by: str, at: str) -> dict[str, Any]:
    case = signal["order"] and signal["kind"] in CASE_CLASS
    return {k: v for k, v in {
        "kind": "review", "record_id": signal["signal_id"], "source_system": SYSTEM, "source_ref": signal["signal_id"],
        "verification": "provider_reported", "signal_kind": signal["kind"], "state": "open", "opened_at": at,
        "opened_by": by, "case_id": f"review:{signal['signal_id']}" if case else None,
        **{k: signal[k] for k in ("operation", "order", "mandate")}}.items() if v is not None}


def alerts(signals: Iterable[Mapping[str, Any]], *, recorded: Mapping[tuple[str, str], str],
           reviewed: Iterable[str], quiet: timedelta, now: datetime) -> list[dict[str, Any]]:
    """The alerts that these signals call for: recent ones that nobody has reviewed yet, newest first.

    ``recorded`` says when each record arrived. A signal counts as new from the
    moment the records could show it, however old the event itself is.
    """
    seen, found = set(reviewed), []
    for s in signals:
        at = parse_time(s["first_seen"], "first_seen")
        arrived = [parse_time(recorded[e["kind"], e["record_id"]], "recorded_at") for e in s["evidence"]
                   if (e["kind"], e["record_id"]) in recorded]
        shown_at = max([at, *arrived]) if s["evidence"] else at + quiet
        if s["signal_id"] not in seen and now - shown_at <= RECENT:
            found.append((shown_at, s))
    found.sort(key=lambda x: (x[0], x[1]["signal_id"]), reverse=True)
    out = [_alert(s) for _, s in found[:MOST]]
    if len(found) > MOST:
        left = len(found) - MOST
        out.append({"key": f"{CATEGORY}:more:{now:%Y-%m-%d}", "severity": "P3", "title": "More to look at in agent economics",
                    "body": f"{left} more findings have no alert of their own.", "evidence": [], "unknown": "",
                    "link": "/agent-economics?tab=signals"})
    return out


def _alert(s: Mapping[str, Any]) -> dict[str, Any]:
    about = ". ".join(f"{label}: {s[k]}" for k, label in _SUBJECT if s[k])
    missing = " ".join(s["missing"])
    return {"key": f"{CATEGORY}:{s['signal_id']}", "severity": "P2" if s["kind"] in _URGENT else "P3",
            "title": s["title"], "body": f"{about}. Missing: {missing} Next: {s['review']}", "unknown": missing,
            "evidence": [f"{e['kind']}/{e['record_id']}" for e in s["evidence"]],
            "link": f"/agent-economics?tab=signals&signal={quote(s['signal_id'], safe='')}"}


async def write(tenant_id: str, found: Iterable[Mapping[str, Any]]) -> int:
    from journeys.notification_intelligence import inbox

    return sum([await inbox.create_alert_once(
        tenant_id, alert_key=a["key"], category=CATEGORY, severity=a["severity"], title=a["title"], body=a["body"],
        link=a["link"], evidence=a["evidence"], unknown=a["unknown"], about=[f"{CATEGORY}:{e}" for e in a["evidence"]])
        for a in found])


async def forget(tenant_id: str, kind: str, record_id: str) -> int:
    """A withdrawn record takes its alerts with it."""
    from journeys.notification_intelligence import inbox

    return await inbox.forget_alerts(tenant_id, None, {f"{CATEGORY}:{kind}/{record_id}"})


__all__ = ["CASE_CLASS", "CATEGORY", "OUTCOMES", "SYSTEM", "alerts", "attach", "forget", "opened", "write"]
