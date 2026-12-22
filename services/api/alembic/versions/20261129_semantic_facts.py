"""Persist canonical semantic facts (actor, action, object, value, time).

Revision ID: 20261129_semantic_facts
Revises: 20261128_ingestion_chain_tail_indexes
Create Date: 2026-11-29

U4 defined one fact shape and the normalizers that interpret SDK and provider
events, but facts were never stored, so nothing could ask "did this person
purchase twice in 30 days?" (C6 population qualification). One row per fact,
idempotent on ``(tenant_id, fact_id)`` (fact ids are deterministic per source
record). Derived and rebuildable from Bronze; erased with the subject.
"""
from __future__ import annotations

from alembic import op

revision = "20261129_semantic_facts"
down_revision = "20261128_ingestion_chain_tail_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_facts (
            tenant_id TEXT NOT NULL,
            fact_id TEXT NOT NULL,
            action TEXT NOT NULL,
            actor_kind TEXT NOT NULL,
            actor_id TEXT,
            on_behalf_of_id TEXT,
            object_kind TEXT,
            object_id TEXT,
            value_amount NUMERIC,
            value_currency TEXT,
            occurred_at TIMESTAMPTZ NOT NULL,
            observed_at TIMESTAMPTZ,
            source_type TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            binding TEXT NOT NULL,
            data JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, fact_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_semantic_facts_actor_action "
        "ON semantic_facts (tenant_id, actor_id, action, occurred_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_semantic_facts_behalf "
        "ON semantic_facts (tenant_id, on_behalf_of_id) WHERE on_behalf_of_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_semantic_facts_object "
        "ON semantic_facts (tenant_id, object_id) WHERE object_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS semantic_facts")
