"""Provider-neutral, read-only MCP feeds. Transport and credentials stay with the caller."""
from __future__ import annotations

import hashlib
import json
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, AsyncIterator, Callable, Mapping

MCP_OBSERVATIONS_PATH = "/v1/observability/mcp/observations"

# Reported phases. An authorization is not a capture, and a capture is not a settlement.
STAGES = (
    "requested", "quoted", "approved", "denied", "submitted", "pending", "partially_filled",
    "filled", "confirmed", "settled", "failed", "expired", "cancelled", "reversed", "removed",
    "authorized", "captured", "voided", "refunded", "disputed", "dispute_won", "charged_back",
)
# Set by a sync audit to inspect source structure. It never receives mapped output.
row_observer: ContextVar[Callable[[list], None] | None] = ContextVar("aether_row_observer", default=None)


def _read(obj: Any, path: str) -> Any:
    """Resolve an explicit JSON Pointer. No expressions, templates or wildcard traversal."""
    if not path:
        return obj
    if not path.startswith("/"):
        raise ValueError("expected a JSON Pointer")
    for raw in path[1:].split("/"):
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, dict) and key in obj:
            obj = obj[key]
        elif isinstance(obj, list) and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(obj):
            obj = obj[int(key)]
        else:
            raise ValueError(f"missing field at {path}")
    return obj


def _key(value: Any) -> str:
    if type(value) not in (str, int) or not str(value).strip() or len(str(value)) > 512:
        raise ValueError("expected a nonempty string or integer key")
    return str(value)


def _number(value: Any, *, approximate: bool) -> str:
    if approximate and type(value) is float:
        value = str(value)
    if type(value) not in (str, int, Decimal):
        raise ValueError("use decimal strings or integers for exact metrics")
    text = str(value)
    if len(text) > 96 or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?", text):
        raise ValueError("invalid decimal metric")
    return text


def _timestamp(value: Any) -> str:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{10}([0-9]{3})?", value):
        value = int(value)
    if isinstance(value, Decimal) and value.is_finite() and 10**9 <= value < 10**10:
        seconds = int(value)
        dt = datetime.fromtimestamp(seconds, timezone.utc).replace(microsecond=int((value - seconds) * 10**6))
    elif isinstance(value, str):
        # Dune can return SQL timestamps with an explicit UTC suffix.
        if value.endswith(" UTC"):
            value = value[:-4] + "+00:00"
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    elif type(value) is int:
        seconds, ms = divmod(value, 1000) if value >= 10**12 else (value, 0)
        dt = datetime.fromtimestamp(seconds, timezone.utc).replace(microsecond=ms * 1000)
    else:
        raise ValueError("expected ISO time or Unix seconds/milliseconds")
    if dt.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return dt.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class MCPFeed:
    provider: str
    integration_id: str
    server_name: str
    tool_name: str
    category: str
    activity: str
    rows: str
    id_paths: list[str]
    timestamp: str
    metrics: dict[str, str]
    dimensions: dict[str, str] = field(default_factory=dict)
    shape: str = "list"
    instrument_path: str | None = None
    instruments: dict[str, str] = field(default_factory=dict)
    subject_path: str | None = None
    role_paths: dict[str, str] = field(default_factory=dict)
    stage_path: str | None = None
    stages: dict[str, str] = field(default_factory=dict)
    prior_path: str | None = None
    max_age_seconds: int | None = None
    public_sample: bool = False
    approximate: bool = False
    next_cursor: str | None = None
    cursor_arg: str | None = None
    correlation_namespace: str | None = None
    correlation_paths: list[str] = field(default_factory=list)
    metric_units: dict[str, str] = field(default_factory=dict)
    basis: str = "source_reported"
    subject_alias: str | None = None
    # Use only for a reader whose contract guarantees completed fills on every row.
    fills_only: bool = False
    metric_unit_paths: dict[str, str] = field(default_factory=dict)
    unit_aliases: dict[str, str] = field(default_factory=dict)
    # Metrics a source may omit or return as null. Absence is never reported as zero.
    optional_metrics: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if (not isinstance(self.optional_metrics, list) or len(set(self.optional_metrics)) != len(self.optional_metrics)
                or set(self.optional_metrics) - self.metrics.keys()):
            raise ValueError("optional metrics must name mapped metrics")
        if type(self.fills_only) is not bool or (self.fills_only and (
            self.activity != "fill" or self.stage_path is not None or self.public_sample
        )):
            raise ValueError("fills_only requires a private fill reader without stage mapping")
        if (self.metric_units.keys() & self.metric_unit_paths.keys()
                or bool(self.metric_unit_paths) != bool(self.unit_aliases)
                or any(not isinstance(path, str) or not path.startswith("/") for path in self.metric_unit_paths.values())
                or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}", code)
                       for code in self.unit_aliases.values())):
            raise ValueError("configure distinct unit paths and approved unit aliases")
        if (self.metric_units.keys() | self.metric_unit_paths.keys()) - self.metrics.keys():
            raise ValueError("unit without a metric")
        if self.basis not in {"source_reported", "user_declared", "inferred"}:
            raise ValueError("invalid evidence basis")
        if bool(self.correlation_namespace) != bool(self.correlation_paths) or len(self.correlation_paths) > 12:
            raise ValueError("configure both correlation namespace and paths")
        if self.correlation_paths and self.public_sample:
            raise ValueError("public context cannot identify an account event")
        if self.shape not in ("list", "object", "values") or not 1 <= len(self.id_paths) <= 12:
            raise ValueError("invalid row shape or missing stable identity")
        if bool(self.next_cursor) != bool(self.cursor_arg):
            raise ValueError("configure both cursor fields")
        if (self.instrument_path is not None) != bool(self.instruments):
            raise ValueError("instrument lookup requires a local mapping")
        if type(self.public_sample) is not bool or type(self.approximate) is not bool:
            raise ValueError("sample and precision options must be booleans")
        if self.approximate and not self.public_sample:
            raise ValueError("float conversion is only available for public samples")
        if (self.stage_path is not None) != bool(self.stages):
            raise ValueError("stage lookup requires a local mapping")
        if self.role_paths.keys() - {"requester", "approver", "operator", "payer", "payee", "wallet", "principal"}:
            raise ValueError("unknown participant role")
        if self.subject_alias is not None:
            if not isinstance(self.subject_alias, str) or not self.subject_alias.strip() or self.subject_path is not None:
                raise ValueError("choose one nonempty subject alias or a per-row path")
        if self.public_sample and (self.subject_path is not None or self.subject_alias is not None
                                   or self.role_paths or self.prior_path is not None):
            raise ValueError("public samples cannot carry subjects")
        if not self.metrics and not (self.stage_path and self.role_paths):
            raise ValueError("expected metrics or a participant event with a stage")
        if len(self.metrics) > 24 or self.dimensions.keys() - {"rail", "network", "instrument", "currency"}:
            raise ValueError("invalid metrics or dimensions")

    def _metrics(self, row: dict) -> dict[str, str]:
        values = {}
        for name, path in self.metrics.items():
            if name in self.optional_metrics:
                try:
                    raw = _read(row, path)
                except ValueError:
                    continue
                if raw is None or raw == "":
                    continue
            else:
                raw = _read(row, path)
            values[name] = _number(raw, approximate=self.approximate)
        return values

    def map_page(
        self, data: Any, *, tenant_id: str, subjects: Mapping[str, dict[str, str]] | None = None,
        channel: str = "mcp", prior_ids: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Validate a complete page before yielding any observations from it."""
        rows = _read(data, self.rows)
        if self.shape == "object":
            rows = [rows]
        elif self.shape == "values":
            if not isinstance(rows, dict):
                raise ValueError("expected an object keyed by record ID")
            rows = list(rows.values())
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ValueError("expected a page of up to 1000 records")
        if observer := row_observer.get():
            observer(rows)
        page = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("expected an object record")
            identity = [_key(_read(row, path)) for path in self.id_paths]
            dimensions = dict(self.dimensions)
            if self.instrument_path is not None:
                symbol = _key(_read(row, self.instrument_path))
                if symbol not in self.instruments:
                    raise ValueError("unmapped instrument")
                dimensions["instrument"] = self.instruments[symbol]
            observation = {
                "tenant_id": tenant_id, "provider": self.provider,
                "integration_id": self.integration_id, "server_name": self.server_name,
                "tool_name": self.tool_name, "category": self.category, "activity": self.activity,
                "record_id": hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest(),
                "observed_at": _timestamp(_read(row, self.timestamp)),
                "dimensions": dimensions, "public_sample": self.public_sample,
                "metrics": self._metrics(row),
            }
            if not observation["metrics"] and not (self.stage_path and self.role_paths):
                raise ValueError("no mapped metric is present")
            if self.correlation_paths:
                refs = [self.correlation_namespace, *[_key(_read(row, path)) for path in self.correlation_paths]]
                observation["correlation_id"] = hashlib.sha256(json.dumps(refs, separators=(",", ":")).encode()).hexdigest()
            present = observation["metrics"]
            units = {metric: unit for metric, unit in self.metric_units.items() if metric in present}
            for metric, path in self.metric_unit_paths.items():
                if metric not in present:
                    continue
                code = _key(_read(row, path))
                if code not in self.unit_aliases:
                    raise ValueError("unmapped metric unit")
                units[metric] = self.unit_aliases[code]
            if units:
                observation["metric_units"] = units
            if self.fills_only:
                observation["stage"] = "filled"
            if self.basis != "source_reported":
                observation["basis"] = self.basis
            if self.approximate:
                observation["approximate"] = True
            observation["channel"] = channel
            if self.max_age_seconds is not None:
                observation["max_age_seconds"] = self.max_age_seconds
            if self.stage_path is not None:
                stage = _key(_read(row, self.stage_path))
                if stage not in self.stages:
                    raise ValueError("unmapped stage")
                observation["stage"] = self.stages[stage]
            if self.prior_path is not None:
                prior = _key(_read(row, self.prior_path))
                if not prior_ids or prior not in prior_ids:
                    raise ValueError("unmapped prior observation")
                observation["prior_observation_id"] = prior_ids[prior]

            def resolve(ref: str) -> dict[str, str]:
                if not subjects or ref not in subjects:
                    raise ValueError("unmapped subject")
                return dict(subjects[ref])

            if self.subject_path is not None:
                observation["subject"] = resolve(_key(_read(row, self.subject_path)))
            elif self.subject_alias is not None:
                observation["subject"] = resolve(self.subject_alias)
            if self.role_paths:
                observation["participants"] = {role: resolve(_key(_read(row, path))) for role, path in self.role_paths.items()}
            page.append(observation)
        return page


def _page(result: Any) -> Any:
    if result.isError:
        raise ValueError("MCP tool returned an error")
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    if len(result.content) != 1 or result.content[0].type != "text":
        raise ValueError("expected structuredContent or one JSON text block")
    return json.loads(result.content[0].text, parse_float=Decimal)


async def pull_mcp(
    session: Any, feed: MCPFeed, *, tenant_id: str, arguments: dict[str, Any],
    subjects: Mapping[str, dict[str, str]] | None = None, max_pages: int = 10,
    reviewed_unannotated: bool = False, prior_ids: Mapping[str, str] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Use an initialized MCP ClientSession and a locally approved read tool."""
    if not 1 <= max_pages <= 100:
        raise ValueError("max_pages must be in 1..100")
    cursor = None
    for _ in range(20):
        listing = await session.list_tools(cursor=cursor)
        tool = next((t for t in listing.tools if t.name == feed.tool_name), None)
        if tool is not None:
            break
        cursor = listing.nextCursor
        if not cursor:
            raise ValueError("configured tool not found")
    else:
        raise ValueError("MCP tool discovery limit reached")
    annotations = tool.annotations
    read_only = getattr(annotations, "readOnlyHint", None)
    if (read_only is False or getattr(annotations, "destructiveHint", False)
            or (read_only is not True and not reviewed_unannotated)):
        raise ValueError("tool must be reviewed and read-only")

    args = dict(arguments)
    seen = set()
    if feed.cursor_arg and feed.cursor_arg in args:
        seen.add(_key(args[feed.cursor_arg]))
    for _ in range(max_pages):
        data = _page(await session.call_tool(feed.tool_name, arguments=args.copy()))
        for observation in feed.map_page(data, tenant_id=tenant_id, subjects=subjects, prior_ids=prior_ids):
            yield observation
        if not feed.next_cursor or not feed.cursor_arg:
            return
        token = _read(data, feed.next_cursor)
        if token is None or token == "":
            return
        key = _key(token)
        if key in seen:
            raise ValueError("repeated page cursor")
        seen.add(key)
        args[feed.cursor_arg] = token
    raise ValueError("page limit reached with more records available")
