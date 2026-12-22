"""Allow ``spend_records.exchange_rate`` to be NULL (unconverted spend).

Revision ID: 20261201_spend_exchange_rate_nullable
Revises: 20261130_agent_lineage_corrections
Create Date: 2026-12-01

The same defect ``20260925`` fixed for conversions: ``NOT NULL DEFAULT 1.0``
forced an unpriced foreign spend row to carry USD parity, so EUR or JPY spend
could be summed as the same USD amount. The write path now records an unknown
rate as NULL (``provenance.fx_conversion.priced = false``) and readers exclude
it from normalized totals. The downgrade fails while unconverted rows exist,
rather than fabricating a 1.0 rate for them.
"""
from __future__ import annotations

from alembic import op

revision = "20261201_spend_exchange_rate_nullable"
down_revision = "20261130_agent_lineage_corrections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE spend_records ALTER COLUMN exchange_rate DROP DEFAULT, "
        "ALTER COLUMN exchange_rate DROP NOT NULL"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE spend_records ALTER COLUMN exchange_rate SET DEFAULT 1.0, "
        "ALTER COLUMN exchange_rate SET NOT NULL"
    )
