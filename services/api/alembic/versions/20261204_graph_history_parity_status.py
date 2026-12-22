"""Latest graph history parity run per tenant (C2 / WO-10).

Revision ID: 20261204_graph_history_parity_status
Revises: 20261203_rights_projection_read_shadow
Create Date: 2026-12-04

``graph_history_parity_status`` keeps one row per tenant: the latest
``graph.history_parity`` run (ledger rows, digests, parity / digest verified,
truncated, consecutive failures), passing or failing, so operators see a tenant
that failed before it was ever promoted to enforce. No graph payloads. The shape
is exactly the one ``BaseRepository._ensure_table`` creates.
"""

from __future__ import annotations

from alembic import op

revision = "20261204_graph_history_parity_status"
down_revision = "20261203_rights_projection_read_shadow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS graph_history_parity_status (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}',
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_graph_history_parity_status_tenant "
        "ON graph_history_parity_status (tenant_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS graph_history_parity_status")
