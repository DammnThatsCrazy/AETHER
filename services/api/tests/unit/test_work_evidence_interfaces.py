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


def _call(span_id, *, op="chat", parent=None, inp=None, out=None, raw=None, **attrs):
    fields = {**(raw or {}), "gen_ai.operation.name": op, **{f"gen_ai.{k.replace('_', '.')}": v for k, v in attrs.items()}}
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


def _near_terms():
    return {
        "scheme": "exact", "network": "eip155:42161", "asset": "origin-usdc",
        "amount": "1005000", "payTo": "temporary-deposit",
        "extra": {
            "assetTransferMethod": "transaction-proof", "bindingMode": "instrument",
            "assetDeliveryMethod": "near-intents", "paymentFlow": "upfront",
            "operationToken": "private-credential", "depositMemo": "private-memo",
            "destination": {"network": "eip155:8453", "asset": "dest-usdc",
                            "amount": "1000000", "recipient": "merchant"},
        },
    }


def _near_result(terms, response):
    return interfaces.map_record("x402_v2", {
        "PAYMENT-SIGNATURE": _b64({"x402Version": 2, "accepted": terms,
                                   "payload": {"transactionId": "deposit-tx", "signature": "private-signature"}}),
        "PAYMENT-RESPONSE": _b64(response),
    }, include_content=True)


def _delivery():
    return {"success": True, "transaction": "deposit-tx", "network": "eip155:42161",
            "payer": "payer", "amount": "1005000",
            "extra": {"destinationNetwork": "eip155:8453", "destinationAmount": "1000000"}}


def test_near_intents_deposit_is_neither_merchant_nor_verified_cost():
    response = _delivery()
    response["extra"]["destinationTxHash"] = "delivery-tx"
    result = _near_result(_near_terms(), response)
    payment = result["payment"]
    assert result["cost"] is None and payment["settled"] is False
    assert payment["pay_to"] is None and payment["transaction"] == "deposit-tx"
    assert payment["amount_atomic"] == "1005000"
    route = payment["route"]
    assert route["state"] == "delivery_reported" and route["deposit_address"] == "temporary-deposit"
    assert route["destination"] == {"network": "eip155:8453", "amount_atomic": "1000000",
                                    "asset": "dest-usdc", "recipient": "merchant", "transaction": "delivery-tx"}
    assert "private-" not in json.dumps(result)
    assert _near_result(_near_terms(), _delivery())["payment"]["route"]["destination"]["transaction"] is None


@pytest.mark.parametrize(("reason", "status", "expected"), [
    ("settlement_pending", "PROCESSING", "pending"),
    ("settlement_pending", "INCOMPLETE_DEPOSIT", "pending"),
    ("invalid_exact_near_intents_payment_failed", "REFUNDED", "refund_reported"),
    ("invalid_exact_near_intents_payment_failed", "FAILED", "failed"),
    ("invalid_exact_near_intents_payment_failed", "KYT_BLOCKED", "held"),
    ("duplicate_settlement", None, "duplicate"),
    ("invalid_exact_near_intents_quote_mismatch", None, "conflicting"),
    ("unknown", "SUCCESS", "unknown"),
])
def test_near_intents_non_success_never_books_a_cost(reason, status, expected):
    result = _near_result(_near_terms(), {"success": False, "errorReason": reason,
                                         "extra": {"status": status, "refundTo": "private-return"}})
    assert result["payment"]["route"]["state"] == expected
    assert result["cost"] is None and not result["payment"]["settled"]
    assert "private-" not in json.dumps(result)


@pytest.mark.parametrize("change", [
    {"network": "other"}, {"transaction": "other"}, {"amount": "1"},
    {"extra": {"destinationNetwork": "other", "destinationAmount": "1000000"}},
    {"extra": {"destinationNetwork": "eip155:8453", "destinationAmount": "1"}},
    {"extra": {"status": "REFUNDED", "destinationNetwork": "eip155:8453", "destinationAmount": "1000000"}},
])
def test_near_intents_conflicting_receipt_is_not_a_payment(change):
    result = _near_result(_near_terms(), {**_delivery(), **change})
    assert result["payment"]["route"]["state"] == "conflicting"
    assert result["cost"] is None and result["payment"]["settled"] is False


def test_near_intents_offer_is_not_a_purchase_or_proof_of_route_selection():
    offer = _near_terms()
    offer["payTo"] = "x402:unresolved"
    del offer["extra"]["operationToken"]
    h = {"PAYMENT-REQUIRED": _b64({"x402Version": 2, "accepts": [offer]})}
    mapped = interfaces.map_record("x402_v2", h)
    assert mapped["payment"]["route"]["state"] == "offered" and mapped["cost"] is None
    assert mapped["payment"]["route"]["deposit_address"] is None
    assert _near_result(offer, _delivery())["payment"]["route"]["state"] != "delivery_reported"
    direct = {"scheme": "exact", "amount": "2", "payTo": "other"}
    h["PAYMENT-REQUIRED"] = _b64({"x402Version": 2, "accepts": [offer, direct]})
    h["PAYMENT-SIGNATURE"] = _b64({"x402Version": 2, "accepted": direct})
    assert interfaces.map_record("x402_v2", h)["payment"]["pay_to"] == "other"


def test_near_intents_do_not_coerce_floats_or_nested_values():
    for value in [1.005, {"operationToken": "secret"}, "1.005", "-2", "NaN"]:
        with pytest.raises(interfaces.InterfaceError, match="atomic"):
            _near_result({**_near_terms(), "amount": value}, _delivery())


def test_no_inferred_cost_for_mixed_offers_and_no_choice():
    direct = {"scheme": "exact", "amount": "2", "payTo": "merchant"}
    for offers in ([_near_terms(), direct], [direct, _near_terms()]):
        mapped = interfaces.map_record("x402_v2", {"PAYMENT-REQUIRED": _b64({"accepts": offers})})
        assert mapped["payment"]["route"]["state"] == "unselected"
        assert mapped["cost"] is None and mapped["payment"]["pay_to"] is None


def test_near_quoted_terms_stay_declared_until_matching_evidence():
    terms = _near_terms()
    mapped = interfaces.map_record("x402_v2", {"PAYMENT-REQUIRED": _b64({"accepts": [terms]})})
    assert mapped["payment"]["route"]["state"] == "quoted" and mapped["grade"] == "declared"
    for field in ("network", "transaction", "amount", "payer", "extra"):
        response = _delivery()
        del response[field]
        assert _near_result(terms, response)["payment"]["route"]["state"] == "unknown"
    assert _near_result(terms, {"success": False, "errorReason": "settlement_pending",
                                "extra": {"status": "SUCCESS"}})["payment"]["route"]["state"] == "conflicting"


def test_near_malformed_route_rejected_without_echoing_credentials():
    terms = _near_terms()
    for key in ("assetTransferMethod", "paymentFlow", "bindingMode", "destination"):
        malformed = {**terms, "extra": {**terms["extra"], key: "private-credential"}}
        with pytest.raises(interfaces.InterfaceError) as exc:
            _near_result(malformed, _delivery())
        assert "private-" not in str(exc.value)
    with pytest.raises(interfaces.InterfaceError):
        _near_result(terms, {"success": False, "errorReason": "invalid_exact_near_intents_payment_failed",
                             "extra": {"status": []}})


def test_routed_receipt_without_terms_cannot_fall_back_to_direct_settlement():
    receipt = interfaces.map_record("x402_v2", {"PAYMENT-RESPONSE": _b64(_delivery())})
    assert receipt["payment"]["route"]["state"] == "unselected"
    assert receipt["payment"]["settled"] is False and receipt["cost"] is None


# ── What each call asked for, what answered, and the parts of its tokens (WO-66, WO-67) ─────────


def _batched():
    return [
        _root(inp=30, out=9),
        _call("c1", parent="root", inp=10, out=4, raw={
            "gen_ai.request.model": "qwen-fast", "gen_ai.response.model": "qwen3-8b", "gen_ai.response.id": "r1",
            "gen_ai.provider.name": "qwen.example", "gen_ai.response.finish_reasons": ["length"],
            "gen_ai.usage.cache_read.input_tokens": 6, "gen_ai.usage.reasoning.output_tokens": 3}),
        _call("c2", parent="root", inp=20, out=5, raw={
            "gen_ai.request.model": "qwen-fast", "gen_ai.response.id": "r2", "gen_ai.usage.cache_read.input_tokens": 0}),
        _call("e1", op="embeddings", parent="root", inp=7),
    ]


def test_each_batched_call_keeps_both_names_and_its_own_response():
    out = otel_genai.map_spans({"spans": _batched()})
    first, second, embedding = out["calls"]
    assert (first["requested_model"], first["returned_model"], first["response_id"], first["provider"]) == (
        "qwen-fast", "qwen3-8b", "r1", "qwen.example")
    assert first["finish_reasons"] == ["length"]
    # An answer that names no model leaves it open.
    assert (second["requested_model"], second["returned_model"]) == ("qwen-fast", None)
    assert embedding["operation"] == "embeddings"


def test_token_parts_have_their_own_totals_and_are_not_added_again():
    cost = _tokens(*_batched())
    assert (cost["input_tokens"], cost["output_tokens"], cost["amount"]) == (37, 9, "46")
    # Cached and reasoning tokens are part of the input and output above.
    assert cost["parts"] == {"cache_read_input_tokens": 6, "cache_creation_input_tokens": None, "reasoning_output_tokens": 3}
    assert cost["by_operation"] == {"chat": {"calls": 2, "input_tokens": 30, "output_tokens": 9},
                                    "embeddings": {"calls": 1, "input_tokens": 7, "output_tokens": None}}


def test_batched_calls_sent_again_change_no_total():
    once, again = _tokens(*_batched()), _tokens(*_batched(), *_batched())
    assert once == again
    assert len(otel_genai.map_spans({"spans": [*_batched(), *_batched()]})["calls"]) == 3


def test_a_genuine_retry_is_its_own_call():
    spans = [_root(), _call("t1", parent="root", inp=10, raw={"gen_ai.response.id": "r1", "error.type": "timeout"}),
             _call("t2", parent="root", inp=10, raw={"gen_ai.response.id": "r2"})]
    out = otel_genai.map_spans({"spans": spans})
    assert [c["failed"] for c in out["calls"]] == [True, False] and out["costs"][0]["input_tokens"] == 20
