"""Index the per-tenant integrity-chain tail of Bronze and the outbox.

Revision ID: 20261128_ingestion_chain_tail_indexes
Revises: 20261127_agent_exec_dropped_columns
Create Date: 2026-11-28

Every ingest batch reads each tenant's last chained ``integrity_hash`` from
``bronze_sdk_events`` and ``event_outbox``. No index matched that order, and the
query used ``DISTINCT ON``, which reads every row of the tenant, so each batch
cost grew with the tenant's history (measured: 580 events/s at 20k Bronze rows,
120 events/s at 40k). The query now probes ``LIMIT 1`` per tenant; these partial
indexes serve that probe directly.

Built with ``CONCURRENTLY`` outside the migration transaction so a large live
table is not locked against writes.
"""
from __future__ import annotations

from alembic import op

revision = "20261128_ingestion_chain_tail_indexes"
down_revision = "20261127_agent_exec_dropped_columns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_bronze_sdk_events_chain_tail "
            "ON bronze_sdk_events (tenant_id, created_at DESC, event_id DESC, schema_version DESC) "
            "WHERE integrity_hash IS NOT NULL"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_event_outbox_chain_tail "
            "ON event_outbox (tenant_id, created_at DESC, event_id DESC, topic DESC) "
            "WHERE integrity_hash IS NOT NULL"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_event_outbox_chain_tail")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_bronze_sdk_events_chain_tail")
