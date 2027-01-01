"""The owner's standing permissions for the platform agent.

Revision ID: 20270106_kyber_agent_grants
Revises: 20270105_collector_health
Create Date: 2027-01-06

One row per permission: the key, the type of change, who gave it, the record
they saw, and when and why it ended. ``BaseRepository`` shape.
"""
from __future__ import annotations

from alembic import op

revision = "20270106_kyber_agent_grants"
down_revision = "20270105_collector_health"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS kyber_agent_grants (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_kyber_agent_actions_grant "
               "ON kyber_agent_actions ((data->>'grant_id'), (data->>'status'))")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_kyber_agent_actions_grant")
    op.execute("DROP TABLE IF EXISTS kyber_agent_grants")
