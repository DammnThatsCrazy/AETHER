"""One fact per event in the five Silver tables that had no replay key.

Revision ID: 20261225_silver_replay_keys
Revises: 20261225_agent_economics
Create Date: 2026-12-25

The Silver writer inserts with ``ON CONFLICT DO NOTHING``. These tables have no unique key that a second copy
of an event can hit (``fact_id`` is made anew for each insert), so every redelivery, worker restart or replay
stored the same fact again. Their projectors write one row per event, keyed by the event's ID.

Copies already stored are removed first: of the rows with the same tenant and key, the one received first
stays. The indexes are built ``CONCURRENTLY`` so a live table keeps taking writes. If a copy arrives between
the two steps the build fails: run the migration again. It drops the unfinished index and starts over.
"""
from __future__ import annotations

from alembic import op

revision = "20261225_silver_replay_keys"
down_revision = "20261225_agent_economics"
branch_labels = None
depends_on = None

_TABLES = (
    "silver_account_activity_facts",
    "silver_agent_execution_facts",
    "silver_friction_facts",
    "silver_identity_evidence_facts",
    "silver_server_operation_facts",
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for table in _TABLES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {table}_idem")
            op.execute(
                f"""
                DELETE FROM {table} WHERE ctid IN (
                    SELECT ctid FROM (
                        SELECT ctid, row_number() OVER (
                            PARTITION BY tenant_id, idempotency_key ORDER BY received_at, ctid) AS copy
                        FROM {table} WHERE idempotency_key IS NOT NULL
                    ) AS copies WHERE copy > 1)
                """
            )
            op.execute(
                f"CREATE UNIQUE INDEX CONCURRENTLY {table}_idem ON {table} (tenant_id, idempotency_key) "
                "WHERE idempotency_key IS NOT NULL"
            )


def downgrade() -> None:
    """The removed copies are not put back: they held nothing the kept row does not."""
    with op.get_context().autocommit_block():
        for table in reversed(_TABLES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {table}_idem")
