"""Fence concurrent account-scoped v1 provider raw inserts at the Bronze boundary.

Revision ID: 20270103_provider_raw_account_key
Revises: 20270102_web3_policies_financial_connections
Create Date: 2027-01-03

A v1 raw provider record is now keyed by its connection, account and native
provider id. Rows stored before that keep their native key and are not
rewritten, so the index covers only rows that carry the account scope: none
exist before this release, and no stored row can violate it. Like
``ux_bronze_provider_raw_v2_revision``, it makes the loser of a concurrent
insert fail before a second raw row exists; the writer then reads the winner.

``ix_bronze_provider_raw_record_id`` serves the replay paths, which find the raw
record behind a canonical event by the record id the event carries.
"""

from __future__ import annotations

from alembic import op

revision = "20270103_provider_raw_account_key"
down_revision = "20270102_web3_policies_financial_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_bronze_provider_raw_account_key
        ON bronze_provider_records (tenant_id, (data->>'idempotency_key'))
        WHERE data->'payload'->>'bronze_key_scope' = 'account'
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_bronze_provider_raw_record_id
        ON bronze_provider_records (tenant_id, (data->'payload'->>'record_id'))
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_bronze_provider_raw_record_id")
    op.execute("DROP INDEX IF EXISTS ux_bronze_provider_raw_account_key")
