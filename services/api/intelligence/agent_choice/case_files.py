"""Sealed case files: one explained decision, kept as it was.

``agent_case_files`` holds one row per file. ``content`` is the exact text that was
sealed, ``digest`` its SHA-256. The digest is also in the audit entry written when the
file was sealed, so a change to the row alone shows (``seal_of``). A seal shows that
the file is as it was. It does not show that the agent's report was true.

The sealed text does not hold the ID of the person the decision was for: a decision
that has it anywhere else, such as in an option's name, is not sealed. The text holds a
commitment, SHA-256 of a random salt and the person's ID. The ID and the salt are beside
it, so both can be hidden or erased and the seal still checks.

``agent_case_file_releases`` holds one row per release to one named outside person.
A release that began before the file's person was erased is over.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Literal, Optional

from governance.security.repositories import SecurityAuditEventRepository, _ScopedRepo
from repositories.repos import UserRepository, canonical_utc_timestamp
from shared.logger.logger import get_logger
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.case_files")

TABLE = "agent_case_files"
RELEASES = "agent_case_file_releases"
SCHEMA = "aether.case-file.v1"
SEALED, OPENED = "choice360.case_file_sealed", "choice360.case_file_opened"
MAX_FILES = 1000            # per workspace
MAX_OPEN_RELEASES = 20      # per file
MAX_LISTED = 50
_PAGE = 200
_ERASED = "agent_case_file_person"    # the marker of an erased ID, for a file that is being sealed right now
_TIME = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+(Z|[+-]\d\d:?\d\d)?")

Seal = Literal["intact", "changed", "unchecked"]


class NamesThePerson(Exception):
    """The decision holds the person's ID somewhere that sealing cannot take it out of."""


class OnHold(Exception):
    """A legal hold covers this file, so it cannot be deleted."""


class CaseFileRepository(_ScopedRepo):
    def __init__(self) -> None:
        super().__init__(TABLE)


class CaseFileReleaseRepository(_ScopedRepo):
    def __init__(self) -> None:
        super().__init__(RELEASES)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    return canonical_utc_timestamp(moment)


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _commitment(salt: str, person_ref: str) -> str:
    return digest_of(f"{salt}\n{person_ref}")


def address(email: str) -> str:
    return email.strip().casefold()


# ── Sealing ──────────────────────────────────────────────────────────────────

def _texts(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)


def _names(content: Any, person_ref: str) -> bool:
    """Whether the ID stands anywhere in it as a word of its own. A time is no name."""
    word = re.compile(rf"(?<![^\W_]){re.escape(person_ref)}(?![^\W_])", re.IGNORECASE)
    return any(word.search(text) for text in _texts(content) if not _TIME.fullmatch(text))


def compose(tenant_id: str, *, agent_ref: str, run_id: Optional[str], decision: dict[str, Any], truncated: bool,
            person_ref: Optional[str]) -> dict[str, Any]:
    """The row for a new file. ``decision`` must already be without the person, or ``NamesThePerson``."""
    if person_ref and _names([decision, agent_ref, run_id], person_ref):
        raise NamesThePerson
    salt = secrets.token_hex(16) if person_ref else None
    sealed_at = _stamp(_now())
    text = json.dumps({
        "schema": SCHEMA, "sealed_at": sealed_at, "decision": decision,
        "scope": {"agent": agent_ref, "run": run_id, "all_facts_read": not truncated,
                  "person": "withheld" if person_ref else "not_recorded", "read_with": ["agent:manage"]},
        "person_commitment": _commitment(salt, person_ref) if salt and person_ref else None,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {"id": secrets.token_hex(16), "tenant_id": tenant_id, "sealed_at": sealed_at, "content": text, "digest": digest_of(text),
            "agent_ref": agent_ref, "decision_ref": decision["decision_ref"],
            "person_ref": person_ref, "person_salt": salt, "person_erased_at": None}


def _erased_id(tenant_id: str, ref: str) -> str:
    return digest_of(f"{tenant_id}|{_ERASED}|{ref}")


async def _was_erased(row: dict[str, Any]) -> bool:
    """Whether an erasure covers what this file says about its person.

    It does when it was asked for after the decision, even if it ran before the file was
    stored. The request's own marker names only the ID it was made for, so the erasure of
    case files marks every other ID of the person itself (``erase_subject``)."""
    from governance.consent.erasure_fence import ErasureMarkerRepository, erasure_fences_event

    tenant_id, person_ref = row["tenant_id"], row["person_ref"]
    decided = coerce_utc_lenient(content_of(row)["decision"].get("decided_at"))
    known = min(decided, coerce_utc_lenient(row["sealed_at"])) if decided else None
    if await erasure_fences_event(tenant_id, user_id=person_ref, anonymous_id=person_ref, received_at=known):
        return True
    marker_id = _erased_id(tenant_id, person_ref)
    marker = (await ErasureMarkerRepository().lookup([marker_id])).get(marker_id)
    erased = coerce_utc_lenient(marker.get("submitted_at")) if marker else None
    return marker is not None and (known is None or erased is None or erased >= known)


async def keep(row: dict[str, Any], audit_event_id: str) -> dict[str, Any]:
    """Store a sealed file. A person erased meanwhile is not kept in it."""
    kept = await CaseFileRepository().insert(row["id"], {**row, "audit_event_id": audit_event_id})
    if row["person_ref"]:
        try:
            erased = await _was_erased(row)
        except Exception:
            await CaseFileRepository().delete(row["id"])
            raise
        if erased:
            kept = await _forget(kept)
    return kept


async def is_full(tenant_id: str) -> bool:
    return await CaseFileRepository().count({"tenant_id": tenant_id}) >= MAX_FILES


# ── Reading ──────────────────────────────────────────────────────────────────

async def find(tenant_id: str, file_ref: str) -> Optional[dict[str, Any]]:
    row = await CaseFileRepository().find_by_id(file_ref)
    return row if row and row.get("tenant_id") == tenant_id else None


async def newest(tenant_id: str, offset: int = 0) -> tuple[list[dict[str, Any]], bool]:
    """Up to ``MAX_LISTED`` files, newest first, and whether there are older ones."""
    rows = await CaseFileRepository().find_many(
        filters={"tenant_id": tenant_id}, limit=MAX_LISTED + 1, offset=offset, sort_by="sealed_at")
    return rows[:MAX_LISTED], len(rows) > MAX_LISTED


def _beside_agrees(row: dict[str, Any], content: dict[str, Any]) -> bool:
    """Whether what stands beside the sealed text is what the text says."""
    scope, decision = content.get("scope") or {}, content.get("decision") or {}
    if (row["sealed_at"], row["agent_ref"], row["decision_ref"]) != (
            content.get("sealed_at"), scope.get("agent"), decision.get("decision_ref")):
        return False
    if row["person_ref"]:
        return _commitment(row["person_salt"] or "", row["person_ref"]) == content.get("person_commitment")
    return bool(content.get("person_commitment")) == bool(row["person_erased_at"])


async def seal_of(row: dict[str, Any]) -> Seal:
    """Whether the file is as it was sealed. ``unchecked`` when the audit entry is missing or cannot be read."""
    if digest_of(row["content"]) != row["digest"]:
        return "changed"
    if not _beside_agrees(row, content_of(row)):
        return "changed"
    try:
        entry = await SecurityAuditEventRepository().find_by_id(row["audit_event_id"])
    except Exception as error:  # noqa: BLE001 - not being able to look is not a broken seal
        logger.warning("case file seal could not be checked (%s)", type(error).__name__)
        return "unchecked"
    if entry is None:
        # Another entry for this file means that the row no longer points to its own. Without any, nobody can tell.
        others = await SecurityAuditEventRepository().count({"tenant_id": row["tenant_id"], "event_type": SEALED, "resource_id": row["id"]})
        return "changed" if others else "unchecked"
    same = (entry.get("tenant_id"), entry.get("event_type"), entry.get("resource_id"), (entry.get("metadata") or {}).get("digest"))
    return "intact" if same == (row["tenant_id"], SEALED, row["id"], row["digest"]) else "changed"


def content_of(row: dict[str, Any]) -> dict[str, Any]:
    """The sealed content, or nothing where it was damaged beyond reading."""
    try:
        content = json.loads(row["content"])
    except ValueError:
        return {}
    return content if isinstance(content, dict) else {}


def person_of(row: dict[str, Any], *, show: bool) -> dict[str, Any]:
    if row["person_erased_at"]:
        return {"state": "erased", "ref": None}
    if not row["person_ref"]:
        return {"state": "not_recorded", "ref": None}
    return {"state": "known", "ref": row["person_ref"]} if show else {"state": "withheld", "ref": None}


async def refuse_on_hold(row: dict[str, Any]) -> None:
    from shared.storage.lifecycle import StorageLifecycle

    # Without a named person, any hold on this kind of file covers it.
    held = [(TABLE, row["person_ref"]), *((RELEASES, item["email"]) for item in await releases_of(row))]
    for table, ref in held:
        if await StorageLifecycle().active_hold(row["tenant_id"], table, ref) is not None:
            raise OnHold


async def remove(row: dict[str, Any]) -> None:
    # The releases first: if one cannot be deleted, the file is still there to be deleted again.
    for file in (row, None):
        for release in await releases_of(row):      # again after the file, for one made meanwhile
            await CaseFileReleaseRepository().delete(release["id"])
        if file:
            await CaseFileRepository().delete(file["id"])


# ── Releases ─────────────────────────────────────────────────────────────────

def release_state(release: dict[str, Any], file: dict[str, Any]) -> Literal["open", "expired", "withdrawn"]:
    erased_at = file["person_erased_at"]
    if release["withdrawn_at"] or (erased_at and release["released_at"] <= erased_at):
        return "withdrawn"
    return "open" if release["expires_at"] > _stamp(_now()) else "expired"


async def releases_of(file: dict[str, Any]) -> list[dict[str, Any]]:
    return await _all(CaseFileReleaseRepository(), {"tenant_id": file["tenant_id"], "file_ref": file["id"]})


async def release(file: dict[str, Any], release_ref: str, *, email: str, days: int, show_person: bool) -> dict[str, Any]:
    now = _now()
    return await CaseFileReleaseRepository().insert(release_ref, {
        "tenant_id": file["tenant_id"], "file_ref": file["id"], "email": address(email), "show_person": show_person,
        "released_at": _stamp(now), "expires_at": _stamp(now + timedelta(days=days)), "withdrawn_at": None})


async def withdraw(release_row: dict[str, Any]) -> None:
    if not release_row["withdrawn_at"]:
        await CaseFileReleaseRepository().update(release_row["id"], {"withdrawn_at": _stamp(_now())})


async def openings(release_row: dict[str, Any]) -> dict[str, Any]:
    """How often it was opened, from the audit log: every opening is there before it shows anything."""
    about, log = {"tenant_id": release_row["tenant_id"], "event_type": OPENED, "resource_id": release_row["id"]}, SecurityAuditEventRepository()
    last = await log.find_many(filters=about, limit=1, sort_by="created_at")
    return {"openings": await log.count(about) if last else 0, "last_opened_at": last[0]["created_at"] if last else None}


async def for_outside_person(release_ref: str, *, user_id: str, tenant_id: str) -> Optional[tuple[dict[str, Any], dict[str, Any]]]:
    """The open release and its file, when this signed-in person is the one it names."""
    found = await CaseFileReleaseRepository().find_by_id(release_ref)
    user = await UserRepository().find_by_id(user_id)
    if not found or not user or user.get("tenant_id") != tenant_id:
        return None
    if user.get("status") != "active" or user.get("membership_status", "active") != "active" or user.get("email_verified") is not True:
        return None
    if address(str(user.get("email") or "")) != found["email"]:
        return None
    file = await find(found["tenant_id"], found["file_ref"])
    if file is None or release_state(found, file) != "open":
        return None
    return found, file


# ── Erasure ──────────────────────────────────────────────────────────────────

async def _all(repo: _ScopedRepo, filters: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    while True:
        page = await repo.find_many(filters=filters, limit=_PAGE, offset=len(rows))
        rows += page
        if len(page) < _PAGE:
            return rows


async def _forget(row: dict[str, Any]) -> dict[str, Any]:
    return await CaseFileRepository().update(row["id"], {
        "person_ref": None, "person_salt": None, "person_erased_at": _stamp(_now())})


async def erase_subject(tenant_id: str, refs: Iterable[str]) -> int:
    """Remove who a file was about, which ends its releases, and every release to an erased address."""
    from governance.consent.erasure_fence import ErasureMarkerRepository

    changed = 0
    for ref in sorted(set(refs)):
        # The mark first: a file stored after the search below finds it (``keep``).
        await ErasureMarkerRepository().advance(_erased_id(tenant_id, ref), tenant_id, _ERASED, _stamp(_now()))
        for row in await _all(CaseFileRepository(), {"tenant_id": tenant_id, "person_ref": ref}):
            await _forget(row)
            changed += 1
        for row in await _all(CaseFileReleaseRepository(), {"tenant_id": tenant_id, "email": address(ref)}):
            changed += await CaseFileReleaseRepository().delete(row["id"])
    return changed
