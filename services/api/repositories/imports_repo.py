"""
Aether Repository — Import Engine (JSONB tables)

Tenant-scoped persistence for the Import Engine's session lifecycle and its
analyze/map/validate artifacts, over BaseRepository-shaped JSONB tables
(``import_sessions``, ``import_schemas``, ``import_mappings``,
``import_templates``, ``import_validations``, ``import_row_errors``). The raw
uploaded bytes live in the direct-SQL BYTEA repo ``import_files.py``.

Every read is tenant-scoped: a lookup by id that resolves to another tenant's
row raises ``NotFoundError`` rather than leaking it — tenant isolation is
absolute, enforced here at the repository boundary.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS
from shared.common.common import NotFoundError

# Cap on per-validation row errors persisted (the validator computes the full
# count; only this many individual error records are stored/returned).
MAX_ROW_ERRORS = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ImportsRepository:
    """Facade over the Import Engine's JSONB tables."""

    def __init__(self) -> None:
        self.sessions = BaseRepository("import_sessions")
        self.schemas = BaseRepository("import_schemas")
        self.mappings = BaseRepository("import_mappings")
        self.templates = BaseRepository("import_templates")
        self.validations = BaseRepository("import_validations")
        self.row_errors = BaseRepository("import_row_errors")
        self.commits = BaseRepository("import_commits")
        self.rollbacks = BaseRepository("import_rollbacks")

    # ── sessions ───────────────────────────────────────────────────────────

    async def create_session(
        self,
        tenant_id: str,
        *,
        created_by: Optional[str] = None,
        source_kind: str = "file_upload",
        source_id: Optional[str] = None,
    ) -> dict:
        import_id = f"imp_{uuid.uuid4().hex}"
        return await self.sessions.insert(
            import_id,
            {
                "tenant_id": tenant_id,
                "status": "created",
                "source_kind": source_kind,
                "source_id": str(source_id or "").strip() or None,
                "file_count": 0,
                "row_count": None,
                "created_by": created_by,
            },
        )

    async def get_session(self, tenant_id: str, import_id: str) -> dict:
        row = await self.sessions.find_by_id(import_id)
        if row is None or row.get("tenant_id") != tenant_id:
            raise NotFoundError("import session")
        return row

    async def update_session(self, tenant_id: str, import_id: str, **patch: Any) -> dict:
        await self.get_session(tenant_id, import_id)  # tenant guard
        return await self.sessions.update(import_id, patch)

    async def set_status(self, tenant_id: str, import_id: str, status: str) -> dict:
        return await self.update_session(tenant_id, import_id, status=status)

    async def list_sessions(
        self, tenant_id: str, *, limit: int = 50, offset: int = 0
    ) -> list[dict]:
        return await self.sessions.find_many(
            filters={"tenant_id": tenant_id}, limit=limit, offset=offset
        )

    async def count_active_sessions(self, tenant_id: str) -> int:
        """Count the tenant's in-flight (non-terminal) import sessions."""
        from ingestion.imports.contracts import IMPORT_TERMINAL_STATUSES

        rows = await self.sessions.find_many(filters={"tenant_id": tenant_id}, limit=ALL_ROWS)
        return sum(1 for r in rows if r.get("status") not in IMPORT_TERMINAL_STATUSES)

    # ── operator (cross-tenant) reads ────────────────────────────────────────

    async def list_all_sessions(self, *, limit: int = 100) -> list[dict]:
        """All tenants' sessions, newest first (Kyber operator surface only)."""
        return await self.sessions.find_many(
            filters=None, limit=limit, sort_by="created_at", sort_order="desc"
        )

    async def get_session_any(self, import_id: str) -> Optional[dict]:
        """Fetch a session by id regardless of tenant (operator surface only)."""
        return await self.sessions.find_by_id(import_id)

    async def list_all_commits(self, *, limit: int = 100) -> list[dict]:
        return await self.commits.find_many(
            filters=None, limit=limit, sort_by="created_at", sort_order="desc"
        )

    # ── schemas ────────────────────────────────────────────────────────────

    async def save_schema(
        self, tenant_id: str, import_id: str, file_id: str, profile: dict
    ) -> dict:
        schema_id = f"imps_{uuid.uuid4().hex}"
        return await self.schemas.insert(
            schema_id,
            {
                "tenant_id": tenant_id,
                "import_id": import_id,
                "file_id": file_id,
                "profile": profile,
            },
        )

    async def list_schemas(self, tenant_id: str, import_id: str) -> list[dict]:
        rows = await self.schemas.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id}, limit=ALL_ROWS
        )
        return rows

    async def get_schema_for_file(
        self, tenant_id: str, import_id: str, file_id: str
    ) -> Optional[dict]:
        rows = await self.schemas.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id, "file_id": file_id},
            limit=1,
        )
        return rows[0] if rows else None

    # ── mappings (versioned) ────────────────────────────────────────────────

    async def save_mapping(
        self, tenant_id: str, import_id: str, fields: list[dict]
    ) -> dict:
        existing = await self.mappings.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id}, limit=ALL_ROWS
        )
        version = len(existing) + 1
        mapping_id = f"impm_{uuid.uuid4().hex}"
        return await self.mappings.insert(
            mapping_id,
            {
                "tenant_id": tenant_id,
                "import_id": import_id,
                "version": version,
                "fields": fields,
            },
        )

    async def get_latest_mapping(
        self, tenant_id: str, import_id: str
    ) -> Optional[dict]:
        rows = await self.mappings.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id}, limit=ALL_ROWS
        )
        if not rows:
            return None
        return max(rows, key=lambda r: r.get("version", 0))

    async def get_mapping(self, tenant_id: str, mapping_id: str) -> dict:
        row = await self.mappings.find_by_id(mapping_id)
        if row is None or row.get("tenant_id") != tenant_id:
            raise NotFoundError("import mapping")
        return row

    # ── templates ────────────────────────────────────────────────────────────

    async def create_template(
        self,
        tenant_id: str,
        *,
        name: str,
        header_signature: str,
        fields: list[dict],
    ) -> dict:
        template_id = f"impt_{uuid.uuid4().hex}"
        return await self.templates.insert(
            template_id,
            {
                "tenant_id": tenant_id,
                "name": name,
                "header_signature": header_signature,
                "fields": fields,
            },
        )

    async def get_template(self, tenant_id: str, template_id: str) -> dict:
        row = await self.templates.find_by_id(template_id)
        if row is None or row.get("tenant_id") != tenant_id:
            raise NotFoundError("import template")
        return row

    async def list_templates(self, tenant_id: str, *, limit: int = 100) -> list[dict]:
        return await self.templates.find_many(
            filters={"tenant_id": tenant_id}, limit=limit
        )

    async def find_template_by_signature(
        self, tenant_id: str, header_signature: str
    ) -> Optional[dict]:
        rows = await self.templates.find_many(
            filters={"tenant_id": tenant_id, "header_signature": header_signature},
            limit=1,
        )
        return rows[0] if rows else None

    async def delete_template(self, tenant_id: str, template_id: str) -> bool:
        await self.get_template(tenant_id, template_id)  # tenant guard
        return await self.templates.delete(template_id)

    # ── validations ──────────────────────────────────────────────────────────

    async def save_validation(
        self, tenant_id: str, import_id: str, result: dict
    ) -> dict:
        validation_id = f"impv_{uuid.uuid4().hex}"
        # Persist the summary sans the (capped) errors list; errors go to their
        # own table so a large error set never bloats the validation row.
        summary = {k: v for k, v in result.items() if k != "errors"}
        stored = await self.validations.insert(
            validation_id,
            {"tenant_id": tenant_id, "import_id": import_id, **summary},
        )
        errors = (result.get("errors") or [])[:MAX_ROW_ERRORS]
        if errors:
            await self.row_errors.insert(
                f"impe_{uuid.uuid4().hex}",
                {
                    "tenant_id": tenant_id,
                    "import_id": import_id,
                    "validation_id": validation_id,
                    "errors": errors,
                },
            )
        return stored

    async def get_latest_validation(
        self, tenant_id: str, import_id: str
    ) -> Optional[dict]:
        rows = await self.validations.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id},
            limit=ALL_ROWS,
            sort_by="created_at",
            sort_order="desc",
        )
        return rows[0] if rows else None

    async def get_row_errors(
        self, tenant_id: str, validation_id: str
    ) -> list[dict]:
        rows = await self.row_errors.find_many(
            filters={"tenant_id": tenant_id, "validation_id": validation_id}, limit=10
        )
        if not rows:
            return []
        return rows[0].get("errors", [])

    # ── commits ──────────────────────────────────────────────────────────────

    async def create_commit(self, tenant_id: str, import_id: str, record: dict) -> dict:
        commit_id = record.get("commit_id") or f"impc_{uuid.uuid4().hex}"
        return await self.commits.insert(
            commit_id,
            {"tenant_id": tenant_id, "import_id": import_id, "commit_id": commit_id, **record},
        )

    async def get_commit(self, tenant_id: str, commit_id: str) -> dict:
        row = await self.commits.find_by_id(commit_id)
        if row is None or row.get("tenant_id") != tenant_id:
            raise NotFoundError("import commit")
        return row

    async def update_commit(self, tenant_id: str, commit_id: str, **patch: Any) -> dict:
        await self.get_commit(tenant_id, commit_id)  # tenant guard
        return await self.commits.update(commit_id, patch)

    async def list_commits(self, tenant_id: str, import_id: str) -> list[dict]:
        rows = await self.commits.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id},
            limit=ALL_ROWS,
            sort_by="created_at",
            sort_order="desc",
        )
        return rows

    async def latest_commit(self, tenant_id: str, import_id: str) -> Optional[dict]:
        rows = await self.list_commits(tenant_id, import_id)
        return rows[0] if rows else None

    # ── rollbacks ────────────────────────────────────────────────────────────

    async def create_rollback(
        self, tenant_id: str, import_id: str, commit_id: str, manifest: dict
    ) -> dict:
        rollback_id = f"impr_{uuid.uuid4().hex}"
        return await self.rollbacks.insert(
            rollback_id,
            {
                "tenant_id": tenant_id,
                "import_id": import_id,
                "commit_id": commit_id,
                **manifest,
            },
        )

    async def list_rollbacks(self, tenant_id: str, import_id: str) -> list[dict]:
        return await self.rollbacks.find_many(
            filters={"tenant_id": tenant_id, "import_id": import_id}, limit=ALL_ROWS
        )


_repo: Optional[ImportsRepository] = None


def get_imports_repository() -> ImportsRepository:
    global _repo
    if _repo is None:
        _repo = ImportsRepository()
    return _repo
