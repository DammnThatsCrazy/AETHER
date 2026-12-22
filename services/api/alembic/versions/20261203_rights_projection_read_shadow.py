"""Projection-read rights shadow aggregate (WO-01).

Revision ID: 20261203_rights_projection_read_shadow
Revises: 20261202_runtime_history_lineage_tables
Create Date: 2026-12-03

``rights_projection_read_shadow`` counts the Effective Rights Resolver's shadow
evaluations of governed 360 frame reads: one row per tenant, surface and
source, with evaluations, would-restrict count, the last decision ref and the
reason codes seen. It holds no subject references. The shape is exactly the
one ``BaseRepository._ensure_table`` creates.
"""

from __future__ import annotations

from alembic import op

revision = "20261203_rights_projection_read_shadow"
down_revision = "20261202_runtime_history_lineage_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS rights_projection_read_shadow (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}',
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rights_projection_read_shadow_tenant "
        "ON rights_projection_read_shadow (tenant_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rights_projection_read_shadow")
