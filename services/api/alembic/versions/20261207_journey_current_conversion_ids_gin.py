"""journey_versions: GIN index on current conversion_ids

Revision ID: 20261207_journey_current_conversion_ids_gin
Revises: 20261206_silver_revenue_session_id
Create Date: 2026-12-07

A canonical person's paid conversion is recorded on the journey compiled under
the SDK user it was built from. The attribution engine finds that journey by
exact containment (``conversion_ids @> [id]`` on current versions) when the
conversion's own person has no journey of its own. This partial index keeps
that read bounded. Additive; ``IF NOT EXISTS`` keeps it idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261207_journey_current_conversion_ids_gin"
down_revision = "20261206_silver_revenue_session_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_journey_versions_current_conversion_ids "
        "ON journey_versions USING GIN (conversion_ids) WHERE is_current"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_journey_versions_current_conversion_ids")
