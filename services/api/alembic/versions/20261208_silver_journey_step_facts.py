"""silver_journey_step_facts: SDK journey lifecycle facts

Revision ID: 20261208_silver_journey_step_facts
Revises: 20261207_journey_current_conversion_ids_gin
Create Date: 2026-12-08

The event registry routes journey_started .. journey_checkpoint to
``journey_step_facts`` but no table or projector existed, so the events never
became canonical activities and a client's explicit ``journey_abandoned`` could
not be recorded as a Journey360 dropoff. Additive; ``IF NOT EXISTS`` keeps it
idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "20261208_silver_journey_step_facts"
down_revision = "20261207_journey_current_conversion_ids_gin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS silver_journey_step_facts (
            fact_id UUID NOT NULL DEFAULT gen_random_uuid(),
            tenant_id TEXT NOT NULL,
            source_event_id UUID NOT NULL,
            source_event_type TEXT NOT NULL,
            actor_id TEXT,
            user_id TEXT,
            anonymous_id TEXT,
            org_id TEXT,
            occurred_at TIMESTAMPTZ NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            consent_snapshot_id TEXT,
            privacy_class TEXT NOT NULL DEFAULT 'behavioral',
            idempotency_key TEXT,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            activity_type TEXT NOT NULL,
            journey_name TEXT,
            step_name TEXT,
            reason TEXT,
            session_id TEXT,
            PRIMARY KEY (tenant_id, fact_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS silver_journey_step_facts_source_event
            ON silver_journey_step_facts (tenant_id, source_event_id);
        CREATE INDEX IF NOT EXISTS silver_journey_step_facts_user
            ON silver_journey_step_facts (tenant_id, user_id) WHERE user_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS silver_journey_step_facts_occurred
            ON silver_journey_step_facts (tenant_id, occurred_at DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS silver_journey_step_facts")
