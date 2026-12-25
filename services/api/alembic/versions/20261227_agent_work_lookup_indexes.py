"""Indexes for finding agent runs from a run, task, action, object, grant, person or model.

Revision ID: 20261227_agent_work_lookup_indexes
Revises: 20261226_agent_correlation_indexes
Create Date: 2026-12-27

Payments and agents already had one. Each is partial, because most facts leave most of these columns empty.

Built with ``CONCURRENTLY`` outside the migration transaction so a large live table stays writable. A build
that was cut off leaves an unusable index: drop it, then run the migration again.
"""
from __future__ import annotations

from alembic import op

revision = "20261227_agent_work_lookup_indexes"
down_revision = "20261226_agent_correlation_indexes"
branch_labels = None
depends_on = None

_TABLE = "silver_agent_execution_facts"
_COLUMNS = ("run_id", "task_ref", "action_ref", "source_event_id", "object_id", "principal_id", "delegation_id", "model_id",
            "parent_run_id")


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for column in _COLUMNS:
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_agent_facts_by_{column} "
                       f"ON {_TABLE} (tenant_id, {column}, occurred_at DESC, fact_id DESC) WHERE {column} IS NOT NULL")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for column in reversed(_COLUMNS):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS ix_agent_facts_by_{column}")
