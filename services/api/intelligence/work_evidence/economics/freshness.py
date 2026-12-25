"""Which results rest on a source that has gone quiet (EC-10).

A source that sent nothing for a while may have stopped, or may have had
nothing to say. Nobody can tell which from the silence, so every result that
rests on it is marked, with the last moment when all of its sources were
still reporting. Only sources of money and work count here: a permission or a
role is a standing fact and is not expected to repeat.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional, Sequence

from ..contracts import iso, parse_time

FLOWS = frozenset({"line", "engagement", "coverage", "commitment", "balance", "route_leg"})
_NAMES = ("mandate", "buyer", "supplier")


class Freshness:
    """Built once for a reading, then asked about any set of permissions."""

    def __init__(self, bodies: Iterable[Mapping[str, Any]], feeds: Mapping[str, Mapping[str, Any]],
                 bounds: Sequence[datetime]) -> None:
        self.feeds, self.bounds = feeds, bounds
        self.of: dict[str, set[str]] = defaultdict(set)
        self.every: set[str] = set()
        for held in bodies:
            if held["kind"] in FLOWS:
                self.every.add(held["source_system"])
                for name in _NAMES:
                    if held.get(name):
                        self.of[held[name]].add(held["source_system"])

    def read(self, keys: Optional[Iterable[str]] = None) -> dict[str, Any]:
        """The state of everything, or of what rests on the permissions in ``keys``."""
        systems = self.every if keys is None else set().union(*(self.of.get(k, set()) for k in keys))
        last = {s: parse_time(self.feeds[s]["last_seen"], "last_seen") for s in systems
                if s in self.feeds and not self.feeds[s]["healthy"]}
        since = min(last.values(), default=None)
        if since is None:
            return {"state": "current", "since": None, "sources": [], "periods": [], "text": None}
        names = ", ".join(sorted(last))
        return {
            "state": "out_of_date", "since": iso(since),
            "sources": [{"source_system": s, "last_seen": iso(at)} for s, at in sorted(last.items())],
            # A period that ended while every source still reported is not touched by the silence after it.
            "periods": [i for i, end in enumerate(self.bounds[1:]) if end > since],
            "text": f"No new record from {names} since {since:%Y-%m-%d}. It may have stopped, so anything after that "
                    "day may be incomplete.",
        }


__all__ = ["FLOWS", "Freshness"]
