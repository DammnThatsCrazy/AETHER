"""Person session episodes from canonical activity (WO-08).

Until now the only episode producer was the semantic consumer, which opens an
episode only for a classified semantic observation with a known subject. Web,
commerce and campaign events carry no classifiable content, so a person's own
activity never formed an episode, and Episode360 and Journey360 had nothing to
join for people.

This producer forms one episode per identified person per session from
canonical activity rows: subject ``user:<profile_id>`` (the identified SDK user
the activity names), kind ``activity_session``, one observation per source
event. When the same person's next activity names a different session, the
previous session episode is closed and a new one opens. Anonymous activity
(no ``profile_id``), activity without a session or source event, and rows for
another tenant are skipped: nothing is inferred from time windows or devices.

Each recorded event then goes through the reference linker, which links the
episode to the touchpoint and current journey that the same event produced.
Gated by the episode engine flag; failures never fail ingestion.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Optional

from repositories.repos import BaseRepository
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.episodes.session_producer")

SESSION_EPISODE_KIND = "activity_session"


class EpisodeSessionIndex(BaseRepository):
    """Tenant-scoped ``(person, session) -> episode`` index."""

    def __init__(self) -> None:
        super().__init__("episode_session_index")

    @staticmethod
    def _key(tenant_id: str, profile_id: str, session_id: str) -> str:
        # An unambiguous tuple encoding: ids may contain any delimiter, so
        # ("a:b", "c") and ("a", "b:c") must never share a key.
        encoded = json.dumps([tenant_id, profile_id, session_id], separators=(",", ":"))
        return "session:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    async def episode_for(self, tenant_id: str, profile_id: str, session_id: str) -> Optional[str]:
        row = await self.find_by_id(self._key(tenant_id, profile_id, session_id))
        if (
            isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("profile_id") == profile_id and row.get("session_id") == session_id
            and isinstance(row.get("episode_id"), str)
        ):
            return row["episode_id"]
        return None

    async def record(self, tenant_id: str, profile_id: str, session_id: str, episode_id: str) -> None:
        await self.insert_if_absent(self._key(tenant_id, profile_id, session_id), {
            "tenant_id": tenant_id, "profile_id": profile_id, "session_id": session_id,
            "episode_id": episode_id,
        }, tenant_id)


def _session_genesis(tenant_id: str, profile_id: str, session_id: str) -> str:
    """The genesis that names one person's session episode, unambiguously.

    The engine derives the episode id from ``tenant:kind:subject:kind:genesis``
    joined with ``:``. Ids may contain ``:``, so a raw session id let two
    different (person, session) pairs produce the same string. A fixed-length
    digest of the JSON-encoded tuple leaves only one way to read it.
    """
    encoded = json.dumps([tenant_id, profile_id, session_id], separators=(",", ":"))
    return "session:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class _NotThisSession(Exception):
    """The stored episode belongs to another person, kind or session."""


def _text(value: Any) -> Optional[str]:
    if isinstance(value, str) and value.strip() and len(value) <= 512:
        return value.strip()
    return None


async def _close_open_session_episodes(engine: Any, tenant_id: str, subject: Any,
                                       keep: Optional[str] = None) -> None:
    """Close every open session episode for this person except ``keep``.

    A person has at most one open session episode. Without this, reopening an
    earlier session (late activity for it) left the later one open too, and the
    engine's open-episode lookup could then hand the next new session to the
    wrong episode, mixing two sessions' evidence.
    """
    for record in await engine.store.list_for_subject(tenant_id, subject.kind, subject.id):
        if (record.tenant_id == tenant_id and record.kind == SESSION_EPISODE_KIND
                and record.status == "open" and record.episode_id != keep):
            await engine.close(tenant_id, record.episode_id)


async def record_session_activity(activity: dict[str, Any], *, engine: Any = None) -> Optional[str]:
    """Add one canonical activity to its person's session episode; returns its id."""
    from graph.operational_intelligence.models import EntityRef, EvidenceRef
    from journeys.measurement.episodes.engine import _episode_id
    from journeys.measurement.episodes.reference_linker import link_episode_source_event
    from shared.backend_interpretation.primitives import EpisodeRecord

    tenant_id = _text(activity.get("tenant_id"))
    profile_id = _text(activity.get("profile_id"))
    session_id = _text(activity.get("session_id"))
    event_id = _text(activity.get("source_event_id"))
    occurred_at = activity.get("occurred_at")
    occurred = occurred_at.isoformat() if hasattr(occurred_at, "isoformat") else _text(occurred_at)
    if not (tenant_id and profile_id and session_id and event_id and occurred):
        return None
    if engine is None:
        from journeys.measurement.episodes.engine import EpisodeEngine

        engine = EpisodeEngine()
    subject = EntityRef(kind="user", id=profile_id)
    evidence = EvidenceRef(id=event_id, type="event", source="canonical_activity")
    index = EpisodeSessionIndex()
    indexed_id = await index.episode_for(tenant_id, profile_id, session_id)
    episode_id = indexed_id or _episode_id(
        tenant_id, subject, SESSION_EPISODE_KIND,
        _session_genesis(tenant_id, profile_id, session_id),
    )
    # A person has one open session episode: close the others before this
    # one opens or reopens, so no later lookup can join the wrong session.
    await _close_open_session_episodes(engine, tenant_id, subject, keep=episode_id)

    def merge(record: Optional[EpisodeRecord]) -> EpisodeRecord:
        # Runs inside the store's atomic update and is retried when another
        # worker changed the episode first, so concurrent activity for one
        # session is merged instead of one snapshot overwriting the other.
        if record is None:
            return EpisodeRecord(
                episode_id=episode_id, tenant_id=tenant_id, subject=subject,
                kind=SESSION_EPISODE_KIND,
                title=f"{SESSION_EPISODE_KIND} episode for user:{profile_id}",
                occurred_from=occurred, occurred_to=occurred,
                journey_touchpoint_ids=[], session_id=session_id,
                source_event_id=event_id, evidence_refs=[evidence],
            )
        if (
            record.tenant_id != tenant_id or record.kind != SESSION_EPISODE_KIND
            or record.subject.kind != subject.kind or record.subject.id != profile_id
            or record.session_id not in (None, session_id)
        ):
            raise _NotThisSession()
        record.status = "open"
        record.closed_at = None
        record.session_id = session_id
        if evidence.id not in {ref.id for ref in record.evidence_refs}:
            record.evidence_refs.append(evidence)
        if record.occurred_from is None or occurred < record.occurred_from:
            record.occurred_from = occurred
        if record.occurred_to is None or occurred > record.occurred_to:
            record.occurred_to = occurred
        return record

    try:
        await engine.store.update(tenant_id, episode_id, merge)
    except _NotThisSession:
        # The episode at this id is not this person's episode for this session.
        logger.warning("session episode lookup returned another session's episode")
        return None
    if indexed_id is None:
        await index.record(tenant_id, profile_id, session_id, episode_id)
    await link_episode_source_event(tenant_id, episode_id, event_id, engine=engine)
    return episode_id


async def record_session_activities(activities: Iterable[dict[str, Any]]) -> int:
    """Best-effort: add identified activities to their session episodes."""
    from shared.backend_interpretation.flags import episode_engine_enabled

    if not episode_engine_enabled():
        return 0
    recorded = 0
    for activity in activities:
        if not isinstance(activity, dict):
            continue
        try:
            if await record_session_activity(activity):
                recorded += 1
        except Exception as exc:  # noqa: BLE001 - episodes never fail ingestion
            metrics.increment("episode_session_producer_failed")
            logger.warning("session episode write failed: %s", type(exc).__name__)
    return recorded


__all__ = ["EpisodeSessionIndex", "SESSION_EPISODE_KIND", "record_session_activities",
           "record_session_activity"]
