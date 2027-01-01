"""Provider-neutral model-runtime data models."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from intelligence.model_runtime.models import (
    ModelProvider,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)


def test_model_request_forbids_unknown_fields():
    with pytest.raises(ValidationError):
        ModelRequest(model="x", messages=[], bogus=1)


def test_model_request_defaults():
    req = ModelRequest(model="x", messages=[])
    assert req.messages == []
    assert req.metadata == {}
    assert req.system_prompt is None
    assert req.max_tokens is None
    assert req.temperature is None
    # messages is required
    with pytest.raises(ValidationError):
        ModelRequest(model="x")


def test_token_usage_defaults():
    usage = TokenUsage()
    assert usage.input_tokens == 0
    assert usage.output_tokens == 0
    assert usage.total_tokens == 0
    # total_tokens is independent, not auto-computed from input + output.
    assert TokenUsage(input_tokens=5, output_tokens=7).total_tokens == 0
    assert TokenUsage(input_tokens=5, output_tokens=7, total_tokens=12).total_tokens == 12


def test_model_response_fields():
    usage = TokenUsage(input_tokens=1, output_tokens=2, total_tokens=3)
    resp = ModelResponse(
        content="hello",
        model="claude-haiku-4-5-20251001",
        provider=ModelProvider.ANTHROPIC,
        usage=usage,
        latency_ms=42.5,
        finish_reason="stop",
        raw={"k": "v"},
    )
    assert resp.content == "hello"
    assert resp.model == "claude-haiku-4-5-20251001"
    assert resp.provider == ModelProvider.ANTHROPIC
    assert resp.usage == usage
    assert resp.latency_ms == 42.5
    assert resp.finish_reason == "stop"
    assert resp.raw == {"k": "v"}
    # raw defaults to {} when omitted
    bare = ModelResponse(
        content="c",
        model="m",
        provider=ModelProvider.OPENAI,
        usage=TokenUsage(),
        latency_ms=0.0,
    )
    assert bare.raw == {}
