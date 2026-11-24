"""Declare the C2 / C4 runtime tables in a migration.

Revision ID: 20261202_runtime_history_lineage_tables
Revises: 20261201_spend_exchange_rate_nullable
Create Date: 2026-12-02

Three ``BaseRepository`` tables were created only at runtime, outside
``repositories/repos.py``, so the storage-policy inventory could not see them:

* ``graph_history_checkpoints`` (C2): replay checkpoints, zstd-compressed state
  with its digest; purged with a subject's graph history on erasure.
* ``graph_gateway_promotions`` (C2): one row per tenant promoted to gateway
  ``enforce`` by a passing parity run.
* ``agent_lineage_calibration_labels`` (C4): seeded and automated calibration
  labels (never human verdicts); erased by the agent lineage DSR component.

Each table keeps exactly the shape ``BaseRepository._ensure_table`` creates, so
runtime bootstrap finds it present and changes nothing.
"""

from __future__ import annotations

from alembic import op

revision = "20261202_runtime_history_lineage_tables"
down_revision = "20261201_spend_exchange_rate_nullable"
branch_labels = None
depends_on = None

TABLES = (
    "graph_history_checkpoints",
    "graph_gateway_promotions",
    "agent_lineage_calibration_labels",
)


def upgrade() -> None:
    for table in TABLES:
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
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
