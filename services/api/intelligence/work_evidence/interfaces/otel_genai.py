"""OpenTelemetry GenAI agent spans → a work attempt, its actions and model usage.

Reads OTLP/JSON-style spans (``{"resourceSpans": [...]}`` or a plain
``{"spans": [...]}``). Only allowlisted ``gen_ai.*`` attributes and Aether's
own ``aether.*`` join attributes are kept. Prompt, response, instruction and
tool argument/result content is dropped unless the tenant opts in
(``include_content``); the count of dropped attributes is returned.

* ``invoke_agent`` / ``create_agent`` spans → the attempt (agent, model, times).
* ``execute_tool`` spans → actions; the resource is ``aether.resource`` when the
  tenant stamped it, else ``tool:<name>``.
* Token usage → a ``model`` cost in tokens, graded ``provider_reported``. Usage
  on an agent or workflow span summarizes the calls beneath it, so it counts
  only when none of them reports usage; where the two differ,
  ``summary_differs`` says so. A model call directly around another call is that
  call reported again, unless a tool ran between them or each names a response of
  its own. A span or a response sent twice counts once.

One batch is one attempt: spans from more than one trace, or invoking more
than one agent, are refused rather than attributed to whichever came first.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional

ALLOWED = frozenset({
    "gen_ai.operation.name", "gen_ai.agent.id", "gen_ai.agent.name", "gen_ai.provider.name", "gen_ai.system",
    "gen_ai.request.model", "gen_ai.response.model", "gen_ai.response.id", "gen_ai.conversation.id",
    "gen_ai.response.finish_reasons", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
    "gen_ai.usage.cache_read.input_tokens", "gen_ai.usage.cache_creation.input_tokens",
    "gen_ai.usage.reasoning.output_tokens", "gen_ai.tool.name", "gen_ai.tool.call.id",
    "gen_ai.tool.type", "error.type",
    "aether.case_id", "aether.task_ref", "aether.attempt_id", "aether.resource", "aether.action",
})
CONTENT = frozenset({
    "gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions", "gen_ai.prompt",
    "gen_ai.completion", "gen_ai.tool.call.arguments", "gen_ai.tool.call.result", "gen_ai.tool.definitions",
})
MAX_SPANS = 2000
_AGENT_OPS = ("invoke_agent", "create_agent")
_SUMMARY_OPS = (*_AGENT_OPS, "invoke_workflow")
_USAGE = ("input_tokens", "output_tokens")
#: Parts of the two above, never added to them.
_PARTS = {"cache_read_input_tokens": "cache_read.input_tokens",
          "cache_creation_input_tokens": "cache_creation.input_tokens",
          "reasoning_output_tokens": "reasoning.output_tokens"}


def _value(v: Any, depth: int = 0) -> Any:
    """Decode an OTLP AnyValue, including ``arrayValue`` and ``kvlistValue``, to plain JSON."""
    if isinstance(v, Mapping) and depth < 32:
        for key in ("stringValue", "intValue", "doubleValue", "boolValue", "bytesValue"):
            if key in v:
                return int(v[key]) if key == "intValue" else v[key]
        if "arrayValue" in v:
            items = (v.get("arrayValue") or {}).get("values") or []
            return [_value(item, depth + 1) for item in items]
        if "kvlistValue" in v:
            pairs = (v.get("kvlistValue") or {}).get("values") or []
            return {str(p.get("key")): _value(p.get("value"), depth + 1) for p in pairs if isinstance(p, Mapping)}
        return None
    return v


def _attributes(raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return {str(k): _value(v) for k, v in raw.items()}
    if isinstance(raw, list):
        return {str(a.get("key")): _value(a.get("value")) for a in raw if isinstance(a, Mapping)}
    return {}


def _time(span: Mapping[str, Any], key: str) -> Optional[str]:
    nano = span.get(f"{key}TimeUnixNano") or span.get(f"{key}_time_unix_nano")
    if nano is not None:
        return datetime.fromtimestamp(int(nano) / 1e9, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    text = span.get(f"{key}_time") or span.get(f"{key}Time")
    return str(text) if text else None


def _spans(payload: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    if isinstance(payload.get("spans"), list):
        yield from payload["spans"]
        return
    for rs in payload.get("resourceSpans") or []:
        for ss in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            yield from ss.get("spans") or []


def _span_id(span: Mapping[str, Any]) -> str:
    return str(span.get("spanId") or span.get("span_id") or "")


def _once(spans: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Each span once by its ID, keeping the copy that carries the most attributes."""
    kept: dict[Any, Mapping[str, Any]] = {}
    for index, span in enumerate(spans):
        key = _span_id(span) or index
        if key not in kept or len(span.get("attributes") or ()) > len(kept[key].get("attributes") or ()):
            kept[key] = span
    return list(kept.values())


@dataclass
class _Reporter:
    """One span that carries a model name or token usage."""

    span_id: str
    summary: bool
    models: tuple[str, ...]
    usage: dict[str, Optional[int]]
    #: What this one call asked for and what its answer said.
    call: dict[str, Any] = field(default_factory=dict)
    response_id: Optional[str] = None
    #: The spans above it that report its usage again; ``placed`` is false when
    #: its place is not known.
    above: set[str] = field(default_factory=set)
    placed: bool = True


def _place(reporters: list[_Reporter], parents: Mapping[str, str], agents: set[str], tools: set[str]) -> None:
    """Find the spans that summarize or repeat each reporter from the parent links."""
    by_id = {r.span_id: r for r in reporters}
    for reporter in reporters:
        walked, parent, tool_between = {reporter.span_id}, parents.get(reporter.span_id, ""), False
        reporter.placed = bool(parent)
        while parent and parent not in walked:
            outer = by_id.get(parent)
            if outer and (outer.summary or not tool_between and not (outer.response_id and reporter.response_id)):
                reporter.above.add(parent)
            tool_between = tool_between or parent in tools
            if parent not in parents:
                reporter.placed = False  # its parent is outside this batch
                break
            walked.add(parent)
            parent = parents[parent]
    # A batch is one attempt: a call or workflow with no known place belongs to its agent.
    top = {r.span_id for r in reporters if r.span_id in agents and not r.above}
    for reporter in reporters:
        if reporter.span_id not in agents and not reporter.placed and not reporter.above & agents:
            reporter.above |= top


def _count(reporters: list[_Reporter], name: str) -> tuple[Optional[int], list[dict[str, Any]]]:
    """The tokens of one kind, counted once, and the summaries that disagree."""
    having = [r for r in reporters if r.usage[name] is not None]
    covered = {outer for r in having for outer in r.above}
    counted = [r for r in having if r.span_id not in covered]
    differs = []
    for summary in having:
        if summary.span_id in covered:
            calls = sum(r.usage[name] or 0 for r in counted if summary.span_id in r.above)
            if calls != summary.usage[name]:
                differs.append({"field": name, "summary": summary.usage[name], "calls": calls})
    return (sum(r.usage[name] or 0 for r in counted) if counted else None), differs


def map_spans(payload: Mapping[str, Any], *, include_content: bool = False) -> dict[str, Any]:
    spans = list(_spans(payload))
    if not spans:
        raise ValueError("no spans")
    if len(spans) > MAX_SPANS:
        raise ValueError(f"at most {MAX_SPANS} spans per batch")
    traces = {span.get("traceId") or span.get("trace_id") for span in spans} - {None, ""}
    if len(traces) > 1:
        # Tool calls and usage cannot be attributed to one attempt across traces: refuse, never guess.
        raise ValueError("one attempt per batch: the spans belong to more than one trace")
    # Before copies of a span are dropped, so a reused span ID cannot hide a second agent.
    agents_seen = {str(a.get("gen_ai.agent.id") or a.get("gen_ai.agent.name") or "")
                   for a in (_attributes(span.get("attributes")) for span in spans)
                   if a.get("gen_ai.operation.name") in _AGENT_OPS}
    if len(agents_seen) > 1:
        raise ValueError("one attempt per batch: the spans invoke more than one agent")
    spans = _once(spans)
    dropped = 0
    agent: Optional[dict[str, Any]] = None
    actions: list[dict[str, Any]] = []
    reporters: list[_Reporter] = []
    responses: dict[str, _Reporter] = {}
    agents: set[str] = set()
    tools: set[str] = set()
    content: list[dict[str, Any]] = []
    for span in spans:
        attrs = _attributes(span.get("attributes"))
        kept = {k: v for k, v in attrs.items() if k in ALLOWED}
        for key in attrs:
            if key in CONTENT:
                if include_content:
                    content.append({"span_id": span.get("spanId") or span.get("span_id"), "attribute": key,
                                    "value": attrs[key]})
                else:
                    dropped += 1
            elif key not in ALLOWED and key.startswith("gen_ai."):
                dropped += 1
        op = kept.get("gen_ai.operation.name")
        usage = {name: None if kept.get(f"gen_ai.usage.{name}") is None else int(kept[f"gen_ai.usage.{name}"])
                 for name in _USAGE}
        usage.update({name: None if kept.get(f"gen_ai.usage.{key}") is None else int(kept[f"gen_ai.usage.{key}"])
                      for name, key in _PARTS.items()})
        model = kept.get("gen_ai.response.model") or kept.get("gen_ai.request.model")
        reporter = _Reporter(_span_id(span), op in _SUMMARY_OPS, (str(model),) if model else (), usage)
        response_id = None if reporter.summary else kept.get("gen_ai.response.id")
        reporter.response_id = str(response_id) if response_id else None
        reporter.call = {
            "span_id": _span_id(span), "operation": op, "provider": kept.get("gen_ai.provider.name") or kept.get("gen_ai.system"),
            "requested_model": kept.get("gen_ai.request.model"), "returned_model": kept.get("gen_ai.response.model"),
            "response_id": reporter.response_id, "finish_reasons": kept.get("gen_ai.response.finish_reasons"),
            "started_at": _time(span, "start"), "failed": bool(kept.get("error.type"))}
        first = responses.setdefault(str(response_id), reporter) if response_id else reporter
        if first is reporter:
            reporters.append(reporter)
        else:  # The same response reported by another span: fill in what the first one lacked.
            first.models = first.models or reporter.models
            first.usage = {name: usage[name] if have is None else have for name, have in first.usage.items()}
            first.call = {name: reporter.call[name] if have is None else have for name, have in first.call.items()}
        if op in _AGENT_OPS:
            agents.add(_span_id(span))
        if op in _AGENT_OPS and agent is None:
            agent_id = kept.get("gen_ai.agent.id") or kept.get("gen_ai.agent.name")
            agent = {
                "agent_ref": f"otel:agent:{agent_id}" if agent_id else None,
                "agent_name": kept.get("gen_ai.agent.name"),
                "provider": kept.get("gen_ai.provider.name") or kept.get("gen_ai.system"),
                "case_id": kept.get("aether.case_id"), "task_ref": kept.get("aether.task_ref"),
                "attempt_id": kept.get("aether.attempt_id"),
                "started_at": _time(span, "start"), "finished_at": _time(span, "end"),
                "state": "failed" if kept.get("error.type") else "finished",
                # The persisted join key: Execution 360 and run views find the attempt by trace id.
                "trace_id": span.get("traceId") or span.get("trace_id"),
                "transport_refs": [f"otel:trace:{span.get('traceId') or span.get('trace_id')}"],
            }
        elif op == "execute_tool":
            tools.add(_span_id(span))
            tool = kept.get("gen_ai.tool.name") or "unknown"
            actions.append({"action": kept.get("aether.action") or f"tool:{tool}",
                            "resource": kept.get("aether.resource") or f"tool:{tool}",
                            "at": _time(span, "start"), "call_id": kept.get("gen_ai.tool.call.id"),
                            "failed": bool(kept.get("error.type"))})
    actions.sort(key=lambda a: str(a.get("at")))
    parents = {_span_id(span): str(span.get("parentSpanId") or span.get("parent_span_id") or "") for span in spans}
    _place(reporters, parents, agents, tools)
    again = {outer for r in reporters if any(v is not None for v in r.usage.values()) for outer in r.above}
    costs = []
    # A wrapper that reports the same call again is not a second call.
    calls = [r for r in reporters if not r.summary and r.span_id not in again
             and (r.models or r.response_id or any(v is not None for v in r.usage.values()))]
    by_operation: dict[str, dict[str, Any]] = {}
    for reporter in calls:
        total = by_operation.setdefault(str(reporter.call["operation"]), {"calls": 0, **dict.fromkeys(_USAGE)})
        total["calls"] += 1
        for name in _USAGE:
            if reporter.usage[name] is not None:
                total[name] = (total[name] or 0) + reporter.usage[name]
    totals = {name: _count(reporters, name) for name in _USAGE}
    if any(total for total, _ in totals.values()):
        # A summary names the model it asked for; its calls name the ones that answered.
        models = ({m for r in reporters if not r.summary and r.span_id not in again for m in r.models}
                  or {m for r in reporters for m in r.models})
        differs = [item for _, found in totals.values() for item in found]
        costs.append({"kind": "model", "asset": "TOKENS",
                      "amount": str(sum(total or 0 for total, _ in totals.values())),
                      # None when no span reported it, which is not zero.
                      **{name: total for name, (total, _) in totals.items()},
                      "parts": {name: _count(reporters, name)[0] for name in _PARTS}, "by_operation": by_operation,
                      "models": sorted(models), "verification": "provider_reported",
                      **({"summary_differs": differs} if differs else {})})
    out = {"attempt": {**(agent or {}), "actions": actions} if agent else None,
           "actions": actions, "costs": costs, "calls": [{**r.call, **r.usage} for r in calls], "dropped_content_attributes": dropped,
           "grade": "provider_reported"}
    if include_content:
        out["content"] = content
    return out


__all__ = ["ALLOWED", "CONTENT", "map_spans"]
