"""attribution_markov_models: the tenant's trained Markov attribution model

Revision ID: 20261210_attribution_markov_models
Revises: 20261210_account_subscription_contracts
Create Date: 2026-12-10

``POST /v1/attribution/markov/train`` trains the Markov removal-effect model
from the tenant's current journey versions and persists one record per tenant
(``journeys/measurement/engine/markov_training.py``). Attribution runs that
request ``markov`` read it for their model version and training coverage. The
repository is ``BaseRepository``-shaped, so the DDL mirrors
``BaseRepository._ensure_table``. Additive; ``IF NOT EXISTS`` keeps it
idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261210_attribution_markov_models"
down_revision = "20261210_account_subscription_contracts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS attribution_markov_models (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_attribution_markov_models_tenant "
        "ON attribution_markov_models (tenant_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS attribution_markov_models")
