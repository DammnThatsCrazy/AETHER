"""WO-09: governed intelligence reads report their own state and never leak secrets."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from intelligence.governed_reads import service as G

T = "tenant-a"


async def _chain(_tenant):
    return {
        "apps": [{"sdk_id": "web-1", "platform": "web", "status": "healthy", "last_heartbeat": "2026-11-24T00:00:00Z"},
                 {"sdk_id": "ios-1", "platform": "ios", "status": "silent", "last_heartbeat": None}],
        "blocking_reasons": ["sdk_not_healthy"],
        "surfaces": [{"id": "agent360", "state": "partial", "missing_required_slots": ["identity"],
                      "unmeasured_authorities": ["graph"], "blocking_reason": "required_slots_missing"},
                     {"id": "profile360", "state": "ready", "missing_required_slots": [], "unmeasured_authorities": []}],
        "stages": [{"id": "credentials", "state": "ready"}, {"id": "graph", "state": "waiting", "blocking_reason": "no_graph"}],
    }


def _connection(**extra):
    base = dict(connection_id="c1", tenant_id=T, provider_identity="shopify", display_name="Shop",
                state=SimpleNamespace(value="active"), credential_ref="secret-ref-1",
                config={"shop_domain": "x.myshopify.com", "api_secret": "s3cr3t"},
                last_successful_sync_at="2026-11-23T00:00:00Z")
    base.update(extra)
    return SimpleNamespace(**base, model_dump=lambda: {**base})


async def test_source_health_lists_sdk_apps_and_connections_without_secrets():
    async def conns(_t):
        return [_connection()]

    out = await G.source_health(T, readiness=_chain, connections=conns)
    assert out["state"] == "available" and out["not_healthy"] == 1
    assert {(s["kind"], s["id"]) for s in out["sources"]} == {("sdk_app", "web-1"), ("sdk_app", "ios-1"),
                                                              ("provider_connection", "c1")}
    assert "secret-ref-1" not in repr(out) and "s3cr3t" not in repr(out)


async def test_source_health_is_degraded_when_a_source_cannot_be_read():
    async def broken(_t):
        raise RuntimeError("down")

    out = await G.source_health(T, readiness=_chain, connections=broken)
    assert out["state"] == "degraded" and out["limitations"] == ["provider_connections_unavailable:RuntimeError"]


async def test_connection_detail_is_tenant_scoped_and_redacts_config_values():
    async def find(_id):
        return _connection()

    async def health(_c):
        return {"status": "healthy"}

    detail = await G.connection_detail(T, "c1", find=find, health=health)
    assert detail["connection"]["config_keys"] == ["api_secret", "shop_domain"]
    assert "credential_ref" not in detail["connection"] and "s3cr3t" not in repr(detail)
    assert detail["health"] == {"status": "healthy"}
    assert await G.connection_detail("other-tenant", "c1", find=find, health=health) is None


async def test_coverage_gaps_list_only_what_is_missing():
    out = await G.coverage_gaps(T, readiness=_chain)
    assert [s["surface_id"] for s in out["surfaces"]] == ["agent360"]
    assert out["stages"] == [{"stage": "graph", "state": "waiting", "blocking_reason": "no_graph"}]


async def test_lineage_traversal_reports_unknown_for_an_agent_outside_the_fold():
    class Repo:
        async def node(self, _t, agent):
            return {"agent_entity_id": agent, "lineage_status": "complete", "path": "p"} if agent == "orch" else None

        async def children(self, _t, _a, _after, _limit):
            return [{"agent_entity_id": "orch/a", "path": "p/a"}]

    class Service:
        repo = Repo()

        async def ancestors(self, _t, _a):
            return {"items": [], "disclosure": {"completeness": "complete"}}

    known = await G.lineage_traversal(T, "orch", service=Service())
    assert known["state"] == "available" and known["children"] == [{"agent_entity_id": "orch/a"}]
    unknown = await G.lineage_traversal(T, "ghost", service=Service())
    assert unknown["state"] == "unknown" and unknown["limitations"] == ["agent_not_in_lineage_projection"]


async def test_graph_changes_are_structure_only_and_paged():
    class Ledger:
        async def list_records(self, tenant_id, aggregate_id=None, limit=1000, *, since_offset=None,
                               touching_vertex=None):
            assert aggregate_id is None and touching_vertex == "a"
            rows = [{"mutation_id": f"m{i}", "ledger_offset": i, "operation": "upsert_edge",
                     "aggregate_id": "OWNS:a:b", "recorded_at": "2026-11-24T00:00:00Z",
                     "payload": {"edge_type": "OWNS", "from_vertex_id": "a", "to_vertex_id": "b",
                                 "properties": {"email": "p@example.com"}}} for i in range(1, 6)]
            return [r for r in rows if since_offset is None or r["ledger_offset"] > since_offset][:limit]

    page = await G.graph_changes(T, "a", limit=2, ledger=Ledger())
    assert [c["ledger_offset"] for c in page["changes"]] == [1, 2] and page["next_since_offset"] == 2
    assert page["changes"][0]["structure"] == {"edge_type": "OWNS", "from_vertex_id": "a", "to_vertex_id": "b"}
    assert "p@example.com" not in repr(page)
    rest = await G.graph_changes(T, "a", since_offset=2, limit=10, ledger=Ledger())
    assert [c["ledger_offset"] for c in rest["changes"]] == [3, 4, 5] and rest["next_since_offset"] is None


def _edge_intent(tenant, frm, to):
    from shared.graph.graph import Edge
    from shared.graph.mutation_intents import edge_intent

    return edge_intent(Edge(edge_type="LOCATED_AT", from_vertex_id=frm, to_vertex_id=to,
                            properties={"tenant_id": tenant}), tenant_id=tenant)


async def test_graph_changes_include_edges_touching_the_subject_at_either_endpoint(monkeypatch):
    # Codex review on #909: edge aggregate ids are ``edge_type:from:to``, so an
    # aggregate-id match on the subject returned only its node mutations.
    from repositories.graph_mutation_ledger import (
        GraphMutationLedgerRepository,
        reset_graph_ledger_memory,
    )
    from shared.graph.graph import GraphClient
    from shared.graph.mutation_gateway import GraphMutationGateway
    from shared.graph.mutation_intents import revocation_intent

    import config.settings as settings_module

    monkeypatch.setattr(settings_module.settings, "temporal_observatory",
                        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"))
    reset_graph_ledger_memory()
    tenant = f"tenant-gc-{uuid.uuid4().hex[:8]}"
    ledger = GraphMutationLedgerRepository()
    client = GraphClient()
    gateway = GraphMutationGateway(graph_client=client, ledger=ledger)
    subject, other = "entity:t:a", "entity:t:a-2"  # ids with ":" and a shared prefix
    for frm, to in ((subject, "geo:city:x"), ("entity:t:b", subject), (other, "geo:city:x")):
        await gateway.apply(_edge_intent(tenant, frm, to))
    await gateway.apply(revocation_intent(from_vertex_id=subject, to_vertex_id="geo:city:x",
                                          edge_type="LOCATED_AT", reason="moved", tenant_id=tenant,
                                          operation="edge_expired"))
    out = await G.graph_changes(tenant, subject, limit=50, ledger=ledger)
    pairs = {(c["structure"]["from_vertex_id"], c["structure"]["to_vertex_id"], c["operation"])
             for c in out["changes"]}
    assert {(f, t) for f, t, _ in pairs} == {(subject, "geo:city:x"), ("entity:t:b", subject)}
    assert (subject, "geo:city:x", "edge_expired") in pairs  # revocations count too
    assert len(out["changes"]) == 3  # the "a-2" edge (shared prefix) is not included
    reset_graph_ledger_memory()


async def test_graph_changes_withhold_communication_edges_without_the_permission(monkeypatch):
    # Codex review on #918: a communication edge's ledger row names both agents
    # and the private observation, so it needs agent_behavior here too.
    from actions.agent_communication.graph import build_mutations
    from repositories.graph_mutation_ledger import (
        GraphMutationLedgerRepository,
        reset_graph_ledger_memory,
    )
    from shared.graph import graph as graph_module
    from shared.graph.graph import GraphClient
    from shared.graph.mutation_gateway import GraphMutationGateway
    from shared.graph.mutation_intents import edge_intent

    import config.settings as settings_module

    monkeypatch.setattr(settings_module.settings, "temporal_observatory",
                        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"))
    reset_graph_ledger_memory()
    tenant = f"tenant-gc-{uuid.uuid4().hex[:8]}"
    ledger = GraphMutationLedgerRepository()
    gateway = GraphMutationGateway(graph_client=GraphClient(), ledger=ledger)
    row = {"tenant_id": tenant, "observation_id": "obs-private", "occurred_at": "2026-12-01T10:00:00+00:00",
           "channel": "direct_message", "transport": "a2a",
           "resolution": {"sender": {"status": "resolved", "canonical_agent_entity_id": "agent-a"},
                          "recipients": [{"status": "resolved", "canonical_agent_entity_id": "agent-b"}]}}
    (message,), _ = build_mutations(row)
    await gateway.apply(edge_intent(message, tenant_id=tenant))
    await gateway.apply(_edge_intent(tenant, "agent-a", "geo:city:x"))

    graph_module.set_communication_graph_access(False)
    denied = await G.graph_changes(tenant, "agent-a", limit=50, ledger=ledger)
    assert [c["structure"]["edge_type"] for c in denied["changes"]] == ["LOCATED_AT"]
    assert "obs-private" not in repr(denied) and "agent-b" not in repr(denied)
    assert "agent_communication_withheld" in denied["limitations"]
    graph_module.set_communication_graph_access(True)
    allowed = await G.graph_changes(tenant, "agent-a", limit=50, ledger=ledger)
    assert {c["structure"]["edge_type"] for c in allowed["changes"]} == {"MESSAGED", "LOCATED_AT"}
    reset_graph_ledger_memory()


async def test_enforce_refuses_a_governed_read_before_it_runs(monkeypatch):
    from fastapi import HTTPException

    from intelligence.governed_reads import routes
    from tenancy.rights_authority import projection_shadow as S

    async def deny(**kwargs):
        return {"mode": "enforce", "decisions": [{"source_id": "s1", "allowed": False, "reason_codes": ["denied"]}]}

    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    monkeypatch.setattr(S, "evaluate_projection_read", deny)
    request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id=T, user_id="u")))
    with pytest.raises(HTTPException) as err:
        await routes._govern(request, "coverage_gaps", "tenant", T)
    assert err.value.status_code == 403 and err.value.detail["restricted_sources"] == ["s1"]


def test_the_governed_reads_are_access_kit_capabilities():
    from middleware import middleware

    caps = {path: cap for (method, path), cap in middleware._ACCESS_KIT_CAPABILITIES.items()
            if path.startswith("/v1/governed-reads")}
    assert set(caps.values()) == {"governed.sources.read", "governed.connection.read", "governed.coverage.read",
                                  "governed.lineage.read", "governed.graph_changes.read"}
    assert set(caps) <= middleware._MCP_OAUTH_READ_ROUTES
