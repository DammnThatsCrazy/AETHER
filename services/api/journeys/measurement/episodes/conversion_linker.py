"""Exact episode links for paid commerce conversions (WO-08).

Episode360's ``conversion_events`` and ``attribution_links`` slots read typed
links that no producer wrote: an episode's ``outcome_ids`` and the
``episode_attribution_link`` authority records. The link this module records is
exact, never inferred:

* a paid order's canonical conversion carries the accepted source events of
  the SDK activity rows its own commerce reference names (the activity rows'
  ``source_event_id``, from the commerce operation evidence);
* each such source event is indexed to exactly one session episode
  (:class:`EpisodeSourceEventIndex`, written when the episode recorded it).

For every episode reached that way, the conversion becomes one outcome-truth
row scoped to that episode (``conversion:<id>:episode:<episode_id>``, the same
observed purchase as the buyer's row) and the episode records the outcome id.
Attribution credits are then linked from both sides: when the outcome is
written (an active run may already exist) and when an attribution run
completes. The authority writer re-validates every hop, so a stale or partial
chain links nothing. Every step is best-effort and never fails ingestion.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from repositories.repos import BaseRepository
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.episodes.conversion_linker")

#: Source events read per conversion, and episodes linked per conversion.
_MAX_SOURCE_EVENTS = 50
_MAX_EPISODES = 10
EPISODE_CONVERSION_DEFINITION = "purchase_conversion"


class EpisodeConversionOutcomeIndex(BaseRepository):
    """Tenant-scoped ``conversion -> [(episode, outcome)]`` index."""

    def __init__(self) -> None:
        super().__init__("episode_conversion_outcome_index")

    @staticmethod
    def _key(tenant_id: str, conversion_id: str) -> str:
        return f"{tenant_id}:{conversion_id}"

    async def record(self, tenant_id: str, conversion_id: str, links: list[dict[str, str]]) -> None:
        await self.insert(self._key(tenant_id, conversion_id), {
            "tenant_id": tenant_id, "conversion_id": conversion_id,
            "links": sorted(links, key=lambda link: link["episode_id"]),
        })

    async def links_for(self, tenant_id: str, conversion_id: str) -> list[dict[str, str]]:
        row = await self.find_by_id(self._key(tenant_id, conversion_id))
        if not (
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("conversion_id") == conversion_id
        ):
            return []
        return [
            link for link in row.get("links") or []
            if isinstance(link, dict) and link.get("episode_id") and link.get("outcome_id")
        ]


def _engine(engine: Any = None) -> Any:
    if engine is not None:
        return engine
    from journeys.measurement.episodes.engine import EpisodeEngine

    return EpisodeEngine()


def episode_outcome_id(conversion_id: str, episode_id: str) -> str:
    return f"conversion:{conversion_id}:episode:{episode_id}"


async def link_conversion_episodes(
    tenant_id: str,
    buyer_outcome: Any,
    conversion_id: str,
    source_event_ids: Iterable[str],
    *,
    engine: Any = None,
) -> list[dict[str, str]]:
    """Scope the buyer's observed purchase to each session episode it names."""
    from journeys.measurement.episodes.reference_linker import EpisodeSourceEventIndex
    from journeys.measurement.outcome.truth_recorder import persist_outcome_truth
    from shared.backend_interpretation.primitives import OutcomeContextRef

    if not tenant_id or not conversion_id or buyer_outcome is None:
        return []
    try:
        index = EpisodeSourceEventIndex()
        episodes: list[str] = []
        unique_events = list(dict.fromkeys(a for a in source_event_ids if a))
        if len(unique_events) > _MAX_SOURCE_EVENTS:
            metrics.increment("episode_conversion_link_skipped", labels={"reason": "source_events"})
            return []
        for event_id in unique_events:
            # Every episode the event produced (a session episode and, for an
            # identified event, its semantic observation stream).
            for episode_id in await index.episodes_for(tenant_id, str(event_id)):
                if episode_id not in episodes:
                    episodes.append(episode_id)
        if not episodes or len(episodes) > _MAX_EPISODES:
            return []
        engine = _engine(engine)
        links: list[dict[str, str]] = []
        for episode_id in episodes:
            record = buyer_outcome.model_copy(update={
                "outcome_id": episode_outcome_id(conversion_id, episode_id),
                "definition_ref": EPISODE_CONVERSION_DEFINITION,
                "subject": OutcomeContextRef(kind="episode", id=episode_id),
            })
            if await persist_outcome_truth(record, register_correlation=False) is None:
                return []  # outcome truth disabled or blocked: link nothing
            await engine.link_outcome(tenant_id, episode_id, record.outcome_id)
            links.append({"episode_id": episode_id, "outcome_id": record.outcome_id})
        await EpisodeConversionOutcomeIndex().record(tenant_id, conversion_id, links)
        await link_conversion_attribution(tenant_id, conversion_id, engine=engine)
        return links
    except Exception as exc:  # noqa: BLE001 - linking never fails the producer
        metrics.increment("episode_conversion_link_failed", labels={"side": "outcome"})
        logger.warning("episode conversion link failed: %s", type(exc).__name__)
        return []


async def link_conversion_attribution(
    tenant_id: str,
    conversion_id: str,
    *,
    run: Optional[dict[str, Any]] = None,
    engine: Any = None,
) -> int:
    """Link the active run's credits to every episode outcome of this conversion."""
    if not tenant_id or not conversion_id:
        return 0
    linked = 0
    try:
        links = await EpisodeConversionOutcomeIndex().links_for(tenant_id, conversion_id)
        if not links:
            return 0
        from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository

        repo = AttributionRunRepository()
        if run is None or run.get("is_active") is not True:
            run = await repo.get_active_run(tenant_id, conversion_id)
        if not isinstance(run, dict) or run.get("status") != "complete":
            return 0
        run_id = str(run.get("attribution_run_id") or "")
        credits = await repo.list_credits_for_run(tenant_id, run_id, limit=101)
        if not run_id or len(credits) > 100:
            return 0
        engine = _engine(engine)
        for link in links:
            for credit in credits:
                credit_id = credit.get("credit_id")
                if not credit_id or credit.get("conversion_id") != conversion_id:
                    continue
                try:
                    await engine.link_attribution_credit(
                        tenant_id, link["episode_id"], link["outcome_id"],
                        conversion_id, run_id, str(credit_id),
                    )
                    linked += 1
                except ValueError as exc:
                    # The writer re-validates every hop; a failed hop links nothing.
                    metrics.increment(
                        "episode_attribution_link_rejected", labels={"reason": str(exc)[:64]},
                    )
    except Exception as exc:  # noqa: BLE001 - linking never fails attribution
        metrics.increment("episode_conversion_link_failed", labels={"side": "attribution"})
        logger.warning("episode attribution link failed: %s", type(exc).__name__)
    return linked


__all__ = [
    "EpisodeConversionOutcomeIndex",
    "episode_outcome_id",
    "link_conversion_attribution",
    "link_conversion_episodes",
]
