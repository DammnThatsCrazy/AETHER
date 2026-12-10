"""account_subscription_contracts: billing-provider subscription contracts

Revision ID: 20261210_account_subscription_contracts
Revises: 20261208_silver_journey_step_facts
Create Date: 2026-12-10

Signed Stripe ``customer.subscription.*`` webhooks become one contract record
per subscription (``value/commerce/subscription_contracts.py``), read by
Account360 ``contracts`` when the tenant tagged the subscription with the exact
account id. The repository is ``BaseRepository``-shaped, so the DDL mirrors
``BaseRepository._ensure_table``; an account-id expression index serves the
exact account read. Additive; ``IF NOT EXISTS`` keeps it idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261210_account_subscription_contracts"
down_revision = "20261208_silver_journey_step_facts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS account_subscription_contracts (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_account_subscription_contracts_tenant "
        "ON account_subscription_contracts (tenant_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_account_subscription_contracts_account "
        "ON account_subscription_contracts (tenant_id, (data->>'account_id'))"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS account_subscription_contracts")
