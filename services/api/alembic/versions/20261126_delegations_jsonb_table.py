"""Give DelegationRepository its own ``delegations`` table; keep the actor-trust one as ``actor_delegations``.

Revision ID: 20261126_delegations_jsonb_table
Revises: 20261125_agent_lineage_runs
Create Date: 2026-11-26

The initial schema (``20260519_a1b2c3d4_initial_schema``) created a
``delegations`` table for an actor-trust design (uuid actors, ``text[]`` scope,
signature). Nothing reads or writes those columns. ``DelegationRepository`` is a
JSONB repository on the same table name, and it creates its table only when none
exists, so on any database built by ``alembic upgrade head`` every delegation
grant, revoke and read failed with ``column "data" does not exist`` (lineage
reconcile, operator delegation routes, the erasure plane, ``active_for``).

The upgrade inspects what is actually there instead of assuming an order:

* actor-trust shape (``delegator_actor_id`` present): renamed to
  ``actor_delegations`` with its rows, indexes and constraints intact (renamed so
  their names stop colliding), then the JSONB ``delegations`` table is created;
* JSONB shape (``data`` present, the repository created it first): left as is;
  only the lookup indexes are added;
* absent: the JSONB table is created.

Downgrade reverses the rename only when the JSONB table is empty, so it can
never drop delegation grants.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "20261126_delegations_jsonb_table"
down_revision = "20261125_agent_lineage_runs"
branch_labels = None
depends_on = None

# (old name, new name) for every relation/constraint the initial schema gave the
# actor-trust table. Index and constraint names are schema-global in Postgres.
_ACTOR_RENAMES = (
    ("INDEX", "delegations_active_idx", "actor_delegations_active_idx"),
    ("INDEX", "delegations_scope_gin", "actor_delegations_scope_gin"),
)
_ACTOR_CONSTRAINTS = (
    ("delegations_pkey", "actor_delegations_pkey"),
    ("delegation_no_self", "actor_delegation_no_self"),
    ("delegations_delegatee_actor_id_fkey", "actor_delegations_delegatee_actor_id_fkey"),
    ("delegations_delegator_actor_id_fkey", "actor_delegations_delegator_actor_id_fkey"),
)


def _columns(table: str) -> set[str]:
    rows = op.get_bind().execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = :t"), {"t": table})
    return {row[0] for row in rows}


def _create_jsonb_table() -> None:
    # Same shape BaseRepository._ensure_table creates, so the repository finds it.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS delegations (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}',
            tenant_id TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_delegations_tenant ON delegations (tenant_id)")
    # Hot lookups: active_for(grantee), grants by grantor, lineage authority loads.
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_delegations_grantee "
        "ON delegations (tenant_id, (data->>'grantee_entity_id'))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_delegations_grantor "
        "ON delegations (tenant_id, (data->>'grantor_entity_id'))"
    )


def upgrade() -> None:
    columns = _columns("delegations")
    if "delegator_actor_id" in columns and "data" not in columns:
        if _columns("actor_delegations"):
            raise RuntimeError(
                "both an actor-trust delegations table and actor_delegations exist; "
                "resolve by hand before upgrading")
        op.execute("ALTER TABLE delegations RENAME TO actor_delegations")
        for kind, old, new in _ACTOR_RENAMES:
            op.execute(f"ALTER {kind} IF EXISTS {old} RENAME TO {new}")
        for old, new in _ACTOR_CONSTRAINTS:
            op.execute(
                f"""
                DO $$ BEGIN
                    IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid
                               WHERE t.relname = 'actor_delegations' AND c.conname = '{old}') THEN
                        ALTER TABLE actor_delegations RENAME CONSTRAINT {old} TO {new};
                    END IF;
                END $$;
                """
            )
    _create_jsonb_table()


def downgrade() -> None:
    if not _columns("actor_delegations"):
        # Nothing was renamed: the JSONB table predates this migration. Keep it,
        # dropping only the indexes this migration added.
        op.execute("DROP INDEX IF EXISTS idx_delegations_grantee")
        op.execute("DROP INDEX IF EXISTS idx_delegations_grantor")
        return
    rows = op.get_bind().execute(text("SELECT COUNT(*) FROM delegations")).scalar()
    if rows:
        raise RuntimeError(
            f"refusing to downgrade: delegations holds {rows} grant(s) that would be dropped")
    op.execute("DROP TABLE delegations")
    for old, new in _ACTOR_CONSTRAINTS:
        op.execute(
            f"""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid
                           WHERE t.relname = 'actor_delegations' AND c.conname = '{new}') THEN
                    ALTER TABLE actor_delegations RENAME CONSTRAINT {new} TO {old};
                END IF;
            END $$;
            """
        )
    for kind, old, new in _ACTOR_RENAMES:
        op.execute(f"ALTER {kind} IF EXISTS {new} RENAME TO {old}")
    op.execute("ALTER TABLE actor_delegations RENAME TO delegations")
