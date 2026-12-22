"""spend_coverage_attestations: the spend ledger's coverage watermark

Revision ID: 20261210_spend_coverage_attestations
Revises: 20261210_attribution_markov_models
Create Date: 2026-12-10

``POST /v1/spend/imports`` may attest that the spend ledger holds a campaign's
complete spend across every platform for ``[covered_from, covered_through)``
(``journeys/measurement/repositories/spend_coverage_repo.py``). Campaign360
reads the attestations to decide whether campaign spend, and therefore ROAS,
is complete. The repository is ``BaseRepository``-shaped, so the DDL mirrors
``BaseRepository._ensure_table``. Additive; ``IF NOT EXISTS`` keeps it
idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261210_spend_coverage_attestations"
down_revision = "20261210_attribution_markov_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS spend_coverage_attestations (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_spend_coverage_attestations_tenant "
        "ON spend_coverage_attestations (tenant_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS spend_coverage_attestations")
