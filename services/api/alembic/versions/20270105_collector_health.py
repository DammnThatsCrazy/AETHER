"""What collectors that run at a tenant say about themselves.

Revision ID: 20270105_collector_health
Revises: 20270104_source_operations
Create Date: 2027-01-05

One row per tenant, feed and stream with the newest statement: state, times and
counts. No rows, record ids, error text or people.
"""
from __future__ import annotations

from alembic import op

revision = "20270105_collector_health"
down_revision = "20270104_source_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS collector_health (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_collector_health_tenant ON collector_health (tenant_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS collector_health")
