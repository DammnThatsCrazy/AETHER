"""What a call's own answer says about the model that ran (WO-65, WO-66, WO-68)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from intelligence.model_governance import observed_models as om
from intelligence.model_runtime.adapters.openai import OpenAIModelProvider
from intelligence.model_runtime.models import ModelRequest
from repositories.repos import reset_in_memory_stores
from shared.integration_contracts.origin import parse_origin_record
from value.economic.ai_models import AIInvocationObserved

DAY = datetime(2026, 12, 20, tzinfo=timezone.utc)
SHA = "b968826d9c46dd6066d109eabc6255188de91218"
FILE = "sha256:" + "a1" * 32


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def catalog():
    return om.ObservedModelRepository()


def _answers(monkeypatch, body):
    import httpx

    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real(transport=transport, **kwargs))


async def _qwen(monkeypatch, **body):
    _answers(monkeypatch, {"choices": [{"message": {"content": "hi"}, "finish_reason": "length"}], **body})
    provider = OpenAIModelProvider(api_key="sk-test", model="fast", base_url="https://qwen.example/v1")
    return await provider.complete(ModelRequest(model="qwen-fast", messages=[{"role": "user", "content": "x"}]))


@pytest.mark.asyncio
async def test_a_compatible_endpoint_keeps_both_names_its_protocol_and_its_own_response_id(monkeypatch):
    answer = await _qwen(monkeypatch, id="chatcmpl-7", model="qwen3-8b-instruct-2507")
    assert (answer.requested_model, answer.served_model) == ("qwen-fast", "qwen3-8b-instruct-2507")
    assert (answer.wire_protocol, answer.endpoint, answer.response_id) == (
        "openai_chat_completions", "https://qwen.example/v1", "chatcmpl-7")
    # A reply that was cut off says so.
    assert answer.finish_reason == "length"


@pytest.mark.asyncio
async def test_an_answer_that_names_no_model_leaves_the_served_model_open(monkeypatch):
    answer = await _qwen(monkeypatch)
    assert answer.served_model is None and answer.requested_model == "qwen-fast"


def _observed(**extra):
    return AIInvocationObserved.model_validate({
        "invocation_id": "i1", "tenant_id": "t1", "observed_at": "2026-12-20T10:00:00Z", "task_type": "chat",
        "provider": "qwen.example", "model": "m", "status": "succeeded", "currency": "USD",
        "provenance": {"source": "gateway", "raw_event_hash": "h", "schema_version": "ai.execution.v1"}, **extra})


def test_records_without_the_new_fields_are_still_read():
    old = _observed().model_dump(mode="json")
    assert old["wire_protocol"] is None and old["model_evidence"] is None and old["artifact_digest"] is None
    with pytest.raises(ValueError):
        _observed(artifact_digest="my-model.gguf")


def test_an_origin_record_sent_before_the_new_fields_keeps_its_digest():
    base = {"record_id": "m1", "kind": "model_invocation", "action_id": "a", "invocation_id": "i",
            "occurred_at": "2026-12-20T10:00:00Z", "requested_model": "qwen-fast", "served_model": "qwen3-8b"}
    assert "wire_protocol" not in parse_origin_record(base).model_dump(mode="json")
    new = parse_origin_record({**base, "provider": "qwen.example", "wire_protocol": "openai_chat_completions",
                               "provider_response_id": "chatcmpl-7", "finish_reason": "length"}).model_dump(mode="json")
    assert new["provider_response_id"] == "chatcmpl-7" and new["provider"] == "qwen.example"


# ── A local model file tied to a call ─────────


def _local(digest=FILE, **extra):
    return om.ObservedModel(external_id="Qwen/Qwen3-8B-GGUF", revision=SHA, files=[["q4.gguf", digest]], **extra)


@pytest.mark.asyncio
async def test_a_loaded_file_is_found_in_the_pinned_entry_that_lists_it(catalog):
    await catalog.record([_local()], namespace=om.HUB, at=DAY)
    found = await catalog.find_file(FILE, at=DAY + timedelta(days=1))
    assert found == {"state": "matched", "namespace": om.HUB, "external_id": "Qwen/Qwen3-8B-GGUF", "revision": SHA,
                     "file": "q4.gguf", "also_listed_by": []}
    # A later revision with another file does not take the match away: that is what ran that day.
    await catalog.record([_local("sha256:" + "b2" * 32)], namespace=om.HUB, at=DAY + timedelta(days=2))
    assert (await catalog.find_file(FILE, at=DAY + timedelta(days=3)))["revision"] == SHA
    assert (await catalog.find_file("sha256:" + "c3" * 32, at=DAY))["state"] == "not_listed"


@pytest.mark.asyncio
async def test_a_file_that_several_models_list_names_them_all(catalog):
    await catalog.record([_local(), om.ObservedModel(external_id="copy/of-it", revision="r2", files=[["m.gguf", FILE]])],
                         namespace=om.HUB, at=DAY)
    found = await catalog.find_file(FILE, at=DAY)
    assert found["state"] == "ambiguous" and found["external_id"] is None and len(found["also_listed_by"]) == 2


@pytest.mark.asyncio
async def test_the_run_says_which_file_ran_and_a_hosted_name_never_does():
    from actions.agent.execution_explain import ExecutionExplainReader
    from tests.unit.test_execution_explain import ACTION, TENANT, FakeSources, _fact

    class Files(FakeSources):
        async def model_file(self, tenant_id, digest, at):
            return {"state": "matched", "external_id": "Qwen/Qwen3-8B-GGUF", "revision": SHA, "digest_seen": digest}

    facts = [
        _fact("local", provider="llama.cpp", model="local", compute_site="device", artifact_digest=FILE,
              artifact_format="gguf", quantization="q4_k_m", adapter_digests=["sha256:" + "d4" * 32]),
        _fact("hosted", provider="deepinfra", model="Qwen/Qwen3-8B", wire_protocol="openai_chat_completions",
              provider_response_id="r-9", finish_reason="stop", endpoint="https://api.example/v1"),
        _fact("silent", provider="qwen.example", model="qwen-fast", requested_model="qwen-fast", model_evidence="requested"),
    ]
    result = await ExecutionExplainReader(Files(facts=facts)).explain(TENANT, ACTION, workflow_run_id="run-1")
    calls = {a["invocation_id"]: a for a in result["attempts"]}
    assert calls["local"]["model_file"]["revision"] == SHA and calls["local"]["quantization"] == "q4_k_m"
    assert calls["hosted"]["model_file"] is None and calls["hosted"]["provider_response_id"] == "r-9"
    # Nobody said which model answered, so none is named; the one asked for is still there.
    silent = calls["silent"]
    assert (silent["model"], silent["requested_model"]) == (None, "qwen-fast")
    assert silent["grades"]["model"] == "unavailable" and silent["model_record"] is None


# ── A vendor's own list, and a workspace's private one ─────────


@pytest.mark.asyncio
async def test_a_vendors_list_is_read_without_guessing_what_it_leaves_out(catalog):
    models = om.from_vendor_list({"data": [
        {"id": "gpt-x-2026-11-01", "owned_by": "openai", "created": 1764547200},
        {"id": "claude-y", "display_name": "Y", "created_at": "2026-11-02T00:00:00Z"}, {"object": "model"}]})
    assert [m.external_id for m in models] == ["gpt-x-2026-11-01", "claude-y"]
    await catalog.record(models, namespace="openai", at=DAY, complete=True)
    entry = await catalog.lookup("openai", "gpt-x-2026-11-01", at=DAY)
    assert entry["state"] == "matched" and {"revision", "license", "parents"} <= set(entry["unknown"])
    # The next whole list leaves one out: it is closed, and what was known stays.
    await catalog.record(models[:1], namespace="openai", at=DAY + timedelta(days=1), complete=True)
    assert (await catalog.lookup("openai", "claude-y", at=DAY + timedelta(days=1)))["state"] == "removed"


@pytest.mark.asyncio
async def test_a_vendor_that_cannot_be_read_keeps_its_last_list(catalog):
    async def fetch(vendor):
        if vendor == "anthropic":
            raise ConnectionError("down")
        return {"data": [{"id": "gpt-x"}]}

    await catalog.record([om.ObservedModel("claude-y")], namespace="anthropic", at=DAY)
    out = await om.refresh_vendors(["openai", "anthropic"], fetch=fetch, repo=catalog, at=DAY + timedelta(days=1))
    assert out["failed"] == 1 and out["added"] == 1
    assert (await catalog.lookup("anthropic", "claude-y", at=DAY + timedelta(days=2)))["state"] == "matched"


@pytest.fixture
def client(monkeypatch):
    from intelligence.model_governance.observed_routes import router
    from shared.common.common import AetherError
    from fastapi.responses import JSONResponse

    app = FastAPI()
    app.include_router(router)

    @app.exception_handler(AetherError)
    async def _error(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=getattr(exc, "status_code", 400))

    @app.middleware("http")
    async def _tenant(request, call_next):
        allowed = request.headers.get("x-may", "read,write").split(",")

        def need(permission):
            if permission not in allowed:
                from shared.common.common import ForbiddenError
                raise ForbiddenError(permission)

        request.state.tenant = SimpleNamespace(tenant_id=request.headers.get("x-tenant", "t1"), permissions=allowed,
                                               require_permission=need, has_permission=lambda p: p in allowed)
        return await call_next(request)

    return TestClient(app)


def test_a_workspace_keeps_its_own_private_list(client, monkeypatch):
    path = "/v1/observed-models/acme-registry"
    body = {"models": [{"id": "acme/secret-7b", "revision": "r1", "files": [{"name": "w.gguf", "sha256": "a1" * 32}]}]}
    saved = client.put(path, json=body)
    assert saved.status_code == 200 and saved.json()["data"]["added"] == 1
    assert client.get(path, params={"id": "acme/secret-7b"}).json()["data"]["state"] == "matched"
    assert client.get(path, params={"id": "acme/secret-7b"}, headers={"x-tenant": "t2"}).json()["data"]["state"] == "unknown"
    assert client.put(path, json=body, headers={"x-may": "read"}).status_code == 403
    assert client.put(path, json={"models": [], "complete": True}).status_code == 422
    assert client.put(path, json={"models": [{"id": "x", "weights": "…"}]}).status_code == 422


@pytest.mark.asyncio
async def test_no_private_name_is_ever_sent_to_a_public_source(catalog):
    await catalog.record([_local(), om.ObservedModel("acme/secret-7b")], namespace=om.HUB, at=DAY, tenant_id="t1")
    asked = []

    async def fetch(model_id):
        asked.append(model_id)
        return None

    await om.refresh_hub(["Qwen/Qwen3-8B"], fetch=fetch, repo=catalog, at=DAY)
    await catalog.lookup(om.HUB, "acme/secret-7b", at=DAY, tenant_id="t2")
    assert asked == ["Qwen/Qwen3-8B"]
    assert (await catalog.find_file(FILE, at=DAY, tenant_id="t2"))["state"] == "not_listed"
    assert (await catalog.find_file(FILE, at=DAY, tenant_id="t1"))["state"] == "matched"


def test_hub_files_carry_the_digest_of_their_weights():
    item = {"id": "a/b", "siblings": [{"rfilename": "q4.gguf", "lfs": {"sha256": "a1" * 32}}, {"rfilename": "README.md"}]}
    assert om.from_hub(item).files == [["q4.gguf", FILE]]
    assert om.from_hub({"id": "a/b"}).files is None
    json.dumps(om.from_hub(item).files)
