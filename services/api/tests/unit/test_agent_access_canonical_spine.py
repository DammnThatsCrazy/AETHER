"""Integration + adversarial suite for the PR-1 canonical-spine agentic bridge.

The whole point of PR-1 is that agentic observations now flow through the ONE
canonical durable spine (typed Bronze + ``event_outbox`` in a single txn →
relay → SilverDispatcher → projectors → bounded graph mutations) instead of a
bespoke per-service repo + synchronous graph write. These tests assert the REAL
wired behaviour of that path — no mocks that would let a broken wiring pass:

  1. End-to-end: ``ingest_observation`` → outbox payload → the SAME envelope the
     relay worker builds (``workers._bus_payload_to_sdk_envelope``) →
     ``SilverDispatcher().project_with_outcome`` produces a
     ``silver_agent_execution_facts`` row carrying the REAL tool name, and
     ``SilverGraphProjector`` emits a BOUNDED ``tool:{tenant}:{tool_name}``
     vertex (regression for the per-event-cardinality + wrong-field bugs).
  2. Route delegation (flag ON): ``/tools`` and ``/mcp`` write exactly one
     Bronze + one outbox row and report ``graph_mutations_queued > 0``.
  3. Flag OFF (default): the same POSTs write NO spine rows (legacy sync path).
  4. Idempotency + namespacing of the deterministic ``event_id``.
  5. Adversarial / security: tenant spoofing, recursive secret scrubbing,
     execution-claim rejection, decimal-safe economics.
  6. Kyber read compat: the legacy ``obs_agent_activities`` count still moves.

Runs fully in-memory under ``AETHER_ENV=local`` (in-memory ``ingest_many`` +
in-memory graph). It intentionally does NOT duplicate the sibling smoke test
``services/api/actions/agentic_observability/tests/test_canonical_spine_ingest.py``.
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
os.environ.setdefault("AETHER_ENV", "local")

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from config.settings import AgenticObservabilityIngestionConfig, settings  # noqa: E402
from actions.agent.agent360_provider import RepositoryAgent360Source  # noqa: E402
from repositories.agentic_observability_repos import AgentActivityRepository  # noqa: E402
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores  # noqa: E402
from actions.agentic_observability.pipeline import (  # noqa: E402
    compute_event_id,
    ingest_observation,
)
from actions.agentic_observability.provenance import (  # noqa: E402
    AgentEvidenceReference,
    AgenticProvenanceQuery,
    read_agentic_provenance_records,
)
from ingestion.ingestion.workers import _bus_payload_to_sdk_envelope  # noqa: E402
from ingestion.silver.dispatcher import SilverDispatcher  # noqa: E402
from ingestion.silver.projectors.silver_graph_projector import SilverGraphProjector  # noqa: E402
from shared.graph.graph import get_graph_client  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

def _run(coro):
    """Drive a coroutine on a dedicated loop, leaving a fresh default loop behind.

    ``asyncio.run`` closes the process-wide default loop; sibling suites that
    still drive coroutines via ``asyncio.get_event_loop().run_until_complete``
    (e.g. test_observability_tenant_isolation) would then hit a closed loop when
    this module is collected before them. Installing a fresh default loop after
    each run keeps the shared loop usable across files.
    """
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())


class _Tenant:
    tenant_id = "tenant-a"

    def require_permission(self, perm: str) -> None:  # authoritative in-test tenant
        return None


def _client() -> TestClient:
    """FastAPI app wired with the agentic-observability routers + fake tenant.

    Includes BOTH ``router`` and ``mcp_router`` because ``/v1/observability/
    agent/mcp`` lives on the separate ``mcp_router``.
    """
    from actions.agentic_observability.routes import mcp_router, router

    app = FastAPI()

    @app.middleware("http")
    async def tenant_middleware(request: Request, call_next):  # noqa: ANN001
        request.state.tenant = _Tenant()
        return await call_next(request)

    app.include_router(router)
    app.include_router(mcp_router)
    return TestClient(app)


def _set_spine(enabled: bool):
    prev = settings.agentic_observability_ingestion
    settings.agentic_observability_ingestion = AgenticObservabilityIngestionConfig(
        canonical_spine_enabled=enabled
    )
    return prev


@pytest.fixture
def spine_on():
    prev = _set_spine(True)
    try:
        yield
    finally:
        settings.agentic_observability_ingestion = prev


@pytest.fixture
def spine_off():
    prev = _set_spine(False)
    try:
        yield
    finally:
        settings.agentic_observability_ingestion = prev


def _bronze():
    return _IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})


def _outbox():
    return _IN_MEMORY_STORES.setdefault("event_outbox", {})


def _agent_event(**overrides):
    payload = {
        "tenant_id": "tenant-a",
        "event_name": "agent_activity_observed",
        "source": {"provider": "custom"},
        "actor": {"actor_type": "agent", "actor_id": "agent-1"},
        "object": {"object_type": "task", "object_id": "task-1"},
        "action": {"name": "observe", "status": "observed"},
    }
    payload.update(overrides)
    return payload


def setup_function() -> None:
    reset_in_memory_stores()


# ---------------------------------------------------------------------------
# 1. End-to-end: ingest → relay envelope → Silver fact → bounded graph vertex
# ---------------------------------------------------------------------------

def test_end_to_end_tool_observation_flows_to_silver_and_bounded_graph_vertex():
    tenant = "tenant-e2e-1"

    async def _flow():
        # Connect the graph client up front: connect() re-inits the in-memory
        # backend, so it must run BEFORE emission (never after, or it wipes the
        # just-written vertices). The emission and this read share the same
        # process-wide client.
        client = get_graph_client()
        await client.connect()

        result = await ingest_observation(
            tenant_id=tenant,
            event_name="agent_tool_invocation_observed",
            provider_id="mcp",
            integration_id="int-1",
            environment_id="prod",
            provider_event_id="prov-evt-e2e-1",
            agent_id="agent-e2e",
            observed_at="2026-07-24T00:00:00+00:00",
            properties={
                "agentId": "agent-e2e",
                "toolName": "search_web",     # the REAL tool name
                "serverName": "acme-mcp",
                "serverUrl": "https://mcp.acme.test",
                "status": "succeeded_observed",
                "provider": "mcp",
                "objectType": "tool",         # NOT the tool name — regression guard
                "objectId": "search_web",
            },
        )
        assert result.status == "accepted"
        assert result.outbox_written == 1

        # Take the exact payload the relay would publish and rebuild the SDK
        # envelope the Silver projectors consume — the real worker path.
        (outbox_row,) = list(_outbox().values())
        assert outbox_row["topic"] == "aether.sdk.events.validated"
        envelope = _bus_payload_to_sdk_envelope(outbox_row["payload"])
        assert envelope["type"] == "agent_tool_invocation_observed"
        assert envelope["context"]["tenantId"] == tenant

        outcome = await SilverDispatcher().project_with_outcome(envelope)
        aef = [r for r in outcome.results if r.table == "silver_agent_execution_facts"]
        assert len(aef) == 1, f"expected one agent_execution_facts result, got {len(aef)}"
        row = aef[0].rows[0]

        # Regression for the wrong-field bug: tool_name is the REAL tool name,
        # never object_type ("tool").
        assert row["tool_name"] == "search_web"
        assert row["object_type"] == "tool"
        assert row["tool_name"] != row["object_type"]
        assert row["event_name"] == "agent_tool_invocation_observed"
        assert row["server_name"] == "acme-mcp"

        # Drive the real graph emission for this Silver table.
        await SilverGraphProjector().maybe_emit(aef[0], envelope)

        vertex_ids = {v.vertex_id for v in await client.get_all_vertices()}
        # BOUNDED vertex id carries the real tool name…
        assert f"tool:{tenant}:search_web" in vertex_ids
        # …and NOT the object_type ("tool"): a wrong-field emission would
        # produce tool:{tenant}:tool.
        assert f"tool:{tenant}:tool" not in vertex_ids

        vertex = await client.get_vertex(f"tool:{tenant}:search_web")
        assert vertex is not None
        assert vertex.properties.get("tool_name") == "search_web"

    _run(_flow())


def test_bounded_tool_vertex_cardinality_across_distinct_events():
    """Three DISTINCT source events for one (agent, tool) → exactly ONE vertex.

    Regression for per-event graph cardinality: the vertex is keyed on
    (tenant, tool) and the edge idempotency key EXCLUDES the source event, so
    repeated observations converge instead of exploding the graph.
    """
    tenant = "tenant-card-1"

    async def _flow():
        client = get_graph_client()
        await client.connect()
        edge_keys: set[str] = set()
        source_event_ids: set[str] = set()

        for pe in ("prov-A", "prov-B", "prov-C"):
            res = await ingest_observation(
                tenant_id=tenant,
                event_name="agent_tool_invocation_observed",
                provider_id="mcp",
                provider_event_id=pe,
                agent_id="agent-card",
                properties={"agentId": "agent-card", "toolName": "search_web", "provider": "mcp"},
            )
            outbox_row = next(v for v in _outbox().values() if v["event_id"] == res.event_id)
            envelope = _bus_payload_to_sdk_envelope(outbox_row["payload"])
            outcome = await SilverDispatcher().project_with_outcome(envelope)
            aef = next(r for r in outcome.results if r.table == "silver_agent_execution_facts")
            await SilverGraphProjector().maybe_emit(aef, envelope)

        tool_vertices = [
            v.vertex_id for v in await client.get_all_vertices()
            if v.vertex_id.startswith(f"tool:{tenant}:")
        ]
        assert tool_vertices == [f"tool:{tenant}:search_web"], tool_vertices

        for edge in await client.get_edges("agent-card"):
            if edge.to_vertex_id == f"tool:{tenant}:search_web":
                edge_keys.add(edge.properties.get("idempotency_key"))
                source_event_ids.add(edge.properties.get("source_event_id"))
        # All 3 events collapse onto ONE bounded (event-excluding) idempotency
        # key, even though each carries its own distinct source_event_id.
        assert len(edge_keys) == 1, edge_keys
        assert len(source_event_ids) == 3, source_event_ids

    _run(_flow())


# ---------------------------------------------------------------------------
# 2. Route delegation (flag ON) — spine rows + queued graph mutations
# ---------------------------------------------------------------------------

def test_route_tools_delegates_to_spine_when_flag_on(spine_on):
    resp = _client().post(
        "/v1/observability/agent/tools",
        json={"tenant_id": "tenant-a", "agent_id": "agent-1",
              "tool_name": "search_web", "status": "succeeded_observed"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    # Regression for the graph_mutations_queued == 0 bug.
    assert data["graph_mutations_queued"] > 0
    assert data["graph_projection_status"] == "queued"
    assert len(_bronze()) == 1
    assert len(_outbox()) == 1
    bronze_row = next(iter(_bronze().values()))
    provenance = bronze_row["payload"]["agentic_provenance"]
    assert provenance["tenant_id"] == "tenant-a"
    assert provenance["agent_id"] == "agent-1"
    assert provenance["bronze_event_id"] == data["observation_id"]
    assert provenance["evidence_ref"]["source"] == "obs_agent_tools"
    assert provenance["evidence_ref"]["id"]
    assert provenance["source_provider_claim_state"] == "missing"
    assert provenance["source_identity_state"] == "unresolved"
    assert provenance["source_trust"] == "unknown"
    assert provenance["freshness_state"] == "undated"
    compat_rows = list(_IN_MEMORY_STORES["obs_agent_tools"].values())
    assert len(compat_rows) == 1
    assert compat_rows[0]["canonical_event_id"] == data["observation_id"]
    assert compat_rows[0]["canonical_event_schema_version"] == provenance[
        "bronze_schema_version"
    ]
    query = AgenticProvenanceQuery(
        bronze_event_id=compat_rows[0]["canonical_event_id"],
        bronze_schema_version=compat_rows[0]["canonical_event_schema_version"],
        evidence_ref=AgentEvidenceReference(
            tenant_id="tenant-a",
            agent_id="agent-1",
            source="obs_agent_tools",
            id=compat_rows[0]["id"],
            observed_at=None,
            event_type="agent_tool_invocation_observed",
        ),
    )
    batch = _run(
        read_agentic_provenance_records(
            tenant_id="tenant-a",
            queries=[query],
        )
    )
    assert not batch.scope_mismatch
    assert len(batch.rows) == 1
    assert batch.rows[0]["bronze_event_id"] == data["observation_id"]
    adapter_batch = _run(
        RepositoryAgent360Source.__new__(RepositoryAgent360Source).agentic_provenance(
            "tenant-a", "agent-1", [query], 1
        )
    )
    assert not adapter_batch.scope_mismatch
    assert adapter_batch.rows == batch.rows
    foreign_batch = _run(
        read_agentic_provenance_records(tenant_id="tenant-b", queries=[query])
    )
    assert foreign_batch.rows == []
    assert foreign_batch.scope_mismatch


def test_route_agent_activity_binds_source_agent_and_canonical_bronze(spine_on):
    response = _client().post("/v1/observability/agent/events", json=_agent_event())
    assert response.status_code == 201, response.text
    data = response.json()
    activity_rows = list(_IN_MEMORY_STORES["obs_agent_activities"].values())
    assert len(activity_rows) == 1
    activity = activity_rows[0]
    assert activity["agent_id"] == "agent-1"
    assert activity["canonical_event_id"] == data["observation_id"]

    bronze_row = next(iter(_bronze().values()))
    provenance = bronze_row["payload"]["agentic_provenance"]
    assert provenance["evidence_ref"]["source"] == "obs_agent_activities"
    assert provenance["evidence_ref"]["id"] == activity["observation_id"]
    assert provenance["bronze_event_id"] == activity["canonical_event_id"]


def test_route_mcp_delegates_to_spine_when_flag_on(spine_on):
    resp = _client().post(
        "/v1/observability/agent/mcp",
        json={"tenant_id": "tenant-a", "agent_id": "agent-1",
              "server_name": "acme", "server_url": "https://mcp.acme.test",
              "tools": ["search_web"]},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["graph_mutations_queued"] > 0
    assert data["graph_projection_status"] == "queued"
    assert len(_bronze()) == 1
    assert len(_outbox()) == 1


# ---------------------------------------------------------------------------
# 3. Flag OFF (default) — no spine rows, legacy synchronous shape
# ---------------------------------------------------------------------------

def test_route_tools_flag_off_uses_legacy_path(spine_off):
    resp = _client().post(
        "/v1/observability/agent/tools",
        json={"tenant_id": "tenant-a", "agent_id": "agent-1", "tool_name": "search_web"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["graph_mutations_queued"] == 0
    # No canonical-spine rows written on the OFF path.
    assert len(_bronze()) == 0
    assert len(_outbox()) == 0
    # Legacy synchronous response shape is preserved.
    assert set(data) >= {"observation_id", "received_at", "graph_mutations_queued", "tenant_id"}


def test_route_mcp_flag_off_uses_legacy_path(spine_off):
    resp = _client().post(
        "/v1/observability/agent/mcp",
        json={"tenant_id": "tenant-a", "agent_id": "agent-1", "server_name": "acme"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["graph_mutations_queued"] == 0
    assert len(_bronze()) == 0
    assert len(_outbox()) == 0


# ---------------------------------------------------------------------------
# 4. Idempotency + namespacing of the deterministic event_id
# ---------------------------------------------------------------------------

def test_same_provider_event_id_is_idempotent_duplicate():
    async def _flow():
        base = dict(
            tenant_id="tenant-idem",
            event_name="agent_tool_invocation_observed",
            provider_id="mcp",
            integration_id="int-1",
            environment_id="prod",
            provider_event_id="prov-evt-dup",
        )
        # Different non-identifying fields (agent_id / properties) must NOT
        # change the deterministic id — only the namespacing tuple does.
        first = await ingest_observation(**base, agent_id="agent-A", properties={"toolName": "x"})
        second = await ingest_observation(**base, agent_id="agent-B", properties={"toolName": "y"})

        assert first.event_id == second.event_id
        assert first.status == "accepted"
        assert first.outbox_written == 1
        assert second.status == "duplicate"
        assert second.outbox_written == 0
        # No second Bronze / outbox row on replay.
        assert len(_bronze()) == 1
        assert len(_outbox()) == 1

    _run(_flow())


def test_event_id_is_namespaced_by_type_provider_integration_environment_tenant():
    kw = dict(
        tenant_id="t1", provider_id="mcp", event_type="agent_tool_invocation_observed",
        integration_id="int-1", environment_id="prod", provider_event_id="prov-evt-ns",
    )
    base = compute_event_id(**kw)
    assert compute_event_id(**{**kw, "provider_id": "other"}) != base
    # event_type is part of the namespace so two DIFFERENT observations that share
    # a provider_event_id (e.g. two endpoints on the same entity) do not collide.
    assert compute_event_id(**{**kw, "event_type": "agent_mcp_connection_observed"}) != base
    assert compute_event_id(**{**kw, "integration_id": "other"}) != base
    assert compute_event_id(**{**kw, "environment_id": "other"}) != base
    assert compute_event_id(**{**kw, "tenant_id": "other"}) != base


# ---------------------------------------------------------------------------
# 5. Adversarial / security
# ---------------------------------------------------------------------------

def test_tenant_spoofing_is_rejected_403(spine_on):
    client = _client()
    # Payload tenant_id != authenticated tenant → 403 before any spine write.
    tools = client.post(
        "/v1/observability/agent/tools",
        json={"tenant_id": "tenant-EVIL", "agent_id": "agent-1", "tool_name": "x"},
    )
    assert tools.status_code == 403
    assert "tenant_id mismatch" in tools.text

    mcp = client.post(
        "/v1/observability/agent/mcp",
        json={"tenant_id": "tenant-EVIL", "agent_id": "agent-1", "server_name": "s"},
    )
    assert mcp.status_code == 403
    # A rejected spoof must not have written anything through the spine.
    assert len(_bronze()) == 0
    assert len(_outbox()) == 0


def test_secrets_are_recursively_scrubbed_from_bronze():
    async def _flow():
        await ingest_observation(
            tenant_id="tenant-scrub",
            event_name="agent_activity_observed",
            provider_id="custom",
            provider_event_id="prov-evt-scrub",
            properties={
                "api_key": "sk-should-not-persist",
                "private_key": "pk-should-not-persist",
                "seed_phrase": "correct horse battery staple",
                "refresh_token": "rt-should-not-persist",
                "toolName": "search_web",  # non-secret survives
                "nested": {
                    "access_token": "at-should-not-persist",
                    "client_secret": "cs-should-not-persist",
                    "safe": "keep-me",
                },
            },
        )
        (row,) = list(_bronze().values())
        props = row["payload"]["properties"]
        for key in ("api_key", "private_key", "seed_phrase", "refresh_token"):
            assert props[key] == "[REDACTED]", f"{key} leaked into Bronze: {props[key]!r}"
        # Recursion: nested secrets are redacted, non-secret siblings preserved.
        assert props["nested"]["access_token"] == "[REDACTED]"
        assert props["nested"]["client_secret"] == "[REDACTED]"
        assert props["nested"]["safe"] == "keep-me"
        assert props["toolName"] == "search_web"
        # No raw secret VALUE survives anywhere in the persisted payload.
        blob = str(row["payload"])
        assert "should-not-persist" not in blob
        assert "correct horse battery staple" not in blob

    _run(_flow())


def test_authorization_key_is_scrubbed_from_bronze():
    # Regression: a bare 'authorization' header key must be redacted before Bronze.
    # Closed by adding \bauthorization\b (+ bearer/cookie/session_token) to
    # services/api/ingestion/ingestion/validation.py::_SENSITIVE_KEY_PATTERNS.
    async def _flow():
        await ingest_observation(
            tenant_id="tenant-authz",
            event_name="agent_activity_observed",
            provider_id="custom",
            provider_event_id="prov-evt-authz",
            properties={"authorization": "Bearer super-secret-token"},
        )
        (row,) = list(_bronze().values())
        assert row["payload"]["properties"].get("authorization") == "[REDACTED]"

    _run(_flow())


def test_execution_claim_is_rejected_422(spine_on):
    client = _client()
    # Top-level execution claim.
    r1 = client.post("/v1/observability/agent/events", json=_agent_event(execution_by_aether=True))
    assert r1.status_code == 422, r1.text
    # Nested economics execution claim.
    r2 = client.post(
        "/v1/observability/agent/events",
        json=_agent_event(economics={"amount": "1", "is_execution_by_aether": True}),
    )
    assert r2.status_code == 422, r2.text
    # Neither rejected request wrote through the spine.
    assert len(_bronze()) == 0
    assert len(_outbox()) == 0


def test_economics_amount_rejects_binary_float_and_round_trips_decimal_string(spine_on):
    client = _client()
    # A binary float amount is rejected (money must be a decimal string).
    bad = client.post(
        "/v1/observability/agent/events",
        json=_agent_event(economics={"amount": 12.34, "currency": "USD"}),
    )
    assert bad.status_code == 422, bad.text

    # A decimal string is accepted and round-trips as a STRING in Bronze.
    good = client.post(
        "/v1/observability/agent/events",
        json=_agent_event(
            economics={"amount": "12.34", "currency": "USD"},
            source={"provider": "custom", "provider_event_id": "prov-evt-econ"},
        ),
    )
    assert good.status_code == 201, good.text
    (row,) = list(_bronze().values())
    amount = row["payload"]["properties"]["amount"]
    assert amount == "12.34"
    assert isinstance(amount, str)


# ---------------------------------------------------------------------------
# 6. Kyber read compat — legacy obs_agent_activities count still increments
# ---------------------------------------------------------------------------

def test_kyber_per_type_count_increments_after_delegated_observation(spine_on):
    # Corrected architecture: the ROUTE owns the legacy per-type compat write
    # (the canonical bridge is spine-only, so it no longer inflates a catch-all
    # activities table). The Kyber "tools" count therefore increments from the
    # type-specific obs_agent_tools store even on the delegated path.
    from repositories.agentic_observability_repos import AgentToolRepository

    tool_repo = AgentToolRepository()
    before = _run(tool_repo.count({"tenant_id": "tenant-a"}))
    resp = _client().post(
        "/v1/observability/agent/tools",
        json={"tenant_id": "tenant-a", "agent_id": "agent-kyber",
              "tool_name": "search_web", "status": "succeeded_observed"},
    )
    assert resp.status_code == 201, resp.text
    after = _run(tool_repo.count({"tenant_id": "tenant-a"}))
    assert after == before + 1, f"legacy obs_agent_tools did not increment: {before} -> {after}"


# ---------------------------------------------------------------------------
# 7. Regression — decimal-safe amount must not crash the default risk path
# ---------------------------------------------------------------------------

def test_evaluate_risk_handles_decimal_string_amount_without_crash():
    # ObservationEconomics.amount is now a decimal-safe STRING; evaluate_risk
    # (run on the default flag-OFF path for every agent event) must parse it
    # before comparing, not do ``"500" > 10000`` which raised TypeError -> HTTP 500.
    from actions.agentic_observability.models import (
        AgenticObservationRecord, ObservationActor, ObservationObject,
        ObservationAction, ObservationEconomics, ObservationProvenance, ActorType,
    )
    from actions.agentic_observability.risk_signals import evaluate_risk

    def _record(amount: str) -> AgenticObservationRecord:
        return AgenticObservationRecord(
            event_name="agent_activity_observed",
            tenant_id="t1",
            actor=ObservationActor(actor_type=ActorType.AGENT, actor_id="a1"),
            object=ObservationObject(object_type="resource"),
            action=ObservationAction(name="x"),
            economics=ObservationEconomics(amount=amount, currency="USD"),
            provenance=ObservationProvenance(raw_event_hash="h", normalized_by="t"),
        )

    big = evaluate_risk(_record("15000"))  # must NOT raise
    assert "large_economic_amount_observed" in big.reason_codes
    small = evaluate_risk(_record("5"))
    assert "large_economic_amount_observed" not in small.reason_codes


def test_crypto_sdk_through_route_relay_silver_and_tenant_graph(spine_on, monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "packages/sdk/python"))
    from aether_agentic import build_crypto_observation
    from shared.graph.graph import Vertex, VertexType
    from shared.graph.write_validator import GraphWriteValidator

    envelope = build_crypto_observation(
        tenant_id="tenant-a", agent_id="agent-1", provider="hyperliquid",
        integration_id="account-1", provider_event_id="fill-1", kind="perpetual_fill",
        network="eip155:999", mcp_server="markets", observed_at="2026-10-01T00:00:00Z",
        record={"coin": "ETH", "side": "A", "sz": "0.000000001234", "px": "2500.123456789",
                "secret": "must-not-survive"},
    ).to_dict()
    client = _client()
    for expected in (1, 0):
        response = client.post("/v1/observability/agent/events", json=envelope)
        assert response.status_code == 201, response.text
        assert response.json()["graph_mutations_queued"] == expected
    (queued,) = _outbox().values()
    assert "must-not-survive" not in str(queued)
    event = _bus_payload_to_sdk_envelope(queued["payload"])
    assert event["context"]["provider"] == "hyperliquid"

    async def flow():
        graph = get_graph_client()
        await graph.connect()
        await graph.add_vertex(Vertex(VertexType.AGENT, "agent-1", {"tenantId": "tenant-a"}))
        outcome = await SilverDispatcher().project_with_outcome(event)
        result = next(r for r in outcome.results if r.table == "silver_agent_execution_facts")
        row = result.rows[0]
        assert (row["side"], row["quantity"], row["symbol"]) == ("sell", "1.234E-9", "ETH")
        assert row["payload"]["price"] == "2500.123456789"
        await SilverGraphProjector().maybe_emit(result, event)
        nodes = await graph.get_vertices_for_tenant("tenant-a", limit=10)
        activity = next(n for n in nodes if n.vertex_type == VertexType.AGENT_ACTIVITY)
        assert activity.properties["network"] == "hyperliquid"
        assert activity.properties["rail"] == "perpetuals"
        assert activity.properties["evidence_status"] == "source_reported"
        assert "2500" not in str(activity.properties)
        from types import SimpleNamespace
        from graph.operational_intelligence.models import UniversalGraphQueryRequest
        from graph.operational_intelligence.routes import universal_graph_query
        from journeys.exploration.adapters.graph import GraphSurfaceAdapter

        response = await universal_graph_query(
            UniversalGraphQueryRequest(tenant_id="tenant-a"),
            SimpleNamespace(state=SimpleNamespace(tenant=_Tenant())), graph, None,
        )
        view = GraphSurfaceAdapter()._reshape(response)
        assert any(n["kind"] == "agentactivity" and n["label"] == "Hyperliquid · Fill"
                   for n in view["nodes"])
        assert any(e["to"] == activity.vertex_id and e["from_"] == "agent-1" for e in view["edges"])
        assert await graph.get_vertices_for_tenant("tenant-b", limit=10) == []
        edges = await graph.get_edges("agent-1", direction="out")
        assert {e.edge_type for e in edges} == {"AGENT_TRIGGERED_ACTIVITY", "AGENT_CONNECTED_VIA_MCP"}
        for edge in edges:
            assert edge.properties["source_event_id"] == event["messageId"]
            assert GraphWriteValidator().validate(edge, env="production").passed

    _run(flow())


def test_financial_provider_graph_is_bounded_and_preserves_mcp_semantics(spine_off, monkeypatch):
    from actions.agentic_observability import routes
    from actions.agentic_observability.foundation import GraphProjectionResult

    writes = []

    async def capture(mutations, **kwargs):
        writes.append(mutations)
        return GraphProjectionResult()

    monkeypatch.setattr(routes, "_persist_mutations", capture)
    client = _client()
    for index, network in enumerate(["Base", "eip155:8453"]):
        response = client.post("/v1/observability/agent/events", json=_agent_event(
            source={"provider": "privy", "provider_event_id": str(index)},
            object={"object_type": "wallet", "object_id": f"private-{index}"},
            economics={"network": network, "rail": "wallet", "amount": "1.00000001"},
            mcp={"server_name": "wallets", "tool_name": "listed", "server_url": "https://secret"},
        ))
        assert response.status_code == 201
    first, second = writes
    assert len(first) == 4  # No usage edge for a tool merely listed as context.
    assert first[0].vertex_id == second[0].vertex_id
    assert first[1].properties["idempotency_key"] == second[1].properties["idempotency_key"]
    assert first[0].properties["network"] == "base"
    assert "private-" not in str(writes) and "secret" not in str(writes)
    response = client.post("/v1/observability/agent/events", json=_agent_event(
        event_name="agent_tool_invocation_observed", source={"provider": "alchemy"},
        mcp={"server_name": "evm", "tool_name": "get_balance"},
    ))
    assert response.status_code == 201
    assert writes[-1][-1].edge_type == "AGENT_USED_TOOL_OBS"
    assert writes[-1][-2].properties["tool_name"] == "get_balance"


def test_financial_actor_and_deployment_boundaries(spine_on):
    response = _client().post("/v1/observability/agent/events", json=_agent_event(
        source={"provider": "rail"}, actor={"actor_type": "human", "actor_id": "person"},
    ))
    assert response.status_code == 201
    (queued,) = _outbox().values()
    assert "agentId" not in queued["payload"]["properties"]

    async def flow():
        graph = get_graph_client()
        await graph.connect()
        event = _bus_payload_to_sdk_envelope(queued["payload"])
        event["validated_agent_deployment"] = {"deploymentId": "deployment", "agentId": "registry-agent"}
        outcome = await SilverDispatcher().project_with_outcome(event)
        for result in outcome.results:
            await SilverGraphProjector().maybe_emit(result, event)
        assert not await graph.get_edges("registry-agent", direction="out")
        assert not await graph.get_edges("person", direction="out")

    _run(flow())


@pytest.mark.parametrize("economics", [{"price": 1.5}, {"quantity": "NaN"}, {"amount": "Infinity"},
                                       {"amount_atomic": "1.5"}, {"is_execution_by_aether": True}])
def test_financial_observation_rejects_invalid_economics(economics, spine_on):
    response = _client().post("/v1/observability/agent/events", json=_agent_event(
        source={"provider": "payai"}, economics=economics,
    ))
    assert response.status_code == 422
    assert not _outbox()


def test_crypto_source_contract_matches_shared_types_and_bounds_graph_values():
    import re
    from pathlib import Path

    from actions.agentic_observability.models import ObservationProvider
    from actions.agentic_observability.financial_graph import financial_mutations

    contract = (Path(__file__).resolve().parents[4] / "packages/shared/agentic-observability.ts").read_text()
    union = contract.split("export type AgenticObservationProvider =", 1)[1].split(";", 1)[0]
    assert set(re.findall(r"'([^']+)'", union)) == {p.value for p in ObservationProvider}
    for provider in ObservationProvider:
        if not provider.category:
            continue
        args = dict(agent_id="agent", event_name="agent_activity_observed", provider=provider.value,
                    source_event_id="event", observed_at="2026-10-01T00:00:00Z",
                    network="private-network", rail="private-rail", action="private-action")
        vertex, edge = financial_mutations(tenant_id="t1", **args)
        other, _ = financial_mutations(tenant_id="t2", **args)
        assert vertex.vertex_id != other.vertex_id
        assert vertex.properties["provider"] == provider.value
        assert "private-" not in str(vertex)
        assert edge.to_vertex_id == vertex.vertex_id


def test_nested_mcp_observation_respects_mcp_flag(spine_on, monkeypatch):
    monkeypatch.setattr(settings.agentic_observability, "mcp_enabled", False)
    response = _client().post("/v1/observability/agent/events", json=_agent_event(
        source={"provider": "quicknode"}, mcp={"server_name": "chain"},
    ))
    assert response.status_code == 403
    assert not _outbox()


def _feed_item(**overrides):
    return {
        "tenant_id": "tenant-a", "provider": "unlisted-venue", "integration_id": "desk",
        "server_name": "markets", "tool_name": "get_rates", "record_id": "1" * 64,
        "observed_at": "2026-05-01T12:00:00Z", "activity": "funding", "category": "perpetuals",
        "metrics": {"funding_rate": "-0.000123456789"}, **overrides,
    }


_FEED_PATH = "/v1/observability/mcp/observations"


def test_mcp_recipe_pack_through_api_silver_and_graph(spine_off, monkeypatch):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    sdk = Path(__file__).resolve().parents[4] / "packages/sdk/python"
    monkeypatch.syspath_prepend(str(sdk))
    from aether_agentic import MCPFeed, MCP_OBSERVATIONS_PATH
    from graph.operational_intelligence.models import UniversalGraphQueryRequest
    from graph.operational_intelligence.routes import universal_graph_query
    from shared.graph.graph import Vertex, VertexType
    from shared.graph.write_validator import GraphWriteValidator

    assert MCP_OBSERVATIONS_PATH == _FEED_PATH
    graph = get_graph_client()
    subjects = {"agent": VertexType.AGENT, "human": VertexType.USER, "wallet": VertexType.WALLET,
                "organization": VertexType.ORGANIZATION}

    async def seed():
        await graph.connect()
        from governance.consent.authority import ConsentReceiptRepository
        await ConsentReceiptRepository().record(
            "receipt", "tenant-a", "financial_activity", "granted", subject_id="human-demo", mode="opt_in",
        )
        for kind, vertex_type in subjects.items():
            await graph.add_vertex(Vertex(vertex_type, kind + "-demo", {"tenantId": "tenant-a"}))

    _run(seed())
    client = _client()
    recipes = json.loads((sdk / "examples/mcp/feeds.json").read_text())
    accounts = json.loads((sdk / "examples/mcp/accounts.json").read_text())
    assert {"robinhood", "kraken", "coinbase"} <= accounts.keys()
    for name, case in (recipes | accounts).items():
        feed = MCPFeed(**case["feed"])
        for item in feed.map_page(case["result"], tenant_id="tenant-a", subjects=case.get("subjects")):
            if name in accounts:
                assert item["public_sample"] is False
                item.update(subject={"kind": "agent", "id": "agent-demo"},
                            participants={"requester": {"kind": "human", "id": "human-demo"}})
            for expected in (1, 0):
                response = client.post(_FEED_PATH, json=item)
                assert response.status_code == 201, response.text
                assert response.json()["graph_mutations_queued"] == expected
    assert len(_outbox()) == 13 + len(accounts)

    async def project():
        for queued in _outbox().values():
            payload = queued["payload"]
            assert "source-acct" not in str(payload)
            event = _bus_payload_to_sdk_envelope(payload)
            assert event["validated_mcp_feed"]
            assert "validated_mcp_feed" not in _bus_payload_to_sdk_envelope(dict(payload, source="sdk"))
            outcome = await SilverDispatcher().project_with_outcome(event)
            result = next(r for r in outcome.results if r.table == "silver_agent_execution_facts")
            row = result.rows[0]
            assert row["agent_id"] is None and row["user_id"] is None
            assert row["payload"]["mcpFeed"]["metrics"]
            await SilverGraphProjector().maybe_emit(result, event)
        response = await universal_graph_query(
            UniversalGraphQueryRequest(tenant_id="tenant-a", limit=100),
            SimpleNamespace(state=SimpleNamespace(tenant=_Tenant())), graph, None,
        )
        nodes = [n for n in response.nodes if n.kind == "resourceproviderobserved"]
        assert len(nodes) == 13 + len(accounts)
        quote = next(n for n in nodes if n.label == "coinmarketcap · quote · ETH")
        assert "3200.000000001" in quote.properties["reported_sample"]
        assert "1045000012" not in str(nodes)
        assert "source-acct" not in str(nodes)
        for kind in subjects:
            edges = await graph.get_edges(kind + "-demo", direction="out")
            assert edges
            for edge in edges:
                assert edge.edge_type == "ENRICHED_BY"
                assert edge.to_vertex_id != quote.id
                assert GraphWriteValidator().validate(edge, env="production").passed

    _run(project())

    # Exercise the packaged mappings through the very same read used by Explore.
    for provider, amount, unit in [
        ("kraken", "0.2", "USD"), ("coinbase", "0.3", "USD"), ("hyperliquid", "0.2", "USDC"),
        ("binance", "0.001", "BNB"), ("kucoin", "0.12", "USDT"), ("gemini", "0.11", "USD"),
    ]:
        query = {"recipe": "cost", "provider": provider, "subject": {"kind": "agent", "id": "agent-demo"}}
        data = client.post("/v1/observability/mcp/intelligence", json=query).json()
        assert data["groups"][0]["costs"]["components"] == [
            {"metric": "trading_commission", "amount": amount, "unit": unit}
        ], provider
        assert data["reports"][0]["stage"] == "filled"
        assert data["reports"][0]["series_id"]


def test_mcp_feed_rejects_unverified_subject_and_invalid_data(spine_on, monkeypatch):
    from shared.graph.graph import Vertex, VertexType
    graph = get_graph_client()

    async def seed():
        await graph.connect()
        await graph.add_vertex(Vertex(VertexType.USER, "foreign", {"tenantId": "tenant-b"}))
        await graph.add_vertex(Vertex(VertexType.USER, "local", {"tenantId": "tenant-a"}))

    _run(seed())
    client = _client()
    for fields in [
        {"subject": {"kind": "human", "id": "foreign"}},
        {"subject": {"kind": "agent", "id": "local"}},
        {"subject": {"kind": "human", "id": "local"}, "public_sample": True},
        {"subject": {"kind": "wallet", "id": "missing"}},
        {"execution_by_aether": True}, {"raw_payload": {}}, {"metrics": {"private_key": "123"}},
        {"metrics": {"price": 1.23}}, {"metrics": {"price": "NaN"}}, {"metrics": {}},
        {"dimensions": {"account": "123"}}, {"observed_at": "2026-01-01"},
    ]:
        assert client.post(_FEED_PATH, json=_feed_item(**fields)).status_code == 422
    denied = _feed_item(subject={"kind": "human", "id": "local"})
    assert client.post(_FEED_PATH, json=denied).status_code == 403
    assert client.post(_FEED_PATH, json=_feed_item(tenant_id="tenant-b")).status_code == 403
    monkeypatch.setattr(settings.agentic_observability, "mcp_enabled", False)
    assert client.post(_FEED_PATH, json=_feed_item()).status_code == 403
    assert not _outbox()


def test_mcp_feed_namespace_and_bounded_series(spine_on, monkeypatch):
    from ingestion.ingestion import workers

    client = _client()
    for fields in [{}, {"record_id": "2" * 64}, {"provider": "second"}, {"integration_id": "other"}]:
        response = client.post(_FEED_PATH, json=_feed_item(**fields))
        assert response.status_code == 201, response.text
    assert len(_outbox()) == 4
    monkeypatch.setattr(workers, "normalization_spine_enabled", lambda: True)

    async def project():
        graph = get_graph_client()
        await graph.connect()
        for queued in _outbox().values():
            event = _bus_payload_to_sdk_envelope(queued["payload"])
            assert event["validated_mcp_feed"]
            outcome = await SilverDispatcher().project_with_outcome(event)
            for result in outcome.results:
                await SilverGraphProjector().maybe_emit(result, event)
        feeds = [v for v in await graph.get_vertices_for_tenant("tenant-a", limit=100)
                 if v.properties.get("tool_name") == "get_rates"]
        assert len(feeds) == 3
        for series in feeds:
            assert len(await graph.get_edges(series.vertex_id, edge_type="ENRICHED_BY")) == 1
        assert all("reported_sample" not in v.properties for v in feeds)

    _run(project())


def test_reported_parties_and_prior_receipt_do_not_infer_delegation(spine_off, monkeypatch):
    import json
    from pathlib import Path

    sdk = Path(__file__).resolve().parents[4] / "packages/sdk/python"
    monkeypatch.syspath_prepend(str(sdk))
    from aether_agentic import MCPFeed
    from governance.consent.authority import ConsentReceiptRepository
    from shared.graph.graph import Vertex, VertexType, Edge, EdgeType

    cases = json.loads((sdk / "examples/mcp/relationship.json").read_text())
    graph = get_graph_client()

    async def seed():
        await graph.connect()
        for kind, vertex_id in [(VertexType.AGENT, "agent-17"), (VertexType.USER, "user-42"),
                                (VertexType.WALLET, "wallet-8")]:
            await graph.add_vertex(Vertex(kind, vertex_id, {"tenantId": "tenant-a"}))
        for purpose in ("financial_activity", "agent"):
            await ConsentReceiptRepository().record(
                purpose, "tenant-a", purpose, "granted", subject_id="user-42", mode="opt_in",
            )

    _run(seed())
    client = _client()

    def submit(case, channel):
        item, = MCPFeed(**case["feed"]).map_page(
            case["result"], tenant_id="tenant-a", subjects=case["subjects"],
            prior_ids=case.get("prior_ids"), channel=channel,
        )
        return client.post(_FEED_PATH, json=item)

    assert submit(cases["outcome"], "webhook").status_code == 422
    requested = submit(cases["request"], "sdk")
    assert requested.status_code == 201, requested.text
    cases["outcome"]["prior_ids"]["request-alias"] = requested.json()["observation_id"]
    result = submit(cases["outcome"], "webhook")
    assert result.status_code == 201, result.text
    path = f'{_FEED_PATH}/{result.json()["observation_id"]}'
    receipt = client.get(path)
    assert receipt.status_code == 200 and "no-store" in receipt.headers["cache-control"]
    evidence = receipt.json()
    assert evidence["prior"]["stage"] == "requested"
    assert evidence["prior"]["channel"] == "sdk"
    assert evidence["channel"] == "webhook" and evidence["stage"] == "failed"
    assert {r["role"] for r in evidence["participants"]} == {"requester", "operator", "wallet"}
    assert evidence["delegation_context"][0]["status"] == "no_dated_match"
    assert "private-attempt" not in str(_outbox()) and "request-alias" not in receipt.text

    async def project():
        for queued in _outbox().values():
            event = _bus_payload_to_sdk_envelope(queued["payload"])
            projected = await SilverDispatcher().project_with_outcome(event)
            for projection in projected.results:
                await SilverGraphProjector().maybe_emit(projection, event)
        for vertex_id in ("user-42", "agent-17", "wallet-8"):
            edges = await graph.get_edges(vertex_id)
            assert len(edges) == 2 and {e.edge_type for e in edges} == {"ENRICHED_BY"}
        nodes = await graph.get_vertices_for_tenant("tenant-a", limit=100)
        assert "3000000" not in str([v for v in nodes if v.properties.get("report_id")])
        assert not [v for v in nodes if v.vertex_type == VertexType.MCP_CONNECTION
                    and v.properties.get("server_name") == "commerce-watch"]

    _run(project())
    for tenant, until, expected in [
        ("tenant-b", "2026-07-01", "no_dated_match"),
        ("tenant-a", "2026-05-15", "no_dated_match"),
        ("tenant-a", "2026-07-01", "recorded"),
    ]:
        _run(graph.add_edge(Edge(EdgeType.DELEGATES, "user-42", "agent-17", {
            "tenant_id": tenant, "consent_purpose": "agent", "valid_from": "2026-05-01T00:00:00Z",
            "valid_to": until + "T00:00:00Z",
        })))
        assert client.get(path).json()["delegation_context"][0]["status"] == expected
    monkeypatch.setattr(_Tenant, "tenant_id", "tenant-b")
    assert client.get(path).status_code == 404
    monkeypatch.setattr(_Tenant, "tenant_id", "tenant-a")
    _run(ConsentReceiptRepository().record(
        "revoke", "tenant-a", "financial_activity", "revoked", subject_id="user-42",
    ))
    assert client.get(path).status_code == 404


def test_public_history_retains_latest_projection_and_validates_freshness(spine_off):
    import json
    from datetime import datetime, timezone
    from actions.agentic_observability.mcp_feed import MCPFeedObservation

    now = datetime(2026, 5, 1, 12, 1, tzinfo=timezone.utc)
    assert MCPFeedObservation(**_feed_item(max_age_seconds=60)).freshness(now) == "within_window"
    assert MCPFeedObservation(**_feed_item(max_age_seconds=59)).freshness(now) == "stale"
    assert MCPFeedObservation(**_feed_item()).freshness(now) == "unknown"
    assert MCPFeedObservation(**_feed_item(observed_at="2026-05-02T00:00:00Z")).freshness(now) == "future"
    client = _client()
    for index, year in enumerate(["2021", "2020"]):
        item = _feed_item(provider="history", public_sample=True, metrics={"price": str(index)},
                          basis="inferred" if index == 0 else "user_declared",
                          record_id=str(index) * 64, observed_at=year + "-01-01T00:00:00Z")
        assert client.post(_FEED_PATH, json=item).status_code == 201

    async def project():
        graph = get_graph_client()
        await graph.connect()
        for queued in _outbox().values():
            event = _bus_payload_to_sdk_envelope(queued["payload"])
            projected = await SilverDispatcher().project_with_outcome(event)
            for projection in projected.results:
                await SilverGraphProjector().maybe_emit(projection, event)
        nodes = await graph.get_vertices_for_tenant("tenant-a", limit=100)
        node, = [v for v in nodes if v.properties.get("provider_name") == "history"]
        assert node.properties["evidence_status"] == "inferred"
        edges = await graph.get_edges(node.vertex_id, direction="out")
        assert [edge.properties["evidence_status"] for edge in edges] == ["inferred"]
        assert json.loads(node.properties["reported_sample"])["metrics"]["price"] == "0"

    _run(project())


def test_conflicting_replay_cannot_replace_existing_evidence(spine_off):
    client = _client()
    original = client.post(_FEED_PATH, json=_feed_item())
    assert original.status_code == 201
    replay = client.post(_FEED_PATH, json=_feed_item(metrics={"funding_rate": "1"}))
    assert replay.status_code == 409
    report = client.get(f'{_FEED_PATH}/{original.json()["observation_id"]}')
    assert report.json()["metrics"] == _feed_item()["metrics"]
    assert len(_outbox()) == 1


def test_financial_reads_costs_conflicts_lineage_and_consent(spine_off):
    from datetime import datetime, timedelta, timezone
    import middleware.middleware as mw
    from governance.consent.authority import ConsentReceiptRepository
    from shared.graph.graph import Vertex, VertexType

    path = "/v1/observability/mcp/intelligence"
    assert ("POST", path) in mw._READ_SEMANTIC_POST_ROUTES
    assert mw._ACCESS_KIT_CAPABILITIES["POST", path] in mw._NOT_DELEGATED_CAPABILITIES
    assert path not in mw._MCP_OAUTH_READ_ROUTES
    assert ("POST", _FEED_PATH) not in mw._ACCESS_KIT_CAPABILITIES
    client = _client()
    graph = get_graph_client()
    agent = {"id": "bot", "kind": "agent"}
    user = {"id": "owner", "kind": "human"}
    wallet = {"id": "wallet", "kind": "wallet"}

    async def seed():
        await graph.connect()
        for kind, item in [(VertexType.AGENT, agent), (VertexType.USER, user), (VertexType.WALLET, wallet)]:
            await graph.add_vertex(Vertex(kind, item["id"], {"tenantId": "tenant-a"}))
        await ConsentReceiptRepository().record(
            "yes", "tenant-a", "financial_activity", "granted", subject_id="owner", mode="opt_in",
        )

    _run(seed())

    def post(i, **fields):
        item = _feed_item(
            record_id=f"{i:064x}", subject=agent, participants={"requester": user, "wallet": wallet},
            activity="charge", dimensions={"instrument": "ETH"}, **fields,
        )
        resp = client.post(_FEED_PATH, json=item)
        assert resp.status_code == 201, resp.text
        return resp.json()["observation_id"]

    def read(recipe, **kwargs):
        response = client.post(path, json={"recipe": recipe, **kwargs})
        assert response.status_code == 200, response.text
        assert "no-store" in response.headers["cache-control"]
        data = response.json()
        assert "tenant-a" not in str(data)
        return data

    fields = dict(stage="settled", metric_units={"gas_cost": "USD"})
    a = post(1, correlation_id="f" * 64, metrics={"gas_cost": "2.01"}, **fields)
    b = post(2, correlation_id="f" * 64, metrics={"gas_cost": "2.02"}, provider="bank", **fields)
    c = post(3, metrics={"gas_cost": "0.000000000000000001"}, prior_observation_id=a, **fields)
    post(4, metrics={"gas_cost": "1"}, **fields)
    post(5, metrics={"gas_cost": "9"}, basis="inferred", **fields)
    post(6, metrics={"gas_cost": "1"}, stage="denied", metric_units={"gas_cost": "EUR"})
    observed = datetime.now(timezone.utc) - timedelta(hours=1)
    public = _feed_item(record_id="a" * 64, public_sample=True, observed_at=observed.isoformat(),
                        dimensions={"instrument": "ETH"})
    assert client.post(_FEED_PATH, json=public).status_code == 201
    market, = read("market")["reports"]
    receipt = client.get(f"{_FEED_PATH}/{market['id']}").json()
    assert receipt["public_sample"] and receipt["source"] == market["source"]
    assert "source" not in client.get(f"{_FEED_PATH}/{c}").json()
    assert read("market", receipt=c)["reports"] == []
    assert read("market", as_of=observed.isoformat())["reports"] == []
    assert [row["id"] for row in read("trace", receipt=c)["reports"]] == [c, a]
    assert read("outcome", receipt=c)["outcome"]["settlement_verified"] is False
    reconciliation = read("reconcile", subject=agent)
    assert reconciliation["matches"][0]["state"] == "conflicting"
    assert any(link["kind"] == "prior_receipt" and link["first"] == a and link["second"] == c
               for link in reconciliation["lineage"])
    assert any(link["across_sources"] and link["kind"] == "shared_reference"
               for link in reconciliation["lineage"])
    assert "conflicting_reports" in read("gaps", subject=agent)["gaps"]
    assert read("exposure", subject=user)["groups"][0]["count"] == 6
    assert read("relationships", subject=agent)["reports"][0]["participants"]
    assert read("wallet", subject=wallet)["groups"][0]["instruments"] == ["ETH"]
    assert read("compare", subject=agent, compare_to=user)["shared"]["instruments"] == ["ETH"]
    assert "delegation_unconfirmed" in read("delegation", subject=user)["gaps"]
    first = read("footprint", subject=agent, limit=1)
    assert first["truncated"] and first["next_cursor"]
    costs = read("cost", subject=agent)["groups"][0]["costs"]
    assert costs["components"] == [{"unit": "USD", "metric": "gas_cost", "amount": "1.000000000000000001"}]
    assert {a, b} <= set(costs["omitted"])
    assert client.post(path, json={"recipe": "market", "tenant_id": "foreign"}).status_code == 422
    assert client.post(path, json={"recipe": "compare", "subject": agent}).status_code == 422
    assert client.post(path, json={"recipe": "market", "limit": 101}).status_code == 422
    _run(ConsentReceiptRepository().record(
        "no", "tenant-a", "financial_activity", "denied", subject_id="owner", mode="opt_in",
    ))
    assert read("footprint", subject=user)["state"] == "withheld"
    assert read("footprint", subject=agent, limit=1, cursor=first["next_cursor"])["reports"] == []
    assert read("footprint", subject=agent)["reports"] == []
    assert read("trace", receipt=c)["reports"] == []
    assert len(_outbox()) == 7



def test_financial_receipt_integrity_is_distinct_from_source_authority(spine_on):
    client = _client()
    result = client.post(_FEED_PATH, json=_feed_item(public_sample=True, basis="inferred"))
    receipt = result.json()["observation_id"]
    report = client.get(f"{_FEED_PATH}/{receipt}").json()
    assert report["basis"] == "inferred" and report["receipt_integrity"] == "verified"
    row, = _bronze().values()
    row["payload"]["properties"]["mcpFeed"]["metrics"]["funding_rate"] = "99"
    assert client.get(f"{_FEED_PATH}/{receipt}").status_code == 404
    read = client.post("/v1/observability/mcp/intelligence", json={"recipe": "market"}).json()
    assert read["reports"] == [] and "invalid_record" in read["gaps"]


def test_financial_costs_respect_roles_reversals_and_limits(spine_off):
    from shared.graph.graph import Vertex, VertexType

    client = _client()
    path = "/v1/observability/mcp/intelligence"
    agent = {"id": "worker", "kind": "agent"}
    payer = {"id": "payer", "kind": "wallet"}
    requester = {"id": "requester", "kind": "organization"}

    async def seed():
        graph = get_graph_client()
        await graph.connect()
        for kind, actor in [(VertexType.AGENT, agent), (VertexType.WALLET, payer), (VertexType.ORGANIZATION, requester)]:
            await graph.add_vertex(Vertex(kind, actor["id"], {"tenantId": "tenant-a"}))

    _run(seed())

    def post(i, stage, metrics, key="e"):
        item = _feed_item(
            record_id=f"{i:064x}", subject=agent, stage=stage, correlation_id=key * 64,
            participants={"payer": payer, "requester": requester, "payee": agent},
            activity="charge", observed_at=f"2026-06-01T12:00:0{i}Z", metrics=metrics,
            metric_units={k: "USD" for k in metrics},
        )
        assert client.post(_FEED_PATH, json=item).status_code == 201

    def costs(actor, **kwargs):
        data = client.post(path, json={"recipe": "cost", "subject": actor, **kwargs}).json()
        return {c["metric"]: c["amount"] for c in data["groups"][0]["costs"]["components"]}

    post(1, "confirmed", {"gas_cost": "1"})
    assert costs(payer) == {"gas_cost": "1"}
    assert costs(agent) == costs(requester) == {}
    post(2, "settled", {"gas_cost": "1", "tool_cost": "2", "revenue": "3"})
    assert costs(payer, limit=1) == {"tool_cost": "2"}
    assert costs(agent) == {"revenue": "3"}
    post(3, "reversed", {"amount": "3"})
    assert costs(payer) == costs(agent) == {}
    post(4, "settled", {"gas_cost": "0.25"}, key="a")
    post(5, "settled", {"gas_cost": "1.25"}, key="a")
    assert costs(payer, limit=1) == {}
    assert client.post(path, json={"recipe": "cost", "subject": agent, "receipt": "a" * 32}).status_code == 422


def test_receipt_market_context_matches_network_currency_and_cutoff(spine_off):
    client = _client()
    path = "/v1/observability/mcp/intelligence"
    dims = {"instrument": "ETH", "network": "base", "currency": "USD"}

    def post(i, dimensions, public):
        item = _feed_item(record_id=f"{i:064x}", dimensions=dimensions, public_sample=public,
                          observed_at=f"2026-05-01T12:00:0{i}Z")
        result = client.post(_FEED_PATH, json=item)
        assert result.status_code == 201, result.text
        return result.json()["observation_id"]

    matching = post(1, dims, True)
    post(2, dict(dims, network="ethereum"), True)
    post(3, dict(dims, currency="USDT"), True)
    for row in _bronze().values():
        row["received_at"] = "2026-05-01T12:00:04Z"
    receipt = post(5, dims, False)
    post(4, dims, True)  # earlier observation first learned after the event
    result = client.post(path, json={"recipe": "market", "receipt": receipt}).json()
    assert [r["id"] for r in result["reports"]] == [matching]

def test_costs_surface_unpriced_legacy_fees_and_reconcile_aliases(spine_off):
    from shared.graph.graph import Vertex, VertexType

    client = _client()
    actor = {"kind": "agent", "id": "worker"}
    graph = get_graph_client()
    _run(graph.connect())
    _run(graph.add_vertex(Vertex(VertexType.AGENT, "worker", {"tenantId": "tenant-a"})))

    def post(n, **kwargs):
        item = _feed_item(record_id=f"{n:064x}", subject=actor, category="exchange", activity="fill", **kwargs)
        response = client.post(_FEED_PATH, json=item)
        assert response.status_code == 201, response.text
        return response.json()["observation_id"]

    def read(recipe="cost"):
        return client.post("/v1/observability/mcp/intelligence",
                           json={"recipe": recipe, "subject": actor}).json()

    first = post(1, metrics={"fee": "0.2"}, dimensions={"currency": "USD"})
    second = post(2, metrics={"commission": "0.3"})
    result = read()
    assert "excluded_cost_components" in result["gaps"]
    costs = result["groups"][0]["costs"]
    assert costs["components"] == [] and set(costs["omitted"]) == {first, second}
    assert all(set(x["reasons"]) == {"missing_unit", "unconfirmed_stage"} for x in costs["exclusions"])

    shared = dict(stage="filled", correlation_id="e" * 64)
    a = post(3, metrics={"commission": "1"}, metric_units={"commission": "USD"}, **shared)
    b = post(4, provider="mirror", metrics={"trading_commission": "2"},
             metric_units={"trading_commission": "USD"}, **shared)
    assert read("reconcile")["matches"][0]["differences"] == ["trading_commission"]
    multi = post(5, stage="filled", metrics={"fee": "3", "trading_commission": "3"},
                 metric_units={"fee": "ETH", "trading_commission": "ETH"})
    post(6, stage="filled", metrics={"fee": "0.001"}, metric_units={"fee": "ETH"})
    result = read()
    costs = result["groups"][0]["costs"]
    assert {a, b, multi} <= set(costs["omitted"])
    assert costs["components"] == [{"metric": "trading_commission", "amount": "0.001", "unit": "ETH"}]
    assert "missing_event_reference" in result["gaps"]


def test_financial_history_continues_across_empty_scans_ties_and_late_imports(spine_off, monkeypatch):
    from actions.agentic_observability import intelligence
    from shared.graph.graph import Vertex, VertexType

    monkeypatch.setattr(intelligence, "RECENT_LIMIT", 3)
    client = _client()
    graph = get_graph_client()
    _run(graph.connect())
    _run(graph.add_vertex(Vertex(VertexType.AGENT, "a", {"tenantId": "tenant-a"})))
    actor = {"kind": "agent", "id": "a"}
    path = "/v1/observability/mcp/intelligence"

    def post(i, **kwargs):
        record = _feed_item(record_id=f"{i:064x}", subject=actor, **kwargs)
        response = client.post(_FEED_PATH, json=record)
        assert response.status_code == 201, response.text
        return response.json()["observation_id"]

    expected = {post(i) for i in range(1, 5)}
    for row in _bronze().values():
        row["created_at"] = "2026-05-02T00:00:00+00:00"
    for i in range(5, 8):
        post(i, provider="other")
    request = {"recipe": "footprint", "subject": actor, "limit": 2, "provider": "unlisted-venue"}
    first = client.post(path, json=request).json()
    assert first["reports"] == [] and first["state"] == "partial"
    cursor = first["next_cursor"]
    assert "tenant-a" not in cursor
    for override in ({"cursor": "bad"}, {"provider": "other"}, {"limit": 1},
                     {"recipe": "compare", "compare_to": {"kind": "agent", "id": "b"}},
                     {"recipe": "trace", "receipt": "1" * 32}):
        assert client.post(path, json={**request, "cursor": cursor, **override}).status_code == 422
    post(8)
    seen = []
    while cursor:
        response = client.post(path, json={**request, "cursor": cursor})
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["as_of"] == first["as_of"]
        assert "continued_history" in data["gaps"]
        seen.extend(r["id"] for r in data["reports"])
        cursor = data.get("next_cursor")
        assert len(seen) <= 4
    assert len(seen) == 4 and set(seen) == expected


@pytest.mark.skipif(not os.getenv("TEST_PG_DSN"), reason="requires a test PostgreSQL")
def test_financial_history_pages_past_500_on_postgres(monkeypatch):
    import json
    import asyncpg
    from shared.graph.graph import Vertex, VertexType
    from actions.agentic_observability.intelligence import EvidenceQuery, investigate
    from ingestion.ingestion.bronze_bulk import _payload_bytes_and_hash
    from repositories.lake import BronzeRepository

    async def exercise():
        conn = await asyncpg.connect(os.environ["TEST_PG_DSN"])

        async def pool(_repo):
            return conn

        async def ready(_repo):
            pass

        monkeypatch.setattr(BronzeRepository, "_ensure_pool", pool)
        monkeypatch.setattr(BronzeRepository, "_ensure_table", ready)
        try:
            await conn.execute("CREATE TEMP TABLE bronze_sdk_events(id TEXT PRIMARY KEY, tenant_id TEXT, data JSONB)")
            feed = _feed_item(public_sample=True)
            payload = {"properties": {"mcpFeed": feed}}
            stamp = "2026-05-01T13:00:00+00:00"
            base = {"created_at": stamp, "received_at": stamp, "source": "agentic_observability",
                    "source_tag": "mcp", "payload": payload, "payload_hash": _payload_bytes_and_hash(payload)[1]}
            records = []
            for i in range(506):
                key = f"{i:032x}"
                tenant = "tenant-a" if i < 505 else "other"
                records.append((key, tenant, json.dumps(dict(base, id=key, tenant_id=tenant, event_id=key))))
            await conn.executemany("INSERT INTO bronze_sdk_events VALUES ($1,$2,$3::jsonb)", records)
            cursor, ids = None, []
            for _ in range(6):
                result = await investigate("tenant-a", EvidenceQuery(recipe="market", limit=100, cursor=cursor))
                ids.extend(r["id"] for r in result["reports"])
                cursor = result.get("next_cursor")
                if not cursor:
                    break
            assert cursor is None
            assert ids == [f"{i:032x}" for i in reversed(range(505))]

            # A busy tenant's other actors never use up the scan for one actor.
            graph = get_graph_client()
            await graph.connect()
            await graph.add_vertex(Vertex(VertexType.AGENT, "bot", {"tenantId": "tenant-a"}))
            old = {"properties": {"mcpFeed": _feed_item(record_id="2" * 64, subject={"kind": "agent", "id": "bot"})}}
            row = dict(base, payload=old, payload_hash=_payload_bytes_and_hash(old)[1], id="bot", tenant_id="tenant-a",
                       event_id="b" * 32, created_at="2026-05-01T12:30:00+00:00")
            await conn.execute("INSERT INTO bronze_sdk_events VALUES ('bot','tenant-a',$1::jsonb)", json.dumps(row))
            for recipe in ("footprint", "control"):
                found = await investigate("tenant-a", EvidenceQuery(recipe=recipe, subject={"kind": "agent", "id": "bot"}))
                if recipe == "footprint":
                    assert [r["id"] for r in found["reports"]] == ["b" * 32] and "recent_scan_limit" not in found["gaps"]
                else:
                    # The page keeps its order; the analysis still knows about the older report.
                    assert found["reports"] == [] and found["analysis"]["reports_considered"] == 501
                    assert found["next_cursor"]

            # A correction applies to the actor it no longer names.
            await graph.add_vertex(Vertex(VertexType.AGENT, "peer", {"tenantId": "tenant-a"}))
            await graph.add_vertex(Vertex(VertexType.ORGANIZATION, "shop", {"tenantId": "tenant-a"}))
            for i, payer in enumerate(("bot", "peer")):
                fields = {"supersedes_record_id": "3" * 64} if i else {}
                payload = {"properties": {"mcpFeed": _feed_item(record_id=f"{i + 3}" * 64, **fields, participants={
                    "payer": {"kind": "agent", "id": payer}, "payee": {"kind": "organization", "id": "shop"}})}}
                row = dict(base, payload=payload, payload_hash=_payload_bytes_and_hash(payload)[1], id=payer + "-paid",
                           tenant_id="tenant-a", event_id=f"{i + 3}" * 32)
                await conn.execute("INSERT INTO bronze_sdk_events VALUES ($1,'tenant-a',$2::jsonb)", row["id"], json.dumps(row))
            found = await investigate("tenant-a", EvidenceQuery(recipe="footprint", subject={"kind": "agent", "id": "bot"}))
            assert {r["id"]: r.get("corrected") for r in found["reports"]} == {"b" * 32: None, "3" * 32: True}
        finally:
            await conn.close()

    _run(exercise())


def test_flow_scope_mismatches_and_explicit_references():
    from actions.agentic_observability.intelligence import _flows, _lineage, _reconcile
    from actions.agentic_observability.mcp_feed import MCPFeedObservation

    def report(**fields):
        return MCPFeedObservation.model_validate(_feed_item(**{
            "subject": {"kind": "agent", "id": "trader"}, "correlation_id": "a"*64,
            "metrics": {"net_flow": "1.0000000000000000001"}, "metric_units": {"net_flow": "ETH"},
            "participants": {"payer": {"kind": "wallet", "id": "one"}}, "stage": "confirmed",
            "activity": "transfer", "dimensions": {"network": "base"}, **fields,
        }))

    a = report()
    b = report(provider="second", metric_units={"net_flow": "USDC"})
    c = report(provider="third", participants={"payer": {"kind": "wallet", "id": "other"}})
    items = [("a", a), ("b", b), ("c", c)]
    matches, conflicts = _reconcile(items)
    assert matches[0]["state"] == "unresolved" and matches[0]["unit_mismatches"] == ["net_flow"]
    assert matches[1]["role_mismatches"] == ["payer"] and {"a", "c"} <= conflicts
    assert not _lineage([("a", a), ("d", report(correlation_id="b"*64))])
    assert not _lineage([("a", a), ("d", report(subject={"kind": "agent", "id": "other"}, participants={}))])
    assert _flows(a.subject, items[:1], [a])["net"][0]["amount"] == "1.0000000000000000001"
    assert _flows(a.subject, items[:1], [a,b])["excluded"] == ["a"]
    assert not _flows(a.subject, items[:1], [a,report(stage="removed")])["net"]
    assert not _flows(a.participants["payer"], items[:1], [a])["net"]
