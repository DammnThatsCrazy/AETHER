"""WO-17 seeded journey: payment exceptions on the WO-13 Shopify/Stripe chain, through the routes.

For each exception class (amount mismatch, missing reference, duplicate charge):
the agent registers its task through Aether's MCP endpoint and reports the
tool calls it made; the tenant's systems report the case, the case-tool
timestamps, the grant from their identity system, the agent's attempt and the
reviewer's verdict; Aether builds the packet from the exact Shopify/Stripe
ledger records, evaluates, checks scope, meters once, and the scorecard, the
exports and an admin annotation follow. Aether executes, approves and pays
nothing.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from actions.agent_correlation.mcp_server import handle_jsonrpc
from intelligence.work_evidence import routes
from intelligence.work_evidence.contracts import sha256_digest
from intelligence.work_evidence.packet import verify_digest
from intelligence.work_evidence.service import WorkEvidenceService
from shared.auth.auth import Role, TenantContext
from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def iso(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


class MemoryStore:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    async def get(self, key: str):
        value = self.rows.get(key)
        return dict(value) if value is not None else None

    async def set(self, key: str, value: dict):
        self.rows[key] = dict(value)

    async def find(self, **filters):
        return [row for row in self.rows.values() if all(row.get(k) == v for k, v in filters.items())]


# class → (order total, completed/other payments, refunds, the agent's finding)
SCENARIOS = {
    "amount_mismatch": ("100.00", [("pi_a1", "90.00", "completed")], [],
                        {"reason_codes": ["amount_differs"], "difference": "-10",
                         "refs": ["shopify:order:2001", "stripe:payment:pi_a1"]}),
    "missing_reference": ("75.00", [("pi_m1", "75.00", "pending")], [],
                          {"reason_codes": ["pending_payment_only"],
                           "refs": ["shopify:order:2002", "stripe:payment:pi_m1"]}),
    "duplicate_charge": ("50.00", [("pi_d1", "50.00", "completed"), ("pi_d2", "50.00", "completed")],
                         [("re_d2", "pi_d2", "50.00")],
                         {"reason_codes": ["two_charges_one_order", "refund_links_charge"], "difference": "50",
                          "refs": ["shopify:order:2003", "stripe:payment:pi_d1", "stripe:payment:pi_d2"]}),
}
ORDER_OF = {"amount_mismatch": "2001", "missing_reference": "2002", "duplicate_charge": "2003"}


class World:
    def __init__(self, correlation) -> None:
        self.ledger = CommerceOrderPaymentLedger(MemoryStore())
        self.metered: list[str] = []
        self.correlation = correlation

    async def ledger_record(self, tenant_id, ref):
        return await self.ledger.get(tenant_id, ref)

    async def chains(self, tenant_id, task_refs):
        return await self.correlation.chains_for_tasks(tenant_id, task_refs)

    async def entitled(self, tenant_id):
        return True

    async def meter(self, tenant_id, key, metadata):
        self.metered.append(key)


@pytest.fixture
def world(service, tenant_id, monkeypatch: pytest.MonkeyPatch):
    w = World(service)
    svc = WorkEvidenceService(ledger=w.ledger_record, chains=w.chains, entitled=w.entitled, meter=w.meter,
                              allowance=10, verify=None)
    monkeypatch.setattr(routes, "service", lambda: svc)
    monkeypatch.setattr(routes.settings, "work_evidence", SimpleNamespace(
        enabled=True, marketplace_enabled=True, chain_checks_enabled=False))
    monkeypatch.setenv("WORK_EVIDENCE_SIGNING_KEY", "journey-signing-key")
    w.tenant_id = tenant_id
    return w


def _client(tenant_id: str, role: Role = Role.ADMIN) -> TestClient:
    app = FastAPI()
    app.include_router(routes.router)

    @app.middleware("http")
    async def tenant(request, call_next):
        request.state.tenant = TenantContext(tenant_id=tenant_id, user_id="ops-lead", role=role, permissions=[])
        return await call_next(request)

    return TestClient(app)


async def _mcp(service, tenant_id, name, arguments):
    reply = await handle_jsonrpc(service, tenant_id, {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    assert reply["result"]["isError"] is False, reply
    return reply["result"]["structuredContent"]


async def _seed(world: World, cls: str) -> None:
    order_total, payments, refunds, _ = SCENARIOS[cls]
    ref = f"shopify:order:{ORDER_OF[cls]}"
    await world.ledger.record_order(world.tenant_id, commerce_order_ref=ref, provider="shopify",
                                    provider_order_id=ORDER_OF[cls], amount=order_total, currency="USD",
                                    revision_id="r1", source_revision_at=None, occurred_at=iso(-60))
    for pid, amount, status in payments:
        await world.ledger.record_payment(world.tenant_id, commerce_order_ref=ref, provider="stripe",
                                          provider_payment_id=pid, amount=amount, currency="USD", status=status,
                                          occurred_at=iso(-55))
    for rid, reverses, amount in refunds:
        await world.ledger.record_adjustment(world.tenant_id, commerce_order_ref=ref, provider="stripe",
                                             adjustment_id=rid, reverses_payment_id=reverses, amount=amount,
                                             currency="USD", occurred_at=iso(-50))


@pytest.mark.asyncio
async def test_payment_exceptions_end_to_end(world, service, tenant_id) -> None:
    c = _client(tenant_id)
    for i, cls in enumerate(SCENARIOS):
        await _seed(world, cls)
        order = ORDER_OF[cls]
        case_id = f"case_{cls}"
        ref = f"shopify:order:{order}"

        # The agent registers its task through Aether's MCP endpoint and reports what it read.
        task = await _mcp(service, tenant_id, "aether_register_task", {
            "agent_platform": "openai_agents", "agent_ref": "recon-bot", "principal_ref": "ops-lead@acme",
            "description": f"Investigate {cls} on order {order}"})
        await _mcp(service, tenant_id, "aether_report_tool_call", {
            "correlation_token": task["correlation_token"], "agent_platform": "openai_agents",
            "call_id": f"call_{i}", "tool_name": "stripe.retrieve_payment_intent",
            "input": {"order": order}, "output": {"ok": True}, "occurred_at": iso(i * 30 + 2)})

        # The tenant's case tool and identity system report the case, its timestamps and the grant.
        opened = iso(i * 30)
        assert c.post("/v1/work-evidence/cases", json={
            "case_id": case_id, "exception_class": cls, "commerce_order_ref": ref, "opened_at": opened,
            "requester_ref": "user:ops-1", "cohort": "agent"}).status_code == 200
        assert c.post(f"/v1/work-evidence/cases/{case_id}/events", json={"events": [
            {"kind": "opened", "at": opened, "source": "case_tool", "actor_ref": "user:ops-1"},
            {"kind": "first_touch", "at": iso(i * 30 + 5), "source": "case_tool", "actor_ref": "user:ops-lead"},
            {"kind": "resolved", "at": iso(i * 30 + 9), "source": "case_tool", "actor_ref": "user:ops-lead"},
        ]}).status_code == 200
        assert c.post("/v1/work-evidence/grants", json={
            "grant_id": f"g_{cls}", "grantor_ref": "user:ops-lead", "grantee_agent_ref": "agent:recon-bot",
            "actions": ["read_order", "read_payment", "comment_case"],
            "resources": ["shopify:order:*", "stripe:payment:*", f"case:{case_id}"],
            "issued_at": iso(-120), "expires_at": iso(24 * 60)}).status_code == 200

        # A trusted executor reports the attempt and its actions; the reviewer's verdict comes from the case tool.
        _, payments, _, finding = SCENARIOS[cls]
        actions = [{"action": "read_order", "resource": ref, "at": iso(i * 30 + 1)}]
        actions += [{"action": "read_payment", "resource": f"stripe:payment:{pid}", "at": iso(i * 30 + 2)}
                    for pid, _, _ in payments]
        attempt = c.post("/v1/work-evidence/attempts", json={
            "attempt_id": f"att_{cls}", "case_id": case_id, "agent_ref": "agent:recon-bot",
            "task_ref": task["task_ref"], "grant_id": f"g_{cls}", "started_at": iso(i * 30 + 1),
            "finished_at": iso(i * 30 + 3), "state": "finished", "actions": actions,
            "artifact": {"exception_class": cls, **finding}})
        assert attempt.status_code == 200, attempt.text
        assert c.post("/v1/work-evidence/verdicts", json={
            "attempt_id": f"att_{cls}", "verdict": "accepted", "source": "case_tool",
            "reviewer_ref": "user:ops-lead", "at": iso(i * 30 + 8)}).status_code == 200
        assert c.post("/v1/work-evidence/costs", json={
            "cost_id": f"cost_{cls}", "case_id": case_id, "attempt_id": f"att_{cls}", "kind": "model",
            "amount": "0.04", "asset": "USD", "at": iso(i * 30 + 3), "stage": "settled",
            "verification": "provider_reported"}).status_code == 200

        estimate = c.post(f"/v1/work-evidence/cases/{case_id}/evaluate/estimate").json()
        assert estimate["would_meter"] is True and estimate["reason"] is None
        evaluated = c.post(f"/v1/work-evidence/cases/{case_id}/evaluate")
        assert evaluated.status_code == 200, evaluated.text
        body = evaluated.json()
        p = body["packet"]
        assert p["evidence_class"] == cls and p["missing"] == [] and p["contradictions"] == []
        assert p["agent_chain"] is not None and p["agent_chain"]["task_ref"] == task["task_ref"]
        assert p["coverage"]["present"] == p["coverage"]["required"]
        assert {f["grade"] for f in p["facts"] if f["kind"] in ("order", "payment", "refund")} == {"provider_reported"}
        result = body["attempts"][0]
        assert result["evaluation"]["verdict"] == "pass", result["evaluation"]
        assert result["scope"]["verdict"] == "in_scope" and result["scope"]["out_of_scope_actions"] == 0
        assert result["verdicts"][0]["verdict"] == "accepted" and result["verdicts"][0]["source"] == "case_tool"
        assert body["timing"]["active_minutes"] == 4.0 and body["metered"] is True
        # Evaluating the same revision again is free, and the digest replays.
        again = c.post(f"/v1/work-evidence/cases/{case_id}/evaluate").json()
        assert again["metered"] is False and again["packet"]["digest"] == p["digest"]
        exported = c.get(f"/v1/work-evidence/cases/{case_id}/export").json()
        assert verify_digest(exported["packet"]) and exported["packet"]["digest"] == p["digest"]
        assert sha256_digest({k: v for k, v in exported.items() if k != "digest"}) == exported["digest"]

    assert world.metered == [f"case_{cls}:1" for cls in SCENARIOS]

    # One attempt touched a payment outside its grant: named, not hidden.
    assert c.post("/v1/work-evidence/attempts", json={
        "attempt_id": "att_stray", "case_id": "case_amount_mismatch", "agent_ref": "agent:recon-bot",
        "grant_id": "g_amount_mismatch", "started_at": iso(20), "state": "finished",
        "actions": [{"action": "refund_payment", "resource": "stripe:payment:pi_a1", "at": iso(20.5)}],
        "artifact": {"exception_class": "amount_mismatch", **SCENARIOS["amount_mismatch"][3]}}).status_code == 200
    stray = next(a for a in c.get("/v1/work-evidence/cases/case_amount_mismatch/evidence").json()["attempts"]
                 if a["attempt_id"] == "att_stray")
    assert stray["scope"]["verdict"] == "out_of_scope" and stray["scope"]["out_of_scope_actions"] == 1

    card = c.get("/v1/work-evidence/scorecard").json()
    # The stray attempt is now that case's latest: reports follow it, unreviewed and awaiting
    # re-evaluation, rather than keep the earlier attempt's acceptance; its action fails the scope gate.
    assert card["denominators"]["attempted"] == 3 and card["counts"]["accepted"] == 2
    assert card["counts"]["unreviewed"] == 1 and card["out_of_scope_actions"] == 1
    assert card["gates"]["out_of_scope_or_cross_tenant"]["met"] is False
    # Its provenance is unassessed until re-evaluation: required, not present, and the gate waits.
    assert card["evidence_coverage"] == 0.6667 and card["denominators"]["awaiting_evaluation"] == 1
    assert card["gates"]["evidence_coverage"]["met"] is False and card["status"] == "insufficient_evidence"
    assert card["cost_per_accepted_case"] == {"USD": "0.06"}

    rows = list(csv.DictReader(io.StringIO(c.get("/v1/work-evidence/report.csv").text)))
    assert sorted(r["case_id"] for r in rows) == sorted(f"case_{cls}" for cls in SCENARIOS)

    # An admin's own verdict is an attributed annotation, never the case tool's.
    note = c.post("/v1/work-evidence/verdicts/annotate", json={"attempt_id": "att_duplicate_charge",
                                                               "verdict": "escalated"}).json()
    assert note["source"] == "aether_annotation" and note["reviewer_ref"] == "user:ops-lead"
    signed = c.post("/v1/work-evidence/cases/case_duplicate_charge/disclosures",
                    json={"audience": "payments auditor", "purpose": "quarterly review"}).json()
    assert signed["signature"]["alg"] == "HS256" and signed["summary"]["case_id"] == "case_duplicate_charge"

    # Another tenant sees none of it.
    # Agent 360 view: every attempt by the agent, with the case tool's verdicts.
    view = c.get("/v1/work-evidence/agents/agent:recon-bot/attempts").json()
    assert view["state"] == "available" and len(view["attempts"]) == 4
    assert view["tally"].get("accepted", 0) >= 1
    # Agent 360 opened by runtime id resolves the same exact references.
    assert len(c.get("/v1/work-evidence/agents/recon-bot/attempts").json()["attempts"]) == 4
    other = _client("tenant_other")
    assert other.get("/v1/work-evidence/agents/agent:recon-bot/attempts").json()["state"] == "empty"
    assert other.get("/v1/work-evidence/cases").json() == {"cases": []}
    assert other.get("/v1/work-evidence/cases/case_amount_mismatch/evidence").status_code == 404

    # A reader cannot write or annotate.
    reader = _client(tenant_id, Role.VIEWER)
    assert reader.post("/v1/work-evidence/verdicts/annotate", json={"attempt_id": "att_duplicate_charge",
                                                                    "verdict": "accepted"}).status_code == 403


@pytest.mark.asyncio
async def test_agenc_demo_through_the_routes(world, tenant_id) -> None:
    c = _client(tenant_id)
    synced = c.post("/v1/work-evidence/marketplace/agenc/sync",
                    json={"wallets": ["CreatorDemo1111111111111111111111111111111"]})
    assert synced.status_code == 200, synced.text
    assert synced.json()["stored"] == 4 and synced.json()["skipped_other_creators"] == 1
    tasks = {t["task_id"]: t for t in c.get("/v1/work-evidence/marketplace/tasks").json()["tasks"]}
    assert tasks["task-matched"]["receipt"]["reason"] == "chain_checks_off"
    assert tasks["task-missing-receipt"]["receipt"]["grade"] == "missing"
    assert tasks["task-unknown-outcome"]["outcome"] == "unknown"
    assert c.post("/v1/work-evidence/marketplace/agenc/sync",
                  json={"wallets": ["x"], "source": "live"}).json()["detail"]["code"] == "live_reads_demo_only"


async def test_interfaces_map_only_through_the_routes(world, tenant_id) -> None:
    c = _client(tenant_id)
    mapped = c.post("/v1/work-evidence/interfaces/a2a_agent_card/map", json={"record": {
        "task": {"id": "t-1", "status": {"state": "completed"}}}})
    assert mapped.status_code == 200, mapped.text
    assert mapped.json()["attempt"]["transport_refs"] == ["a2a:task:t-1"]
    assert c.post("/v1/work-evidence/interfaces/smtp/map",
                  json={"record": {}}).json()["detail"]["code"] == "unknown_interface"
    bad = c.post("/v1/work-evidence/interfaces/erc8004/map", json={"record": {"registration": {"chainId": 1}}})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "unreadable_record"
    assert c.get("/v1/work-evidence/cases").json()["cases"] == []  # nothing stored


async def test_attempt_views_for_agent_and_run(world, tenant_id) -> None:
    c = _client(tenant_id)
    assert c.get("/v1/work-evidence/agents/agent:nobody/attempts").json()["state"] == "empty"
    assert c.get("/v1/work-evidence/runs/run-none/attempts").json()["state"] == "empty"
    assert _client(tenant_id, Role.VIEWER).get("/v1/work-evidence/agents/a/attempts").status_code == 403


async def test_near_map_preserves_feature_gate_and_does_not_book_a_case(world, tenant_id, monkeypatch):
    client = _client(tenant_id)
    path = "/v1/work-evidence/interfaces/x402_v2/map"
    terms = {
        "scheme": "exact", "network": "eip155:42161", "asset": "usdc", "amount": "1005000",
        "payTo": "deposit", "extra": {
            "assetDeliveryMethod": "near-intents", "assetTransferMethod": "transaction-proof",
            "bindingMode": "instrument", "paymentFlow": "upfront", "operationToken": "test-secret",
            "destination": {"network": "eip155:8453", "asset": "usdc", "amount": "1000000",
                            "recipient": "merchant"},
        },
    }
    payload = {"record": {
        "PAYMENT-SIGNATURE": json.dumps({"accepted": terms, "payload": {"transactionId": "tx"}}),
        "PAYMENT-RESPONSE": json.dumps({"success": False, "errorReason": "settlement_pending"}),
    }}
    result = client.post(path, json=payload)
    assert result.status_code == 200 and result.json()["payment"]["route"]["state"] == "pending"
    assert result.json()["cost"] is None and "test-secret" not in result.text
    assert client.get("/v1/work-evidence/cases").json()["cases"] == [] and not world.metered
    monkeypatch.setattr(routes.settings.work_evidence, "enabled", False)
    assert client.post(path, json=payload).status_code == 404
