"""agent_session_erasures

Revision ID: 20261224_agent_session_erasures
Revises: 20261223_kyber_platform_agent
Create Date: 2026-12-24

One hashed session ID per agent session erased on request, and nothing else, so
the same file cannot be imported again. ``BaseRepository`` shape.
"""
from __future__ import annotations

from alembic import op

revision = "20261224_agent_session_erasures"
down_revision = "20261223_kyber_platform_agent"
branch_labels = None
depends_on = None

_TABLE = "agent_session_erasures"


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
