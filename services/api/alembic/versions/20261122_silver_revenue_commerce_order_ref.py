"""silver_revenue_facts: commerce_order_ref for Commerce/Value 360 joins

Revision ID: 20261122_silver_revenue_commerce_order_ref
Revises: 20261122_outbox_silver_projected
Create Date: 2026-11-22

canonical_activity.commerce_order_ref already exists
(20261010_economic_operation_journey_refs), and the Silver revenue adapter
copies it from the Silver row, but silver_revenue_facts had no such column, so
the reference never reached canonical activity. The revenue projector now sets
it from the SDK ``commerceOrderRef`` property and the provider commerce order
projector from the provider's explicit order reference. Additive and
online-safe; the partial index serves exact-reference lookups only.
"""
from __future__ import annotations

from alembic import op

revision = "20261122_silver_revenue_commerce_order_ref"
down_revision = "20261122_outbox_silver_projected"
branch_labels = None
depends_on = None

SILVER_REVENUE_COMMERCE_ORDER_REF_DDL = [
    "ALTER TABLE silver_revenue_facts ADD COLUMN IF NOT EXISTS commerce_order_ref TEXT",
    "CREATE INDEX IF NOT EXISTS silver_revenue_facts_order_ref "
    "ON silver_revenue_facts (tenant_id, commerce_order_ref) "
    "WHERE commerce_order_ref IS NOT NULL",
]


def upgrade() -> None:
    for ddl in SILVER_REVENUE_COMMERCE_ORDER_REF_DDL:
        op.execute(ddl)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS silver_revenue_facts_order_ref")
    op.execute("ALTER TABLE silver_revenue_facts DROP COLUMN IF EXISTS commerce_order_ref")
