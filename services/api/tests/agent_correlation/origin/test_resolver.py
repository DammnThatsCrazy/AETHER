from __future__ import annotations

import json
import uuid

from actions.origin.ingest import child_ref, ingest_origin_record
from actions.origin.receipts import mint_receipt
from actions.origin.repository import OriginAccountMappingRepository, OriginRecordRepository
from actions.origin.resolver import resolve_chain
from shared.integration_contracts.correlation_token import issue_correlation_token
from shared.integration_contracts.origin import parse_origin_record

from .conftest import make_client
from .test_ingest import rec

ISSUER = "https://idp.example"


async def put(service, keyring, tenant_id, body):
    return await ingest_origin_record(tenant_id, parse_origin_record(body), service=service,
                                      records_repo=OriginRecordRepository(), keyring=keyring)


async def chain(tenant_id, ref, admin=True):
    result = await resolve_chain(tenant_id, ref, caller_is_admin=admin)
    return result.to_dict() if result else None


def hop(data, kind, record_id=None):
    return next(h for h in data["hops"] if h["kind"] == kind and (record_id is None or h["record_id"] == record_id))


async def _basic(service, keyring, tenant_id, *, mapping=None, claimed=None, subject=None):
    init = rec("initiation", "i1", account_mapping_ref=mapping, claimed_user=claimed, external_subject=subject)
    await put(service, keyring, tenant_id, {k: v for k, v in init.items() if v is not None})
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[{"relation": "initiated_by", "ref": "i1"}]))


async def test_name_without_mapping_never_binds_user(service, keyring, tenant_id):
    await _basic(service, keyring, tenant_id, claimed="alice@example.com")
    user = hop(await chain(tenant_id, "e1"), "initiation")["fields"]["user"]
    assert user["state"] == "reported" and user["validation_method"] != "permitted_account_mapping"


async def test_mapping_with_matching_issuer_confirms_user(service, keyring, tenant_id):
    await OriginAccountMappingRepository().put(tenant_id, "m1", principal_entity_id="person-1", issuer=ISSUER,
                                               external_subject="s", declared_by="admin")
    await _basic(service, keyring, tenant_id, mapping="m1", subject="s")
    user = hop(await chain(tenant_id, "e1"), "initiation")["fields"]["user"]
    assert user["state"] == "confirmed" and user["value"] == "person-1"
    assert user["validation_method"] == "permitted_account_mapping"


async def test_mapping_with_other_issuer_does_not_bind(service, keyring, tenant_id):
    await OriginAccountMappingRepository().put(tenant_id, "m2", principal_entity_id="person-1",
                                               issuer="https://evil.example", external_subject="s", declared_by="a")
    await _basic(service, keyring, tenant_id, mapping="m2", subject="s")
    assert hop(await chain(tenant_id, "e1"), "initiation")["fields"]["user"]["state"] == "unknown"


async def test_scheduled_trigger_never_binds_user(service, keyring, tenant_id):
    await OriginAccountMappingRepository().put(tenant_id, "m3", principal_entity_id="person-1", issuer=ISSUER,
                                               external_subject="s", declared_by="a")
    await put(service, keyring, tenant_id, rec("initiation", "i9", trigger_kind="schedule", account_mapping_ref="m3",
                                               external_subject="s"))
    await put(service, keyring, tenant_id, rec("application_entry", "e9", parent_refs=[{"relation": "initiated_by", "ref": "i9"}]))
    assert hop(await chain(tenant_id, "e9"), "initiation")["fields"]["user"]["state"] == "unknown"


async def test_claimed_user_withheld_for_non_admin(service, keyring, tenant_id):
    await _basic(service, keyring, tenant_id, claimed="alice@example.com")
    data = await chain(tenant_id, "e1", admin=False)
    assert hop(data, "initiation")["fields"]["user"]["state"] == "withheld"
    assert "alice@example.com" not in json.dumps(data)


async def test_child_model_never_inherits_parent(service, keyring, tenant_id):
    root = "ctk_rootrootrootroot"
    await put(service, keyring, tenant_id, rec("run", "parent", root_task=root))
    await put(service, keyring, tenant_id, rec("model_invocation", "mi-p", served_model="big-model",
                                               parent_refs=[{"relation": "invoked_in", "ref": "parent"}]))
    await put(service, keyring, tenant_id, rec("run", "child", root_task=root, child_task="c1",
                                               parent_refs=[{"relation": "child_of", "ref": "parent"}]))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[{"relation": "entered_from", "ref": "child"}]))
    data = await chain(tenant_id, "e1")
    assert hop(data, "run", "child")["fields"]["model"]["state"] == "unknown"
    assert hop(data, "run", "parent")["fields"]["model"]["value"] == "big-model"


async def test_child_task_confirmed_only_with_valid_scoped_ref(service, keyring, tenant_id):
    root = "ctk_rootrootrootroot"
    await put(service, keyring, tenant_id, rec("run", "c-ok", root_task=root, child_task="c1",
                                               child_ref=child_ref(keyring, tenant_id, root, "c1")))
    await put(service, keyring, tenant_id, rec("run", "c-bad", root_task=root, child_task="c2",
                                               child_ref=child_ref(keyring, tenant_id, root, "c1")))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[
        {"relation": "entered_from", "ref": "c-ok"}, {"relation": "entered_from", "ref": "c-bad"}]))
    data = await chain(tenant_id, "e1")
    assert hop(data, "run", "c-ok")["fields"]["child_task"]["state"] == "confirmed"
    assert hop(data, "run", "c-bad")["fields"]["child_task"]["state"] == "reported"


async def test_one_confirmed_hop_does_not_promote_chain(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1",
                           principal="client-1")
    await put(service, keyring, tenant_id, rec("initiation", "i1"))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", receipt=receipt.token,
                                               authenticated_caller="client-1",
                                               parent_refs=[{"relation": "initiated_by", "ref": "i1"}]))
    data = await chain(tenant_id, "e1")
    assert hop(data, "application_entry")["fields"]["authenticated_caller"]["state"] == "confirmed"
    assert hop(data, "initiation")["fields"]["user"]["state"] == "unknown"
    assert data["summary"]["weakest_state"] == "unknown"


async def test_replayed_receipt_is_conflicting(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1")
    await put(service, keyring, tenant_id, rec("application_entry", "e1", receipt=receipt.token, authenticated_caller="c"))
    # Simulate the receipt having been presented by another request first.
    from actions.origin.receipts import record_receipt_use

    await record_receipt_use(service.keys, tenant_id, receipt.receipt_id, "x", "req-OTHER")
    await put(service, keyring, tenant_id, rec("application_entry", "e2", receipt=receipt.token, authenticated_caller="c"))
    caller = hop(await chain(tenant_id, "e2"), "application_entry")["fields"]["authenticated_caller"]
    assert caller["state"] == "conflicting"


async def test_cross_tenant_parent_ref_is_withheld(service, keyring, tenant_id):
    other = f"tenant_{uuid.uuid4().hex[:12]}"
    await put(service, keyring, other, rec("initiation", "secret-init", producer="OtherTenantProducer"))
    await put(service, keyring, tenant_id, rec("application_entry", "e1",
                                               parent_refs=[{"relation": "initiated_by", "ref": "secret-init"}]))
    data = await chain(tenant_id, "e1")
    assert {"type": "dangling_ref", "detail": "secret-init"} in data["gaps"]
    assert "OtherTenantProducer" not in json.dumps(data)
    assert "initiation" in data["summary"]["hop_kinds_missing"]


async def test_out_of_order_parent_links_on_next_read(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[{"relation": "initiated_by", "ref": "late"}]))
    assert {"type": "dangling_ref", "detail": "late"} in (await chain(tenant_id, "e1"))["gaps"]
    await put(service, keyring, tenant_id, rec("initiation", "late"))
    data = await chain(tenant_id, "e1")
    assert hop(data, "initiation")["record_id"] == "late" and not data["gaps"]


async def test_cycle_reported_as_gap(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("run", "a", parent_refs=[{"relation": "child_of", "ref": "b"}]))
    await put(service, keyring, tenant_id, rec("run", "b", parent_refs=[{"relation": "child_of", "ref": "a"}]))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[{"relation": "entered_from", "ref": "a"}]))
    assert any(g["type"] == "cycle" for g in (await chain(tenant_id, "e1"))["gaps"])


async def test_ip_and_timing_alone_give_candidate_at_most(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("application_entry", "e1"))
    await put(service, keyring, tenant_id, rec("effect", "f1", independent_source=True,
                                               parent_refs=[{"relation": "effect_of", "ref": "e1"}]))
    effect = (await chain(tenant_id, "e1"))["effects"][0]
    assert effect["fields"]["result"]["state"] in {"candidate", "reported"}


async def test_linked_independent_effect_is_confirmed(service, keyring, tenant_id):
    token = issue_correlation_token(tenant_id=tenant_id, key_id="k1", secret=keyring.secret("k1")).token
    await put(service, keyring, tenant_id, rec("application_entry", "e1", task_token=token))
    await put(service, keyring, tenant_id, rec("effect", "f1", task_token=token, independent_source=True,
                                               parent_refs=[{"relation": "effect_of", "ref": "e1"}]))
    effect = (await chain(tenant_id, "e1"))["effects"][0]
    assert effect["fields"]["result"]["state"] == "confirmed" and effect["join"]["verdict_status"] == "linked"


async def test_retries_are_separate_hops(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("application_entry", "e1", status="timed_out"))
    await put(service, keyring, tenant_id, rec("application_entry", "e2", status="retried", attempt=2,
                                               parent_refs=[{"relation": "entered_from", "ref": "e1"}]))
    data = await chain(tenant_id, "req-1")
    entries = [h for h in data["hops"] if h["kind"] == "application_entry"]
    assert {h["record_id"] for h in entries} == {"e1", "e2"}


async def test_lookup_by_request_id_and_receipt(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-5")
    await put(service, keyring, tenant_id, rec("application_entry", "e5", request_id="req-5", receipt=receipt.token))
    assert (await chain(tenant_id, "req-5"))["request_ref"] == "req-5"
    assert hop(await chain(tenant_id, receipt.receipt_id), "application_entry")["record_id"] == "e5"
    assert await chain(tenant_id, "nothing-here") is None


def test_explain_route_404_for_other_tenant_ref(service, keyring, tenant_id, monkeypatch):
    other = f"tenant_{uuid.uuid4().hex[:12]}"
    a = make_client(service, keyring, other, monkeypatch)
    assert a.post("/v1/observability/agent/origins/records", json=rec("application_entry", "foreign")).status_code == 201
    assert a.get("/v1/observability/agent/origins/requests/foreign/explain").status_code == 200
    b = make_client(service, keyring, tenant_id, monkeypatch)
    assert b.get("/v1/observability/agent/origins/requests/foreign/explain").status_code == 404
