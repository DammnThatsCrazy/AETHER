"""agent_suspicious_activity_findings

Revision ID: 20261214_agent_suspicious_activity_findings
Revises: 20261213_journey_conversion_channel_sequence
Create Date: 2026-12-14

WO-13 suspicious-activity findings: one row per finding opened for a tenant
principal, holding the observations (labelled unusual or unexplained, each with
evidence), the open competing hypotheses and any reviewer conclusions. Names a
principal and agent ids, so the ``agent_lineage_projection`` DSR plane erases
it with them. ``BaseRepository`` shape (``standard``, hard delete).
"""
from __future__ import annotations

from alembic import op

revision = "20261214_agent_suspicious_activity_findings"
down_revision = "20261213_journey_conversion_channel_sequence"
branch_labels = None
depends_on = None

_TABLE = "agent_suspicious_activity_findings"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {_TABLE} (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{{}}',
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{_TABLE}_tenant ON {_TABLE} (tenant_id)")


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {_TABLE}")
