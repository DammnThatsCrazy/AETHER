"""commerce catalog: provider IDs qualified by provider and account

Revision ID: 20261123_commerce_catalog_qualified_ids
Revises: 20261122_silver_revenue_commerce_order_ref
Create Date: 2026-11-23

Provider catalog products and offers were keyed by the provider's native ID,
so the same native ID from two providers (or two shops on one provider)
collided in ``commerce_catalog_products`` / ``commerce_catalog_offers``. They
are now keyed ``{provider}:{account}:{native_id}`` with the native ID and
account kept in ``data``.

This migration only adds the expression index the SDK gap-fill check and the
Commerce 360 observation alias use to find provider products by native ID.
It deletes nothing: an ordinary sync does not rebuild unchanged products
(Bronze deduplicates the re-normalized event), so legacy native-keyed rows
stay readable until ``python -m value.commerce.catalog_backfill`` replays the
stored product events under qualified IDs and then removes them per tenant.
"""
from __future__ import annotations

from alembic import op

revision = "20261123_commerce_catalog_qualified_ids"
down_revision = "20261122_silver_revenue_commerce_order_ref"
branch_labels = None
depends_on = None

COMMERCE_CATALOG_QUALIFIED_IDS_DDL = [
    "CREATE INDEX IF NOT EXISTS commerce_catalog_products_native_id "
    "ON commerce_catalog_products (tenant_id, (data->>'native_id')) "
    "WHERE source_provider <> 'sdk'",
]


def upgrade() -> None:
    for ddl in COMMERCE_CATALOG_QUALIFIED_IDS_DDL:
        op.execute(ddl)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS commerce_catalog_products_native_id")
