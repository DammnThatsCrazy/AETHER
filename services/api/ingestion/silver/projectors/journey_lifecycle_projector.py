"""Silver projector for SDK journey lifecycle events.

``journey_started`` through ``journey_checkpoint`` are source-asserted marks a
tenant's own client sends about a journey it runs. Each becomes one
``silver_journey_step_facts`` row and, through the canonical activity adapter,
one activity, so the journey compiler sees the step. A ``journey_abandoned``
row records only that the client said the journey was abandoned; it never
asserts why, or that no later activity happened.
"""

from __future__ import annotations

from typing import Any

from .base import BaseProjector, ProjectionResult

JOURNEY_STEP_TABLE = "silver_journey_step_facts"

_JOURNEY_TYPES = frozenset({
    "journey_started",
    "journey_paused",
    "journey_resumed",
    "journey_continued",
    "journey_completed",
    "journey_abandoned",
    "journey_checkpoint",
})


def _label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 256 or any(ord(ch) < 32 for ch in text):
        return None
    return text


class JourneyLifecycleProjector(BaseProjector):
    handles = _JOURNEY_TYPES

    def project(self, event: dict[str, Any]) -> ProjectionResult | None:
        if event.get("type") not in self.handles:
            return None
        p = self._props(event)
        context = event.get("context") or {}
        row = self._base_row(event)
        row.update({
            "activity_type": event["type"],
            "journey_name": _label(p.get("journeyName") or p.get("journey")),
            "step_name": _label(p.get("step") or p.get("stepName")),
            "reason": _label(p.get("reason")),
            "session_id": _label(event.get("sessionId") or context.get("sessionId")),
        })
        return ProjectionResult(table=JOURNEY_STEP_TABLE, rows=[row])
