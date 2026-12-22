from __future__ import annotations

import pytest

from actions.origin.ingest import OriginConflict, child_ref, ingest_origin_record
from actions.origin.receipts import mint_receipt
from actions.origin.repository import OriginRecordRepository
from shared.integration_contracts.correlation_token import issue_correlation_token
from shared.integration_contracts.origin import parse_origin_record

from .conftest import make_client

T = "2026-12-19T12:00:00Z"
BASE = "/v1/observability/agent/origins"

SAMPLES = {
    "initiation": {"issuer": "https://idp.example", "producer": "Claude Desktop", "trigger_kind": "human"},
    "run": {"root_task": "ctk_rootrootrootroot", "run_id": "run-1", "agent": "planner"},
    "model_invocation": {"action_id": "a1", "invocation_id": "i1", "served_model": "model-x"},
    "application_entry": {"destination": "shop-app", "protocol": "mcp", "request_id": "req-1", "status": "accepted"},
    "effect": {"resource_namespace": "shopify:orders", "object_id": "o-1", "result": "created"},
}
ROLES = {"initiation": "agent_runtime", "run": "agent_runtime", "model_invocation": "agent_runtime",
         "application_entry": "tool_bridge", "effect": "system_of_record"}


def rec(kind, record_id, **extra):
    body = {"origin_schema_version": "1", "kind": kind, "record_id": record_id, "occurred_at": T, **SAMPLES[kind]}
    body.update(extra)
    return body


async def _ingest(service, keyring, tenant_id, body):
    return await ingest_origin_record(tenant_id, parse_origin_record(body), service=service,
                                      records_repo=OriginRecordRepository(), keyring=keyring)


@pytest.mark.parametrize("kind", list(SAMPLES))
async def test_each_kind_round_trips_and_maps_role(service, keyring, tenant_id, kind):
    out = await _ingest(service, keyring, tenant_id, rec(kind, f"r-{kind}"))
    assert out["duplicate"] is False and out["observation_id"] == f"aor_{kind}_r-{kind}"
    obs = await service.observations.get_observation(tenant_id, out["observation_id"])
    assert obs.source_role == ROLES[kind] and obs.provider_family == "aether_origin"
    stored = await OriginRecordRepository().get(tenant_id, f"r-{kind}")
    assert stored["kind"] == kind and stored["record"]["record_id"] == f"r-{kind}"


async def test_initiation_row_carries_its_account_mapping_ref_for_erasure(service, keyring, tenant_id):
    await _ingest(service, keyring, tenant_id, rec("initiation", "im1", account_mapping_ref="map-1",
                                                   external_subject="sub-1"))
    await _ingest(service, keyring, tenant_id, rec("run", "rm1"))
    assert (await OriginRecordRepository().get(tenant_id, "im1"))["account_mapping_ref"] == "map-1"
    assert (await OriginRecordRepository().get(tenant_id, "rm1"))["account_mapping_ref"] is None


async def test_duplicate_same_body_is_idempotent(service, keyring, tenant_id):
    await _ingest(service, keyring, tenant_id, rec("run", "dup"))
    assert (await _ingest(service, keyring, tenant_id, rec("run", "dup")))["duplicate"] is True


async def test_same_id_different_body_conflicts(service, keyring, tenant_id):
    await _ingest(service, keyring, tenant_id, rec("run", "c1"))
    with pytest.raises(OriginConflict):
        await _ingest(service, keyring, tenant_id, rec("run", "c1", agent="other"))


def test_record_id_conflict_is_409(origin_client):
    assert origin_client.post(f"{BASE}/records", json=rec("run", "x1")).status_code == 201
    assert origin_client.post(f"{BASE}/records", json=rec("run", "x1", agent="b")).status_code == 409


def test_naive_occurred_at_rejected(origin_client):
    assert origin_client.post(f"{BASE}/records", json=rec("run", "n1", occurred_at="2026-12-19T12:00:00")).status_code == 422


def test_unknown_kind_and_extra_fields_rejected(origin_client):
    assert origin_client.post(f"{BASE}/records", json={**rec("run", "u1"), "kind": "magic"}).status_code == 422
    assert origin_client.post(f"{BASE}/records", json=rec("run", "u2", surprise=1)).status_code == 422


async def test_entry_with_valid_receipt_is_signed_request_verified(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1")
    out = await _ingest(service, keyring, tenant_id, rec("application_entry", "e1", receipt=receipt.token))
    assert out["receipt"] == {"valid": True, "reason": None, "replayed": False, "receipt_id": receipt.receipt_id,
                              "caller_matches": False, "principal_bound": False}
    obs = await service.observations.get_observation(tenant_id, out["observation_id"])
    assert obs.signed_request.request_id == f"receipt:{receipt.receipt_id}" and obs.signed_request.signature_verified


async def test_receipt_for_another_request_is_not_valid(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-OTHER")
    out = await _ingest(service, keyring, tenant_id, rec("application_entry", "e2", receipt=receipt.token))
    assert out["receipt"]["valid"] is False and out["receipt"]["reason"] == "request_mismatch"


async def test_replayed_receipt_marked(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1")
    await _ingest(service, keyring, tenant_id, rec("application_entry", "e3", receipt=receipt.token))
    out = await _ingest(service, keyring, tenant_id, rec("application_entry", "e4", receipt=receipt.token,
                                                           status="retried"))
    assert out["receipt"]["replayed"] is False  # same request, a retry, is not a replay
    out = await _ingest(service, keyring, tenant_id, rec("application_entry", "e5", receipt=receipt.token,
                                                           request_id="req-2"))
    assert out["receipt"]["valid"] is False  # the receipt names req-1


async def test_sibling_children_get_distinct_refs(service, keyring, tenant_id):
    root = "ctk_rootrootrootroot"
    c1, c2 = child_ref(keyring, tenant_id, root, "c1"), child_ref(keyring, tenant_id, root, "c2")
    assert c1 != c2 and c1.startswith("och_")
    assert child_ref(keyring, "other-tenant", root, "c1") != c1
    ok = await _ingest(service, keyring, tenant_id, rec("run", "k1", child_task="c1", child_ref=c1))
    bad = await _ingest(service, keyring, tenant_id, rec("run", "k2", child_task="c2", child_ref=c1))
    repo = OriginRecordRepository()
    assert (await repo.get(tenant_id, "k1"))["child_ref_valid"] is True
    assert (await repo.get(tenant_id, "k2"))["child_ref_valid"] is False
    assert ok["record_id"] == "k1" and bad["record_id"] == "k2"


def test_account_mapping_requires_admin(service, keyring, tenant_id, monkeypatch):
    body = {"principal_entity_id": "person-1", "issuer": "https://idp.example", "external_subject": "sub-1"}
    reader = make_client(service, keyring, tenant_id, monkeypatch, perms=("read", "write"))
    assert reader.put(f"{BASE}/account-mappings/m1", json=body).status_code == 403
    admin = make_client(service, keyring, tenant_id, monkeypatch)
    assert admin.put(f"{BASE}/account-mappings/m1", json=body).status_code == 200
    listed = admin.get(f"{BASE}/account-mappings").json()["data"]["mappings"]
    assert [m["mapping_ref"] for m in listed] == ["m1"]


async def test_entry_and_effect_link_by_task_token(service, keyring, tenant_id):
    token = issue_correlation_token(tenant_id=tenant_id, key_id="k1", secret=keyring.secret("k1")).token
    await _ingest(service, keyring, tenant_id, rec("application_entry", "le", task_token=token))
    out = await _ingest(service, keyring, tenant_id, rec("effect", "lf", task_token=token,
                                                           parent_refs=[{"relation": "effect_of", "ref": "le"}]))
    assert any(link["status"] == "linked" for link in out["links"])


async def test_parent_and_request_index_keys_written(service, keyring, tenant_id):
    await _ingest(service, keyring, tenant_id, rec("application_entry", "ie", request_id="req-77"))
    await _ingest(service, keyring, tenant_id, rec("effect", "if", parent_refs=[{"relation": "effect_of", "ref": "ie"}]))
    assert await service.keys.observations_for(tenant_id, "origin_request", "req-77") == ["aor_application_entry_ie"]
    assert await service.keys.observations_for(tenant_id, "origin_parent", "ie") == ["aor_effect_if"]
