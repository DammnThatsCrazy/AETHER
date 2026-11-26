"""Kyber lineage fleet status and investigations (WO-10).

Revision ID: 20261205_agent_lineage_fleet_investigations
Revises: 20261204_graph_history_parity_status
Create Date: 2026-12-05

``agent_lineage_fleet_status``: one row per tenant, the latest lineage reconcile
(mode, as-of, facts, restatements, failures). ``agent_lineage_investigations``:
operator cases on a tenant principal, a frozen investigation snapshot and
reviewer conclusions per hypothesis; erased with the principal. Both in the
exact shape ``BaseRepository._ensure_table`` creates.
"""

from __future__ import annotations

from alembic import op

revision = "20261205_agent_lineage_fleet_investigations"
down_revision = "20261204_graph_history_parity_status"
branch_labels = None
depends_on = None

_TABLES = ("agent_lineage_fleet_status", "agent_lineage_investigations")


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


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
