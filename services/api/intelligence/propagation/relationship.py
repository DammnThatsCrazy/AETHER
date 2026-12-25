"""One relationship before, during and after: what the recipient did when the source moved.

The periods have the same length, so their counts compare, and the people are the same in all of
them. An opportunity is a first entry by the source; a response is the recipient's first entry in the
same instrument inside the exposure window. This describes timing. It scores nothing, changes no
relationship, and never says that one entry caused the other.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from intelligence.propagation.contracts import AdoptionEvent, ExposureRef, PropagationQuery
from intelligence.propagation.engine import _parse

#: Below this many opportunities a rate says more about chance than about the relationship.
MIN_OPPORTUNITIES = 5


def _in_force(exposure: ExposureRef, start: datetime, end: datetime) -> bool:
    began, ended = _parse(exposure.observed_at), _parse(exposure.valid_to)
    return began is not None and began < end and (ended is None or ended > start)


def _rate(period: dict[str, Any]) -> Optional[float]:
    return period["responses"] / period["opportunities"] if period["opportunities"] >= MIN_OPPORTUNITIES else None


def compare_relationship(query: PropagationQuery, adoptions: Iterable[AdoptionEvent], exposures: Iterable[ExposureRef],
                         population: Iterable[str], *, source: str, recipient: str, days: float,
                         limitations: Iterable[str] = ()) -> dict[str, Any]:
    first_day, last_day = _parse(query.window_start), _parse(query.window_end)
    if first_day is None or last_day is None or last_day <= first_day:
        raise ValueError("window_start/window_end must be ISO instants with start < end")
    if days <= 0 or source == recipient:
        raise ValueError("days must be positive and the two members different")
    members = set(population)
    known = [e for e in exposures if e.tenant_id == query.tenant_id and e.channel in set(query.channels)]
    between = [e for e in known if (e.from_subject, e.to_subject) == (source, recipient)]
    timed = sorted((e for e in between if _parse(e.observed_at)), key=lambda e: (_parse(e.observed_at), e.exposure_id))
    out: dict[str, Any] = {
        "source": source, "recipient": recipient, "days": days, "state": "unknown", "cohort": len(members),
        "periods": [], "change": None, "reach": None, "evidence": [],
        "claim": "association_only", "reasons": sorted({*limitations, *(["relationship_time_unknown"] if len(timed) < len(between) else [])}),
    }
    # The graph is read as it is today. What began after the period asked for must not take its place.
    timed = [e for e in timed if _parse(e.observed_at) < last_day]
    out["evidence"] = sorted({ref for e in timed for ref in e.evidence_refs})
    if not timed:
        out["reasons"] = sorted({*out["reasons"], "no_relationship_on_record"})
        return out
    # Overlapping records are one stretch; a gap between two stretches is a relationship that ended and came back.
    stretches: list[tuple[datetime, Optional[datetime]]] = []
    for e in timed:
        began, ended = _parse(e.observed_at), _parse(e.valid_to)
        if stretches and (stretches[-1][1] is None or began <= stretches[-1][1]):
            last = stretches[-1][1]
            stretches[-1] = (stretches[-1][0], None if last is None or ended is None else max(last, ended))
        else:
            stretches.append((began, ended))
    began, ended = stretches[-1]
    if ended is not None and ended > last_day:
        ended = None                    # not over yet at that time
    length = timedelta(days=days)
    wanted = [("before", began - length, began), ("during", began, min(began + length, ended or began + length))]
    if ended is not None:
        wanted.append(("after", ended, ended + length))

    entries = [a for a in adoptions if a.tenant_id == query.tenant_id and _parse(a.adopted_at)]
    of = {who: {a.instrument_key: _parse(a.adopted_at) for a in entries if a.subject_id == who} for who in (source, recipient)}
    window = timedelta(seconds=query.exposure_window_seconds)

    def answered(asker: str, other: str, start: datetime, end: datetime) -> tuple[int, list[int]]:
        asked = {key: at for key, at in of[asker].items() if start <= at < end}
        lags = [int((of[other][key] - at).total_seconds()) for key, at in asked.items()
                if key in of[other] and timedelta(0) < of[other][key] - at <= window]
        return len(asked), lags

    reasons = set(out["reasons"])
    for name, start, end in wanted:
        opportunities, lags = answered(source, recipient, start, end)
        back, back_lags = answered(recipient, source, start, end)
        whole = first_day <= start and end + window <= last_day and end - start == length
        if not whole:
            reasons.add(f"{name}_period_is_partial")
        period = {
            "name": name, "start": start.isoformat(), "end": end.isoformat(), "whole": whole,
            "opportunities": opportunities, "responses": len(lags),
            "median_lag_seconds": int(statistics.median(lags)) if lags else None,
            "opportunities_back": back, "responses_back": len(back_lags),
            "entries_of_recipient": sum(start <= at < end for at in of[recipient].values()),
            "others_seen": len({e.from_subject for e in known if e.to_subject == recipient and e.from_subject != source
                                and _in_force(e, start, end)}),
        }
        out["periods"].append({**period, "response_rate": _rate(period)})
    by_name = {p["name"]: p for p in out["periods"]}
    before, during = by_name["before"], by_name["during"]
    if before["response_rate"] is None or during["response_rate"] is None:
        reasons.add("too_few_opportunities")
    elif before["whole"] and during["whole"]:
        out["change"] = round(during["response_rate"] - before["response_rate"], 6)
    if ended is not None:
        out["state"] = "ended"
    elif len(stretches) > 1:
        out["state"] = "reactivated"
    elif began >= first_day:
        out["state"] = "new"
    elif not any(at >= last_day - length for at in of[source].values()):
        out["state"] = "dormant"
    else:
        out["state"] = "unchanged"

    def audience(who: str) -> set[str]:
        return {e.to_subject for e in known if e.from_subject == who and _in_force(e, during_from, during_to)} - {source, recipient}

    _, during_from, during_to = wanted[1]
    a, b = audience(source), audience(recipient)
    if (a | b) - members:
        reasons.add("some_contacts_are_not_linked_members")
    a, b = a & members, b & members
    out["reach"] = {"source": len(a), "recipient": len(b), "both": len(a & b), "together": len(a | b), "only_through_recipient": len(b - a)}
    out["reasons"] = sorted(reasons)
    return out


__all__ = ["MIN_OPPORTUNITIES", "compare_relationship"]
