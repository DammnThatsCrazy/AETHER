"""Create the agent lineage fold checkpoint index.

Revision ID: 20261124_agent_lineage_fold_checkpoints
Revises: 20261123_commerce_catalog_qualified_ids
Create Date: 2026-11-24

One row per tenant pointing at the latest checkpointed lineage fold (C4): the
storage descriptor of the zstd fold object, the erasure generation, alias key
and projection version it is valid for, and a per-root branch index. Derived
and rebuildable; erased by the agent_lineage_projection DSR component.
"""

from __future__ import annotations

from alembic import op

revision = "20261124_agent_lineage_fold_checkpoints"
down_revision = "20261123_commerce_catalog_qualified_ids"
branch_labels = None
depends_on = None

_TABLE = "agent_lineage_fold_checkpoints"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_lineage_fold_checkpoints (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (jsonb_typeof(data) = 'object'),
            CHECK (length(btrim(tenant_id)) > 0),
            CHECK (data->>'tenant_id' = tenant_id)
        )
        """
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {_TABLE}")
