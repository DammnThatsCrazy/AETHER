"""source_ingestion_outcomes + source_reliability_evaluations

Revision ID: 20261210_source_reliability
Revises: 20261210_spend_coverage_attestations
Create Date: 2026-12-10

The provider bridge records what ingestion did with every record a
rights-admitted source delivered (accepted, duplicate, rejected) in
``source_ingestion_outcomes``, and the latest per-source reliability
evaluation computed from those outcomes lands in
``source_reliability_evaluations``
(``intelligence/risk360/source_reliability.py``). Risk360 ``source_trust``
reads the evaluation. Both repositories are ``BaseRepository``-shaped, so the
DDL mirrors ``BaseRepository._ensure_table``. Additive; ``IF NOT EXISTS``
keeps it idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261210_source_reliability"
down_revision = "20261210_spend_coverage_attestations"
branch_labels = None
depends_on = None

_TABLES = ("source_ingestion_outcomes", "source_reliability_evaluations")


def upgrade() -> None:
    for table in _TABLES:
        op.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                id TEXT PRIMARY KEY,
                data JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                tenant_id TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
        op.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant ON {table} (tenant_id)")


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
