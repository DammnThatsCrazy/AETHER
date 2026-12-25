"""The API: who gets in, what is stored, and that every read works on real records and on a sample."""
from __future__ import annotations

import asyncio
import csv
import io
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from config.settings import settings
from intelligence.work_evidence.economics import routes, service as service_module, synthetic
from intelligence.work_evidence.economics.service import AgentEconomicsService
from intelligence.work_evidence.economics.store import erase_economic_refs
from shared.auth.auth import Role, TenantContext

from repositories import repos

from .conftest import raw
from .test_transport import ROW, dune

P = "/v1/work-evidence/economics"
SAMPLE = {"sample": "baseline"}
READS = [
    ("/overview", {}), ("/orders", {}), ("/money", {}), ("/accounts", {}), ("/signals", {}), ("/export", {}),
    ("/next-evidence", {"scope": synthetic.GROUP}),
    ("/compare", {"scope": synthetic.GROUP, "then": "2026-04-02T00:00:00Z"}),
    *((f"/lenses/{lens}", {"scope": synthetic.GROUP}) for lens in ("operator", "seller", "buyer", "platform")),
    ("/counts", {}), ("/methods", {"scope": synthetic.GROUP}), ("/minimum-data", {}),
]


class World:
    def __init__(self) -> None:
        self.metered: list[tuple[str, str]] = []
        self.entitled = True

    def client(self, tenant: str = "a", permissions=("analytics", "write", "admin"), user="u1") -> TestClient:
        app = FastAPI()

        @app.middleware("http")
        async def who(request, call_next):
            request.state.tenant = TenantContext(tenant_id=tenant, user_id=user, role=Role.VIEWER,
                                                 permissions=list(permissions))
            return await call_next(request)

        app.include_router(routes.router)
        return TestClient(app)


@pytest.fixture
def world(monkeypatch) -> World:
    w = World()

    async def entitled(tenant):
        return w.entitled

    async def meter(tenant, snapshot):
        w.metered.append((tenant, snapshot))

    economics = AgentEconomicsService(entitled=entitled, meter=meter)
    monkeypatch.setattr(routes, "service", lambda: economics)
    monkeypatch.setattr(settings, "work_evidence", replace(
        settings.work_evidence, enabled=True, economics_enabled=True, economics_tenants=("a", "b")))
    return w


def load(client: TestClient, rows=None) -> dict:
    answer = client.post(f"{P}/records", json={"records": raw() if rows is None else rows})
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.mark.parametrize("change", [{"economics_tenants": ()}, {"economics_tenants": ("b",)},
                                    {"economics_enabled": False}, {"enabled": False}])
def test_a_tenant_that_is_not_allowed_sees_nothing_at_all(world, monkeypatch, change):
    monkeypatch.setattr(settings, "work_evidence", replace(settings.work_evidence, **change))
    client = world.client()
    for path, params in [*READS, ("/reference", {}), ("/diagnostics", {}), ("/casebook", {}), ("/pilot", {})]:
        answer = client.get(P + path, params={**params, **SAMPLE})
        assert (answer.status_code, answer.json()) == (404, {"detail": "Not Found"})
    assert client.post(f"{P}/records", json={"records": raw()}).status_code == 404


def test_reading_and_writing_need_their_own_permission(world):
    assert world.client(permissions=["write"]).get(f"{P}/overview", params=SAMPLE).status_code == 403
    reader = world.client(permissions=["analytics"])
    assert reader.get(f"{P}/overview", params=SAMPLE).status_code == 200
    for path, body in (("/records", {"records": raw()}), ("/snapshots", {}),
                       ("/records/withdraw", {"kind": "line", "record_id": "x", "reason": "y"})):
        assert reader.post(P + path, json=body).status_code == 403
    writer = world.client(permissions=["analytics", "write"])
    signed = {"scope": synthetic.GROUP, "audience": "a", "purpose": "b", **SAMPLE}
    assert writer.post(f"{P}/export/signed", json=signed).status_code == 403


@pytest.mark.parametrize(("path", "params"), READS)
def test_every_read_gives_the_same_shape_for_a_sample_and_for_stored_records(world, path, params):
    client = world.client()
    load(client)
    stored, sample = (client.get(P + path, params={**params, **extra}) for extra in ({}, SAMPLE))
    assert stored.status_code == sample.status_code == 200, (stored.text, sample.text)
    assert stored.json().keys() == sample.json().keys()
    assert stored.json()["basis"] == sample.json()["basis"] == "synthetic"
    assert stored.json()["window"]["start"] == sample.json()["window"]["start"].replace("Z", "") or (
        stored.json()["window"] == sample.json()["window"])


@pytest.mark.parametrize("case", synthetic.CASES)
def test_every_sample_can_be_read_by_every_tool(world, case):
    client = world.client()
    for path, params in READS:
        answer = client.get(P + path, params={**params, "sample": case})
        assert answer.status_code == 200, (path, answer.text)


def test_a_sample_reads_no_tenant_record_and_writes_none(world):
    client = world.client()
    client.get(f"{P}/overview", params=SAMPLE)
    assert client.get(f"{P}/records").json() == {"total": 0, "records": []}
    empty = client.get(f"{P}/overview").json()["projection"]
    assert empty["views"] == {}


def test_one_unreadable_record_stores_nothing(world):
    client = world.client()
    bad = {**raw()[0], "surprise": "secret-value"}
    answer = client.post(f"{P}/records", json={"records": [raw()[1], bad]})
    assert answer.status_code == 422
    assert answer.json()["detail"]["errors"][0]["index"] == 1
    assert "secret-value" not in answer.text
    assert client.get(f"{P}/records").json()["total"] == 0


def test_a_conflict_is_reported_and_the_rest_is_kept(world):
    client = world.client()
    first, second = raw()[0], raw()[1]
    load(client, [first])
    answer = load(client, [{**first, "authorized_by": "user:other"}, second])
    assert answer["outcomes"] == {"record_conflict": 1, "stored": 1}


def test_another_tenant_sees_none_of_it(world):
    load(world.client("a"))
    other = world.client("b")
    assert other.get(f"{P}/records").json()["total"] == 0
    assert other.get(f"{P}/overview").json()["projection"]["views"] == {}
    assert other.get(f"{P}/explain", params={"operation": "client-0"}).status_code == 404
    kept = world.client("a").post(f"{P}/snapshots", json={}).json()
    assert other.get(f"{P}/snapshots/{kept['snapshot_id']}").status_code == 404


def test_an_operation_can_be_explained_end_to_end(world):
    client = world.client()
    load(client)
    operation = next(r["operation"] for r in raw() if r["kind"] == "line" and r["line_kind"] == "sale")
    out = client.get(f"{P}/explain", params={"operation": operation}).json()["result"]
    assert out["steps"] and out["counts_as"] and out["who_acted"]
    missing = client.get(f"{P}/explain", params={"operation": "nope"})
    assert (missing.status_code, missing.json()["detail"]["code"]) == (404, "operation_not_found")


def test_a_kept_result_is_metered_once_checked_and_emptied_by_a_withdrawal(world):
    client = world.client()
    load(client)
    kept = client.post(f"{P}/snapshots", json={"scope": synthetic.GROUP}).json()
    assert client.post(f"{P}/snapshots", json={"scope": synthetic.GROUP}).json()["snapshot_id"] == kept["snapshot_id"]
    assert len(set(world.metered)) == 1
    url = f"{P}/snapshots/{kept['snapshot_id']}"
    assert client.get(url).json()["check"]["state"] == "matches"

    line = next(r for r in raw() if r["kind"] == "line")
    gone = client.post(f"{P}/records/withdraw", json={
        "kind": "line", "record_id": line["record_id"], "reason": "sent by mistake"}).json()
    assert (gone["state"], gone["snapshots_emptied"]) == ("withdrawn", 1)
    after = client.get(url).json()
    assert (after["state"], after["result"], after["check"]["state"]) == ("withdrawn", None, "cannot_rebuild")
    assert load(client, [line])["outcomes"] == {"withdrawn": 1}


def test_keeping_a_result_needs_the_entitlement_and_real_records(world):
    client = world.client()
    assert client.post(f"{P}/snapshots", json=SAMPLE).status_code == 422
    world.entitled = False
    assert client.post(f"{P}/snapshots", json={}).status_code == 403
    assert world.metered == []


def test_ending_the_right_to_reconcile_ends_every_reading(world):
    client = world.client()
    load(client)
    right = {"kind": "rights", "record_id": "use", "source_system": "t", "source_ref": "r", "granted_by": "user:1",
             "purpose": "reconciliation", "valid_from": synthetic.START}
    load(client, [right])
    assert client.get(f"{P}/overview").status_code == 200
    client.post(f"{P}/records", json={"records": [{**right, "withdrawn_at": "2026-02-01T00:00:00Z"}],
                                      "correction_reason": "ended"})
    for path, params in READS:
        answer = client.get(P + path, params=params)
        assert (answer.status_code, answer.json()["detail"]["code"]) == (403, "rights_ended")


def test_an_earlier_day_or_a_kept_result_does_not_get_around_an_ended_right(world):
    client = world.client()
    load(client)
    right = {"kind": "rights", "record_id": "use", "source_system": "t", "source_ref": "r", "granted_by": "user:1",
             "purpose": "reconciliation", "valid_from": synthetic.START}
    load(client, [right])
    kept = client.post(f"{P}/snapshots", json={}).json()["snapshot_id"]
    before = datetime.now(timezone.utc).isoformat()
    client.post(f"{P}/records", json={"records": [{**right, "withdrawn_at": "2026-02-01T00:00:00Z"}],
                                      "correction_reason": "ended"})
    for path, params in [*((p, {**q, "known_at": before}) for p, q in READS), ("/export.csv", {"known_at": before}),
                         (f"/snapshots/{kept}", {})]:
        answer = client.get(P + path, params=params)
        assert (path, answer.status_code) == (path, 403) and answer.json()["detail"]["code"] == "rights_ended"


def test_the_csv_matches_the_overview(world):
    client = world.client()
    shown = client.get(f"{P}/overview", params=SAMPLE).json()["projection"]["views"][synthetic.GROUP]["periods"]
    rows = list(csv.DictReader(io.StringIO(client.get(f"{P}/export.csv", params=SAMPLE).text)))
    mine = [r for r in rows if r["scope"] == synthetic.GROUP]
    assert [(r["independent"], r["spend"], r["independent_margin"], r["coverage"]) for r in mine] == [
        (p["independent"], p["spend"], p["independent_margin"], p["coverage"]) for p in shown]


def test_a_signed_export_names_no_person_and_records_who_allowed_it(world, monkeypatch):
    client = world.client()
    load(client)
    body = {"scope": synthetic.GROUP, "audience": "auditor", "purpose": "year end"}
    assert client.post(f"{P}/export/signed", json=body).status_code == 503
    monkeypatch.setenv("WORK_EVIDENCE_SIGNING_KEY", "k" * 32)
    signed = client.post(f"{P}/export/signed", json=body).json()
    assert signed["signature"]["value"] and "actor" not in str(signed["summary"])
    actor = {**body, "scope": "actor/atlas"}
    assert client.post(f"{P}/export/signed", json=actor).status_code == 422
    assert world.client(user=None).post(f"{P}/export/signed", json=body).status_code == 403


def test_the_panels_match_exact_ids_only(world):
    client = world.client()
    load(client)
    mandate = next(r for r in raw() if r["kind"] == "mandate")
    jobs = client.get(f"{P}/agents/{mandate['actor_ref']}").json()["result"]["jobs"]
    assert {j["scope"] for j in jobs} == {
        f"mandate/{r['record_id']}" for r in raw() if r["kind"] == "mandate" and r["actor_ref"] == mandate["actor_ref"]}
    assert client.get(f"{P}/agents/{mandate['actor_ref']}x").json()["result"]["jobs"] == []
    task = next(r["task_ref"] for r in raw() if r["kind"] == "line" and r.get("task_ref"))
    lines = client.get(f"{P}/tasks/{task}").json()["result"]["lines"]
    assert {x["operation"] for x in lines} == {
        r["operation"] for r in raw() if r["kind"] == "line" and r.get("task_ref") == task}
    assert client.get(f"{P}/cases/none").status_code == 404


def test_a_paid_order_past_its_date_is_raised_once_its_source_has_reported_since(world):
    client = world.client()
    rows = raw()
    order = next(r for r in rows if r["kind"] == "engagement" and r["record_id"].startswith("order-client"))
    order.update(delivered_at=None, accepted_at=None, acceptance="unknown", due_at="2026-01-10T00:00:00Z")
    load(client, rows)
    found = client.get(f"{P}/signals").json()["signals"]
    assert ("paid_not_delivered", order["record_id"]) in {(s["kind"], s["order"]) for s in found}
    assert "coverage_loss" not in {s["kind"] for s in found}


def test_diagnostics_hold_counts_and_no_names_or_amounts(world):
    client = world.client()
    load(client)
    out = client.get(f"{P}/diagnostics").json()
    assert out["records"]["line"] == sum(r["kind"] == "line" for r in raw())
    text = str(out)
    for row in raw():
        for name in (row.get("actor_ref"), row.get("payer"), row.get("organization"), row.get("account_ref")):
            assert not name or f"'{name}'" not in text


def test_a_stress_test_and_the_worked_cases_answer(world):
    client = world.client()
    body = {"scope": synthetic.GROUP, "shocks": [{"kind": "lose_payer", "payer": "largest"}], **SAMPLE}
    out = client.post(f"{P}/stress", json=body).json()["result"]
    assert out["label"] == "A scenario, not a forecast."
    assert client.post(f"{P}/stress", json={**body, "shocks": [{"kind": "nope"}]}).status_code == 422
    assert client.get(f"{P}/casebook").status_code == 200
    assert client.get(f"{P}/casebook/shared-wallet").status_code == 200
    assert client.get(f"{P}/casebook/shared-wallet", params={"have": "nope"}).status_code == 422
    assert client.get(f"{P}/casebook/cross-chain", params={"status": "SUCCESS"}).status_code == 200
    assert client.get(f"{P}/casebook/cross-chain", params={"status": "nope"}).status_code == 422


def test_no_gate_is_met_without_evidence(world):
    client = world.client()
    out = client.get(f"{P}/pilot").json()
    assert out["gates"]["state"] == "blocked" and len(out["questions"]) == 8
    assert client.post(f"{P}/pilot/gates", json={"evidence": {}}).json()["state"] == "blocked"


def test_an_operator_may_ask_only_for_the_diagnostics():
    from governance.kyber.relay.reads import _READ_PERMISSION

    asked = [t for t in _READ_PERMISSION if t.startswith(P)]
    assert asked == [f"{P}/diagnostics"]
    assert f"{P}/diagnostics" in {r.path for r in routes.router.routes}


def test_the_capability_flag_follows_the_allowlist(monkeypatch):
    from tenancy.capabilities.routes import _feature_flags

    on = replace(settings.work_evidence, enabled=True, economics_enabled=True, economics_tenants=("a",))
    monkeypatch.setattr(settings, "work_evidence", on)
    assert _feature_flags(settings, "a")["agent_economics_enabled"] is True
    assert _feature_flags(settings, "b")["agent_economics_enabled"] is False
    assert _feature_flags(settings)["agent_economics_enabled"] is False


# ------------------------------------------------------------------ bringing records in

def test_intake_shows_first_stores_second_and_changes_nothing_the_third_time(world):
    from intelligence.work_evidence.store import GrantRepository

    client, repo = world.client(), GrantRepository()
    grant = {"grant_id": "g1", "grantee_agent_ref": "atlas", "issued_at": "2026-01-01T00:00:00Z", "source_ref": "iam:1"}
    asyncio.run(repo.put("a", "g1", grant))

    def bring(**fields):
        return client.post(f"{P}/intake", json={"organization": "north", **fields}).json()

    assert bring()["by_kind"] == {"mandate": 1} and client.get(f"{P}/records").json()["total"] == 0
    assert bring(dry_run=False)["outcomes"] == {"stored": 1}
    assert bring(dry_run=False)["outcomes"] == {"unchanged": 1}
    asyncio.run(repo.put("a", "g1", {**grant, "revoked_at": "2026-02-01T00:00:00Z"}))
    assert asyncio.run(service_module.refresh_all(routes.service())) == 1
    [held] = client.get(f"{P}/records").json()["records"]
    assert (held["revision"], held["record"]["revoked_at"]) == (2, "2026-02-01T00:00:00Z")
    assert world.client("b").get(f"{P}/records").json()["total"] == 0


def test_the_daily_refresh_does_not_undo_the_retention_a_tenant_set(world):
    from intelligence.work_evidence.economics.store import purge_expired
    from intelligence.work_evidence.store import AttemptRepository, CostRepository, GrantRepository

    client = world.client()
    grant = {"grant_id": "g1", "grantee_agent_ref": "atlas", "issued_at": "2026-01-01T00:00:00Z", "source_ref": "iam:1"}
    asyncio.run(GrantRepository().put("a", "g1", grant))
    asyncio.run(AttemptRepository().put("a", "t1", {"attempt_id": "t1", "grant_id": "g1"}))
    asyncio.run(CostRepository().put("a", "c1", {"cost_id": "c1", "attempt_id": "t1", "kind": "tool", "amount": "1.25",
                                                 "asset": "USD", "at": "2026-01-02T00:00:00Z"}))
    client.post(f"{P}/intake", json={"organization": "north", "dry_run": False})

    def held():
        return {r["record_id"] for r in client.get(f"{P}/records").json()["records"]}

    assert held() == {"g1", "cost:c1"}
    later = datetime.now(timezone.utc) + timedelta(days=40)
    load(client, [{"kind": "rights", "record_id": "use", "source_system": "t", "source_ref": "r", "granted_by": "user:1",
                   "purpose": "reconciliation", "valid_from": synthetic.START, "retention_days": 30}])
    assert asyncio.run(purge_expired(later)) == 2
    service = AgentEconomicsService(clock=lambda: later)
    asyncio.run(service.bring_in("a", "north", dry_run=False))
    assert held() == {"g1", "use"}  # the permission is still in force, so it is a fact of today


def test_nobody_is_refreshed_who_never_asked(world):
    load(world.client())
    assert asyncio.run(service_module.refresh_all(routes.service())) == 0


def test_a_file_is_checked_before_anything_is_stored(world):
    client = world.client()
    text = ("record_id,source_system,source_ref,actor_ref,actor_kind,organization,valid_from\n"
            "m1,sheet,1,atlas,agent,north,2026-01-01T00:00:00Z\n")
    assert client.post(f"{P}/records/csv", json={"kind": "mandate", "text": text}).json()["outcomes"] == {}
    done = client.post(f"{P}/records/csv", json={"kind": "mandate", "text": text, "dry_run": False}).json()
    assert done["outcomes"] == {"stored": 1}
    bad = client.post(f"{P}/records/csv", json={"kind": "mandate", "text": text + "m2,sheet\n", "dry_run": False})
    assert (bad.json()["errors"][0]["row"], bad.json()["outcomes"]) == (3, {})
    assert client.post(f"{P}/records/csv", json={"kind": "nope", "text": text}).status_code == 422


def test_new_writes_need_the_write_permission(world):
    reader = world.client(permissions=["analytics"])
    assert reader.post(f"{P}/intake", json={"organization": "north"}).status_code == 403
    assert reader.post(f"{P}/records/csv", json={"kind": "line", "text": "x"}).status_code == 403


# ------------------------------------------------------------------ comparing two indexes

def test_a_dune_run_can_be_sent_or_named_and_another_tenants_run_is_not_found(world):
    client, sent = world.client(), dune(ROW)
    direct = client.post(f"{P}/sources/compare", json={"dune": sent.model_dump(), "packets": []})
    assert direct.status_code == 200, direct.text
    for i, tenant in enumerate(("a", "b")):
        asyncio.run(repos.DuneBronzeRepository().insert(f"r{i}", {
            **sent.model_dump(exclude={"rows"}), "source_tag": f"run-{tenant}", "tenant_scope": tenant, "row_index": 1,
            "row_data": ROW}))
    named = client.post(f"{P}/sources/compare", json={"source_tag": "run-a", "packets": []})
    assert (named.json()["landed_rows"], named.json()["rows_not_landed"]) == (1, 1)
    assert named.json()["disagreements"] == direct.json()["disagreements"]
    assert client.post(f"{P}/sources/compare", json={"source_tag": "run-b", "packets": []}).status_code == 404
    assert client.post(f"{P}/sources/compare", json={"packets": []}).status_code == 422


def test_diagnostics_count_lag_sources_and_replays_without_a_name(world):
    client = world.client()
    load(client)
    assert client.post(f"{P}/snapshots", json={}).status_code == 200
    found = client.get(f"{P}/diagnostics").json()
    assert (found["replay"], found["sources"]) == ({"matches": 1}, {"recent": 1})
    assert found["reporting_lag"]["records"] > 0 and "synthetic\"" not in json.dumps(found["sources"])


@pytest.mark.parametrize("change", ["withdraw", "erase"])
def test_a_result_kept_while_its_records_go_is_emptied_and_not_charged(world, monkeypatch, change):
    client = world.client()
    load(client)
    real = service_module.keep_snapshot
    line = next(r for r in raw() if r["kind"] == "line" and r["line_kind"] == "sale")

    async def late(tenant_id, *args):
        if change == "withdraw":
            await routes.service().withdraw(tenant_id, "line", line["record_id"], "asked to")
        else:
            await erase_economic_refs(tenant_id, {line["payer"]})
        return await real(tenant_id, *args)  # stored after the change emptied what it could see

    monkeypatch.setattr(service_module, "keep_snapshot", late)
    refused = client.post(f"{P}/snapshots", json={})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "records_changed")
    [kept] = client.get(f"{P}/snapshots").json()["snapshots"]
    found = client.get(f"{P}/snapshots/{kept['snapshot_id']}").json()
    assert kept["state"] != "current" and found["result"] is None and world.metered == []


def test_intake_reads_every_order_and_receipt(world, monkeypatch):
    from repositories.commerce_repos import ReceiptsRepository
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger
    from value.x402.commerce_store import _RepoCollection

    class Row(BaseModel):
        receipt_id: str

    async def fill():
        repo, ledger = ReceiptsRepository(), CommerceOrderPaymentLedger()
        for i in range(1001):
            await repo.insert(f"r{i:04}", {"tenant_id": "many", "receipt_id": f"r{i:04}"})
            await ledger._store.set(f"many:{i}", {"tenantId": "many", "updatedAt": str(i)})
        rows = await _RepoCollection(repo, "receipt_id", Row).list_every("many")
        return len({r.receipt_id for r in rows}), len(await ledger.list_for_tenant("many", limit=None))

    assert asyncio.run(fill()) == (1001, 1001)


def test_intake_brings_in_an_agents_linked_account_and_never_asks_for_a_customers(world, monkeypatch):
    from intelligence.work_evidence.store import GrantRepository
    from repositories.repos import VenueAccountLinkRepository
    from value.derivatives.account_links import VenueAccountLinkService

    grant = {"grant_id": "g1", "grantee_agent_ref": "atlas", "issued_at": "2026-01-01T00:00:00Z", "source_ref": "iam:1"}
    asyncio.run(GrantRepository().put("a", "g1", grant))
    for who, tenant in (("atlas", "a"), ("customer-7", "a"), ("atlas", "b")):
        key = f"val_{who}_{tenant}"
        asyncio.run(VenueAccountLinkRepository().insert(key, {
            "link_id": key, "tenant_id": tenant, "subject_id": who, "venue": "hyperliquid", "account_ref": f"0x{who}",
            "method": "oauth", "consent_receipt_id": "c", "status": "active", "linked_at": "2026-01-02T00:00:00Z"}))
    asked, whole = [], VenueAccountLinkService.list_links

    async def watched(self, tenant_id, **more):
        asked.append((tenant_id, more["subject_id"]))
        return await whole(self, tenant_id, **more)

    monkeypatch.setattr(VenueAccountLinkService, "list_links", watched)
    client = world.client()
    done = client.post(f"{P}/intake", json={"organization": "north", "dry_run": False}).json()
    assert done["by_kind"] == {"account_link": 1, "mandate": 1} and asked == [("a", "atlas")]
    held = {r["record"]["record_id"] for r in client.get(f"{P}/records").json()["records"]}
    assert held == {"g1", "val_atlas_a"}
