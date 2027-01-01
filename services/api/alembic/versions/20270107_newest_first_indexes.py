"""Index the newest-first pages of the agent evidence tables.

Revision ID: 20270107_newest_first_indexes
Revises: 20270106_kyber_agent_grants
Create Date: 2027-01-07

``find_page_desc`` orders a tenant's rows by stored creation time and ID. Without
an index every page read and sorted all of them, so reading a long history cost
more with each page. ``agent_origin_records`` was created at first use; a new
database gets it here so the index has a table.
"""
from __future__ import annotations

from alembic import op

revision = "20270107_newest_first_indexes"
down_revision = "20270106_kyber_agent_grants"
branch_labels = None
depends_on = None

_TABLES = ("agent_origin_records", "agent_session_records", "agent_correlation_observations")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS agent_origin_records (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
    """)
    for table in _TABLES:
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_newest ON {table} "
                   "(tenant_id, (COALESCE(data->>'created_at', '')) DESC, id DESC)")


def downgrade() -> None:
    for table in _TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_newest")
