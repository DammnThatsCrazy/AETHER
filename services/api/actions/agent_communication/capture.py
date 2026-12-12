"""Capture adapters: turn what a transport reports into contract observations (WO-15 3.1).

Every adapter produces :class:`Captured` values: one validated
:class:`CommunicationObservation`, the payload bytes when the source supplied
them, and the payload's structural fingerprint. Nothing here decides what a
message *means*; capture records source evidence only. Decode state comes from
the payload's shape, never from what the reporter claims, and a missing payload
is ``not_captured`` with reason ``payload_not_supplied``.

Adapters:

* :func:`from_report` — the canonical report shape (MCP and Access Kit reports,
  an A2A gateway tap, a shared-resource read or write with its revision).
* :func:`from_otel_spans` — OpenTelemetry GenAI spans (``invoke_agent`` is a
  direct message to the invoked agent, ``execute_tool`` a tool call to
  ``tool:<name>``). The sender is the nearest ancestor span in the same batch
  that names an agent; a span with no such ancestor is rejected, not guessed.
* :func:`from_a2a` — one A2A JSON-RPC ``message/send`` or ``message/stream``
  envelope seen by a gateway between two named agents.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from shared.agent_communication.contracts import (
    CHANNELS,
    CommunicationContractError,
    CommunicationObservation,
    DECLARED_SOURCES,
    PAYLOAD_KINDS,
    RECIPIENT_SCOPES,
    StructuralFingerprint,
    TRANSPORTS,
    structural_fingerprint,
)

MAX_REPORTS_PER_BATCH = 500
MAX_REF_LENGTH = 256


class CaptureError(ValueError):
    """A report that cannot become a contract observation."""


@dataclass(frozen=True)
class Captured:
    observation: CommunicationObservation
    payload: Optional[bytes] = None
    fingerprint: Optional[StructuralFingerprint] = None
    observed_identifiers: dict[str, str] = field(default_factory=dict)
    environment: Optional[str] = None
    #: For a shared_resource observation: did the sender ``write`` or ``read`` the resource.
    resource_operation: Optional[str] = None


@dataclass(frozen=True)
class Rejected:
    index: int
    reason: str


# ── Classification ───────────────────────────────────────────────────────────

_SHAPE_KIND = {
    "text": "natural_language",
    "json_object": "structured",
    "json_array": "structured",
    "empty": "structured",
    "numeric_array": "vector",
    "base64_like": "binary",
    "hex_like": "binary",
    "binary": "binary",
}


def classify(
    payload: Optional[bytes], *, declared_kind: Optional[str] = None, encrypted: bool = False,
) -> tuple[str, str, Optional[str], Optional[StructuralFingerprint]]:
    """``(payload_kind, decode_state, opaque_reason, fingerprint)`` for a captured payload.

    The fingerprint shape decides. A reporter may name ``code`` or ``math`` for
    text it sent (a refinement of visible text, never a way to hide it) or say
    the bytes are encrypted; nothing else a reporter says changes the state.
    """
    if payload is None:
        kind = declared_kind if declared_kind in PAYLOAD_KINDS else "structured"
        return kind, "not_captured", "payload_not_supplied", None
    fingerprint = structural_fingerprint(payload)
    if encrypted:
        return "encrypted", "opaque", "encrypted", fingerprint
    kind = _SHAPE_KIND[fingerprint.shape]
    if kind == "natural_language" and declared_kind in ("code", "math"):
        kind = declared_kind
    if kind == "vector":
        return kind, "opaque", "vector_without_decoder", fingerprint
    if kind == "binary":
        return kind, "opaque", "unknown_encoding", fingerprint
    return kind, "decoded", None, fingerprint


# ── Helpers ──────────────────────────────────────────────────────────────────

def _ref(value: Any, name: str, *, required: bool = True) -> Optional[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise CaptureError(f"{name} is required")
        return None
    if not isinstance(value, str):
        raise CaptureError(f"{name} must be a string")
    value = value.strip()
    if len(value) > MAX_REF_LENGTH:
        raise CaptureError(f"{name} is longer than {MAX_REF_LENGTH} characters")
    return value


def _when(value: Any, name: str = "occurred_at") -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise CaptureError(f"{name} must be an ISO-8601 timestamp") from exc
    else:
        raise CaptureError(f"{name} is required")
    if parsed.tzinfo is None:
        raise CaptureError(f"{name} must carry a timezone")
    return parsed.astimezone(timezone.utc)


def _payload_bytes(report: dict[str, Any]) -> Optional[bytes]:
    """The payload as bytes: ``payload_text`` (UTF-8), ``payload_json`` or ``payload_base64``."""
    supplied = [k for k in ("payload_text", "payload_json", "payload_base64") if report.get(k) is not None]
    if len(supplied) > 1:
        raise CaptureError("supply at most one of payload_text, payload_json, payload_base64")
    if not supplied:
        return None
    key = supplied[0]
    value = report[key]
    if key == "payload_text":
        if not isinstance(value, str):
            raise CaptureError("payload_text must be a string")
        return value.encode("utf-8")
    if key == "payload_json":
        return _canonical_json(value)
    if not isinstance(value, str):
        raise CaptureError("payload_base64 must be a string")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CaptureError("payload_base64 is not valid base64") from exc


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _observed(report: dict[str, Any]) -> dict[str, str]:
    raw = report.get("surface_identifiers")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise CaptureError("surface_identifiers must be an object")
    return {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v.strip()}


def _build(tenant_id: str, *, payload: Optional[bytes], declared_kind: Optional[str] = None,
           encrypted: bool = False, observed: Optional[dict[str, str]] = None,
           environment: Optional[str] = None, resource_operation: Optional[str] = None,
           **fields: Any) -> Captured:
    kind, state, reason, fingerprint = classify(payload, declared_kind=declared_kind, encrypted=encrypted)
    digest = hashlib.sha256(payload).hexdigest() if payload is not None else None
    try:
        observation = CommunicationObservation(
            tenant_id=tenant_id, payload_kind=kind, decode_state=state, opaque_reason=reason,
            payload_digest=digest, **fields)
    except CommunicationContractError as exc:
        raise CaptureError(str(exc)) from exc
    return Captured(observation=observation, payload=payload, fingerprint=fingerprint,
                    observed_identifiers=observed or {}, environment=environment,
                    resource_operation=resource_operation)


# ── Canonical report (MCP, Access Kit, A2A tap, shared resource) ─────────────

_REPORT_KEYS = frozenset({
    "observation_id", "occurred_at", "sender", "recipients", "recipient_scope", "channel", "transport",
    "run_id", "parent_run_id", "delegation_id", "task_id", "payload_text", "payload_json",
    "payload_base64", "payload_kind", "encrypted", "declared_runtime", "declared_model",
    "declared_source", "resource_ref", "resource_revision", "resource_operation", "surface_identifiers",
    "environment",
})


def from_report(tenant_id: str, report: dict[str, Any]) -> Captured:
    """One canonical report → one observation. Unknown keys are refused, not dropped."""
    if not isinstance(report, dict):
        raise CaptureError("a report is an object")
    unknown = sorted(set(report) - _REPORT_KEYS)
    if unknown:
        raise CaptureError(f"unknown report fields: {unknown}")
    channel = report.get("channel")
    if channel not in CHANNELS:
        raise CaptureError(f"channel must be one of {list(CHANNELS)}")
    transport = report.get("transport")
    if transport not in TRANSPORTS:
        raise CaptureError(f"transport must be one of {list(TRANSPORTS)}")
    recipients = report.get("recipients")
    if not isinstance(recipients, list) or not recipients:
        raise CaptureError("recipients is a non-empty list")
    scope = report.get("recipient_scope") or ("direct" if len(recipients) == 1 else "group")
    if scope not in RECIPIENT_SCOPES:
        raise CaptureError(f"recipient_scope must be one of {list(RECIPIENT_SCOPES)}")
    declared_source = report.get("declared_source")
    if declared_source is not None and declared_source not in DECLARED_SOURCES:
        raise CaptureError(f"declared_source must be one of {list(DECLARED_SOURCES)}")
    # A report is the reporter's own word. Nothing on this path verifies a
    # runtime signature or consults a registry, so a stronger source the
    # report names is recorded as a self-report (reported_unverified).
    if declared_source is not None:
        declared_source = "runtime_self_report"
    environment = report.get("environment")
    if environment is not None and environment not in ("live", "test"):
        raise CaptureError("environment must be live or test")
    operation = report.get("resource_operation")
    if channel == "shared_resource":
        if operation not in ("write", "read"):
            raise CaptureError("a shared_resource report names resource_operation write or read")
    elif operation is not None:
        raise CaptureError("resource_operation is only for shared_resource reports")
    return _build(
        tenant_id,
        payload=_payload_bytes(report),
        declared_kind=report.get("payload_kind"),
        encrypted=report.get("encrypted") is True,
        observed=_observed(report),
        environment=environment,
        resource_operation=operation,
        observation_id=_ref(report.get("observation_id"), "observation_id"),
        occurred_at=_when(report.get("occurred_at")),
        sender=_ref(report.get("sender"), "sender"),
        recipients=tuple(_ref(r, "recipient") for r in recipients),
        recipient_scope=scope,
        channel=channel,
        transport=transport,
        run_id=_ref(report.get("run_id"), "run_id", required=False),
        parent_run_id=_ref(report.get("parent_run_id"), "parent_run_id", required=False),
        delegation_id=_ref(report.get("delegation_id"), "delegation_id", required=False),
        task_id=_ref(report.get("task_id"), "task_id", required=False),
        declared_runtime=_ref(report.get("declared_runtime"), "declared_runtime", required=False),
        declared_model=_ref(report.get("declared_model"), "declared_model", required=False),
        declared_source=declared_source,
        resource_ref=_ref(report.get("resource_ref"), "resource_ref", required=False),
        resource_revision=_ref(report.get("resource_revision"), "resource_revision", required=False),
    )


def from_reports(tenant_id: str, reports: Iterable[Any]) -> tuple[list[Captured], list[Rejected]]:
    captured: list[Captured] = []
    rejected: list[Rejected] = []
    for index, report in enumerate(reports):
        try:
            captured.append(from_report(tenant_id, report))
        except CaptureError as exc:
            rejected.append(Rejected(index, str(exc)))
    return captured, rejected


# ── OpenTelemetry GenAI spans ────────────────────────────────────────────────

def _attr_value(value: Any) -> Any:
    """An OTLP/JSON ``AnyValue`` (or an already-flat value) as a plain value."""
    if not isinstance(value, dict):
        return value
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in value:
            return value[key]
    if "arrayValue" in value:
        return [_attr_value(v) for v in (value["arrayValue"] or {}).get("values", [])]
    return None


def _attributes(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return {str(k): _attr_value(v) for k, v in raw.items()}
    if isinstance(raw, list):
        return {str(item.get("key")): _attr_value(item.get("value"))
                for item in raw if isinstance(item, dict) and item.get("key")}
    return {}


def _span_time(span: dict[str, Any]) -> datetime:
    nanos = span.get("startTimeUnixNano")
    if nanos is not None:
        try:
            return datetime.fromtimestamp(int(nanos) / 1_000_000_000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise CaptureError("startTimeUnixNano is not a timestamp") from exc
    return _when(span.get("start_time"), "start_time")


def _flatten_spans(batch: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """``[(span, resource_attributes)]`` from an OTLP/JSON body or a ``{"spans": [...]}`` body."""
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if isinstance(batch.get("resourceSpans"), list):
        for resource_spans in batch["resourceSpans"]:
            if not isinstance(resource_spans, dict):
                continue
            resource = _attributes((resource_spans.get("resource") or {}).get("attributes"))
            for scope in resource_spans.get("scopeSpans") or []:
                for span in (scope or {}).get("spans") or []:
                    if isinstance(span, dict):
                        out.append((span, resource))
    elif isinstance(batch.get("spans"), list):
        out = [(span, {}) for span in batch["spans"] if isinstance(span, dict)]
    else:
        raise CaptureError("an OTel body carries resourceSpans or spans")
    return out


def _span_payload(op: str, attrs: dict[str, Any]) -> Optional[bytes]:
    """Content is opt-in in GenAI semantic conventions; absent content stays not_captured."""
    keys = ("gen_ai.tool.call.arguments",) if op == "execute_tool" else ("gen_ai.input.messages",)
    for key in keys:
        value = attrs.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            return value.encode("utf-8")
        return _canonical_json(value)
    return None


def from_otel_spans(tenant_id: str, batch: dict[str, Any]) -> tuple[list[Captured], list[Rejected]]:
    if not isinstance(batch, dict):
        raise CaptureError("an OTel body is an object")
    spans = _flatten_spans(batch)
    if len(spans) > MAX_REPORTS_PER_BATCH:
        raise CaptureError(f"at most {MAX_REPORTS_PER_BATCH} spans per batch")
    # Span ids are unique only within a trace, so the index and every parent
    # lookup are keyed by (trace id, span id): a batch carrying two traces that
    # reuse a span id never takes one trace's agent as the other's sender.
    by_id: dict[tuple[str, str], dict[str, Any]] = {}
    for span, _resource in spans:
        span_id = span.get("spanId") or span.get("span_id")
        trace = span.get("traceId") or span.get("trace_id")
        if span_id and trace:
            by_id[(str(trace), str(span_id))] = span

    def agent_of(span: dict[str, Any]) -> Optional[str]:
        attrs = _attributes(span.get("attributes"))
        value = attrs.get("gen_ai.agent.id") or attrs.get("gen_ai.agent.name")
        return str(value) if value else None

    def ancestor_agent(span: dict[str, Any]) -> Optional[str]:
        trace = span.get("traceId") or span.get("trace_id")
        if not trace:
            return None
        trace = str(trace)
        seen: set[str] = set()
        parent = span.get("parentSpanId") or span.get("parent_span_id")
        while parent and str(parent) not in seen:
            seen.add(str(parent))
            node = by_id.get((trace, str(parent)))
            if node is None:
                return None
            agent = agent_of(node)
            if agent:
                return agent
            parent = node.get("parentSpanId") or node.get("parent_span_id")
        return None

    captured: list[Captured] = []
    rejected: list[Rejected] = []
    for index, (span, resource) in enumerate(spans):
        attrs = _attributes(span.get("attributes"))
        op = attrs.get("gen_ai.operation.name")
        if op not in ("invoke_agent", "execute_tool"):
            continue
        try:
            trace_id = _ref(span.get("traceId") or span.get("trace_id"), "traceId")
            span_id = _ref(span.get("spanId") or span.get("span_id"), "spanId")
            if op == "invoke_agent":
                recipient = agent_of(span)
                sender = ancestor_agent(span)
                if not recipient:
                    raise CaptureError("invoke_agent span names no gen_ai.agent.id")
                channel = "direct_message"
            else:
                tool = attrs.get("gen_ai.tool.name")
                if not tool:
                    raise CaptureError("execute_tool span names no gen_ai.tool.name")
                recipient = f"tool:{tool}"
                sender = agent_of(span) or ancestor_agent(span)
                channel = "tool_call"
            if not sender:
                raise CaptureError("no ancestor span in the batch names the sending agent")
            runtime = resource.get("service.name") or attrs.get("gen_ai.system") or attrs.get("gen_ai.provider.name")
            model = attrs.get("gen_ai.request.model")
            captured.append(_build(
                tenant_id,
                payload=_span_payload(op, attrs),
                observation_id=f"otel:{trace_id}:{span_id}",
                occurred_at=_span_time(span),
                sender=sender,
                recipients=(recipient,),
                channel=channel,
                transport="otel_genai",
                run_id=trace_id,
                delegation_id=span_id if op == "invoke_agent" else None,
                task_id=_ref(attrs.get("gen_ai.conversation.id"), "gen_ai.conversation.id", required=False),
                declared_runtime=str(runtime) if runtime else None,
                declared_model=str(model) if model else None,
                declared_source="runtime_self_report" if (runtime or model) else None,
            ))
        except CaptureError as exc:
            rejected.append(Rejected(index, str(exc)))
    return captured, rejected


# ── A2A JSON-RPC ─────────────────────────────────────────────────────────────

_A2A_METHODS = ("message/send", "message/stream")


def _a2a_payload(parts: list[Any]) -> bytes:
    """Text parts as text, otherwise the parts as canonical JSON; file parts are binary content."""
    texts = [p.get("text") for p in parts if isinstance(p, dict) and p.get("kind", "text") == "text"]
    if texts and len(texts) == len(parts) and all(isinstance(t, str) for t in texts):
        return "\n".join(texts).encode("utf-8")
    files = [p for p in parts if isinstance(p, dict) and p.get("kind") == "file"]
    if files and len(files) == len(parts) and len(files) == 1:
        body = (files[0].get("file") or {}).get("bytes")
        if isinstance(body, str):
            try:
                return base64.b64decode(body, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise CaptureError("file part bytes are not valid base64") from exc
    return _canonical_json(parts)


def from_a2a(tenant_id: str, envelope: dict[str, Any], *, sender: str, recipient: str,
             occurred_at: Any) -> Captured:
    if not isinstance(envelope, dict) or envelope.get("jsonrpc") != "2.0":
        raise CaptureError("an A2A envelope is a JSON-RPC 2.0 request")
    if envelope.get("method") not in _A2A_METHODS:
        raise CaptureError(f"A2A method must be one of {list(_A2A_METHODS)}")
    message = (envelope.get("params") or {}).get("message")
    if not isinstance(message, dict):
        raise CaptureError("params.message is required")
    message_id = _ref(message.get("messageId"), "messageId")
    parts = message.get("parts")
    payload = _a2a_payload(parts) if isinstance(parts, list) and parts else None
    return _build(
        tenant_id,
        payload=payload,
        observation_id=f"a2a:{message_id}",
        occurred_at=_when(occurred_at),
        sender=_ref(sender, "sender"),
        recipients=(_ref(recipient, "recipient"),),
        channel="direct_message",
        transport="a2a",
        run_id=_ref(message.get("contextId"), "contextId", required=False),
        task_id=_ref(message.get("taskId"), "taskId", required=False),
    )


__all__ = [
    "CaptureError", "Captured", "MAX_REPORTS_PER_BATCH", "Rejected", "classify", "from_a2a",
    "from_otel_spans", "from_report", "from_reports",
]
