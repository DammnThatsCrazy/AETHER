"""WO-15 3.1 / 3.2 / 3.7a: agent communication capture, crosswalk resolution, storage and audited opens."""
from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from actions.agent_communication import capture, routes
from actions.agent_communication.graph import CommunicationGraphProjector, build_mutations
from actions.agent_communication.capture import CaptureError, classify, from_a2a, from_otel_spans, from_report
from actions.agent_communication.resolution import resolve_observation
from actions.agent_communication.service import AgentCommunicationService, PayloadUnavailable
from repositories import repos
from shared.auth.auth import Role, TenantContext
from tenancy.surfaces import assignment
from tenancy.surfaces.registry import SurfaceRegistry

TENANT = "tenant-1"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


class FakeBindings:
    """The deployment crosswalk: exact, tenant-admin-explicit, active bindings."""

    def __init__(self, pairs: dict[str, str], *, fail: bool = False) -> None:
        self.rows = [{
            "tenant_id": TENANT, "source_agent_ref": ref, "canonical_agent_entity_id": canonical,
            "status": "active", "binding_authority": "tenant_admin_explicit", "id": f"b-{ref}",
        } for ref, canonical in pairs.items()]
        self.fail = fail

    async def find_many(self, filters=None, limit=50, **_kw):
        if self.fail:
            raise RuntimeError("crosswalk down")
        return [r for r in self.rows if all(r.get(k) == v for k, v in (filters or {}).items())][:limit]


class RecordingAudit:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    async def record(self, **kwargs):
        self.entries.append(kwargs)


def _report(**overrides):
    report = {
        "observation_id": "m-1", "occurred_at": "2026-12-01T10:00:00Z", "sender": "planner-runtime",
        "recipients": ["writer-runtime"], "channel": "direct_message", "transport": "mcp",
        "run_id": "run-1", "payload_text": "Draft the refund email for order 42.",
    }
    report.update(overrides)
    return report


# ── Capture and classification ───────────────────────────────────────────────

@pytest.mark.parametrize("claimed", ["signed_runtime_metadata", "trusted_registry", "runtime_self_report"])
def test_a_reported_declaration_is_recorded_as_a_self_report(claimed):
    # Nothing on the report path verifies a signature or a registry, so a
    # report naming a stronger source is still the reporter's own word.
    captured = from_report(TENANT, _report(declared_model="invented-model", declared_source=claimed))
    obs = captured.observation
    assert obs.declared_source == "runtime_self_report"
    assert obs.declaration_claim_state == "reported_unverified"


def test_an_unknown_declared_source_is_still_refused():
    with pytest.raises(CaptureError):
        from_report(TENANT, _report(declared_model="m", declared_source="made_up"))


def test_report_with_visible_text_is_decoded_natural_language():
    item = from_report(TENANT, _report())
    obs = item.observation
    assert (obs.payload_kind, obs.decode_state, obs.opaque_reason) == ("natural_language", "decoded", None)
    assert obs.payload_digest == hashlib.sha256(b"Draft the refund email for order 42.").hexdigest()
    assert item.fingerprint.shape == "text" and item.payload.startswith(b"Draft")


def test_missing_payload_is_not_captured_with_a_reason():
    item = from_report(TENANT, _report(payload_text=None))
    assert item.observation.decode_state == "not_captured"
    assert item.observation.opaque_reason == "payload_not_supplied"
    assert item.payload is None and item.fingerprint is None


def test_shape_decides_the_decode_state_not_the_reporter():
    blob = base64.b64encode(bytes(range(256)) * 2).decode()
    opaque = from_report(TENANT, _report(payload_text=blob, payload_kind="natural_language"))
    assert (opaque.observation.payload_kind, opaque.observation.decode_state,
            opaque.observation.opaque_reason) == ("binary", "opaque", "unknown_encoding")
    vector = from_report(TENANT, _report(payload_json=[0.1, 0.2, 0.3], payload_text=None))
    assert (vector.observation.payload_kind, vector.observation.opaque_reason) == ("vector", "vector_without_decoder")
    secret = from_report(TENANT, _report(encrypted=True))
    assert (secret.observation.payload_kind, secret.observation.opaque_reason) == ("encrypted", "encrypted")
    code = from_report(TENANT, _report(payload_text="def f(): return 1", payload_kind="code"))
    assert code.observation.payload_kind == "code" and code.observation.decode_state == "decoded"


def test_classify_without_payload_keeps_a_declared_kind():
    assert classify(None, declared_kind="vector")[:3] == ("vector", "not_captured", "payload_not_supplied")


@pytest.mark.parametrize("override, message", [
    ({"unexpected": 1}, "unknown report fields"),
    ({"channel": "carrier_pigeon"}, "channel must be one of"),
    ({"recipients": []}, "recipients is a non-empty list"),
    ({"payload_json": {"a": 1}}, "at most one of"),
    ({"occurred_at": "2026-12-01T10:00:00"}, "must carry a timezone"),
    ({"channel": "shared_resource", "resource_operation": "write"}, "resource_ref is required"),
    ({"channel": "shared_resource"}, "names resource_operation"),
    ({"resource_operation": "read"}, "only for shared_resource"),
    ({"declared_model": "m-1"}, "names its declared_source"),
])
def test_bad_reports_are_rejected_with_a_reason(override, message):
    with pytest.raises(CaptureError, match=message):
        from_report(TENANT, _report(**override))


def test_shared_resource_write_carries_its_revision_and_group_scope():
    item = from_report(TENANT, _report(
        channel="shared_resource", transport="provider", recipients=["agent-b", "agent-c"],
        resource_ref="notion:page/123", resource_revision="r7", resource_operation="write"))
    assert item.observation.recipient_scope == "group"
    assert (item.observation.resource_ref, item.observation.resource_revision) == ("notion:page/123", "r7")


def _span(span_id, op, *, parent=None, agent=None, tool=None, extra=None):
    attrs = [{"key": "gen_ai.operation.name", "value": {"stringValue": op}}]
    if agent:
        attrs.append({"key": "gen_ai.agent.id", "value": {"stringValue": agent}})
    if tool:
        attrs.append({"key": "gen_ai.tool.name", "value": {"stringValue": tool}})
    for key, value in (extra or {}).items():
        attrs.append({"key": key, "value": {"stringValue": value}})
    span = {"traceId": "trace-1", "spanId": span_id, "startTimeUnixNano": str(1_764_583_200_000_000_000),
            "attributes": attrs}
    if parent:
        span["parentSpanId"] = parent
    return span


def test_otel_genai_spans_become_messages_and_tool_calls():
    body = {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "crew-runtime"}}]},
        "scopeSpans": [{"spans": [
            _span("s1", "invoke_agent", agent="planner"),
            _span("s2", "invoke_agent", parent="s1", agent="researcher",
                  extra={"gen_ai.input.messages": "find three sources"}),
            _span("s3", "execute_tool", parent="s2", tool="web_search"),
            _span("s4", "chat", parent="s2"),
        ]}],
    }]}
    captured, rejected = from_otel_spans(TENANT, body)
    by_id = {c.observation.observation_id: c.observation for c in captured}
    # s1 has no ancestor naming a sender in this batch: rejected, never guessed.
    assert [r.reason for r in rejected] == ["no ancestor span in the batch names the sending agent"]
    message = by_id["otel:trace-1:s2"]
    assert (message.sender, message.recipients, message.channel) == ("planner", ("researcher",), "direct_message")
    assert message.decode_state == "decoded" and message.delegation_id == "s2"
    assert message.declared_runtime == "crew-runtime" and message.declaration_claim_state == "reported_unverified"
    tool = by_id["otel:trace-1:s3"]
    assert (tool.sender, tool.recipients, tool.channel) == ("researcher", ("tool:web_search",), "tool_call")
    assert tool.decode_state == "not_captured" and tool.run_id == "trace-1"
    assert "otel:trace-1:s4" not in by_id


def test_otel_senders_are_found_only_within_the_spans_own_trace():
    # Span ids are unique per trace: both traces use "root" and "child". Each
    # child's sender must come from its own trace's root, whatever the order.
    def in_trace(trace, span):
        return {**span, "traceId": trace}

    body = {"resourceSpans": [{"scopeSpans": [{"spans": [
        in_trace("trace-a", _span("root", "invoke_agent", agent="planner-a")),
        in_trace("trace-b", _span("root", "invoke_agent", agent="planner-b")),
        in_trace("trace-a", _span("child", "invoke_agent", parent="root", agent="worker-a")),
        in_trace("trace-b", _span("child", "invoke_agent", parent="root", agent="worker-b")),
        in_trace("trace-c", _span("orphan", "invoke_agent", parent="root", agent="worker-c")),
    ]}]}]}
    captured, rejected = from_otel_spans(TENANT, body)
    senders = {c.observation.observation_id: c.observation.sender for c in captured}
    assert senders == {"otel:trace-a:child": "planner-a", "otel:trace-b:child": "planner-b"}
    # trace-c has no "root" of its own: rejected, never borrowed from another trace.
    assert len(rejected) == 3


def test_otel_body_without_spans_is_refused():
    with pytest.raises(CaptureError):
        from_otel_spans(TENANT, {"nothing": []})


def test_a2a_message_send_is_a_direct_message():
    envelope = {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": {
        "messageId": "msg-9", "contextId": "ctx-1", "taskId": "task-3",
        "parts": [{"kind": "text", "text": "Bonjour, peux-tu vérifier la commande ?"}]}}}
    item = from_a2a(TENANT, envelope, sender="agent-a", recipient="agent-b", occurred_at="2026-12-01T10:00:00Z")
    obs = item.observation
    assert obs.observation_id == "a2a:msg-9" and obs.transport == "a2a"
    assert (obs.run_id, obs.task_id) == ("ctx-1", "task-3")
    assert obs.payload_kind == "natural_language" and item.payload.decode("utf-8").startswith("Bonjour")
    with pytest.raises(CaptureError):
        from_a2a(TENANT, {**envelope, "method": "tasks/cancel"}, sender="a", recipient="b",
                 occurred_at="2026-12-01T10:00:00Z")


# ── Crosswalk resolution ─────────────────────────────────────────────────────

async def test_resolution_uses_only_exact_bindings_and_never_guesses():
    item = from_report(TENANT, _report(recipients=["writer-runtime", "tool:send_email"], recipient_scope="group"))
    resolved = await resolve_observation(item.observation, repo=FakeBindings({"planner-runtime": "agent:planner"}))
    assert resolved["sender"] == {"ref": "planner-runtime", "status": "resolved",
                                  "canonical_agent_entity_id": "agent:planner", "binding_ids": ["b-planner-runtime"]}
    statuses = {r["ref"]: r["status"] for r in resolved["recipients"]}
    assert statuses == {"writer-runtime": "unresolved", "tool:send_email": "not_agent"}
    failed = await resolve_observation(item.observation, repo=FakeBindings({}, fail=True))
    assert failed["sender"]["status"] == "lookup_failed"


# ── Ingest, storage, surfaces and the audited payload open ───────────────────

class RecordingGraph:
    def __init__(self) -> None:
        self.batches: list[list] = []

    async def __call__(self, mutations, *, tenant_id, trace_id):
        self.batches.append(mutations)
        return SimpleNamespace(graph_projection_status="persisted")


def _service(audit=None, bindings=None, graph=None, **kw):
    return AgentCommunicationService(
        crosswalk_repo=FakeBindings(bindings or {"planner-runtime": "agent:planner"}),
        audit=audit or RecordingAudit(), graph=CommunicationGraphProjector(graph or RecordingGraph()), **kw)


async def test_ingest_stores_metadata_and_body_apart_first_write_wins():
    service = _service()
    first = await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    again = await service.ingest(TENANT, [from_report(TENANT, _report(payload_text="changed"))], source="report")
    assert first["stored"] == ["m-1"] and again["duplicate"] == ["m-1"]
    row = await service.get(TENANT, "m-1")
    assert "body" not in row and "payload_text" not in row and row["payload_stored"] is True
    assert row["resolution"]["sender"]["canonical_agent_entity_id"] == "agent:planner"
    assert row["fingerprint"]["shape"] == "text" and row["contract_version"] == "1.0.0"
    assert await service.get("tenant-2", "m-1") is None
    listed = await service.list(TENANT, filters={"run_id": "run-1"})
    assert [r["observation_id"] for r in listed] == ["m-1"]


async def test_oversize_body_is_fingerprinted_but_not_kept():
    service = _service(max_payload_bytes=8)
    await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    row = await service.get(TENANT, "m-1")
    assert (row["decode_state"], row["opaque_reason"]) == ("not_captured", "outside_capture_coverage")
    assert row["payload_stored"] is False and row["fingerprint"]["length_bytes"] > 8


async def test_surface_identifiers_assign_a_tenant_surface(monkeypatch):
    registry = SurfaceRegistry(TENANT)
    registry, sid = registry.propose("sdk_key", "site-eu", kind="web_storefront", environment="live", observed_at=T0)
    registry = registry.confirm(sid)

    async def loader(_tenant):
        return registry

    monkeypatch.setattr(assignment, "registry_for_ingestion", loader)
    service = _service()
    await service.ingest(TENANT, [from_report(TENANT, _report(surface_identifiers={"sdk_key": "site-eu"},
                                                             environment="live"))], source="report")
    row = await service.get(TENANT, "m-1")
    assert row["tenant_surface_id"] == sid and row["tenant_surface"]["status"] == "resolved"


async def test_payload_open_is_audited_before_the_body_is_returned():
    audit = RecordingAudit()
    service = _service(audit)
    await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    opened = await service.open_payload(TENANT, "m-1", actor_id="analyst-1")
    assert opened["payload_text"].startswith("Draft") and opened["layer"] == "source_evidence"
    assert audit.entries[-1]["outcome"] == "allowed" and audit.entries[-1]["resource_id"] == "m-1"
    with pytest.raises(PayloadUnavailable):
        await service.open_payload("tenant-2", "m-1", actor_id="analyst-1")
    assert audit.entries[-1]["outcome"] == "failed"


class _FailingAudit:
    async def record(self, **_kw):
        raise RuntimeError("ledger down")


async def test_a_failed_audit_write_fails_the_open():
    service = _service(_FailingAudit())
    await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    with pytest.raises(RuntimeError):
        await service.open_payload(TENANT, "m-1", actor_id="analyst-1")


# ── Routes and permissions ───────────────────────────────────────────────────

def _client(monkeypatch, *, role=Role.EDITOR, permissions=("read", "write")):
    audit = RecordingAudit()
    service = _service(audit)
    monkeypatch.setattr(routes, "get_service", lambda: service)
    app = FastAPI()

    @app.middleware("http")
    async def tenant(request, call_next):
        request.state.tenant = TenantContext(tenant_id=TENANT, user_id="u-1", role=role,
                                             permissions=list(permissions))
        return await call_next(request)

    app.include_router(routes.router)
    return TestClient(app), audit


def test_routes_ingest_then_gate_metadata_and_bodies(monkeypatch):
    client, audit = _client(monkeypatch)
    response = client.post("/v1/agent-communications/observations", json={"reports": [_report(), {"bad": 1}]})
    assert response.status_code == 200
    body = response.json()
    assert body["stored"] == ["m-1"] and body["rejected"][0]["index"] == 1
    assert client.get("/v1/agent-communications/observations").status_code == 403
    denied = client.get("/v1/agent-communications/observations/m-1/payload")
    assert denied.status_code == 403
    assert audit.entries[-1]["outcome"] == "blocked"


def test_routes_with_behavior_and_payload_permissions(monkeypatch):
    client, audit = _client(monkeypatch, permissions=("read", "write", "agent_behavior", "agent_payload"))
    client.post("/v1/agent-communications/observations", json={"reports": [_report()]})
    listed = client.get("/v1/agent-communications/observations", params={"run_id": "run-1"}).json()
    assert listed["count"] == 1 and "payload_text" not in listed["observations"][0]
    assert client.get("/v1/agent-communications/observations/m-1").json()["observation_id"] == "m-1"
    assert client.get("/v1/agent-communications/observations/nope").status_code == 404
    opened = client.get("/v1/agent-communications/observations/m-1/payload").json()
    assert base64.b64decode(opened["payload_base64"]).startswith(b"Draft")
    assert audit.entries[-1]["outcome"] == "allowed" and audit.entries[-1]["actor_id"] == "u-1"
    bad = client.get("/v1/agent-communications/observations", params={"channel": "smoke"})
    assert bad.status_code == 422


def test_otel_and_a2a_routes(monkeypatch):
    client, _audit = _client(monkeypatch)
    spans = {"spans": [_span("s1", "invoke_agent", agent="planner"),
                       _span("s2", "execute_tool", parent="s1", tool="lookup")]}
    otel = client.post("/v1/agent-communications/otel", json=spans).json()
    assert otel["stored"] == ["otel:trace-1:s2"] and len(otel["rejected"]) == 1
    assert client.post("/v1/agent-communications/otel", json={"x": 1}).status_code == 422
    envelope = {"jsonrpc": "2.0", "id": 1, "method": "message/send",
                "params": {"message": {"messageId": "m9", "parts": [{"kind": "text", "text": "hi"}]}}}
    a2a = client.post("/v1/agent-communications/a2a", json={
        "envelope": envelope, "sender": "a", "recipient": "b", "occurred_at": "2026-12-01T10:00:00Z"}).json()
    assert a2a["stored"] == ["a2a:m9"]


def test_routes_mount_only_behind_the_flag():
    from config.settings import TenantSurfaceCommunicationConfig

    assert TenantSurfaceCommunicationConfig().agent_communications_enabled is False
    assert capture.MAX_REPORTS_PER_BATCH == 500


# ── 3.3 graph relationships ─────────────────────────────────────────────────

BOTH = {"planner-runtime": "agent:planner", "writer-runtime": "agent:writer"}


async def test_resolved_agents_get_one_durable_messaged_edge():
    graph = RecordingGraph()
    service = _service(bindings=BOTH, graph=graph)
    out = await service.ingest(TENANT, [from_report(TENANT, _report()),
                                        from_report(TENANT, _report(observation_id="m-2"))], source="report")
    assert out["graph"]["m-1"] == {"edges": 1, "edges_existing": 0, "skipped_recipients": 0, "status": "persisted"}
    edges = [m for batch in graph.batches for m in batch]
    assert {(e.edge_type, e.from_vertex_id, e.to_vertex_id) for e in edges} == {
        ("MESSAGED", "agent:planner", "agent:writer")}
    # Both messages converge on one idempotency key: one edge in the graph, not one per message.
    assert len({e.properties["idempotency_key"] for e in edges}) == 1
    assert edges[0].properties["source_event_id"] == "m-1"
    # ... and only the first message writes it, whatever the gateway mode.
    assert len(edges) == 1
    assert out["graph"]["m-2"]["status"] == "already_projected" and out["graph"]["m-2"]["edges_existing"] == 1


class FailingGraph(RecordingGraph):
    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures

    async def __call__(self, mutations, *, tenant_id, trace_id):
        self.batches.append(mutations)
        if self.failures:
            self.failures -= 1
            return SimpleNamespace(graph_projection_status="failed")
        return SimpleNamespace(graph_projection_status="persisted")


async def test_a_failed_edge_write_releases_its_claim():
    graph = FailingGraph(failures=1)
    service = _service(bindings=BOTH, graph=graph)
    out = await service.ingest(TENANT, [from_report(TENANT, _report()),
                                        from_report(TENANT, _report(observation_id="m-2")),
                                        from_report(TENANT, _report(observation_id="m-3"))], source="report")
    assert out["graph"]["m-1"]["status"] == "failed"
    assert out["graph"]["m-2"]["status"] == "persisted"
    assert out["graph"]["m-3"]["status"] == "already_projected"


async def test_an_abandoned_pending_claim_is_taken_over():
    from actions.agent_communication import graph as comm_graph

    claims = comm_graph.CommunicationEdgeClaimRepository()
    assert await claims.claim(TENANT, "k1") is True
    assert await claims.claim(TENANT, "k1") is False  # in flight elsewhere
    stale = (datetime.now(timezone.utc) - timedelta(seconds=comm_graph.CLAIM_STALE_SECONDS + 5)).isoformat()
    await claims.update(claims.row_id("k1"), {"claimed_at": stale})
    assert await claims.claim(TENANT, "k1") is True
    await claims.settle(["k1"], projected=True)
    await claims.update(claims.row_id("k1"), {"claimed_at": stale})
    assert await claims.claim(TENANT, "k1") is False  # projected claims are final
    assert await claims.claim("other-tenant", "k1") is False


@pytest.mark.parametrize("backend", ["memory", "postgres"])
async def test_two_workers_that_read_one_stale_claim_cannot_both_take_it_over(backend):
    import os
    import uuid

    from actions.agent_communication import graph as comm_graph

    claims = comm_graph.CommunicationEdgeClaimRepository()
    pool = None
    if backend == "postgres":
        url = os.getenv("AGENT_COMMUNICATION_TEST_DATABASE_URL")
        if not url:
            pytest.skip("AGENT_COMMUNICATION_TEST_DATABASE_URL not set")
        asyncpg = pytest.importorskip("asyncpg")
        pool = await asyncpg.create_pool(url, min_size=1, max_size=2)
        claims._pool = pool
    key = f"stale-{uuid.uuid4().hex}"
    try:
        assert await claims.claim(TENANT, key) is True  # a worker that then dies
        stale = (datetime.now(timezone.utc) - timedelta(seconds=comm_graph.CLAIM_STALE_SECONDS + 5)).isoformat()
        await claims.update(claims.row_id(key), {"tenant_id": TENANT, "claimed_at": stale})
        snapshot = await claims.find_by_id(claims.row_id(key))
        real = claims.find_by_id

        async def same_stale_snapshot(record_id):
            return dict(snapshot)  # both workers read the claim before either takes it over

        claims.find_by_id = same_stale_snapshot
        results = [await claims.claim(TENANT, key), await claims.claim(TENANT, key)]
        claims.find_by_id = real
        assert sorted(results) == [False, True]
    finally:
        if pool is not None:
            await pool.execute("DELETE FROM agent_communication_graph_edges WHERE id = $1", claims.row_id(key))
            await pool.close()


async def test_unresolved_ends_never_get_edges():
    service = _service(bindings={"planner-runtime": "agent:planner"})
    out = await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    assert out["graph"]["m-1"]["status"] == "not_applicable"
    assert out["graph"]["m-1"]["skipped_recipients"] == 1
    service = _service(bindings={"writer-runtime": "agent:writer"})
    out = await service.ingest(TENANT, [from_report(TENANT, _report(observation_id="m-3"))], source="report")
    assert out["graph"]["m-3"]["status"] == "skipped_unresolved_sender"


async def test_delegation_tool_and_shared_resource_edges():
    service = _service(bindings=BOTH)
    reports = [
        from_report(TENANT, _report(observation_id="d-1", delegation_id="span-1")),
        from_report(TENANT, _report(observation_id="t-1", channel="tool_call", recipients=["tool:web_search"])),
        from_report(TENANT, _report(observation_id="r-1", channel="shared_resource", transport="provider",
                                    resource_ref="notion:page/1", resource_revision="r3",
                                    resource_operation="write")),
    ]
    await service.ingest(TENANT, reports, source="report")
    types = {}
    for oid in ("d-1", "t-1", "r-1"):
        mutations, _summary = build_mutations(await service.get(TENANT, oid))
        types[oid] = [getattr(m, "edge_type", None) or m.vertex_type for m in mutations]
    assert types["d-1"] == ["DELEGATED_TO"]
    assert types["t-1"] == ["AgentToolObserved", "AGENT_USED_TOOL_OBS"]
    assert types["r-1"] == ["SharedResource", "WROTE_RESOURCE"]


async def test_a_graph_failure_keeps_the_observation():
    async def broken(*_a, **_kw):
        raise RuntimeError("graph down")

    service = _service(bindings=BOTH, graph=broken)
    out = await service.ingest(TENANT, [from_report(TENANT, _report())], source="report")
    assert out["stored"] == ["m-1"] and out["graph"]["m-1"]["status"] == "failed"


def test_render_and_translate_routes_are_payload_gated(monkeypatch):
    client, audit = _client(monkeypatch)
    client.post("/v1/agent-communications/observations", json={"reports": [_report()]})
    assert client.get("/v1/agent-communications/observations/m-1/render").status_code == 403
    assert (audit.entries[-1]["action"], audit.entries[-1]["outcome"]) == ("render", "blocked")
    client, audit = _client(monkeypatch, permissions=("read", "write", "agent_payload"))
    client.post("/v1/agent-communications/observations", json={"reports": [_report()]})
    view = client.get("/v1/agent-communications/observations/m-1/render").json()
    assert set(view) == {"source_evidence", "decoded_content", "interpretation"}
    assert view["decoded_content"]["text"].startswith("Draft")
    missing = client.post("/v1/agent-communications/observations/m-1/translate", json={"target_language": "fr"})
    assert missing.status_code == 503 and missing.json()["detail"]["code"] == "translation_not_configured"
    bad = client.post("/v1/agent-communications/observations/m-1/translate", json={"target_language": "French!"})
    assert bad.status_code == 422


# ── Event-time ordering of the observation store (Codex review on PR 918) ────

def _stored(oid, occurred_at, tenant, run_id="run-1"):
    return {"id": "acm_" + oid, "tenant_id": tenant, "observation_id": oid, "occurred_at": occurred_at,
            "run_id": run_id, "sender": "planner-runtime", "channel": "direct_message"}


async def _save_out_of_order(repo, tenant=TENANT):
    # Inserted newest-first: insertion order is the opposite of event order.
    for oid, at in (("late", "2026-12-01T12:00:00+00:00"), ("mid", "2026-12-01T11:00:00+00:00"),
                    ("early", "2026-12-01T10:00:00+00:00"), ("replayed_old", "2026-11-01T10:00:00+00:00")):
        assert await repo.insert_if_absent(f"acm_{tenant}_{oid}", _stored(oid, at, tenant), tenant)


async def test_observations_are_listed_by_event_time_and_windowed_before_the_limit():
    from actions.agent_communication.store import AgentCommunicationObservationRepository

    repo = AgentCommunicationObservationRepository()
    await _save_out_of_order(repo)
    newest = await repo.list_for_tenant(TENANT, limit=2)
    assert [r["observation_id"] for r in newest] == ["late", "mid"]
    oldest = await repo.list_for_tenant(TENANT, filters={"run_id": "run-1"}, limit=2, sort_order="asc")
    assert [r["observation_id"] for r in oldest] == ["replayed_old", "early"]
    recent = await repo.list_for_tenant(TENANT, limit=10, since="2026-12-01T00:00:00+00:00")
    assert [r["observation_id"] for r in recent] == ["late", "mid", "early"]
    with pytest.raises(ValueError):
        await repo.list_for_tenant(TENANT, filters={"bad key'": "x"})


async def test_on_postgres_observations_are_listed_by_event_time_not_insertion():
    import os
    import uuid

    url = os.getenv("AGENT_COMMUNICATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AGENT_COMMUNICATION_TEST_DATABASE_URL not set")
    asyncpg = pytest.importorskip("asyncpg")
    from actions.agent_communication.store import AgentCommunicationObservationRepository

    pool = await asyncpg.create_pool(url, min_size=1, max_size=2)
    tenant = f"tenant-pg-{uuid.uuid4().hex[:8]}"
    try:
        repo = AgentCommunicationObservationRepository()
        repo._pool = pool
        await _save_out_of_order(repo, tenant)
        assert [r["observation_id"] for r in await repo.list_for_tenant(tenant, limit=2)] == ["late", "mid"]
        asc = await repo.list_for_tenant(tenant, filters={"run_id": "run-1"}, limit=2, sort_order="asc")
        assert [r["observation_id"] for r in asc] == ["replayed_old", "early"]
        recent = await repo.list_for_tenant(tenant, limit=10, since="2026-12-01T00:00:00+00:00")
        assert [r["observation_id"] for r in recent] == ["late", "mid", "early"]
    finally:
        await pool.execute("DELETE FROM agent_communication_observations WHERE tenant_id = $1", tenant)
        await pool.close()
