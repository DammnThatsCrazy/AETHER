"""Tenant-owned storage for work evidence (JSONB tables, Postgres or in-memory).

* ``work_evidence_cases`` — payment-exception cases and their revisions.
* ``work_evidence_grants`` — authority granted elsewhere, as observed.
* ``work_evidence_attempts`` — agent attempts with artifact digests and observed actions.
* ``work_evidence_verdicts`` — reviewer verdicts (case tool or tenant annotation).
* ``work_evidence_case_events`` — case-tool timestamps.
* ``work_evidence_costs`` — estimated, incurred and settled costs.
* ``work_evidence_disclosures`` — tenant authorizations to release a signed summary.
* ``work_evidence_marketplace_tasks`` — tasks read from marketplace connectors (AgenC).
* ``work_evidence_case_meter`` — cases metered per tenant per month.
* ``work_evidence_economic_records`` and ``work_evidence_economic_snapshots`` — agent economics,
  written by ``economics/store.py``.

Every table is erased by the ``work_evidence_records`` DSR component; person
references (reviewer, requester, sponsor, case-tool actor) are scrubbed by
``erase_subject_refs``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from repositories.repos import BaseRepository, tenant_record_id
from shared.common.all_rows import ALL_ROWS

TABLES = (
    "work_evidence_cases",
    "work_evidence_grants",
    "work_evidence_attempts",
    "work_evidence_verdicts",
    "work_evidence_case_events",
    "work_evidence_costs",
    "work_evidence_disclosures",
    "work_evidence_marketplace_tasks",
    "work_evidence_case_meter",
    "work_evidence_economic_records",
    "work_evidence_economic_snapshots",
)
ERASED_REF = "[erased]"
PAGE_SIZE = 500
ERASE_ATTEMPTS = 8


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class _TenantRepo(BaseRepository):
    """Rows keyed by a natural id unique only inside one tenant (see ``ai_visibility.store``)."""

    async def get(self, tenant_id: str, record_id: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(tenant_record_id(tenant_id, record_id))
        if not row or row.get("tenant_id") != tenant_id:
            return None
        return row

    async def put(self, tenant_id: str, record_id: str, data: dict[str, Any]) -> dict[str, Any]:
        data = {**data, "tenant_id": tenant_id, "record_id": record_id}
        return await self.insert_tenant_scoped(tenant_record_id(tenant_id, record_id), data, tenant_id)

    async def insert_if_absent(self, record_id: str, data: dict, tenant_id: str) -> bool:
        return await super().insert_if_absent(tenant_record_id(tenant_id, record_id),
                                              {**data, "tenant_id": tenant_id, "record_id": record_id}, tenant_id)

    async def replace_if_matches(self, record_id: str, data: dict, tenant_id: str,
                                 expected: dict[str, Any]) -> bool:
        return await super().replace_if_matches(tenant_record_id(tenant_id, record_id),
                                                {**data, "tenant_id": tenant_id, "record_id": record_id},
                                                tenant_id, expected)

    async def list(self, tenant_id: str, *, limit: int = 500, **filters: Any) -> list[dict[str, Any]]:
        return await self.find_many({"tenant_id": tenant_id, **filters}, limit=limit)

    async def list_all(self, tenant_id: str, **filters: Any) -> list[dict[str, Any]]:
        """Every matching row, paged oldest first, so a long case history is never cut off."""
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        offset = 0
        while True:
            page = await self.find_many({"tenant_id": tenant_id, **filters}, limit=PAGE_SIZE, offset=offset,
                                        sort_by="created_at", sort_order="asc")
            for row in page:
                key = str(row.get("id") or row.get("record_id"))
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
            if len(page) < PAGE_SIZE:
                return rows
            offset += PAGE_SIZE

    async def purge_tenant(self, tenant_id: str) -> int:
        rows = await self.find_many({"tenant_id": tenant_id}, limit=ALL_ROWS)
        if not rows:
            return 0
        return await self.delete_for_tenant_where(tenant_id, "id", [r["id"] for r in rows])


class CaseRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_cases")


class GrantRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_grants")


class AttemptRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_attempts")


class VerdictRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_verdicts")


class CaseEventRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_case_events")


class CostRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_costs")


class DisclosureRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_disclosures")


class MarketplaceTaskRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("work_evidence_marketplace_tasks")


class CaseAllowanceExceeded(Exception):
    pass


class CaseMeterRepository(_TenantRepo):
    """One row per tenant per month: the case revisions metered so far.

    Metering a key is idempotent, and every change is a compare-and-swap on
    ``revision``, so concurrent evaluations never meter a case twice or pass
    the monthly allowance between them.
    """

    ATTEMPTS = 50

    def __init__(self) -> None:
        super().__init__("work_evidence_case_meter")

    async def used(self, tenant_id: str, month: str) -> int:
        row = await self.get(tenant_id, month)
        return len((row or {}).get("keys") or [])

    async def meter(self, tenant_id: str, month: str, key: str, *, allowance: int) -> bool:
        """Count ``key`` once this month. True if newly counted. Raises ``CaseAllowanceExceeded``."""
        for _ in range(self.ATTEMPTS):
            row = await self.get(tenant_id, month)
            if row is None:
                await self.insert_if_absent(month, {"month": month, "keys": [], "revision": 0}, tenant_id)
                continue
            keys = list(row.get("keys") or [])
            if key in keys:
                return False
            if len(keys) + 1 > allowance:
                raise CaseAllowanceExceeded(month)
            rev = int(row.get("revision") or 0)
            if await self.replace_if_matches(month, {**row, "keys": [*keys, key], "revision": rev + 1,
                                                     "updated_at": now_iso()}, tenant_id, {"revision": rev}):
                return True
        raise RuntimeError("work evidence case meter is contended; retry")

    DELIVERY_LEASE_SECONDS = 300

    async def reserved_month(self, tenant_id: str, key: str) -> Optional[str]:
        """The month a case revision was first metered in, or None if it never was."""
        row = await self.get(tenant_id, f"rev:{key}")
        return str(row["month"]) if row and row.get("month") else None

    async def reserve(self, tenant_id: str, key: str, month: str) -> str:
        """Record ``key``'s metering month once; returns the month that holds it."""
        await self.insert_if_absent(f"rev:{key}", {"key": key, "month": month, "at": now_iso()}, tenant_id)
        return await self.reserved_month(tenant_id, key) or month

    async def delivered(self, tenant_id: str, month: str, key: str) -> bool:
        """Whether the usage event for ``key`` reached billing (a metered key may still be pending)."""
        return key in ((await self.get(tenant_id, month)) or {}).get("delivered", [])

    async def _update(self, tenant_id: str, month: str, change: Callable[[dict], Optional[dict]]) -> bool:
        """Compare-and-swap ``change(row)`` onto the month row; ``change`` returns None to make no write."""
        for _ in range(self.ATTEMPTS):
            row = await self.get(tenant_id, month)
            if row is None:
                return False
            new = change(row)
            if new is None:
                return False
            rev = int(row.get("revision") or 0)
            if await self.replace_if_matches(month, {**new, "revision": rev + 1, "updated_at": now_iso()},
                                             tenant_id, {"revision": rev}):
                return True
        raise RuntimeError("work evidence case meter is contended; retry")

    async def claim_delivery(self, tenant_id: str, month: str, key: str) -> bool:
        """Take the right to deliver ``key``'s usage event. False if delivered or another request holds it."""
        now = datetime.now(timezone.utc)

        def change(row: dict) -> Optional[dict]:
            if key not in (row.get("keys") or []) or key in (row.get("delivered") or []):
                return None
            held = (row.get("delivering") or {}).get(key)
            if held and (now - datetime.fromisoformat(held)).total_seconds() < self.DELIVERY_LEASE_SECONDS:
                return None
            return {**row, "delivering": {**(row.get("delivering") or {}), key: now.isoformat()}}

        return await self._update(tenant_id, month, change)

    async def release_delivery(self, tenant_id: str, month: str, key: str) -> None:
        def change(row: dict) -> Optional[dict]:
            if key not in (row.get("delivering") or {}):
                return None
            return {**row, "delivering": {k: v for k, v in (row.get("delivering") or {}).items() if k != key}}

        await self._update(tenant_id, month, change)

    async def mark_delivered(self, tenant_id: str, month: str, key: str) -> None:
        def change(row: dict) -> Optional[dict]:
            if key in (row.get("delivered") or []):
                return None
            return {**row, "delivered": [*(row.get("delivered") or []), key],
                    "delivering": {k: v for k, v in (row.get("delivering") or {}).items() if k != key}}

        await self._update(tenant_id, month, change)


REPOSITORIES = (CaseRepository, GrantRepository, AttemptRepository, VerdictRepository, CaseEventRepository,
                CostRepository, DisclosureRepository, MarketplaceTaskRepository, CaseMeterRepository)

# Fields that hold a person reference, per repository.
_PERSON_FIELDS = {
    CaseRepository: ("sponsor_ref", "requester_ref"),
    VerdictRepository: ("reviewer_ref", "note"),
    CaseEventRepository: ("actor_ref",),
    GrantRepository: ("grantor_ref",),
    DisclosureRepository: ("authorized_by",),
    MarketplaceTaskRepository: ("task_creator", "signing_wallet", "payout_wallet"),
}


def held_tables() -> tuple[str, ...]:
    """Every table ``erase_subject_refs`` rewrites: a legal hold on any of them keeps the subject's refs."""
    return (*(repo_cls().table_name for repo_cls in _PERSON_FIELDS),
            "work_evidence_economic_records", "work_evidence_economic_snapshots")


async def erase_tenant(tenant_id: str) -> dict[str, int]:
    """Delete every work evidence row the tenant owns (tenant offboarding / DSR component)."""
    if not tenant_id:
        raise ValueError("tenant_id is required")
    from .economics.store import REPOSITORIES as economic  # that module builds on this one

    return {repo().table_name: await repo().purge_tenant(tenant_id) for repo in (*REPOSITORIES, *economic)}


async def erase_subject_refs(tenant_id: str, subject_refs: list[str]) -> int:
    """Replace a data subject's references (reviewer, requester, sponsor, actor) with ``[erased]``.

    Verdicts, events and grants keep their place in the case record (the
    evidence stays countable); who made them does not survive. A verdict's
    free-text note goes with its reviewer.
    """
    if not tenant_id or not subject_refs:
        return 0
    refs = set(subject_refs)
    changed = 0
    for repo_cls, fields in _PERSON_FIELDS.items():
        repo = repo_cls()
        for row in await repo.list_all(tenant_id):
            if _scrubbed(row, fields, refs) is None:
                continue
            if await _scrub_row(repo, tenant_id, row.get("record_id") or row["id"], row, fields, refs):
                changed += 1
    from .economics.store import erase_economic_refs  # that module builds on this one

    return changed + await erase_economic_refs(tenant_id, refs)


def _scrubbed(row: dict[str, Any], fields: tuple[str, ...], refs: set[str]) -> Optional[dict[str, Any]]:
    """The row with the subject's references erased, or ``None`` when it names none of them."""
    ref_fields = [f for f in fields if f != "note"]
    settlement = row.get("settlement") if isinstance(row.get("settlement"), dict) else None
    nested = settlement is not None and settlement.get("payer") in refs
    if not nested and not any(row.get(f) in refs for f in ref_fields):
        return None
    scrubbed = dict(row)
    for f in ref_fields:
        if scrubbed.get(f) in refs:
            scrubbed[f] = ERASED_REF
    if nested:
        scrubbed["settlement"] = {**settlement, "payer": ERASED_REF}
    if "note" in fields and scrubbed.get("note"):
        scrubbed["note"] = None
    scrubbed["subject_erased"] = True
    return scrubbed


async def _scrub_row(repo: "_TenantRepo", tenant_id: str, record_id: str, row: dict[str, Any],
                     fields: tuple[str, ...], refs: set[str]) -> bool:
    """Compare-and-swap the scrub, advancing ``row_version`` so a writer holding the pre-erasure row loses.

    On contention the row is re-read and scrubbed again, so a concurrent case
    revision or grant revocation is kept and the subject still goes.
    """
    for _ in range(ERASE_ATTEMPTS):
        scrubbed = _scrubbed(row, fields, refs)
        if scrubbed is None:
            return False
        version = row.get("row_version")
        guard = ({"row_version": version} if version is not None
                 else {"updated_at": row["updated_at"]} if row.get("updated_at") else {})
        scrubbed.update({"row_version": int(version or 0) + 1, "updated_at": now_iso()})
        if await repo.replace_if_matches(record_id, scrubbed, tenant_id, guard):
            return True
        row = await repo.get(tenant_id, record_id) or {}
    raise RuntimeError("work_evidence_erasure_contended")


__all__ = ["AttemptRepository", "CaseAllowanceExceeded", "CaseEventRepository", "CaseMeterRepository",
           "CaseRepository", "CostRepository", "DisclosureRepository", "ERASED_REF", "GrantRepository",
           "MarketplaceTaskRepository", "REPOSITORIES", "TABLES", "VerdictRepository", "erase_subject_refs", "held_tables",
           "erase_tenant", "now_iso"]
