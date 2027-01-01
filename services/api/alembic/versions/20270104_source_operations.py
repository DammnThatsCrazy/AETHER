"""History of a workspace's sources, and a start and end for equivalence keys.

Revision ID: 20270104_source_operations
Revises: 20270103_provider_raw_account_key
Create Date: 2027-01-04

``source_inventory_snapshots`` holds one dated copy of the source inventory per
scope and day, without labels, credentials or people. Equivalence keys get the
same ``valid_from`` / ``valid_to`` as source-authority rules, so an answer for a
past moment uses the key of that moment; a stored key without them stays in
force as before. The ledger index serves the count of graph changes that rest on
given source events.

Built with ``CONCURRENTLY`` outside the migration transaction so a large live
table stays writable. A build that was cut off leaves an unusable index: drop it,
then run the migration again.
"""
from __future__ import annotations

from alembic import op

revision = "20270104_source_operations"
down_revision = "20270103_provider_raw_account_key"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS source_inventory_snapshots (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_source_inventory_snapshots_tenant "
               "ON source_inventory_snapshots (tenant_id)")
    op.execute("ALTER TABLE observation_equivalence_keys ADD COLUMN IF NOT EXISTS valid_from TIMESTAMPTZ, "
               "ADD COLUMN IF NOT EXISTS valid_to TIMESTAMPTZ")
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_graph_mutation_ledger_tenant_source_event "
                   "ON graph_mutation_ledger (tenant_id, source_event_id) WHERE source_event_id IS NOT NULL")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_graph_mutation_ledger_tenant_source_event")
    op.execute("ALTER TABLE observation_equivalence_keys DROP COLUMN IF EXISTS valid_to, "
               "DROP COLUMN IF EXISTS valid_from")
    op.execute("DROP TABLE IF EXISTS source_inventory_snapshots")
