"""The stored campaign policy of a workspace, and the financial accounts it connected.

Revision ID: 20261231_web3_policies_financial_connections
Revises: 20261228_evidence_lookup_indexes
Create Date: 2026-12-31

Neither table holds a credential. The key of a connected account stays in the credential store.
"""
from __future__ import annotations

from alembic import op

revision = "20261231_web3_policies_financial_connections"
down_revision = "20261228_evidence_lookup_indexes"
branch_labels = None
depends_on = None

_TABLES = ("web3_campaign_policies", "financial_connections")


def upgrade() -> None:
    for table in _TABLES:
        op.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
            id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, data JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )""")
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_tenant ON {table} (tenant_id)")


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
