"""kyber_platform_agent

Revision ID: 20261223_kyber_platform_agent
Revises: 20261222_agent_session_records
Create Date: 2026-12-23

The platform agent's keys (digest only) and the changes it asked the owner to
approve. ``BaseRepository`` shape.
"""
from __future__ import annotations

from alembic import op

revision = "20261223_kyber_platform_agent"
down_revision = "20261222_agent_session_records"
branch_labels = None
depends_on = None

_TABLES = ("kyber_agent_keys", "kyber_agent_actions")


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
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_kyber_agent_keys_token "
        "ON kyber_agent_keys ((data->>'token_hash'))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_kyber_agent_actions_status "
        "ON kyber_agent_actions ((data->>'status'))"
    )


def downgrade() -> None:
    for table in _TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
