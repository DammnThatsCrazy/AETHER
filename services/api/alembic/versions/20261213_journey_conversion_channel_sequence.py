"""journey_versions.conversion_channel_sequence

Revision ID: 20261213_journey_conversion_channel_sequence
Revises: 20261212_silver_identity_evidence_surface
Create Date: 2026-12-13

``channel_sequence`` summarizes every activity on the journey, including
activity after the conversion. Markov attribution trains converting paths, so
it needs the sequence that ends at the first conversion: this column holds it
for converted versions (``NULL`` when the journey has not converted, or when
activity and conversion times cannot be ordered). Additive nullable column;
``IF NOT EXISTS`` keeps it idempotent. Versions compiled before this revision
carry no bounded sequence and are left out of converting training paths.
"""
from __future__ import annotations

from alembic import op

revision = "20261213_journey_conversion_channel_sequence"
down_revision = "20261212_silver_identity_evidence_surface"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE journey_versions "
        "ADD COLUMN IF NOT EXISTS conversion_channel_sequence JSONB"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE journey_versions DROP COLUMN IF EXISTS conversion_channel_sequence")
