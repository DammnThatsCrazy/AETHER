"""Resumable lineage corrections: progress columns on the tenant state row.

Revision ID: 20261130_agent_lineage_corrections
Revises: 20261129_semantic_facts
Create Date: 2026-11-30

A root revocation can restate every lineage row under a principal (up to a
million). Instead of one transaction, the repository applies a large result
in deterministic chunks, each in its own transaction that records progress
here. After a crash the next reconcile produces the same result, finds the
same ``correction_id`` and resumes from ``correction_applied``.
"""
from __future__ import annotations

from alembic import op

revision = "20261130_agent_lineage_corrections"
down_revision = "20261129_semantic_facts"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("correction_id", "TEXT"),
    ("correction_applied", "BIGINT NOT NULL DEFAULT 0"),
    ("correction_total", "BIGINT NOT NULL DEFAULT 0"),
    ("correction_started_at", "TIMESTAMPTZ"),
    ("correction_finished_at", "TIMESTAMPTZ"),
)


def upgrade() -> None:
    for name, kind in _COLUMNS:
        op.execute(f"ALTER TABLE agent_lineage_tenant_state ADD COLUMN IF NOT EXISTS {name} {kind}")


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE IF EXISTS agent_lineage_tenant_state DROP COLUMN IF EXISTS {name}")
