"""Local-only replay after agent_lineage_e2e_proof.py with PostgreSQL and S3.

Run against the disposable fixture tenant only. Rebuild through the real hourly
sweep and handler, then restore independent service processes under read load.
The queue and alert receiver are test doubles. No broker or external delivery.
"""
from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

READS = 25
TIMEOUT = 180


def check(ok: bool, reason: str) -> None:
    if not ok:
        raise RuntimeError(reason)


def configure_local() -> None:
    for key, schemes in (("AGENT_LINEAGE_E2E_DSN", {"postgres", "postgresql"}),
                         ("E2E_S3_ENDPOINT", {"http", "https"})):
        url = urlsplit(os.environ.get(key, ""))
        check(url.scheme in schemes and url.hostname in {"127.0.0.1", "::1"} and not url.query
              and not url.fragment and "," not in url.netloc, f"{key} must use a loopback address")
    endpoint = os.environ["E2E_S3_ENDPOINT"]
    os.environ.update(AETHER_ENV="local", OBJECT_BACKEND="s3", STORAGE_EXTERNALIZATION_ENABLED="true",
                      AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED="true", AWS_ENDPOINT_URL=endpoint,
                      AWS_ENDPOINT_URL_S3=endpoint, AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test",
                      AWS_EC2_METADATA_DISABLED="true", AWS_DEFAULT_REGION="us-east-1",
                      NO_PROXY="127.0.0.1,::1", no_proxy="127.0.0.1,::1")
    os.environ.pop("AWS_SESSION_TOKEN", None)


def timestamp(instant=None) -> str:
    return (instant or datetime.now(timezone.utc)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Queue:
    def __init__(self) -> None:
        self.pending: dict[str, tuple] = {}

    async def enqueue(self, tenant, kind, payload, *, idempotency_key):
        entry = (tenant, kind, payload)
        check(self.pending.setdefault(idempotency_key, entry) == entry, "job key collision")


async def scheduled(proof, scope, at: datetime) -> tuple[dict, dict]:
    from actions.agent_lineage import jobs
    from workers.jobs.handlers import HANDLER_REGISTRY, JobContext

    jobs.register_agent_lineage_handlers()
    queue = Queue()
    tenants = AsyncMock(return_value=[proof.TENANT])
    now = at
    hour = now.hour
    for _ in range(2):
        await jobs.sweep_once(now, tenants=tenants, jobs=queue)
    expected = f"agent_lineage:{proof.TENANT}:{now:%Y%m%d%H}"
    check(list(queue.pending) == [expected], "missing or duplicate scheduled work")
    tenant, kind, payload = queue.pending[expected]
    check(tenant == proof.TENANT and kind == jobs.JOB_TYPE and payload == {"full": hour == 3},
          "wrong scope or schedule")
    ctx = JobContext(job_id=expected, tenant_id=tenant, correlation_id=expected, worker_id=str(os.getpid()),
                     heartbeat=AsyncMock(return_value=True), emit_event=AsyncMock())
    started = timestamp()
    result = await HANDLER_REGISTRY[kind](payload, ctx)
    check(result.status == "succeeded", "handler failed")
    return result.result, {**scope, "jobId": ctx.job_id, "type": kind, "key": expected, "full": payload["full"],
                           "scheduled": timestamp(at), "started": started, "finished": timestamp(),
                           "status": result.status}


async def snapshot(proof, service) -> list[dict]:
    rows = []
    for principal in (proof.LEGIT, proof.ABUSIVE):
        row = await service.repo.summary(proof.TENANT, principal)
        check(bool(row) and row.get("tenant_id") == proof.TENANT and row.get("principal_entity_id") == principal,
              "missing or foreign summary")
        activity = row["activity"]
        check(activity["agent_count"] > 0 and activity["event_count"] > 0, "empty population")
        rows.append({key: activity[key] for key in (
            "agent_count", "event_count", "denied_event_count", "out_of_scope_agents", "revoked_agent_activity")})
    return rows


def local_receipt(scope: dict, signal_id: str) -> tuple[dict, list]:
    # An in-memory receiver records delivery, then loses the first acknowledgement.
    # A caller retry must return the same receipt. No endpoint or credentials.
    alert = {**scope, "alertId": signal_id, "correlation": uuid.uuid4().hex, "destination": "local-inbox",
             "sent": timestamp(), "attempts": 2}
    inbox: dict[str, dict] = {}
    for _ in range(alert["attempts"]):
        inbox.setdefault(signal_id, {**alert, "status": "received", "receiptId": uuid.uuid4().hex,
                                     "received": timestamp()})
    return alert, list(inbox.values())


async def checkpoint_key(tenant: str) -> str:
    from actions.agent_lineage.checkpoint import FoldCheckpointIndex

    row = await FoldCheckpointIndex().find_by_id(tenant)
    check(bool(row) and bool(row.get("saved_at")) and row["facts_seen"] > 0, "missing persisted checkpoint")
    return f'{row["generation"]}/{row["saved_at"]}'


async def prepare(scope: dict) -> tuple[dict, dict]:
    import agent_lineage_e2e_proof as proof
    from actions.agent_lineage.service import get_service
    from intelligence.risk360.fanout import assess_principal, signals_from_assessment
    from repositories.repos import close_pool, get_pool

    pool = await get_pool()
    try:
        before = await proof._counts(pool)
        check(all(type(v) is int and v > 0 for v in before.values()),
              "run the local lineage fixture first")
        service = await get_service()
        original = await snapshot(proof, service)
        check(original[1]["revoked_agent_activity"] > 0, "missing revocation fixture")
        at = (datetime.now(timezone.utc) - timedelta(days=1)).replace(hour=3, minute=0, second=0, microsecond=0)
        result, full = await scheduled(proof, scope, at)
        check(result["mode"] == "full" and result["checkpointed"] is True, "full checkpoint missing")
        delta, incremental = await scheduled(proof, scope, at + timedelta(hours=1))
        check(delta["mode"] == "incremental" and delta["facts_applied"] == 0, "duplicate sweep effects")
        baseline = await snapshot(proof, service)
        summary = await service.repo.summary(proof.TENANT, proof.ABUSIVE)
        signals = signals_from_assessment(summary, assess_principal(summary))
        revoked = [s for s in signals if s.source.endswith(".revoked_agent_activity")
                   and s.tenant_id == proof.TENANT and s.subject_id == proof.ABUSIVE]
        check(len(revoked) == 1, "missing scoped revocation signal")
        alert, receipts = local_receipt(scope, revoked[0].signal_id)
        counts = await proof._counts(pool)
        check(counts["lineage_nodes"] > 0 and counts["lineage_runs"] > 0, "empty projection")
        return ({"summaries": baseline, "counts": counts, "checkpoint": await checkpoint_key(proof.TENANT)},
                {"jobs": [full, incremental], "alert": alert, "receipts": receipts})
    finally:
        await close_pool()


async def replica(pipe, expected: dict) -> None:
    import agent_lineage_e2e_proof as proof
    from actions.agent_lineage.service import get_service
    from repositories.repos import close_pool, get_pool

    pool = await get_pool()
    try:
        service = await get_service()
        pipe.send(("ready", os.getpid()))
        check(pipe.poll(TIMEOUT) and pipe.recv() == "go", "start barrier failed")
        started = time.monotonic()
        restored = await service.reconcile(proof.TENANT)
        check(restored["mode"] == "restored" and restored["facts_applied"] == 0, "unexpected full or delta replay")
        # Restoration can finish at different times. Only start measuring
        # reads after both processes have independently restored the fold.
        pipe.send(("restored", os.getpid()))
        check(pipe.poll(TIMEOUT) and pipe.recv() == "read", "read barrier failed")
        start_at = timestamp()
        for _ in range(READS):
            check(await snapshot(proof, service) == expected["summaries"], "replica summary drift")
        finished = timestamp()
        key = await checkpoint_key(proof.TENANT)
        check(key == expected["checkpoint"], "replica used a different checkpoint")
        check(await proof._counts(pool) == expected["counts"], "row counts changed during restore")
        pipe.send(("ok", {"pid": os.getpid(), "reads": 2 * READS, "facts_applied": restored["facts_applied"],
                          "mode": restored["mode"], "matched": True, "started": start_at, "finished": finished,
                          "checkpoint": key,
                          "errors": 0,
                          "seconds": round(time.monotonic() - started, 4)}))
    finally:
        await close_pool()


def child(pipe, expected: dict) -> None:
    try:
        asyncio.run(replica(pipe, expected))
    finally:
        pipe.close()


def wave(expected: dict) -> list[dict]:
    ctx = multiprocessing.get_context("spawn")
    workers: list[tuple[Any, Any]] = []
    try:
        for _ in range(2):
            parent, remote = ctx.Pipe()
            process = ctx.Process(target=child, args=(remote, expected))
            process.start()
            remote.close()
            workers.append((process, parent))
        for process, pipe in workers:
            check(pipe.poll(TIMEOUT) and pipe.recv() == ("ready", process.pid), "replica not ready")
        for _, pipe in workers:
            pipe.send("go")
        for process, pipe in workers:
            check(pipe.poll(TIMEOUT) and pipe.recv() == ("restored", process.pid), "replica did not restore")
        for _, pipe in workers:
            pipe.send("read")
        results = []
        for process, pipe in workers:
            check(pipe.poll(TIMEOUT), "replica timeout")
            status, report = pipe.recv()
            process.join(TIMEOUT)
            check(status == "ok" and process.exitcode == 0, "replica failed")
            results.append(report)
        check(max(row["started"] for row in results) < min(row["finished"] for row in results),
              "reads did not overlap")
        return results
    finally:
        for process, pipe in workers:
            pipe.close()
            if process.is_alive():
                process.terminate()
                process.join(5)


if __name__ == "__main__":
    configure_local()
    import agent_lineage_e2e_proof as local_proof

    scope = {"environment": "local", "revision": "working-tree", "tenant": local_proof.TENANT,
             "runId": uuid.uuid4().hex}
    baseline, evidence = asyncio.run(prepare(scope))
    recovery = {**scope, "checkpoint": baseline["checkpoint"], "counts": baseline["counts"],
                "simultaneous": wave(baseline), "restart": wave(baseline)}
    with Path("lineage-rehearsal-" + scope["runId"] + ".json").open("x", encoding="utf-8") as output:
        json.dump({**scope, **evidence, "certified": False, "recovery": recovery, "minimumReads": 2 * READS,
                   "withinMs": 1000}, output, indent=2)
    print(output.name)
