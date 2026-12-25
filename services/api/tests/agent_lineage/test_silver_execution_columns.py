"""Every key the agent execution projector emits has a Silver column.

The generic Silver writer drops row keys without a column instead of failing,
so a projected field with no migration is silently lost outside local mode
(``risk_level`` and ``provider`` were, and lineage read zero for both). This
reads the table's columns from the real migrations and checks the projector's
output for every agent event type against them.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
TABLE = "silver_agent_execution_facts"
#: Legacy alias kept on the row for in-process readers; Silver stores it as
#: ``source_event_type`` (docs/architecture/SUBSYSTEM-DATABASE.md).
NOT_PERSISTED = frozenset({"event_name"})


class _RecordingOp:
    """Stands in for ``alembic.op``: records the SQL a migration emits."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql) -> None:
        self.statements.append(str(sql))

    def __getattr__(self, name):  # create_index, get_bind, ...: not needed for columns
        return MagicMock()


def _migrated_columns() -> set[str]:
    """Columns of the table, from the SQL its migrations really emit (in order)."""
    columns: set[str] = set()
    for path in sorted(VERSIONS.glob("*.py")):
        if TABLE not in path.read_text():
            continue
        spec = importlib.util.spec_from_file_location(f"_mig_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        recorder = _RecordingOp()
        saved = sys.modules.get("alembic")
        sys.modules["alembic"] = types.SimpleNamespace(op=recorder)
        try:
            spec.loader.exec_module(module)
        finally:
            if saved is not None:
                sys.modules["alembic"] = saved
            else:
                sys.modules.pop("alembic", None)
        module.op = recorder
        module.upgrade()
        for sql in recorder.statements:
            created = re.search(rf"CREATE TABLE IF NOT EXISTS {TABLE}\s*\((.*)\)", sql, re.S)
            if created:
                columns.update(re.findall(r"^\s*([a-z_][a-z0-9_]*)\s+[A-Z]", created.group(1), re.M))
            if re.search(rf"ALTER TABLE\s+{TABLE}\b", sql):
                columns.update(re.findall(r"ADD COLUMN IF NOT EXISTS ([a-z_][a-z0-9_]*)", sql))
    return columns


def _projected_keys() -> set[str]:
    projector = AgentExecutionProjector()
    keys: set[str] = set()
    for event_type in sorted(projector.handles):
        result = projector.project({
            "messageId": "m-1", "tenantId": "t", "type": event_type, "timestamp": "2026-11-01T00:00:00Z",
            "properties": {"agentId": "a", "runId": "r"}, "context": {},
            "validated_agent_deployment": {"agentId": "a", "deploymentId": "d"},
        })
        if result is not None:
            for row in result.rows:
                keys.update(row)
    return keys


def test_migrations_know_the_core_columns():
    columns = _migrated_columns()
    assert {"tenant_id", "agent_id", "source_run_id", "parent_run_id", "risk_level", "provider"} <= columns


def test_every_projected_key_has_a_silver_column():
    missing = sorted(_projected_keys() - _migrated_columns() - NOT_PERSISTED)
    assert missing == [], f"projected but dropped by the Silver writer: {missing}"
