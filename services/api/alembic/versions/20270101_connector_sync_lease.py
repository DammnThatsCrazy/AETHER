"""Let one worker at a time sync an ad account.

Revision ID: 20270101_connector_sync_lease
Revises: 20261228_evidence_lookup_indexes
Create Date: 2027-01-01

``sync_lease_until`` names the worker run that holds a connector, apart from ``next_sync_at``, so a sync
requested during a run waits for that run instead of starting beside it.
"""
from __future__ import annotations

from alembic import op

revision = "20270101_connector_sync_lease"
down_revision = "20261228_evidence_lookup_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE measurement_connectors ADD COLUMN IF NOT EXISTS sync_lease_until TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE measurement_connectors DROP COLUMN IF EXISTS sync_lease_until")
