"""Regression tests for the final whole-branch review of origin attribution.

Each test reproduces one finding: producer-controlled input must never reach
``confirmed`` (receipt caller, mapping ref, relay label), a replay on another
request must be ``conflicting``, disagreement at a hop must be
``conflicting``, a half-finished ingest must resume, reads must be bounded,
and a wrong account mapping must be removable.
"""

from __future__ import annotations

from datetime import datetime, timezone

from actions.origin import coverage as coverage_mod
from actions.origin import resolver as resolver_mod
from actions.origin.coverage import origin_coverage
from actions.origin.receipts import mint_receipt
from actions.origin.repository import OriginAccountMappingRepository
from shared.agents.name_registry import resolve_agent_name

from .conftest import make_client
from .test_ingest import BASE, rec
from .test_resolver import ISSUER, chain, hop, put

START = datetime(2026, 12, 18, tzinfo=timezone.utc)
END = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _entry(record_id, receipt, **extra):
    return rec("application_entry", record_id, receipt=receipt.token, **extra)


# C1: the receipt binds the server-authenticated principal, not any caller string.
async def test_receipt_confirms_only_the_principal_it_was_minted_for(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1",
                           principal="key-real")
    await put(service, keyring, tenant_id, _entry("e1", receipt, authenticated_caller="key-real"))
    await put(service, keyring, tenant_id, _entry("e2", receipt, authenticated_caller="ANY-STRING",
                                                  status="retried"))
    data = await chain(tenant_id, "req-1")
    real = hop(data, "application_entry", "e1")["fields"]["authenticated_caller"]
    forged = hop(data, "application_entry", "e2")["fields"]["authenticated_caller"]
    assert forged["state"] != "confirmed" and forged["value"] != "ANY-STRING"
    assert forged["state"] == "conflicting"
    assert real["state"] == "conflicting"  # the hop disagrees, so neither value is confirmed


async def test_matching_caller_with_receipt_is_confirmed(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1",
                           principal="key-real")
    await put(service, keyring, tenant_id, _entry("e1", receipt, authenticated_caller="key-real"))
    caller = hop(await chain(tenant_id, "req-1"), "application_entry")["fields"]["authenticated_caller"]
    assert caller == {**caller, "state": "confirmed", "value": "key-real", "validation_method": "origin_receipt"}


async def test_receipt_without_a_principal_never_confirms_a_caller(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1")
    await put(service, keyring, tenant_id, _entry("e1", receipt, authenticated_caller="key-real"))
    caller = hop(await chain(tenant_id, "req-1"), "application_entry")["fields"]["authenticated_caller"]
    assert caller["state"] == "reported"


# I1: a valid receipt presented on another request is a replay.
async def test_receipt_on_another_request_is_a_replay_and_conflicting(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1",
                           principal="key-real")
    await put(service, keyring, tenant_id, _entry("e1", receipt, authenticated_caller="key-real"))
    out = await put(service, keyring, tenant_id, _entry("e2", receipt, authenticated_caller="key-real",
                                                        request_id="req-2"))
    assert out["receipt"]["replayed"] is True and out["receipt"]["reason"] == "request_mismatch"
    caller = hop(await chain(tenant_id, "req-2"), "application_entry")["fields"]["authenticated_caller"]
    assert caller["state"] == "conflicting"
    cov = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert cov["receipts_replayed"] >= 1


# I2: a mapping binds a person only when issuer and external subject both match.
async def _mapped_initiation(service, keyring, tenant_id, **init):
    await OriginAccountMappingRepository().put(tenant_id, "alice", principal_entity_id="person-alice",
                                               issuer=ISSUER, external_subject="sub-alice", declared_by="admin")
    await put(service, keyring, tenant_id, rec("initiation", "i1", account_mapping_ref="alice", **init))
    await put(service, keyring, tenant_id, rec("application_entry", "e1",
                                               parent_refs=[{"relation": "initiated_by", "ref": "i1"}]))


async def test_mapping_ref_alone_never_binds_a_person(service, keyring, tenant_id):
    await _mapped_initiation(service, keyring, tenant_id)
    user = hop(await chain(tenant_id, "e1"), "initiation")["fields"]["user"]
    assert user["state"] != "confirmed" and user["value"] != "person-alice"


async def test_mapping_with_wrong_subject_never_binds_a_person(service, keyring, tenant_id):
    await _mapped_initiation(service, keyring, tenant_id, external_subject="sub-mallory")
    user = hop(await chain(tenant_id, "e1"), "initiation")["fields"]["user"]
    assert user["state"] != "confirmed" and user["value"] != "person-alice"


async def test_mapping_with_matching_issuer_and_subject_binds(service, keyring, tenant_id):
    await _mapped_initiation(service, keyring, tenant_id, external_subject="sub-alice")
    user = hop(await chain(tenant_id, "e1"), "initiation")["fields"]["user"]
    assert user["state"] == "confirmed" and user["value"] == "person-alice"


# I3: a mapped person is withheld from a non-admin caller.
async def test_mapped_user_is_withheld_from_non_admins(service, keyring, tenant_id):
    await _mapped_initiation(service, keyring, tenant_id, external_subject="sub-alice")
    data = await chain(tenant_id, "e1", admin=False)
    assert hop(data, "initiation")["fields"]["user"]["state"] == "withheld"
    assert "person-alice" not in str(data)


# I4: two records at the same hop that disagree make the field conflicting.
async def test_disagreeing_initiations_make_the_user_conflicting(service, keyring, tenant_id):
    repo = OriginAccountMappingRepository()
    await repo.put(tenant_id, "alice", principal_entity_id="person-alice", issuer=ISSUER,
                   external_subject="sub-alice", declared_by="admin")
    await repo.put(tenant_id, "bob", principal_entity_id="person-bob", issuer=ISSUER,
                   external_subject="sub-bob", declared_by="admin")
    await put(service, keyring, tenant_id, rec("initiation", "i1", account_mapping_ref="alice",
                                               external_subject="sub-alice"))
    await put(service, keyring, tenant_id, rec("initiation", "i2", account_mapping_ref="bob",
                                               external_subject="sub-bob"))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[
        {"relation": "initiated_by", "ref": "i1"}, {"relation": "initiated_by", "ref": "i2"}]))
    data = await chain(tenant_id, "e1")
    for rid in ("i1", "i2"):
        user = hop(data, "initiation", rid)["fields"]["user"]
        assert user["state"] == "conflicting"
        assert set(user["conflicting_values"]) == {"person-alice", "person-bob"}
    assert data["summary"]["weakest_state"] == "conflicting"


# Codex P2: a retry found on the way down brings its own ancestors with it.
async def test_retry_entry_found_downward_resolves_its_other_parents(service, keyring, tenant_id):
    repo = OriginAccountMappingRepository()
    await repo.put(tenant_id, "alice", principal_entity_id="person-alice", issuer=ISSUER,
                   external_subject="sub-alice", declared_by="admin")
    await repo.put(tenant_id, "bob", principal_entity_id="person-bob", issuer=ISSUER,
                   external_subject="sub-bob", declared_by="admin")
    await put(service, keyring, tenant_id, rec("initiation", "i1", account_mapping_ref="alice",
                                               external_subject="sub-alice"))
    await put(service, keyring, tenant_id, rec("initiation", "i2", account_mapping_ref="bob",
                                               external_subject="sub-bob"))
    await put(service, keyring, tenant_id, rec("run", "r2", parent_refs=[{"relation": "initiated_by", "ref": "i2"}]))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", parent_refs=[
        {"relation": "initiated_by", "ref": "i1"}]))
    await put(service, keyring, tenant_id, rec("application_entry", "e2", status="retried", parent_refs=[
        {"relation": "child_of", "ref": "e1"}, {"relation": "entered_from", "ref": "r2"}]))
    from_first = await chain(tenant_id, "e1")
    from_retry = await chain(tenant_id, "e2")
    ids = lambda data: sorted(h["record_id"] for h in data["hops"])  # noqa: E731
    assert ids(from_first) == ids(from_retry) == ["e1", "e2", "i1", "i2", "r2"]
    for rid in ("i1", "i2"):
        assert hop(from_first, "initiation", rid)["fields"]["user"]["state"] == "conflicting"


# I5: a failure after the row is stored resumes on redelivery.
async def test_ingest_failure_after_store_resumes_on_redelivery(service, keyring, tenant_id, monkeypatch):
    original = service.keys.index
    calls = {"n": 0}

    async def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("index down")
        return await original(*args, **kwargs)

    monkeypatch.setattr(service.keys, "index", flaky)
    body = rec("application_entry", "e1")
    try:
        await put(service, keyring, tenant_id, body)
    except RuntimeError:
        pass
    await put(service, keyring, tenant_id, body)
    assert await chain(tenant_id, "req-1") is not None


# I6: a relay in the label never yields a product; tied disagreeing names conflict.
def test_relay_named_with_a_product_never_reports_the_product():
    for label in ("OpenRouter Claude", "claude via litellm"):
        out = resolve_agent_name(client_name=label)
        assert out.relay is True, label
        assert out.product.state == "unknown", label


def test_tied_names_that_disagree_are_conflicting():
    out = resolve_agent_name(client_name="Anthropic ChatGPT bridge")
    assert out.provider.state == "conflicting"
    assert set(out.provider.conflicting_values) == {"anthropic", "openai"}


# I7: reads are budgeted and truncation is reported, never silent.
async def test_resolver_read_budget_reports_a_gap(service, keyring, tenant_id, monkeypatch):
    for i in range(6):
        parent = [{"relation": "child_of", "ref": f"r{i - 1}"}] if i else []
        await put(service, keyring, tenant_id, rec("run", f"r{i}", parent_refs=parent))
    await put(service, keyring, tenant_id, rec("application_entry", "e1",
                                               parent_refs=[{"relation": "entered_from", "ref": "r5"}]))
    monkeypatch.setattr(resolver_mod, "MAX_READS_PER_CHAIN", 4)
    data = await chain(tenant_id, "e1")
    assert any(g["type"] == "read_budget" for g in data["gaps"])


async def test_coverage_read_budget_marks_sampled(service, keyring, tenant_id, monkeypatch):
    for i in range(3):
        await put(service, keyring, tenant_id, rec("application_entry", f"e{i}", request_id=f"req-{i}"))
    monkeypatch.setattr(coverage_mod, "MAX_READS_PER_CALL", 2)
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["sampled"] is True


# I8: an admin can revoke a wrong account mapping.
def test_admin_can_delete_an_account_mapping(service, keyring, tenant_id, monkeypatch):
    client = make_client(service, keyring, tenant_id, monkeypatch)
    body = {"principal_entity_id": "person-1", "issuer": ISSUER, "external_subject": "s"}
    assert client.put(f"{BASE}/account-mappings/m1", json=body).status_code == 200
    assert client.delete(f"{BASE}/account-mappings/m1").status_code == 200
    assert client.get(f"{BASE}/account-mappings").json()["data"]["mappings"] == []
    assert client.delete(f"{BASE}/account-mappings/m1").status_code == 404


def test_deleting_a_mapping_requires_admin(service, keyring, tenant_id, monkeypatch):
    client = make_client(service, keyring, tenant_id, monkeypatch, perms=("read", "write"))
    assert client.delete(f"{BASE}/account-mappings/m1").status_code == 403


# Codex P2: a request ID the contract accepts, slash included, stays explainable.
def test_explain_route_accepts_a_request_id_with_a_slash(service, keyring, tenant_id, monkeypatch):
    client = make_client(service, keyring, tenant_id, monkeypatch)
    entry = rec("application_entry", "es1", request_id="req/1")
    assert client.post(f"{BASE}/records", json=entry).status_code == 201
    response = client.get(f"{BASE}/requests/req%2F1/explain")
    assert response.status_code == 200
    assert response.json()["data"]["request_ref"] == "req/1"
    assert client.get(f"{BASE}/requests/es1/explain").status_code == 200


def test_middleware_caps_the_slash_tolerant_explain_route():
    from middleware.middleware import _ACCESS_KIT_CAPABILITIES

    key = ("GET", "/v1/observability/agent/origins/requests/{request_ref:path}/explain")
    assert _ACCESS_KIT_CAPABILITIES[key] == "origins.explain.read"


# Codex P2: a chain cut off by a traversal limit is not an attribution gap.
async def test_coverage_reports_truncated_chains_as_unresolved_not_missing(service, keyring, tenant_id, monkeypatch):
    await put(service, keyring, tenant_id, rec("initiation", "i0"))
    for i in range(6):
        parent = [{"relation": "child_of", "ref": f"r{i - 1}"}] if i else [{"relation": "initiated_by", "ref": "i0"}]
        await put(service, keyring, tenant_id, rec("run", f"r{i}", parent_refs=parent))
    await put(service, keyring, tenant_id, rec("application_entry", "e1",
                                               parent_refs=[{"relation": "entered_from", "ref": "r5"}]))
    monkeypatch.setattr(resolver_mod, "MAX_HOPS", 3)
    assert any(g["type"] == "hop_limit" for g in (await chain(tenant_id, "e1"))["gaps"])
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["chains_truncated"] == 1
    assert out["no_initiation"] == 0 and out["user_unknown"] == 0
    assert "missing" not in out["by_hop"].get("initiation", {})
    assert out["by_hop"]["initiation"]["unresolved"] == 1
