"""Imported agent sessions, one row each, in ``agent_session_records``.

A session belongs to the person who imported it. Nobody else can read, replace
or delete it. A later file of the same session replaces the stored one only when
it continues it: it starts with exactly the stored events.

Rows are deleted 90 days after the session's last event, whenever they were
imported. Expired rows are never returned, even before the daily purge runs.
A person's rows are also deleted when they lose access to the workspace. Alerts
drawn from a session are deleted with it.

The ``agent_session_records`` DSR component erases a person's rows and keeps the
hashed row ID of each in ``agent_session_erasures``, so the same file cannot
bring an erased session back. A person's own delete keeps nothing.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Literal, Optional

from actions.agent_sessions.contract import SessionRecord, record_digest, summarize
from repositories.repos import BaseRepository

TABLE = "agent_session_records"
ERASURES = "agent_session_erasures"
MAX_LISTED = 20
MAX_SESSIONS = 500      # saved sessions per person
_PAGE = 20              # rows can hold thousands of events, so pages stay small
_ATTEMPTS = 5

SaveResult = Literal["imported", "replaced", "unchanged", "older_than_stored"]


class SessionOwnedByAnother(Exception):
    """Someone else in this tenant already imported this session."""


class RecordConflict(Exception):
    """The file and the stored record disagree about what happened."""


class RecordOnHold(Exception):
    """A legal hold covers this session, so it cannot be deleted."""


class ImportBlocked(Exception):
    """This session was erased on request, so it cannot be imported again."""


class TooManySessions(Exception):
    """This person has as many saved sessions as Aether keeps."""


class AgentSessionRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__(TABLE)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _row_id(tenant_id: str, session_ref: str) -> str:
    return hashlib.sha256(f"{tenant_id}\n{session_ref}".encode()).hexdigest()


def _expired(row: dict, now: datetime) -> bool:
    return str(row.get("expires_at") or "") <= _stamp(now)


def _compare(row: dict, record: SessionRecord) -> SaveResult:
    """What saving ``record`` over ``row`` would do. Neither may contradict the other."""
    if row["digest"] == record_digest(record):
        return "unchanged"
    stored, new = row["record"], record.as_dict()
    changing = {"events", "gaps", "ended", "last_event_at"}
    if {k: v for k, v in stored.items() if k not in changing} != {k: v for k, v in new.items() if k not in changing}:
        raise RecordConflict
    before, after = stored["events"], new["events"]
    if before == after:
        # The same events: gaps only ever become known, so the newer file has more.
        old, now_known = ({gap["kind"]: gap["count"] for gap in r["gaps"]} for r in (stored, new))
        if all(now_known.get(kind, 0) >= count for kind, count in old.items()):
            return "replaced"
        if all(old.get(kind, 0) >= count for kind, count in now_known.items()):
            return "older_than_stored"
        raise RecordConflict
    if after[:len(before)] == before:
        return "replaced"
    if before[:len(after)] == after:
        return "older_than_stored"
    raise RecordConflict


async def _held(tenant_id: str, person_id: str) -> bool:
    from shared.storage.lifecycle import StorageLifecycle

    return await StorageLifecycle().active_hold(tenant_id, TABLE, person_id) is not None


async def _forget_alerts(tenant_id: str, person_id: str, session_refs: Optional[set[str]] = None) -> None:
    from journeys.notification_intelligence.inbox import forget_alerts

    await forget_alerts(tenant_id, person_id, session_refs)


class AgentSessionStore:
    def __init__(self, repo: Optional[BaseRepository] = None) -> None:
        self.repo = repo or AgentSessionRepository()
        self.blocks = BaseRepository(ERASURES)

    async def _row(self, tenant_id: str, session_ref: str) -> Optional[dict]:
        row = await self.repo.find_by_id(_row_id(tenant_id, session_ref))
        return row if row and row.get("tenant_id") == tenant_id else None

    async def _own_row(self, tenant_id: str, person_id: str, session_ref: str) -> Optional[dict]:
        row = await self._row(tenant_id, session_ref)
        return row if row and row.get("person_id") == person_id else None

    async def _refuse_if_blocked(self, tenant_id: str, session_ref: str) -> None:
        if await self.blocks.find_by_id(_row_id(tenant_id, session_ref)) is not None:
            raise ImportBlocked

    async def _refuse_over_limit(self, tenant_id: str, person_id: str, now: datetime) -> None:
        own = {"tenant_id": tenant_id, "person_id": person_id}
        if await self.repo.count(own) < MAX_SESSIONS:
            return
        # Expired rows wait for the purge or a legal hold. The person cannot see
        # them, so only the others count.
        kept, before = 0, None
        while kept < MAX_SESSIONS:
            page = await self.repo.find_page_desc(own, before=before, limit=_PAGE)
            kept += sum(not _expired(row, now) for row in page)
            if len(page) < _PAGE:
                break
            before = (page[-1]["created_at"], page[-1]["id"])
        if kept >= MAX_SESSIONS:
            raise TooManySessions

    async def compare(self, tenant_id: str, person_id: str, record: SessionRecord, *, now: datetime) -> SaveResult:
        """What ``save`` would do. Writes nothing."""
        await self._refuse_if_blocked(tenant_id, record.session_ref)
        row = await self._row(tenant_id, record.session_ref)
        if row is None:
            await self._refuse_over_limit(tenant_id, person_id, now)
            return "imported"
        if row.get("person_id") != person_id:
            raise SessionOwnedByAnother
        return _compare(row, record)

    async def save(self, tenant_id: str, person_id: str, record: SessionRecord, *, now: datetime) -> SaveResult:
        row_id = _row_id(tenant_id, record.session_ref)
        # Written only if nothing changed since the read; otherwise compare again.
        for _ in range(_ATTEMPTS):
            await self._refuse_if_blocked(tenant_id, record.session_ref)
            row = await self._row(tenant_id, record.session_ref)
            if row is not None and row.get("person_id") != person_id:
                raise SessionOwnedByAnother
            result = _compare(row, record) if row is not None else "imported"
            if result in ("unchanged", "older_than_stored"):
                return result
            arrival = {"at": _stamp(now), "events": len(record.events)}
            new = {
                "tenant_id": tenant_id,
                "person_id": person_id,
                "session_ref": record.session_ref,
                "digest": record_digest(record),
                "imported_at": row["imported_at"] if row else _stamp(now),
                "replaced_at": _stamp(now) if row else None,
                "expires_at": _stamp(record.expires_at),
                "arrivals": [*(row["arrivals"] if row else []), arrival],
                "summary": summarize(record),
                "record": record.as_dict(),
            }
            if row is None:
                await self._refuse_over_limit(tenant_id, person_id, now)
                written = await self.repo.insert_if_absent(row_id, new, tenant_id)
            else:
                new["created_at"] = row.get("created_at")
                written = await self.repo.replace_if_matches(row_id, new, tenant_id, {"digest": row["digest"]})
            if written:
                try:
                    # An erasure that ran during this import could not see the new row.
                    await self._refuse_if_blocked(tenant_id, record.session_ref)
                except ImportBlocked:
                    await self.repo.delete_for_tenant_where(tenant_id, "id", [row_id])
                    raise
                return result
        raise RecordConflict

    async def get(self, tenant_id: str, person_id: str, session_ref: str, *, now: datetime) -> Optional[dict]:
        row = await self._own_row(tenant_id, person_id, session_ref)
        return None if row is None or _expired(row, now) else row

    async def list_for(self, tenant_id: str, person_id: str, *, now: datetime, limit: int = MAX_LISTED,
                       cursor: Optional[str] = None) -> dict[str, Any]:
        """The person's sessions, newest import first, without their events."""
        limit = max(1, min(limit, MAX_LISTED))
        before = None
        if cursor is not None:
            created_at, _, row_id = cursor.partition("~")
            before = (created_at, row_id)
        rows = await self.repo.find_page_desc(
            {"tenant_id": tenant_id, "person_id": person_id}, before=before, limit=limit + 1)
        page, more = rows[:limit], len(rows) > limit
        fields = ("digest", "imported_at", "replaced_at", "expires_at", "summary")
        return {
            "sessions": [{field: row.get(field) for field in fields} for row in page if not _expired(row, now)],
            "next_cursor": f"{page[-1]['created_at']}~{page[-1]['id']}" if more else None,
        }

    async def each_for(self, tenant_id: str, person_id: str, *, now: datetime) -> AsyncIterator[dict]:
        """Every session the person can still read, whole, a page at a time."""
        before = None
        while True:
            page = await self.repo.find_page_desc(
                {"tenant_id": tenant_id, "person_id": person_id}, before=before, limit=_PAGE)
            for row in page:
                if not _expired(row, now):
                    yield row
            if len(page) < _PAGE:
                return
            before = (page[-1]["created_at"], page[-1]["id"])

    async def delete(self, tenant_id: str, person_id: str, session_ref: str) -> bool:
        row = await self._own_row(tenant_id, person_id, session_ref)
        if row is None:
            return False
        if await _held(tenant_id, person_id):
            raise RecordOnHold
        await _forget_alerts(tenant_id, person_id, {session_ref})
        deleted = await self.repo.delete_for_tenant_where(tenant_id, "id", [row["id"]]) > 0
        await _forget_alerts(tenant_id, person_id, {session_ref})       # one that an import wrote meanwhile
        return deleted

    async def _ids_of(self, tenant_id: str, person_id: str) -> list[str]:
        found: list[str] = []
        before = None
        while True:
            page = await self.repo.find_page_desc(
                {"tenant_id": tenant_id, "person_id": person_id}, before=before, limit=_PAGE)
            found += [row["id"] for row in page]
            if len(page) < _PAGE:
                return found
            before = (page[-1]["created_at"], page[-1]["id"])

    async def delete_for_person(self, tenant_id: str, person_id: str) -> int:
        """Delete every session of a person who lost access. A legal hold keeps them all."""
        ids = await self._ids_of(tenant_id, person_id)
        if not ids or await _held(tenant_id, person_id):
            return 0
        await _forget_alerts(tenant_id, person_id)
        deleted = await self.repo.delete_for_tenant_where(tenant_id, "id", ids)
        await _forget_alerts(tenant_id, person_id)                      # any that an import wrote meanwhile
        return deleted

    async def block_reimport(self, tenant_id: str, person_id: str) -> None:
        """Before an erasure: stop this person's saved sessions from being imported again."""
        for row_id in await self._ids_of(tenant_id, person_id):
            await self.blocks.insert_if_absent(row_id, {"tenant_id": tenant_id}, tenant_id)

    async def purge_expired(self, *, now: datetime) -> int:
        """Delete every expired row that no legal hold covers."""
        # Read every page first, then delete, so deletions never shift the pages.
        expired: list[tuple[str, str, str, str]] = []
        before = None
        while True:
            page = await self.repo.find_page_desc(before=before, limit=_PAGE)
            expired += [(row["tenant_id"], row["person_id"], row["session_ref"], row["digest"])
                        for row in page if _expired(row, now)]
            if len(page) < _PAGE:
                break
            before = (page[-1]["created_at"], page[-1]["id"])
        purged = 0
        for tenant_id, person_id, session_ref, digest in expired:
            if not await _held(tenant_id, person_id):
                # By digest: a longer file saved since the read is a new record and stays.
                deleted = await self.repo.delete_for_tenant_where(tenant_id, "digest", [digest])
                if deleted:
                    await _forget_alerts(tenant_id, person_id, {session_ref})
                purged += deleted
        return purged
