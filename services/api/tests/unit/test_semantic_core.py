"""Semantic core (U4): one fact shape for SDK and provider events.

* Bindings turn source event types into an action on an object kind, with the
  object id and value read from named source paths.
* The SDK order and the provider order that share a commerce order reference
  become facts about the same object.
* Unbound event types become visible ``observed`` fallback facts.
* Fact ids are deterministic; the wire shape is camelCase and matches the TS
  twin in ``packages/shared/semantic-core.ts``.
* Legacy ``EntityRef`` models converge on ``SemanticEntityRef``.
* Projection stamps are order-independent and carry the input watermark.
"""

from __future__ import annotations

import json
import re
import typing
from datetime import datetime, timezone
from pathlib import Path

import pytest

from shared.semantic import (
    LEGACY_ENTITY_KIND_MAP,
    SemanticFact,
    entity_ref_from,
    fact_from_provider_event,
    fact_from_sdk_event,
    stamp_projection,
)
from shared.semantic.generated_registry import SEMANTIC_BINDINGS, SEMANTIC_CORE_CONTRACT_VERSION

ROOT = Path(__file__).resolve().parents[4]
TENANT = "t-sem"
ORDER_REF = "shopify:shop:acme.myshopify.com:1001"


def _sdk(event_type, properties=None, **extra):
    envelope = {
        "id": f"msg-{event_type}",
        "type": event_type,
        "timestamp": "2026-11-20T10:00:00Z",
        "receivedAt": "2026-11-20T10:00:02Z",
        "sessionId": "sess-1",
        "anonymousId": "anon-1",
        "properties": properties or {},
        "context": {"tenantId": TENANT, "surface": "web", "page": {"url": "https://acme.test/p/1"}},
    }
    envelope.update(extra)
    return envelope


def _provider(event_type, data, **extra):
    payload = {
        "event_id": f"evt-{event_type}",
        "event_type": event_type,
        "event_family": "commerce",
        "tenant_id": TENANT,
        "provider": "shopify",
        "provider_identity": "shopify.admin.orders_read",
        "source_record_id": f"raw-{event_type}",
        "occurred_at": "2026-11-20T10:00:05Z",
        "observed_at": "2026-11-20T10:01:00Z",
        "account_id": "shop:acme.myshopify.com",
        "data": data,
        "context": {},
    }
    payload.update(extra)
    return payload


def test_sdk_product_view_is_a_viewed_product_fact_with_value_and_context():
    fact = fact_from_sdk_event(_sdk("product_viewed", {"productId": "p-1", "price": 12.5, "currency": "usd"}))
    assert fact.action == "viewed" and fact.binding == "registry"
    assert (fact.object.kind, fact.object.id) == ("product", "p-1")
    assert (fact.value.amount, fact.value.currency) == ("12.5", "USD")
    assert (fact.actor.kind, fact.actor.ref.id) == ("anonymous_visitor", "anon-1")
    assert fact.context == {"session_id": "sess-1", "surface": "web", "page_url": "https://acme.test/p/1"}
    assert fact.time.occurred_at < fact.time.observed_at
    assert (fact.provenance.source_type, fact.provenance.source_record_id) == ("sdk", "msg-product_viewed")
    assert fact.registry_version == SEMANTIC_CORE_CONTRACT_VERSION


def test_sdk_and_provider_orders_with_one_order_ref_name_the_same_object():
    sdk = fact_from_sdk_event(_sdk("order_completed", {
        "commerceOrderRef": ORDER_REF, "orderId": "1001", "revenue": "99.00", "currency": "USD"},
        userId="u-1"))
    provider = fact_from_provider_event(_provider("commerce.order.paid", {
        "order_id": "1001", "currency": "USD",
        "totals": {"total": {"amount": "99.00", "currency": "USD"}},
        "customer": {"customer_id": "c-9"},
    }, context={"commerce_order_ref": ORDER_REF}))
    assert sdk.object == provider.object
    assert (sdk.action, provider.action) == ("purchased", "paid")
    assert sdk.value == provider.value
    assert sdk.actor.ref.id == "u-1"
    # Provider customers are qualified by provider and account.
    assert provider.actor.ref.id == "shopify:shop:acme.myshopify.com:c-9"
    assert sdk.fact_id != provider.fact_id


def test_provider_product_object_uses_the_catalog_identity():
    from value.commerce.catalog_sources import qualified_catalog_id

    fact = fact_from_provider_event(_provider("commerce.product.updated", {"product_id": "101", "title": "Shoe"}))
    assert fact.object.kind == "product"
    assert fact.object.id == qualified_catalog_id("shopify", "shop:acme.myshopify.com", "101")


def test_agent_actor_records_who_it_acted_for():
    fact = fact_from_sdk_event(_sdk("agent_tool_called", {"toolName": "search_flights"}, userId="u-7",
                                    context={"tenantId": TENANT, "actorKind": "agent", "actorId": "agent-1"}))
    assert (fact.actor.kind, fact.actor.ref.id, fact.actor.on_behalf_of.id) == ("agent", "agent-1", "u-7")
    assert (fact.action, fact.object.kind, fact.object.id) == ("invoked", "tool", "search_flights")


def test_unregistered_event_types_become_visible_fallback_facts():
    fact = fact_from_sdk_event(_sdk("tenant_custom_thing", {"selector": "#buy"}))
    assert (fact.action, fact.binding) == ("observed", "fallback")
    assert (fact.object.kind, fact.object.id) == ("event", "msg-tenant_custom_thing")
    assert fact.value is None


def test_every_active_registered_sdk_event_type_has_a_binding():
    registry = json.loads((ROOT / "packages/shared/contracts/event-registry.json").read_text())
    active = {e["type"] for e in registry["events"] if e.get("status") != "deprecated"}
    missing = sorted(t for t in active if f"sdk:{t}" not in SEMANTIC_BINDINGS)
    assert missing == []


@pytest.mark.parametrize(("event_type", "action", "kind", "path"), [
    ("agent_message_sent_observed", "sent", "message", "message_id"),   # verb before `observed`
    ("payment_initiated", "started", "payment", "payment_id"),
    ("notification_clicked", "clicked", "message", "notification_id"),
    ("trading_agent_disabled", "observed", "agent", "agent_id"),       # agent token beats family
    ("chargeback_observed", "observed", "payment", "chargeback_id"),
    ("data_subject_request_received", "observed", "event", "event_id"),  # no guessed kind
])
def test_derived_bindings_follow_the_registry_rules(event_type, action, kind, path):
    binding = SEMANTIC_BINDINGS[f"sdk:{event_type}"]
    assert binding["derived"] is True
    assert (binding["action"], binding["objectKind"]) == (action, kind)
    assert binding["objectId"][0] == f"properties.{path}"


def test_derived_facts_are_labelled_and_resolve_their_object():
    fact = fact_from_sdk_event(_sdk("payment_initiated", {"payment_id": "pay-9"}))
    assert (fact.action, fact.binding) == ("started", "derived")
    assert (fact.object.kind, fact.object.id) == ("payment", "pay-9")
    curated = fact_from_sdk_event(_sdk("page", {"url": "https://acme.test/"}))
    assert curated.binding == "registry"
    # A derived binding with no object id present keeps the action on the source record.
    bare = fact_from_sdk_event(_sdk("payment_initiated"))
    assert (bare.action, bare.object.kind) == ("started", "event")


def test_a_bound_event_missing_its_object_id_keeps_the_action_on_the_source_record():
    fact = fact_from_sdk_event(_sdk("product_viewed", {"name": "No id"}))
    assert (fact.action, fact.binding) == ("viewed", "registry")
    assert (fact.object.kind, fact.object.id) == ("event", "msg-product_viewed")


@pytest.mark.parametrize("bad", [
    {"timestamp": None}, {"id": None, "messageId": None}, {"context": {}},
])
def test_incomplete_sdk_events_yield_no_fact(bad):
    assert fact_from_sdk_event(_sdk("page", **bad)) is None


def test_bad_values_are_dropped_not_guessed():
    fact = fact_from_sdk_event(_sdk("product_viewed", {"productId": "p-1", "price": "lots", "currency": "USD"}))
    assert fact.value is None


def test_fact_ids_are_deterministic_and_the_wire_shape_is_camel_case():
    envelope = _sdk("page", {"url": "https://acme.test/"})
    first, second = fact_from_sdk_event(envelope), fact_from_sdk_event(dict(envelope))
    assert first.fact_id == second.fact_id and first.fact_id.startswith("fact_")
    wire = first.wire()
    assert {"factId", "tenantId", "registryVersion"} <= set(wire)
    assert wire["time"]["occurredAt"].startswith("2026-11-20T10:00:00")
    assert SemanticFact.model_validate(wire) == first


def test_ts_twin_declares_every_semantic_fact_field():
    ts = (ROOT / "packages/shared/semantic-core.ts").read_text()
    block = re.search(r"export interface SemanticFact \{(.*?)\n\}", ts, re.S).group(1)
    ts_fields = set(re.findall(r"^\s+(\w+)\??:", block, re.M))
    py_fields = {field.alias or name for name, field in SemanticFact.model_fields.items()}
    assert ts_fields == py_fields


def test_every_sdk_binding_names_a_registered_event_type():
    registry = json.loads((ROOT / "packages/shared/contracts/event-registry.json").read_text())
    sdk_types = {event["type"] for event in registry["events"]}
    from shared.commerce_contracts.events import COMMERCE_EVENT_FAMILIES

    for binding in SEMANTIC_BINDINGS.values():
        if binding["source"] == "sdk":
            assert binding["eventType"] in sdk_types
        elif binding["source"] == "provider":
            assert binding["eventType"] in COMMERCE_EVENT_FAMILIES
        elif binding["source"] == "import":
            from ingestion.imports.contracts import IMPORT_PRIMITIVES

            assert binding["eventType"] in IMPORT_PRIMITIVES
        else:
            assert binding["source"] in ("mcp", "cli") and binding["eventType"] == "access.interaction"


def test_legacy_entity_refs_converge():
    from graph.operational_intelligence.models import EntityKind, EntityRef as OperationalRef
    from intelligence.targeting_intelligence.models import EntityRef as TargetingRef
    from value.stablecoin.models import EntityRef as StablecoinRef

    assert entity_ref_from(OperationalRef(kind="user", id="u-1")).kind == "person"
    assert entity_ref_from(TargetingRef(kind="org", id="o-1")).kind == "organization"
    assert entity_ref_from(StablecoinRef(kind="wallet", id="0xabc", label="Main")).label == "Main"
    assert entity_ref_from({"kind": "product", "id": "p-1"}).kind == "product"
    with pytest.raises(ValueError):
        entity_ref_from({"kind": "chain", "id": "base"})
    # Every operational kind is mapped or explicitly has no semantic equivalent.
    assert set(typing.get_args(EntityKind)) <= set(LEGACY_ENTITY_KIND_MAP)


def test_projection_stamps_are_order_independent():
    facts = [
        fact_from_sdk_event(_sdk("page", {"url": "https://a.test/"})),
        fact_from_sdk_event(_sdk("product_viewed", {"productId": "p-1"}, receivedAt="2026-11-21T00:00:00Z")),
    ]
    at = datetime(2026, 11, 23, tzinfo=timezone.utc)
    one = stamp_projection("commerce360.product", "1", facts, computed_at=at)
    two = stamp_projection("commerce360.product", "1", list(reversed(facts)), computed_at=at)
    assert one == two
    assert one.input_fact_count == 2
    assert one.input_watermark == datetime(2026, 11, 21, tzinfo=timezone.utc)
    assert stamp_projection("commerce360.product", "1", facts[:1], computed_at=at).input_fact_digest != one.input_fact_digest


def test_a_provider_fact_names_its_event_connection_revision_and_rights_source():
    fact = fact_from_provider_event(_provider(
        "commerce.order.created", {"order_id": "1"}, context={"connection_id": "c1"}, source_revision_key="v2",
        observation_envelope={"rights": {"source_id": "provider-account:c1"}}))
    origin = fact.provenance
    assert (origin.event_id, origin.connection_id, origin.revision, origin.rights_source) == (
        "evt-commerce.order.created", "c1", "v2", "provider-account:c1")
    assert fact.wire()["provenance"]["rightsSource"] == "provider-account:c1"
    # The way back is not part of the identity: the same record stays one fact.
    assert fact.fact_id == fact_from_provider_event(_provider("commerce.order.created", {"order_id": "1"})).fact_id


def test_only_a_server_marked_report_names_a_financial_source():
    properties = {"mcpFeed": {"provider": "kraken", "integration_id": "account-1-balances", "record_id": "a" * 64},
                  "sourceRights": {"source_id": "financial_account:1"}}
    claimed = fact_from_sdk_event(_sdk("agent_activity_observed", properties)).provenance
    assert (claimed.provider, claimed.connection_id, claimed.rights_source) == (None, None, None)
    marked = fact_from_sdk_event(_sdk("agent_activity_observed", properties, validated_mcp_feed=True)).provenance
    assert (marked.provider, marked.connection_id, marked.rights_source, marked.event_id) == (
        "kraken", "account-1-balances", "financial_account:1", "msg-agent_activity_observed")
