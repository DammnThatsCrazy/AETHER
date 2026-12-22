"""WO-03: an interpreter for every semantic source type.

* Import ``action`` rows derive their action from ``action_type`` with the same
  rules as SDK event names; declared entities / resources / identifiers are
  declarations; an unknown declared kind is not interpreted.
* Provider deliveries acquired by webhook are ``webhook`` facts with the
  provider fact id, so webhook + poll of one record is one fact.
* Access Kit calls over MCP / CLI are ``invoked`` (or ``failed``) on a ``tool``;
  the client name is context, never the actor.
* The import commit records the facts and a rollback removes them; the
  middleware records MCP / CLI facts off the request path.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from shared.semantic.generated_registry import SEMANTIC_BINDINGS
from shared.semantic.normalize import (
    derive_action_and_kind,
    fact_from_access_interaction,
    fact_from_import_record,
    fact_from_provider_event,
)
from shared.semantic.store import SemanticFactStore

T = "tenant-a"
NOW = "2026-11-24T00:00:00Z"


@pytest.fixture(autouse=True)
def _memory_store(monkeypatch):
    async def no_pool():
        return None

    monkeypatch.setattr("repositories.repos.get_pool", no_pool)
    SemanticFactStore._memory.clear()
    yield
    SemanticFactStore._memory.clear()


def _import(primitive, row=0, **fields):
    return {"primitive": primitive, "row": row, "file_id": "f1", "fields": fields}


def test_runtime_derivation_matches_every_generated_derived_binding():
    derived = [b for b in SEMANTIC_BINDINGS.values() if b.get("derived")]
    assert derived
    for binding in derived:
        action, _kind, _verb = derive_action_and_kind(binding["eventType"])
        assert action == binding["action"], binding["eventType"]


def test_an_import_action_row_is_behaviour_with_a_derived_action():
    fact = fact_from_import_record(
        _import("action", row=3, action_type="Order Completed", entity_ref="cust-1",
                resource_ref="o-9", occurred_at="2026-11-01T10:00:00Z"),
        tenant_id=T, import_id="imp-1", committed_at=NOW)
    assert fact.action == "completed" and fact.object.kind == "order" and fact.object.id == "o-9"
    assert fact.actor.kind == "person" and fact.actor.ref.id == "cust-1"
    assert fact.binding == "derived" and fact.provenance.source_type == "import"
    assert fact.provenance.source_record_id == "imp-1:f1:3:action"
    assert fact.time.occurred_at.isoformat().startswith("2026-11-01")


def test_an_import_action_with_no_known_verb_is_observed_and_marked_registry():
    fact = fact_from_import_record(_import("action", action_type="mystery_ping"),
                                   tenant_id=T, import_id="imp-1", committed_at=NOW)
    assert fact.action == "observed" and fact.binding == "registry"
    assert fact.object.kind == "event"
    assert fact.actor.kind == "service" and fact.actor.ref.id == "import:imp-1"


def test_declared_entities_resources_and_identifiers():
    entity = fact_from_import_record(_import("entity", entity_type="Customer", external_id="c1"),
                                     tenant_id=T, import_id="imp-1", committed_at=NOW)
    assert (entity.action, entity.object.kind, entity.object.id) == ("created", "person", "c1")
    company = fact_from_import_record(_import("entity", entity_type="company", external_id="acme"),
                                      tenant_id=T, import_id="imp-1", committed_at=NOW)
    assert company.object.kind == "organization"
    resource = fact_from_import_record(_import("resource", resource_type="subscription", external_id="s1"),
                                       tenant_id=T, import_id="imp-1", committed_at=NOW)
    assert resource.object.kind == "subscription"
    ident = fact_from_import_record(_import("identifier", identifier_type="email_hash", value="h",
                                            entity_ref="c1"),
                                    tenant_id=T, import_id="imp-1", committed_at=NOW)
    assert (ident.action, ident.object.kind, ident.object.id) == ("identified", "person", "c1")
    assert ident.context["identifier_type"] == "email_hash"


def test_unknown_declared_kinds_and_uninterpreted_primitives_yield_no_fact():
    for record in (_import("entity", entity_type="spaceship", external_id="x"),
                   _import("entity", entity_type="person"),          # no external id
                   _import("location", entity_ref="c1", country="GB"),
                   _import("metric", metric_name="m", value=1),
                   {"primitive": "entity", "fields": {"external_id": "x"}}):  # no row
        assert fact_from_import_record(record, tenant_id=T, import_id="imp-1", committed_at=NOW) is None


def _provider(mode):
    return {"tenant_id": T, "source_record_id": "ord-1", "event_type": "commerce.order.created",
            "provider": "shopify", "account_id": "acct", "occurred_at": NOW,
            "data": {"order": {"order_id": "1001"}}, "context": {"acquisition_mode": mode}}


def test_webhook_deliveries_are_webhook_facts_with_the_provider_fact_id():
    webhook, poll = fact_from_provider_event(_provider("webhook")), fact_from_provider_event(_provider("poll"))
    assert webhook.provenance.source_type == "webhook" and poll.provenance.source_type == "provider"
    assert webhook.fact_id == poll.fact_id
    assert webhook.context["acquisition_mode"] == "webhook"


@pytest.mark.parametrize("protocol", ["mcp", "cli"])
def test_access_interactions_are_tool_invocations(protocol):
    fact = fact_from_access_interaction(
        {"protocol": protocol, "capability_id": "entities.list", "outcome": "allowed",
         "operation": "read", "interaction_class": "query", "client_reported": "Claude Code"},
        tenant_id=T, record_id="audit-1", actor_id="key-1", actor_type="api_key", occurred_at=NOW)
    assert fact.action == "invoked" and fact.object.kind == "tool" and fact.object.id == "entities.list"
    assert fact.provenance.source_type == protocol and fact.binding == "registry"
    # The self-reported client name is context, never the actor.
    assert fact.actor.kind == "service" and fact.actor.ref.id == "key-1"
    assert fact.context["client_reported"] == "Claude Code"


def test_blocked_or_failed_calls_are_failed_and_other_protocols_are_not_interpreted():
    blocked = fact_from_access_interaction({"protocol": "mcp", "capability_id": "x.y", "outcome": "blocked"},
                                           tenant_id=T, record_id="a", actor_id=None, actor_type=None,
                                           occurred_at=NOW)
    assert blocked.action == "failed" and blocked.actor.kind == "unknown"
    assert fact_from_access_interaction({"protocol": "sdk", "capability_id": "x.y"}, tenant_id=T,
                                        record_id="a", actor_id="u", actor_type="user",
                                        occurred_at=NOW) is None


async def test_the_import_commit_records_facts_and_a_rollback_removes_them():
    from ingestion.imports import commit

    records = [_import("action", row=0, action_type="order_completed", entity_ref="c1", resource_ref="o1"),
               _import("entity", row=1, entity_type="customer", external_id="c1"),
               _import("location", row=2, entity_ref="c1", country="GB")]
    assert await commit._record_import_semantic_facts(T, "imp-1", records) == 2
    assert await commit._record_import_semantic_facts(T, "imp-1", records) == 2  # idempotent upsert
    assert len(SemanticFactStore._memory) == 2
    await commit._record_import_semantic_facts(T, "imp-10", records[:1])  # prefix must not collide
    assert await SemanticFactStore().delete_import(T, "imp-1") == 2
    assert [row["source_record_id"] for row in SemanticFactStore._memory.values()] == ["imp-10:f1:0:action"]


async def test_the_middleware_records_mcp_facts_off_the_request_path(monkeypatch):
    from middleware import middleware

    written = []

    async def record(metadata, **kwargs):
        written.append((metadata["capability_id"], kwargs["record_id"], kwargs["actor_type"]))
        return 1

    monkeypatch.setattr("shared.semantic.store.record_access_interaction", record)
    middleware._schedule_access_semantic_fact({"protocol": "mcp", "capability_id": "entities.list"},
                                              T, "audit-1", "user-a", "user")
    middleware._schedule_access_semantic_fact({"protocol": "sdk", "capability_id": "entities.list"},
                                              T, "audit-2", "user-a", "user")
    await asyncio.gather(*list(middleware._pending_semantic_facts))
    assert written == [("entities.list", "audit-1", "user")]


async def test_profile360_state_reports_canonical_activity_from_every_source():
    from identity.profile.profile360_provider import canonical_activity_dimension
    from shared.semantic.normalize import fact_from_sdk_event

    store = SemanticFactStore()
    sdk = fact_from_sdk_event({"type": "page", "id": "m1", "timestamp": "2026-11-02T00:00:00Z",
                               "userId": "user-1", "properties": {"url": "/pricing"}}, tenant_id=T)
    imported = fact_from_import_record(
        _import("action", row=0, action_type="order_completed", entity_ref="user-1", resource_ref="o1",
                occurred_at="2026-11-05T00:00:00Z"), tenant_id=T, import_id="imp-1", committed_at=NOW)
    other = fact_from_sdk_event({"type": "page", "id": "m2", "timestamp": "2026-11-03T00:00:00Z",
                                 "userId": "user-2", "properties": {"url": "/"}}, tenant_id=T)
    await store.upsert_many([sdk, imported, other])

    dim = await canonical_activity_dimension(T, ["user-1"], None, store=store)
    assert dim["state"] == "observed" and dim["authority"] == "semantic_facts" and dim["total"] == 2
    assert dim["byAction"] == {"viewed": 1, "completed": 1}
    assert dim["bySource"] == {"sdk": 1, "import": 1}
    assert dim["lastAt"].startswith("2026-11-05") and dim["factIds"][0] == imported.fact_id

    as_of = await canonical_activity_dimension(T, ["user-1"], "2026-11-04T00:00:00Z", store=store)
    assert as_of["total"] == 1 and as_of["bySource"] == {"sdk": 1}
    none = await canonical_activity_dimension(T, ["nobody"], None, store=store)
    assert none["state"] == "unknown" and none["reason"] == "no_canonical_facts_for_subject"
    assert (await canonical_activity_dimension(T, ["user-1"], "not-a-date", store=store))["reason"] == "invalid_as_of"

    class Broken:
        async def activity_summary(self, *a, **k):
            raise RuntimeError("down")

    degraded = await canonical_activity_dimension(T, ["user-1"], None, store=Broken())
    assert degraded["state"] == "degraded" and degraded["reason"] == "semantic_facts_unavailable:RuntimeError"
