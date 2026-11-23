"""Exploration temporal selection → projection ``timeRange`` (C1 temporal wiring).

``ExplorationContextV1.temporal`` (a :class:`TemporalSelection`) carries the
coordinate the user chose; ``ProjectionRequest.timeRange`` is what providers
read. Both Exploration composition paths used to build the request without the
range, so an "as of" exploration reached Temporal 360 with no instant and was
answered as known-now. This module is the single mapping:

* ``as_of``   → ``from = as_of`` (the knowledge cutoff the provider reconstructs at)
* ``compare`` → ``from = as_of`` (baseline), ``to = compare_to`` (target)
* ``window`` / ``relative`` with an instant range → ``from = start``,
  ``to = endExclusive``

A local-date range has no instants until a zone resolves it, so it maps to no
range. The provider then reports its window as unbounded rather than guessing a
zone. The selection's ``timezone`` always travels as display context, never as
graph truth.
"""

from __future__ import annotations

from typing import Any, Optional

from graph.operational_intelligence.models import TimeRangeFilter


def _instant_range(value: Any) -> tuple[Optional[str], Optional[str]]:
    if not isinstance(value, dict) or value.get("kind") != "instant":
        return None, None
    start = value.get("start")
    end = value.get("endExclusive") or value.get("end_exclusive")
    return (start if isinstance(start, str) and start else None,
            end if isinstance(end, str) and end else None)


def projection_time_range_for(context: Any) -> Optional[TimeRangeFilter]:
    """The ``timeRange`` a projection request should carry for this exploration."""
    temporal = getattr(context, "temporal", None)
    if temporal is None:
        return None
    mode = getattr(temporal, "mode", None)
    timezone = getattr(temporal, "timezone", None) or None
    start: Optional[str] = None
    end: Optional[str] = None
    if mode == "as_of":
        start = getattr(temporal, "as_of", None) or None
    elif mode == "compare":
        start = getattr(temporal, "as_of", None) or None
        end = getattr(temporal, "compare_to", None) or None
    elif mode in ("window", "relative"):
        start, end = _instant_range(getattr(temporal, "range", None))
    if start is None and end is None:
        return None
    return TimeRangeFilter.model_validate({"from": start, "to": end, "timezone": timezone})


__all__ = ["projection_time_range_for"]
