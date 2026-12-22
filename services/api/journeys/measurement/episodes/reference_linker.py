"""Exact cross-domain links for episodes, from shared source events (WO-08).

Episode records carry ``journey_touchpoint_ids`` and ``journey_id`` link
fields, and the episode engine has writers for them, but no producer ever
called those writers, so Episode360 and Journey360 could not join each other.

The link this module records is exact, never inferred. One accepted source
event can be indexed by several canonical authorities at once: the episode
engine opens or extends an episode from the event's semantic observation, and
the touchpoint projector writes a touchpoint whose ``source_event_id`` is that
same event. That shared event identity *is* the canonical relation:

* episode -> touchpoint: the touchpoint's exact ``source_event_id`` is an
  event the episode was built from;
* episode -> journey: exactly one current journey version records that
  touchpoint id. Zero or several candidates link nothing.

No subject, time-window, campaign-label or attribution join is ever used. The
two writes arrive asynchronously in either order, so the link is attempted from
both sides: when the episode records an event (:func:`link_episode_source_event`)
and when a journey version is compiled (:func:`link_journey_version_episodes`).
A small tenant-scoped index (source event -> episode) makes the second side an
exact lookup. Every step is best-effort: a failure never fails ingestion or
journey compilation, and a skipped link leaves the episode exactly as before.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from repositories.repos import BaseRepository
from graph.operational_intelligence.models import EvidenceRef
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.episodes.reference_linker")

#: Touchpoints read per source event, and journeys considered per touchpoint.
_MAX_TOUCHPOINTS_PER_EVENT = 20
#: Touchpoints of one compiled journey version scanned for episode links.
_MAX_VERSION_TOUCHPOINTS = 500
#: Episodes linked per source event (one per producer that formed one).
_MAX_EPISODES_PER_EVENT = 20


class EpisodeSourceEventIndex(BaseRepository):
    """Tenant-scoped ``source event -> episodes`` index, one row per pair.

    One event can legitimately produce several episodes: an identified page
    view joins the person's session episode and, through the semantic
    consumer, a semantic observation stream. Each one is indexed and linked.
    """

    def __init__(self) -> None:
        super().__init__("episode_source_event_index")

    @staticmethod
    def _key(tenant_id: str, source_event_id: str, episode_id: str) -> str:
        encoded = json.dumps([tenant_id, source_event_id, episode_id], separators=(",", ":"))
        return "event-episode:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    async def record(self, tenant_id: str, source_event_id: str, episode_id: str) -> str:
        """Index the (event, episode) pair; idempotent. Returns the episode id."""
        await self.insert_if_absent(self._key(tenant_id, source_event_id, episode_id), {
            "tenant_id": tenant_id, "source_event_id": source_event_id, "episode_id": episode_id,
        }, tenant_id)
        return episode_id

    async def episodes_for(self, tenant_id: str, source_event_id: str) -> list[str]:
        """Every episode indexed to this tenant event, in a stable order."""
        rows = await self.find_many(
            filters={"tenant_id": tenant_id, "source_event_id": source_event_id},
            limit=_MAX_EPISODES_PER_EVENT,
        )
        return sorted({
            row["episode_id"] for row in rows or []
            if isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("source_event_id") == source_event_id
            and isinstance(row.get("episode_id"), str)
        })


class JourneyEpisodeLinkScan(BaseRepository):
    """Per journey version: whether every recorded touchpoint was scanned.

    Written when a compiled version's touchpoints have all been checked
    against the source-event index. Together with the episode-side link at
    episode write, it makes the version's touchpoint-linked episode set
    complete: Journey360 may then report the association as complete for the
    current version (never for other episode producers or history).
    """

    def __init__(self) -> None:
        super().__init__("journey_episode_link_scans")

    @staticmethod
    def _key(tenant_id: str, journey_version_id: str) -> str:
        return f"{tenant_id}:{journey_version_id}"

    async def record(self, tenant_id: str, version: dict[str, Any], *, scanned: int, complete: bool) -> None:
        version_id = str(version.get("journey_version_id") or "")
        if not version_id:
            return
        await self.insert(self._key(tenant_id, version_id), {
            "tenant_id": tenant_id, "journey_id": str(version.get("journey_id") or ""),
            "journey_version_id": version_id, "touchpoints_scanned": scanned, "complete": complete,
        })

    async def complete_for(self, tenant_id: str, journey_id: str, journey_version_id: str) -> bool:
        row = await self.find_by_id(self._key(tenant_id, journey_version_id))
        return bool(
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("journey_id") == journey_id
            and row.get("journey_version_id") == journey_version_id
            and row.get("complete") is True
        )


def _engine(engine: Any = None) -> Any:
    if engine is not None:
        return engine
    from journeys.measurement.episodes.engine import EpisodeEngine

    return EpisodeEngine()


async def _touchpoints_for_event(tenant_id: str, source_event_id: str) -> list[dict[str, Any]]:
    from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository

    rows = await TouchpointRepository().list_by_source_event(tenant_id, source_event_id)
    return [
        row for row in (rows or [])[:_MAX_TOUCHPOINTS_PER_EVENT]
        if isinstance(row, dict)
        and row.get("tenant_id") == tenant_id
        and row.get("source_event_id") == source_event_id
        and row.get("touchpoint_id")
    ]


async def _link_event(
    tenant_id: str, episode_id: str, source_event_id: str, *, engine: Any,
) -> dict[str, int]:
    """Link one episode to the touchpoints and journey sharing this event."""
    from journeys.measurement.repositories.journey_repo import JourneyRepository

    linked = {"touchpoints": 0, "journeys": 0}
    journeys: dict[str, dict[str, Any]] = {}
    for touchpoint in await _touchpoints_for_event(tenant_id, source_event_id):
        touchpoint_id = str(touchpoint["touchpoint_id"])
        await engine.link_journey_touchpoint(tenant_id, episode_id, touchpoint_id)
        linked["touchpoints"] += 1
        for version in await JourneyRepository().find_current_by_touchpoint_id(
            tenant_id, touchpoint_id, limit=2,
        ):
            if version.get("tenant_id") == tenant_id and version.get("journey_id"):
                journeys[str(version["journey_id"])] = version
    if len(journeys) == 1:
        journey_id = next(iter(journeys))
        try:
            await engine.link_journey(
                tenant_id, episode_id, journey_id,
                evidence=EvidenceRef(id=source_event_id, type="event", source="campaign_touchpoints"),
            )
            linked["journeys"] = 1
        except ValueError:
            # Already linked to a different canonical journey: keep the first.
            metrics.increment("episode_reference_link_journey_conflict")
    elif len(journeys) > 1:
        metrics.increment("episode_reference_link_journey_ambiguous")
    return linked


async def link_episode_source_event(
    tenant_id: str, episode_id: str, source_event_id: str, *, engine: Any = None,
) -> Optional[dict[str, int]]:
    """Index an episode's source event and link what already shares it."""
    if not tenant_id or not episode_id or not source_event_id:
        return None
    try:
        await EpisodeSourceEventIndex().record(tenant_id, source_event_id, episode_id)
        return await _link_event(tenant_id, episode_id, source_event_id, engine=_engine(engine))
    except Exception as exc:  # noqa: BLE001 - linking never fails ingestion
        metrics.increment("episode_reference_link_failed", labels={"side": "episode"})
        logger.warning("episode reference link failed: %s", type(exc).__name__)
        return None


def _version_touchpoint_ids(value: Any) -> Optional[list[str]]:
    """The version's touchpoint ids, or None when the stored value is unreadable.

    A JSONB array can come back as its JSON text (the shared asyncpg pool
    installs no JSON codec), and iterating that string would scan characters,
    not ids. Decode it, and accept only a list of non-empty strings.
    """
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list):
        return None
    if not all(isinstance(item, str) and item.strip() for item in value):
        return None
    return list(value)


async def link_journey_version_episodes(
    tenant_id: str, version: dict[str, Any], *, engine: Any = None,
) -> int:
    """After a journey version is compiled, link episodes sharing its events."""
    if not tenant_id or not isinstance(version, dict) or version.get("tenant_id") != tenant_id:
        return 0
    from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository

    linked = 0
    touchpoint_ids = _version_touchpoint_ids(version.get("touchpoint_ids"))
    if touchpoint_ids is None:
        # Unreadable inventory: link nothing and record no scan, so the
        # version's episode completeness stays unknown.
        metrics.increment("episode_reference_link_unreadable_touchpoints")
        return 0
    scanned = 0
    try:
        index = EpisodeSourceEventIndex()
        repo = TouchpointRepository()
        done: set[str] = set()
        for touchpoint_id in touchpoint_ids[:_MAX_VERSION_TOUCHPOINTS]:
            scanned += 1
            touchpoint = await repo.get(tenant_id, str(touchpoint_id))
            event_id = touchpoint.get("source_event_id") if isinstance(touchpoint, dict) else None
            if not event_id or event_id in done or touchpoint.get("tenant_id") != tenant_id:
                continue
            done.add(event_id)
            for episode_id in await index.episodes_for(tenant_id, str(event_id)):
                result = await _link_event(tenant_id, episode_id, str(event_id), engine=_engine(engine))
                linked += result["touchpoints"]
    except Exception as exc:  # noqa: BLE001 - linking never fails compilation
        metrics.increment("episode_reference_link_failed", labels={"side": "journey"})
        logger.warning("journey episode link failed: %s", type(exc).__name__)
        return linked
    try:
        await JourneyEpisodeLinkScan().record(
            tenant_id, version, scanned=scanned,
            complete=len(touchpoint_ids) <= _MAX_VERSION_TOUCHPOINTS,
        )
    except Exception as exc:  # noqa: BLE001 - a missing scan only keeps completeness unknown
        logger.warning("journey episode link scan record failed: %s", type(exc).__name__)
    return linked


__all__ = [
    "EpisodeSourceEventIndex",
    "JourneyEpisodeLinkScan",
    "link_episode_source_event",
    "link_journey_version_episodes",
]
