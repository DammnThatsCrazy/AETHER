"""silver_revenue_facts: session_id so orders join their session episode

Revision ID: 20261206_silver_revenue_session_id
Revises: 20261205_agent_lineage_fleet_investigations
Create Date: 2026-12-06

The Silver revenue adapter copies ``session_id`` onto canonical activity, but
silver_revenue_facts had no such column, so an order's activity never named
the SDK session it happened in. Without it the session episode producer skipped
the order event, and Episode360 could not join the buyer's paid order to the
session that placed it. The revenue projector now sets it from the event's own
``sessionId``. Additive and online-safe; no index (episode lookups key on the
source event, not the session).
"""
from __future__ import annotations

from alembic import op

revision = "20261206_silver_revenue_session_id"
down_revision = "20261205_agent_lineage_fleet_investigations"
branch_labels = None
depends_on = None

SILVER_REVENUE_SESSION_ID_DDL = [
    "ALTER TABLE silver_revenue_facts ADD COLUMN IF NOT EXISTS session_id TEXT",
]


def upgrade() -> None:
    for ddl in SILVER_REVENUE_SESSION_ID_DDL:
        op.execute(ddl)


def downgrade() -> None:
    op.execute("ALTER TABLE silver_revenue_facts DROP COLUMN IF EXISTS session_id")
