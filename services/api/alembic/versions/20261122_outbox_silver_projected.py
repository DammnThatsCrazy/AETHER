"""event_outbox: silver_projected_at in-flight ledger for pipeline freshness

Revision ID: 20261122_outbox_silver_projected
Revises: 20261114_journey_handoff_continuation
Create Date: 2026-11-22

The Silver fact projector stamps ``silver_projected_at`` on the outbox row a
delivery came from once Silver has handled it. A tenant's Silver copy is
current through its oldest unstamped, deliverable row
(shared/freshness/pipeline_ledger.py), which lets 360 freshness tell an idle
tenant from a backed-up pipeline.

Rows already published before this revision are backfilled as handled at
their last update: the pipeline had delivered them, and leaving them unstamped
would pin every tenant's freshness to before the rollout. The partial index
covers only rows still in flight, so it stays small. Additive and online-safe.
"""
from __future__ import annotations

from alembic import op

revision = "20261122_outbox_silver_projected"
down_revision = "20261114_journey_handoff_continuation"
branch_labels = None
depends_on = None

OUTBOX_SILVER_PROJECTED_DDL = [
    "ALTER TABLE event_outbox ADD COLUMN IF NOT EXISTS silver_projected_at TIMESTAMPTZ",
    "UPDATE event_outbox SET silver_projected_at = updated_at "
    "WHERE status = 'published' AND silver_projected_at IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_event_outbox_silver_inflight "
    "ON event_outbox (tenant_id, created_at) "
    "WHERE silver_projected_at IS NULL AND status <> 'dead_letter'",
]


def upgrade() -> None:
    for ddl in OUTBOX_SILVER_PROJECTED_DDL:
        op.execute(ddl)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_event_outbox_silver_inflight")
    op.execute("ALTER TABLE event_outbox DROP COLUMN IF EXISTS silver_projected_at")
