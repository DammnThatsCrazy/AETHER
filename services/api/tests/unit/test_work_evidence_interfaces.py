"""WO-17 interface adapters: map only, graded, content dropped by default."""
from __future__ import annotations

import base64
import json

import pytest

from intelligence.work_evidence import interfaces
from intelligence.work_evidence.interfaces import a2a, erc8004, otel_genai, x402_v2


def _b64(obj: dict) -> str:
    return base64.b64encode(json.dumps(obj).encode()).decode()


def _attr(key, value):
    kind = "intValue" if isinstance(value, int) else "stringValue"
    return {"key": key, "value": {kind: str(value) if kind == "intValue" else value}}


def test_otel_genai_maps_agent_tools_and_tokens_and_drops_content():
    batch = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t1", "spanId": "s1", "startTimeUnixNano": "1765972800000000000",
         "endTimeUnixNano": "1765973040000000000", "attributes": [
             _attr("gen_ai.operation.name", "invoke_agent"), _attr("gen_ai.agent.id", "recon-1"),
             _attr("gen_ai.provider.name", "anthropic"), _attr("aether.case_id", "case-1"),
             _attr("gen_ai.input.messages", "customer card ending 4242"),
             _attr("gen_ai.usage.input_tokens", 1200), _attr("gen_ai.usage.output_tokens", 300)]},
        {"traceId": "t1", "spanId": "s2", "startTimeUnixNano": "1765972860000000000", "attributes": [
            _attr("gen_ai.operation.name", "execute_tool"), _attr("gen_ai.tool.name", "stripe.refunds.read"),
            _attr("aether.resource", "stripe:charge:ch_1"), _attr("gen_ai.tool.call.arguments", "{...}")]},
    ]}]}]}
    out = otel_genai.map_spans(batch)
    attempt = out["attempt"]
    assert attempt["agent_ref"] == "otel:agent:recon-1" and attempt["case_id"] == "case-1"
    assert attempt["state"] == "finished" and attempt["started_at"].endswith("Z")
    from intelligence.work_evidence.contracts import WorkAttempt
    assert attempt["trace_id"] == "t1"  # the persisted join key for Execution 360 and run views
    assert WorkAttempt.from_dict({**attempt, "attempt_id": "a1", "case_id": "case-1",
                                  "artifact": {"exception_class": "amount_mismatch"}}).trace_id == "t1"
    assert out["actions"] == [{"action": "tool:stripe.refunds.read", "resource": "stripe:charge:ch_1",
                               "at": out["actions"][0]["at"], "call_id": None, "failed": False}]
    assert out["costs"][0]["amount"] == "1500" and out["costs"][0]["verification"] == "provider_reported"
    assert out["dropped_content_attributes"] == 2 and "content" not in out
    assert "4242" not in json.dumps(out)
    opted = otel_genai.map_spans(batch, include_content=True)
    assert opted["dropped_content_attributes"] == 0 and len(opted["content"]) == 2


def test_x402_v2_headers_grade_by_what_the_response_says():
    required = {"x402Version": 2, "accepts": [{"scheme": "exact", "network": "eip155:8453", "amount": "10000",
                                               "asset": "0xusdc", "payTo": "0xmerchant", "resource": "/r"}]}
    signature = {"x402Version": 2, "accepted": required["accepts"][0],
                 "payload": {"signature": "0xsig", "authorization": {"from": "0xagent", "to": "0xmerchant",
                                                                     "value": "10000"}}}
    claimed = x402_v2.map_headers({"PAYMENT-REQUIRED": _b64(required), "PAYMENT-SIGNATURE": _b64(signature)})
    assert claimed["cost"]["verification"] == "claimed" and claimed["grade"] == "declared"
    assert claimed["payment"]["payer"] == "0xagent" and claimed["payment"]["signature_present"] is True
    assert "0xsig" not in json.dumps(claimed)
    settled = x402_v2.map_headers({"headers": {"payment-signature": _b64(signature), "payment-response": _b64(
        {"success": True, "transaction": "0xtx", "network": "eip155:8453", "payer": "0xagent"})}})
    assert settled["cost"]["verification"] == "provider_reported" and settled["payment"]["transaction"] == "0xtx"
    failed = x402_v2.map_headers({"PAYMENT-SIGNATURE": _b64(signature),
                                  "PAYMENT-RESPONSE": _b64({"success": False, "errorReason": "insufficient_funds"})})
    assert failed["cost"]["verification"] == "failed" and failed["payment"]["error_reason"] == "insufficient_funds"
    legacy = x402_v2.map_headers({"X-PAYMENT": json.dumps({"x402Version": 1, "scheme": "exact", "payload": {
        "authorization": {"from": "0xa", "to": "0xb", "value": "5"}}})})
    assert legacy["payment"]["x402_version"] == 1 and legacy["cost"]["amount_atomic"] == "5"
    with pytest.raises(ValueError):
        x402_v2.map_headers({"Content-Type": "application/json"})


def test_a2a_card_is_declared_and_task_is_transport_refs_with_digested_artifacts():
    out = a2a.map_record({
        "agentCard": {"name": "Reconciler", "url": "https://agents.example.com/a2a", "protocolVersion": "0.3.0",
                      "provider": {"organization": "Example"}, "skills": [{"id": "match"}, {"id": "refund"}]},
        "task": {"id": "task-9", "contextId": "ctx-1", "status": {"state": "completed",
                                                                  "timestamp": "2026-12-17T12:00:00Z"},
                 "artifacts": [{"artifactId": "a1", "name": "match", "parts": [{"kind": "text", "text": "PII"}]}]},
    })
    assert out["identity"]["agent_ref"] == "a2a:agent:https://agents.example.com/Reconciler"
    assert out["identity"]["grade"] == "declared" and out["identity"]["skills"] == ["match", "refund"]
    attempt = out["attempt"]
    assert attempt["state"] == "finished" and attempt["finished_at"] == "2026-12-17T12:00:00Z"
    assert attempt["transport_refs"] == ["a2a:task:task-9", "a2a:context:ctx-1"]
    assert "PII" not in json.dumps(out) and attempt["artifacts"][0]["digest"].startswith("sha256:")
    assert a2a.map_record({"task": {"id": "t", "status": {"state": "rejected"}}})["attempt"]["state"] == "failed"
    with pytest.raises(ValueError):
        a2a.map_card({"name": "x", "url": "ftp://nope"})


def test_erc8004_is_an_external_reference_and_reputation_is_never_an_aether_score():
    reg = {"chainId": 8453, "identityRegistry": "0x" + "A" * 40, "agentId": 42, "owner": "0x" + "b" * 40,
           "name": "Reconciler", "endpoints": [{"name": "A2A"}, {"name": "MCP"}]}
    out = erc8004.map_record({"registration": reg, "reputationRegistry": "0x" + "c" * 40, "feedback": [
        {"client": "0x" + "1" * 40, "score": 90}, {"client": "0x" + "1" * 40, "score": 70},
        {"client": "0x" + "2" * 40, "score": 50}], "validations": [{"validator": "0x" + "3" * 40, "response": 100}]})
    assert out["identity"]["ref"] == f"erc8004:eip155:8453:0x{'a' * 40}:42"
    assert out["identity"]["kind"] == "external_identity_reference"
    rep = out["reputation"]
    assert rep["feedback_count"] == 3 and rep["clients"] == 2 and rep["mean_score_as_reported"] == 70.0
    assert rep["aether_score"] is None and rep["source"].startswith("erc8004:eip155:8453:0x" + "c" * 40)
    # Feedback joins the agent it is about: the identity registration, not the reputation registry.
    assert rep["agent_ref"] == out["identity"]["ref"]
    assert out["validations"][0]["kind"] == "validator_claim"
    with pytest.raises(ValueError):
        erc8004.map_record({"registration": {**reg, "owner": "not-an-address"}})


def test_registry_wraps_errors_and_rejects_unknown_interfaces():
    with pytest.raises(interfaces.InterfaceError):
        interfaces.map_record("smtp", {})
    with pytest.raises(interfaces.InterfaceError):
        interfaces.map_record("erc8004", {"registration": {"chainId": 1}})
    assert interfaces.map_record("a2a_agent_card", {"task": {"id": "t"}})["interface"] == "a2a_agent_card"


def test_otel_genai_refuses_a_batch_spanning_traces_or_agents():
    def span(trace, op, **attrs):
        return {"traceId": trace, "spanId": op, "startTimeUnixNano": "1765972800000000000",
                "attributes": [_attr("gen_ai.operation.name", op), *(_attr(k, v) for k, v in attrs.items())]}
    two_traces = {"spans": [span("tA", "invoke_agent", **{"gen_ai.agent.id": "a"}),
                            span("tB", "execute_tool", **{"gen_ai.tool.name": "stripe.refunds.create"})]}
    with pytest.raises(ValueError, match="more than one trace"):
        otel_genai.map_spans(two_traces)
    two_agents = {"spans": [span("t1", "invoke_agent", **{"gen_ai.agent.id": "a"}),
                            span("t1", "invoke_agent", **{"gen_ai.agent.id": "b"})]}
    with pytest.raises(ValueError, match="more than one agent"):
        otel_genai.map_spans(two_agents)


def test_otel_genai_decodes_structured_values_when_content_is_opted_in():
    messages = {"arrayValue": {"values": [{"kvlistValue": {"values": [
        {"key": "role", "value": {"stringValue": "user"}},
        {"key": "parts", "value": {"arrayValue": {"values": [{"stringValue": "refund ch_1?"}]}}}]}}]}}
    batch = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t1", "spanId": "s1", "startTimeUnixNano": "1765972800000000000", "attributes": [
            _attr("gen_ai.operation.name", "invoke_agent"), _attr("gen_ai.agent.id", "recon-1"),
            {"key": "gen_ai.input.messages", "value": messages}]}]}]}]}
    opted = otel_genai.map_spans(batch, include_content=True)
    values = json.dumps(opted["content"])
    assert "refund ch_1?" in values and '"role": "user"' in values
    assert "refund ch_1?" not in json.dumps(otel_genai.map_spans(batch))


def _call(span_id, *, op="chat", parent=None, inp=None, out=None, **attrs):
    fields = {"gen_ai.operation.name": op, **{f"gen_ai.{k.replace('_', '.')}": v for k, v in attrs.items()}}
    if inp is not None:
        fields["gen_ai.usage.input_tokens"] = inp
    if out is not None:
        fields["gen_ai.usage.output_tokens"] = out
    return {"traceId": "t1", "spanId": span_id, **({"parentSpanId": parent} if parent else {}), "attributes": fields}


def _tokens(*spans):
    (cost,) = otel_genai.map_spans({"spans": list(spans)})["costs"]
    return cost


def _root(**kw):
    return _call("root", op="invoke_agent", agent_id="agent-1", **kw)


@pytest.mark.parametrize("parent", [None, "root"])
def test_a_summary_and_its_calls_count_as_30_tokens(parent):
    calls = [_call("1", parent=parent, out=10), _call("2", parent=parent, out=20)]
    cost = _tokens(_root(out=30), *calls)
    assert cost["amount"] == "30"
    assert "summary_differs" not in cost
    # The order the spans arrive in changes nothing.
    assert _tokens(*calls, _root(out=30)) == cost


def test_a_summary_alone_is_used():
    cost = _tokens(_root(inp=12, out=30), _call("1", response_model="model-x"))
    assert (cost["amount"], cost["input_tokens"], cost["output_tokens"]) == ("42", 12, 30)


def test_calls_of_one_agent_run_do_not_replace_the_summary_of_another():
    cost = _tokens(_root(out=30), _call("1", parent="root", out=30),
                   _call("second", op="invoke_agent", agent_id="agent-1", out=5),
                   _call("tool", op="execute_tool", parent="second"))
    assert cost["output_tokens"] == 35


def test_nested_summaries_count_once():
    cost = _tokens(_root(out=30), _call("inner", op="invoke_agent", agent_id="agent-1", parent="root", out=30),
                   _call("1", parent="inner", out=30))
    assert cost["output_tokens"] == 30


def test_the_same_call_sent_twice_counts_once():
    call = _call("1", out=10, response_id="X")
    assert _tokens(call, call)["amount"] == "10"
    # Reported again by a gateway, under a span of its own.
    assert _tokens(call, _call("2", out=10, response_id="X"))["amount"] == "10"
    tool = {**_call("9", op="execute_tool", parent="root")}
    assert len(otel_genai.map_spans({"spans": [_root(), tool, tool]})["actions"]) == 1


def test_a_summary_that_disagrees_is_noted():
    cost = _tokens(_root(out=50), _call("1", out=10), _call("2", out=20))
    assert cost["output_tokens"] == 30
    assert cost["summary_differs"] == [{"field": "output_tokens", "summary": 50, "calls": 30}]


def test_tokens_nobody_reported_are_not_zero():
    cost = _tokens(_call("1", out=10))
    assert cost["input_tokens"] is None and cost["output_tokens"] == 10


def test_the_models_are_those_that_answered():
    cost = _tokens(_root(out=30, request_model="auto"), _call("1", out=30, request_model="auto", response_model="model-x"))
    assert cost["models"] == ["model-x"]


def test_two_calls_without_a_summary():
    assert _tokens(_call("1", out=10), _call("2", out=20))["amount"] == "30"


def test_a_call_reported_again_by_a_wrapper_counts_once():
    cost = _tokens(_call("outer", out=10, request_model="auto"),
                   _call("inner", parent="outer", out=10, response_model="model-x"))
    assert (cost["amount"], cost["models"]) == ("10", ["model-x"])
    # Also when plain spans stand between them.
    assert _tokens(_call("outer", out=10), _call("http", op="step", parent="outer"),
                   _call("inner", parent="http", out=10))["amount"] == "10"


def test_a_workflow_summary_and_its_calls_count_once():
    cost = _tokens(_call("flow", op="invoke_workflow", out=30), _call("1", parent="flow", out=10),
                   _call("2", parent="flow", out=20))
    assert cost["amount"] == "30" and "summary_differs" not in cost


def test_a_call_beneath_a_workflow_from_another_batch_still_replaces_the_agents_summary():
    cost = _tokens(_root(out=30), _call("flow", op="invoke_workflow", parent="elsewhere", out=30),
                   _call("1", parent="flow", out=30))
    assert cost["amount"] == "30" and "summary_differs" not in cost


def test_different_calls_that_are_nested_both_count():                      # control
    both_answered = _tokens(_call("a", out=10, response_id="X"), _call("b", parent="a", out=20, response_id="Y"))
    assert both_answered["amount"] == "30"
    # A tool that calls a model of its own does work the outer call did not report.
    through_a_tool = _tokens(_call("a", out=10), _call("t", op="execute_tool", parent="a"),
                             _call("b", parent="t", out=20))
    assert through_a_tool["amount"] == "30"
