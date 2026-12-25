"""Noesis AI telemetry: emits facts, flag-gated, fail-open, no prompt content."""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from intelligence.noesis.ai_telemetry import record_noesis_invocation  # noqa: E402
from value.economic import ai_aggregation  # noqa: E402
from .factories import new_tenant  # noqa: E402

pytestmark = pytest.mark.asyncio(loop_scope="function")


class TestRecordNoesisInvocation:
    async def test_records_fact_when_enabled(self, ai_flags_on):
        tenant = new_tenant()
        await record_noesis_invocation(
            tenant_id=tenant, provider="anthropic", model="claude-haiku-4-5",
            status="succeeded", input_tokens=640, output_tokens=120,
            latency_ms=850.0, retry_count=0,
        )
        facts = await ai_aggregation.list_facts(tenant)
        assert len(facts) == 1
        fact = facts[0]
        assert fact["task_type"] == "noesis_plan"
        assert fact["provider"] == "anthropic"
        assert fact["provenance"]["source"] == "noesis"
        assert fact["input_tokens"] == 640
        assert fact["output_tokens"] == 120
        assert fact["contains_prompt_content"] is False
        assert fact["contains_completion_content"] is False

    async def test_seeded_card_prices_noesis_invocation(self, ai_flags_on):
        from value.economic.ai_pricing import get_price_card_registry
        await get_price_card_registry().ensure_seed_cards()
        tenant = new_tenant()
        await record_noesis_invocation(
            tenant_id=tenant, provider="anthropic", model="claude-haiku-4-5",
            input_tokens=1000, output_tokens=1000, latency_ms=100.0,
        )
        fact = (await ai_aggregation.list_facts(tenant))[0]
        assert fact["cost_basis"] == "calculated"
        assert fact["selected_cost"] == pytest.approx(0.006)  # 0.001 + 0.005
        assert fact["currency"] == "USD"

    async def test_flag_off_writes_nothing(self, ai_flags_off):
        tenant = new_tenant()
        await record_noesis_invocation(
            tenant_id=tenant, provider="anthropic", model="claude-haiku-4-5",
            input_tokens=100, output_tokens=10,
        )
        assert await ai_aggregation.list_facts(tenant) == []

    async def test_fail_open_never_raises(self, ai_flags_on, monkeypatch):
        async def _boom(*args, **kwargs):
            raise RuntimeError("store down")

        monkeypatch.setattr(
            "ingestion.silver.projectors.ai_invocation_projector.write_execution_fact",
            _boom,
        )
        # Must not raise despite the write failing
        await record_noesis_invocation(
            tenant_id=new_tenant(), provider="anthropic", model="claude-haiku-4-5",
            input_tokens=1, output_tokens=1,
        )

    async def test_no_prompt_content_anywhere_in_fact(self, ai_flags_on):
        tenant = new_tenant()
        await record_noesis_invocation(
            tenant_id=tenant, provider="openai", model="gpt-4o-mini",
            input_tokens=10, output_tokens=5,
        )
        fact = (await ai_aggregation.list_facts(tenant))[0]
        flat = json.dumps(fact).lower()
        for banned in ("prompt_text", "completion_text", "chain_of_thought", '"messages"'):
            assert banned not in flat

    async def test_unknown_status_recorded_as_failed(self, ai_flags_on):
        tenant = new_tenant()
        await record_noesis_invocation(
            tenant_id=tenant, provider="openai", model="gpt-4o-mini", status="exploded",
        )
        fact = (await ai_aggregation.list_facts(tenant))[0]
        assert fact["status"] == "failed"


class TestProviderIntegration:
    async def test_anthropic_provider_records_invocation(self, ai_flags_on, monkeypatch):
        monkeypatch.setenv("NOESIS_LLM_ENABLED", "true")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

        from intelligence.noesis.provider import AnthropicNoesisPlanProvider
        from intelligence.noesis.models import NoesisQueryRequest

        class FakeBudget:
            async def check_and_reserve(self, tenant_id, tokens):
                return True

            async def release(self, tenant_id, tokens):
                return None

            async def charge(self, tenant_id, tokens):
                return None

        provider = AnthropicNoesisPlanProvider(budget=FakeBudget())

        async def _fake_call_api(user_message):
            return {
                "text": "not-a-plan",
                "tokens_used": 100,
                "input_tokens": 80,
                "output_tokens": 20,
            }

        monkeypatch.setattr(provider, "_call_api", _fake_call_api)
        tenant = new_tenant()
        request = NoesisQueryRequest(message="how many entities do we have?", surface="aether")
        plan = await provider.plan(request, tenant)
        assert plan is None  # invalid JSON → no plan, planning unaffected

        facts = await ai_aggregation.list_facts(tenant)
        assert len(facts) == 1
        assert facts[0]["provider"] == "anthropic"
        assert facts[0]["input_tokens"] == 80
        assert facts[0]["output_tokens"] == 20
        assert facts[0]["status"] == "succeeded"
        assert facts[0]["latency_ms"] is not None

    async def test_the_fact_names_the_model_that_answered_and_is_priced_by_the_one_asked_for(self, ai_flags_on, monkeypatch):
        from types import SimpleNamespace

        from intelligence.model_runtime.models import ModelProvider, ModelResponse, TokenUsage
        from intelligence.noesis import provider as noesis
        from intelligence.noesis.models import NoesisQueryRequest
        from value.economic.ai_pricing import get_price_card_registry

        await get_price_card_registry().ensure_seed_cards()

        async def go(*_args):
            return True

        async def answer(_self, request):
            served = answer.served
            return ModelResponse(
                content="{}", model=served or request.model, served_model=served, requested_model=request.model,
                response_id="msg_7", wire_protocol="anthropic_messages", finish_reason="end_turn",
                provider=ModelProvider.ANTHROPIC, latency_ms=1, usage=TokenUsage(input_tokens=1000, output_tokens=1000))

        monkeypatch.setattr(noesis.AnthropicModelProvider, "complete", answer)
        monkeypatch.setenv("NOESIS_LLM_ENABLED", "true")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
        budget = SimpleNamespace(check_and_reserve=go, release=go, charge=go)
        provider = noesis.AnthropicNoesisPlanProvider(budget=budget)
        provider.model = "claude-haiku-4-5"
        for served, model, evidence in (("claude-haiku-4-5-20251001", "claude-haiku-4-5-20251001", "provider_response"),
                                        (None, "claude-haiku-4-5", "requested")):
            answer.served = served
            tenant = new_tenant()
            await provider.plan(NoesisQueryRequest(message="how many?", surface="aether"), tenant)
            [fact] = await ai_aggregation.list_facts(tenant)
            assert (fact["model"], fact["requested_model"], fact["model_evidence"]) == (model, "claude-haiku-4-5", evidence)
            assert (fact["provider_response_id"], fact["wire_protocol"], fact["finish_reason"]) == (
                "msg_7", "anthropic_messages", "end_turn")
            assert fact["cost_basis"] == "calculated" and fact["selected_cost"] == pytest.approx(0.006)


async def test_another_model_is_never_priced_as_the_one_asked_for(ai_flags_on):
    from types import SimpleNamespace

    from value.economic.ai_pricing import get_price_card_registry

    await get_price_card_registry().ensure_seed_cards()
    tenant = new_tenant()
    other = SimpleNamespace(served_model="something-else", response_id=None, wire_protocol=None, endpoint=None, finish_reason=None)
    await record_noesis_invocation(tenant_id=tenant, provider="anthropic", model="claude-haiku-4-5",
                                   input_tokens=1000, output_tokens=1000, answer=other)
    [fact] = await ai_aggregation.list_facts(tenant)
    assert (fact["model"], fact["cost_basis"], fact["selected_cost"]) == ("something-else", "unknown", None)
