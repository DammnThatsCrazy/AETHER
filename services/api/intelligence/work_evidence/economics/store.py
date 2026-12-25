"""Tenant-owned storage for economic records and the snapshots worked out from them (EC-02, EC-10).

* ``work_evidence_economic_records`` holds every revision of every record. A
  revision is added and never edited, so the store can answer both "what was
  true then" and "what did we know then". A withdrawal is a revision too, and
  an earlier version sent again after it does not bring the record back.
* ``work_evidence_economic_snapshots`` holds results someone chose to keep,
  each with the exact revisions it was worked out from, so it can be rebuilt
  and checked. A withdrawal or an erasure empties every snapshot that used the record.

Both tables are erased by the ``work_evidence_records`` DSR component.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping, Optional

from ..contracts import instant_key, iso, parse_time, sha256_digest
from ..store import _TenantRepo, now_iso
from .contracts import KINDS, PERSON_FIELDS, body, parse_record, record_digest

ATTEMPTS = 20
ERASED = "erased:"
TABLES = ("work_evidence_economic_records", "work_evidence_economic_snapshots")


class EconomicConflict(Exception):
    """A record that disagrees with the one held, sent without saying it is a correction."""

    def __init__(self, code: str, kind: str, record_id: str) -> None:
        super().__init__(code)
        self.code, self.kind, self.record_id = code, kind, record_id


class EconomicRecordRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_economic_records")

    async def revisions(self, tenant_id: str, kind: str, record_id: str) -> list[dict[str, Any]]:
        rows = await self.list_all(tenant_id, key=_key(kind, record_id))
        return sorted(rows, key=lambda r: int(r["revision"]))

    async def append(self, tenant_id: str, record: Any, *, correction_reason: Optional[str] = None,
                     recorded_at: Optional[str] = None, after: Optional[int] = None) -> tuple[str, int]:
        """Store one record. Returns what happened and the revision that now stands.

        ``stored`` (new), ``corrected`` (a reason was given), ``unchanged`` (the same
        content again), ``superseded`` (an older version, arriving late without a reason) or
        ``withdrawn`` (held back: it was taken out before). An erased person stays erased.
        With ``after``, only on top of that revision (0: no record yet): ``changed`` when another one stands.
        """
        stamp = recorded_at or now_iso()
        for _ in range(ATTEMPTS):
            held = await self.revisions(tenant_id, record.kind, record.record_id)
            last = held[-1] if held else None
            if after is not None and (int(last["revision"]) if last else 0) != after:
                return "changed", int(last["revision"]) if last else 0
            record = _keep_erased(last, record)
            digest = record_digest(record)
            if last and last["state"] != "active":
                return last["state"], int(last["revision"])
            if last and last["digest"] == digest:
                return "unchanged", int(last["revision"])
            if last and not correction_reason and any(r["digest"] == digest for r in held):
                return "superseded", int(last["revision"])
            if last and not correction_reason:
                raise EconomicConflict("record_conflict", record.kind, record.record_id)
            revision = int(last["revision"]) + 1 if last else 1
            row = {"key": _key(record.kind, record.record_id), "kind": record.kind, "natural_id": record.record_id,
                   "revision": revision, "state": "active", "digest": digest, "body": body(record),
                   "recorded_at": stamp, "correction_reason": correction_reason}
            if await self.insert_if_absent(_row_id(record.kind, record.record_id, revision), row, tenant_id):
                return ("corrected" if last else "stored"), revision
        raise RuntimeError("economic record is contended; retry")

    async def withdraw(self, tenant_id: str, kind: str, record_id: str, reason: str,
                       *, recorded_at: Optional[str] = None) -> Optional[int]:
        """Add a withdrawal and drop what every earlier revision said. ``None`` when there is no such record."""
        for _ in range(ATTEMPTS):
            held = await self.revisions(tenant_id, kind, record_id)
            if not held:
                return None
            revision = int(held[-1]["revision"])
            if held[-1]["state"] == "active":
                revision += 1
                row = {"key": _key(kind, record_id), "kind": kind, "natural_id": record_id, "revision": revision,
                       "state": "withdrawn", "digest": None, "body": None, "recorded_at": recorded_at or now_iso(),
                       "correction_reason": reason}
                if not await self.insert_if_absent(_row_id(kind, record_id, revision), row, tenant_id):
                    continue
            for old in held:
                if old.get("body"):
                    await self.put(tenant_id, old["record_id"], {**old, "digest": None, "body": None})
            return revision
        raise RuntimeError("economic record is contended; retry")


class EconomicSnapshotRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_economic_snapshots")


REPOSITORIES = (EconomicRecordRepository, EconomicSnapshotRepository)


def _keep_erased(last: Optional[Mapping[str, Any]], record: Any) -> Any:
    """``record`` with every person already erased from this record left erased, so sending it again changes nothing."""
    held = (last or {}).get("body") or {}
    labels = {f: held[f] for f in PERSON_FIELDS.get(record.kind, ())
              if any(v.startswith(ERASED) for v in _values(held.get(f)))}
    return parse_record({**body(record), **labels}) if labels else record


def _values(held: Any) -> list[str]:
    return [str(v) for v in held] if isinstance(held, list) else [str(held)] if held else []


def _key(kind: str, record_id: str) -> str:
    return f"{kind}|{record_id}"


def _row_id(kind: str, record_id: str, revision: int) -> str:
    return f"{_key(kind, record_id)}|{revision}"


def standing(rows: Iterable[Mapping[str, Any]], known_at: Optional[datetime] = None) -> list[dict[str, Any]]:
    """The revision of each record that stood at ``known_at`` (now, when omitted), without withdrawn ones.

    Evidence a tenant withdrew stays out of every reading, including one that
    asks what was known before the withdrawal.
    """
    latest: dict[str, Mapping[str, Any]] = {}
    gone = {r["key"] for r in rows if r["state"] != "active"}
    for row in rows:
        if row["key"] in gone or (known_at is not None and instant_key(row["recorded_at"]) > known_at):
            continue
        held = latest.get(row["key"])
        if held is None or int(row["revision"]) > int(held["revision"]):
            latest[row["key"]] = row
    return [dict(latest[key]) for key in sorted(latest)]


def as_records(rows: Iterable[Mapping[str, Any]]) -> list[Any]:
    return [parse_record(row["body"]) for row in rows]


async def read_rows(tenant_id: str) -> list[dict[str, Any]]:
    return await EconomicRecordRepository().list_all(tenant_id)


async def keep_snapshot(tenant_id: str, rows: Iterable[Mapping[str, Any]], params: dict[str, Any],
                        result: dict[str, Any]) -> dict[str, Any]:
    """Keep a result with the revisions behind it. Keeping the same one twice changes nothing."""
    manifest = sorted([r["key"], int(r["revision"])] for r in rows)
    snapshot_id = "wes_" + sha256_digest([manifest, params, result["digest"]])[7:31]
    row = {"snapshot_id": snapshot_id, "params": params, "manifest": manifest, "digest": result["digest"],
           "result": result, "state": "current", "kept_at": now_iso()}
    repo = EconomicSnapshotRepository()
    await repo.insert_if_absent(snapshot_id, row, tenant_id)
    return await repo.get(tenant_id, snapshot_id) or row


async def drop_if_changed(tenant_id: str, snapshot_id: str, used: Iterable[Mapping[str, Any]]) -> bool:
    """Empty a result just kept if a record behind it was taken out, erased or deleted meanwhile.

    Each of those changes its record first and empties kept results afterwards, so
    either it saw this result or this reading sees the change.
    """
    rows = await read_rows(tenant_id)
    gone = {r["key"] for r in rows if r["state"] != "active"}
    now = {(r["key"], int(r["revision"])): r["digest"] for r in rows}
    lost = [r["key"] for r in used if r["key"] in gone or now.get((r["key"], int(r["revision"]))) != r["digest"]]
    if lost:
        await empty_snapshots(tenant_id, lost, "withdrawn" if gone & set(lost) else "erased")
    return bool(lost)


async def empty_snapshots(tenant_id: str, keys: Iterable[str], reason: str) -> int:
    """Remove the result from every snapshot that used one of ``keys``. The manifest stays, to say why.

    The digest and the scope name go too: either could confirm a guess at what was removed.
    """
    wanted, repo, emptied = set(keys), EconomicSnapshotRepository(), 0
    for row in await repo.list_all(tenant_id):
        if row.get("state") != "current" or not wanted & {k for k, _ in row["manifest"]}:
            continue
        await repo.put(tenant_id, row["snapshot_id"], {
            **row, "state": reason, "result": None, "digest": None, "params": {**row["params"], "scope": None},
            "emptied_at": now_iso()})
        emptied += 1
    return emptied


async def erase_economic_refs(tenant_id: str, refs: set[str]) -> int:
    """Replace a person's references in every revision with one random label, and empty the snapshots.

    The label is the same across records, so the tenant's totals still add up,
    and it cannot be turned back into the person.
    """
    repo, label, keys, changed = EconomicRecordRepository(), f"{ERASED}{uuid.uuid4().hex[:16]}", set(), 0
    for row in await repo.list_all(tenant_id):
        held = row.get("body")
        if not held or not any(refs & set(_values(held.get(f))) for f in PERSON_FIELDS.get(row["kind"], ())):
            continue
        fields = PERSON_FIELDS[row["kind"]]
        new = {k: v if k not in fields else [label if x in refs else x for x in v] if isinstance(v, list)
               else label if v in refs else v for k, v in held.items()}
        # The old digest must go: it would let the erased text be guessed and confirmed.
        guard = {"revision": row["revision"], "digest": row["digest"]}
        done = await repo.replace_if_matches(row["record_id"], {
            **row, "body": new, "digest": record_digest(parse_record(new)), "subject_erased": True}, tenant_id, guard)
        changed += int(done)
        keys.add(row["key"])
    if keys:
        await empty_snapshots(tenant_id, keys, "erased")
    return changed


def retention_days(rows: Iterable[Mapping[str, Any]]) -> Optional[int]:
    """The shortest retention the tenant set. None when it set none."""
    limits = [r["body"].get("retention_days") for r in standing(rows)
              if r["kind"] == "rights" and r["body"]["purpose"] == "reconciliation"]
    return min((d for d in limits if d), default=None)


async def purge_expired(now: Optional[datetime] = None) -> int:
    """Delete records past the retention their tenant set in a ``rights`` record. None set, nothing deleted.

    Any legal hold on either table keeps everything the tenant has.
    """
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    repo, moment, removed = EconomicRecordRepository(), now or parse_time(now_iso(), "now"), 0
    for tenant_id in await repo.distinct_tenant_ids():
        rows = await repo.list_all(tenant_id)
        days = retention_days(rows)
        if days is None or any([await lifecycle.active_hold(tenant_id, table) for table in TABLES]):
            continue
        cutoff = moment - timedelta(days=days)
        recent = {r["key"] for r in rows if instant_key(r["recorded_at"]) >= cutoff}
        old = {r["key"] for r in rows if r["kind"] != "rights"} - recent
        if old:
            await empty_snapshots(tenant_id, old, "expired")
            # A withdrawal stays: without it, sending the record again would bring it back.
            ids = [r["id"] for r in rows if r["key"] in old and r["state"] == "active"]
            removed += await repo.delete_for_tenant_where(tenant_id, "id", ids) if ids else 0
            await empty_snapshots(tenant_id, old, "expired")  # and any kept while the records went
    return removed


def public_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {"kind": row["kind"], "record_id": row["natural_id"], "revision": row["revision"], "state": row["state"],
            "recorded_at": row["recorded_at"], "correction_reason": row.get("correction_reason"),
            "record": row.get("body")}


__all__ = ["EconomicConflict", "EconomicRecordRepository", "EconomicSnapshotRepository", "KINDS", "REPOSITORIES", "TABLES",
           "as_records", "drop_if_changed", "empty_snapshots", "erase_economic_refs", "iso", "keep_snapshot", "public_row",
           "purge_expired", "read_rows", "retention_days", "standing"]
