"""Tenant-owned storage for AI visibility (JSONB tables, Postgres or in-memory).

* ``ai_visibility_question_sets`` — question sets with brands, cadence and revision.
* ``ai_visibility_brand_facts`` — the tenant's own facts (prices, features, limits).
* ``ai_visibility_probe_runs`` — one row per run: plan, estimate, spend, state, scores.
* ``ai_visibility_answers`` — every answer with its citations and analysis.
* ``ai_visibility_site_checks`` — the latest crawler-access and site-health report per site.
* ``ai_visibility_source_snapshots`` — the latest pull from each connected source.
* ``ai_visibility_fixes`` — drafted fixes and their review history.
* ``ai_visibility_harness_runs`` — coding-agent install certification runs.
* ``ai_visibility_budget_ledger`` — answers and spend reserved or used per tenant per month.

Every table is erased by the ``ai_visibility_records`` component. Mined
questions keep only redacted text and an opaque ``source_ref``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository, tenant_record_id

from .contracts import digest
from shared.common.all_rows import ALL_ROWS

TABLES = (
    "ai_visibility_question_sets",
    "ai_visibility_brand_facts",
    "ai_visibility_probe_runs",
    "ai_visibility_answers",
    "ai_visibility_site_checks",
    "ai_visibility_source_snapshots",
    "ai_visibility_fixes",
    "ai_visibility_harness_runs",
    "ai_visibility_budget_ledger",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class _TenantRepo(BaseRepository):
    """Rows keyed by a natural id that is unique only inside one tenant.

    Natural ids here (``src_ga4``, ``site_example.com``, a fact digest, a
    seeded set id) repeat across tenants, so the stored row id is always
    ``tenant_record_id(tenant_id, natural_id)``. Callers pass and see natural
    ids; ``record_id`` on each row keeps the natural id for list readers.
    """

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
                                              {**data, "record_id": record_id}, tenant_id)

    async def replace_if_matches(self, record_id: str, data: dict, tenant_id: str,
                                 expected: dict[str, Any]) -> bool:
        return await super().replace_if_matches(tenant_record_id(tenant_id, record_id),
                                                {**data, "record_id": record_id}, tenant_id, expected)

    async def list(self, tenant_id: str, *, limit: int = 200, **filters: Any) -> list[dict[str, Any]]:
        return await self.find_many({"tenant_id": tenant_id, **filters}, limit=limit)

    async def purge_tenant(self, tenant_id: str) -> int:
        rows = await self.find_many({"tenant_id": tenant_id}, limit=ALL_ROWS)
        if not rows:
            return 0
        return await self.delete_for_tenant_where(tenant_id, "id", [r["id"] for r in rows])


class QuestionSetRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_question_sets")

    async def save(self, tenant_id: str, doc: dict[str, Any], *, expected_revision: Optional[int]) -> bool:
        """Create (``expected_revision`` None) or replace only the revision the caller read."""
        row = {**doc, "tenant_id": tenant_id}
        if expected_revision is None:
            if await self.get(tenant_id, doc["set_id"]) is not None:
                return False
            row["revision"] = 1
            return await self.insert_if_absent(doc["set_id"], row, tenant_id)
        current = await self.get(tenant_id, doc["set_id"])
        if current is None:
            return False
        row["revision"] = expected_revision + 1
        row["created_at"] = current.get("created_at")
        return await self.replace_if_matches(doc["set_id"], row, tenant_id, {"revision": expected_revision})


class BrandFactRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_brand_facts")


class ProbeRunRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_probe_runs")


class AnswerRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_answers")

    @staticmethod
    def answer_id(run_id: str, question_id: str, engine: str, country: str, repeat: int) -> str:
        return "aa_" + digest(run_id, question_id, engine, country, repeat)

    async def for_run(self, tenant_id: str, run_id: str) -> list[dict[str, Any]]:
        return await self.find_many({"tenant_id": tenant_id, "run_id": run_id}, limit=ALL_ROWS)


class SiteCheckRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_site_checks")


LISTINGS_RECORD = "third_party_listings"


def latest_site_report(rows: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The newest site-check report among ``ai_visibility_site_checks`` rows."""
    sites = [r for r in rows if r.get("report") is not None]
    row = max(sites, key=lambda r: str(r.get("checked_at") or ""), default=None)
    return (row or {}).get("report")


def stored_listings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The latest third-party listing check per URL (kept beside site checks)."""
    row = next((r for r in rows if r.get("kind") == LISTINGS_RECORD), None)
    return list(((row or {}).get("listings") or {}).values())


class SourceSnapshotRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_source_snapshots")


class FixRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_fixes")

    async def transition(self, tenant_id: str, fix_id: str, expected_state: str, data: dict[str, Any]) -> bool:
        current = await self.get(tenant_id, fix_id)
        if current is None:
            return False
        row = {**current, **data, "tenant_id": tenant_id}
        return await self.replace_if_matches(fix_id, row, tenant_id, {"state": expected_state})


class HarnessRunRepository(_TenantRepo):
    def __init__(self) -> None:
        super().__init__("ai_visibility_harness_runs")


class BudgetCapExceeded(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class BudgetLedgerRepository(_TenantRepo):
    """One row per tenant per month: answers and spend reserved or used.

    Every change is a compare-and-swap on ``revision``, so runs admitted at
    the same time (on one process or many) can never reserve more than the
    caps between them.
    """

    ATTEMPTS = 50

    def __init__(self) -> None:
        super().__init__("ai_visibility_budget_ledger")

    async def usage(self, tenant_id: str, month: str) -> tuple[int, float]:
        row = await self.get(tenant_id, month)
        return (int(row.get("answers") or 0), round(float(row.get("spend_usd") or 0.0), 4)) if row else (0, 0.0)

    async def adjust(self, tenant_id: str, month: str, answers: int, spend_usd: float, *,
                     answer_cap: Optional[int] = None, spend_cap_usd: Optional[float] = None) -> tuple[int, float]:
        """Add (or, with negative values, return) answers and spend. Raises ``BudgetCapExceeded``."""
        for _ in range(self.ATTEMPTS):
            row = await self.get(tenant_id, month)
            if row is None:
                await self.insert_if_absent(month, {"tenant_id": tenant_id, "month": month, "answers": 0,
                                                    "spend_usd": 0.0, "revision": 0}, tenant_id)
                continue
            new_answers = max(0, int(row.get("answers") or 0) + int(answers))
            new_spend = round(max(0.0, float(row.get("spend_usd") or 0.0) + float(spend_usd)), 6)
            if answers > 0 and answer_cap is not None and new_answers > answer_cap:
                raise BudgetCapExceeded("monthly_answer_cap_exceeded")
            if spend_usd > 0 and spend_cap_usd is not None and new_spend > spend_cap_usd + 1e-9:
                raise BudgetCapExceeded("monthly_spend_cap_exceeded")
            rev = int(row.get("revision") or 0)
            if await self.replace_if_matches(month, {**row, "tenant_id": tenant_id, "answers": new_answers,
                                                     "spend_usd": new_spend, "revision": rev + 1,
                                                     "updated_at": now_iso()}, tenant_id, {"revision": rev}):
                return new_answers, round(new_spend, 4)
        raise RuntimeError("ai visibility budget ledger is contended; retry")


REPOSITORIES = (QuestionSetRepository, BrandFactRepository, ProbeRunRepository, AnswerRepository,
                SiteCheckRepository, SourceSnapshotRepository, FixRepository, HarnessRunRepository,
                BudgetLedgerRepository)


async def erase_tenant(tenant_id: str) -> dict[str, int]:
    """Delete every AI visibility row the tenant owns (tenant offboarding / DSR component)."""
    if not tenant_id:
        raise ValueError("tenant_id is required")
    return {repo().table_name: await repo().purge_tenant(tenant_id) for repo in REPOSITORIES}


ERASE_RETRIES = 5
ERASED_TEXT = "[erased]"


def _scrub_run(run: dict[str, Any], qids: set[str]) -> Optional[dict[str, Any]]:
    """The run with every copy of the erased questions' text removed, or ``None`` if it held none.

    A run summary copies question text into ``scores.nobody_recommended`` and
    into ``changes`` (gained, lost, moved). Those entries are dropped; the
    aggregate counts and rates carry no text and stay as they were measured.
    """
    changed = False
    scores = dict(run.get("scores") or {})
    if scores.get("nobody_recommended"):
        kept = [q for q in scores["nobody_recommended"] if q.get("question_id") not in qids]
        if len(kept) != len(scores["nobody_recommended"]):
            scores["nobody_recommended"], changed = kept, True
    changes = dict(run.get("changes") or {})
    for key in ("gained", "lost", "moved"):
        if changes.get(key):
            kept = [c for c in changes[key] if c.get("question_id") not in qids]
            if len(kept) != len(changes[key]):
                changes[key], changed = kept, True
    if not changed:
        return None
    return {**run, **({"scores": scores} if run.get("scores") else {}),
            **({"changes": changes} if run.get("changes") else {})}


def _without(value: Any, texts: set[str]) -> Any:
    """``value`` with every copy of ``texts`` replaced by ``[erased]`` (strings, lists, dicts)."""
    if isinstance(value, str):
        for t in texts:
            if t and t in value:
                value = value.replace(t, ERASED_TEXT)
        return value
    if isinstance(value, list):
        return [_without(v, texts) for v in value]
    if isinstance(value, dict):
        return {k: _without(v, texts) for k, v in value.items()}
    return value


def _scrub_fix(fix: dict[str, Any], qids: set[str], texts: set[str]) -> Optional[dict[str, Any]]:
    """A fix that quotes an erased question keeps its state and history, not the quoted text.

    A fix drafted from one question loses its title, body and quoted question;
    a fix that aggregates several (listicle outreach) loses every copy of the
    erased questions' text and their ids, and keeps the rest.
    """
    if fix.get("question_id") in qids:
        evidence = {**(fix.get("evidence") or {}), "question": ERASED_TEXT}
        return {**fix, "title": ERASED_TEXT, "body": ERASED_TEXT, "evidence": evidence, "question_erased": True}
    evidence = dict(fix.get("evidence") or {})
    contributed = set(evidence.get("question_ids") or ())
    scrubbed = {**fix, "title": _without(fix.get("title"), texts), "body": _without(fix.get("body"), texts),
                "evidence": _without(evidence, texts)}
    if contributed & qids:
        scrubbed["evidence"]["question_ids"] = sorted(contributed - qids)
        scrubbed["evidence"]["questions"] = [q for q in scrubbed["evidence"].get("questions") or []
                                             if q != ERASED_TEXT]
    if scrubbed == fix:
        return None
    return {**scrubbed, "question_erased": True}


async def erase_source_refs(tenant_id: str, source_refs: list[str]) -> int:
    """Erase every copy of questions mined from an erased source document (a ticket, a call).

    Mined questions are dropped from their question sets; every stored answer
    that copied such a question is deleted; run summaries drop the entries
    that quote it; and fixes drafted from it keep their lifecycle but lose the
    quoted text. Neither the question text nor its ``source_ref`` survives.
    Returns the number of rows changed or removed.
    """
    if not tenant_id or not source_refs:
        return 0
    refs = set(source_refs)
    repo = QuestionSetRepository()
    removed = 0
    qids: set[str] = set()
    texts: set[str] = set()
    for listed in await repo.list(tenant_id, limit=ALL_ROWS):
        row: Optional[dict[str, Any]] = listed
        set_id = listed.get("record_id") or listed["set_id"]
        # A set edited meanwhile fails the revision match: re-read and retry,
        # and fail the erasure (so it is retried) rather than report success.
        for _ in range(ERASE_RETRIES):
            if row is None:
                break
            questions = row.get("questions") or []
            kept = [q for q in questions if q.get("source_ref") not in refs]
            if len(kept) == len(questions):
                break
            rev = int(row.get("revision") or 0)
            if await repo.replace_if_matches(set_id, {**row, "questions": kept, "revision": rev + 1}, tenant_id,
                                             {"revision": rev}):
                qids |= {q.get("question_id") for q in questions if q.get("source_ref") in refs}
                texts |= {q.get("text") for q in questions if q.get("source_ref") in refs and q.get("text")}
                removed += len(questions) - len(kept)
                break
            row = await repo.get(tenant_id, set_id)
        else:
            raise RuntimeError(f"question set {set_id} kept changing during erasure; retry the erasure")
    answers = AnswerRepository()
    hit = []
    for a in await answers.list(tenant_id, limit=ALL_ROWS):
        q = a.get("question") or {}
        if q.get("source_ref") in refs:
            hit.append(a["id"])
            qids.add(q.get("question_id"))
            if q.get("text"):
                texts.add(q["text"])
    if hit:
        removed += await answers.delete_for_tenant_where(tenant_id, "id", hit)
    qids.discard(None)
    if qids:
        runs = ProbeRunRepository()
        for run in await runs.list(tenant_id, limit=ALL_ROWS):
            scrubbed = _scrub_run(run, qids)
            if scrubbed is not None:
                await runs.put(tenant_id, run.get("run_id") or run["id"], scrubbed)
                removed += 1
        fixes = FixRepository()
        for fix in await fixes.list(tenant_id, limit=ALL_ROWS):
            scrubbed = _scrub_fix(fix, qids, texts)
            if scrubbed is not None:
                await fixes.put(tenant_id, fix.get("fix_id") or fix["id"], scrubbed)
                removed += 1
    return removed


__all__ = ["AnswerRepository", "BrandFactRepository", "BudgetCapExceeded", "BudgetLedgerRepository", "FixRepository", "HarnessRunRepository",
           "LISTINGS_RECORD", "ProbeRunRepository", "QuestionSetRepository", "REPOSITORIES", "SiteCheckRepository",
           "latest_site_report", "stored_listings",
           "SourceSnapshotRepository", "TABLES", "erase_source_refs", "erase_tenant", "now_iso"]
