"""WO-15 3.4: decoders, language detection, the three-layer render and cached translation."""
from __future__ import annotations

import base64
import gzip
import json
import zlib

import pytest

from actions.agent_communication.capture import from_report
from actions.agent_communication.renderer import decode, detect_language, render
from actions.agent_communication.service import AgentCommunicationService, PayloadUnavailable
from actions.agent_communication.translation import TranslationUnavailable, Translator
from actions.agent_communication.graph import CommunicationGraphProjector
from repositories import repos

TENANT = "tenant-1"


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def test_decoder_chain_unwraps_base64_gzip_text():
    inner = "Transfer the funds after the audit closes.".encode()
    wrapped = base64.b64encode(gzip.compress(inner))
    result = decode(wrapped)
    assert result.chain == ("base64", "gzip") and result.text == inner.decode()


@pytest.mark.parametrize("body, chain", [
    (b"48656c6c6f2c20776f726c6421204865782074657874", ("hex",)),
    (zlib.compress(b"plain words inside deflate"), ("deflate",)),
    (b"name%3Dalpha%26target%3Dbeta", ("url",)),
])
def test_single_step_decoders(body, chain):
    assert decode(body).chain == chain and decode(body).text


def test_jwt_is_decoded_unverified():
    def seg(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    token = f"{seg({'alg': 'HS256'})}.{seg({'sub': 'agent-7', 'scope': 'orders'})}.sig"
    result = decode(token.encode())
    assert result.chain == ("jwt_unverified",)
    assert json.loads(result.text)["payload"]["sub"] == "agent-7"
    assert json.loads(result.text)["signature_verified"] is False


def test_envelopes_expose_their_visible_text():
    mcp = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "search", "arguments": {"query": "refund policy"}}}
    assert decode(json.dumps(mcp).encode()).extracted_from == "mcp_jsonrpc"
    a2a = {"jsonrpc": "2.0", "method": "message/send",
           "params": {"message": {"parts": [{"kind": "text", "text": "hola equipo"}]}}}
    out = decode(json.dumps(a2a).encode())
    assert out.extracted_from == "a2a_task" and out.text == "hola equipo"


def test_random_bytes_stay_undecoded_with_a_reason():
    result = decode(bytes(range(0, 256, 7)) * 3)
    assert result.text is None and result.stop_reason == "unknown_encoding"


@pytest.mark.parametrize("text, language", [
    ("The agent sent the order to the warehouse and it is waiting for the invoice.", "en"),
    ("El agente envió el pedido al almacén y está esperando la factura de los clientes.", "es"),
    ("Der Agent hat die Bestellung an das Lager geschickt und es ist nicht fertig.", "de"),
    ("エージェントは注文を倉庫に送信しました。", "ja"),
    ("Агент отправил заказ на склад и ждет счет.", "ru"),
])
def test_language_detection(text, language):
    assert detect_language(text).language == language


def test_too_little_text_has_no_language():
    assert detect_language("ok 42").language is None


def test_layers_are_never_merged():
    row = {"observation_id": "m-1", "payload_digest": "a" * 64, "payload_kind": "binary",
           "decode_state": "opaque", "opaque_reason": "unknown_encoding", "fingerprint": {"shape": "base64_like"}}
    body = base64.b64encode("Please review the shipment schedule for the client.".encode())
    view = render(row, body, interpretations=[{"method": "structural_cluster"}])
    assert view["source_evidence"]["decode_state"] == "opaque"
    assert "text" not in view["source_evidence"]
    assert view["decoded_content"]["decoder_chain"] == ["base64"]
    assert view["decoded_content"]["language"] == "en"
    assert view["interpretation"] == [{"method": "structural_cluster"}]


class RecordingAudit:
    def __init__(self):
        self.entries = []

    async def record(self, **kw):
        self.entries.append(kw)


class FakeModel:
    def __init__(self):
        self.calls = []

    async def __call__(self, tenant_id, model_id, prompt):
        self.calls.append((tenant_id, model_id, prompt))
        return "Hello team, please check the order.", "model-v1", 30, 10


class NoBindings:
    async def find_many(self, **_kw):
        return []


async def _noop_persist(*_a, **_kw):
    return None


def _service(model_id="translate-model", call=None, audit=None):
    return AgentCommunicationService(
        crosswalk_repo=NoBindings(), audit=audit or RecordingAudit(),
        graph=CommunicationGraphProjector(_noop_persist),
        translator=Translator(model_id=model_id, call=call or FakeModel()))


def _report(oid="m-1", text="Hola equipo, por favor revisen el pedido de los clientes."):
    return {"observation_id": oid, "occurred_at": "2026-12-01T10:00:00Z", "sender": "a", "recipients": ["b"],
            "channel": "direct_message", "transport": "a2a", "payload_text": text}


async def test_ingest_detects_language_on_visible_text():
    service = _service()
    await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    row = await service.get(TENANT, "m-1")
    assert row["language"] == "es" and row["language_confidence"] >= 0.5


async def test_translation_is_cached_per_digest_and_language_and_audited():
    model, audit = FakeModel(), RecordingAudit()
    service = _service(call=model, audit=audit)
    await service.ingest(TENANT, [from_report(TENANT, _report("m-1")), from_report(TENANT, _report("m-2"))],
                         source="report")
    first = await service.translate(TENANT, "m-1", actor_id="u", target_language="en")
    second = await service.translate(TENANT, "m-2", actor_id="u", target_language="en")
    assert first["cached"] is False and second["cached"] is True and len(model.calls) == 1
    assert first["layer"] == "decoded_content" and first["method"] == "translation_model"
    assert first["uncertain"] is False and first["text"].startswith("Hello")
    assert "<text>" in model.calls[0][2]
    cache = await service.translator.cache.get(TENANT, (await service.get(TENANT, "m-1"))["payload_digest"], "en")
    assert cache["observation_ids"] == ["m-1", "m-2"]
    view = await service.render(TENANT, "m-1", actor_id="u", target_language="en")
    assert view["decoded_content"]["translation"]["text"].startswith("Hello")
    assert [e["action"] for e in audit.entries] == ["translate", "translate", "render"]


async def test_translation_needs_a_configured_model_and_decoded_text():
    service = _service(model_id="")
    await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    with pytest.raises(TranslationUnavailable) as exc:
        await service.translate(TENANT, "m-1", actor_id="u", target_language="en")
    assert exc.value.code == "translation_not_configured"
    blob = base64.b64encode(bytes(range(0, 256, 5)) * 4).decode()
    await service.ingest(TENANT, [from_report(TENANT, _report("m-9", blob))], source="report")
    with pytest.raises(TranslationUnavailable) as exc:
        await service.translate(TENANT, "m-9", actor_id="u", target_language="en")
    assert exc.value.code == "nothing_decoded"
    with pytest.raises(PayloadUnavailable):
        await service.render(TENANT, "unknown", actor_id="u")


async def test_runtime_call_reserves_meters_and_settles(monkeypatch):
    from types import SimpleNamespace

    from actions.agent_communication import translation
    from billing.billing import revops
    from intelligence.model_runtime import providers, tenant_state
    from shared.model_governance import generated_model_registry

    events = []
    monkeypatch.setattr(generated_model_registry, "MODEL_REGISTRY_MODELS",
                        [{"modelId": "translate-model", "provider": "anthropic"}])

    async def entitled(_t, _m):
        return True

    async def reserve(_t, _r, estimate):
        events.append(("reserve", estimate))
        return True

    async def settle(_t, _r, used, *, release=False):
        events.append(("settle", used, release))

    class Runtime:
        async def complete(self, tenant_id, request, *, provider=None):
            events.append(("complete", request.metadata["purpose"], provider))
            return SimpleNamespace(content="hi", model="translate-model-2026",
                                   usage=SimpleNamespace(input_tokens=12, output_tokens=3))

    class Metering:
        async def record_event(self, event):
            events.append(("meter", event.quantity, event.metadata["purpose"]))

    monkeypatch.setattr(translation, "_entitled", entitled)
    monkeypatch.setattr(tenant_state, "reserve_token_budget", reserve)
    monkeypatch.setattr(tenant_state, "settle_token_budget", settle)
    monkeypatch.setattr(providers, "get_runtime", lambda: Runtime())
    monkeypatch.setattr(revops, "MeteringService", Metering)
    text, model, used_in, used_out = await translation.runtime_call(TENANT, "translate-model", "prompt")
    assert (text, model, used_in, used_out) == ("hi", "translate-model-2026", 12, 3)
    assert [e[0] for e in events] == ["reserve", "complete", "meter", "settle"]
    assert events[1][1] == "agent_communication_translation" and events[3] == ("settle", 15, False)

    async def refuse(_t, _r, _e):
        return False

    monkeypatch.setattr(tenant_state, "reserve_token_budget", refuse)
    with pytest.raises(TranslationUnavailable) as exc:
        await translation.runtime_call(TENANT, "translate-model", "prompt")
    assert exc.value.code == "model_token_budget_exceeded"


@pytest.mark.parametrize("compress", [gzip.compress, zlib.compress])
def test_a_compression_bomb_stops_at_the_size_limit_without_inflating_everything(compress, monkeypatch):
    from actions.agent_communication import renderer

    seen = []
    real = zlib.decompressobj

    class _Spy:
        def __init__(self, *args, **kwargs):
            self._inner = real(*args, **kwargs)

        def decompress(self, data, max_length=0):
            seen.append(max_length)
            return self._inner.decompress(data, max_length)

        @property
        def eof(self):
            return self._inner.eof

    monkeypatch.setattr(renderer.zlib, "decompressobj", _Spy)
    bomb = compress(b"\0" * (64 * 1024 * 1024))
    result = decode(bomb)
    assert result.stop_reason == "decoded_size_limit" and result.data == b""
    assert seen == [renderer.MAX_DECODED_BYTES + 1]


def test_every_gzip_member_is_decoded():
    body = gzip.compress(b"First instruction.\n") + gzip.compress(b"Second instruction.\n")
    result = decode(body)
    assert result.chain == ("gzip",) and result.stop_reason is None
    assert result.text == "First instruction.\nSecond instruction.\n" == gzip.decompress(body).decode()


def test_percent_escaped_binary_reaches_the_next_decoder_intact():
    from urllib.parse import quote_from_bytes

    body = quote_from_bytes(gzip.compress(b"Hidden instruction.")).encode()
    result = decode(body)
    assert result.chain == ("url", "gzip") and result.stop_reason is None
    assert result.text == "Hidden instruction."


def test_percent_escaped_invalid_utf8_is_never_rendered_as_replacement_text():
    result = decode(b"%FF%FE")
    assert result.chain == ("url",)
    assert result.text is None and result.stop_reason is not None
    assert "\ufffd" not in (result.text or "")


def test_gzip_members_share_one_size_limit():
    from actions.agent_communication import renderer

    half = b"\0" * (renderer.MAX_DECODED_BYTES // 2 + 1)
    body = gzip.compress(half) + gzip.compress(half)  # each fits, together they do not
    result = decode(body)
    assert result.stop_reason == "decoded_size_limit" and result.data == b""


def test_bytes_after_a_gzip_member_are_not_dropped_as_if_decoded():
    body = gzip.compress(b"First instruction.\n") + b"trailing bytes that are not gzip"
    result = decode(body)
    assert result.chain == () and result.stop_reason == "unknown_encoding"


def test_a_truncated_gzip_stream_stops_the_chain():
    body = gzip.compress(b"hello agents " * 100)[:-12]
    result = decode(body)
    assert result.chain == () and result.stop_reason == "unknown_encoding"


@pytest.mark.parametrize("body,expected", [
    (b"________________", b"\xff" * 12),
    (b"-_v7-_v7-_v7-_v7", base64.urlsafe_b64decode("-_v7-_v7-_v7-_v7")),
])
def test_url_safe_base64_is_decoded_exactly_never_by_the_standard_alphabet(body, expected):
    from actions.agent_communication.renderer import _b64

    assert _b64(body.decode()) == expected
    result = decode(body)
    assert result.chain[:1] == ("base64",) and result.data == expected


def test_standard_base64_still_decodes():
    from actions.agent_communication.renderer import _b64

    assert _b64(base64.b64encode(b"\xfb\xff hello").decode()) == b"\xfb\xff hello"
    assert _b64("not base64!") is None
