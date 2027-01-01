"""
Durable repository for the hosted Agent Layer control plane.

The controller architecture remains in the Agent Layer package; this repository
is the backend/Kyber-facing durable state boundary. It uses the shared store
abstraction so local mode remains in-memory while hosted modes require Redis (or
an explicit AETHER_ALLOW_INMEMORY_STORE override).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from shared.common.all_rows import allows_all_rows
from shared.common.common import BadRequestError, ConflictError
from shared.logger.logger import metrics
from shared.store import DurableStore, get_store


# The one key that stops the agent for every tenant. Never a real tenant id.
FLEET_TENANT = "*"
# A controller heartbeat older than this is treated as stale (worker likely dead)
# so a one-off "healthy" beat can't mark a controller healthy forever.
HEARTBEAT_STALE_SECONDS = int(os.getenv("AGENT_HEARTBEAT_STALE_SECONDS", "90"))
# A worker run stuck in queued/running without a heartbeat for this long is
# considered stuck; sweep_stale_runs() marks it stale for operator recovery.
RUN_STALE_SECONDS = int(os.getenv("AGENT_RUN_STALE_SECONDS", "900"))
# Objective statuses from which a dispatch / resume must not silently revive work.
TERMINAL_OBJECTIVE_STATUSES = {"completed", "failed", "cancelled"}


OBJECTIVE_STATUSES = {"queued", "active", "paused", "blocked", "awaiting_review", "completed", "failed", "cancelled"}
REVIEW_STATUSES = {"pending", "approved", "rejected", "committed", "quarantined", "rolled_back"}
MUTATION_STATUSES = {
    "staged", "approved", "rejected", "committed", "quarantined", "rolled_back",
    "failed_commit",
    # Rollback verification outcomes (see mutation_commit.rollback_mutation):
    # rolled_back            → inverse applied AND verified absent from the graph
    # rollback_repair_required → inverse issued but graph still shows the artifact
    #                            or verification is unavailable (durable repair task)
    "rollback_repair_required",
}
# How long an operator approval remains valid before a commit must be re-approved.
# Bounds the window in which a stale approval could commit against a graph that has
# since moved on; the operator re-approves to reset it.
APPROVAL_TTL_SECONDS = int(os.getenv("AETHER_AGENT_APPROVAL_TTL_SECONDS", "3600"))
# Worker run lifecycle: queued → running → completed | failed | retry.
# dispatch_failed marks runs whose queue publish failed (hosted fail-closed);
# stale marks runs swept after exceeding RUN_STALE_SECONDS without progress.
RUN_STATUSES = {"queued", "running", "completed", "failed", "retry", "stale", "dispatch_failed"}
# Runs in these states still occupy a worker slot / block idempotent re-dispatch.
ACTIVE_RUN_STATUSES = {"queued", "running"}
MUTATION_CLASSES = {1, 2, 3, 4, 5}
CONTROLLERS = [
    "governance",
    "nous",
    "intake",
    "discovery",
    "enrichment",
    "verification",
    "commit",
    "recovery",
    "kinesis",
    "catalyst",
    "cycle",
]
QUEUES = ["default", "discovery", "enrichment", "verification", "commit", "recovery"]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _age_seconds(iso_ts: str | None) -> float:
    """Seconds since an ISO-8601 timestamp; +inf when unparseable/missing."""
    if not iso_ts:
        return float("inf")
    try:
        ts = datetime.fromisoformat(iso_ts)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - ts).total_seconds()
    except (ValueError, TypeError):
        return float("inf")


def stable_idempotency_key(tenant_id: str, payload: dict[str, Any]) -> str:
    raw = json.dumps({"tenant_id": tenant_id, "payload": payload}, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def objective_request_fingerprint(
    tenant_id: str,
    goal: str,
    objective_type: str,
    severity: str,
    priority: int,
    payload: dict[str, Any],
) -> str:
    """Hash the semantic objective request bound to its idempotency key.

    Payloads are sanitized before hashing to match the durable representation;
    secret-shaped values are never needed to distinguish objective retries.
    """
    return stable_idempotency_key(tenant_id, {
        "goal": goal,
        "objective_type": objective_type,
        "severity": severity,
        "priority": priority,
        "payload": sanitize_payload(payload),
    })


OBJECTIVE_CLAIM_STALE_SECONDS = 30
# How long an identical request waits for the first one to finish writing.
OBJECTIVE_WRITE_WAIT_SECONDS = 2.0


def objective_claim_key(tenant_id: str, idempotency_key: str) -> str:
    """Durable key for one tenant's use of one objective idempotency key."""
    digest = hashlib.sha256(f"{tenant_id}\x1f{idempotency_key}".encode("utf-8")).hexdigest()
    return f"objclaim:{digest}"


def _claim_is_stale(claim: dict[str, Any]) -> bool:
    try:
        claimed_at = datetime.fromisoformat(str(claim.get("claimed_at", "")))
    except ValueError:
        return True
    if claimed_at.tzinfo is None:
        claimed_at = claimed_at.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - claimed_at).total_seconds()
    return age > OBJECTIVE_CLAIM_STALE_SECONDS


def target_key_for(target: dict[str, Any] | None) -> str:
    """Stable identity of the canonical object a mutation writes.

    Optimistic-concurrency versions are tracked per this key so two mutations
    aimed at the same vertex/edge cannot both commit against the same base
    version — the second is rejected as stale.
    """
    target = target or {}
    kind = target.get("kind")
    if kind == "vertex":
        return f"vertex:{target.get('vertex_type', '')}:{target.get('vertex_id', '')}"
    if kind == "edge":
        return (
            f"edge:{target.get('edge_type', '')}:"
            f"{target.get('from_vertex_id', '')}->{target.get('to_vertex_id', '')}"
        )
    return f"other:{json.dumps(target, sort_keys=True, default=str)}"


def mutation_fingerprint(mutation: dict[str, Any]) -> str:
    """Content hash of the committable payload of a staged mutation.

    An operator approval is bound to this fingerprint; if the target/diff/class
    changes after approval the fingerprint changes and the commit is refused
    until the operator re-approves the modified content.
    """
    committable = {
        "mutation_class": mutation.get("mutation_class"),
        "operation": mutation.get("operation"),
        "target": mutation.get("target") or {},
        "diff": mutation.get("diff") or {},
    }
    raw = json.dumps(committable, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def sanitize_payload(value: Any) -> Any:
    """Remove obvious secrets before persisting events/review payloads."""
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in value.items():
            lowered = key.lower()
            if any(token in lowered for token in ("secret", "token", "password", "api_key", "apikey", "authorization")):
                clean[key] = "[redacted]"
            else:
                clean[key] = sanitize_payload(item)
        return clean
    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]
    return value


_ERROR_MAX_LENGTH = 2000


def sanitize_error(error: Any) -> str:
    """Bound and sanitize a worker-supplied error before persisting it.

    Workers report free-form strings; cap the length so a runaway traceback
    can't bloat the store, and run dict/list errors through sanitize_payload
    so secret-shaped keys are redacted.
    """
    if error is None:
        return ""
    if isinstance(error, (dict, list)):
        error = json.dumps(sanitize_payload(error), default=str)
    text = str(error)
    return text[:_ERROR_MAX_LENGTH]


class AgentRuntimeRepository:
    """Tenant-scoped durable state access for objectives, reviews and workers."""

    def __init__(self) -> None:
        self.objectives: DurableStore = get_store("agent_objectives")
        self.plans: DurableStore = get_store("agent_plans")
        self.steps: DurableStore = get_store("agent_plan_steps")
        self.checkpoints: DurableStore = get_store("agent_checkpoints")
        self.events: DurableStore = get_store("agent_events")
        self.review_batches: DurableStore = get_store("agent_review_batches")
        self.staged_mutations: DurableStore = get_store("agent_staged_mutations")
        self.heartbeats: DurableStore = get_store("agent_controller_heartbeats")
        self.worker_runs: DurableStore = get_store("agent_worker_runs")
        self.catalyst_triggers: DurableStore = get_store("catalyst_wake_triggers")
        self.control: DurableStore = get_store("agent_control")
        # Optimistic-concurrency version counter per canonical target (see
        # target_key_for) and the durable repair queue opened when a rollback
        # inverse cannot be verified against the graph.
        self.canonical_versions: DurableStore = get_store("agent_canonical_versions")
        self.repair_tasks: DurableStore = get_store("agent_rollback_repairs")
        # One record per (tenant, idempotency key), claimed with a conditional
        # write before the objective exists, so simultaneous first requests
        # cannot create two objectives for the same key.
        self.objective_claims: DurableStore = get_store("agent_objective_idempotency")

    async def append_event(
        self,
        tenant_id: str,
        event_type: str,
        source: str,
        payload: dict[str, Any] | None = None,
        objective_id: str = "",
        actor_id: str = "system",
        request_id: str = "",
    ) -> dict[str, Any]:
        event = {
            "event_id": new_id("evt"),
            "tenant_id": tenant_id,
            "objective_id": objective_id,
            "event_type": event_type,
            "source": source,
            "actor_id": actor_id,
            "request_id": request_id,
            "payload": sanitize_payload(payload or {}),
            "created_at": utc_now(),
        }
        await self.events.set(event["event_id"], event)
        await self.events.append_list(tenant_id, event)
        if objective_id:
            # Maintain a per-objective list so an objective's timeline can be
            # read in full without scanning the namespace or being capped by
            # unrelated tenant events.
            await self.events.append_list(f"obj:{objective_id}", event)
        return event

    async def create_objective(
        self,
        tenant_id: str,
        goal: str,
        objective_type: str,
        severity: str,
        priority: int,
        payload: dict[str, Any],
        opened_by: str,
        idempotency_key: str,
        request_id: str,
    ) -> dict[str, Any]:
        fingerprint = objective_request_fingerprint(
            tenant_id, goal, objective_type, severity, priority, payload,
        )
        # Objectives created before claims existed are found by scan.
        existing = await self.objectives.find(tenant_id=tenant_id, idempotency_key=idempotency_key)
        if existing:
            for row in existing:
                recorded_fingerprint = objective_request_fingerprint(
                    tenant_id,
                    str(row.get("goal", "")),
                    str(row.get("type", "")),
                    str(row.get("severity", "")),
                    int(row.get("priority", 0) or 0),
                    row.get("payload") if isinstance(row.get("payload"), dict) else {},
                )
                if recorded_fingerprint != fingerprint:
                    raise ConflictError(
                        "Idempotency key was already used for different objective content",
                        details={"kind": "idempotency_conflict", "resource": "objective"},
                    )
            return existing[0]

        now = utc_now()
        safe_payload = sanitize_payload(payload)
        objective = {
            "objective_id": new_id("obj"),
            "tenant_id": tenant_id,
            "type": objective_type,
            "goal": goal,
            "severity": severity,
            "priority": priority,
            "status": "queued",
            "payload": safe_payload,
            "opened_by": opened_by,
            "idempotency_key": idempotency_key,
            "created_at": now,
            "updated_at": now,
            "paused_at": None,
            "cancelled_at": None,
        }
        claim_key = objective_claim_key(tenant_id, idempotency_key)
        candidate = {
            "tenant_id": tenant_id,
            "idempotency_key": idempotency_key,
            "fingerprint": fingerprint,
            "objective": objective,
            "claimed_at": now,
        }
        claim = await self.objective_claims.atomic_update(
            claim_key, lambda current: current if current is not None else candidate,
        )
        claimed = claim.get("objective") or {}
        if claimed.get("objective_id") != objective["objective_id"]:
            # Another request owns this key.
            if claim.get("fingerprint") != fingerprint:
                raise ConflictError(
                    "Idempotency key was already used for different objective content",
                    details={"kind": "idempotency_conflict", "resource": "objective"},
                )
            stored = await self.objectives.get(str(claimed.get("objective_id", "")))
            if stored is not None:
                return stored
            if not _claim_is_stale(claim):
                return await self._written_objective(str(claimed.get("objective_id", "")))
            # The owner stopped between claiming and writing. One caller at a
            # time takes over its write under an expiring lease; the others
            # wait for it. A lease whose holder also stopped expires
            # after the same stale window, so the key always recovers.
            repair_token = new_id("repair")
            repair_at = utc_now()

            def _take_lease(current: Optional[dict[str, Any]]) -> dict[str, Any]:
                record = current or claim
                held = record.get("repair_token")
                if held and not _claim_is_stale({"claimed_at": record.get("repair_started_at")}):
                    return record
                return {**record, "repair_token": repair_token, "repair_started_at": repair_at}

            taken = await self.objective_claims.atomic_update(claim_key, _take_lease)
            if taken.get("repair_token") != repair_token:
                return await self._written_objective(str(claimed.get("objective_id", "")))
            try:
                return await self._write_new_objective(claimed, opened_by, request_id)
            except Exception:
                # Release the lease so the next request can retry at once.
                await self.objective_claims.atomic_update(
                    claim_key,
                    lambda current: (
                        {k: v for k, v in current.items() if k not in {"repair_token", "repair_started_at"}}
                        if current and current.get("repair_token") == repair_token
                        else current or claim
                    ),
                )
                raise
        return await self._write_new_objective(objective, opened_by, request_id)

    async def _written_objective(self, objective_id: str) -> dict[str, Any]:
        """The objective another request is writing, once it is stored.

        Handing it out sooner lets the caller stage its review, and the owner's
        write would then put the status back to ``queued``.
        """
        deadline = asyncio.get_running_loop().time() + OBJECTIVE_WRITE_WAIT_SECONDS
        while (stored := await self.objectives.get(objective_id)) is None:
            if asyncio.get_running_loop().time() >= deadline:
                raise ConflictError(
                    "The same objective is still being created; try again",
                    details={"kind": "objective_in_progress", "resource": "objective"},
                )
            await asyncio.sleep(0.02)
        return stored

    async def _write_new_objective(
        self, objective: dict[str, Any], opened_by: str, request_id: str,
    ) -> dict[str, Any]:
        tenant_id = objective["tenant_id"]
        now = objective["created_at"]
        await self.objectives.set(objective["objective_id"], objective)
        plan = {
            "plan_id": new_id("plan"),
            "tenant_id": tenant_id,
            "objective_id": objective["objective_id"],
            "status": "planned",
            "steps": [],
            "created_at": now,
            "updated_at": now,
        }
        await self.plans.set(plan["plan_id"], plan)
        await self.append_event(tenant_id, "objective.created", "intake", objective, objective["objective_id"], opened_by, request_id)
        return objective

    async def get_objective(self, tenant_id: str, objective_id: str) -> dict[str, Any] | None:
        objective = await self.objectives.get(objective_id)
        if not objective or objective.get("tenant_id") != tenant_id:
            return None
        return objective

    async def list_objectives(self, tenant_id: str, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        rows = await self.objectives.find(**filters)
        rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def count_objectives(self, tenant_id: str, status: str | None = None) -> int:
        # Uncapped count for health snapshots — list_objectives slices to a
        # limit, which would under-report backlog in large tenants.
        if status:
            return await self.objectives.count(tenant_id=tenant_id, status=status)
        return await self.objectives.count(tenant_id=tenant_id)

    async def count_review_batches(self, tenant_id: str, status: str | None = None) -> int:
        if status:
            return await self.review_batches.count(tenant_id=tenant_id, status=status)
        return await self.review_batches.count(tenant_id=tenant_id)

    async def transition_objective(self, tenant_id: str, objective_id: str, action: str, actor_id: str, request_id: str, reason: str = "") -> dict[str, Any] | None:
        objective = await self.get_objective(tenant_id, objective_id)
        if objective is None:
            return None
        current = objective.get("status")
        # Guard illegal lifecycle transitions so a stray request can't revive a
        # terminal objective (e.g. resuming a cancelled one) or pause finished work.
        allowed_from = {
            "pause": {"queued", "active", "awaiting_review", "blocked"},
            "resume": {"paused"},
            "cancel": {"queued", "active", "paused", "awaiting_review", "blocked"},
        }
        if current not in allowed_from[action]:
            raise ConflictError(f"Cannot {action} objective in status '{current}'")
        status_map = {"pause": "paused", "resume": "active", "cancel": "cancelled"}
        # Explicit event names — f"{action}d" would emit "objective.canceld" for cancel.
        event_map = {"pause": "objective.paused", "resume": "objective.resumed", "cancel": "objective.cancelled"}
        objective["status"] = status_map[action]
        objective["updated_at"] = utc_now()
        if action == "pause":
            objective["paused_at"] = objective["updated_at"]
        if action == "cancel":
            objective["cancelled_at"] = objective["updated_at"]
        await self.objectives.set(objective_id, objective)
        payload = {"status": objective["status"]}
        if reason:
            # Preserve the operator's justification on the audit/timeline event.
            payload["reason"] = sanitize_payload({"reason": reason}).get("reason", "")
        await self.append_event(tenant_id, event_map[action], "operator", payload, objective_id, actor_id, request_id)
        return objective

    async def record_dispatch(self, tenant_id: str, objective_id: str, controller: str, actor_id: str, request_id: str) -> dict[str, Any] | None:
        objective = await self.get_objective(tenant_id, objective_id)
        if objective is None:
            return None
        current = objective.get("status")
        # Only dispatch objectives that are actually runnable. This blocks paused,
        # cancelled/terminal, AND awaiting_review/blocked — so dispatch can't
        # bypass the human review gate or undo a rejection.
        if current not in {"queued", "active"}:
            raise ConflictError(f"Cannot dispatch objective in status '{current}'")
        idem = stable_idempotency_key(tenant_id, {"objective_id": objective_id, "controller": controller})
        # Idempotent retries / double-clicks reuse the in-flight run instead of
        # queuing duplicate work for the same objective+controller.
        existing = [
            r for r in await self.worker_runs.find(tenant_id=tenant_id, objective_id=objective_id)
            if r.get("idempotency_key") == idem and r.get("status") in {"queued", "running"}
        ]
        if existing:
            return {"run": existing[0], "created": False}
        now = utc_now()
        objective["status"] = "active"
        objective["updated_at"] = now
        await self.objectives.set(objective_id, objective)
        run = {
            "run_id": new_id("run"),
            "tenant_id": tenant_id,
            "objective_id": objective_id,
            "controller": controller,
            "queue": queue_for_controller(controller),
            "status": "queued",
            "attempt": 1,
            "idempotency_key": idem,
            "created_at": now,
            "updated_at": now,
            "heartbeat_at": now,
            "error": None,
        }
        await self.worker_runs.set(run["run_id"], run)
        await self.append_event(tenant_id, "step.dispatched", controller, run, objective_id, actor_id, request_id)
        return {"run": run, "created": True}

    # ── Worker run lifecycle (execution bridge) ──────────────────────────

    async def get_run(self, tenant_id: str, run_id: str) -> dict[str, Any] | None:
        run = await self.worker_runs.get(run_id)
        if not run or run.get("tenant_id") != tenant_id:
            return None
        return run

    @allows_all_rows
    async def list_runs(
        self,
        tenant_id: str,
        status: str | None = None,
        objective_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        if objective_id:
            filters["objective_id"] = objective_id
        rows = await self.worker_runs.find(**filters)
        rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def count_runs(self, tenant_id: str, status: str | None = None) -> int:
        if status:
            return await self.worker_runs.count(tenant_id=tenant_id, status=status)
        return await self.worker_runs.count(tenant_id=tenant_id)

    async def start_run(
        self, tenant_id: str, run_id: str, worker_id: str = "", request_id: str = ""
    ) -> dict[str, Any] | None:
        run = await self.get_run(tenant_id, run_id)
        if run is None:
            return None
        current = run.get("status")
        if current == "running":
            # Idempotent re-start (worker retry after acks_late redelivery):
            # refresh the heartbeat instead of failing the callback.
            run["heartbeat_at"] = utc_now()
            run["updated_at"] = run["heartbeat_at"]
            await self.worker_runs.set(run_id, run)
            return run
        if current not in {"queued", "retry"}:
            raise ConflictError(f"Cannot start run in status '{current}'")
        now = utc_now()
        run["status"] = "running"
        run["started_at"] = now
        run["heartbeat_at"] = now
        run["updated_at"] = now
        if worker_id:
            run["worker_id"] = worker_id
        await self.worker_runs.set(run_id, run)
        await self.append_event(
            tenant_id, "run.started", run.get("controller", "worker"),
            {"run_id": run_id, "status": "running", "worker_id": worker_id},
            run.get("objective_id", ""), worker_id or "worker", request_id,
        )
        return run

    async def complete_run(
        self,
        tenant_id: str,
        run_id: str,
        output: dict[str, Any] | None = None,
        actor_id: str = "worker",
        request_id: str = "",
    ) -> dict[str, Any] | None:
        run = await self.get_run(tenant_id, run_id)
        if run is None:
            return None
        current = run.get("status")
        if current == "completed":
            return run  # idempotent duplicate completion callback
        if current not in {"queued", "running", "retry"}:
            raise ConflictError(f"Cannot complete run in status '{current}'")
        now = utc_now()
        run["status"] = "completed"
        run["completed_at"] = now
        run["heartbeat_at"] = now
        run["updated_at"] = now
        run["output"] = sanitize_payload(output or {})
        run["error"] = None
        await self.worker_runs.set(run_id, run)
        await self.append_event(
            tenant_id, "run.completed", run.get("controller", "worker"),
            {"run_id": run_id, "status": "completed", "output": run["output"]},
            run.get("objective_id", ""), actor_id, request_id,
        )
        return run

    async def fail_run(
        self,
        tenant_id: str,
        run_id: str,
        error: Any = "",
        retry: bool = False,
        actor_id: str = "worker",
        request_id: str = "",
    ) -> dict[str, Any] | None:
        run = await self.get_run(tenant_id, run_id)
        if run is None:
            return None
        current = run.get("status")
        if current in {"completed", "failed"} and not retry:
            return run  # idempotent duplicate failure callback
        if current not in {"queued", "running", "retry", "failed"}:
            raise ConflictError(f"Cannot fail run in status '{current}'")
        now = utc_now()
        run["status"] = "retry" if retry else "failed"
        run["error"] = sanitize_error(error)
        run["heartbeat_at"] = now
        run["updated_at"] = now
        if retry:
            run["attempt"] = int(run.get("attempt", 1) or 1) + 1
        else:
            run["failed_at"] = now
        await self.worker_runs.set(run_id, run)
        await self.append_event(
            tenant_id, "run.retry" if retry else "run.failed", run.get("controller", "worker"),
            {"run_id": run_id, "status": run["status"], "error": run["error"], "attempt": run["attempt"]},
            run.get("objective_id", ""), actor_id, request_id,
        )
        return run

    async def mark_run_dispatch_failed(
        self, tenant_id: str, run_id: str, reason: str, actor_id: str = "system", request_id: str = ""
    ) -> dict[str, Any] | None:
        """Record that the queue publish for a freshly created run failed."""
        run = await self.get_run(tenant_id, run_id)
        if run is None:
            return None
        now = utc_now()
        run["status"] = "dispatch_failed"
        run["error"] = sanitize_error(reason)
        run["updated_at"] = now
        await self.worker_runs.set(run_id, run)
        await self.append_event(
            tenant_id, "run.dispatch_failed", run.get("controller", "worker"),
            {"run_id": run_id, "status": "dispatch_failed", "error": run["error"]},
            run.get("objective_id", ""), actor_id, request_id,
        )
        return run

    async def list_stuck_runs(
        self, tenant_id: str, stale_seconds: int | None = None
    ) -> list[dict[str, Any]]:
        """Runs still queued/running whose last progress signal is too old."""
        threshold = RUN_STALE_SECONDS if stale_seconds is None else stale_seconds
        stuck: list[dict[str, Any]] = []
        for status in sorted(ACTIVE_RUN_STATUSES):
            for run in await self.worker_runs.find(tenant_id=tenant_id, status=status):
                reference = run.get("heartbeat_at") or run.get("updated_at") or run.get("created_at")
                if _age_seconds(reference) > threshold:
                    stuck.append(run)
        stuck.sort(key=lambda row: row.get("created_at", ""))
        return stuck

    async def sweep_stale_runs(
        self, tenant_id: str, actor_id: str = "system", request_id: str = ""
    ) -> list[dict[str, Any]]:
        """Mark stuck runs stale so operators (or recovery) can replay them."""
        swept: list[dict[str, Any]] = []
        for run in await self.list_stuck_runs(tenant_id):
            now = utc_now()
            run["status"] = "stale"
            run["stale_at"] = now
            run["updated_at"] = now
            await self.worker_runs.set(run["run_id"], run)
            await self.append_event(
                tenant_id, "run.stale", run.get("controller", "worker"),
                {"run_id": run["run_id"], "status": "stale"},
                run.get("objective_id", ""), actor_id, request_id,
            )
            swept.append(run)
        return swept

    async def replay_run(
        self, tenant_id: str, run_id: str, actor_id: str = "operator", request_id: str = ""
    ) -> dict[str, Any] | None:
        """Create a fresh queued run carrying the same envelope as run_id.

        The new run reuses objective/controller/queue but gets a fresh
        idempotency-key suffix so record_dispatch-style dedupe does not
        collapse it back onto the dead run.
        """
        source = await self.get_run(tenant_id, run_id)
        if source is None:
            return None
        if source.get("status") in ACTIVE_RUN_STATUSES:
            raise ConflictError("Cannot replay a run that is still queued/running")
        objective = await self.get_objective(tenant_id, source.get("objective_id", ""))
        if objective is None or objective.get("status") not in {"queued", "active"}:
            raise ConflictError("Cannot replay a run whose objective is not runnable")
        now = utc_now()
        replay = {
            "run_id": new_id("run"),
            "tenant_id": tenant_id,
            "objective_id": source.get("objective_id"),
            "controller": source.get("controller"),
            "queue": source.get("queue", "default"),
            "status": "queued",
            "attempt": 1,
            "idempotency_key": f"{source.get('idempotency_key', '')}:replay:{uuid.uuid4().hex[:8]}",
            "replay_of": run_id,
            "created_at": now,
            "updated_at": now,
            "heartbeat_at": now,
            "error": None,
        }
        await self.worker_runs.set(replay["run_id"], replay)
        await self.append_event(
            tenant_id, "run.replayed", replay.get("controller", "worker"),
            {"run_id": replay["run_id"], "replay_of": run_id},
            replay.get("objective_id", ""), actor_id, request_id,
        )
        return replay

    async def prune_runs(self, tenant_id: str, keep_days: int = 30) -> int:
        """Retention: delete terminal runs older than keep_days.

        Timeline/audit events are never touched — only the run rows themselves.
        Active (queued/running) runs are always kept.
        """
        cutoff_seconds = max(0, keep_days) * 86400
        pruned = 0
        for run in await self.worker_runs.find(tenant_id=tenant_id):
            if run.get("status") in ACTIVE_RUN_STATUSES:
                continue
            if _age_seconds(run.get("created_at")) > cutoff_seconds:
                await self.worker_runs.delete(run["run_id"])
                pruned += 1
        return pruned

    async def run_counts(self, tenant_id: str) -> dict[str, int]:
        """Point-in-time run counts for health snapshots (uncapped)."""
        counts = {
            status: await self.worker_runs.count(tenant_id=tenant_id, status=status)
            for status in sorted(RUN_STATUSES)
        }
        counts["stuck"] = len(await self.list_stuck_runs(tenant_id))
        return counts

    async def heartbeat(self, tenant_id: str, controller: str, status: str, queue_depth: int, worker_id: str, metadata: dict[str, Any], request_id: str) -> dict[str, Any]:
        heartbeat = {
            "heartbeat_id": f"{tenant_id}:{controller}:{worker_id}",
            "tenant_id": tenant_id,
            "controller": controller,
            "worker_id": worker_id,
            "status": status,
            "queue_depth": max(0, queue_depth),
            "metadata": sanitize_payload(metadata),
            "updated_at": utc_now(),
        }
        await self.heartbeats.set(heartbeat["heartbeat_id"], heartbeat)
        await self.append_event(tenant_id, "controller.heartbeat", controller, heartbeat, "", worker_id, request_id)
        return heartbeat

    async def controller_status(self, tenant_id: str) -> list[dict[str, Any]]:
        heartbeats = await self.heartbeats.find(tenant_id=tenant_id)
        now = utc_now()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in heartbeats:
            grouped.setdefault(row.get("controller"), []).append(row)
        statuses: list[dict[str, Any]] = []
        for controller in CONTROLLERS:
            rows = grouped.get(controller, [])
            if not rows:
                statuses.append({
                    "tenant_id": tenant_id, "controller": controller, "worker_id": None,
                    "status": "unknown", "queue_depth": 0, "worker_count": 0,
                    "workers": [], "metadata": {}, "updated_at": now,
                })
                continue
            workers: list[dict[str, Any]] = []
            total_depth = 0
            live_states: list[str] = []
            for r in rows:
                # Horizontally-scaled workers each heartbeat under their own
                # worker_id; sum their depths and expire stale rows instead of
                # collapsing to one arbitrary record.
                stale = _age_seconds(r.get("updated_at")) > HEARTBEAT_STALE_SECONDS
                wstatus = "stale" if stale else r.get("status", "unknown")
                depth = int(r.get("queue_depth", 0) or 0)
                # Keep the stale worker row for visibility, but exclude its last
                # reported depth from the live queue total — otherwise a dead
                # worker shows phantom backlog forever.
                if not stale:
                    total_depth += depth
                live_states.append(wstatus)
                workers.append({
                    "worker_id": r.get("worker_id"), "status": wstatus,
                    "queue_depth": depth, "updated_at": r.get("updated_at"), "stale": stale,
                })
            if any(s == "healthy" for s in live_states):
                agg = "healthy"
            elif any(s not in ("stale", "unknown") for s in live_states):
                agg = "degraded"
            else:
                agg = "stale"
            latest = max(rows, key=lambda r: r.get("updated_at", ""))
            statuses.append({
                "tenant_id": tenant_id, "controller": controller,
                "worker_id": latest.get("worker_id"), "status": agg,
                "queue_depth": total_depth, "worker_count": len(workers),
                "workers": workers, "metadata": latest.get("metadata", {}),
                "updated_at": latest.get("updated_at", now),
            })
        return statuses

    async def create_review_batch(self, tenant_id: str, objective_id: str, mutations: list[dict[str, Any]], actor_id: str, request_id: str) -> dict[str, Any]:
        now = utc_now()
        mutation_ids: list[str] = []
        for mutation in mutations:
            mutation_class = int(mutation.get("mutation_class", mutation.get("class", 1)))
            if mutation_class not in MUTATION_CLASSES:
                raise ValueError("mutation_class must be one of 1, 2, 3, 4, or 5")
            target = sanitize_payload(mutation.get("target", {}))
            # Capture the target's version at staging time. This is the ETag the
            # commit checks: if the canonical target moved on between staging and
            # commit, the commit is rejected as stale (optimistic concurrency).
            base_version = await self.canonical_version(tenant_id, target_key_for(target))
            record = {
                "mutation_id": new_id("mut"),
                "tenant_id": tenant_id,
                "objective_id": objective_id,
                "mutation_class": mutation_class,
                "operation": mutation.get("operation", "upsert"),
                "target": target,
                "diff": sanitize_payload(mutation.get("diff", {})),
                "status": "staged",
                "base_version": base_version,
                "created_at": now,
                "updated_at": now,
            }
            await self.staged_mutations.set(record["mutation_id"], record)
            mutation_ids.append(record["mutation_id"])
            await self.append_event(tenant_id, "mutation.staged", "verification", record, objective_id, actor_id, request_id)
        batch = {
            "batch_id": new_id("review"),
            "tenant_id": tenant_id,
            "objective_id": objective_id,
            "status": "pending",
            "mutation_ids": mutation_ids,
            "created_at": now,
            "updated_at": now,
            "reviewed_by": None,
            "review_notes": None,
        }
        await self.review_batches.set(batch["batch_id"], batch)
        await self.append_event(tenant_id, "batch.created", "review_queue", batch, objective_id, actor_id, request_id)
        return batch

    async def stage_review_once(
        self,
        tenant_id: str,
        objective: dict[str, Any],
        mutations: list[dict[str, Any]],
        actor_id: str,
        request_id: str,
    ) -> dict[str, Any]:
        """Stage an objective's review batch exactly once and return the objective.

        Overlapping identical submissions would otherwise each stage a batch,
        leaving the same change to be approved twice. A lease whose holder
        stopped goes stale, so a later request finishes the staging.
        """
        objective_id = objective["objective_id"]
        if await self.review_batches_for_objective(tenant_id, objective_id):
            return objective
        lease_key = f"staging:{objective_id}"
        lease = {"tenant_id": tenant_id, "token": new_id("staging"), "claimed_at": utc_now()}
        held = await self.objective_claims.atomic_update(
            lease_key,
            lambda current: (
                current if current and current.get("token") and not _claim_is_stale(current) else lease
            ),
        )
        if held.get("token") != lease["token"]:
            deadline = asyncio.get_running_loop().time() + OBJECTIVE_WRITE_WAIT_SECONDS
            while not await self.review_batches_for_objective(tenant_id, objective_id):
                if asyncio.get_running_loop().time() >= deadline:
                    raise ConflictError(
                        "The same objective is still being created; try again",
                        details={"kind": "objective_in_progress", "resource": "objective"},
                    )
                await asyncio.sleep(0.02)
            return {**objective, "status": "awaiting_review"}
        try:
            # The previous holder may have finished since the first look.
            if await self.review_batches_for_objective(tenant_id, objective_id):
                return objective
            await self.create_review_batch(tenant_id, objective_id, mutations, actor_id, request_id)
        except Exception:
            # Let the next request stage at once.
            await self.objective_claims.atomic_update(
                lease_key,
                lambda current: (
                    {**current, "token": None}
                    if current and current.get("token") == lease["token"]
                    else current or lease
                ),
            )
            raise
        objective["status"] = "awaiting_review"
        objective["updated_at"] = utc_now()
        await self.objectives.set(objective_id, objective)
        return objective

    async def list_review_batches(self, tenant_id: str, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        batches = await self.review_batches.find(**filters)
        batches.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        return batches[:limit]

    async def review_batches_for_objective(self, tenant_id: str, objective_id: str) -> list[dict[str, Any]]:
        return await self.review_batches.find(tenant_id=tenant_id, objective_id=objective_id)

    async def review_decision(self, tenant_id: str, batch_id: str, decision: str, reviewer: str, notes: str, request_id: str) -> dict[str, Any] | None:
        batch = await self.review_batches.get(batch_id)
        if not batch or batch.get("tenant_id") != tenant_id:
            return None
        if batch.get("status") != "pending":
            return batch
        now = utc_now()
        batch["status"] = "approved" if decision == "approve" else "rejected"
        batch["reviewed_by"] = reviewer
        batch["review_notes"] = sanitize_payload({"notes": notes}).get("notes", "")
        batch["updated_at"] = now
        await self.review_batches.set(batch_id, batch)
        mutation_status = "approved" if decision == "approve" else "rejected"
        for mutation_id in batch.get("mutation_ids", []):
            mutation = await self.staged_mutations.get(mutation_id)
            if mutation and mutation.get("tenant_id") == tenant_id:
                mutation["status"] = mutation_status
                mutation["updated_at"] = now
                if decision == "approve":
                    # Bind the approval to the exact content and the moment it was
                    # granted: the commit later refuses a mutation whose fingerprint
                    # changed (needs re-approval) or whose approval has expired.
                    mutation["approved_at"] = now
                    mutation["approved_by"] = reviewer
                    mutation["approval_fingerprint"] = mutation_fingerprint(mutation)
                await self.staged_mutations.set(mutation_id, mutation)
                await self.append_event(tenant_id, f"mutation.{mutation_status}", "review_queue", mutation, batch.get("objective_id", ""), reviewer, request_id)
        await self.append_event(tenant_id, f"batch.{batch['status']}", "review_queue", batch, batch.get("objective_id", ""), reviewer, request_id)
        await self._advance_objective_after_review(tenant_id, batch.get("objective_id", ""), batch["status"], reviewer, request_id)
        return batch

    async def _advance_objective_after_review(self, tenant_id: str, objective_id: str, batch_status: str, reviewer: str, request_id: str) -> None:
        """Move an objective out of ``awaiting_review`` once no pending batches remain.

        Without this an objective stays stuck in ``awaiting_review`` forever after
        its only review batch is approved/rejected. An approval releases it back to
        active work; a rejection blocks it for operator follow-up.
        """
        if not objective_id:
            return
        pending = [
            b for b in await self.review_batches.find(tenant_id=tenant_id, objective_id=objective_id)
            if b.get("status") == "pending"
        ]
        if pending:
            return
        objective = await self.objectives.get(objective_id)
        if not objective or objective.get("tenant_id") != tenant_id or objective.get("status") != "awaiting_review":
            return
        objective["status"] = "active" if batch_status == "approved" else "blocked"
        objective["updated_at"] = utc_now()
        await self.objectives.set(objective_id, objective)
        await self.append_event(tenant_id, f"objective.{objective['status']}", "review_queue", objective, objective_id, reviewer, request_id)

    async def events_for_tenant(self, tenant_id: str, limit: int = 100, objective_id: str | None = None) -> list[dict[str, Any]]:
        # Read from a list, never find(): find() scans the agent_events namespace,
        # which also matches the list keys and trips Redis WRONGTYPE on GET.
        if objective_id:
            # The objective's own list isn't diluted by other objectives' events,
            # so an older objective's timeline can't be pushed out of the window.
            rows = await self.events.get_list(f"obj:{objective_id}", limit=max(limit, 1000))
            rows = [row for row in rows if row.get("tenant_id") == tenant_id]
        else:
            rows = await self.events.get_list(tenant_id, limit=limit)
        rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        return rows[:limit]

    # ── Optimistic concurrency: canonical target version counter ─────────

    async def canonical_version(self, tenant_id: str, target_key: str) -> int:
        """Current committed version of a canonical target (0 if never written)."""
        record = await self.canonical_versions.get(f"{tenant_id}:{target_key}")
        return int(record.get("version", 0)) if record else 0

    async def bump_canonical_version(
        self, tenant_id: str, target_key: str, mutation_id: str = ""
    ) -> int:
        """Increment (and persist) the canonical version after a successful commit."""
        key = f"{tenant_id}:{target_key}"
        record = await self.canonical_versions.get(key) or {
            "tenant_id": tenant_id, "target_key": target_key, "version": 0,
        }
        record["version"] = int(record.get("version", 0)) + 1
        record["updated_at"] = utc_now()
        record["last_mutation_id"] = mutation_id
        await self.canonical_versions.set(key, record)
        return record["version"]

    async def reapprove_batch(
        self, tenant_id: str, batch_id: str, reviewer: str, request_id: str, notes: str = "",
        keep_quarantined: bool = False,
    ) -> dict[str, Any] | None:
        """Re-grant approval on a batch that already passed review.

        Used when a mutation was modified after its first approval (or a prior
        commit quarantined the batch): the operator re-approves, which re-stamps
        each still-pending mutation's approval fingerprint + timestamp so the
        commit gate accepts the current content. Already committed/rejected/
        rolled_back mutations are left untouched. With ``keep_quarantined`` a
        change held on its own stays held.
        """
        batch = await self.review_batches.get(batch_id)
        if not batch or batch.get("tenant_id") != tenant_id:
            return None
        if batch.get("status") not in {"approved", "quarantined"}:
            raise ConflictError(f"Cannot re-approve batch in status '{batch.get('status')}'")
        now = utc_now()
        for mutation_id in batch.get("mutation_ids", []):
            mutation = await self.staged_mutations.get(mutation_id)
            if not mutation or mutation.get("tenant_id") != tenant_id:
                continue
            if mutation.get("status") in {"committed", "rejected", "rolled_back"}:
                continue
            if keep_quarantined and mutation.get("status") == "quarantined":
                continue
            mutation["status"] = "approved"
            mutation["approved_at"] = now
            mutation["approved_by"] = reviewer
            mutation["approval_fingerprint"] = mutation_fingerprint(mutation)
            mutation["updated_at"] = now
            mutation.pop("conflict", None)
            mutation.pop("commit_error", None)
            await self.staged_mutations.set(mutation_id, mutation)
            await self.append_event(tenant_id, "mutation.reapproved", "review_queue", mutation, batch.get("objective_id", ""), reviewer, request_id)
        batch["status"] = "approved"
        batch["reviewed_by"] = reviewer
        batch["review_notes"] = sanitize_payload({"notes": notes}).get("notes", "")
        batch["updated_at"] = now
        await self.review_batches.set(batch_id, batch)
        await self.append_event(tenant_id, "batch.reapproved", "review_queue", batch, batch.get("objective_id", ""), reviewer, request_id)
        return batch

    async def quarantine_review_batch(
        self, tenant_id: str, batch_id: str, actor_id: str, reason: str, request_id: str
    ) -> dict[str, Any] | None:
        """Operator-initiated quarantine: freeze a batch so it cannot commit.

        Marks the batch and every non-terminal mutation ``quarantined``. A
        quarantined mutation is never committed by commit_approved_mutations
        (status != approved), so this is a hard human stop distinct from the
        automatic CIS quarantine band.
        """
        batch = await self.review_batches.get(batch_id)
        if not batch or batch.get("tenant_id") != tenant_id:
            return None
        now = utc_now()
        for mutation_id in batch.get("mutation_ids", []):
            mutation = await self.staged_mutations.get(mutation_id)
            if not mutation or mutation.get("tenant_id") != tenant_id:
                continue
            if mutation.get("status") in {"committed", "rolled_back", "rejected"}:
                continue
            mutation["status"] = "quarantined"
            mutation["quarantine"] = {"manual": True, "reason": sanitize_payload({"reason": reason}).get("reason", "")}
            mutation["updated_at"] = now
            await self.staged_mutations.set(mutation_id, mutation)
            await self.append_event(tenant_id, "mutation.quarantined", "operator", mutation, batch.get("objective_id", ""), actor_id, request_id)
        batch["status"] = "quarantined"
        batch["updated_at"] = now
        await self.review_batches.set(batch_id, batch)
        await self.append_event(tenant_id, "batch.quarantined", "operator", {"batch_id": batch_id, "reason": sanitize_payload({"reason": reason}).get("reason", "")}, batch.get("objective_id", ""), actor_id, request_id)
        return batch

    # ── Rollback repair queue ────────────────────────────────────────────

    async def open_repair_task(
        self, tenant_id: str, mutation: dict[str, Any], reason: str,
        detail: dict[str, Any], actor_id: str, request_id: str,
    ) -> dict[str, Any]:
        """Record a durable repair task when a rollback cannot restore state."""
        now = utc_now()
        task = {
            "repair_id": new_id("repair"),
            "tenant_id": tenant_id,
            "mutation_id": mutation.get("mutation_id", ""),
            "objective_id": mutation.get("objective_id", ""),
            "target": mutation.get("target", {}),
            "reason": reason,
            "detail": sanitize_payload(detail),
            "status": "open",
            "created_at": now,
            "updated_at": now,
        }
        await self.repair_tasks.set(task["repair_id"], task)
        await self.append_event(
            tenant_id, "mutation.rollback_repair_required", "commit",
            {"repair_id": task["repair_id"], "mutation_id": task["mutation_id"], "reason": reason},
            mutation.get("objective_id", ""), actor_id, request_id,
        )
        metrics.increment("agent_rollback_repairs_opened", labels={"reason": reason})
        return task

    async def list_repair_tasks(
        self, tenant_id: str, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        rows = await self.repair_tasks.find(**filters)
        rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        return rows[:limit]

    async def resolve_repair_task(
        self, tenant_id: str, repair_id: str, actor_id: str, request_id: str, resolution: str = ""
    ) -> dict[str, Any] | None:
        task = await self.repair_tasks.get(repair_id)
        if not task or task.get("tenant_id") != tenant_id:
            return None
        task["status"] = "resolved"
        task["resolved_by"] = actor_id
        task["resolution"] = sanitize_payload({"resolution": resolution}).get("resolution", "")
        task["updated_at"] = utc_now()
        await self.repair_tasks.set(repair_id, task)
        await self.append_event(
            tenant_id, "mutation.rollback_repair_resolved", "commit",
            {"repair_id": repair_id, "mutation_id": task.get("mutation_id", "")},
            task.get("objective_id", ""), actor_id, request_id,
        )
        return task

    async def set_kill_switch(self, tenant_id: str, enabled: bool, actor_id: str, reason: str, request_id: str) -> dict[str, Any]:
        """The tenant's own stop. Kyber's is ``set_kyber_kill_switch``."""
        await self._keep_older_kyber_stop(tenant_id)
        state = self._stop(tenant_id, enabled, actor_id, reason)
        await self.control.set(f"kill_switch:{tenant_id}", state)
        await self.append_event(tenant_id, "kill_switch.engaged" if enabled else "kill_switch.released", "governance", state, "", actor_id, request_id)
        return state

    async def set_kyber_kill_switch(self, tenant_id: str, enabled: bool, actor_id: str, reason: str, request_id: str) -> dict[str, Any]:
        """Kyber's stop, for one tenant or for all of them (``FLEET_TENANT``).

        It has a record of its own, so a tenant can neither lift it nor replace
        it, and releasing it leaves a stop the tenant set for itself. The tenant
        reads its event, so that says neither who nor why.
        """
        await self._keep_older_kyber_stop(tenant_id)
        state = self._stop(tenant_id, enabled, actor_id, reason)
        await self.control.set(self._kyber_stop_key(tenant_id), state)
        shown = state if tenant_id == FLEET_TENANT else self._kyber_stop_as_read(tenant_id, state)
        await self.append_event(
            tenant_id, "kill_switch.engaged" if enabled else "kill_switch.released", "governance", shown, "",
            actor_id if tenant_id == FLEET_TENANT else "kyber", request_id)
        return state

    async def get_kill_switch(self, tenant_id: str) -> dict[str, Any]:
        """Whether this tenant's agent is stopped, by its own stop or Kyber's.

        Tenants read this, so a Kyber stop does not say which operator engaged it
        or why: the reason may name another customer.
        """
        if tenant_id != FLEET_TENANT:
            for stopped_for in (FLEET_TENANT, tenant_id):
                stop = await self.get_kyber_kill_switch(stopped_for)
                if stop["enabled"]:
                    return self._kyber_stop_as_read(tenant_id, stop)
        return await self.control.get(f"kill_switch:{tenant_id}") or self._stop(tenant_id, False, None, "")

    async def get_kyber_kill_switch(self, tenant_id: str) -> dict[str, Any]:
        """The stop Kyber set for exactly this tenant (or the fleet), with who and why."""
        await self._keep_older_kyber_stop(tenant_id)
        return await self.control.get(self._kyber_stop_key(tenant_id)) or self._stop(tenant_id, False, None, "")

    async def _keep_older_kyber_stop(self, tenant_id: str) -> None:
        """Move a stop Kyber set while it still shared the tenant's record to its own.

        Kyber writes its record before its switch, so a switch with no record is
        from then, and the stop is Kyber's whoever touched it last. Left where it
        was, the tenant could lift it and Kyber could not. Each step writes only
        over what it read, so a slow caller undoes nothing newer, and a move that
        was interrupted finishes on the next call.
        """
        own_key, kyber_key = f"kill_switch:{tenant_id}", self._kyber_stop_key(tenant_id)
        if own_key == kyber_key:
            return
        stop = await self.control.get(own_key)
        if not stop or not stop.get("enabled"):
            return
        moved = await self.control.get(kyber_key)
        if moved is None:
            from governance.kyber.ops.containment import AGENT_CONTROL, containment_service

            if not await containment_service.active_switches(scope="tenant", control=AGENT_CONTROL, target=tenant_id):
                return
            moved = await self.control.atomic_update(kyber_key, lambda now: now or stop)
        if moved == stop:
            lifted = {**stop, "enabled": False, "reason": ""}
            await self.control.atomic_update(own_key, lambda now: lifted if now in (None, stop) else now)

    @staticmethod
    def _kyber_stop_key(tenant_id: str) -> str:
        return f"kill_switch:{FLEET_TENANT}" if tenant_id == FLEET_TENANT else f"kyber_kill_switch:{tenant_id}"

    @staticmethod
    def _stop(tenant_id: str, enabled: bool, actor_id: str | None, reason: str) -> dict[str, Any]:
        return {"tenant_id": tenant_id, "enabled": enabled, "reason": sanitize_payload({"reason": reason}).get("reason", ""),
                "updated_at": utc_now() if actor_id else None, "updated_by": actor_id}

    @staticmethod
    def _kyber_stop_as_read(tenant_id: str, stop: dict[str, Any]) -> dict[str, Any]:
        fleet = stop["tenant_id"] == FLEET_TENANT
        by = "Stopped for every tenant by a Kyber operator" if fleet else "Stopped by a Kyber operator"
        return {"tenant_id": tenant_id, "enabled": stop["enabled"], "scope": "fleet" if fleet else "kyber",
                "reason": by if stop["enabled"] else "", "updated_at": stop.get("updated_at"), "updated_by": None}


_repo: AgentRuntimeRepository | None = None


def get_agent_runtime_repository() -> AgentRuntimeRepository:
    global _repo
    if _repo is None:
        _repo = AgentRuntimeRepository()
    return _repo


def queue_for_controller(controller: str) -> str:
    return {
        "discovery": "discovery",
        "enrichment": "enrichment",
        "verification": "verification",
        "commit": "commit",
        "recovery": "recovery",
    }.get(controller, "default")
