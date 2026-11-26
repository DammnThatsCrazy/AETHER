"""Seeded cross-device delegated trace (WO-05), driven only through public routes.

Run as a script (``python seeded_cross_device_journey.py``). It boots
``main.app`` with the staging release flags on local in-memory storage and walks
acceptance scenario 1 of the v4 work order:

1. an authenticated person uses the tenant's iOS app (identify + screen);
2. the app hands the journey to the web (``POST /sdk/journey-handoff`` and
   ``/redeem``), where the same person continues (identify + page);
3. an orchestrator agent registered to that person, under a delegation from
   them, runs and spawns child agents A and B;
4. each child invokes a tool and completes inside its own run, linked to the
   orchestrator run by ``parentRunId``;
5. the tenant reads Profile 360 for the person, and Agent 360 and Execution 360
   for the orchestrator and each child.

It prints one JSON document: the handoff record, the resolved person, each
frame's slot states, and the actor / principal pairs the execution facts hold.
``test_seeded_cross_device_journey.py`` asserts the linkage: one person across
both devices, and at every agent level the actual actor stays distinct from the
root principal.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import ROOT, TENANT, _apply_staging_flags  # noqa: E402

PERSON = "xd-person-1"
MOBILE_ANON, MOBILE_SESSION = "xd-anon-ios", "xd-session-ios"
WEB_ANON, WEB_SESSION = "xd-anon-web", "xd-session-web"
JOURNEY = "xd-journey-1"
IOS_APP = "com.example.assistant"
APP_GROUP = "assistant"
WEB_ORIGIN = "https://app.example"
ORCH, ORCH_SOURCE = "xd-orchestrator", "xd-orchestrator-src"
CHILDREN = (("xd-child-a", "search"), ("xd-child-b", "summarize"))
ORCH_RUN = "xd-run-orch"
DELEGATION = "xd-delegation-1"
PURPOSES = ["analytics", "agent", "personalization"]


def _context(surface: str, library: str, sequence: int, **extra) -> dict:
    return {
        "library": {"name": library, "version": "0.1.0-alpha.0"},
        "surface": surface, "schemaVersion": "1.0.0", "sequence": {"event": sequence},
        "consent": {"purposes": PURPOSES}, "locale": "en-US", "timezone": "UTC",
        "utcOffsetMinutes": 0, "timeZoneSource": "device", "clockSource": "device", **extra,
    }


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
    from repositories.repos import _IN_MEMORY_STORES, AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None,
                 headers: dict | None = None) -> dict:
            response = client.request(method, path, json=body, headers=headers)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"{method} {path}", "status": response.status_code,
                    "body": response.text[:600], "steps": steps,
                }))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        for anon in (MOBILE_ANON, WEB_ANON):
            call("POST", "/v1/consent/records", {
                "anonymous_id": anon, "user_id": PERSON, "purposes": PURPOSES, "granted": True,
                "source": "seeded_cross_device", "mode": "opt_in", "idempotency_key": f"xd-consent-{anon}",
            })

        # 1. The person on the iOS app.
        call("POST", "/v1/batch", {"sentAt": "2026-11-22T09:00:05.000Z", "batch": [
            {"id": "xd-ios-1", "type": "identify", "timestamp": "2026-11-22T09:00:00.000Z",
             "sessionId": MOBILE_SESSION, "anonymousId": MOBILE_ANON, "userId": PERSON,
             "traits": {"plan": "pro"}, "context": _context("ios", "@olympuslabs/aether-ios", 1)},
            {"id": "xd-ios-2", "type": "screen", "timestamp": "2026-11-22T09:00:02.000Z",
             "sessionId": MOBILE_SESSION, "anonymousId": MOBILE_ANON, "userId": PERSON,
             "properties": {"name": "Assistant"}, "context": _context("ios", "@olympuslabs/aether-ios", 2)},
        ]})

        # 2. Handoff to the web, where the same person continues. Each device
        # presents its own publishable key, bound to its registered app.
        keys: dict[str, str] = {}
        sites: dict[str, str] = {}
        for platform, extra in (("ios", {"app_ids": [IOS_APP]}), ("web", {"origins": [WEB_ORIGIN]})):
            site = call("POST", "/v1/sdk/sites", {"name": f"Assistant {platform}", "platform": platform,
                                                  "app_group": APP_GROUP,
                                                  **extra})["data"]["site"]
            site_id = site.get("site_id") or site.get("id")
            sites[platform] = site_id
            keys[platform] = call("POST", f"/v1/sdk/sites/{site_id}/keys", {"name": f"{platform} key"})[
                "data"]["api_key"]
        issued = call("POST", "/sdk/journey-handoff", {
            "journey_id": JOURNEY, "session_id": MOBILE_SESSION, "anonymous_id": MOBILE_ANON,
            "platform": "ios"}, headers={"X-API-Key": keys["ios"], "X-Aether-Site": sites["ios"]})
        token = (issued.get("data") or issued).get("token")
        redeemed = call("POST", "/sdk/journey-handoff/redeem", {
            "token": token, "session_id": WEB_SESSION, "anonymous_id": WEB_ANON, "platform": "web"},
            headers={"X-API-Key": keys["web"], "X-Aether-Site": sites["web"], "Origin": WEB_ORIGIN})
        call("POST", "/v1/batch", {"sentAt": "2026-11-22T09:01:05.000Z", "batch": [
            {"id": "xd-web-1", "type": "identify", "timestamp": "2026-11-22T09:01:00.000Z",
             "sessionId": WEB_SESSION, "anonymousId": WEB_ANON, "userId": PERSON,
             "context": _context("web", "@olympuslabs/aether-web", 1)},
            {"id": "xd-web-2", "type": "page", "timestamp": "2026-11-22T09:01:02.000Z",
             "sessionId": WEB_SESSION, "anonymousId": WEB_ANON, "userId": PERSON,
             "properties": {"url": "https://app.example/assistant", "path": "/assistant"},
             "context": _context("web", "@olympuslabs/aether-web", 2,
                                 page={"url": "https://app.example/assistant", "path": "/assistant"})},
        ]})
        handoff = call("GET", f"/sdk/journey-handoff/journeys/{JOURNEY}")

        # 3. The orchestrator, registered to the person, with a delegation from
        # them. Its child agents run inside its deployment and report their own
        # ids, which the projector scopes under it (``<orchestrator>/<child>``);
        # a child cannot claim a parent outside that deployment.
        call("POST", "/v1/entities", {"entity_id": PERSON, "entity_type": "human", "display_name": "Person"})
        call("POST", "/v1/entities", {"entity_id": ORCH, "entity_type": "agent",
                                      "display_name": "Orchestrator", "parent_entity_id": PERSON})
        call("POST", "/v1/agents", {"agent_id": ORCH, "owner_entity_id": PERSON, "model": "model-x",
                                    "tools": ["plan", "search", "summarize"]})
        deployment = call("POST", "/v1/agent/deployments", {
            "agent_id": ORCH_SOURCE, "agent_source_namespace": "custom", "display_name": "Orchestrator",
            "external_platform": "custom_marketplace", "capability_scopes": ["plan", "search", "summarize"],
        })["data"]["id"]
        call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding",
             {"canonical_agent_entity_id": ORCH})
        call("POST", "/v1/delegations", {
            "delegation_id": DELEGATION, "grantor_entity_id": PERSON, "grantee_entity_id": ORCH,
            "scope": {"actions": ["plan", "search", "summarize"], "resources": ["*"]},
            "starts_at": "2026-11-01T00:00:00Z",
        })

        def event(seq: int, name: str, at: str, source: str, run: str, **props) -> dict:
            return {"id": f"xd-agent-{seq}", "type": name, "timestamp": at,
                    "sessionId": WEB_SESSION, "anonymousId": WEB_ANON, "userId": PERSON,
                    "properties": {"runId": run, "agentId": source, "delegationId": DELEGATION, **props},
                    "context": {"agentDeployment": {"deploymentId": deployment},
                                "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}

        batch = [event(0, "agent_execution_started", "2026-11-22T09:02:00.000Z", ORCH_SOURCE, ORCH_RUN,
                       toolName="plan")]
        seq = 1
        for index, (child, tool) in enumerate(CHILDREN):
            child_run = f"xd-run-{child}"
            base = f"2026-11-22T09:02:0{index + 1}"
            batch += [
                event(seq, "agent_delegated_task", f"{base}.000Z", ORCH_SOURCE, ORCH_RUN,
                      delegatedToAgentId=child, rootAgentId=ORCH_SOURCE),
                event(seq + 1, "agent_execution_started", f"{base}.100Z", child, child_run,
                      parentRunId=ORCH_RUN, parentAgentId=ORCH_SOURCE, rootAgentId=ORCH_SOURCE),
                event(seq + 2, "agent_tool_invocation_observed", f"{base}.200Z", child, child_run,
                      toolName=tool, parentRunId=ORCH_RUN),
                event(seq + 3, "agent_execution_succeeded", f"{base}.900Z", child, child_run,
                      parentRunId=ORCH_RUN),
            ]
            seq += 4
        batch.append(event(seq, "agent_execution_succeeded", "2026-11-22T09:02:09.000Z", ORCH_SOURCE,
                           ORCH_RUN))
        accepted = call("POST", "/v1/batch", {"sentAt": "2026-11-22T09:02:10.000Z", "batch": batch})
        _wait_for_outbox()
        time.sleep(3.0)

        resolved = client.post("/v1/profile/resolve", json={"user_id": PERSON})
        profile_id = (resolved.json().get("data") or {}).get("canonical_entity_id") \
            if resolved.status_code == 200 else None
        aliases = sorted({(row.get("alias_type"), row.get("canonical_entity_id"))
                          for row in _IN_MEMORY_STORES.get("identity_aliases", {}).values()
                          if row.get("alias_value_hash") in (PERSON, MOBILE_ANON, WEB_ANON)})

        from ingestion.silver import writer as silver

        executions = [
            {k: row.get(k) for k in ("event_name", "agent_id", "source_run_id", "parent_run_id",
                                     "parent_agent_ref", "delegated_to_ref", "root_agent_ref",
                                     "delegation_ref", "canonical_agent_entity_id",
                                     "canonical_principal_entity_id", "user_id")}
            for row in silver._local_tables.get("silver_agent_execution_facts", {}).values()
        ]

        # Fold the evidence into the agent lineage projection and read the
        # person's tree: the person is the root principal, the orchestrator and
        # its children are the actors.
        call("POST", "/v1/agent-lineage/reconcile?full=true")
        lineage: dict = {}
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            lineage = call("GET", f"/v1/agent-lineage/principals/{PERSON}/agents")
            if (lineage.get("data") or {}).get("agents") or (lineage.get("data") or {}).get("items"):
                break
            time.sleep(0.5)
        tree = call("GET", f"/v1/agent-lineage/principals/{PERSON}/tree")

        reads = [("profile360", "entity", profile_id)] if profile_id else []
        reads += [("agent360", "agent", ORCH), ("execution360", "agent", ORCH)]
        for surface, kind, subject in reads:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject}})
            frames[f"{surface}:{subject}"] = [
                {"id": slot["id"], "state": slot["state"], "reasonCodes": slot.get("reasonCodes", [])}
                for slot in frame["slots"]
            ]
    return {"steps": steps, "handoff": handoff, "redeemed": redeemed, "profile_id": profile_id,
            "aliases": aliases, "agent_batch_accepted": accepted.get("accepted"),
            "agent_batch_events": accepted.get("events"),
            "executions": executions, "lineage_agents": lineage, "lineage_tree": tree,
            "frames": frames}


if __name__ == "__main__":
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
