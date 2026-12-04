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
import re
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
RUN_DENIED = "ai-run-2"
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
            "anonymous_id": "ai-anon-1", "user_id": PERSON, "purposes": ["analytics", "agent", "commerce"],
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

        # The run happens after its definition is registered: a run can only
        # reference a definition revision that existed when the run started.
        from datetime import datetime, timedelta, timezone

        base = datetime.now(timezone.utc)

        def at_offset(milliseconds: int) -> str:
            return (base + timedelta(milliseconds=milliseconds)).isoformat().replace("+00:00", "Z")

        def event(seq: int, name: str, at: str, **props) -> dict:
            return {"id": f"ai-agent-{seq}", "type": name, "timestamp": at, "userId": PERSON,
                    "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
                    "properties": {"runId": RUN, "agentId": AGENT_SOURCE, "delegationId": DELEGATION,
                                   "workflowRunId": WORKFLOW_RUN, "workflowId": WORKFLOW, **props},
                    "context": {"agentDeployment": {"deploymentId": deployment},
                                "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}

        time.sleep(1.0)  # every event time below is now in the past
        accepted = call("POST", "/v1/batch", {"sentAt": at_offset(900), "batch": [
            # The tenant identifies the person (the approver below).
            {"id": "ai-identify-1", "type": "identify", "timestamp": at_offset(20), "userId": PERSON,
             "anonymousId": "ai-anon-1", "sessionId": "ai-session-1", "traits": {"name": "Person"},
             "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"},
                         "surface": "server", "schemaVersion": "1.0.0",
                         "sequence": {"event": 0, "session": 0},
                         "consent": {"purposes": ["analytics", "agent", "commerce"]}}},
            # The person's request that the tenant's workflow run reacts to; the
            # run names it as its trigger by exact event id.
            {"id": "ai-trigger-1", "type": "track", "timestamp": at_offset(50), "userId": PERSON,
             "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
             "properties": {"event": "shopping_task_requested"},
             "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"},
                         "surface": "server", "schemaVersion": "1.0.0",
                         "sequence": {"event": 1, "session": 1}}},
            # The start names the action the run asks to perform; AETHER
            # evaluates its own delegation engine for the bound Agent.
            event(0, "agent_execution_started", at_offset(100), toolName="search",
                  triggerEventId="ai-trigger-1", workflowRevision=1,
                  action="search", resource="catalog:shoes"),
            event(1, "agent_tool_invocation_observed", at_offset(300), toolName="search",
                  serverName=MCP_SERVER, provider="catalog-co", protocol="mcp"),
            event(2, "agent_execution_succeeded", at_offset(600)),
            # A second step of the same workflow run asks for an action the
            # person never delegated (a refund). AETHER's delegation engine
            # denies it, which is observed risk on that execution.
            # The agent reports its own search (classified into an episode
            # for the agent); the next step names it as its trigger, so the
            # agent's episode and that execution share one exact event.
            {"id": "ai-agent-search-1", "type": "search_reformulated", "timestamp": at_offset(620),
             "userId": PERSON, "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
             "properties": {"agent_id": AGENT, "query": "refund order ai-order-1",
                            "content": "The customer asked the agent to refund the order"},
             "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}},
            event(3, "agent_execution_started", at_offset(650), runId=RUN_DENIED,
                  triggerEventId="ai-agent-search-1", workflowRevision=1,
                  action="refund", resource="order:ai-order-1"),
            event(4, "agent_execution_failed", at_offset(700), runId=RUN_DENIED,
                  errorCode="delegation_denied"),
            # Model invocation telemetry from the tenant's server credential: the
            # agent runtime reports usage and cost, never prompt or completion.
            {"id": "ai-invocation-1", "type": "ai_invocation_observed", "timestamp": at_offset(400),
             "userId": PERSON, "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
             "properties": {
                 "invocation_id": "ai-invocation-1", "observed_at": at_offset(400),
                 "workflow_run_id": WORKFLOW_RUN, "action_id": RUN, "agent_id": AGENT, "entity_id": PERSON,
                 "task_type": "product_search", "provider": "model-provider", "model": "model-x",
                 "status": "succeeded", "currency": "USD", "input_tokens": 1200, "output_tokens": 300,
                 "latency_ms": 840.0,
                 "provenance": {"source": "sdk", "raw_event_hash": "seed-hash-ai-invocation-1",
                                "schema_version": "ai.execution.v1"}},
             "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}},
            # The model call behind the denied step: it proposed the refund.
            {"id": "ai-invocation-2", "type": "ai_invocation_observed", "timestamp": at_offset(640),
             "userId": PERSON, "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
             "properties": {
                 "invocation_id": "ai-invocation-2", "observed_at": at_offset(640),
                 "workflow_run_id": WORKFLOW_RUN, "action_id": RUN_DENIED, "agent_id": AGENT,
                 "entity_id": PERSON, "task_type": "order_support", "provider": "model-provider",
                 "model": "model-x", "status": "succeeded", "currency": "USD", "input_tokens": 400,
                 "output_tokens": 80, "latency_ms": 310.0,
                 "provenance": {"source": "sdk", "raw_event_hash": "seed-hash-ai-invocation-2",
                                "schema_version": "ai.execution.v1"}},
             "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}},
        ]})
        _wait_for_outbox()
        time.sleep(1.0)
        # The person approved the search step in the tenant's own approval
        # tool; the tenant's server reports that decision (Aether observes it,
        # it never approves). It names the exact execution it resolved.
        call("POST", "/v1/batch", {"sentAt": at_offset(1200), "batch": [
            {"id": "ai-approval-1", "type": "approval_resolved", "timestamp": at_offset(1100),
             "userId": PERSON, "anonymousId": "ai-anon-1", "sessionId": "ai-session-1",
             "properties": {"runId": RUN, "approvalId": "ai-approval-1", "decisionId": "ai-decision-1",
                            "decision": "approve", "decidedBy": PERSON, "decidedAt": at_offset(1100)},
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
        execution = call("POST", "/v1/experience360/frames",
                         {"surfaceId": "execution360", "subject": {"kind": "agent", "id": AGENT}})
        execution_slots = [{"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", [])}
                           for s in execution["slots"]]
        # Episode360 for the agent names the episode its search opened; read
        # that episode as its own subject (agent_handoffs joins the execution).
        listing = call("POST", "/v1/experience360/frames",
                       {"surfaceId": "episode360", "subject": {"kind": "entity", "id": AGENT}})
        episode_ids = sorted(set(re.findall(r"ep-[0-9a-f]{16}", json.dumps(listing))))
        episode_slots: list[dict] = []
        if episode_ids:
            episode = call("POST", "/v1/experience360/frames",
                           {"surfaceId": "episode360", "subject": {"kind": "episode", "id": episode_ids[0]}})
            episode_slots = [{"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", [])}
                             for s in episode["slots"]]
    return {"steps": steps, "accepted": accepted.get("accepted"), "events": accepted.get("events"),
            "episode_ids": episode_ids,
            "frames": {f"agent360:{AGENT}": slots, f"workflow360:{WORKFLOW_RUN}": workflow_slots,
                       f"execution360:{AGENT}": execution_slots, "episode360": episode_slots}}


if __name__ == "__main__":
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
