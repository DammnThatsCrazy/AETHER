"""Put one plausible row per tenant into every table that has a tenant column."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from uuid import uuid4

import asyncpg
from tenancy.account_lifecycle.tenant_rows import TENANT_COLUMNS

# Read back as typed records by the deletion itself, so a made-up row is not valid there.
_WRITTEN_BY_THE_TEST = {
    "tenants", "users", "account_deletion_workflows", "provider_connections", "storage_legal_holds",
    "governance_revocation_epochs",
}
_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)


async def fill_every_table(pool, tenant: str) -> dict[str, str]:
    """Insert what can be inserted. Returns ``{table: its tenant column}`` for tables that took a row."""
    columns: dict[str, dict[str, dict]] = {}
    for r in await pool.fetch(
        "SELECT c.table_name, c.column_name, c.data_type, c.udt_name, c.is_nullable, c.column_default, c.is_generated "
        "FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema, table_name) "
        "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'"):
        columns.setdefault(r["table_name"], {})[r["column_name"]] = dict(r)
    checks: dict[str, str] = {}
    for r in await pool.fetch("SELECT conrelid::regclass::text t, pg_get_constraintdef(oid) d FROM pg_constraint WHERE contype='c'"):
        checks[r["t"]] = checks.get(r["t"], "") + " " + r["d"]
    links: dict[str, list[dict]] = {}
    for r in await pool.fetch(
        "SELECT conrelid::regclass::text child, confrelid::regclass::text parent, "
        "ARRAY(SELECT attname::text FROM unnest(conkey) WITH ORDINALITY k(n,i) JOIN pg_attribute ON attrelid=conrelid AND attnum=k.n ORDER BY i) c, "
        "ARRAY(SELECT attname::text FROM unnest(confkey) WITH ORDINALITY k(n,i) JOIN pg_attribute ON attrelid=confrelid AND attnum=k.n ORDER BY i) p "
        "FROM pg_constraint WHERE contype='f'"):
        links.setdefault(r["child"], []).append(dict(r))
    enums = {r["typname"]: r["label"] for r in await pool.fetch(
        "SELECT typname, min(enumlabel) label FROM pg_enum JOIN pg_type ON pg_type.oid=enumtypid GROUP BY typname")}
    rows: dict[str, dict] = {}

    def value(table: str, col: dict, attempt: int):
        name, kind, udt = col["column_name"], col["data_type"], col["udt_name"]
        if name in TENANT_COLUMNS:
            return tenant
        if udt in enums:
            return enums[udt]
        allowed = re.search(rf"\(\(?\"?{name}\"?(?:::text)?\)? = ANY \(+ARRAY\[(.*?)\]", checks.get(table, ""))
        if allowed:
            options = re.findall(r"'([^']*)'", allowed[1])
            if options:
                return options[attempt % len(options)]
        if udt == "uuid":
            return uuid4()
        if "timestamp" in kind:
            return _AT if "with time zone" in kind else _AT.replace(tzinfo=None)
        if kind == "date":
            return _AT.date()
        if kind in ("integer", "bigint", "smallint", "numeric", "double precision", "real"):
            return 1
        if kind == "boolean":
            return bool(attempt % 2)
        if kind in ("json", "jsonb"):
            return "[]" if attempt % 3 == 2 else "{}"
        if kind == "ARRAY":
            return []
        if kind == "bytea":
            return b"x" * 32
        return ["a" * 64, f"v-{uuid4()}", "sha256:" + "a" * 64, "USD"][attempt % 4] if attempt else f"v-{uuid4()}"

    async def put(table: str, path: tuple[str, ...]) -> dict | None:
        if table in rows:
            return rows[table]
        fixed: dict = {}
        for link in links.get(table, []):
            if link["parent"] in path or link["parent"] == table:
                continue
            parent = await put(link["parent"], (*path, table))
            if parent:
                fixed |= {c: parent[p] for c, p in zip(link["c"], link["p"], strict=True) if c not in TENANT_COLUMNS}
        for attempt in range(12):
            values = {name: value(table, col, attempt) for name, col in columns[table].items()
                      if col["is_generated"] == "NEVER" and (
                          name in TENANT_COLUMNS or (col["is_nullable"] == "NO" and col["column_default"] is None))}
            if isinstance(columns[table].get("data"), dict) and columns[table]["data"]["data_type"] == "jsonb" and "id" in values:
                values["data"] = json.dumps({"id": str(values["id"]), "tenant_id": tenant})
            values |= fixed
            names = ", ".join(f'"{n}"' for n in values)
            marks = ", ".join(f"${i + 1}" for i in range(len(values)))
            try:
                row = await pool.fetchrow(f'INSERT INTO "{table}" ({names}) VALUES ({marks}) RETURNING *', *values.values())
            except (asyncpg.PostgresError, asyncpg.DataError):
                continue
            rows[table] = dict(row)
            return rows[table]
        return None

    for table in sorted(columns):
        if set(columns[table]) & set(TENANT_COLUMNS) and table not in _WRITTEN_BY_THE_TEST:
            await put(table, ())
    return {t: next(c for c in TENANT_COLUMNS if c in columns[t]) for t in rows if set(columns[t]) & set(TENANT_COLUMNS)}
