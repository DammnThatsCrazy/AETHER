"""Indexes for reading many agent tasks and their linked records at once.

Revision ID: 20261226_agent_correlation_indexes
Revises: 20261225_silver_event_ids_text
Create Date: 2026-12-26

A person's timeline asks for the tasks that cite the person's grants, and then for every record and link
behind them, in one read per step. Until now these four tables were created by the first request that used
them (``BaseRepository`` shape) and were indexed by tenant only. They keep that shape and their rows.

Built with ``CONCURRENTLY`` outside the migration transaction so a large live table stays writable. A build
that was cut off leaves an unusable index: drop it, then run the migration again.
"""
from __future__ import annotations

from alembic import op

revision = "20261226_agent_correlation_indexes"
down_revision = "20261225_silver_event_ids_text"
branch_labels = None
depends_on = None

_TABLES = ("agent_correlation_tasks", "agent_correlation_observations", "agent_correlation_keys", "agent_correlation_verdicts")
_INDEXES = (
    ("agent_correlation_tasks", "agent", "agent_ref"),
    ("agent_correlation_tasks", "grant", "delegation_id"),
    ("agent_correlation_keys", "value", "key_value"),
    ("agent_correlation_verdicts", "left", "left_observation_id"),
    ("agent_correlation_verdicts", "right", "right_observation_id"),
)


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
    with op.get_context().autocommit_block():
        for table, name, key in _INDEXES:
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_{table}_{name} "
                       f"ON {table} (tenant_id, (data->>'{key}'), created_at DESC, id DESC)")


def downgrade() -> None:
    """The tables stay: they held rows before this migration."""
    with op.get_context().autocommit_block():
        for table, name, _ in reversed(_INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS ix_{table}_{name}")
