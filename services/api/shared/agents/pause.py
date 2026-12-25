"""Stop one part of agent attribution without stopping the rest (``AGENT_ATTRIBUTION_PAUSED``).

The value lists parts, separated by commas. ``/v1/batch`` is never one of them: events keep arriving
and are kept, and the repair passes finish what a pause held back once it ends.

* ``collection``  the correlation, origin and agent MCP writes answer 503, so the sender keeps its record;
* ``enrichment``  public model descriptions are not read; the last good ones stay;
* ``resolution``  records are saved but not joined; the correlation repair joins them afterwards;
* ``reads``       explanations, chains, origins, credits and Choice 360 answer 503;
* ``accounting``  no attribution run and no behavior pass starts; their jobs and repairs wait and catch up afterwards.
"""
from __future__ import annotations

from shared.common.common import ServiceUnavailableError
from shared.logger.logger import metrics

PARTS = ("collection", "enrichment", "resolution", "reads", "accounting")


def paused(part: str) -> bool:
    from config.settings import settings

    stopped = part in settings.agent_attribution_pause.parts
    metrics.gauge("agent_attribution_paused", stopped, labels={"part": part})  # a forgotten pause raises an alert
    return stopped


def refuse_when_paused(part: str) -> None:
    if paused(part):
        raise ServiceUnavailableError(f"Agent attribution {part}", details={"paused": part})


def reads_running() -> None:
    """FastAPI dependency for a router that only reads."""
    refuse_when_paused("reads")
