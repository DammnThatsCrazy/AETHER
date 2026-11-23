"""commerce catalog: provider IDs qualified by provider and account

Revision ID: 20261123_commerce_catalog_qualified_ids
Revises: 20261122_silver_revenue_commerce_order_ref
Create Date: 2026-11-23

Provider catalog products and offers were keyed by the provider's native ID,
so the same native ID from two providers (or two shops on one provider)
collided in ``commerce_catalog_products`` / ``commerce_catalog_offers``. They
are now keyed ``{provider}:{account}:{native_id}`` with the native ID and
account kept in ``data``.

The catalog is a projection of Bronze provider records, so legacy
native-keyed provider rows are removed rather than rewritten (their key
cannot be qualified without the account, which old rows did not store); the
next product sync or webhook rebuilds them under qualified IDs. SDK gap-fill
rows (``source_provider = 'sdk'``) keep their native IDs and are untouched.
The expression index serves the SDK gap-fill check that looks up provider
products by native ID.
"""
from __future__ import annotations

from alembic import op

revision = "20261123_commerce_catalog_qualified_ids"
down_revision = "20261122_silver_revenue_commerce_order_ref"
branch_labels = None
depends_on = None

COMMERCE_CATALOG_QUALIFIED_IDS_DDL = [
    "DELETE FROM commerce_catalog_offers "
    "WHERE source_provider <> 'sdk' AND left(offer_id, length(source_provider) + 1) <> source_provider || ':'",
    "DELETE FROM commerce_catalog_products "
    "WHERE source_provider <> 'sdk' AND left(product_id, length(source_provider) + 1) <> source_provider || ':'",
    "CREATE INDEX IF NOT EXISTS commerce_catalog_products_native_id "
    "ON commerce_catalog_products (tenant_id, (data->>'native_id')) "
    "WHERE source_provider <> 'sdk'",
]


def upgrade() -> None:
    for ddl in COMMERCE_CATALOG_QUALIFIED_IDS_DDL:
        op.execute(ddl)


def downgrade() -> None:
    # Deleted legacy rows are rebuilt by the next sync; nothing to restore.
    op.execute("DROP INDEX IF EXISTS commerce_catalog_products_native_id")
