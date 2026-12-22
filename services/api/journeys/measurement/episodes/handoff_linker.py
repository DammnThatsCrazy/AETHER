"""Exact agent-handoff links between agent episodes and canonical executions.

An agent episode and a canonical AgentExecution are linked only when the
execution's verified ``triggered_by_event_id`` is a source event of that
episode (tenant-scoped ``source event -> episodes`` index). The link is tried
from both sides: when an execution is recorded with a trigger, and when an
episode is written for a source event. The authority writer re-validates the
agent, the event and the delegation grant; a candidate that does not match
exactly writes nothing. Linking never fails ingestion.
"""

from __future__ import annotations

from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.episodes.handoff_linker")

#: Executions considered per source event.
_MAX_EXECUTIONS_PER_EVENT = 20


def _writer(writer: Any = None) -> Any:
    if writer is not None:
        return writer
    from journeys.measurement.episodes.related_authorities import EpisodeJourneyAuthorityWriter

    return EpisodeJourneyAuthorityWriter()


async def _link(writer: Any, tenant_id: str, episode_id: str, execution_id: str) -> bool:
    try:
        await writer.link_agent_handoff(
            tenant_id=tenant_id, episode_id=episode_id, execution_id=execution_id,
        )
    except ValueError:
        return False
    metrics.increment("episode_agent_handoff_linked")
    return True


async def link_execution_episodes(
    tenant_id: str, execution: dict[str, Any], *, writer: Any = None,
) -> int:
    """After an execution is recorded, link the agent episodes of its trigger event."""
    execution_id = execution.get("execution_id") if isinstance(execution, dict) else None
    trigger = execution.get("triggered_by_event_id") if isinstance(execution, dict) else None
    if not (tenant_id and isinstance(execution_id, str) and isinstance(trigger, str)):
        return 0
    if execution.get("tenant_id") != tenant_id or not execution.get("delegation_id"):
        return 0
    try:
        from journeys.measurement.episodes.reference_linker import EpisodeSourceEventIndex

        episode_ids = await EpisodeSourceEventIndex().episodes_for(tenant_id, trigger)
        active = _writer(writer)
        return sum([await _link(active, tenant_id, episode_id, execution_id) for episode_id in episode_ids])
    except Exception as exc:  # noqa: BLE001 - linking never fails ingestion
        metrics.increment("episode_agent_handoff_link_failed", labels={"side": "execution"})
        logger.warning("agent handoff link failed: %s", type(exc).__name__)
        return 0


async def link_episode_executions(
    tenant_id: str, episode_id: str, source_event_id: Optional[str], *, writer: Any = None,
) -> int:
    """After an episode is written for a source event, link executions it triggered."""
    if not (tenant_id and episode_id and source_event_id):
        return 0
    try:
        from repositories.repos import AgentExecutionRepository

        rows = await AgentExecutionRepository().find_many(
            {"tenant_id": tenant_id, "triggered_by_event_id": source_event_id},
            limit=_MAX_EXECUTIONS_PER_EVENT,
        )
        execution_ids = sorted({
            row["execution_id"] for row in rows or []
            if isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("triggered_by_event_id") == source_event_id
            and isinstance(row.get("execution_id"), str)
        })
        active = _writer(writer)
        return sum([await _link(active, tenant_id, episode_id, execution_id) for execution_id in execution_ids])
    except Exception as exc:  # noqa: BLE001 - linking never fails ingestion
        metrics.increment("episode_agent_handoff_link_failed", labels={"side": "episode"})
        logger.warning("agent handoff link failed: %s", type(exc).__name__)
        return 0
