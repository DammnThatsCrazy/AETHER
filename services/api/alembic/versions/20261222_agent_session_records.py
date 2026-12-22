"""agent_session_records

Revision ID: 20261222_agent_session_records
Revises: 20261214_agent_suspicious_activity_findings
Create Date: 2026-12-22

Imported agent sessions: one row per session, holding its content-free record,
a summary and when each part arrived. Owned by the person who imported it, so
the ``agent_session_records`` DSR plane erases it with them. Deleted 90 days
after the session's last event by the daily retention worker.
``BaseRepository`` shape (hard delete).
"""
from __future__ import annotations

from alembic import op

revision = "20261222_agent_session_records"
down_revision = "20261214_agent_suspicious_activity_findings"
branch_labels = None
depends_on = None

_TABLE = "agent_session_records"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {_TABLE} (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{{}}',
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{_TABLE}_tenant ON {_TABLE} (tenant_id)")


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {_TABLE}")
