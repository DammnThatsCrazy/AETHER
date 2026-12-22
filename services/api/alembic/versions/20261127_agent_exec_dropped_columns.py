"""Persist the agent execution fields the projector emits but Silver dropped.

Revision ID: 20261127_agent_exec_dropped_columns
Revises: 20261126_delegations_jsonb_table
Create Date: 2026-11-27

The generic Silver writer drops row keys that have no column. The agent
execution projector emits ``risk_level`` and ``provider`` (both read by the
lineage engine: high-risk action counts and provider counts), plus
``reason_codes``, ``resource_uri``, ``surface`` and ``sequence_key``, none of
which had a column, so outside local mode they were silently lost and lineage
always reported zero high-risk actions and zero providers. Historical rows stay
NULL; a replay from Bronze fills them.
"""
from __future__ import annotations

from alembic import op

revision = "20261127_agent_exec_dropped_columns"
down_revision = "20261126_delegations_jsonb_table"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("risk_level", "TEXT"),
    ("provider", "TEXT"),
    ("reason_codes", "JSONB"),
    ("resource_uri", "TEXT"),
    ("surface", "TEXT"),
    ("sequence_key", "TEXT"),
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE silver_agent_execution_facts\n"
        + ",\n".join(f"    ADD COLUMN IF NOT EXISTS {name} {kind}" for name, kind in _COLUMNS)
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE silver_agent_execution_facts\n"
        + ",\n".join(f"    DROP COLUMN IF EXISTS {name}" for name, _ in _COLUMNS)
    )
