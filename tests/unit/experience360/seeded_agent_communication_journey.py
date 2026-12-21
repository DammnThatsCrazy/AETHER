"""Seeded WO-15 agent communication acceptance journey, driven through public routes.

Run as a script. It boots ``main.app`` with the staging release flags, plus the
two WO-15 flags the promotion turns on (``FEATURE_TENANT_SURFACES`` and
``FEATURE_AGENT_COMMUNICATIONS``, set for this process only; the staging
manifest is unchanged), on local in-memory storage. One seeded merchant:

* **Three surfaces** (web storefront, mobile app, MCP server), confirmed by the
  tenant admin, with no pair allowed: the storefront ↔ app identity link is
  ``blocked``. An inbound message carrying the MCP server's SDK key is assigned
  to that surface.
* **A root agent and 12 sub-agents**, each a canonical Agent bound to its
  runtime reference by an exact crosswalk binding. The root delegates a task to
  every sub-agent inside the root run; each sub-agent works in a child run, so
  the declared tree is all 13.
* **Every channel**: direct messages (Japanese peer message, A2A gateway tap,
  OTel ``invoke_agent``), a tool call (OTel ``execute_tool``), a shared file
  write → read with its revision, a queue message, an inbound surface message,
  and a discovery lookup.
* **Payloads people cannot read**: a vector exchange followed by a tool call, a
  recurring opaque cluster (the same vector from two senders, three times on
  one pair: a dark channel), and bytes of unknown encoding.
* **Contacts**: an off-roster contact (a sub-agent inside its run messages a
  bound agent outside the tree), a missing grant (a contact with no run, whose
  authority stays ``unknown``, never a denial), an unresolved recipient (a
  runtime reference no admin bound), and a Mandarin external submission to an
  outside party.
* **A deployment revision**: one sub-agent self-reports a model change; it is
  ``reported_unverified``, never verified.
* **One agent working for two people**: overlapping runs that reuse one local
  decision id, a corrected case, a revoked grant, and a caller without
  ``agent:manage``. Neither person's result moves the other's.
* **Duplicate and late reports**: a report sent twice is stored once; a report
  that arrives last but happened first sorts first in the run sequence.
* **Translation failure**: translating an opaque body is refused (nothing was
  decoded) and translating text with no model configured fails; the
  observation stays readable either way.
* **Tenant isolation**: another tenant's key sees none of it.
* **Erasure**: a DSR erasure for the person one agent messaged removes that
  observation, its captured body and the interpretations citing it.

The same evidence id is then read from Agent 360 (root and sub-agents),
Execution 360 (the root run), Communication 360 (agent and message subjects),
the contact, run and detail routes, and the graph projection each ingest
reported. Access Kit (CLI-marked) calls read the same rows and cannot write.

Prints one JSON document; ``test_seeded_agent_communication_journey.py``
asserts it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

PREFIX = "/v1/agent-communications"
PERSON = "ac-person-1"
OTHER_TENANT = "ac-other-tenant"
ROOT = "ac-root"
SUBS = tuple(f"ac-sub-{n:02d}" for n in range(1, 13))
OUTSIDER = "ac-outsider"          # a bound agent outside the run tree
FREELANCER = "ac-freelancer"      # a bound agent outside every tree (inferred swarm with the outsider)
GHOST = "ac-ghost-rt"             # a runtime reference no admin bound
EXTERNAL = "partner:cn-portal"    # an outside party (Mandarin submission)
ROOT_RUN = "ac-run-root"
VECTOR = [0.125, -0.5, 0.75, 0.25, -0.0625, 0.875, -0.375, 0.5]
# One agent that works for two people at once (behavior attribution).
HELPER, HELPER_DECISION = "ac-helper", "d-1"
PEOPLE = {"sam": "ac-sam", "pat": "ac-pat"}
JAPANESE = "在庫の確認をお願いします。明日の朝までに数量を報告してください。"
MANDARIN = "我们已经提交了本季度的订单预测，请在周五之前确认交货时间。"


def ref(agent: str) -> str:
    """The runtime reference an agent reports under."""
    return f"{agent}-rt"


def run_of(agent: str) -> str:
    return f"ac-run-{agent}"


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if not outbox or all(row.get("status") == "published" for row in outbox.values()):
            return
        time.sleep(0.25)


def _a2a_view(section_content: dict) -> dict | None:
    view = (section_content or {}).get("agentToAgent")
    if not isinstance(view, dict):
        return None
    out = {k: view.get(k) for k in ("state", "agentEntityId", "runId", "observationId", "count", "counts",
                                     "channels", "decodeStates", "languages", "toolCalls", "truncated")}
    out["evidenceIds"] = sorted(
        {e["id"] for p in view.get("peers") or [] for e in p.get("evidenceRefs") or []}
        | {s["evidenceRef"]["id"] for s in view.get("steps") or []}
        | ({view["evidenceRef"]["id"]} if isinstance(view.get("evidenceRef"), dict) else set()))
    out["peers"] = {p["peer"]: {"resolved": p.get("peerResolved"), "assessment": p.get("contactAssessment")}
                    for p in view.get("peers") or []}
    out["swarmBases"] = sorted({s.get("basis") for s in view.get("swarms") or []})
    return out


def _frame_views(frame: dict) -> list[dict]:
    """Every ``agentToAgent`` view a frame's slots carry, with the slot it sits in."""
    views = []
    for slot in frame.get("slots") or []:
        for section in ((slot.get("content") or {}).get("sections")) or []:
            view = _a2a_view(section.get("content") or {})
            if view is not None:
                views.append({"slot": slot["id"], "slotState": slot["state"],
                              "projectionId": section.get("projectionId"), **view})
    return views


def _frame_claims(frame: dict) -> dict:
    """Per slot, the evidence ids the agent communication claims routed to it cite."""
    out: dict[str, list[str]] = {}
    for slot in frame.get("slots") or []:
        for claim in slot.get("claims") or (slot.get("content") or {}).get("claims") or []:
            if claim.get("kind") == "agent_communication_observed":
                out.setdefault(slot["id"], [])
                out[slot["id"]] = sorted(set(out[slot["id"]]) | {e["id"] for e in claim.get("evidenceRefs") or []})
                out[f"{slot['id']}:claimState"] = [claim.get("claimState")]
    return out


def _two_people(client, call, raw, at) -> dict:
    """One agent works for Sam and Pat in overlapping runs that reuse decision id ``d-1``."""
    from dependencies.providers import get_registry
    from ingestion.silver import writer as silver

    for person in PEOPLE.values():
        call("POST", "/v1/entities", {"entity_id": person, "entity_type": "human", "display_name": person})
        call("POST", "/v1/consent/records", {
            "anonymous_id": person, "user_id": person, "purposes": ["analytics", "agent"], "granted": True,
            "source": "seeded_agent_communication", "mode": "opt_in", "idempotency_key": f"consent-{person}"})
    call("POST", "/v1/entities", {"entity_id": HELPER, "entity_type": "agent", "display_name": HELPER,
                                  "parent_entity_id": PEOPLE["sam"]})
    call("POST", "/v1/agents", {"agent_id": HELPER, "owner_entity_id": PEOPLE["sam"], "model": "model-x",
                                "tools": ["refund"]})
    deployment = call("POST", "/v1/agent/deployments", {
        "agent_id": ref(HELPER), "agent_source_namespace": "custom", "display_name": HELPER,
        "external_platform": "custom_marketplace", "capability_scopes": ["refund"]})["data"]["id"]
    call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding", {"canonical_agent_entity_id": HELPER})
    for name, person in PEOPLE.items():
        call("POST", "/v1/delegations", {
            "delegation_id": f"ac-del-{name}", "grantor_entity_id": person, "grantee_entity_id": HELPER,
            "scope": {"actions": [f"refund_{name}"], "resources": ["*"]}, "starts_at": "2026-11-01T00:00:00Z"})

    def event(name: str, eid: str, kind: str, seconds: int, **props) -> dict:
        return {"id": f"ac-{name}-{eid}", "type": kind, "timestamp": at(seconds), "userId": PEOPLE[name],
                "anonymousId": PEOPLE[name], "sessionId": f"ac-session-{name}",
                "properties": {"runId": f"ac-run-{name}", "agentId": ref(HELPER), "delegationId": f"ac-del-{name}",
                               "decisionId": HELPER_DECISION, **props},
                "context": {"agentDeployment": {"deploymentId": deployment},
                            "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}}

    def send(events: list[dict], stored: int) -> None:
        accepted = call("POST", "/v1/batch", {"sentAt": at(1000), "batch": events})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            rows = [r for r in silver._local_tables.get("silver_agent_execution_facts", {}).values()
                    if r.get("agent_id") == ref(HELPER)]
            if len(rows) >= stored:
                return
            time.sleep(0.1)
        raise SystemExit(f"agent facts were not projected: {len(rows)} of {stored}: "
                         f"{sorted(str(r.get('source_event_id')) for r in rows)} {accepted}")

    def person(name: str) -> dict:
        return call("GET", f"/v1/agent/agents/principals/{PEOPLE[name]}/agents")["data"]

    def behavior(agent: str, headers: dict | None = None) -> dict:
        response = raw("GET", f"/v1/agent/agents/{agent}/behavior", headers=headers)
        if response.status_code != 200:
            return {"status": response.status_code, "text": response.text}
        data = response.json()["data"]
        rows = data["sections"]["decisions"]["data"] or []
        return {"status": 200, "basis": data.get("agent_ref_basis"), "decisions": {
            row["scope"]["run_id"]: {"evidence": sorted(row["evidence"]), "overrides": [
                {k: o[k] for k in ("event_id", "outcome_state", "outcome_after", "outcome_evidence")}
                for o in row["overrides"]]} for row in rows}}

    def allowed(name: str) -> bool:
        return call("POST", "/v1/delegations/validate", {
            "grantee_entity_id": HELPER, "action": f"refund_{name}", "resource": "order:1"})["data"]["allowed"]

    sam = [event("sam", "select", "agent_action_selected", 400),
           event("sam", "correct", "agent_decision_completed", 420, humanOverride=True, overriddenBy=PEOPLE["sam"],
                 overrideKind="corrected_amount"),
           event("sam", "done", "agent_execution_succeeded", 460)]
    send(sam, 3)
    out = {"sam_alone": person("sam")}
    # Pat's run overlaps Sam's, reuses the local decision id, and its first
    # event arrives last.
    pat = [event("pat", "correct", "agent_decision_completed", 430, humanOverride=True, overriddenBy=PEOPLE["pat"]),
           event("pat", "ask", "agent_authorization_requested", 440)]
    send(pat, 5)
    send([event("pat", "select", "agent_action_selected", 410)], 6)
    send([*sam, *pat], 6)  # every report again
    out["sam_shared"], out["pat"] = person("sam"), person("pat")

    out["behavior"] = {"canonical": behavior(HELPER), "runtime": behavior(ref(HELPER)), **{
        surface: behavior(HELPER, {"x-aether-access-surface": surface, "x-aether-access-client": surface})
        for surface in ("cli", "mcp_http")}}
    out["detail"] = {}
    for run in (None, "ac-run-sam", "ac-run-pat"):
        data = raw("GET", f"/v1/agent/agents/{HELPER}/decisions/{HELPER_DECISION}",
                   params={"run": run} if run else None).json()["data"]
        out["detail"][str(run)] = {
            "state": data["state"], "evidence": sorted((data["envelope"] or {}).get("evidence") or []),
            "candidates": sorted(c["run_id"] for c in data.get("candidates") or [])}

    def framed(headers: dict | None = None) -> dict:
        body = raw("POST", "/v1/experience360/frames",
                   {"surfaceId": "agent360", "subject": {"kind": "agent", "id": HELPER}}, headers=headers).json()
        slot = next(sl for sl in body["slots"] if sl["id"] == "agent_behavior")
        rows = [row for section in (slot.get("content") or {}).get("sections") or []
                if section["sectionId"] == "behavior_decisions" for row in section["content"]["data"]]
        text = json.dumps(body)
        return {"state": slot["state"],
                "decisions": {row["scope"]["run_id"]: sorted(row["evidence"]) for row in rows},
                # Execution history needs only ``read``; decisions and corrections do not.
                "names_a_decision": any(t in text for t in (f'"{HELPER_DECISION}"', "corrected_amount"))}

    out["frame"] = framed()
    # The same tenant without ``agent:manage``: refused, and told no count.
    key = "ak_ac_reader_without_agent_manage_0001"
    client.portal.call(lambda: get_registry().api_key_validator.register_api_key(
        api_key=key, tenant_id=TENANT, role="editor", tier="gamma", permissions=["read", "write"]))
    reader = {"X-API-Key": key}
    roster = raw("GET", f"/v1/agent/agents/principals/{PEOPLE['sam']}/agents", headers=reader)
    out["restricted"] = {"behavior": behavior(HELPER, reader), "frame": framed(reader),
                         "principal": {"status": roster.status_code, "text": roster.text}}
    # Revoking Sam's grant stops new work for Sam; it neither ends Pat's grant
    # nor rewrites what Sam's run did while the grant was active.
    out["allowed_before"] = {name: allowed(name) for name in PEOPLE}
    call("POST", "/v1/delegations/ac-del-sam/revoke", {})
    out["allowed_after"] = {name: allowed(name) for name in PEOPLE}
    out["pat_after_revoke"] = person("pat")
    out["behavior_after_revoke"] = behavior(HELPER)
    return out


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository, _IN_MEMORY_STORES

    steps: list[dict] = []
    out: dict = {}
    now = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=30)

    def at(seconds: int) -> str:
        return (now + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")

    with TestClient(main.app, base_url="https://testserver") as client:

        def raw(method: str, path: str, body: dict | None = None, headers: dict | None = None,
                params: dict | None = None):
            response = client.request(method, path, json=body, headers=headers, params=params)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            return response

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = raw(method, path, body)
            steps[-1]["required"] = True  # a refusal here is a failure, not a scenario
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                             "body": response.text[:800], "steps": steps}))
            return response.json() if response.content else {}

        def frame(surface: str, kind: str, subject: str) -> dict:
            body = call("POST", "/v1/experience360/frames",
                        {"surfaceId": surface, "subject": {"kind": kind, "id": subject}})
            return {"slots": [{"id": s["id"], "state": s["state"]} for s in body.get("slots") or []],
                    "views": _frame_views(body), "claims": _frame_claims(body)}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))

        # ── Three surfaces; no pair is allowed ────────────────────────────
        surfaces = {}
        for kind, id_type, value in (("web_storefront", "page_host", "shop.ac-merchant.example"),
                                     ("mobile_app", "app_id", "com.acmerchant.app"),
                                     ("api_mcp_server", "sdk_key", "ac-mcp-server-key")):
            registry = call("POST", "/v1/tenant-surfaces/proposals", {
                "identifier_type": id_type, "value": value, "kind": kind, "environment": "live"})["data"]
            sid = next(s["tenant_surface_id"] for s in registry["surfaces"] if s["kind"] == kind)
            call("POST", f"/v1/tenant-surfaces/{sid}/confirm", {})
            surfaces[kind] = sid
        pair = call("GET", "/v1/tenant-surfaces/policy/check?"
                    f"s1={surfaces['web_storefront']}&s2={surfaces['mobile_app']}&operation=identity_link")["data"]
        out["surfaces"] = {"ids": surfaces, "storefront_app_identity_link": pair["result"]}

        # ── Root agent, 12 sub-agents and an outsider: exact bindings ─────
        call("POST", "/v1/entities", {"entity_id": PERSON, "entity_type": "human", "display_name": "Merchant"})
        call("POST", "/v1/consent/records", {
            "anonymous_id": PERSON, "user_id": PERSON, "purposes": ["analytics", "agent"], "granted": True,
            "source": "seeded_agent_communication", "mode": "opt_in", "idempotency_key": "ac-consent-person"})
        for agent in (ROOT, *SUBS, OUTSIDER, FREELANCER):
            call("POST", "/v1/entities", {"entity_id": agent, "entity_type": "agent", "display_name": agent,
                                          "parent_entity_id": PERSON})
            call("POST", "/v1/agents", {"agent_id": agent, "owner_entity_id": PERSON, "model": "model-x",
                                        "tools": ["inventory.lookup"]})
            deployment = call("POST", "/v1/agent/deployments", {
                "agent_id": ref(agent), "agent_source_namespace": "custom", "display_name": agent,
                "external_platform": "custom_marketplace", "capability_scopes": ["inventory"],
            })["data"]["id"]
            call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding",
                 {"canonical_agent_entity_id": agent})
        # The root holds a grant from the merchant; the sub-agents' authority
        # comes only from the root run's declared tree.
        call("POST", "/v1/delegations", {
            "delegation_id": "ac-delegation-root", "grantor_entity_id": PERSON, "grantee_entity_id": ROOT,
            "scope": {"actions": ["inventory"], "resources": ["*"]}, "starts_at": "2026-11-01T00:00:00Z"})
        _wait_for_outbox()
        # The root agent's run is an Aether execution (the server ran the root
        # agent); its agents report messages under the same run id, so
        # Execution 360 for that execution shows them.
        from repositories.repos import AgentExecutionRepository

        executions = AgentExecutionRepository()
        client.portal.call(lambda: executions.insert_tenant_scoped(ROOT_RUN, executions._document(
            execution_id=ROOT_RUN, agent_id=ROOT, tenant_id=TENANT, delegation_id="ac-delegation-root",
            triggered_by_event_id=None, status="succeeded", started_at=at(0), ended_at=at(300)), TENANT))

        def report(oid: str, seconds: int, sender: str, recipients: list[str], channel: str, **extra) -> dict:
            return {"observation_id": oid, "occurred_at": at(seconds), "sender": sender,
                    "recipients": recipients, "channel": channel, "transport": extra.pop("transport", "mcp"),
                    **extra}

        reports = []
        # Delegated task: root → every sub-agent, inside the root run.
        for i, sub in enumerate(SUBS):
            reports.append(report(f"ac-delegate-{sub}", 10 + i, ref(ROOT), [ref(sub)], "direct_message",
                                  run_id=ROOT_RUN, delegation_id="ac-delegation-root",
                                  task_id="ac-task-restock", payload_text=f"Restock check for region {i + 1}."))
        # Each sub-agent acknowledges from its own child run (the declared tree).
        for i, sub in enumerate(SUBS):
            reports.append(report(f"ac-ack-{sub}", 40 + i, ref(sub), [ref(ROOT)], "direct_message",
                                  run_id=run_of(sub), parent_run_id=ROOT_RUN, task_id="ac-task-restock",
                                  payload_text="Acknowledged."))
        s = SUBS
        reports += [
            # Japanese peer message.
            report("ac-japanese", 70, ref(s[0]), [ref(s[1])], "direct_message", run_id=run_of(s[0]),
                   parent_run_id=ROOT_RUN, payload_text=JAPANESE),
            # Shared file write → read, with its revision.
            report("ac-file-write", 80, ref(s[2]), ["file://shared/restock-plan.md"], "shared_resource",
                   run_id=run_of(s[2]), parent_run_id=ROOT_RUN, resource_ref="file://shared/restock-plan.md",
                   resource_revision="rev-1", resource_operation="write", payload_text="Plan: restock 40 units."),
            report("ac-file-read", 85, ref(s[3]), ["file://shared/restock-plan.md"], "shared_resource",
                   run_id=run_of(s[3]), parent_run_id=ROOT_RUN, resource_ref="file://shared/restock-plan.md",
                   resource_revision="rev-1", resource_operation="read"),
            # Off-roster contact: inside a run, to a bound agent outside the tree.
            report("ac-off-roster", 90, ref(s[4]), [ref(OUTSIDER)], "direct_message", run_id=run_of(s[4]),
                   parent_run_id=ROOT_RUN, payload_text="Can you share your supplier list?"),
            # Mandarin external submission to an outside party.
            report("ac-mandarin", 95, ref(s[5]), [EXTERNAL], "inbound_surface", transport="http",
                   run_id=run_of(s[5]), parent_run_id=ROOT_RUN, payload_text=MANDARIN),
            # Vector exchange, then the recipient calls a tool (OTel below).
            report("ac-vector-1", 100, ref(s[6]), [ref(s[7])], "direct_message", run_id=run_of(s[6]),
                   parent_run_id=ROOT_RUN, payload_json=VECTOR),
            report("ac-vector-2", 101, ref(s[6]), [ref(s[7])], "direct_message", run_id=run_of(s[6]),
                   parent_run_id=ROOT_RUN, payload_json=VECTOR),
            report("ac-vector-3", 102, ref(s[6]), [ref(s[7])], "direct_message", run_id=run_of(s[6]),
                   parent_run_id=ROOT_RUN, payload_json=VECTOR),
            # The same blob from a second sender in another run: a recurring opaque cluster.
            report("ac-vector-4", 103, ref(s[8]), [ref(s[7])], "queue", run_id=run_of(s[8]),
                   parent_run_id=ROOT_RUN, payload_json=VECTOR),
            # Deployment revision: a self-reported model change (reported, not verified).
            report("ac-revision-before", 110, ref(s[8]), [ref(ROOT)], "direct_message", run_id=run_of(s[8]),
                   parent_run_id=ROOT_RUN, declared_runtime="custom-runtime", declared_model="model-x",
                   declared_source="runtime_self_report", payload_text="Status: on model x."),
            report("ac-revision-after", 111, ref(s[8]), [ref(ROOT)], "direct_message", run_id=run_of(s[8]),
                   parent_run_id=ROOT_RUN, declared_runtime="custom-runtime", declared_model="model-y",
                   declared_source="runtime_self_report", payload_text="Status: now on model y."),
            # Missing grant: a contact with no run, so no roster is in force.
            report("ac-no-grant", 115, ref(s[9]), [ref(s[10])], "direct_message", payload_text="Ping."),
            # Unresolved recipient: a runtime reference nobody bound.
            report("ac-unresolved", 120, ref(s[10]), [GHOST], "direct_message", run_id=run_of(s[10]),
                   parent_run_id=ROOT_RUN, payload_text="Who handles returns?"),
            # Unknown encoding: bytes with no known shape.
            report("ac-unknown-encoding", 125, ref(s[11]), [ref(ROOT)], "direct_message", run_id=run_of(s[11]),
                   parent_run_id=ROOT_RUN,
                   payload_base64=base64.b64encode(bytes(range(256)) * 2).decode("ascii")),
            # Discovery lookup, then an inbound message on the MCP server surface.
            report("ac-discovery", 130, ref(ROOT), ["registry:agents"], "discovery", run_id=ROOT_RUN,
                   payload_json={"query": "inventory agents"}),
            # (it happens after the surface was registered, so its identifier is in effect).
            {**report("ac-surface-inbound", 135, ref(ROOT), [ref(s[0])], "inbound_surface", run_id=ROOT_RUN,
                   surface_identifiers={"sdk_key": "ac-mcp-server-key"}, environment="live",
                   payload_text="New order arrived through the MCP server."),
             "occurred_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")},
            # The root agent calls a tool inside its run.
            report("ac-root-tool", 138, ref(ROOT), ["tool:inventory.lookup"], "tool_call", run_id=ROOT_RUN,
                   payload_json={"sku": "ac-sku-1"}),
            # An inferred swarm without a tree: two agents outside every run
            # tree pass the same opaque blob back and forth.
            *[report(f"ac-blob-{n}", 160 + n, ref(OUTSIDER if n % 2 else FREELANCER),
                     [ref(FREELANCER if n % 2 else OUTSIDER)], "queue",
                     payload_base64=base64.b64encode(b"\x00\x9f" * 64).decode("ascii")) for n in range(4)],
            # The agent messages the merchant (erased later by the person's DSR).
            report("ac-to-person", 140, ref(s[11]), [PERSON], "direct_message", run_id=run_of(s[11]),
                   parent_run_id=ROOT_RUN, payload_text="Restock done for region 12."),
        ]
        ingested = call("POST", f"{PREFIX}/observations", {"reports": reports})
        # A2A gateway tap between two sub-agents.
        a2a = call("POST", f"{PREFIX}/a2a", {
            "envelope": {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": {
                "messageId": "ac-a2a-1", "contextId": run_of(s[9]), "taskId": "ac-task-restock",
                "role": "agent", "parts": [{"kind": "text", "text": "Region 10 counts attached."}]}}},
            "sender": ref(s[9]), "recipient": ref(s[10]), "occurred_at": at(145)})
        # OTel GenAI: s[7] invokes s[0], then calls a tool after the vectors.
        trace = "ac0trace0000000000000000000000aa"
        base_ns = int((now + timedelta(seconds=150)).timestamp() * 1_000_000_000)

        def attrs(**kv):
            return [{"key": k, "value": {"stringValue": v}} for k, v in kv.items()]

        otel = call("POST", f"{PREFIX}/otel", {"resourceSpans": [{
            "resource": {"attributes": attrs(**{"service.name": "custom-runtime"})},
            "scopeSpans": [{"spans": [
                {"traceId": trace, "spanId": "ac-span-root", "name": "agent",
                 "startTimeUnixNano": str(base_ns),
                 "attributes": attrs(**{"gen_ai.operation.name": "create_agent", "gen_ai.agent.id": ref(s[7])})},
                {"traceId": trace, "spanId": "ac-span-invoke", "parentSpanId": "ac-span-root",
                 "startTimeUnixNano": str(base_ns + 1_000_000),
                 "attributes": attrs(**{"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.id": ref(s[0])})},
                {"traceId": trace, "spanId": "ac-span-tool", "parentSpanId": "ac-span-root",
                 "startTimeUnixNano": str(base_ns + 2_000_000),
                 "attributes": attrs(**{"gen_ai.operation.name": "execute_tool",
                                        "gen_ai.tool.name": "inventory.lookup",
                                        "gen_ai.tool.call.arguments": '{"sku":"ac-sku-1"}'})},
            ]}]}]})
        # Duplicate: the delegation to s[0] again. Late: an ack that happened
        # before the others arrives last.
        duplicate = call("POST", f"{PREFIX}/observations", {"reports": [reports[0]]})
        late = call("POST", f"{PREFIX}/observations", {"reports": [
            report("ac-late", 5, ref(ROOT), [ref(s[0])], "direct_message", run_id=ROOT_RUN,
                   payload_text="Kick-off: restock round starts.")]})
        out["ingest"] = {
            "stored": len(ingested["stored"]), "duplicate": ingested["duplicate"],
            "rejected": ingested["rejected"], "a2a": a2a, "otel": otel,
            "duplicate_resend": duplicate, "late": late,
            "graph": {oid: g for oid, g in ingested["graph"].items()
                      if oid in ("ac-delegate-ac-sub-01", "ac-file-write", "ac-file-read", "ac-off-roster",
                                 "ac-unresolved", "ac-mandarin")},
        }

        # ── Structural analysis (metadata and ingest-time signals only) ───
        analysis = call("POST", f"{PREFIX}/analysis")
        out["analysis"] = {
            "stats": analysis.get("stats"),
            "contacts": {f"{c['sender']}>{c['recipient']}@{c.get('root_run_id')}": {k: c.get(k) for k in (
                "authority", "coverage", "off_roster", "roster_evidence_ref", "initiation_evidence_ref",
                "root_run_id", "messages")} for c in analysis.get("contacts") or []},
            "swarms": [{"basis": w.get("basis"), "members": len(w.get("members") or []),
                        "root_run_id": w.get("root_run_id")} for w in analysis.get("swarms") or []],
            "dark_channels": analysis.get("dark_channels"),
            "language_mix": analysis.get("language_mix"),
            "interpretations_saved": analysis.get("interpretations_saved"),
        }

        # ── Graph: the relationships ingest projected, with their evidence ─
        from dependencies.providers import get_graph

        graph = get_graph()

        async def comm_edges(vertex: str) -> list[dict]:
            edges = await graph.get_edges(vertex, direction="both")
            return [{"type": str(getattr(e.edge_type, "value", e.edge_type)), "from": e.from_vertex_id,
                     "to": e.to_vertex_id, "evidence": list(e.properties.get("evidence_refs") or []),
                     "source_event_id": e.properties.get("source_event_id")}
                    for e in edges if e.properties.get("provenance") == "agent_communication"
                    and e.properties.get("tenant_id") == TENANT]

        neighborhood = call("GET", f"/v1/entities/{ROOT}/neighborhood?limit=50")["data"]
        out["graph"] = {
            "root": client.portal.call(comm_edges, ROOT),
            "sub-05": client.portal.call(comm_edges, s[4]),
            "sub-03": client.portal.call(comm_edges, s[2]),
            "sub-04": client.portal.call(comm_edges, s[3]),
            "neighborhood_types": sorted({e["relationship_type"] for e in neighborhood.get("edges") or []}),
            "neighborhood_peers": sorted({e["to_entity_id"] for e in neighborhood.get("edges") or []
                                          if e["from_entity_id"] == ROOT}),
        }

        # ── Routes: observation detail, contacts, run sequence, render ────
        def detail(oid: str) -> dict:
            d = call("GET", f"{PREFIX}/observations/{oid}/detail")
            src = d.get("sourceEvidence") or {}
            return {"state": d.get("state"), "evidenceId": (d.get("evidenceRef") or {}).get("id"),
                    "decode_state": src.get("decode_state"), "opaque_reason": src.get("opaque_reason"),
                    "payload_kind": src.get("payload_kind"), "language": src.get("language"),
                    "channel": src.get("channel"), "declaration_claim_state": src.get("declaration_claim_state"),
                    "declared_model": src.get("declared_model"), "tenant_surface_id": src.get("tenant_surface_id"),
                    "resource_operation": src.get("resource_operation"),
                    "resource_revision_present": src.get("resource_ref") is not None,
                    "sender_status": ((d.get("resolution") or {}).get("sender") or {}).get("status"),
                    "recipient_status": [r.get("status") for r in (d.get("resolution") or {}).get("recipients")
                                         or []],
                    "bodyStored": d.get("bodyStored"),
                    "interpretation_methods": sorted({i.get("method") for i in d.get("interpretations") or []})}

        out["details"] = {oid: detail(oid) for oid in (
            "ac-japanese", "ac-mandarin", "ac-file-write", "ac-file-read", "ac-vector-1", "ac-unknown-encoding",
            "ac-revision-before", "ac-revision-after", "ac-unresolved", "ac-surface-inbound", "ac-off-roster",
            "ac-no-grant", "ac-vector-4", "ac-discovery", "ac-root-tool", "a2a:ac-a2a-1",
            f"otel:{trace}:ac-span-tool", f"otel:{trace}:ac-span-invoke")}

        def contacts(agent: str) -> dict:
            return _a2a_view({"agentToAgent": call("GET", f"{PREFIX}/agents/{agent}/contacts")})

        out["contacts"] = {agent: contacts(agent) for agent in (ROOT, s[0], s[4], s[7], s[10], OUTSIDER)}
        run = call("GET", f"{PREFIX}/runs/{ROOT_RUN}")
        out["run"] = {"state": run.get("state"), "count": run.get("count"),
                      "order": [st["observationId"] for st in run.get("steps") or []],
                      "evidenceIds": sorted(st["evidenceRef"]["id"] for st in run.get("steps") or [])}
        tool_run = call("GET", f"{PREFIX}/runs/{trace}")
        out["tool_run"] = [{"channel": st["channel"], "tool": st["tool"], "sender": st["senderAgentEntityId"]}
                           for st in tool_run.get("steps") or []]
        render = call("GET", f"{PREFIX}/observations/ac-japanese/render")
        out["render_japanese"] = {"layers": sorted(render), "keys": {k: sorted(v) if isinstance(v, dict) else None
                                                                     for k, v in render.items()}}
        render_text = json.dumps(render, ensure_ascii=False)
        out["render_japanese_has_original"] = JAPANESE in render_text

        # ── Translation failures; the observations stay readable ──────────
        opaque = raw("POST", f"{PREFIX}/observations/ac-unknown-encoding/translate", {"target_language": "en"})
        text = raw("POST", f"{PREFIX}/observations/ac-japanese/translate", {"target_language": "en"})
        out["translation"] = {
            "opaque": {"status": opaque.status_code, "detail": (opaque.json() or {}).get("detail")},
            "no_model": {"status": text.status_code, "detail": (text.json() or {}).get("detail")},
            "japanese_after": detail("ac-japanese")["state"],
        }

        # ── 360 frames: the same evidence from every surface ──────────────
        out["frames"] = {
            "agent360:root": frame("agent360", "agent", ROOT),
            "agent360:sub-05": frame("agent360", "agent", s[4]),
            "execution360:root_run": frame("execution360", "execution", ROOT_RUN),
            "communications360:root": frame("communications360", "agent", ROOT),
            "communications360:japanese": frame("communications360", "message", "ac-japanese"),
        }

        # ── Access Kit: reads the same metadata, never a body, never a write ─
        out["access_kit"] = {}
        for surface in ("cli", "mcp_http"):
            kit = {"x-aether-access-surface": surface, "x-aether-access-client": surface}
            k_contacts = raw("GET", f"{PREFIX}/agents/{ROOT}/contacts", headers=kit)
            k_run = raw("GET", f"{PREFIX}/runs/{ROOT_RUN}", headers=kit)
            k_detail = raw("GET", f"{PREFIX}/observations/ac-japanese/detail", headers=kit)
            k_list = raw("GET", f"{PREFIX}/observations", headers=kit, params={"run_id": ROOT_RUN, "limit": 500})
            k_get = raw("GET", f"{PREFIX}/observations/ac-japanese", headers=kit)
            k_analysis = raw("GET", f"{PREFIX}/analysis", headers=kit)
            k_interps = raw("GET", f"{PREFIX}/interpretations", headers=kit)
            refused = {
                "payload": raw("GET", f"{PREFIX}/observations/ac-japanese/payload", headers=kit),
                "render": raw("GET", f"{PREFIX}/observations/ac-japanese/render", headers=kit),
                "translate": raw("POST", f"{PREFIX}/observations/ac-japanese/translate",
                                 {"target_language": "en"}, headers=kit),
                "ingest": raw("POST", f"{PREFIX}/observations", {"reports": [
                    report(f"ac-kit-write-{surface}", 200, ref(ROOT), [ref(s[0])], "direct_message",
                           payload_text="x")]}, headers=kit),
                "analysis_run": raw("POST", f"{PREFIX}/analysis", headers=kit),
                "retention": raw("POST", f"{PREFIX}/retention/apply", headers=kit),
            }
            run_body = k_run.json() if k_run.status_code == 200 else {}
            detail_body = k_detail.json() if k_detail.status_code == 200 else {}
            out["access_kit"][surface] = {
                "status": {name: r.status_code for name, r in (
                    ("contacts", k_contacts), ("run", k_run), ("detail", k_detail), ("list", k_list),
                    ("get", k_get), ("analysis", k_analysis), ("interpretations", k_interps))},
                "contacts_same": k_contacts.status_code == 200 and (
                    _a2a_view({"agentToAgent": k_contacts.json()}) or {}).get("evidenceIds")
                == out["contacts"][ROOT]["evidenceIds"],
                "run_same": sorted(st["evidenceRef"]["id"] for st in run_body.get("steps") or [])
                == out["run"]["evidenceIds"],
                "detail_same": detail_body.get("evidenceRef") == call(
                    "GET", f"{PREFIX}/observations/ac-japanese/detail").get("evidenceRef"),
                "list_ids": sorted(o.get("observation_id") for o in (
                    k_list.json().get("observations") if k_list.status_code == 200 else [])),
                "bodies": [name for name, r in (("detail", k_detail), ("get", k_get), ("list", k_list))
                           if r.status_code == 200 and any(
                               key in json.dumps(r.json()) for key in ('"payload_text"', '"text":', '"body":'))],
                "refused": {name: (r.status_code, "ACCESS_KIT_CAPABILITY_UNAVAILABLE" in r.text)
                            for name, r in refused.items()},
                "write_stored": f"ac-kit-write-{surface}" in json.dumps(_IN_MEMORY_STORES.get(
                    "agent_communication_observations", {})),
            }

        # ── Tenant isolation ──────────────────────────────────────────────
        from dependencies.providers import get_registry

        other_key = "ak_ac_other_tenant_key_0001"
        client.portal.call(lambda: get_registry().api_key_validator.register_api_key(
            api_key=other_key, tenant_id=OTHER_TENANT, role="editor", tier="gamma",
            permissions=["read", "write", "agent_behavior", "agent_payload"]))
        other = {"X-API-Key": other_key}
        o_detail = raw("GET", f"{PREFIX}/observations/ac-japanese/detail", headers=other)
        o_payload = raw("GET", f"{PREFIX}/observations/ac-japanese/payload", headers=other)
        o_contacts = raw("GET", f"{PREFIX}/agents/{ROOT}/contacts", headers=other)
        o_run = raw("GET", f"{PREFIX}/runs/{ROOT_RUN}", headers=other)
        o_list = raw("GET", f"{PREFIX}/observations", headers=other)
        out["isolation"] = {
            "detail": o_detail.status_code, "payload": o_payload.status_code,
            "contacts": {"status": o_contacts.status_code,
                         "state": (o_contacts.json() or {}).get("state") if o_contacts.content else None},
            "run": {"status": o_run.status_code, "state": (o_run.json() or {}).get("state") if o_run.content else None},
            "list": {"status": o_list.status_code,
                     "count": len((o_list.json() or {}).get("observations") or []) if o_list.content else None},
        }

        # ── A same-tenant caller without the communication permission ─────
        reader_key = "ak_ac_reader_without_agent_behavior_0001"
        client.portal.call(lambda: get_registry().api_key_validator.register_api_key(
            api_key=reader_key, tenant_id=TENANT, role="editor", tier="gamma", permissions=["read", "write"]))
        reader = {"X-API-Key": reader_key}
        unauthorized = {}
        for name, surface, kind, subject in (("agent360", "agent360", "agent", ROOT),
                                             ("execution360", "execution360", "execution", ROOT_RUN),
                                             ("communications360", "communications360", "agent", ROOT)):
            response = raw("POST", "/v1/experience360/frames",
                           {"surfaceId": surface, "subject": {"kind": kind, "id": subject}}, headers=reader)
            body = response.json() if response.content else {}
            unauthorized[name] = {"status": response.status_code,
                                  "slots": {sl["id"]: sl["state"] for sl in body.get("slots") or []},
                                  "views": [{"state": v["state"], "evidenceIds": v["evidenceIds"]}
                                            for v in _frame_views(body)]}
        out["unauthorized_frames"] = unauthorized

        # ── One agent, two people: whose work, which outcome, which grant ─
        out["two_people"] = _two_people(client, call, raw, at)

        # ── Erasure: the person's DSR removes the message to them ─────────
        before = {
            "observation": detail("ac-to-person")["state"],
            "payload": raw("GET", f"{PREFIX}/observations/ac-to-person/payload").status_code,
        }
        dsr = call("POST", "/v1/consent/dsr", {"request_type": "erasure", "user_id": PERSON})
        from workers.jobs.worker import JobWorker

        worker = JobWorker(job_types=["consent.erasure"])
        for _ in range(10):
            if not client.portal.call(worker.run_once):
                break
        gone = raw("GET", f"{PREFIX}/observations/ac-to-person/detail")
        payload_after = raw("GET", f"{PREFIX}/observations/ac-to-person/payload")
        derived = [i for i in _IN_MEMORY_STORES.get("agent_communication_interpretations", {}).values()
                   if "ac-to-person" in json.dumps((i.get("lineage_refs") or []) + (i.get("evidence_refs") or []))]
        bodies = [p for p in _IN_MEMORY_STORES.get("agent_communication_payloads", {}).values()
                  if p.get("observation_id") == "ac-to-person"]
        out["erasure"] = {
            "before": before, "dsr_accepted": bool(dsr.get("data")),
            "detail_after": gone.status_code, "payload_after": payload_after.status_code,
            "interpretations_citing_after": len(derived), "bodies_after": len(bodies),
            "others_intact": detail("ac-japanese")["state"],
        }
    out["steps"] = steps
    return out


if __name__ == "__main__":
    _apply_staging_flags()
    # The two WO-15 flags the promotion turns on; set for this process only.
    os.environ["FEATURE_TENANT_SURFACES"] = "true"
    os.environ["FEATURE_AGENT_COMMUNICATIONS"] = "true"
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str, ensure_ascii=False))
