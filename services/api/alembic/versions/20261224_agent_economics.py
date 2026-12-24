"""agent_economics

Revision ID: 20261224_agent_economics
Revises: 20261224_agent_session_erasures
Create Date: 2026-12-24

Agent economics (work evidence): every revision of every economic record, and
the results a tenant chose to keep. ``BaseRepository`` shape.
"""
from __future__ import annotations

from alembic import op

revision = "20261224_agent_economics"
down_revision = "20261224_agent_session_erasures"
branch_labels = None
depends_on = None

_TABLES = ("work_evidence_economic_records", "work_evidence_economic_snapshots")


def upgrade() -> None:
    for table in _TABLES:
        op.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                id TEXT PRIMARY KEY,
                data JSONB NOT NULL DEFAULT '{{}}',
                tenant_id TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
        op.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant ON {table} (tenant_id)")
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{_TABLES[0]}_key ON {_TABLES[0]} (tenant_id, (data->>'key'))")


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
