"""cis_quarantine_records: whether Kyber holds the change

Revision ID: 20261225_cis_hold_by_kyber
Revises: 20261224_agent_session_erasures
Create Date: 2026-12-25

A change Kyber put on hold is released only by Kyber, so the hold has to say
who placed it. Holds from before this column count as the tenant's own: who
placed them was never recorded. Additive and online-safe.
"""
from __future__ import annotations

from alembic import op

revision = "20261225_cis_hold_by_kyber"
down_revision = "20261224_agent_session_erasures"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE cis_quarantine_records "
        "ADD COLUMN IF NOT EXISTS held_by_kyber BOOLEAN NOT NULL DEFAULT FALSE"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE cis_quarantine_records DROP COLUMN IF EXISTS held_by_kyber")
