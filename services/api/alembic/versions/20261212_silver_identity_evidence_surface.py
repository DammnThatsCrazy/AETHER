"""silver_identity_evidence_facts.surface

Revision ID: 20261212_silver_identity_evidence_surface
Revises: 20261211_journey_stage_definitions
Create Date: 2026-12-12

The identity-evidence projector stamps the envelope's ``context.surface``
(web, ios, android, ...) on every row (``projectors/base.py``), but the table
had no column for it, so ``SilverFactWriter`` dropped it and PostgreSQL reads
came back without a surface. Shared-device inference
(``intelligence/risk360/shared_device_context.py``) needs two distinct
surfaces per pair, so without the column it never fired outside the
in-memory backend. Additive nullable column; ``IF NOT EXISTS`` keeps it
idempotent. Rows written before this revision stay without a surface and are
not evidence.
"""
from __future__ import annotations

from alembic import op

revision = "20261212_silver_identity_evidence_surface"
down_revision = "20261211_journey_stage_definitions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE silver_identity_evidence_facts ADD COLUMN IF NOT EXISTS surface TEXT"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE silver_identity_evidence_facts DROP COLUMN IF EXISTS surface")
