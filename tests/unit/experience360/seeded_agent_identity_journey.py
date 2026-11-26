"""Seeded Agent360 identity and authority journey (WO-08), through public routes only.

Run as a script. A person registers an agent the way a tenant does: a canonical
Agent entity owned by the person, an external deployment for the runtime
reference the agent reports, a tenant-admin identity binding between them, and
a scoped delegation from the person. The agent then runs and calls a tool
through a named MCP server, which the capability catalog observes as an
installation of that deployment. Agent360 is read for the canonical Agent.

Prints one JSON document; ``test_seeded_agent_identity_journey.py`` asserts it.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

PERSON = "ai-person-1"
AGENT, AGENT_SOURCE = "ai-shopping-agent", "ai-shopping-agent-src"
RUN = "ai-run-1"
DELEGATION = "ai-delegation-1"
MCP_SERVER = "catalog-search"
WORKFLOW, WORKFLOW_RUN = "ai-shopping-workflow", "ai-workflow-run-1"


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") == "published" for row in outbox.values()):
            return
        time.sleep(0.25)


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                             "body": response.text[:600], "steps": steps}))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        call("POST", "/v1/consent/records", {
            "anonymous_id": "ai-anon-1", "user_id": PERSON, "purposes": ["analytics", "agent"],
            "granted": True, "source": "seeded_agent_identity", "mode": "opt_in",
            "idempotency_key": "ai-consent-1"})
        call("POST", "/v1/entities", {"entity_id": PERSON, "entity_type": "human", "display_name": "Person"})
        call("POST", "/v1/entities", {"entity_id": AGENT, "entity_type": "agent",
                                      "display_name": "Shopping agent", "parent_entity_id": PERSON})
        call("POST", "/v1/agents", {"agent_id": AGENT, "owner_entity_id": PERSON, "model": "model-x",
                                    "tools": ["search", "checkout"]})
        deployment = call("POST", "/v1/agent/deployments", {
            "agent_id": AGENT_SOURCE, "agent_source_namespace": "custom", "display_name": "Shopping agent",
            "external_platform": "custom_marketplace", "capability_scopes": ["search", "checkout"],
        })["data"]["id"]
        call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding",
             {"canonical_agent_entity_id": AGENT})
        call("POST", "/v1/delegations", {
            "delegation_id": DELEGATION, "grantor_entity_id": PERSON, "grantee_entity_id": AGENT,
            "scope": {"actions": ["search", "checkout"], "resources": ["*"], "max_amount": "200"},
            "starts_at": "2026-11-01T00:00:00Z",
        })

        call("POST", "/v1/workflows/definitions", {
            "workflow_id": WORKFLOW, "revision": 1, "name": "Shopping task",
            "triggers": [{"trigger_id": "manual", "kind": "manual"}],
            "steps": [{"step_id": "search", "kind": "agent", "label": "Search the catalog",
                       "agent_ref": AGENT}],
            "effective_at": "2026-11-01T00:00:00Z",
        })

        def event(seq: int, name: str, at: str, **props) -> dict:
            return {"id": f"ai-agent-{seq}", "type": name, "timestamp": at, "userId": PERSON,
                    "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
                    "properties": {"runId": RUN, "agentId": AGENT_SOURCE, "delegationId": DELEGATION,
                                   "workflowRunId": WORKFLOW_RUN, "workflowId": WORKFLOW, **props},
                    "context": {"agentDeployment": {"deploymentId": deployment},
                                "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}

        accepted = call("POST", "/v1/batch", {"sentAt": "2026-11-26T10:00:10.000Z", "batch": [
            event(0, "agent_execution_started", "2026-11-26T10:00:00.000Z", toolName="search"),
            event(1, "agent_tool_invocation_observed", "2026-11-26T10:00:02.000Z", toolName="search",
                  serverName=MCP_SERVER, provider="catalog-co", protocol="mcp"),
            event(2, "agent_execution_succeeded", "2026-11-26T10:00:05.000Z"),
            # Model invocation telemetry from the tenant's server credential: the
            # agent runtime reports usage and cost, never prompt or completion.
            {"id": "ai-invocation-1", "type": "ai_invocation_observed", "timestamp": "2026-11-26T10:00:03.000Z",
             "userId": PERSON, "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
             "properties": {
                 "invocation_id": "ai-invocation-1", "observed_at": "2026-11-26T10:00:03Z",
                 "workflow_run_id": WORKFLOW_RUN, "action_id": RUN, "agent_id": AGENT, "entity_id": PERSON,
                 "task_type": "product_search", "provider": "model-provider", "model": "model-x",
                 "status": "succeeded", "currency": "USD", "input_tokens": 1200, "output_tokens": 300,
                 "latency_ms": 840.0,
                 "provenance": {"source": "sdk", "raw_event_hash": "seed-hash-ai-invocation-1",
                                "schema_version": "ai.execution.v1"}},
             "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}},
        ]})
        _wait_for_outbox()
        time.sleep(2.0)
        frame = call("POST", "/v1/experience360/frames",
                     {"surfaceId": "agent360", "subject": {"kind": "agent", "id": AGENT}})
        slots = [{"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", [])}
                 for s in frame["slots"]]
        workflow = call("POST", "/v1/experience360/frames",
                        {"surfaceId": "workflow360", "subject": {"kind": "workflow_run", "id": WORKFLOW_RUN}})
        workflow_slots = [{"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", [])}
                          for s in workflow["slots"]]
    return {"steps": steps, "accepted": accepted.get("accepted"), "events": accepted.get("events"),
            "frames": {f"agent360:{AGENT}": slots, f"workflow360:{WORKFLOW_RUN}": workflow_slots}}


if __name__ == "__main__":
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
