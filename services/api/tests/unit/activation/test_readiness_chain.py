"""One readiness chain: stages, per-app entries and per-360 states from injected evidence."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tenancy.activation import readiness as R

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
T = "tenant-ready"

SURFACES = (
    {"id": "profile360", "displayName": "Profile 360", "domainSlots": [
        {"id": "identity_spine", "requirement": "required", "canonicalAuthorityRefs": ["identity"]},
        {"id": "relationships", "requirement": "required", "canonicalAuthorityRefs": ["graph"]},
        {"id": "extras", "requirement": "optional", "canonicalAuthorityRefs": ["unknown_store"]},
    ]},
    {"id": "agent360", "displayName": "Agent 360", "domainSlots": [
        {"id": "execution", "requirement": "required", "canonicalAuthorityRefs": ["agent_executions"]},
    ]},
)


def _sources(activation=None, installs=(), pipeline=None, presence=None, failing=()):
    async def act(_t):
        if "activation" in failing:
            raise RuntimeError("down")
        return activation or {}

    async def inst(_t):
        if "sdk_fleet" in failing:
            raise RuntimeError("down")
        return list(installs)

    async def pipe(_t):
        return pipeline or {}

    async def pres(_t, refs):
        known = presence or {}
        return {r: known[r] for r in refs if r in known}

    return R.ReadinessSources(activation=act, installations=inst, pipeline=pipe, presence=pres,
                              surfaces=SURFACES, now=lambda: NOW)


def _install(sdk_id, *, seen_ago=30, status="healthy", platform="web"):
    return {"installation_id": sdk_id, "platform": platform, "sdk_version": "3.1.0",
            "last_seen": (NOW - timedelta(seconds=seen_ago)).isoformat() if seen_ago is not None else None,
            "health_summary": {"status": status, "composite": 91.0}}


def _stages(out):
    return {s["id"]: s for s in out["stages"]}


async def test_a_new_tenant_is_waiting_on_credentials_and_every_surface_is_not_configured():
    out = await R.build_readiness(T, _sources(activation={"state": "not_started"},
                                              pipeline={"bronze_events": 0, "api_keys": 0},
                                              presence={"identity": False, "graph": False,
                                                        "agent_executions": False}))
    stages = _stages(out)
    assert [s["id"] for s in out["stages"]] == list(R.STAGE_ORDER)
    assert stages["credentials"]["state"] == "waiting"
    assert stages["credentials"]["blocking_reason"] == "no_api_key_created"
    assert {s["id"]: s["state"] for s in out["surfaces"]} == {"profile360": "not_configured",
                                                             "agent360": "not_configured"}
    assert "credentials:no_api_key_created" in out["blocking_reasons"]
    assert out["overall"] == "in_progress"


async def test_keys_without_events_are_configured_not_observed():
    out = await R.build_readiness(T, _sources(
        activation={"state": "waiting_for_event", "created_key_ids": ["k1"],
                    "waiting_reason": "no_events_received_yet"},
        installs=[_install("web-1", seen_ago=None)], pipeline={"bronze_events": 0},
        presence={"identity": False, "graph": False}))
    stages = _stages(out)
    assert stages["credentials"]["state"] == "ready"
    assert stages["first_event"]["state"] == "waiting"
    assert out["apps"][0]["status"] == "silent" and out["apps"][0]["stage"]["blocking_reason"] == "no_heartbeat_yet"
    assert {s["state"] for s in out["surfaces"]} == {"configured_not_observed"}


async def test_events_without_canonical_rows_are_observed_not_projected():
    out = await R.build_readiness(T, _sources(
        activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e1"}},
        installs=[_install("web-1")],
        pipeline={"bronze_events": 12, "outbox_pending": 12, "silver_projected": 0,
                  "oldest_pending_age_seconds": 20},
        presence={"identity": False, "graph": False, "agent_executions": False}))
    stages = _stages(out)
    assert stages["first_event"]["state"] == "ready"
    assert stages["silver_projected"]["blocking_reason"] == "awaiting_first_projection"
    assert {s["state"] for s in out["surfaces"]} == {"observed_not_projected"}


async def test_surfaces_split_into_ready_and_partial_from_required_slots_only():
    out = await R.build_readiness(T, _sources(
        activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e1"}},
        installs=[_install("web-1"), _install("ios-1", platform="ios")],
        pipeline={"bronze_events": 500, "outbox_pending": 0, "silver_projected": 1},
        presence={"identity": True, "graph": False, "agent_executions": True}))
    by_id = {s["id"]: s for s in out["surfaces"]}
    assert by_id["agent360"]["state"] == "ready"
    profile = by_id["profile360"]
    assert profile["state"] == "partial"
    assert profile["missing_required_slots"] == ["relationships"]
    assert profile["required_slots_ready"] == 1 and profile["required_slots_total"] == 2
    # An authority with no measurable store is reported, never assumed.
    assert profile["unmeasured_authorities"] == ["unknown_store"]
    assert _stages(out)["graph"]["blocking_reason"] == "no_graph_edges"
    assert sorted(a["platform"] for a in out["apps"]) == ["ios", "web"]


async def test_projection_lag_degrades_the_chain_and_projected_surfaces():
    out = await R.build_readiness(T, _sources(
        activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e1"}},
        installs=[_install("web-1"), _install("web-2", seen_ago=3600)],
        pipeline={"bronze_events": 900, "outbox_pending": 400, "silver_projected": 1,
                  "oldest_pending_age_seconds": R.PROJECTION_LAG_DEGRADED_SECONDS + 1},
        presence={"identity": True, "graph": True, "agent_executions": True}))
    stages = _stages(out)
    assert stages["silver_projected"]["state"] == "degraded"
    assert stages["sdk_healthy"]["state"] == "degraded"
    assert stages["sdk_healthy"]["evidence"]["not_healthy"] == ["web-2"]
    assert {s["state"] for s in out["surfaces"]} == {"degraded"}
    assert out["overall"] == "degraded"


async def test_everything_ready_is_ready():
    out = await R.build_readiness(T, _sources(
        activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e1"}},
        installs=[_install("web-1")],
        pipeline={"bronze_events": 900, "outbox_pending": 0, "silver_projected": 1},
        presence={"identity": True, "graph": True, "agent_executions": True}))
    assert out["overall"] == "ready" and out["blocking_reasons"] == []
    assert {s["id"]: s["state"] for s in out["surfaces"]} == {"profile360": "ready", "agent360": "ready"}


async def test_a_failing_source_is_a_blocking_reason_not_an_error():
    out = await R.build_readiness(T, _sources(
        activation={"created_key_ids": ["k1"]}, failing={"sdk_fleet"},
        pipeline={"bronze_events": 3, "silver_projected": 1},
        presence={"identity": True, "graph": True}))
    stages = _stages(out)
    assert stages["sdk_installed"]["state"] == "unknown"
    assert "source_unavailable:sdk_fleet:RuntimeError" in out["blocking_reasons"]
    assert out["overall"] == "partial"


def test_authority_refs_map_to_tables_only_when_the_table_exists():
    known = {"graph_edges", "attribution_runs", "identity_subjects"}
    assert R.authority_tables("graph", known) == ("graph_edges",)
    assert R.authority_tables("attribution_runs", known) == ("attribution_runs",)
    assert R.authority_tables("identity", known) == ("identity_subjects",)
    assert R.authority_tables("risk_signals", known) == ()


async def test_the_route_returns_the_chain(monkeypatch):
    from types import SimpleNamespace

    from tenancy.activation import routes

    class _Tenant:
        tenant_id = T

        def require_permission(self, _p):
            return None

    sources = _sources(activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e"}},
                       installs=[_install("web-1")],
                       pipeline={"bronze_events": 1, "silver_projected": 1},
                       presence={"identity": True, "graph": True, "agent_executions": True})
    request = SimpleNamespace(state=SimpleNamespace(tenant=_Tenant()),
                              app=SimpleNamespace(state=SimpleNamespace(activation_readiness_sources=sources)))
    body = await routes.activation_readiness(request)  # on readiness_router
    assert body["data"]["overall"] == "ready"
    assert [s["id"] for s in body["data"]["stages"]] == list(R.STAGE_ORDER)


async def test_launch_checks_are_recorded_with_measured_checks_decided_by_evidence():
    recorded = {"checks": [
        {"name": "tenant_created", "status": "passed"},
        {"name": "events_received", "status": "pending"},
        {"name": "identity_resolution_verified", "status": "passed"},
        {"name": "sdk_or_connector_configured", "status": "passed"},
        {"name": "data_quality_verified", "status": "passed"},
        {"name": "profile360_verified", "status": "pending"},
    ]}

    async def launch(_t):
        return recorded

    src = _sources(activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e"}},
                   installs=[], pipeline={"bronze_events": 5, "silver_projected": 1},
                   presence={"identity": False, "graph": True, "agent_executions": True})
    src = R.ReadinessSources(**{**src.__dict__, "launch": launch})
    out = await R.build_readiness(T, src)
    checks = {c["name"]: c for c in out["checks"]}
    assert checks["tenant_created"] == {"name": "tenant_created", "status": "passed", "source": "recorded"}
    assert checks["events_received"]["status"] == "passed" and checks["events_received"]["source"] == "measured"
    # Measured evidence outranks a recorded pass.
    assert checks["identity_resolution_verified"]["status"] == "pending"
    # No SDK installed, but a connector can satisfy it: the recorded pass stands.
    assert checks["sdk_or_connector_configured"]["status"] == "passed"
    assert checks["data_quality_verified"]["source"] == "recorded"
    assert out["ready"] is False and "identity_resolution_verified" in out["blocking"]


async def test_without_a_launch_snapshot_the_measured_checks_still_appear():
    out = await R.build_readiness(T, _sources(
        activation={"created_key_ids": ["k1"], "first_sdk_event": {"event_id": "e"}},
        installs=[_install("web-1")], pipeline={"bronze_events": 5, "silver_projected": 1},
        presence={"identity": True, "graph": True, "agent_executions": True}))
    names = {c["name"]: c["status"] for c in out["checks"]}
    assert names["events_received"] == "passed" and names["graph_projection_verified"] == "passed"
