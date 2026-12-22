"""Seeded WO-13 certified chains, driven only through public routes.

Run as a script. It boots ``main.app`` with the staging release flags on local
in-memory storage and walks the three chains decision 6 of the v4 plan names,
each centred on one person:

1. **Claude → wallet → Hyperliquid.** The person proves control of a wallet by
   signing a server-issued challenge (``/v1/identity/verification/wallet``) and
   links it to Hyperliquid (``/v1/derivatives/account-links/wallet``). Their
   Claude agent registers a task and reports the order tool call through
   Aether's MCP endpoint; the Hyperliquid fill for that wallet names the same
   transaction hash.
2. **Claude → wallet → Polymarket.** The same wallet, linked to Polymarket; the
   agent's trade tool call and the Polymarket trade name one transaction.
3. **Shopping agent → Shopify / Stripe.** A second agent of the same person
   registers a task; the Shopify order carries the correlation token in a note
   attribute and the Stripe PaymentIntent in its metadata.

Both agents are canonical Agent entities owned by the person, bound to the
runtime reference they report from, under a delegation from the person, which
each task cites: that is what ties the task to the person. The
tenant then reads the timeline route and each task's chain, and reads Profile
360 for the person and Agent 360 for each agent. Both carry the timeline as
their own ``agent_timeline`` section: the person's frame shows it in the
``agent_delegations`` slot across both agents, and each agent's frame shows it
in ``actor_attribution`` filtered to that agent, citing each proven row as
evidence. Each agent's frame also reads its behavior, and Claude's frame its
risk, under the runtime reference the tenant admin bound to it: Claude reports
six failed tool calls, the behavior pass raises a risk signal under the runtime
reference, and the binding carries it to the canonical agent's assessment.

Prints one JSON document; ``test_seeded_certified_chains_journey.py`` asserts
it. The wallet key below is a fixed throwaway key made for this seeded run; it
holds nothing and is never used against a network.
"""

from __future__ import annotations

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

PERSON = "cc-person-1"
CLAUDE, CLAUDE_PLATFORM, CLAUDE_REF = "cc-claude-trader", "anthropic_claude", "cc-claude-trader-src"
SHOPPER, SHOPPER_PLATFORM, SHOPPER_REF = "cc-shopping-agent", "custom", "cc-shopping-agent-src"
CHAIN = "eip155:1"
STORE = "cc-store.myshopify.com"
PREFIX = "/v1/observability/agent/correlation"
# A fixed correlation signing key for this seeded process only (the release
# environment supplies its own through AGENT_CORRELATION_TOKEN_KEYS).
FAILED_TOOL_CALLS = 6
SEEDED_TOKEN_KEY = "seed1:" + "c2VlZGVkLWNlcnRpZmllZC1jaGFpbnMta2V5LTAwMDE"


def _tx(label: str) -> str:
    return "0x" + hashlib.sha256(f"cc-seeded:{label}".encode()).hexdigest()


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") == "published" for row in outbox.values()):
            return
        time.sleep(0.25)


def _timeline_view(section: dict) -> dict:
    content = section.get("content") or {}
    return {"projectionId": section.get("projectionId"), "state": section.get("state"),
            "agents": sorted({r.get("agent_entity_id") for r in content.get("rows") or []
                              if r.get("link") == "proven"} - {None}),
            "proven": sum(1 for r in content.get("rows") or [] if r.get("link") == "proven"),
            "evidence": len(content.get("evidence") or [])}


def _slots(frame: dict) -> list[dict]:
    """Each slot's state and reasons, plus the agent timeline sections it shows."""
    slots = []
    for s in frame["slots"]:
        sections = ((s.get("content") or {}).get("sections")) or []
        slots.append({
            "id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", []),
            "sections": sorted(f"{x.get('projectionId')}.{x.get('sectionId')}" for x in sections),
            "agentTimeline": [_timeline_view(x) for x in sections
                              if x.get("sectionId") == "agent_timeline"],
            "claimKinds": sorted({c.get("kind") for c in (s.get("content") or {}).get("claims") or []}),
        })
    return slots


def _journey() -> dict:
    from eth_account import Account
    from eth_account.messages import encode_defunct
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    wallet = Account.from_key(hashlib.sha256(b"aether-seeded-certified-chains").digest())
    steps: list[dict] = []
    out: dict = {"wallet": wallet.address.lower()}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                             "body": response.text[:800], "steps": steps}))
            return response.json() if response.content else {}

        def mcp(name: str, arguments: dict) -> dict:
            reply = call("POST", f"{PREFIX}/mcp", {
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": arguments}})
            result = reply.get("result") or {}
            if result.get("isError") is not False:
                raise SystemExit(json.dumps({"failed_step": f"mcp {name}", "reply": reply, "steps": steps}))
            return result["structuredContent"]

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        # The person consents (the analytics receipt is the identity-linking
        # purpose); the wallet proof is made for the tenant's own subject id.
        consent = call("POST", "/v1/consent/records", {
            "anonymous_id": PERSON, "user_id": PERSON, "purposes": ["analytics", "agent", "commerce"],
            "granted": True, "source": "seeded_certified_chains", "mode": "opt_in",
            "idempotency_key": "cc-consent-1"})

        call("POST", "/v1/entities", {"entity_id": PERSON, "entity_type": "human", "display_name": "Person"})
        # Analytics consent for each canonical agent: Agent 360 reads an
        # agent's Risk360 assessment only under a current receipt for it.
        for agent in (CLAUDE, SHOPPER):
            call("POST", "/v1/consent/records", {
                "anonymous_id": agent, "user_id": agent, "purposes": ["analytics"],
                "granted": True, "source": "seeded_certified_chains", "mode": "opt_in",
                "idempotency_key": f"cc-consent-agent-{agent}"})
        deployments: dict[str, str] = {}
        for agent, platform, ref, tools in (
            (CLAUDE, CLAUDE_PLATFORM, CLAUDE_REF, ["hyperliquid.place_order", "polymarket.place_order"]),
            (SHOPPER, SHOPPER_PLATFORM, SHOPPER_REF, ["shopify.create_order", "stripe.charge"]),
        ):
            call("POST", "/v1/entities", {"entity_id": agent, "entity_type": "agent",
                                          "display_name": agent, "parent_entity_id": PERSON})
            call("POST", "/v1/agents", {"agent_id": agent, "owner_entity_id": PERSON, "model": "model-x",
                                        "tools": tools})
            deployment = call("POST", "/v1/agent/deployments", {
                "agent_id": ref, "agent_source_namespace": platform, "display_name": agent,
                "external_platform": "custom_marketplace", "capability_scopes": ["trade", "shop"],
            })["data"]["id"]
            deployments[agent] = deployment
            call("PUT", f"/v1/agent/deployments/{deployment}/identity-binding",
                 {"canonical_agent_entity_id": agent})
            call("POST", "/v1/delegations", {
                "delegation_id": f"cc-delegation-{agent}", "grantor_entity_id": PERSON,
                "grantee_entity_id": agent,
                "scope": {"actions": ["trade", "shop"], "resources": ["*"], "max_amount": "500"},
                "starts_at": "2026-11-01T00:00:00Z",
            })

        # The tenant's server reports the person and each agent's run through
        # the SDK intake, as a tenant with agent telemetry does.
        library = {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}
        started = datetime.now(timezone.utc) - timedelta(minutes=5)

        def at(seconds: int) -> str:
            return (started + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")

        batch = [{"id": "cc-identify-1", "type": "identify", "timestamp": at(0), "userId": PERSON,
                  "anonymousId": "cc-anon-1", "sessionId": "cc-session-1", "traits": {"name": "Person"},
                  "context": {"library": library, "surface": "server", "schemaVersion": "1.0.0",
                              "sequence": {"event": 0, "session": 0},
                              "consent": {"purposes": ["analytics", "agent", "commerce"]}}}]
        for index, (agent, ref, tool) in enumerate(((CLAUDE, CLAUDE_REF, "hyperliquid.place_order"),
                                                    (SHOPPER, SHOPPER_REF, "shopify.create_order"))):
            run = f"cc-run-{agent}"
            for seq, name, extra in ((0, "agent_execution_started", {"toolName": tool}),
                                     (1, "agent_tool_invocation_observed", {"toolName": tool}),
                                     (2, "agent_execution_succeeded", {})):
                batch.append({
                    "id": f"cc-agent-{index}-{seq}", "type": name, "timestamp": at(10 + index * 10 + seq),
                    "userId": PERSON, "anonymousId": "cc-anon-1", "sessionId": "cc-session-1",
                    "properties": {"runId": run, "agentId": ref, "delegationId": f"cc-delegation-{agent}",
                                   **extra},
                    "context": {"agentDeployment": {"deploymentId": deployments[agent]}, "library": library}})
        # Claude also reports six failed cancel attempts: enough for the behavior
        # pass to raise a low tool-success risk signal under its runtime ref,
        # which the exact binding carries to the canonical agent (WO-13).
        for attempt in range(FAILED_TOOL_CALLS):
            batch.append({
                "id": f"cc-agent-0-fail-{attempt}", "type": "agent_tool_invocation_observed",
                "timestamp": at(40 + attempt), "userId": PERSON, "anonymousId": "cc-anon-1",
                "sessionId": "cc-session-1",
                "properties": {"runId": f"cc-run-{CLAUDE}", "agentId": CLAUDE_REF,
                               "delegationId": f"cc-delegation-{CLAUDE}",
                               "toolName": "hyperliquid.cancel_order", "status": "failed"},
                "context": {"agentDeployment": {"deploymentId": deployments[CLAUDE]}, "library": library}})
        out["agent_batch"] = call("POST", "/v1/batch", {"sentAt": at(60), "batch": batch}).get("accepted")
        _wait_for_outbox()

        # The wallet proof: a server-issued challenge, signed by the wallet.
        challenge = call("POST", "/v1/identity/verification/wallet/challenges", {
            "anonymous_id": PERSON, "wallet_address": wallet.address, "chain_namespace": CHAIN})["data"]
        signature = wallet.sign_message(encode_defunct(text=challenge["message"])).signature.hex()
        if not signature.startswith("0x"):
            signature = "0x" + signature
        verified = call("POST", f"/v1/identity/verification/wallet/challenges/{challenge['challenge_id']}/verify", {
            "anonymous_id": PERSON, "wallet_address": wallet.address, "chain_namespace": CHAIN,
            "challenge_id": challenge["challenge_id"], "signature": signature})["data"]
        out["wallet_proof"] = verified
        receipt = consent["data"]["canonical_receipt"]["receipt_id"]
        out["consent_receipt_id"] = receipt
        links = {}
        for venue in ("hyperliquid", "polymarket"):
            links[venue] = call("POST", "/v1/derivatives/account-links/wallet", {
                "subject_id": PERSON, "venue": venue, "wallet_address": wallet.address,
                "chain_namespace": CHAIN, "proof_evidence_id": verified.get("evidence_id"),
                "consent_receipt_id": receipt})["data"]
        out["links"] = {v: {k: link.get(k) for k in ("link_id", "method", "status", "account_ref")}
                        for v, link in links.items()}
        out["bindings"] = call("GET", f"{PREFIX}/account-bindings")["bindings"]

        now = datetime.now(timezone.utc).replace(microsecond=0)

        def iso(seconds: int) -> str:
            return (now + timedelta(seconds=seconds)).isoformat()

        # Chains 1 and 2: Claude's trading task, one tool call per venue.
        task = mcp("aether_register_task", {
            "agent_platform": CLAUDE_PLATFORM, "agent_ref": CLAUDE_REF, "principal_ref": PERSON,
            "delegation_id": f"cc-delegation-{CLAUDE}", "description": "Hedge BTC on Hyperliquid and Polymarket"})
        hl_tx, pm_tx = _tx("hyperliquid"), _tx("polymarket")
        mcp("aether_report_tool_call", {
            "correlation_token": task["correlation_token"], "agent_platform": CLAUDE_PLATFORM,
            "call_id": "cc-call-hl-1", "tool_name": "hyperliquid.place_order",
            "input": {"coin": "BTC", "side": "B", "sz": "0.01"},
            "output": {"status": "filled", "oid": 9001, "hash": hl_tx}, "occurred_at": iso(-30)})
        mcp("aether_report_tool_call", {
            "correlation_token": task["correlation_token"], "agent_platform": CLAUDE_PLATFORM,
            "call_id": "cc-call-pm-1", "tool_name": "polymarket.place_order",
            "input": {"side": "BUY", "size": "10"},
            "output": {"status": "matched", "transactionHash": pm_tx}, "occurred_at": iso(-20)})
        hl = call("POST", f"{PREFIX}/observations/hyperliquid/fill", {"record": {
            "user": wallet.address, "coin": "BTC", "px": "97000.0", "sz": "0.01", "side": "B",
            "time": int((now - timedelta(seconds=28)).timestamp() * 1000), "oid": 9001, "tid": 77001,
            "hash": hl_tx}})
        pm = call("POST", f"{PREFIX}/observations/polymarket/trade", {"record": {
            "proxy_wallet": wallet.address, "side": "BUY", "asset": "cc-token-1", "size": 10,
            "price": 0.42, "timestamp": int((now - timedelta(seconds=18)).timestamp()),
            "transaction_hash": pm_tx, "condition_id": "cc-condition-1"}})

        # Chain 3: the shopping agent; both records carry its correlation token.
        shop_task = mcp("aether_register_task", {
            "agent_platform": SHOPPER_PLATFORM, "agent_ref": SHOPPER_REF, "principal_ref": PERSON,
            "delegation_id": f"cc-delegation-{SHOPPER}", "description": "Buy running shoes"})
        token = shop_task["correlation_token"]
        mcp("aether_report_tool_call", {
            "correlation_token": token, "agent_platform": SHOPPER_PLATFORM, "call_id": "cc-call-shop-1",
            "tool_name": "shopify.create_order", "input": {"sku": "shoe-42"},
            "output": {"order": {"id": 5501}}, "occurred_at": iso(-10)})
        shop = call("POST", f"{PREFIX}/observations/shopify/order", {
            "record": {"id": 5501, "created_at": iso(-9), "updated_at": iso(-9),
                       "note_attributes": [{"name": "aether_correlation", "value": token}]},
            "account_bindings": {"shopify": {"source_account_key": STORE}}})
        stripe = call("POST", f"{PREFIX}/observations/stripe/event", {"record": {
            "id": "evt_cc_1", "type": "payment_intent.succeeded", "created": int((now - timedelta(seconds=5)).timestamp()),
            "livemode": True, "account": "acct_cc_1",
            "data": {"object": {"object": "payment_intent", "id": "pi_cc_1",
                                "metadata": {"aether_correlation": token}}}}})
        out["observations"] = {"hyperliquid": hl, "polymarket": pm, "shopify": shop, "stripe": stripe}
        out["tasks"] = {"claude": task["task_ref"], "shopper": shop_task["task_ref"]}

        # Fold the agents into the person's lineage, then read every surface.
        call("POST", "/v1/agent-lineage/reconcile?full=true")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            lineage = call("GET", f"/v1/agent-lineage/principals/{PERSON}/agents")
            data = lineage.get("data") or {}
            if len(data.get("agents") or data.get("items") or []) >= 2:
                break
            time.sleep(0.5)
        out["timeline"] = {
            "person": call("GET", f"{PREFIX}/timeline?principal_entity_id={PERSON}"),
            CLAUDE: call("GET", f"{PREFIX}/timeline?agent_entity_id={CLAUDE}"),
            SHOPPER: call("GET", f"{PREFIX}/timeline?agent_entity_id={SHOPPER}"),
        }
        out["chains"] = {name: call("GET", f"{PREFIX}/tasks/{ref}/chain") for name, ref in out["tasks"].items()}
        resolved = client.post("/v1/profile/resolve", json={"user_id": PERSON})
        profile_id = (resolved.json().get("data") or {}).get("canonical_entity_id") \
            if resolved.status_code == 200 else None
        frames = {}
        for surface, kind, subject in (("profile360", "entity", PERSON),
                                       ("agent360", "agent", CLAUDE), ("agent360", "agent", SHOPPER)):
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject}})
            frames[f"{surface}:{subject}"] = _slots(frame)
        out["narrow_frame"] = _slots(call("POST", "/v1/experience360/frames", {
            "surfaceId": "agent360", "subject": {"kind": "agent", "id": CLAUDE},
            "requestedSlotIds": ["actor_attribution"]}))
        out["profile_id"] = profile_id
        out["frames"] = frames

        # Decision 7: a suspicious-activity finding for the person shows evidence
        # and competing hypotheses, never a verdict; only a named reviewer with
        # evidence records a conclusion, and it never edits the observations.
        finding = call("POST", f"{PREFIX}/findings", {"principal_entity_id": PERSON})
        out["finding"] = finding
        if finding.get("finding_id"):
            fid = finding["finding_id"]
            unevidenced = client.post(f"{PREFIX}/findings/{fid}/review", json={"conclusion": "malicious"})
            out["finding_review_without_evidence"] = unevidenced.status_code
            out["finding_reviewed"] = call("POST", f"{PREFIX}/findings/{fid}/review", {
                "conclusion": "needs_more_evidence", "note": "seeded review"})
            out["finding_listed"] = call("GET", f"{PREFIX}/findings?principal_entity_id={PERSON}")

        # Decision 4: a model the customer brings reads this graph through the
        # Access Kit (CLI/MCP-marked calls) and can never write it.
        kit = {"x-aether-access-surface": "cli", "x-aether-access-client": "cli"}
        read = client.get(f"{PREFIX}/timeline", params={"principal_entity_id": PERSON}, headers=kit)
        listed = client.get(f"{PREFIX}/findings", params={"principal_entity_id": PERSON}, headers=kit)
        blocked = client.post(f"{PREFIX}/findings", json={"principal_entity_id": PERSON}, headers=kit)
        review = client.post(f"{PREFIX}/findings/{finding.get('finding_id')}/review",
                             json={"conclusion": "dismissed"}, headers=kit)
        out["access_kit"] = {
            "timeline": read.status_code, "timeline_rows": len((read.json() or {}).get("rows") or []),
            "findings": listed.status_code, "open_finding": blocked.status_code,
            "open_finding_code": blocked.text[:300], "review": review.status_code,
        }

        # A wallet signed under the anonymous id the SDK identify bound to the
        # person (not their canonical id) is still their proven wallet, read
        # for the identity-resolved person; a wallet signed under an anonymous
        # id that never resolved to them is not.
        from actions.agent_attribution.reads import GovernedTimelineReads

        anon_wallets = {}
        for label, subject in (("bound", "cc-anon-1"), ("stranger", "cc-anon-stranger")):
            key = Account.from_key(hashlib.sha256(f"aether-seeded-anon-{label}".encode()).digest())
            call("POST", "/v1/consent/records", {
                "anonymous_id": subject, "purposes": ["analytics"], "granted": True,
                "source": "seeded_certified_chains", "mode": "opt_in",
                "idempotency_key": f"cc-consent-anon-{label}"})
            issued = call("POST", "/v1/identity/verification/wallet/challenges", {
                "anonymous_id": subject, "wallet_address": key.address, "chain_namespace": CHAIN})["data"]
            signed = key.sign_message(encode_defunct(text=issued["message"])).signature.hex()
            proof = call("POST", f"/v1/identity/verification/wallet/challenges/{issued['challenge_id']}/verify", {
                "anonymous_id": subject, "wallet_address": key.address, "chain_namespace": CHAIN,
                "challenge_id": issued["challenge_id"],
                "signature": signed if signed.startswith("0x") else "0x" + signed})["data"]
            call("POST", "/v1/derivatives/account-links/wallet", {
                "subject_id": subject, "venue": "hyperliquid", "wallet_address": key.address,
                "chain_namespace": CHAIN, "proof_evidence_id": proof.get("evidence_id"),
                "consent_receipt_id": receipt})
            anon_wallets[label] = f"wallet:{key.address.lower()}"
        proven = client.portal.call(GovernedTimelineReads().proven_wallets, TENANT, profile_id) \
            if profile_id else None
        out["anonymous_wallet_proof"] = {
            **anon_wallets, "proven_for_resolved_person": sorted(proven) if proven is not None else None,
        }
    out["steps"] = steps
    return out


if __name__ == "__main__":
    os.environ.setdefault("AGENT_CORRELATION_TOKEN_KEYS", SEEDED_TOKEN_KEY)
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
