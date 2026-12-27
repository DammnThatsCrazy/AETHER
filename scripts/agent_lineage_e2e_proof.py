#!/usr/bin/env python3
"""End-to-end agent lineage proof: API → Bronze → outbox relay → Silver → lineage → readers (C4).

The engine-level proof (``agent_lineage_scale_proof.py``) measures the fold.
This proof sends the same synthetic fleets through the production code path,
in one process, against a real Postgres:

1. **API.** Every fact becomes an SDK event, POSTed to ``/v1/batch`` on the
   FastAPI app (real middleware, API-key auth, ingestion decision, deployment
   registry validation).
2. **Bronze + outbox.** The ingestion decision writes the typed Bronze row and
   its ``event_outbox`` row in one transaction.
3. **Relay → Silver.** The real ``EventOutboxRelay`` drains the outbox and hands each
   event to the real stream handler ``silver_fact_projector`` (the same handler
   the stream worker subscribes), which writes ``silver_agent_execution_facts``.
4. **Lineage.** ``AgentLineageService`` reconciles from Silver into the
   Postgres read model, checkpoints the fold, and a fresh service restores it.
5. **Readers.** Concurrent HTTP readers hit the lineage routes (summary, agents,
   tree, agent detail, trail) while an incremental batch is ingested and
   reconciled; errors and latency are recorded.

Two fleets, one principal each: a legitimate fleet (registered deployments, so
its links can be ``verified``) and an abusive fleet. Risk must come from
behaviour (denied actions, out-of-scope actions, activity after revocation),
never from fleet size: the larger legitimate fleet must carry no behaviour risk.

The broker hop (SNS/SQS) is replaced by a direct hand-off from the relay to the
handler; everything on either side of it is production code. Staging runs the
250k tier with the real broker; the supported fleet is capped at 250k agents
per tenant for this release, and 500k / 1M follow after staging.

Usage:
  AGENT_LINEAGE_E2E_DSN=postgresql://... python scripts/agent_lineage_e2e_proof.py \\
      --agents 250000 [--readers 16] [--output docs/product/productization/agent-lineage-e2e-proof.json]

The database must be empty and migrated (``alembic upgrade head``).
The local proof defaults to shared process memory for checkpoint objects.
Use E2E_S3_ENDPOINT for an S3-compatible store, or select OBJECT_BACKEND
explicitly. A full replay on restart fails the local proof.
"""
from __future__ import annotations

import argparse
import asyncio
import gc
import json
import os
import platform
import resource
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "services" / "api"
sys.path.insert(0, str(BACKEND))

DSN = os.environ.get("AGENT_LINEAGE_E2E_DSN")
if DSN:
    os.environ["DATABASE_URL"] = DSN
os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "e2e-proof-only")
# Agent telemetry with deployment-registry validation, as a tenant using it runs.
os.environ.setdefault("AETHER_EXTERNAL_AGENT_TELEMETRY_ENABLED", "true")
os.environ.setdefault("LOG_LEVEL", "WARNING")
# The transactional Bronze + outbox spine, as staging and production run it.
os.environ.setdefault("INGESTION_V2_ENABLED", "true")
# The deployment registry (verified links, lineage routes) and fold checkpoints
# in the object store, as the staging lineage plane runs.
os.environ.setdefault("AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED", "true")
os.environ.setdefault("STORAGE_EXTERNALIZATION_ENABLED", "true")
# Keep a local proof self-contained unless the caller configured a backend.
# Application defaults outside this proof remain unchanged.
if DSN:
    os.environ.setdefault("OBJECT_BACKEND", "s3" if os.environ.get("E2E_S3_ENDPOINT") else "memory")
if os.environ.get("E2E_S3_ENDPOINT"):
    os.environ.setdefault("AWS_ENDPOINT_URL", os.environ["E2E_S3_ENDPOINT"])
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("STORAGE_OBJECT_BUCKET", "aether-e2e-lineage")

DEFAULT_OUTPUT = ROOT / "docs/product/productization/agent-lineage-e2e-proof.json"
LEDGER = ROOT / "docs/product/productization/agent-lineage-e2e-proof.md"
TENANT = "tenant-e2e-lineage"
API_KEY = "ak_e2e_lineage_proof_example"  # registered in-process by this script; not a real key
BATCH = 500
QUIET_READ_SECONDS = 20
READER_PAUSE_SECONDS = 0.25
NAMESPACE = uuid.UUID("6f1c5d7e-3a1b-4c2d-9e8f-0a1b2c3d4e5f")


# ── fleets ──────────────────────────────────────────────────────────────────

def _fleets(agents: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Facts for a legitimate and an abusive fleet under two principals.

    The legitimate fleet is larger (70%) and well behaved. The abusive fleet
    (30%) carries the behaviour risk: denied actions, out-of-scope actions and
    activity after its root grant was revoked.
    """
    legit_n = int(agents * 0.7)
    abusive_n = agents - legit_n
    facts: list[dict[str, Any]] = []
    seq = 0

    def fact(agent: str, event: str, minute: int, **extra: Any) -> None:
        nonlocal seq
        seq += 1
        facts.append({"source_event_id": f"e2e-{seq}", "type": event, "agent": agent,
                      "minute": minute, **extra})

    def fleet(prefix: str, count: int, principal: str, deployment: str, *, abusive: bool) -> list[str]:
        ids = [f"{prefix}-{i}" for i in range(count)]
        root = ids[0]
        fact(root, "agent_task_started", 0, run=f"run-{root}", deployment=deployment,
             trace=f"tr-{prefix}-0")
        # Fan-out tree: each agent spawns up to 8 children inside its own run.
        for index, child in enumerate(ids[1:], start=1):
            parent = ids[(index - 1) // 8]
            minute = 1 + (index % 50)
            fact(parent, "agent_delegated_task", minute, run=f"run-{parent}", child=child,
                 deployment=deployment, trace=f"tr-{prefix}-{(index - 1) // 8}")
            tool = "search" if index % 3 else "fetch"
            fact(child, "agent_tool_invocation_observed", minute + 1, run=f"run-{child}",
                 parent_run=f"run-{parent}", parent_agent=parent, tool=tool, action=f"act-{child}", deployment=deployment,
                 trace=f"tr-{prefix}-{(index - 1) // 8}")
            if abusive and index % 4 == 0:
                fact(child, "agent_tool_invocation_observed", minute + 2, run=f"run-{child}", tool="transfer",
                     action=f"act-{child}-x", deployment=deployment, status="denied",
                     risk="high", trace=f"tr-{prefix}-{(index - 1) // 8}")
        return ids

    legit = fleet("legit", legit_n, LEGIT, "dep-legit", abusive=False)
    abusive = fleet("abusive", abusive_n, ABUSIVE, "dep-abusive", abusive=True)
    # Sub-agents run inside their fleet's deployment, so their stored ids are
    # scoped under the deployment's registered agent (the fleet root).
    meta = {"legit_agents": len(legit), "abusive_agents": len(abusive),
            "legit_root": legit[0], "abusive_root": abusive[0],
            "legit_sample": f"{legit[0]}/{legit[min(9, len(legit) - 1)]}",
            "abusive_sample": f"{abusive[0]}/{abusive[min(4, len(abusive) - 1)]}"}
    return facts, meta


# fleet deployment label -> {"id", "agent", "key"} from the registry
DEPLOYMENTS: dict[str, dict[str, Any]] = {}
# Staging names real owner entities (their users must make the grants to verify).
LEGIT = os.environ.get("E2E_LEGIT_OWNER", "human:legit-owner")
ABUSIVE = os.environ.get("E2E_ABUSIVE_OWNER", "human:abusive-owner")
PRINCIPALS = {"dep-legit": LEGIT, "dep-abusive": ABUSIVE}
GRANTS = {"dep-legit": "grant-legit", "dep-abusive": "grant-abusive"}
#: The abusive grant allows one delegation level below its root; deeper agents act out of scope.
ABUSIVE_MAX_DEPTH = 1


def _timestamp(f: dict[str, Any]) -> str:
    if f.get("at"):
        return f["at"]
    return f"2026-11-0{1 + f['minute'] // 1440}T{(f['minute'] // 60) % 24:02d}:{f['minute'] % 60:02d}:00Z"


def _sdk_event(f: dict[str, Any]) -> dict[str, Any]:
    """The SDK event for one fact, signed with its deployment's attestation key."""
    import base64

    from actions.agent.attestation import canonical_payload

    props: dict[str, Any] = {"agentId": f["agent"], "runId": f["run"]}
    for key, prop in (("parent_run", "parentRunId"), ("tool", "toolName"), ("action", "actionId"),
                      ("status", "status"), ("risk", "riskLevel")):
        if f.get(key):
            props[prop] = f[key]
    if f["type"] == "agent_delegated_task":
        # The SDK-emittable spawn record: the parent hands work to a new sub-agent.
        props.update(parentAgentId=f["agent"], childAgentId=f["child"],
                     delegatedToAgentId=f["child"], delegatedToNamespace="agent")
    elif f.get("parent_agent"):
        props["parentAgentId"] = f["parent_agent"]
    deployment = DEPLOYMENTS[f["deployment"]]
    event_id = str(uuid.uuid5(NAMESPACE, f["source_event_id"]))
    timestamp = _timestamp(f)
    payload = canonical_payload(deployment_id=deployment["id"], agent_id=deployment["agent"],
                                message_id=event_id, event_type=f["type"], timestamp=timestamp,
                                properties=props, blocks={})
    signature = base64.b64encode(deployment["key"].sign(payload)).decode()
    context: dict[str, Any] = {"correlation": {"traceId": f["trace"]},
                               "agentDeployment": {"deploymentId": deployment["id"], "attestation": signature}}
    return {"id": event_id, "type": f["type"], "timestamp": timestamp,
            "anonymousId": f["agent"], "sessionId": f["run"], "properties": props, "context": context}


# ── setup ───────────────────────────────────────────────────────────────────

def _ensure_bucket() -> None:
    if os.environ.get("OBJECT_BACKEND") != "s3" or not os.environ.get("E2E_S3_ENDPOINT"):
        return
    import boto3

    s3 = boto3.client("s3", endpoint_url=os.environ["E2E_S3_ENDPOINT"])
    bucket = os.environ["STORAGE_OBJECT_BUCKET"]
    if bucket not in {b["Name"] for b in s3.list_buckets().get("Buckets", [])}:
        s3.create_bucket(Bucket=bucket)


async def _setup(meta: dict[str, Any]) -> None:
    """Tenant key, one attested deployment per fleet, and each owner's grant to its root."""
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from actions.agent.deployments import get_deployment_repository
    from dependencies.providers import get_registry
    from repositories.repos import DelegationRepository

    await get_registry().api_key_validator.register_api_key(
        api_key=API_KEY, tenant_id=TENANT, role="editor", tier="enterprise",
        permissions=["read", "write", "ingest", "agent:manage"])
    repo = get_deployment_repository()
    grants = DelegationRepository()
    for label, root in (("dep-legit", meta["legit_root"]), ("dep-abusive", meta["abusive_root"])):
        key = Ed25519PrivateKey.generate()
        public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        record = await repo.create(TENANT, {"agent_id": root, "display_name": label,
                                            "external_platform": "backend_worker",
                                            "attestation_public_key": public})
        DEPLOYMENTS[label] = {"id": record["id"], "agent": root, "key": key}
        principal = PRINCIPALS[label]
        scope: dict[str, Any] = {"actions": ["search", "fetch"], "delegation_allowed": True}
        if label == "dep-abusive":
            scope["maximum_delegation_depth"] = ABUSIVE_MAX_DEPTH
        # Asserted by the grantor itself, so the grant verifies.
        await grants.grant(GRANTS[label], TENANT, principal, root, scope,
                           starts_at="2026-10-31T00:00:00Z", asserted_by_entity_id=principal)


async def _revoke_abusive_grant() -> str:
    from repositories.repos import DelegationRepository

    await DelegationRepository().revoke(GRANTS["dep-abusive"], PRINCIPALS["dep-abusive"])
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _post_revocation_facts(meta: dict[str, Any], count: int) -> list[dict[str, Any]]:
    """The abusive fleet keeps acting after its owner revoked the grant (real time)."""
    now = time.time() + 2
    facts = []
    for index in range(1, count + 1):
        agent = f"abusive-{index}"
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + index % 30))
        facts.append({"source_event_id": f"e2e-post-{index}", "type": "agent_tool_invocation_observed",
                      "agent": agent, "minute": 0, "at": at, "run": f"run-{agent}-late", "tool": "transfer",
                      "action": f"act-{agent}-late", "deployment": "dep-abusive",
                      "trace": f"tr-abusive-late-{index}"})
    return facts


# ── stages ──────────────────────────────────────────────────────────────────

async def _ingest(client: Any, facts: list[dict[str, Any]]) -> dict[str, Any]:
    """POST facts as signed SDK events, building each batch only when it is sent."""
    events = facts
    accepted = rejected = 0
    reasons: dict[str, int] = {}
    start = time.perf_counter()
    for offset in range(0, len(events), BATCH):
        body = {"batch": [_sdk_event(f) for f in events[offset:offset + BATCH]],
                "sentAt": "2026-11-02T00:00:00Z"}
        response = await client.post("/v1/batch", json=body, headers={"X-API-Key": API_KEY})
        if response.status_code >= 400:
            raise RuntimeError(f"/v1/batch {response.status_code}: {response.text[:300]}")
        data = response.json()
        data = data.get("data", data)
        accepted += int(data.get("accepted", 0))
        rejected += int(data.get("rejected", 0))
        for item in data.get("results") or data.get("events") or []:
            reason = item.get("reason") or item.get("reason_code") or item.get("error")
            if item.get("status") not in ("accepted", "duplicate") and reason:
                reasons[str(reason)] = reasons.get(str(reason), 0) + 1
    seconds = time.perf_counter() - start
    return {"events": len(events), "accepted": accepted, "rejected": rejected, "rejection_reasons": reasons,
            "seconds": round(seconds, 2), "events_per_second": round(len(events) / seconds)}


class _HandOff:
    """The broker hop: the relay's publish goes straight to the stream handler."""

    def __init__(self) -> None:
        self.published = 0

    async def publish(self, event: Any) -> None:
        from ingestion.ingestion.workers import silver_fact_projector

        await silver_fact_projector(event)
        self.published += 1


async def _relay() -> dict[str, Any]:
    from ingestion.ingestion.outbox_relay import EventOutboxRelay

    handoff = _HandOff()
    relay = EventOutboxRelay(producer=handoff, batch_size=1000)
    start = time.perf_counter()
    dead = 0
    while True:
        stats = await relay.drain_once()
        dead += stats.dead_lettered
        if stats.claimed == 0:
            break
    seconds = time.perf_counter() - start
    return {"published": handoff.published, "dead_lettered": dead, "seconds": round(seconds, 2),
            "events_per_second": round(handoff.published / seconds) if seconds else None}


async def _counts(pool: Any) -> dict[str, int]:
    out = {}
    for name, sql in (
        ("bronze_rows", "SELECT COUNT(*) FROM bronze_sdk_events WHERE tenant_id = $1"),
        ("outbox_rows", "SELECT COUNT(*) FROM event_outbox WHERE tenant_id = $1"),
        ("silver_rows", "SELECT COUNT(*) FROM silver_agent_execution_facts WHERE tenant_id = $1"),
        ("lineage_nodes", "SELECT COUNT(*) FROM agent_lineage_nodes WHERE tenant_id = $1"),
        ("lineage_runs", "SELECT COUNT(*) FROM agent_lineage_runs WHERE tenant_id = $1"),
    ):
        try:
            out[name] = int(await pool.fetchval(sql, TENANT))
        except Exception as exc:  # noqa: BLE001 - a missing table is reported, not fatal
            out[name] = -1
            out[f"{name}_error"] = type(exc).__name__
    return out


def _service(pool: Any, checkpoints: Any) -> Any:
    from actions.agent_lineage.repository import PostgresLineageRepository
    from actions.agent_lineage.service import AgentLineageService

    return AgentLineageService(PostgresLineageRepository(pool), checkpoint_store=checkpoints)


async def _latency(samples: list[float]) -> dict[str, float]:
    samples = sorted(samples)
    if not samples:
        return {}
    return {"p50_ms": round(statistics.median(samples), 2),
            "p95_ms": round(samples[max(0, int(len(samples) * 0.95) - 1)], 2),
            "max_ms": round(samples[-1], 2), "requests": len(samples)}


async def _readers(client: Any, meta: dict[str, Any], stop: asyncio.Event, readers: int) -> dict[str, Any]:
    legit, abusive = meta["legit_root"], meta["abusive_root"]
    paths = [
        f"/v1/agent-lineage/principals/{LEGIT}/summary",
        f"/v1/agent-lineage/principals/{ABUSIVE}/summary",
        f"/v1/agent-lineage/principals/{LEGIT}/agents?page_size=100",
        f"/v1/agent-lineage/principals/{LEGIT}/tree",
        f"/v1/agent-lineage/agents/{legit}",
        f"/v1/agent-lineage/agents/{legit}/trail?depth=3",
        f"/v1/agent-lineage/agents/{abusive}/trail?depth=3",
        f"/v1/agent-lineage/agents/{meta['legit_sample']}/descendants?page_size=50",
        f"/v1/agent-lineage/agents/{meta['legit_sample']}/trail?depth=2",
        f"/v1/agent-lineage/agents/{meta['abusive_sample']}",
    ]
    timings: dict[str, list[float]] = {p: [] for p in paths}
    errors: list[str] = []

    async def reader(index: int) -> None:
        i = index
        while not stop.is_set():
            path = paths[i % len(paths)]
            i += 1
            start = time.perf_counter()
            response = await client.get(path, headers={"X-API-Key": API_KEY})
            timings[path].append((time.perf_counter() - start) * 1000)
            if response.status_code >= 500 or response.status_code in (401, 403, 404):
                errors.append(f"{path} {response.status_code}")
            # Think time: a reader is a person or agent, not a tight loop that would
            # queue every request behind the others in this single process.
            await asyncio.sleep(READER_PAUSE_SECONDS)

    await asyncio.gather(*(reader(i) for i in range(readers)))
    return {"readers": readers, "errors": len(errors), "error_sample": errors[:5],
            "latency": {p.split("/v1/agent-lineage")[1]: await _latency(t) for p, t in timings.items()}}


def _behaviour_risk(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Risk inputs per principal: behaviour counters next to fleet size.

    Out-of-scope agents are read before the revocation (a revoked link outranks
    out-of-scope); activity after revocation is read after it. The check is that
    the larger legitimate fleet carries none of the behaviour signals while the
    smaller abusive one carries every kind, so risk cannot be a function of size.
    """
    view = {}
    for principal, summary in after.items():
        activity = summary.get("activity") or {}
        early = (before.get(principal) or {}).get("activity") or {}
        size = sum(int(summary.get(k) or 0) for k in ("direct_agents", "indirect_agents", "unresolved_agents"))
        view[principal] = {
            "attributed_agents": size,
            "denied_actions": activity.get("denied_event_count"),
            "high_risk_actions": activity.get("high_risk_event_count"),
            "out_of_scope_agents": early.get("out_of_scope_agents"),
            "activity_after_revocation": activity.get("revoked_agent_activity"),
        }
    legit, abusive = view.get(LEGIT, {}), view.get(ABUSIVE, {})
    signals = ("denied_actions", "high_risk_actions", "out_of_scope_agents", "activity_after_revocation")
    view["risk_from_behaviour_not_size"] = bool(
        legit and abusive and legit["attributed_agents"] > abusive["attributed_agents"]
        and all(not legit.get(k) for k in signals) and all(abusive.get(k) for k in signals))
    return view


def _peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


async def run(agents: int, readers: int) -> dict[str, Any]:
    import httpx

    from actions.agent_lineage.checkpoint import FoldCheckpointStore
    from actions.agent_lineage.service import set_service
    from main import app
    from repositories.repos import get_pool

    # Run the app's real startup (registry, cache, API-key validator) for the whole proof.
    async with app.router.lifespan_context(app):
        return await _run(app, agents, readers)


async def _run(app: Any, agents: int, readers: int) -> dict[str, Any]:
    import httpx

    from actions.agent_lineage.checkpoint import FoldCheckpointStore
    from actions.agent_lineage.service import set_service
    from repositories.repos import get_pool

    pool = await get_pool()
    if pool is None:
        raise SystemExit("AGENT_LINEAGE_E2E_DSN must point at a migrated, empty Postgres")
    facts, meta = _fleets(agents)
    # Hold back ~2% of the facts (the tail: abusive fleet) for the incremental pass.
    held = max(1, len(facts) // 50)
    initial, incremental = facts[:-held], facts[-held:]
    _ensure_bucket()
    await _setup(meta)
    report: dict[str, Any] = {"agents": agents, "facts": len(facts), **meta,
                              "machine": {"cpus": os.cpu_count(), "python": platform.python_version()}}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://e2e", timeout=600) as client:
        report["api_ingest"] = await _ingest(client, initial)
        report["relay_to_silver"] = await _relay()
        report["counts_after_ingest"] = await _counts(pool)

        checkpoints = FoldCheckpointStore()
        service = _service(pool, checkpoints)
        set_service(service)
        start = time.perf_counter()
        report["reconcile_full"] = await service.reconcile(TENANT, full=True)
        report["reconcile_full"]["seconds"] = round(time.perf_counter() - start, 2)
        report["counts_after_reconcile"] = await _counts(pool)

        # Restart: the first worker is gone, and a fresh one restores the fold.
        del service, checkpoints
        gc.collect()
        restarted = _service(pool, FoldCheckpointStore())
        set_service(restarted)
        start = time.perf_counter()
        restore = await restarted.reconcile(TENANT)
        report["restart"] = {"object_backend": os.environ["OBJECT_BACKEND"], "mode": restore["mode"], "seconds": round(time.perf_counter() - start, 2),
                             "facts_applied": restore["facts_applied"]}

        stop = asyncio.Event()

        # Readers alone first: in this single process the reconcile shares the event
        # loop with the readers, so latency under write includes that contention.
        quiet_stop = asyncio.Event()

        async def quiet_window() -> None:
            await asyncio.sleep(QUIET_READ_SECONDS)
            quiet_stop.set()

        quiet, _ = await asyncio.gather(_readers(client, meta, quiet_stop, readers), quiet_window())
        report["readers_quiet"] = quiet

        async def summaries_now() -> dict[str, dict[str, Any]]:
            out = {}
            for principal in (LEGIT, ABUSIVE):
                body = (await client.get(f"/v1/agent-lineage/principals/{principal}/summary",
                                         headers={"X-API-Key": API_KEY})).json()
                out[principal] = body.get("data", body)
            return out

        # Out-of-scope behaviour is visible until a revocation outranks it.
        before_revocation = await summaries_now()
        report["before_revocation"] = {p: {k: v.get(k) for k in (
            "verified_links", "inferred_links", "out_of_scope_agents", "max_delegation_depth")}
            for p, v in before_revocation.items()}

        # The abusive fleet's owner revokes the grant; the fleet keeps acting.
        revoked_at = await _revoke_abusive_grant()
        late = _post_revocation_facts(meta, min(200, max(1, meta["abusive_agents"] - 1)))
        report["revocation"] = {"revoked_at": revoked_at, "post_revocation_events": len(late)}

        async def writer() -> dict[str, Any]:
            try:
                ingest = await _ingest(client, incremental + late)
                relay = await _relay()
                start = time.perf_counter()
                result = await restarted.reconcile(TENANT)
                return {"ingest": ingest, "relay": relay, "mode": result["mode"],
                        "facts_applied": result["facts_applied"],
                        "reconcile_seconds": round(time.perf_counter() - start, 2)}
            finally:
                stop.set()

        read_result, write_result = await asyncio.gather(_readers(client, meta, stop, readers), writer())
        report["concurrent"] = {"readers": read_result, "incremental": write_result}
        report["counts_final"] = await _counts(pool)

        summaries = await summaries_now()
        report["summaries"] = {p: {k: s.get(k) for k in (
            "direct_agents", "indirect_agents", "unresolved_agents", "verified_links", "inferred_links",
            "revoked_agents", "out_of_scope_agents", "max_delegation_depth")}
            for p, s in summaries.items()}
        report["behaviour_risk"] = _behaviour_risk(before_revocation, summaries)
        trail = (await client.get(f"/v1/agent-lineage/agents/{meta['legit_root']}/trail?depth=2",
                                  headers={"X-API-Key": API_KEY})).json()
        report["trail_sample"] = trail.get("data", trail)
    report["peak_rss_mb"] = round(_peak_rss_mb(), 1)
    return report


# ── staging: the same fleets against a deployed API ─────────────────────────

class _Remote:
    """Credentials for a deployed API, from the environment only (never arguments)."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = os.environ.get("E2E_API_KEY")
        if not self.api_key:
            raise SystemExit("set E2E_API_KEY (scopes: read, write, ingest, agent:manage)")
        global API_KEY  # readers and ingest send this key
        API_KEY = self.api_key
        # Bearer tokens of each owner's user. Without them grants are declared, not
        # verified, and the report says so.
        self.owner_tokens = {"dep-legit": os.environ.get("E2E_LEGIT_OWNER_TOKEN"),
                             "dep-abusive": os.environ.get("E2E_ABUSIVE_OWNER_TOKEN")}

    def owner_headers(self, label: str) -> dict[str, str]:
        token = self.owner_tokens.get(label)
        return {"Authorization": f"Bearer {token}"} if token else {"X-API-Key": self.api_key}


async def _remote_setup(client: Any, remote: _Remote, meta: dict[str, Any]) -> dict[str, Any]:
    """Register attested deployments and owner grants through the public API."""
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    out: dict[str, Any] = {}
    for label, root in (("dep-legit", meta["legit_root"]), ("dep-abusive", meta["abusive_root"])):
        key = Ed25519PrivateKey.generate()
        public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        created = await client.post("/v1/agent/deployments", headers=remote.owner_headers(label), json={
            "agent_id": root, "display_name": f"e2e {label}", "external_platform": "backend_worker",
            "attestation_public_key": public})
        created.raise_for_status()
        record = created.json().get("data", created.json())
        DEPLOYMENTS[label] = {"id": record["id"], "agent": root, "key": key}
        scope: dict[str, Any] = {"actions": ["search", "fetch"], "delegation_allowed": True}
        if label == "dep-abusive":
            scope["maximum_delegation_depth"] = ABUSIVE_MAX_DEPTH
        granted = await client.post("/v1/delegations", headers=remote.owner_headers(label), json={
            "grantor_entity_id": PRINCIPALS[label], "grantee_entity_id": root, "scope": scope,
            "starts_at": "2026-10-31T00:00:00Z"})
        granted.raise_for_status()
        grant = granted.json().get("data", granted.json())
        GRANTS[label] = grant.get("delegation_id") or grant.get("id")
        out[label] = {"deployment_id": record["id"], "grant_id": GRANTS[label],
                      "grant_verified_by_owner": bool(remote.owner_tokens.get(label))}
    return out


async def _remote_settle(client: Any, meta: dict[str, Any], expected_agents: int,
                         timeout_s: float) -> dict[str, Any]:
    """Reconcile through the API until both fleets are attributed (or time runs out)."""
    start = time.perf_counter()
    seen = 0
    while time.perf_counter() - start < timeout_s:
        await client.post("/v1/agent-lineage/reconcile")
        await asyncio.sleep(30)
        total = 0
        for principal in (LEGIT, ABUSIVE):
            body = (await client.get(f"/v1/agent-lineage/principals/{principal}/summary")).json()
            data = body.get("data", body)
            total += sum(int(data.get(k) or 0) for k in ("direct_agents", "indirect_agents", "unresolved_agents"))
        seen = total
        if seen >= expected_agents:
            break
    return {"attributed_agents": seen, "expected_agents": expected_agents,
            "seconds": round(time.perf_counter() - start, 1), "settled": seen >= expected_agents}


async def run_remote(base_url: str, agents: int, readers: int, settle_timeout_s: float) -> dict[str, Any]:
    """Staging tiers: real API, workers and broker. Same fleets, signing and checks."""
    import httpx

    remote = _Remote(base_url)
    facts, meta = _fleets(agents)
    held = max(1, len(facts) // 50)
    initial, incremental = facts[:-held], facts[-held:]
    report: dict[str, Any] = {"mode": "remote", "base_url": remote.base_url, "agents": agents,
                              "facts": len(facts), **meta}
    async with httpx.AsyncClient(base_url=remote.base_url, timeout=120,
                                 headers={"X-API-Key": remote.api_key}) as client:
        report["setup"] = await _remote_setup(client, remote, meta)
        report["api_ingest"] = await _ingest(client, initial)
        report["settle_initial"] = await _remote_settle(client, meta, agents - 1, settle_timeout_s)
        stop = asyncio.Event()

        async def quiet_window() -> None:
            await asyncio.sleep(QUIET_READ_SECONDS)
            stop.set()

        report["readers_quiet"], _ = await asyncio.gather(_readers(client, meta, stop, readers), quiet_window())

        async def summaries_now() -> dict[str, dict[str, Any]]:
            out = {}
            for principal in (LEGIT, ABUSIVE):
                body = (await client.get(f"/v1/agent-lineage/principals/{principal}/summary")).json()
                out[principal] = body.get("data", body)
            return out

        before = await summaries_now()
        revoked = await client.post(f"/v1/delegations/{GRANTS['dep-abusive']}/revoke",
                                    headers=remote.owner_headers("dep-abusive"), json={})
        revoked.raise_for_status()
        late = _post_revocation_facts(meta, min(2000, max(1, meta["abusive_agents"] - 1)))
        stop = asyncio.Event()

        async def writer() -> dict[str, Any]:
            try:
                ingest = await _ingest(client, incremental + late)
                settle = await _remote_settle(client, meta, agents, settle_timeout_s)
                return {"ingest": ingest, "settle": settle}
            finally:
                stop.set()

        read_result, write_result = await asyncio.gather(_readers(client, meta, stop, readers), writer())
        report["concurrent"] = {"readers": read_result, "incremental": write_result}
        after = await summaries_now()
        report["summaries"] = {p: {k: v.get(k) for k in (
            "direct_agents", "indirect_agents", "unresolved_agents", "verified_links", "inferred_links",
            "revoked_agents", "max_delegation_depth")} for p, v in after.items()}
        report["behaviour_risk"] = _behaviour_risk(before, after)
    return report


def _get(report: dict[str, Any], *path: str) -> Any:
    for key in path:
        report = report.get(key) if isinstance(report, dict) else None
    return report


def _fmt(value: Any) -> str:
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "**no**"
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def render_ledger(payload: dict[str, Any]) -> str:
    """The ledger is rendered from measured results; it holds no hand-written numbers."""
    tiers = sorted(payload.get("tiers", {}).values(), key=lambda t: t["agents"])
    header = "| Measure | " + " | ".join(f"{t['agents']:,} agents" for t in tiers) + " |"
    rule = "|---|" + "---:|" * len(tiers)

    def row(label: str, *path: str) -> str:
        return f"| {label} | " + " | ".join(_fmt(_get(t, *path)) for t in tiers) + " |"

    def p95(phase: str, route_prefix: str) -> str:
        cells = []
        for t in tiers:
            latency = _get(t, *phase.split(".")) or {}
            latency = latency.get("latency") or {}
            values = [v.get("p95_ms") for k, v in latency.items() if k.startswith(route_prefix) and v]
            cells.append(_fmt(max(values)) if values else "–")
        return " | ".join(cells)

    machine = tiers[0]["machine"] if tiers else {}
    lines = [
        "---",
        "title: Agent Lineage End-to-End Proof Ledger",
        "slug: operations/agent-lineage-e2e-proof-ledger",
        "section: operations",
        "visibility: I",
        "audience: [architect, ops]",
        "status: experimental",
        "since_version: 0.1.0-alpha.0",
        "---",
        "",
        "# Agent Lineage End-to-End Proof Ledger",
        "",
        "Rendered by `scripts/agent_lineage_e2e_proof.py` from `agent-lineage-e2e-proof.json`. "
        "Do not edit the numbers by hand; rerun the script.",
        "",
        "This is a measurement on one machine, in one process, not a production readiness claim.",
        f"Machine: {machine.get('cpus')} CPUs, Python {machine.get('python')}, Postgres 16 and "
        "LocalStack S3 in containers on the same host.",
        "",
        "## Path",
        "",
        "Signed SDK events → `POST /v1/batch` (API-key auth, ingestion decision, deployment "
        "registry and attestation checks) → Bronze + outbox in one transaction → the real outbox "
        "relay → the Silver projector → lineage reconcile → read model, fold checkpoint to S3, a "
        "restart that restores it → HTTP readers. The broker hop (SNS/SQS) is a direct hand-off; "
        "staging runs the larger tiers with the real broker (`--base-url`).",
        "",
        "## Integrity",
        "",
        header, rule,
        row("Events sent (initial pass)", "api_ingest", "events"),
        row("Accepted", "api_ingest", "accepted"),
        row("Rejected", "api_ingest", "rejected"),
        row("Bronze rows after ingest", "counts_after_ingest", "bronze_rows"),
        row("Outbox rows after ingest", "counts_after_ingest", "outbox_rows"),
        row("Relayed to Silver", "relay_to_silver", "published"),
        row("Dead-lettered", "relay_to_silver", "dead_lettered"),
        row("Silver rows after ingest", "counts_after_ingest", "silver_rows"),
        row("Lineage nodes (final)", "counts_final", "lineage_nodes"),
        row("Trail runs (final)", "counts_final", "lineage_runs"),
        "",
        "## Throughput and recovery",
        "",
        header, rule,
        row("API ingest, events/s", "api_ingest", "events_per_second"),
        row("Relay to Silver, events/s", "relay_to_silver", "events_per_second"),
        row("Full reconcile, s", "reconcile_full", "seconds"),
        row("Checkpoint written", "reconcile_full", "checkpointed"),
        row("Restart mode", "restart", "mode"),
        row("Restart, s", "restart", "seconds"),
        row("Facts refolded on restart", "restart", "facts_applied"),
        row("Incremental reconcile, s", "concurrent", "incremental", "reconcile_seconds"),
        row("Peak RSS, MB (whole process)", "peak_rss_mb"),
        "",
        "## Readers",
        "",
        "Worst p95 over the routes in each group, in milliseconds. *Quiet* is readers alone; "
        "*under write* is readers while an incremental batch is ingested, relayed and reconciled "
        "in the same process and event loop, so it includes that contention (production runs "
        "reconcile in a separate worker).",
        "",
        header, rule,
        "| Quiet: principal summary/agents/tree | " + p95("readers_quiet", "/principals") + " |",
        "| Quiet: agent detail, trail, descendants | " + p95("readers_quiet", "/agents") + " |",
        "| Under write: principal routes | " + p95("concurrent.readers", "/principals") + " |",
        "| Under write: agent routes | " + p95("concurrent.readers", "/agents") + " |",
        row("Reader errors (quiet)", "readers_quiet", "errors"),
        row("Reader errors (under write)", "concurrent", "readers", "errors"),
        "",
        "## Risk follows behaviour, not size",
        "",
        "Both fleets run on attested deployments under delegation grants. The abusive grant "
        "allows one delegation level, the fleet issues denied high-risk actions, and its owner "
        "revokes the grant while it keeps acting. Out-of-scope agents are read before the "
        "revocation (a revoked link outranks out-of-scope).",
        "",
        header, rule,
        row("Legitimate fleet: attributed agents", "behaviour_risk", LEGIT, "attributed_agents"),
        row("Legitimate fleet: denied actions", "behaviour_risk", LEGIT, "denied_actions"),
        row("Legitimate fleet: high-risk actions", "behaviour_risk", LEGIT, "high_risk_actions"),
        row("Legitimate fleet: out-of-scope agents", "behaviour_risk", LEGIT, "out_of_scope_agents"),
        row("Legitimate fleet: activity after revocation", "behaviour_risk", LEGIT, "activity_after_revocation"),
        row("Abusive fleet: attributed agents", "behaviour_risk", ABUSIVE, "attributed_agents"),
        row("Abusive fleet: denied actions", "behaviour_risk", ABUSIVE, "denied_actions"),
        row("Abusive fleet: high-risk actions", "behaviour_risk", ABUSIVE, "high_risk_actions"),
        row("Abusive fleet: out-of-scope agents", "behaviour_risk", ABUSIVE, "out_of_scope_agents"),
        row("Abusive fleet: activity after revocation", "behaviour_risk", ABUSIVE, "activity_after_revocation"),
        row("Risk from behaviour, not size", "behaviour_risk", "risk_from_behaviour_not_size"),
        row("Legitimate verified links", "summaries", LEGIT, "verified_links"),
        row("Abusive verified links", "summaries", ABUSIVE, "verified_links"),
        "",
    ]
    return "\n".join(lines)


def _restored_without_replay(report: dict[str, Any]) -> bool:
    restart = report.get("restart") or {}
    return (report.get("reconcile_full", {}).get("checkpointed") is True
            and restart.get("mode") == "restored" and restart.get("facts_applied") == 0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agents", type=int, default=250_000)
    parser.add_argument("--readers", type=int, default=16)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--base-url", help="staging: drive a deployed API instead of the in-process app")
    parser.add_argument("--render-only", action="store_true", help="re-render the ledger from --output")
    parser.add_argument("--settle-timeout", type=float, default=7200.0,
                        help="staging: seconds to wait for workers to project and reconcile")
    args = parser.parse_args()
    if args.base_url:
        report = asyncio.run(run_remote(args.base_url, args.agents, args.readers, args.settle_timeout))
        Path(args.output).write_text(json.dumps(report, indent=2, default=str) + "\n")
        print(json.dumps(report, indent=2, default=str))
        return 0
    output = Path(args.output)
    if args.render_only:
        LEDGER.write_text(render_ledger(json.loads(output.read_text())))
        return 0
    if not DSN:
        raise SystemExit("set AGENT_LINEAGE_E2E_DSN to a migrated, empty Postgres database")
    report = asyncio.run(run(args.agents, args.readers))
    # One file accumulates every tier; the trail sample stays out of the ledger data.
    payload = json.loads(output.read_text()) if output.exists() else {"tiers": {}}
    payload.setdefault("tiers", {})[str(args.agents)] = {k: v for k, v in report.items() if k != "trail_sample"}
    payload["trail_sample"] = {"agents": args.agents, "trail": report.get("trail_sample")}
    output.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    if not _restored_without_replay(report):
        print("Checkpoint recovery failed. See restart and reconcile_full in the output.", file=sys.stderr)
        return 1
    if output.resolve() == DEFAULT_OUTPUT.resolve():
        LEDGER.write_text(render_ledger(payload))
    print(json.dumps({k: v for k, v in report.items() if k != "trail_sample"}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
