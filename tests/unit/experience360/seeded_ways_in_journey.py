"""Every way a record reaches Aether, followed from acceptance to where it is read (WO-12).

Run as a script. It boots ``main.app`` and sends each record twice, then has the
relay deliver its stored events once more: an SDK event,
an origin record, a record from another system, a provider's order and an
imported agent session. For each it lists what was accepted, stored, handed on,
made from it, and answered by the public read. ``test_seeded_ways_in_journey.py``
asserts both rounds; ``docs/architecture/ORIGIN-ATTRIBUTION.md`` has the table.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import ROOT, TENANT, _apply_staging_flags  # noqa: E402

PERSON, AGENT, RUN, DECISION, REQUEST = "wi-person", "wi-agent", "wi-run", "wi-decision", "wi-request"
SHOP, ORDER = "wi-shop.myshopify.com", "9001"
ORIGINS = "/v1/observability/agent/origins"
CORRELATION = "/v1/observability/agent/correlation"


def _session_file(start: datetime) -> bytes:
    spec = importlib.util.spec_from_file_location("wi_recorder", ROOT / "scripts/agent_sessions/recorder.py")
    recorder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(recorder)
    os.environ.pop("AETHER_SESSION_RECORDING", None)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        for step, (event, fields) in enumerate([
            ("SessionStart", {"source": "startup"}),
            ("PreToolUse", {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "ls"}}),
            ("PostToolUse", {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "ls"}}),
            ("SessionEnd", {"reason": "other"}),
        ]):
            recorder.record_hook({"hook_event_name": event, "session_id": "wi-session", **fields},
                                 home=home, now=start + timedelta(seconds=step))
        return json.dumps(recorder.export_record(recorder.reference("wi-session"), home=home)).encode()


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from connectors.provider_runtime.bridge import EventBridge
    from ingestion.silver.writer import _local_tables
    from repositories.repos import _IN_MEMORY_STORES, AdminRepository
    from shared.integration_contracts.events import make_aether_event
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

    now = datetime.now(timezone.utc)
    at = (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")

    def rows(store: str, holds: str) -> list[dict]:
        return [row for row in _IN_MEMORY_STORES.get(store, {}).values() if holds in json.dumps(row, default=str)]

    def facts(table: str, holds: str) -> list[dict]:
        return [row for row in _local_tables.get(table, {}).values() if holds in json.dumps(row, default=str)]

    def settle(seconds: float = 20.0) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if all(row.get("status") == "published" for row in _IN_MEMORY_STORES.get("event_outbox", {}).values()):
                break
            time.sleep(0.2)
        time.sleep(1.0)

    rounds = []
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, **sent) -> dict:
            response = client.request(method, path, **sent)
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                             "body": response.text[:600]}))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        call("POST", "/v1/consent/records", json={
            "anonymous_id": "wi-anon", "user_id": PERSON, "purposes": ["analytics", "agent", "commerce"],
            "granted": True, "source": "seeded_ways_in", "mode": "opt_in", "idempotency_key": "wi-consent"})
        call("PUT", f"{CORRELATION}/account-bindings/shopify", json={"source_account_key": SHOP})

        # An agent's event names the registered deployment it came from.
        deployment = call("POST", "/v1/agent/deployments", json={
            "agent_id": AGENT, "agent_source_namespace": "custom", "display_name": "Shopping agent",
            "external_platform": "custom_marketplace", "capability_scopes": ["search"]})["data"]["id"]
        event = {"id": "wi-event", "type": "agent_action_selected", "timestamp": at, "userId": PERSON,
                 "anonymousId": "wi-anon", "sessionId": "wi-visit",
                 "properties": {"runId": RUN, "workflowRunId": RUN, "agentId": AGENT, "decisionId": DECISION,
                                "actionId": "wi-action", "candidateId": "a", "candidateKind": "tool"},
                 "context": {"agentDeployment": {"deploymentId": deployment},
                             "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}
        origin = {"origin_schema_version": "1", "kind": "application_entry", "record_id": "wi-entry", "occurred_at": at,
                  "destination": "shop", "protocol": "https", "request_id": REQUEST, "status": "accepted"}
        seen_elsewhere = {"record": {"id": int(ORDER), "updated_at": at, "app_id": 55}}
        order = make_aether_event(
            provider_identity="shopify.admin.orders_read", event_type="commerce.order.created", event_family="commerce",
            tenant_id=TENANT, source_record_id="raw-wi-order",
            data={"order_id": ORDER, "total": {"amount": "20.00", "currency": "USD"}, "currency": "USD"},
            context={"commerce_order_ref": f"shopify:{SHOP}:{ORDER}", "acquisition_mode": "webhook"},
        ).model_copy(update={"event_id": "wi-order-event"})
        session = _session_file(now - timedelta(hours=1))
        body = {"content": session, "headers": {"Content-Type": "application/json"}}

        for round_number in range(3):
            if round_number == 2:  # the relay hands every stored event on once more, as it may after a crash
                for row in _IN_MEMORY_STORES["event_outbox"].values():
                    row.update(status="pending", available_at=at)
            batch = call("POST", "/v1/batch", json={"sentAt": now.isoformat().replace("+00:00", "Z"), "batch": [event]})
            posted = call("POST", f"{ORIGINS}/records", json=origin)["data"]
            observed = call("POST", f"{CORRELATION}/observations/shopify/order", json=seen_elsewhere)["observations"]
            taken = client.portal.call(lambda: EventBridge().ingest_events(TENANT, [order]))
            digest = call("POST", "/v1/agent-sessions/inspect", **body)["digest"]
            imported = call("POST", f"/v1/agent-sessions?confirmed_digest={digest}", **body)["result"]
            settle()
            decision = call("GET", f"/v1/choice360/decisions/{DECISION}?agent={AGENT}&run={RUN}")
            ledger = client.portal.call(lambda: CommerceOrderPaymentLedger().get(TENANT, f"shopify:{SHOP}:{ORDER}"))
            chain = call("GET", f"{ORIGINS}/requests/{REQUEST}/explain")["data"]
            rounds.append({
                "sdk_event": {
                    "receipt": {"accepted": batch["accepted"], "duplicates": batch.get("duplicates")},
                    "bronze": len(rows("bronze_sdk_events", "wi-event")),
                    "outbox": [row["status"] for row in rows("event_outbox", "wi-event")],
                    "made": len(facts("silver_agent_execution_facts", DECISION)),
                    "read": DECISION in json.dumps(decision),
                },
                "origin_record": {
                    "receipt": posted, "bronze": len(rows("bronze_sdk_events", "wi-entry")),
                    "outbox": [row["status"] for row in rows("event_outbox", "wi-entry")],
                    "stored": len(rows("agent_origin_records", "wi-entry")),
                    "made": len(rows("agent_correlation_observations", "wi-entry")),
                    "read": [hop["kind"] for hop in chain["hops"]],
                },
                "other_system": {
                    "receipt": observed, "bronze": len(rows("bronze_sdk_events", f"shopify:order:{SHOP}")),
                    "outbox": [row["status"] for row in rows("event_outbox", f"shopify:order:{SHOP}")],
                    "stored": len(rows("agent_correlation_observations", f"shopify:order:{SHOP}")),
                },
                "provider_order": {
                    "receipt": taken, "bronze": len(rows("bronze_sdk_events", "wi-order-event")),
                    "outbox": [row["status"] for row in rows("event_outbox", "wi-order-event")],
                    "made": [str(row.get("revenue_usd") or row.get("amount"))
                             for row in facts("silver_revenue_facts", f"shopify:{SHOP}:{ORDER}")],
                    "read": len((ledger.get("orderRevisions") or [ledger["order"]])),
                },
                "agent_session": {
                    "receipt": imported, "bronze": len(rows("bronze_sdk_events", "wi-session")),
                    "read": len(call("GET", "/v1/agent-sessions")["sessions"]),
                },
            })
    return {"rounds": rounds}


if __name__ == "__main__":
    _apply_staging_flags()
    os.environ["AGENT_SESSION_IMPORT_ENABLED"] = "true"  # both are off in staging
    os.environ["CHOICE360_ENABLED"] = "true"
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
