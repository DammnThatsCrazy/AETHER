"""Compare source structure across reads. Keeps mapped field types and digests, never values."""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from decimal import Decimal

from aether_agentic.mcp_feed import MCPFeed, _read, row_observer


def _type(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float, Decimal)):
        return "number"
    return {str: "string", list: "array", dict: "object"}.get(type(value), "other")


def _shape(value, path="", depth=0):
    """Structure with array positions collapsed. Bounded for hostile or very wide records."""
    if depth > 6:
        return
    if isinstance(value, dict):
        for key in list(value)[:200]:
            yield from _shape(value[key], f"{path}/{key}", depth + 1)
    elif isinstance(value, list):
        for item in value[:3]:
            yield from _shape(item, path + "/*", depth + 1)
    else:
        yield path


def mapped_paths(feed: MCPFeed) -> dict[str, bool]:
    """Every pointer the mapping reads, and whether its absence is allowed."""
    optional = {feed.metrics[name] for name in feed.optional_metrics}
    optional |= {feed.metric_unit_paths[name] for name in feed.optional_metrics if name in feed.metric_unit_paths}
    paths = [*feed.id_paths, feed.timestamp, *feed.metrics.values(), *feed.metric_unit_paths.values(),
             *feed.role_paths.values(), *feed.correlation_paths]
    paths += [p for p in (feed.instrument_path, feed.subject_path, feed.stage_path, feed.prior_path) if p is not None]
    required = {feed.metrics[name] for name in feed.metrics if name not in feed.optional_metrics}
    return {path: path in optional and path not in required for path in paths}


class SchemaProbe:
    def __init__(self, feed: MCPFeed):
        self.paths, self.types, self.fields = mapped_paths(feed), {}, set()

    def __call__(self, rows: list) -> None:
        for row in rows:
            for path, optional in self.paths.items():
                try:
                    value = _read(row, path)
                    # The mapper treats a blank optional field as absent.
                    kind = "missing" if optional and value == "" else _type(value)
                except ValueError:
                    kind = "missing"
                if kind in {"missing", "null"} and optional:
                    continue
                self.types.setdefault(path, set()).add(kind)
            if len(self.fields) < 5000:
                self.fields.update(hashlib.sha256(p.encode()).hexdigest()[:16] for p in _shape(row))

    def result(self) -> dict:
        return {"types": {path: sorted(kinds) for path, kinds in sorted(self.types.items())},
                "fields": sorted(self.fields)}


@contextmanager
def probe(feed: MCPFeed):
    watcher = SchemaProbe(feed)
    token = row_observer.set(watcher)
    try:
        yield watcher
    finally:
        row_observer.reset(token)


def compare(baseline: dict, current: dict) -> dict:
    """A mapped field that disappears or changes type is breaking. New source fields are not."""
    breaking = sorted(path for path, kinds in current["types"].items()
                      if path in baseline["types"] and set(kinds) - set(baseline["types"][path]))
    return {"breaking": breaking, "added": len(set(current["fields"]) - set(baseline["fields"]))}


def merge(baseline: dict, current: dict) -> dict:
    types = {path: sorted({*baseline["types"].get(path, []), *current["types"].get(path, [])})
             for path in {*baseline["types"], *current["types"]}}
    return {"types": types, "fields": sorted({*baseline["fields"], *current["fields"]})[:5000]}


_IDENTITY = ("provider", "integration_id", "server_name", "tool_name", "activity", "id_paths")
_MEANING = ("category", "rows", "shape", "timestamp", "metrics", "metric_units", "metric_unit_paths", "unit_aliases",
            "dimensions", "instrument_path", "instruments", "stage_path", "stages", "fills_only", "basis",
            "correlation_namespace", "correlation_paths", "optional_metrics", "approximate", "public_sample")


def mapping_version(feed: dict) -> str:
    """A stable digest of everything that gives a mapped number its meaning."""
    full = {key: getattr(MCPFeed(**feed), key) for key in (*_IDENTITY, *_MEANING)}
    return hashlib.sha256(json.dumps(full, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def _next_version(integration: str) -> str:
    match = re.fullmatch(r"(.*-v)([1-9][0-9]{0,5})", integration)
    return f"{match[1]}{int(match[2]) + 1}" if match else integration + "-v2"


def compare_plans(old: dict, new: dict) -> dict:
    """Decide whether a plan edit may keep its history or needs a new integration ID."""
    results = {}
    for name in sorted(old.keys() | new.keys()):
        if name not in old or name not in new:
            results[name] = {"state": "added" if name in new else "removed"}
            continue
        if "feed" not in old[name] or "feed" not in new[name]:
            results[name] = {"state": "unchanged" if old[name] == new[name] else "changed"}
            continue
        before, after = MCPFeed(**old[name]["feed"]), MCPFeed(**new[name]["feed"])
        identity = [key for key in _IDENTITY if getattr(before, key) != getattr(after, key)]
        meaning = [key for key in _MEANING if getattr(before, key) != getattr(after, key)]
        result = {"state": "unchanged", "from": mapping_version(old[name]["feed"]), "to": mapping_version(new[name]["feed"])}
        if identity or meaning:
            separate = before.integration_id != after.integration_id
            # Reusing the ID would submit a second meaning under identities already recorded.
            result.update(state="new_series" if separate else "needs_new_integration_id", changed=[*identity, *meaning])
            if not separate:
                result["suggested_integration_id"] = _next_version(before.integration_id)
        elif old[name] != new[name]:
            result.update(state="read_options_changed")
        results[name] = result
    return results
