"""Create the agent lineage run read model (action trail).

Revision ID: 20261125_agent_lineage_runs
Revises: 20261124_agent_lineage_fold_checkpoints
Create Date: 2026-11-25

One row per observed run (C4): the agent that executed it, its tool and action
counts with a bounded newest-first action sample, the agents it spawned, and
its parent run with the link's evidence strength (verified / inferred /
unresolved). Derived and rebuildable from execution facts; erased by the
agent_lineage_projection DSR component.
"""

from __future__ import annotations

from alembic import op

revision = "20261125_agent_lineage_runs"
down_revision = "20261124_agent_lineage_fold_checkpoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_lineage_runs (
            tenant_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            agent_entity_id TEXT NOT NULL,
            parent_run_id TEXT,
            parent_agent_id TEXT,
            last_seen TEXT COLLATE "C" NOT NULL DEFAULT '',
            data JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, run_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_alr_agent ON agent_lineage_runs "
        "(tenant_id, agent_entity_id, last_seen DESC, run_id DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_alr_parent ON agent_lineage_runs "
        "(tenant_id, parent_run_id, last_seen DESC, run_id DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_alr_parent_agent ON agent_lineage_runs (tenant_id, parent_agent_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS agent_lineage_runs")
