"""journey_stage_definitions

Revision ID: 20261211_journey_stage_definitions
Revises: 20261210_source_reliability
Create Date: 2026-12-11

Tenant-declared journey stage definitions
(``journeys/stages/definitions.py``): one immutable row per version plus one
current pointer per tenant. Journey360 ``stages`` maps each journey's exact
current-version steps onto the current version. The repository is
``BaseRepository``-shaped, so the DDL mirrors ``BaseRepository._ensure_table``.
Additive; ``IF NOT EXISTS`` keeps it idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261211_journey_stage_definitions"
down_revision = "20261210_source_reliability"
branch_labels = None
depends_on = None

_TABLES = ("journey_stage_definitions",)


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
