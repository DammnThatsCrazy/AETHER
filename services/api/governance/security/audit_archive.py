"""Write-once copy of the security audit ledger.

The ledger (``audit_ledger.py``) chains each event's hash to the one before it,
so editing or removing a row is detectable. That only holds while an intact
copy exists somewhere the database's own users cannot change: someone able to
rewrite the ``security_audit_events`` table can also rewrite every hash after
the row they changed. This module keeps that copy.

Every pass copies the events created since the last segment into one new object
per tenant, under ``audit-archive/<tenant>/`` in a separate bucket
(STORAGE_AUDIT_ARCHIVE_BUCKET). In staging and production that bucket has S3
object lock on by default, for the audit retention period (2555 days), and the
application's role may write and read objects there but not delete them. Each
write is conditional (``If-None-Match: *``), so an existing segment is never
replaced. Each segment records the SHA-256 of the segment before it, so a
missing or substituted segment shows up as a broken link.

``verify`` compares the live table with the archive: an archived event whose
row is gone, or whose row now says something else, is reported, and the worker
raises a P1 operator alert for it. Rows are never erased from the audit table
(tenant deletion keeps them as legal-obligation evidence,
``tenancy/account_lifecycle/storage_registry.py``), so any such difference is
a finding.

Events written after the last pass are not yet copied: the window between two
passes (AUDIT_ARCHIVE_INTERVAL_SECONDS, 15 minutes by default) is the exposure.

From services/api:

    python -m governance.security.audit_archive archive
    python -m governance.security.audit_archive verify [--tenant TENANT_ID]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import quote, unquote

from shared.common.common import utc_now
from shared.logger.logger import get_logger, metrics
from shared.storage.object_store import InMemoryObjectStore, S3ObjectStore
from shared.temporal.instant import coerce_utc_lenient

from .audit_ledger import _canonical_fields
from .contracts import SecurityAuditEvent
from .repositories import SecurityAuditEventRepository

logger = get_logger("aether.security.audit_archive")

PREFIX = "audit-archive"
# One claim per segment, named after the segment it follows. A claim is
# created write-once before its segment, so of two writers extending the same
# chain at once only one can win. It holds the whole segment, so a writer that
# dies between the two writes is finished by the next pass.
CLAIMS = "audit-archive-claims"
GLOBAL_CHAIN = "_global"  # events recorded without a tenant
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_STAMP = "%Y%m%dT%H%M%S%fZ"
_PAGE = 1000
# Events younger than this are left for the next pass, so a row still being
# written is never skipped by a window that has already closed.
_SETTLE = timedelta(seconds=120)

_ENABLED_ENV = "AUDIT_ARCHIVE_ENABLED"
# The bucket's object-lock retention. S3 lifecycle expires a segment after it
# (Terraform: audit_archive_retention_days), so the oldest segments go first.
_RETENTION_ENV = "AUDIT_ARCHIVE_RETENTION_DAYS"
_DEFAULT_RETENTION_DAYS = 2555
_INTERVAL_ENV = "AUDIT_ARCHIVE_INTERVAL_SECONDS"
_VERIFY_EVERY_ENV = "AUDIT_ARCHIVE_VERIFY_SECONDS"
_DEFAULT_INTERVAL = 900
_DEFAULT_VERIFY_EVERY = 24 * 3600


class SegmentExistsError(FileExistsError):
    """A segment is already stored under that key; the archive never replaces one."""


class WriteOnceS3Store(S3ObjectStore):
    """S3 store that only creates objects: no replacing, no deleting."""

    def put(self, key: str, data: bytes) -> None:
        if not key:
            raise ValueError("object key must be non-empty")
        try:
            # A bucket with object lock needs a checksum on every write.
            self._s3().put_object(
                Bucket=self.bucket, Key=self._full_key(key), Body=data,
                IfNoneMatch="*", ChecksumAlgorithm="SHA256",
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
                raise SegmentExistsError(key) from exc
            raise

    def delete(self, key: str) -> bool:
        raise PermissionError("the audit archive is write-once")


class WriteOnceMemoryStore(InMemoryObjectStore):
    """Local and test stand-in with the same write-once rules."""

    def put(self, key: str, data: bytes) -> None:
        if self.head(key) is not None:
            raise SegmentExistsError(key)
        super().put(key, data)

    def delete(self, key: str) -> bool:
        raise PermissionError("the audit archive is write-once")


_LOCAL_STORE = WriteOnceMemoryStore()


def archive_store() -> Any:
    """The archive, or None when no archive bucket is configured."""
    from config.settings import settings

    bucket = settings.storage_plane.audit_archive_bucket
    if bucket:
        return WriteOnceS3Store(bucket=bucket)
    if (settings.runtime.object_backend or "").lower() == "memory":
        return _LOCAL_STORE
    return None


def configured() -> bool:
    return archive_store() is not None


def is_enabled() -> bool:
    """The worker runs when asked to, or whenever an archive bucket is set."""
    flag = os.getenv(_ENABLED_ENV, "").strip().lower()
    if flag in ("0", "false", "no", "off"):
        return False
    if flag in ("1", "true", "yes", "on"):
        return True
    from config.settings import settings

    return bool(settings.storage_plane.audit_archive_bucket)


# ── segments ──────────────────────────────────────────────────────────────

def _chain(tenant_id: Optional[str]) -> str:
    return quote(tenant_id, safe="") if tenant_id else GLOBAL_CHAIN


def _tenant_of(chain: str) -> Optional[str]:
    return None if chain == GLOBAL_CHAIN else unquote(chain)


def _segment_key(chain: str, start: datetime, end: datetime) -> str:
    return f"{PREFIX}/{chain}/{start.strftime(_STAMP)}_{end.strftime(_STAMP)}.json"


def _parse_stamp(value: str) -> datetime:
    return datetime.strptime(value + "+0000", _STAMP + "%z")


def _segment_window(key: str) -> tuple[datetime, datetime]:
    start, end = key.rsplit("/", 1)[1].removesuffix(".json").split("_")
    return _parse_stamp(start), _parse_stamp(end)


def _segment_keys(store: Any, chain: str) -> list[str]:
    return sorted(store.list(f"{PREFIX}/{chain}/"))


def _claim_key(chain: str, previous_sha256: Optional[str]) -> str:
    return f"{CLAIMS}/{chain}/{previous_sha256 or 'genesis'}.json"


def _finish_claimed(store: Any, claim: bytes) -> bool:
    """Write a claimed segment if its writer did not; whether this call wrote it."""
    claimed = json.loads(claim)
    key = claimed["segment_key"]
    if store.head(key) is not None:
        return False
    try:
        store.put(key, claimed["segment"].encode("utf-8"))
    except SegmentExistsError:
        return False
    return True


def _chains(store: Any) -> list[str]:
    return sorted({key[len(PREFIX) + 1:].split("/", 1)[0] for key in store.list(f"{PREFIX}/")})


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_default(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


async def _rows(repo: SecurityAuditEventRepository, tenant_id: Optional[str] = None) -> list[dict]:
    """Every audit row (for one tenant, or all), oldest first."""
    filters = {"tenant_id": tenant_id} if tenant_id else None
    out: list[dict] = []
    offset = 0
    while True:
        page = await repo.find_many(filters=filters, limit=_PAGE, offset=offset,
                                    sort_by="created_at", sort_order="asc")
        out.extend(page)
        if len(page) < _PAGE:
            return out
        offset += _PAGE


async def archive(*, store: Any = None, repo: Optional[SecurityAuditEventRepository] = None,
                  now: Optional[datetime] = None) -> dict[str, Any]:
    """Copy every event created since each tenant's last segment into a new segment."""
    store = store if store is not None else archive_store()
    if store is None:
        raise RuntimeError("no audit archive is configured (STORAGE_AUDIT_ARCHIVE_BUCKET)")
    repo = repo or SecurityAuditEventRepository()
    end = (now or utc_now()) - _SETTLE

    by_chain: dict[str, list[dict]] = {}
    for row in await _rows(repo):
        by_chain.setdefault(_chain(row.get("tenant_id")), []).append(row)

    report: dict[str, Any] = {"segments": 0, "events": 0}
    for chain, rows in sorted(by_chain.items()):
        keys = _segment_keys(store, chain)
        previous = store.get(keys[-1]) if keys else None
        claim_key = _claim_key(chain, _sha256(previous) if previous is not None else None)
        if store.head(claim_key) is not None:
            # Another writer already extends this chain from its last segment.
            if _finish_claimed(store, store.get(claim_key)):
                report["segments"] += 1
            continue
        start = _segment_window(keys[-1])[1] if keys else _EPOCH
        if end <= start:
            continue
        window = []
        for row in rows:
            created = coerce_utc_lenient(row.get("created_at"))
            if created is not None and start < created <= end:
                window.append(row)
        if not window:
            continue
        body = {
            "version": 1,
            "tenant_id": _tenant_of(chain),
            "from": start.isoformat(),
            "to": end.isoformat(),
            "previous_segment_sha256": _sha256(previous) if previous is not None else None,
            "events": window,
        }
        data = json.dumps(body, sort_keys=True, default=_json_default).encode("utf-8")
        segment_key = _segment_key(chain, start, end)
        claim = json.dumps({"segment_key": segment_key, "segment": data.decode("utf-8")},
                           sort_keys=True).encode("utf-8")
        try:
            store.put(claim_key, claim)
        except SegmentExistsError:
            continue  # lost the race; the winner's segment follows the same one
        try:
            store.put(segment_key, data)
        except SegmentExistsError:
            pass  # a concurrent pass finished it from the claim
        report["segments"] += 1
        report["events"] += len(window)
    if report["segments"]:
        metrics.increment("audit_archive_segments_total", value=report["segments"])
    logger.info("audit archive pass report=%s", report)
    return report


def _same_event(archived: dict, live: dict) -> bool:
    """Whether the live row still says what the archived copy says."""
    if archived.get("integrity_hash") != live.get("integrity_hash"):
        return False
    # created_at is outside the hashed fields; the archive still fixes it.
    if coerce_utc_lenient(archived.get("created_at")) != coerce_utc_lenient(live.get("created_at")):
        return False
    try:
        return _canonical_fields(SecurityAuditEvent(**archived)) == _canonical_fields(SecurityAuditEvent(**live))
    except Exception:  # noqa: BLE001 - a row that no longer parses has changed
        return False


def _retention() -> timedelta:
    try:
        days = int(os.getenv(_RETENTION_ENV, ""))
    except (TypeError, ValueError):
        days = _DEFAULT_RETENTION_DAYS
    return timedelta(days=max(1, days))


async def verify(tenant_id: Optional[str] = None, *, store: Any = None,
                 repo: Optional[SecurityAuditEventRepository] = None,
                 now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Compare the live audit table with the archive, one result per tenant chain.

    The first remaining segment may name a predecessor that is gone only when
    that predecessor is past the archive's retention (lifecycle expiry); every
    link after it is still checked.
    """
    store = store if store is not None else archive_store()
    if store is None:
        raise RuntimeError("no audit archive is configured (STORAGE_AUDIT_ARCHIVE_BUCKET)")
    repo = repo or SecurityAuditEventRepository()
    chains = [_chain(tenant_id)] if tenant_id else _chains(store)
    live_rows = await _rows(repo, tenant_id)
    live = {row.get("audit_event_id") or row.get("id"): row for row in live_rows}
    # Each row's instant parsed once, per chain and in order, so a segment's
    # window is found by bisection instead of a scan of the whole history.
    dated: dict[str, list[tuple[datetime, str]]] = {}
    for row in live_rows:
        created = coerce_utc_lenient(row.get("created_at"))
        if created is not None:
            dated.setdefault(_chain(row.get("tenant_id")), []).append(
                (created, row.get("audit_event_id") or row.get("id")))
    for rows in dated.values():
        rows.sort(key=lambda pair: pair[0])
    expired_before = (now or utc_now()) - _retention()

    results = []
    for chain in chains:
        result: dict[str, Any] = {"tenant_id": _tenant_of(chain), "segments": 0, "events_checked": 0,
                                  "missing": [], "altered": [], "inserted": [], "broken_links": []}
        chain_rows = dated.get(chain, [])
        instants = [created for created, _ in chain_rows]
        previous: Optional[bytes] = None
        previous_end: Optional[datetime] = None
        for key in _segment_keys(store, chain):
            data = store.get(key)
            body = json.loads(data)
            start, end = _segment_window(key)
            if previous is None and body.get("previous_segment_sha256") is not None:
                # The chain's first remaining segment follows one that is gone:
                # retention, if that one is past it; otherwise a removal.
                if start > expired_before:
                    result["broken_links"].append(key)
                else:
                    result["expired_before"] = start.isoformat()
            elif previous is not None and (
                body.get("previous_segment_sha256") != _sha256(previous) or start != previous_end
            ):
                result["broken_links"].append(key)
            sealed = {event.get("audit_event_id") for event in body.get("events", [])}
            # A row dated inside a sealed window that the segment does not hold
            # was written after the window closed: a backdated insert.
            low, high = bisect_right(instants, start), bisect_right(instants, end)
            result["inserted"].extend(row_id for _, row_id in chain_rows[low:high] if row_id not in sealed)
            for event in body.get("events", []):
                event_id = event.get("audit_event_id")
                row = live.get(event_id)
                if row is None:
                    result["missing"].append(event_id)
                elif not _same_event(event, row):
                    result["altered"].append(event_id)
                result["events_checked"] += 1
            result["segments"] += 1
            previous, previous_end = data, end
            await asyncio.sleep(0)  # let the worker's other tasks run
        result["intact"] = not (result["missing"] or result["altered"] or result["inserted"]
                                or result["broken_links"])
        results.append(result)
    return results


# ── worker ────────────────────────────────────────────────────────────────

def _seconds(env: str, default: int) -> int:
    try:
        return max(60, int(os.getenv(env, "")))
    except (TypeError, ValueError):
        return default


async def _alert(result: dict[str, Any]) -> None:
    from actions.agent.ops_alerts import record_alert

    tenant = result["tenant_id"] or ""
    await record_alert(
        tenant, "P1", "audit_archive_mismatch",
        f"audit ledger differs from its write-once copy: {len(result['missing'])} missing, "
        f"{len(result['altered'])} altered, {len(result['inserted'])} inserted into a sealed window, "
        f"{len(result['broken_links'])} broken segment links",
        dedupe_key=f"audit_archive_mismatch:{tenant}",
    )


async def run_pass(*, verify_now: bool) -> dict[str, Any]:
    report = await archive()
    if verify_now:
        failures = [r for r in await verify() if not r["intact"]]
        for result in failures:
            metrics.increment("audit_archive_mismatch_total")
            logger.error("audit archive mismatch tenant=%s result=%s", result["tenant_id"], result)
            await _alert(result)
        report["verify_failures"] = len(failures)
    return report


async def audit_archive_loop() -> None:
    interval = _seconds(_INTERVAL_ENV, _DEFAULT_INTERVAL)
    verify_every = _seconds(_VERIFY_EVERY_ENV, _DEFAULT_VERIFY_EVERY)
    last_verify: Optional[datetime] = None
    while True:
        now = utc_now()
        due = last_verify is None or (now - last_verify).total_seconds() >= verify_every
        try:
            await run_pass(verify_now=due)
            if due:
                last_verify = now
        except Exception as exc:  # noqa: BLE001 - keep the loop alive; the supervisor logs crashes
            metrics.increment("audit_archive_errors_total")
            logger.error("audit archive pass failed: %s", exc)
        await asyncio.sleep(interval)


async def build_audit_archive_coro() -> None:
    """Factory entrypoint for the supervised worker registry (fresh coro per start)."""
    await audit_archive_loop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Archive or verify the security audit ledger.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("archive", help="copy new events to the write-once archive")
    check = sub.add_parser("verify", help="compare the live ledger with the archive")
    check.add_argument("--tenant", default=None)
    args = parser.parse_args()
    if args.command == "archive":
        print(json.dumps(asyncio.run(archive()), indent=2))
        return 0
    results = asyncio.run(verify(args.tenant))
    print(json.dumps(results, indent=2))
    return 0 if all(r["intact"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
