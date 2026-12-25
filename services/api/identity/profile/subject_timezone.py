"""One timezone resolution for a person, shared by every consumer.

Profile activity, notification scheduling and agent action checks all need
"what time is it for this person". Each used to work it out alone (the
dominant device zone in the heatmap, a configured default for delivery,
nothing for agents). This module is the one answer, with its evidence:

* ``device_reported``: the IANA zones the person's own devices reported on
  their sessions, weighted by event volume.
* ``residence_place``: the zone the location authority asserted for the
  person's residential place (never a network place: behind a VPN the
  network exit and the person are in different zones).

The result is ``known``, ``conflicted`` or ``unknown``. Only ``known`` may be
used to schedule anything autonomously; ``conflicted`` lists the candidates
and ``unknown`` says what is missing. Each historical event keeps the zone of
its own session (``identity.profile.session_activity``): this resolution is
the person's zone now, effective from when it was first seen.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from identity.profile.session_activity import person_event_weight, person_session_start_and_zone

#: Share of device-reported activity the leading zone needs to be the zone.
DOMINANT_SHARE = 0.6
#: Device evidence older than this reads stale.
STALE_AFTER = timedelta(days=30)
#: How far back device evidence is read.
EVIDENCE_WINDOW = timedelta(days=90)
#: Confidence given to a residence-place zone with no device evidence.
RESIDENCE_ONLY_CONFIDENCE = 0.5
RESOLVER_VERSION = "subject_timezone.v1"


@dataclass
class DeviceZoneEvidence:
    """Per zone: event-volume weight and when it was first and last seen."""

    weight: Counter = field(default_factory=Counter)
    first_seen: dict[str, datetime] = field(default_factory=dict)
    last_seen: dict[str, datetime] = field(default_factory=dict)
    available: bool = True
    truncated: bool = False
    reason: Optional[str] = None

    def add(self, zone: str, weight: int, at: datetime) -> None:
        self.weight[zone] += weight
        self.first_seen[zone] = min(at, self.first_seen.get(zone, at))
        self.last_seen[zone] = max(at, self.last_seen.get(zone, at))


@dataclass(frozen=True)
class PlaceZoneEvidence:
    zone: str
    location_id: str
    confidence: Optional[float] = None


def _valid_zone(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        ZoneInfo(value.strip())
    except Exception:  # noqa: BLE001 - unknown or malformed zone
        return None
    return value.strip()


def _offset(zone: str, now: datetime) -> Optional[timedelta]:
    return now.astimezone(ZoneInfo(zone)).utcoffset()


def device_evidence_from_sessions(rows: list[dict]) -> DeviceZoneEvidence:
    """Fold session rollups into per-zone device evidence."""
    evidence = DeviceZoneEvidence()
    for row in rows:
        # Only the person's own events say where their devices are; an agent
        # acting in the session does not, even when it reported a zone there.
        at, raw_zone = person_session_start_and_zone(row)
        zone = _valid_zone(raw_zone)
        if zone is None or at is None:
            continue
        weight = person_event_weight(row)
        if weight == 0:
            continue
        evidence.add(zone, weight, at.astimezone(timezone.utc))
    return evidence


def resolve_from_evidence(
    device: DeviceZoneEvidence,
    place: Optional[PlaceZoneEvidence],
    *,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Decide the person's zone from the two kinds of evidence."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    total = sum(device.weight.values())
    candidates: list[dict[str, Any]] = [
        {
            "zone": zone,
            "source": "device_reported",
            "share": round(weight / total, 4),
            "first_seen_at": device.first_seen[zone].isoformat(),
            "last_seen_at": device.last_seen[zone].isoformat(),
        }
        for zone, weight in sorted(device.weight.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    if place is not None:
        candidates.append({
            "zone": place.zone, "source": "residence_place", "location_id": place.location_id,
            "confidence": place.confidence,
        })
    base: dict[str, Any] = {
        "zone": None,
        "source": None,
        "confidence": None,
        "effective_from": None,
        "last_observed_at": None,
        "candidates": candidates,
        "resolver_version": RESOLVER_VERSION,
        "device_evidence": {
            "available": device.available, "truncated": device.truncated, "reason": device.reason,
            "sample_size": total,
        },
        "evaluated_at": now.isoformat(),
    }

    def known(zone: str, source: str, confidence: Optional[float], first: Optional[datetime],
              last: Optional[datetime]) -> dict[str, Any]:
        if device.truncated:
            # The read hit its bound (sessions per id, or SDK ids per person):
            # the evidence left out could hold a zone that splits or
            # contradicts this one, so a partial sample never establishes a
            # zone. ``conflicted`` needs no such care: the sample already
            # contains the disagreement.
            return {**base, "state": "unknown", "freshness": None, "reason": "device_evidence_truncated",
                    "provisional_zone": zone}
        stale = last is not None and now - last > STALE_AFTER
        return {
            **base, "state": "known", "zone": zone, "source": source, "confidence": confidence,
            "effective_from": first.isoformat() if first else None,
            "last_observed_at": last.isoformat() if last else None,
            "freshness": "stale" if stale else ("fresh" if last is not None else "not_observed"),
            "reason": None,
        }

    def conflicted(reason: str) -> dict[str, Any]:
        return {**base, "state": "conflicted", "freshness": None, "reason": reason}

    if total:
        top_zone, top_weight = max(device.weight.items(), key=lambda kv: (kv[1], kv[0]))
        share = top_weight / total
        others = [z for z in device.weight if z != top_zone and _offset(z, now) != _offset(top_zone, now)]
        if share < DOMINANT_SHARE and others:
            return conflicted("device_zones_split")
        if place is not None and _offset(place.zone, now) != _offset(top_zone, now):
            # Devices say one offset, the residence another: travel or a wrong
            # residence. Neither may be assumed.
            return conflicted("device_and_residence_disagree")
        return known(top_zone, "device_reported", round(share, 4),
                     device.first_seen[top_zone], device.last_seen[top_zone])
    if place is not None:
        return known(place.zone, "residence_place",
                     place.confidence if place.confidence is not None else RESIDENCE_ONLY_CONFIDENCE,
                     None, None)
    reason = "no_timezone_evidence" if device.available else (device.reason or "device_evidence_unavailable")
    return {**base, "state": "unknown", "freshness": None, "reason": reason}


async def _residence_place_zone(tenant_id: str, entity_id: str, now: datetime) -> Optional[PlaceZoneEvidence]:
    from graph.geo.location_basis import perspective_roles, primary_fact
    from graph.geo.location_facts import location_fact_repo
    from graph.geo.temporal_timezone import geo_temporal_timezone_authority

    residential = perspective_roles("residential")
    rows = [r for r in await location_fact_repo.active_facts_for_subject(tenant_id, "entity", entity_id)
            if r.get("role") in residential]
    fact = primary_fact(rows)
    if fact is None or not fact.get("location_id"):
        return None
    read = await geo_temporal_timezone_authority.timezone_for_location(
        tenant_id=tenant_id, subject_kind="entity", subject_id=entity_id,
        location_id=str(fact["location_id"]), as_of=now, historical=False,
    )
    # A single agreeing assertion reads "degraded" only because no freshness
    # threshold is configured; "conflicted" and "unknown" carry no zone.
    zone = _valid_zone((read.content or {}).get("timezoneId")) if read.state in {"available", "degraded"} else None
    if zone is None:
        return None
    confidence = fact.get("confidence")
    return PlaceZoneEvidence(zone=zone, location_id=str(fact["location_id"]),
                             confidence=float(confidence) if isinstance(confidence, (int, float)) else None)


async def resolve_subject_timezone(
    tenant_id: str,
    entity_id: str,
    *,
    analytics: Any = None,
    now: Optional[datetime] = None,
    resolve_user_ids: Any = None,
) -> dict[str, Any]:
    """The person's timezone now, with its evidence (see module docstring)."""
    from identity.profile.session_activity import read_entity_sessions

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if analytics is None:
        try:
            from dependencies.providers import get_cache
            from repositories.repos import AnalyticsRepository

            analytics = AnalyticsRepository(get_cache())
        except Exception:  # noqa: BLE001 - no analytics store: device evidence unavailable
            analytics = None
    read = await read_entity_sessions(analytics, tenant_id, entity_id, since=now - EVIDENCE_WINDOW,
                                      resolve_user_ids=resolve_user_ids)
    device = device_evidence_from_sessions(read.rows) if read.available else DeviceZoneEvidence()
    device.available, device.truncated, device.reason = read.available, read.truncated, read.reason
    try:
        place = await _residence_place_zone(tenant_id, entity_id, now)
    except Exception:  # noqa: BLE001 - place zone is optional evidence
        place = None
    return resolve_from_evidence(device, place, now=now)


__all__ = [
    "DOMINANT_SHARE",
    "DeviceZoneEvidence",
    "PlaceZoneEvidence",
    "RESOLVER_VERSION",
    "device_evidence_from_sessions",
    "resolve_from_evidence",
    "resolve_subject_timezone",
]
