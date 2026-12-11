"""Seeded WO-08 agentic slot scenario, driven only through public routes.

Run as a script (``python seeded_agentic_slots_journey.py``). It boots
``main.app`` with the staging release flags on local in-memory storage (the
same setup as ``seeded_agentic_journey.py``) and walks the journey that proves
the agentic group's required slots:

1. sign in (loopback development session) on a plan that includes agents;
2. declare an owner and an agent entity, register the agent, bind an external
   deployment to it, grant a delegation and record consent;
3. the agent's run reaches the SDK intake (``POST /v1/batch``) and ends in
   ``agent_execution_failed``;
4. two searches about the agent arrive through the same intake, one supportive
   and one rejecting, so the semantic plane classifies them and reduces them
   into the agent's Gold semantic state;
5. read Execution 360 (subject ``agent``) and Memory 360 (subject ``entity`` =
   the agent) over HTTP.

It prints one JSON document: each frame's slot states and reason codes, plus
the slot content facts the test asserts (failure inventory, decay weights,
conflict sides, Bronze source joins).
``test_seeded_agentic_slots_journey.py`` asserts them, and
``slot_acceptance.PROOFS["agentic_slots"]`` names the slots it proves.
The plan assignment is the only write that bypasses a route: plan tiers are
set by billing or an operator, not by the tenant.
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

OWNER = "slots-owner-1"
AGENT = "slots-agent-1"
SOURCE_AGENT = "slots-agent-src-1"
RUN = "slots-run-1"
DELEGATION = "slots-delegation-1"
ANONYMOUS = "slots-anon-1"
SESSION = "slots-session-1"
RUN_EVENTS = (
    ("agent_execution_started", "2026-11-21T10:00:00.000Z"),
    ("agent_task_started", "2026-11-21T10:00:00.500Z"),
    ("agent_tool_invocation_observed", "2026-11-21T10:00:01.000Z"),
    ("agent_execution_failed", "2026-11-21T10:00:05.000Z"),
)
# Two searches about the agent: the keyword classifier reads the first as
# supportive and the second, fifteen days later, as opposed: an even stance
# split, and half a reducer half-life of recency decay on the first.
SEARCHES = (
    ("2026-11-06T10:05:01.000Z", "trail shoes", "I support this agent and its product quality"),
    ("2026-11-21T10:05:01.000Z", "trail shoes price", "I reject this agent pricing"),
)
READS = (
    ("execution360", "agent", AGENT),
    ("memory360", "entity", AGENT),
)


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") == "published" for row in outbox.values()):
            return
        time.sleep(0.25)


def _section(slot: dict, section_id: str) -> dict:
    for section in (slot.get("content") or {}).get("sections") or []:
        if section.get("sectionId") == section_id:
            return section.get("content") or {}
    return {}


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    facts: dict[str, object] = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"{method} {path}", "status": response.status_code,
                    "body": response.text[:500], "steps": steps,
                }))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        call("POST", "/v1/entities", {"entity_id": OWNER, "entity_type": "human",
                                      "display_name": "Slots owner"})
        call("POST", "/v1/entities", {"entity_id": AGENT, "entity_type": "agent",
                                      "display_name": "Slots agent", "parent_entity_id": OWNER})
        call("POST", "/v1/agents", {"agent_id": AGENT, "owner_entity_id": OWNER,
                                    "model": "model-x", "tools": ["search"]})
        deployment = call("POST", "/v1/agent/deployments", {
            "agent_id": SOURCE_AGENT, "agent_source_namespace": "custom",
            "display_name": "Slots agent", "external_platform": "custom_marketplace",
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
            "source": "seeded_agentic_slots_journey", "mode": "opt_in",
            "idempotency_key": "slots-consent-1",
        })
        context = {
            "agentDeployment": {"deploymentId": deployment},
            "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"},
        }
        run = call("POST", "/v1/batch", {
            "sentAt": "2026-11-21T10:00:06.000Z",
            "batch": [
                {"id": f"slots-run-evt-{index}", "type": name, "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS,
                 "properties": {"runId": RUN, "delegationId": DELEGATION,
                                "agentId": SOURCE_AGENT, "toolName": "search"},
                 "context": context}
                for index, (name, at) in enumerate(RUN_EVENTS)
            ],
        })
        _wait_for_outbox()
        searches = call("POST", "/v1/batch", {
            "sentAt": "2026-11-21T10:05:02.000Z",
            "batch": [
                {"id": f"slots-search-{index}", "type": "search_reformulated", "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS,
                 "properties": {"agent_id": AGENT, "query": query, "content": content},
                 "context": context}
                for index, (at, query, content) in enumerate(SEARCHES)
            ],
        })
        _wait_for_outbox()

        # The tenant records one explicit memory about the agent from the two
        # classified searches. AETHER decides consent for the agent subject at
        # write time; then a context card summarises that memory.
        call("POST", "/v1/consent/records", {
            "subject_id": AGENT, "purposes": ["agent"], "granted": True,
            "source": "seeded_agentic_slots_journey", "mode": "opt_in",
            "idempotency_key": "slots-consent-memory",
        })
        observations = call("GET", f"/v1/semantic/observations?subject={AGENT}")["data"]["observations"]
        source_ids = sorted(row["observation_id"] for row in observations)[:10]
        facts["memory_source_count"] = len(source_ids)
        memory = call("POST", "/v1/semantic/memory/records", {
            "memory_id": "mem_slots_agent_search_1", "subject_ref": AGENT, "subject_type": "agent",
            "memory_kind": "operational_learning", "summary": "Searches about the agent split on support.",
            "confidence": 0.7, "source_observation_ids": source_ids, "purpose": "agent",
        })["data"]
        facts["memory_policy_bound"] = bool(memory.get("policy_decision_ref"))
        call("POST", "/v1/semantic/memory/cards", {
            "card_id": "card_slots_agent_1", "subject_ref": AGENT, "card_kind": "summary",
            "title": "Search reception", "summary": "Mixed reception in searches about the agent.",
            "source_memory_ids": ["mem_slots_agent_search_1"], "purpose": "agent",
        })
        # The tenant's embedding producer reports the vector it wrote for that
        # card: model, dimensions, store namespace and its own receipt. AETHER
        # decides consent at write time; vector existence is not re-verified.
        call("POST", "/v1/semantic/memory/embeddings/metadata", {
            "embedding_id": "emb_slots_agent_card_1", "subject_ref": AGENT,
            "card_ids": ["card_slots_agent_1"], "provider_id": "tenant-embedder",
            "model_id": "text-embedding-seed", "model_version": "2026-11",
            "dimensions": 768, "vector_store": "tenant-vectors", "namespace": "agent-memory",
            "vector_ref": "tenant-vectors://agent-memory/card_slots_agent_1",
            "producer_receipt_id": "seed-embed-receipt-1", "purpose": "agent",
            "observed_at": "2026-11-21T12:00:00+00:00",
        })

        # The tenant's own monitoring reports a policy flag on the agent: an
        # observed risk signal (never a policy evaluation by AETHER).
        call("POST", "/v1/observability/agent/risk-signals", {
            "tenant_id": TENANT, "agent_id": AGENT, "risk_level": "medium",
            "reason_codes": ["pricing_claims_disputed"],
            "policy_flags": ["unverified_pricing_claim"],
        })

        # The agent moves funds under its delegation to five distinct
        # recipients: delegated transfer fan-out, a derived agentic signal on
        # the agent citing the grant and every transfer (risk360
        # agent_amplification).
        for index in range(5):
            call("POST", "/v1/flows/transfers", {
                "transfer_id": f"slots-fanout-transfer-{index}", "from_entity_id": OWNER,
                "to_entity_id": f"slots-recipient-{index}", "asset_id": "usd",
                "amount": "25.00", "attributed_agent_id": AGENT, "delegation_id": DELEGATION,
            })

        reads = list(READS) + [("risk360", "agent", AGENT)]
        for surface, kind, subject_id in reads:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject_id}})
            frames[surface] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", []),
                 "evidenceCount": len(slot.get("evidenceRefs") or [])}
                for slot in frame["slots"]
            ]
            slots = {slot["id"]: slot for slot in frame["slots"]}
            if surface == "execution360":
                failures = _section(slots["failures"], "state").get("failures") or {}
                facts["failure_claims"] = sorted(
                    claim["kind"] for claim in (slots["failures"].get("content") or {}).get("claims", [])
                    if "failures" in (claim.get("domainSlotIds") or [])
                )
                facts["unlinked_failures"] = [
                    item.get("eventName") for item in failures.get("unlinkedSourceReportedFailures") or []
                ]
            if surface == "memory360":
                decay = _section(slots["decay"], "decay")
                conflicts = _section(slots["conflicts"], "conflicts")
                links = _section(slots["source_links"], "source_links")
                facts["decay_weights"] = sorted(
                    item["decayWeight"] for item in decay.get("items") or []
                )
                facts["decay_anchor"] = (decay.get("decayAnchor") or {}).get("kind")
                facts["conflict_sides"] = [
                    sorted(side["stance"] for side in conflict["sides"])
                    for conflict in conflicts.get("conflicts") or []
                ]
                facts["source_links_joined"] = [
                    link["sourceRecordJoined"] for link in links.get("links") or []
                ]
                facts["source_record_join_state"] = links.get("sourceRecordJoinState")
                facts["topics"] = sorted(
                    item["label"] for item in _section(slots["topics"], "topics").get("topics") or []
                )
        # The searches' classified observations open an episode for the agent
        # (episode engine). Episode360 for the agent entity names it; the
        # episode is then read as its own subject.
        episode_ids: list[str] = []
        deadline = time.monotonic() + 30
        while not episode_ids and time.monotonic() < deadline:
            listing = call("POST", "/v1/experience360/frames",
                           {"surfaceId": "episode360", "subject": {"kind": "entity", "id": AGENT}})
            episode_ids = sorted(set(re.findall(r"ep-[0-9a-f]{16}", json.dumps(listing))))
            if not episode_ids:
                time.sleep(1.0)
        facts["episode_ids"] = episode_ids
        if episode_ids:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": "episode360", "subject": {"kind": "episode", "id": episode_ids[0]}})
            frames["episode360"] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", []),
                 "evidenceCount": len(slot.get("evidenceRefs") or [])}
                for slot in frame["slots"]
            ]
    return {
        "steps": steps,
        "run_accepted": run.get("accepted"),
        "searches_accepted": searches.get("accepted"),
        "frames": frames,
        "facts": facts,
    }


if __name__ == "__main__":
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_AGENTIC_SLOTS_RESULT " + json.dumps(_journey()))
