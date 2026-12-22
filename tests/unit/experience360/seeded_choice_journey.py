"""Seeded Choice 360 journey, through public routes only.

Run as a script. A person's agent reports one decision: it considered two
flights, a recorded check allowed one, another agent recommended it, it
selected it and a run succeeded. The Choice 360 frame and the decision route
are then read over HTTP. Staging keeps ``CHOICE360_ENABLED`` off, so this
journey turns it on for itself.

Nothing reports a replacement or a delivery, and neither may appear.

Prints one JSON document; ``test_seeded_choice_journey.py`` asserts it.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

PERSON, ANONYMOUS = "ch-person-1", "ch-anon-1"
AGENT, AGENT_SOURCE = "ch-travel-agent", "ch-travel-agent-src"
RUN, DECISION, DELEGATION = "ch-run-1", "ch-decision-1", "ch-delegation-1"
SUBJECT = f"{AGENT}/{DECISION}"


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from ingestion.silver import writer as silver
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
            "anonymous_id": ANONYMOUS, "user_id": PERSON, "purposes": ["analytics", "agent"], "granted": True,
            "source": "seeded_choice", "mode": "opt_in", "idempotency_key": "ch-consent-1"})
        call("POST", "/v1/entities", {"entity_id": PERSON, "entity_type": "human", "display_name": "Person"})
        call("POST", "/v1/entities", {"entity_id": AGENT, "entity_type": "agent", "display_name": "Travel agent",
                                      "parent_entity_id": PERSON})
        call("POST", "/v1/agents", {"agent_id": AGENT, "owner_entity_id": PERSON, "model": "model-x",
                                    "tools": ["book"]})
        deployment = call("POST", "/v1/agent/deployments", {
            "agent_id": AGENT_SOURCE, "agent_source_namespace": "custom", "display_name": "Travel agent",
            "external_platform": "custom_marketplace", "capability_scopes": ["book"]})["data"]["id"]
        call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding", {"canonical_agent_entity_id": AGENT})
        call("POST", "/v1/delegations", {
            "delegation_id": DELEGATION, "grantor_entity_id": PERSON, "grantee_entity_id": AGENT,
            "scope": {"actions": ["book"], "resources": ["*"]}, "starts_at": "2026-11-01T00:00:00Z"})

        def event(index: int, kind: str, **props) -> dict:
            return {"id": f"ch-evt-{index}", "type": kind, "timestamp": f"2026-11-21T10:00:0{index}.000Z",
                    "userId": PERSON, "anonymousId": ANONYMOUS, "sessionId": "ch-session-1",
                    "properties": {"runId": RUN, "agentId": AGENT_SOURCE, "delegationId": DELEGATION,
                                   "decisionId": DECISION, **props},
                    "context": {"agentDeployment": {"deploymentId": deployment},
                                "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}

        events = [
            event(1, "agent_candidate_considered", candidateId="flight-a"),
            event(2, "agent_candidate_considered", candidateId="flight-b"),
            event(3, "agent_policy_evaluated", candidateId="flight-a", decision="allow"),
            event(4, "agent_action_selected", candidateId="flight-a", recommendedBy="fare-agent"),
            event(5, "agent_execution_succeeded", status="succeeded"),
        ]
        batch = call("POST", "/v1/batch", {"sentAt": "2026-11-21T10:00:09.000Z", "batch": events})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if len(silver._local_tables.get("silver_agent_execution_facts", {})) >= len(events):
                break
            time.sleep(0.25)
        frame = call("POST", "/v1/experience360/frames",
                     {"surfaceId": "choice360", "subject": {"kind": "decision", "id": SUBJECT}})
        route = call("GET", f"/v1/choice360/decisions/{DECISION}?agent={AGENT}")
        listed = [surface["id"] for surface in call("GET", "/v1/experience360/catalog")["surfaces"]]
    return {"steps": steps, "accepted": batch.get("accepted"), "decision": route["decision"], "surfaces": listed,
            "frames": {"choice360": [
                {"id": slot["id"], "state": slot["state"], "reasonCodes": slot.get("reasonCodes", []),
                 "evidenceCount": len(slot.get("evidenceRefs") or []), "content": slot.get("content")}
                for slot in frame["slots"]]}}


if __name__ == "__main__":
    _apply_staging_flags()
    os.environ["CHOICE360_ENABLED"] = "true"
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
