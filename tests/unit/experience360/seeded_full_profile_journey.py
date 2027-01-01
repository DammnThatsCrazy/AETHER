"""One development stack with every agent switch on, and what each feature answers about the same work (WO-38).

Run as a script. It sends the records of ``seeded_ways_in_journey.py`` and an agent's purchase, and then asks each
feature's own read. ``test_seeded_full_profile_journey.py`` holds the register: what each answer must contain.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seeded_agentic_journey import ROOT, TENANT, _apply_staging_flags  # noqa: E402

PERSON, AGENT, RUN, DECISION = "fp-person", "fp-agent", "fp-run", "fp-decision"
READS = {
    "Agent work": "/v1/agent/agents/work?by=payment&ref=fp-pi",
    "Made from an event": "/v1/agent/agents/work/events/fp-paid/made-from",
    "Agent behavior": f"/v1/agent/agents/{AGENT}/behavior",
    "Agents of a person": f"/v1/agent/agents/principals/{PERSON}/agents",
    "Agent connections": f"/v1/agent/agents/{AGENT}/lineage",
    "Deployments": "/v1/agent/deployments",
    "One decision": f"/v1/choice360/decisions/{DECISION}?agent={AGENT}&run={RUN}",
    "Selection": "/v1/choice360/patterns/selection",
    "Standing instructions": "/v1/choice360/patterns/instructions",
    "Corrections": "/v1/choice360/patterns/corrections",
    "Dependencies": "/v1/choice360/patterns/dependencies",
    "Commitments": "/v1/choice360/patterns/commitments",
    "Who agents work for": "/v1/choice360/patterns/assignments",
    "Passed-over options": "/v1/choice360/ghosts",
    "Agent weather": "/v1/choice360/weather",
    "Leaderboard": "/v1/choice360/leaderboard",
    "Rewind": f"/v1/choice360/rewind?agent={AGENT}&decision={DECISION}",
    "Echoes": f"/v1/choice360/echoes?agent={AGENT}&decision={DECISION}",
    "Parallel worlds": "/v1/choice360/worlds/choices",
    "Case files": "/v1/choice360/case-files",
    "People settings": "/v1/choice360/people",
    "Agent sessions": "/v1/agent-sessions",
    "Origin of a request": "/v1/observability/agent/origins/requests/fp-request/explain",
    "Origin coverage": "/v1/observability/agent/origins/coverage",
    "Correlation accounts": "/v1/observability/agent/correlation/account-bindings",
    "Correlation timeline": "/v1/observability/agent/correlation/timeline?agent_entity_id=fp-agent",
    "One execution": f"/v1/executions/fp-buy/explain?run={RUN}",
    "Observed models": "/v1/observed-models/openai?id=m-1",
    "Spread in a community": "/v1/social360/propagation/runs",
    "Work evidence": "/v1/work-evidence/scorecard",
    "Work outcomes": "/v1/work-evidence/outcomes",
    "Work economics": "/v1/work-evidence/economics/overview",
    "Attribution runs": "/v1/attribution/runs",
}


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from billing.billing.revops import TenantEntitlementRepository
    from governance.demo_seed.agent_city import COMPANIES
    from governance.demo_seed.agent_city_seeder import AgentCitySeeder, email_for
    from repositories.repos import _IN_MEMORY_STORES, AdminRepository, AgentExecutionRepository
    from seeded_ways_in_journey import _session_file

    now = datetime.now(timezone.utc)

    def at(minute: int) -> str:
        return (now - timedelta(minutes=60 - minute)).isoformat().replace("+00:00", "Z")

    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, **sent) -> dict:
            response = client.request(method, path, **sent)
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                             "body": response.text[:600]}))
            return response.json()

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "omega"}))
        call("POST", "/v1/consent/records", json={
            "anonymous_id": "fp-anon", "user_id": PERSON, "purposes": ["analytics", "agent", "commerce", "financial_activity"],
            "granted": True, "source": "seeded_full_profile", "mode": "opt_in", "idempotency_key": "fp-consent"})
        deployment = call("POST", "/v1/agent/deployments", json={
            "agent_id": AGENT, "agent_source_namespace": "custom", "display_name": "Buyer",
            "external_platform": "custom_marketplace", "capability_scopes": ["search"]})["data"]["id"]

        for ref, kind in ((PERSON, "human"), (AGENT, "agent")):
            call("POST", "/v1/entities", json={"entity_id": ref, "entity_type": kind, "display_name": ref})
        call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding", json={"canonical_agent_entity_id": AGENT})
        call("POST", "/v1/delegations", json={
            "delegation_id": "fp-grant", "grantor_entity_id": PERSON, "grantee_entity_id": AGENT, "starts_at": at(-600),
            "scope": {"actions": ["*"], "resources": ["*"], "max_amount": "200", "limit_currency": "USD"}})

        def event(name: str, kind: str, minute: int, **said) -> dict:
            return {"id": f"fp-{name}", "type": kind, "timestamp": at(minute), "userId": PERSON, "anonymousId": "fp-anon",
                    "sessionId": "fp-visit",
                    "properties": {"runId": RUN, "agentId": AGENT, "taskId": "fp-task", "delegationId": "fp-grant", **said},
                    "context": {"agentDeployment": {"deploymentId": deployment}, "beneficiaryActorId": PERSON,
                                "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}

        choice = {"decisionId": DECISION, "candidateKind": "provider"}
        order = {"actionId": "fp-buy", "decisionId": DECISION, "objectType": "order", "objectId": "fp-order",
                 "amount": "20.00", "currency": "USD"}
        batch = call("POST", "/v1/batch", json={"sentAt": at(60), "batch": [
            event("start", "agent_task_started", 1, instructionRef="weekly", triggerType="schedule", triggerId="tick"),
            event("source", "agent_source_consulted", 2, sourceRef="price-list", sourceVersion="1", reliedOn=True),
            event("a", "agent_candidate_considered", 3, candidateId="shop-a", **choice),
            event("b", "agent_candidate_considered", 4, candidateId="shop-b", **choice),
            event("pick", "agent_action_selected", 5, candidateId="shop-b", modelId="m-1", providerId="openai", **choice),
            event("quote", "agent_quote_received", 6, commitmentId="job-1", offerId="south", offerVersion="1"),
            event("paid", "agent_transaction_settled", 7, **order),
            event("end", "agent_task_completed", 8, decisionId=DECISION),
            event("ok", "agent_outcome_recorded", 9, outcome="accepted", decisionId=DECISION, objectType="order",
                  objectId="fp-order", paymentIntentId="fp-pi")]})
        call("POST", "/v1/observability/agent/origins/records", json={
            "origin_schema_version": "1", "kind": "application_entry", "record_id": "fp-entry", "occurred_at": at(1),
            "destination": "shop", "protocol": "https", "request_id": "fp-request", "status": "accepted"})
        call("PUT", "/v1/observability/agent/correlation/account-bindings/shopify", json={"source_account_key": "fp.myshopify.com"})
        body = {"content": _session_file(now - timedelta(hours=1)), "headers": {"Content-Type": "application/json"}}
        digest = call("POST", "/v1/agent-sessions/inspect", **body)["digest"]
        call("POST", f"/v1/agent-sessions?confirmed_digest={digest}", **body)

        import time
        for _ in range(100):
            if all(row.get("status") == "published" for row in _IN_MEMORY_STORES.get("event_outbox", {}).values()):
                break
            time.sleep(0.2)
        time.sleep(1)
        client.portal.call(lambda: TenantEntitlementRepository().insert("fp-derivatives", {
            "tenant_id": TENANT, "feature_key": "derivatives.enabled", "enabled": True}))
        client.portal.call(lambda: AgentExecutionRepository().record(
            "fp-buy", AGENT, TENANT, None, None, "completed", started_at=at(6), ended_at=at(7), workflow_run_id=RUN))
        client.portal.call(lambda: AgentCitySeeder(environment="local").seed("a-long-made-up-password"))
        call("POST", "/v1/choice360/case-files", json={"agent": AGENT, "decision": DECISION, "run": RUN})
        call("POST", "/v1/social360/propagation/runs", json={"window_start": at(0), "window_end": at(60), "save": True})
        call("POST", "/v1/work-evidence/cases", json={
            "case_id": "fp-case", "exception_class": "duplicate_charge", "commerce_order_ref": "shopify:fp:1", "opened_at": at(1)})
        answers = {}
        for feature, path in READS.items():
            response = client.get(path)
            answers[feature] = {"status": response.status_code, "body": response.text}
        # A second visitor of the app that is already running, with cookies of its own. Entering
        # this client would start the app again inside itself, on another event loop, and the
        # first one could then wait for ever when it stops.
        visitor = TestClient(main.app, base_url="https://testserver")
        visitor.portal = client.portal
        signed_in = visitor.post("/v1/auth/login", json={"email": email_for(COMPANIES[0]), "password": "a-long-made-up-password"})
        key = signed_in.json().get("api_key") or (signed_in.json().get("data") or {}).get("api_key")
        response = visitor.get("/v1/agent-city", headers={"X-API-Key": key or ""})
        answers["Agent City"] = {"status": response.status_code, "body": response.text}
    return {"batch": batch, "answers": answers}


if __name__ == "__main__":
    _apply_staging_flags()
    for name, switch in yaml.safe_load((ROOT / "config/agent_switches.yaml").read_text())["switches"].items():
        if isinstance(switch["default"], bool):
            os.environ[name] = "true"
    os.environ.update(FEATURE_WORK_EVIDENCE_ECONOMICS="true", WORK_EVIDENCE_ECONOMICS_TENANTS=TENANT,
                      AETHER_PROPAGATION_LENS_ENABLED="true", AETHER_ALLOW_INMEMORY_SEED="1")
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
