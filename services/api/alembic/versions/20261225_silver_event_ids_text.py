"""Keep the sender's own event ID in every Silver fact table.

Revision ID: 20261225_silver_event_ids_text
Revises: 20261225_silver_replay_keys
Create Date: 2026-12-25

The intake accepts any event ID of 1 to 128 characters, and the Iterable and SendGrid connectors send
``iterable:<id>`` and ``sendgrid:<id>``. In these tables ``source_event_id`` was a UUID, so such an event was
accepted and stored raw but never became a fact. The column becomes TEXT, as in the newer Silver tables.

``ALTER COLUMN TYPE`` would rewrite each table under a lock that stops reads and writes, so each table goes
through: add a text column, keep it filled by a trigger, copy the existing rows a block range at a time, build
its indexes ``CONCURRENTLY``, then swap the two columns in one short transaction. Each step can be repeated:
if the migration stops part way, run it again.

A UUID column also lower-cased IDs sent in capitals (iOS sends those). The sender's spelling is still in
``idempotency_key``, so it is put back from there.

A worker started before the swap still binds UUID objects, and its writes to these tables fail until it is
replaced. ``docs/operations/MIGRATION-RUNBOOK.md`` says how to deploy this without losing facts.
"""
from __future__ import annotations

from alembic import op

revision = "20261225_silver_event_ids_text"
down_revision = "20261225_silver_replay_keys"
branch_labels = None
depends_on = None

_TABLES = (
    "silver_account_activity_facts",
    "silver_agent_execution_facts",
    "silver_commerce_flow_facts",
    "silver_comms_facts",
    "silver_data_quality_facts",
    "silver_exposure_facts",
    "silver_friction_facts",
    "silver_identity_evidence_facts",
    "silver_journey_step_facts",
    "silver_outcome_facts",
    "silver_revenue_facts",
    "silver_server_operation_facts",
    "silver_web3_transaction_facts",
    "silver_x402_flow_facts",
)
#: Tables whose one-row-per-event key is the event ID itself.
_KEYED_BY_EVENT = frozenset({"silver_commerce_flow_facts", "silver_journey_step_facts"})
_BLOCKS = 2000

_TYPE = "SELECT data_type FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = '{table}' AND column_name = 'source_event_id'"


def _sent(row: str = "") -> str:
    """The ID as the sender wrote it."""
    return (f"CASE WHEN lower({row}idempotency_key) = {row}source_event_id::text "
            f"THEN {row}idempotency_key ELSE {row}source_event_id::text END")


def _expand(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS source_event_text TEXT")
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {table}_event_text() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.source_event_text = {_sent('NEW.')};
            RETURN NEW;
        END $$
        """
    )
    op.execute(f"DROP TRIGGER IF EXISTS {table}_event_text ON {table}")
    op.execute(
        f"CREATE TRIGGER {table}_event_text BEFORE INSERT OR UPDATE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {table}_event_text()"
    )


def _backfill(table: str) -> None:
    """Rows written from here on are filled by the trigger, so one pass over today's blocks is enough."""
    op.execute(
        f"""
        DO $$
        DECLARE
            last bigint = pg_relation_size('{table}') / current_setting('block_size')::bigint;
            first bigint = 0;
        BEGIN
            WHILE first <= last LOOP
                UPDATE {table} SET source_event_text = {_sent()}
                WHERE ctid >= ('(' || first || ',0)')::tid AND ctid < ('(' || first + {_BLOCKS} || ',0)')::tid
                  AND source_event_text IS NULL;
                COMMIT;
                first = first + {_BLOCKS};
            END LOOP;
        END $$
        """
    )


def _index(table: str) -> None:
    unique, columns = ("UNIQUE ", "tenant_id, source_event_text") if table in _KEYED_BY_EVENT else ("", "source_event_text")
    op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {table}_event_text")
    op.execute(f"CREATE {unique}INDEX CONCURRENTLY {table}_event_text ON {table} ({columns})")
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_event_text_set")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_event_text_set CHECK (source_event_text IS NOT NULL) NOT VALID")
    op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {table}_event_text_set")


def _swap(table: str) -> None:
    """Catalog changes only: the validated check lets SET NOT NULL skip its scan. Dropping the old column drops its index."""
    op.execute(
        f"""
        DO $$
        BEGIN
            SET LOCAL lock_timeout = '5s';
            LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE;
            DROP TRIGGER {table}_event_text ON {table};
            DROP FUNCTION {table}_event_text();
            ALTER TABLE {table} DROP COLUMN source_event_id;
            ALTER TABLE {table} RENAME COLUMN source_event_text TO source_event_id;
            ALTER TABLE {table} ALTER COLUMN source_event_id SET NOT NULL;
            ALTER TABLE {table} DROP CONSTRAINT {table}_event_text_set;
            ALTER INDEX {table}_event_text RENAME TO {table}_source_event;
        END $$
        """
    )


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for table in _TABLES:
            if op.get_bind().exec_driver_sql(_TYPE.format(table=table)).scalar() == "text":
                continue  # done by an earlier run that stopped later
            _expand(table)
            _backfill(table)
            _index(table)
            _swap(table)


def downgrade() -> None:
    """Rewrites each table under a lock, and stops with an error at an event ID that is not a UUID: it has no way back."""
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN source_event_id TYPE UUID USING source_event_id::uuid")
