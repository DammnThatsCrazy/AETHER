"""Seeded agentic tenant journey, driven only through public routes.

Run as a script (``python seeded_agentic_journey.py``). It boots ``main.app``
with the staging release flag set (``config/release/feature_flags/staging.yaml``
``runtime.flags.on``) on local in-memory storage, then walks the journey a real
agentic tenant takes:

1. sign in (loopback development session) on a plan that includes agents;
2. declare an owner and an agent entity, register the agent (``POST /v1/agents``);
3. register an external deployment and bind it to the canonical agent;
4. grant the agent a delegation from its owner;
5. record consent for the ``agent`` purpose;
6. send the agent's run through the SDK intake (``POST /v1/batch``);
7. read Agent 360 and Execution 360 frames over HTTP;
8. agents visit the tenant's site through the Web SDK — an assistant acting
   for a person (``ChatGPT-User``) and a crawler (``GPTBot``) — beside a
   person's visit, and the tenant reads who visited
   (``GET /v1/analytics/visiting-agents``).

It prints one JSON document: per surface, each slot's state and reason codes.
``test_seeded_agentic_journey.py`` asserts what those frames must present.
The plan assignment is the only write that bypasses a route: plan tiers are
set by billing or an operator, not by the tenant.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TENANT = "local-development"
OWNER = "seed-owner-1"
AGENT = "seed-agent-1"
SOURCE_AGENT = "seed-agent-src-1"
RUN = "seed-run-1"
DELEGATION = "seed-delegation-1"
ANONYMOUS = "seed-anon-1"
SURFACES = ("agent360", "execution360")
# Visitors to the tenant's site: (anonymous id, user agent). The user agent is
# a claim (``declared``), never proof; the person's visit carries no agent claim.
VISITORS = (
    ("seed-visit-assistant", "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; +https://openai.com/bot"),
    ("seed-visit-crawler", "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot"),
    ("seed-visit-person", "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15"),
)


def _apply_staging_flags() -> None:
    import yaml

    manifest = yaml.safe_load(
        (ROOT / "config/release/feature_flags/staging.yaml").read_text(encoding="utf-8")
    )
    for flag in manifest["runtime"]["flags"]["on"]:
        os.environ[flag] = "true"
    # Named settings staging's task definitions carry (graph mutation gateway
    # and rights rollouts in shadow), so journeys see staging's behaviour.
    for name, value in (manifest["runtime"]["flags"].get("task_settings") or {}).items():
        os.environ[name] = str(value)
    # Staging runs on AWS; the fixture keeps local in-memory storage.
    os.environ["AETHER_ENV"] = "local"
    os.environ.setdefault("JWT_SECRET", "seeded-journey-secret")
    sys.path.insert(0, str(ROOT / "services" / "api"))


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(
                    json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                "body": response.text[:500], "steps": steps})
                )
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        call("POST", "/v1/entities", {"entity_id": OWNER, "entity_type": "human",
                                      "display_name": "Seed owner"})
        call("POST", "/v1/entities", {"entity_id": AGENT, "entity_type": "agent",
                                      "display_name": "Seed agent", "parent_entity_id": OWNER})
        call("POST", "/v1/agents", {"agent_id": AGENT, "owner_entity_id": OWNER,
                                    "model": "model-x", "tools": ["search"]})
        deployment = call("POST", "/v1/agent/deployments", {
            "agent_id": SOURCE_AGENT, "agent_source_namespace": "custom",
            "display_name": "Seed agent", "external_platform": "custom_marketplace",
            "capability_scopes": ["search"],
        })["data"]["id"]
        call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding",
             {"canonical_agent_entity_id": AGENT})
        call("POST", "/v1/delegations", {
            "delegation_id": DELEGATION, "grantor_entity_id": OWNER, "grantee_entity_id": AGENT,
            "scope": {"actions": ["search"], "resources": ["*"]},
            "starts_at": "2026-11-01T00:00:00Z",
        })
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "purposes": ["agent", "analytics"], "granted": True,
            "source": "seeded_journey", "mode": "opt_in", "idempotency_key": "seed-consent-1",
        })
        context = {
            "agentDeployment": {"deploymentId": deployment},
            "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"},
        }
        events = [
            ("agent_execution_started", "2026-11-21T10:00:00.000Z"),
            ("agent_task_started", "2026-11-21T10:00:00.500Z"),
            ("agent_context_received", "2026-11-21T10:00:00.600Z"),
            ("agent_policy_evaluated", "2026-11-21T10:00:00.650Z"),
            ("agent_authorization_requested", "2026-11-21T10:00:00.700Z"),
            ("agent_authorization_granted", "2026-11-21T10:00:00.900Z"),
            ("agent_tool_invocation_observed", "2026-11-21T10:00:01.000Z"),
            ("agent_execution_succeeded", "2026-11-21T10:00:05.000Z"),
        ]
        batch = call("POST", "/v1/batch", {
            "sentAt": "2026-11-21T10:00:06.000Z",
            "batch": [
                {"id": f"seed-evt-{index}", "type": name, "timestamp": at,
                 "sessionId": "seed-session-1", "anonymousId": ANONYMOUS,
                 "properties": {"runId": RUN, "delegationId": DELEGATION,
                                "agentId": SOURCE_AGENT, "toolName": "search"},
                 "context": context}
                for index, (name, at) in enumerate(events)
            ],
        })
        # The outbox relay projects Bronze to Silver asynchronously.
        from ingestion.silver import writer as silver

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            rows = silver._local_tables.get("silver_agent_execution_facts", {})
            if len(rows) >= len(events):
                break
            time.sleep(0.25)

        # Visiting agents, as the Web SDK reports each page view.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from seeded_profile_journey import _context

        for anonymous_id, _ in VISITORS:
            call("POST", "/v1/consent/records", {
                "anonymous_id": anonymous_id, "purposes": ["analytics"], "granted": True,
                "source": "seeded_journey", "mode": "opt_in", "idempotency_key": f"consent-{anonymous_id}",
            })
        visits = call("POST", "/v1/batch", {
            "sentAt": "2026-11-21T11:00:05.000Z",
            "batch": [
                {"id": f"seed-visit-{index}", "type": "page", "timestamp": f"2026-11-21T11:00:0{index}.000Z",
                 "sessionId": f"session-{anonymous_id}", "anonymousId": anonymous_id,
                 "properties": {"url": "https://shop.example/products/1", "path": "/products/1"},
                 "context": {**_context(index + 1), "userAgent": user_agent,
                             "page": {"url": "https://shop.example/products/1", "path": "/products/1"}}}
                for index, (anonymous_id, user_agent) in enumerate(VISITORS)
            ],
        })
        deadline = time.monotonic() + 20
        visiting: dict = {}
        while time.monotonic() < deadline:
            visiting = call("GET", "/v1/analytics/visiting-agents?days=365")
            if sum(visiting.get("totals", {}).values()) >= len(VISITORS):
                break
            time.sleep(0.25)

        for surface in SURFACES:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": "agent", "id": AGENT}})
            frames[surface] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", [])}
                for slot in frame["slots"]
            ]
    return {"steps": steps, "batch_accepted": batch.get("accepted"), "batch_events": batch.get("events"),
            "frames": frames, "visits_accepted": visits.get("accepted"), "visiting_agents": visiting}


if __name__ == "__main__":
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey()))
