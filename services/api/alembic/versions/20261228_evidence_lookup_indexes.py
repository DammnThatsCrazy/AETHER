"""Indexes for leading a dispute to its exact transfer, and a view or click to its post.

Revision ID: 20261228_evidence_lookup_indexes
Revises: 20261227_agent_work_lookup_indexes
Create Date: 2026-12-28

A transfer names the event it paid for and a purchase names the event that reported it, so a dispute leads to
its transfer by that event, and a transfer leads back to the paths that hold it. ``transfers`` and
``flow_trace_paths`` were created by their first use (``BaseRepository`` shape); they keep that shape and rows.
A post is read by its own ID, by the post it answers, and by what was done with it.

Built with ``CONCURRENTLY`` outside the migration transaction so a large live table stays writable. A build
that was cut off leaves an unusable index: drop it, then run the migration again.
"""
from __future__ import annotations

from alembic import op

revision = "20261228_evidence_lookup_indexes"
down_revision = "20261227_agent_work_lookup_indexes"
branch_labels = None
depends_on = None

_INDEXES = (
    ("ix_conversions_by_source_event", "canonical_conversions (tenant_id, source_event_id) WHERE source_event_id IS NOT NULL"),
    ("ix_transfers_by_event", "transfers (tenant_id, (data->>'attributed_event_id')) WHERE data->>'attributed_event_id' IS NOT NULL"),
    ("ix_flow_trace_paths_by_transfer", "flow_trace_paths USING gin ((data->'path_edges'))"),
    ("ix_flow_trace_paths_by_trace", "flow_trace_paths ((data->>'trace_id'))"),
    ("ix_social_content_by_id", "silver_social_content_facts (tenant_id, content_id, occurred_at DESC)"),
    ("ix_social_content_by_parent",
     "silver_social_content_facts (tenant_id, parent_content_ref, occurred_at DESC) WHERE parent_content_ref IS NOT NULL"),
    ("ix_social_interactions_by_content",
     "silver_social_interaction_facts (tenant_id, content_ref, occurred_at DESC) WHERE content_ref IS NOT NULL"),
)


def upgrade() -> None:
    for table in ("transfers", "flow_trace_paths"):
        op.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                id TEXT PRIMARY KEY,
                data JSONB NOT NULL DEFAULT '{{}}',
                tenant_id TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
        op.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant ON {table} (tenant_id)")
    with op.get_context().autocommit_block():
        for name, on in _INDEXES:
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {on}")


def downgrade() -> None:
    """The tables stay: they held rows before this migration."""
    with op.get_context().autocommit_block():
        for name, _ in reversed(_INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
