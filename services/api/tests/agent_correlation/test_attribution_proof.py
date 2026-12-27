"""Exact agent proof for a conversion, joined through the tenant's account binding.

A conversion's payment or order ID becomes the same object key the correlation
engine indexes. The proof walks from the system-of-record observation for that
object to the agent side. Only linked verdicts count; a principal an agent
names is reported as declared, never as proof.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from journeys.campaign.attribution_proof import AttributionProof
from shared.agents.gap_owners import NEXT_STEP
from tests.agent_correlation.conftest import connect_verified_account

T0 = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
PAYMENT = "pi_1Abcdefghij"


def _iso(delta_s: int = 0) -> str:
    return (T0 + timedelta(seconds=delta_s)).isoformat()


def _conversion(payment_id: str = PAYMENT, **extra) -> dict:
    row = {"conversion_id": "conv_1", "payment_id": payment_id, "order_id": None, "conversion_source": "stripe"}
    row.update(extra)
    return row


async def _agent_names(service, tenant_id: str, object_id: str, *, principal: str | None = None) -> dict:
    task = await service.register_task(tenant_id, agent_platform="openai", principal_ref=principal)
    await service.ingest_record(tenant_id, "openai", "export", {"data": [
        {"object": "trace", "id": "trace_1", "workflow_name": "checkout", "metadata": {"aether": task["correlation_token"]}},
        {"object": "trace.span", "id": "span_1", "trace_id": "trace_1", "started_at": _iso(1), "ended_at": _iso(2),
         "span_data": {"type": "function", "name": "create_payment", "input": "{}",
                       "output": '{"id": "%s"}' % object_id}},
    ]})
    return task


async def _payment_recorded(service, tenant_id: str, object_id: str = PAYMENT) -> None:
    await service.ingest_record(tenant_id, "stripe", "event", {
        "id": f"evt_{uuid.uuid4().hex[:8]}", "type": "payment_intent.succeeded",
        "created": int((T0 + timedelta(seconds=4)).timestamp()), "livemode": True,
        "data": {"object": {"object": "payment_intent", "id": object_id}},
    })


@pytest.mark.asyncio
async def test_stripe_payment_joins_through_the_binding(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="live")
    await _agent_names(service, tenant_id, PAYMENT)
    await _payment_recorded(service, tenant_id)

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "proven"
    assert proof["references"] == [{
        "kind": "payment_id", "provider_family": "stripe", "object_type": "payment_intent",
        "ref_digest": proof["references"][0]["ref_digest"],
    }]
    assert PAYMENT not in str(proof["references"])
    roles = {o["source_role"] for o in proof["chain"]["observations"]}
    assert {"system_of_record", "tool_bridge"} <= roles
    assert proof["chain"]["proven_links"]
    assert proof["gaps"] == []


@pytest.mark.asyncio
async def test_t28_changing_only_the_action_id_does_not_join(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="live")
    await _agent_names(service, tenant_id, "pi_1Zzzzzzzzzz")
    await _payment_recorded(service, tenant_id)

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    # Time-window candidates may still be shown; none of them is proof.
    assert proof["state"] == "not_proven"
    assert [g["code"] for g in proof["gaps"]] == ["unproven_candidates_only"]
    assert not {o["source_role"] for o in proof["chain"]["observations"]} & {"agent_runtime", "tool_bridge"}


@pytest.mark.asyncio
async def test_payment_without_any_agent_has_no_agent_link(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="live")
    await _payment_recorded(service, tenant_id)

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "not_proven"
    assert [g["code"] for g in proof["gaps"]] == ["no_agent_link"]


@pytest.mark.asyncio
async def test_t28_removing_payment_evidence_withdraws_the_claim(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="live")
    await _agent_names(service, tenant_id, PAYMENT)  # the agent's own claim, with no payment record

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "not_proven"
    assert proof["chain"] is None
    assert [g["code"] for g in proof["gaps"]] == ["no_matching_observation"]


@pytest.mark.asyncio
async def test_declared_binding_gives_candidates_only(service, tenant_id) -> None:
    await service.bindings.put(tenant_id, "stripe", "acct_1", "live")
    await _agent_names(service, tenant_id, PAYMENT)
    await _payment_recorded(service, tenant_id)

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "not_proven"
    assert [g["code"] for g in proof["gaps"]] == ["unproven_candidates_only"]
    assert proof["chain"]["unproven_links"]


@pytest.mark.asyncio
async def test_test_realm_binding_is_a_gap(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="test")

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "not_proven"
    assert [g["code"] for g in proof["gaps"]] == ["test_realm_binding"]


@pytest.mark.asyncio
async def test_other_tenant_observation_never_joins(service, tenant_id) -> None:
    other = f"tenant_{uuid.uuid4().hex[:12]}"
    for tenant in (tenant_id, other):
        await connect_verified_account(tenant, family="stripe", account_key="acct_1", realm="live")
    await _agent_names(service, other, PAYMENT)
    await _payment_recorded(service, other)

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "not_proven"
    assert [g["code"] for g in proof["gaps"]] == ["no_matching_observation"]


@pytest.mark.asyncio
async def test_declared_principal_is_not_proof(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="live")
    task = await _agent_names(service, tenant_id, PAYMENT, principal="user:alice")
    await _payment_recorded(service, tenant_id)

    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())

    assert proof["state"] == "proven"
    assert proof["chain"]["task"] == {
        "task_ref": task["task_ref"], "agent_platform": "openai",
        "declared_principal": {"ref": "user:alice", "basis": "declared"},
    }
    assert "user:alice" not in str(proof["chain"]["proven_links"])


@pytest.mark.asyncio
async def test_reference_gaps(service, tenant_id) -> None:
    proof = AttributionProof(service)
    none = await proof.for_conversion(tenant_id, _conversion(payment_id=None))
    unknown = await proof.for_conversion(tenant_id, _conversion(payment_id="zz_123"))
    unbound = await proof.for_conversion(tenant_id, _conversion())
    assert [g["code"] for g in none["gaps"]] == ["no_reference"]
    assert [g["code"] for g in unknown["gaps"]] == ["unknown_reference_type"]
    assert [g["code"] for g in unbound["gaps"]] == ["no_account_binding"]
    assert "account-bindings/stripe" in unbound["gaps"][0]["remedy"]
    assert none["gaps"][0]["remedy"] == NEXT_STEP["source_owner"]
    assert {none["state"], unknown["state"], unbound["state"]} == {"not_proven"}


@pytest.mark.asyncio
async def test_shopify_order_uses_the_order_type(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="shopify", account_key="acme.myshopify.com", realm="live")
    proof = await AttributionProof(service).for_conversion(
        tenant_id, _conversion(payment_id=None, order_id="5550001", conversion_source="shopify"))
    assert proof["references"][0]["object_type"] == "order"
    assert proof["references"][0]["provider_family"] == "shopify"
    assert [g["code"] for g in proof["gaps"]] == ["no_matching_observation"]


@pytest.mark.asyncio
async def test_correlation_failure_is_unavailable(service, tenant_id) -> None:
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1", realm="live")

    async def broken(*_a, **_k):
        raise RuntimeError("index down")

    service.keys.observations_for = broken
    proof = await AttributionProof(service).for_conversion(tenant_id, _conversion())
    assert proof["state"] == "unavailable"
    assert proof["reason"] == "correlation_read_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("provider, object_type, ref", [
    ("stripe", "payment_intent", PAYMENT),
    ("stripe", "charge", "ch_1Abcdefghij"),
    ("shopify", "order", "5550001"),
    ("shopify", "order_graphql", "gid://shopify/Order/5550001"),
])
async def test_provider_explanation_matches_bound_object_and_completed_run(
    service, tenant_id, monkeypatch, provider, object_type, ref,
):
    from journeys.campaign.attribution_reader import AttributionReader
    from journeys.measurement.repositories import attribution_run_repo as runs, conversion_repo as conversions
    from value.economic.commerce_conversion_producer import purchase_conversion_row

    monkeypatch.setattr(runs, "_local_runs", {})
    monkeypatch.setattr(runs, "_local_credits", [])
    monkeypatch.setattr(conversions, "_local_store", {})
    await connect_verified_account(tenant_id, family=provider,
                                   account_key="acct_1" if provider == "stripe" else "acme.myshopify.com")
    if provider == "stripe":
        await _agent_names(service, tenant_id, ref)
        await service.ingest_record(tenant_id, provider, "event", {
            "id": "evt_fixture", "created": int(T0.timestamp()) + 4, "livemode": True,
            "data": {"object": {"object": object_type, "id": ref}},
        })
    else:
        await _agent_names(service, tenant_id, "gid://shopify/Order/5550001")
        timestamp_key = "updatedAt" if object_type == "order_graphql" else "updated_at"
        await service.ingest_record(tenant_id, provider, object_type, {"id": ref, timestamp_key: _iso(4)})

    # The commerce join key is deliberately different from the provider order.
    # A non-Stripe payment can share a local identifier with a Stripe object.
    common = {"currency": "USD", "amount": "40.00", "occurredAt": _iso(4),
              "reconciliationState": "matched", "commerceOrderRef": "store-ref"}
    row = purchase_conversion_row(tenant_id, "buyer", "store-ref", [
        {**common, "kind": "order", "provider": "shopify", "providerOrderId": ref if provider == "shopify" else "42",
         "revisionId": "rev", "sourceRevisionAt": _iso(4)},
        {**common, "kind": "payment", "provider": "stripe" if provider == "stripe" else "other",
         "sourceRecordId": ref if provider == "stripe" else PAYMENT, "lifecycleState": "completed"},
    ], ["activity"])
    assert row is not None
    conversion_repo = conversions.ConversionRepository()
    await conversion_repo.upsert(row)
    cid = row["conversion_id"]
    run_repo = runs.AttributionRunRepository()
    run = await run_repo.create_run({"tenant_id": tenant_id, "conversion_id": cid,
                                     "model_type": "linear", "model_version": "v1"})
    await run_repo.complete_run_atomically(run["attribution_run_id"], tenant_id, cid, [
        {"campaign_id": "campaign", "touchpoint_id": "touch", "credit_weight": "1.0",
         "attributed_conversion_count": "1", "attributed_gross_revenue": "40.00", "attributed_net_revenue": "40.00"},
    ], {"completed_at": _iso(6)})
    reader = AttributionReader(run_repo=run_repo, conversion_repo=conversion_repo, proof=AttributionProof(service))
    result = await reader.explain_conversion(tenant_id, "campaign", cid, model="linear")
    assert result["state"] == "available"
    assert result["run"]["attribution_run_id"] == run["attribution_run_id"]
    assert result["conversion"]["money"]["net"] == result["campaign_share"]["net"] == "40.00"
    proof = result["proof"]
    assert proof["state"] == "proven", proof["gaps"]
    assert proof["references"][0]["provider_family"] == provider
    assert proof["references"][0]["object_type"] == ("order" if provider == "shopify" else object_type)
    assert ref not in str(proof["references"])
    assert proof["chain"]["proven_links"]


@pytest.mark.asyncio
@pytest.mark.parametrize("provenance", [
    {"payment_provider": "other"}, "invalid-json", None,
    {"order_provider": "shopify", "payment_provider": "other"},
])
async def test_ledger_never_joins_a_foreign_payment_or_merchant_reference(service, tenant_id, provenance):
    await connect_verified_account(tenant_id, family="stripe", account_key="acct_1")
    await _agent_names(service, tenant_id, PAYMENT)
    await _payment_recorded(service, tenant_id)
    conversion = _conversion(conversion_source="commerce_order_payment_ledger", provenance=provenance,
                             order_id="5550001", external_conversion_id="gid://shopify/Product/5550001")
    proof = await AttributionProof(service).for_conversion(tenant_id, conversion)
    assert proof["state"] == "not_proven"
    assert proof["references"] == [] and proof["gaps"][0]["code"] == "unknown_reference_type"

@pytest.mark.parametrize("prefix", ["re", "dp", "in", "sub", "cus", "po"])
def test_related_stripe_objects_cannot_prove_a_payment(prefix):
    from journeys.campaign.attribution_proof import conversion_reference

    reference = conversion_reference(_conversion(payment_id=f"{prefix}_1Abcdefghij"))
    assert reference == ("unknown_reference_type", None, None, None)
