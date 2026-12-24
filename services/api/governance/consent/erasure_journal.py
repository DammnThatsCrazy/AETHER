"""Erasure journal: a copy of every erasure kept outside the primary database.

Erasure markers, the revocation epoch and DSR rows all live in PostgreSQL, so
restoring PostgreSQL to an earlier point rolls them back with the data and can
bring erased subjects back. This journal writes one small object per erasure
request and per tenant deletion to object storage (a versioned bucket in
staging and production), so a restore can replay every erasure made after the
restore point (``docs/operations/BACKUP-RESTORE.md``).

Each entry holds only what replay needs: the tenant, the erased identifiers,
the DSR id and the time. Keeping the identifier of someone who asked to be
erased is the minimum needed to keep honoring that request (a suppression
record); nothing else about the subject is written.

Where an object store is configured, a journal write that fails stops the
erasure request before it is stored, so no erasure exists without its offsite
copy; retrying the request is safe because markers and the epoch only move
forward. Where none is configured (no STORAGE_OBJECT_BUCKET), the erasure goes
ahead without a journal entry, a warning is logged, and the privacy posture
reports ``erasure_journal: not_configured`` so the gap is visible.

Replay, from services/api after a restore:

    python -m governance.consent.erasure_journal --since 2026-12-01T00:00:00Z
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.consent.erasure_journal")

PREFIX = "erasure-journal"


def _store(store: Any = None) -> Any:
    """The object store, or None when none is configured."""
    if store is not None:
        return store
    from shared.storage.object_store import get_object_store

    try:
        return get_object_store()
    except (ValueError, RuntimeError) as exc:  # no bucket, or no S3 client
        logger.warning("erasure journal not configured: %s", exc)
        return None


def configured() -> bool:
    return _store() is not None


def _put(key: str, entry: dict, store: Any) -> Optional[str]:
    backend = _store(store)
    if backend is None:
        metrics.increment("erasure_journal_unconfigured_total", labels={"kind": entry["kind"]})
        return None
    backend.put(key, json.dumps(entry, sort_keys=True).encode("utf-8"))
    return key


def _stamp(value: str) -> str:
    return value.replace(":", "").replace("-", "").replace("+", "Z")


def journal_erasure(
    tenant_id: str, *, dsr_id: str, user_id: Optional[str], anonymous_id: Optional[str],
    submitted_at: str, store: Any = None,
) -> Optional[str]:
    """Write one erasure request's journal entry. Raises if a configured store fails."""
    key = f"{PREFIX}/subjects/{tenant_id}/{_stamp(submitted_at)}_{dsr_id}.json"
    entry = {"kind": "subject", "tenant_id": tenant_id, "dsr_id": dsr_id, "user_id": user_id,
             "anonymous_id": anonymous_id, "submitted_at": submitted_at}
    return _put(key, entry, store)


def journal_tenant_deletion(tenant_id: str, *, deleted_at: Optional[str] = None,
                            store: Any = None) -> Optional[str]:
    """Write one tenant deletion's journal entry. Raises if a configured store fails."""
    deleted_at = deleted_at or datetime.now(timezone.utc).isoformat()
    key = f"{PREFIX}/tenants/{tenant_id}/{_stamp(deleted_at)}.json"
    entry = {"kind": "tenant", "tenant_id": tenant_id, "submitted_at": deleted_at}
    return _put(key, entry, store)


def entries_since(since: str, *, store: Any = None) -> list[dict]:
    """Journal entries submitted at or after ``since``, oldest first."""
    from shared.temporal.instant import coerce_utc_lenient

    cutoff = coerce_utc_lenient(since)
    if cutoff is None:
        raise ValueError(f"cannot read --since {since!r}")
    backend = _store(store)
    if backend is None:
        raise RuntimeError("no object store is configured; there is no erasure journal to replay")
    out = []
    for key in backend.list(f"{PREFIX}/"):
        entry = json.loads(backend.get(key))
        when = coerce_utc_lenient(entry.get("submitted_at"))
        if when is not None and when >= cutoff:
            out.append(entry)
    return sorted(out, key=lambda e: str(e["submitted_at"]))


async def replay(since: str, *, store: Any = None) -> dict[str, Any]:
    """Re-apply every journaled erasure made after a restore point.

    Subject erasures: markers and the revocation epoch are written again, and a
    request whose DSR row the restore lost is recreated and its erasure job
    enqueued. Tenant deletions: the tenant fence and epoch are written again,
    and the tenant is listed for the operator to re-run the account deletion.
    Everything here is idempotent, so replaying twice is safe.
    """
    from governance.consent.erasure_fence import record_erasure_markers, record_tenant_erasure_fence
    from governance.policy.revocation_epoch import revocation_epochs
    from repositories.repos import ConsentRepository

    dsr_repo = ConsentRepository()
    report: dict[str, Any] = {"subjects": 0, "requests_recreated": 0, "tenants_to_delete": []}
    for entry in entries_since(since, store=store):
        tenant_id = entry["tenant_id"]
        if entry["kind"] == "tenant":
            await record_tenant_erasure_fence(tenant_id)
            await revocation_epochs.advance(tenant_id, reason="tenant_offboarded", actor_id="erasure_journal")
            report["tenants_to_delete"].append(tenant_id)
            continue
        await record_erasure_markers(tenant_id, user_id=entry.get("user_id"),
                                     anonymous_id=entry.get("anonymous_id"),
                                     submitted_at=entry["submitted_at"])
        await revocation_epochs.advance(tenant_id, reason="erasure_requested", actor_id="erasure_journal")
        report["subjects"] += 1
        row = await dsr_repo.find_by_id(f"dsr_{entry['dsr_id']}")
        if row is None:
            await _recreate_request(dsr_repo, entry)
            report["requests_recreated"] += 1
        elif row.get("status") not in ("completed", "rejected") and not row.get("erasure_job_id"):
            # An earlier replay stored the row but stopped before its job was
            # enqueued: finish it, under the same idempotency key.
            await _enqueue_erasure(dsr_repo, entry, row.get("propagation_request_id"))
            report["requests_resumed"] = report.get("requests_resumed", 0) + 1
    logger.info("erasure journal replayed since=%s report=%s", since, report)
    return report


async def _recreate_request(dsr_repo: Any, entry: dict) -> None:
    tenant_id, dsr_id = entry["tenant_id"], entry["dsr_id"]
    await dsr_repo.insert(f"dsr_{dsr_id}", {
        "tenant_id": tenant_id, "dsr_id": dsr_id, "user_id": entry.get("user_id"),
        "anonymous_id": entry.get("anonymous_id"), "request_type": "erasure",
        "details": "recreated from the erasure journal after a restore",
        "status": "pending", "submitted_at": entry["submitted_at"],
    })
    await _enqueue_erasure(dsr_repo, entry, None)


async def _enqueue_erasure(dsr_repo: Any, entry: dict, propagation_request_id: Optional[str]) -> None:
    from governance.consent.erasure_jobs import ERASURE_JOB_TYPE
    from governance.dsr_propagation.service import dsr_propagation_service
    from workers.jobs.service import get_jobs_service

    tenant_id, dsr_id = entry["tenant_id"], entry["dsr_id"]
    if not propagation_request_id:
        propagation_request_id = await dsr_propagation_service.open_request(tenant_id, entry.get("user_id"), "erasure")
        await dsr_repo.update(f"dsr_{dsr_id}", {"propagation_request_id": propagation_request_id})
    job = await get_jobs_service().enqueue(
        tenant_id, ERASURE_JOB_TYPE,
        {"dsr_id": dsr_id, "user_id": entry.get("user_id"), "anonymous_id": entry.get("anonymous_id"),
         "propagation_request_id": propagation_request_id},
        idempotency_key=f"consent-erasure:{dsr_id}", correlation_id=dsr_id,
        requested_by="consent.erasure_journal",
    )
    await dsr_repo.update(f"dsr_{dsr_id}", {"status": "queued", "erasure_job_id": job["id"],
                                            "propagation_request_id": propagation_request_id})


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay the erasure journal after a restore.")
    parser.add_argument("--since", required=True, help="the restore point (ISO 8601, UTC)")
    args = parser.parse_args()
    report = asyncio.run(replay(args.since))
    print(json.dumps(report, indent=2))
    if report["tenants_to_delete"]:
        print("Re-run the account deletion for each tenant in tenants_to_delete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
