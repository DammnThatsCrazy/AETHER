"""OpenTelemetry GenAI agent spans → a work attempt, its actions and model usage.

Reads OTLP/JSON-style spans (``{"resourceSpans": [...]}`` or a plain
``{"spans": [...]}``). Only allowlisted ``gen_ai.*`` attributes and Aether's
own ``aether.*`` join attributes are kept. Prompt, response, instruction and
tool argument/result content is dropped unless the tenant opts in
(``include_content``); the count of dropped attributes is returned.

* ``invoke_agent`` / ``create_agent`` spans → the attempt (agent, model, times).
* ``execute_tool`` spans → actions; the resource is ``aether.resource`` when the
  tenant stamped it, else ``tool:<name>``.
* Token usage → a ``model`` cost in tokens, graded ``provider_reported``.

One batch is one attempt: spans from more than one trace, or invoking more
than one agent, are refused rather than attributed to whichever came first.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional

ALLOWED = frozenset({
    "gen_ai.operation.name", "gen_ai.agent.id", "gen_ai.agent.name", "gen_ai.provider.name", "gen_ai.system",
    "gen_ai.request.model", "gen_ai.response.model", "gen_ai.response.id", "gen_ai.conversation.id",
    "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens", "gen_ai.tool.name", "gen_ai.tool.call.id",
    "gen_ai.tool.type", "error.type",
    "aether.case_id", "aether.task_ref", "aether.attempt_id", "aether.resource", "aether.action",
})
CONTENT = frozenset({
    "gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions", "gen_ai.prompt",
    "gen_ai.completion", "gen_ai.tool.call.arguments", "gen_ai.tool.call.result", "gen_ai.tool.definitions",
})
MAX_SPANS = 2000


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
    dropped = 0
    agent: Optional[dict[str, Any]] = None
    agents_seen: set[str] = set()
    actions: list[dict[str, Any]] = []
    tokens = {"input": 0, "output": 0}
    models: set[str] = set()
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
        tokens["input"] += int(kept.get("gen_ai.usage.input_tokens") or 0)
        tokens["output"] += int(kept.get("gen_ai.usage.output_tokens") or 0)
        model = kept.get("gen_ai.response.model") or kept.get("gen_ai.request.model")
        if model:
            models.add(str(model))
        if op in ("invoke_agent", "create_agent"):
            agent_id = kept.get("gen_ai.agent.id") or kept.get("gen_ai.agent.name")
            agents_seen.add(str(agent_id or ""))
            if len(agents_seen) > 1:
                raise ValueError("one attempt per batch: the spans invoke more than one agent")
        if op in ("invoke_agent", "create_agent") and agent is None:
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
            tool = kept.get("gen_ai.tool.name") or "unknown"
            actions.append({"action": kept.get("aether.action") or f"tool:{tool}",
                            "resource": kept.get("aether.resource") or f"tool:{tool}",
                            "at": _time(span, "start"), "call_id": kept.get("gen_ai.tool.call.id"),
                            "failed": bool(kept.get("error.type"))})
    actions.sort(key=lambda a: str(a.get("at")))
    costs = []
    if tokens["input"] or tokens["output"]:
        costs.append({"kind": "model", "asset": "TOKENS", "amount": str(tokens["input"] + tokens["output"]),
                      "input_tokens": tokens["input"], "output_tokens": tokens["output"],
                      "models": sorted(models), "verification": "provider_reported"})
    out = {"attempt": {**(agent or {}), "actions": actions} if agent else None,
           "actions": actions, "costs": costs, "dropped_content_attributes": dropped,
           "grade": "provider_reported"}
    if include_content:
        out["content"] = content
    return out


__all__ = ["ALLOWED", "CONTENT", "map_spans"]
