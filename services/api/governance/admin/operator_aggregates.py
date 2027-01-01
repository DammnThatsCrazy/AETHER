"""Operator aggregates computed in the database, never by reading capped rows (C4).

The operator overview used to read at most 10,000 rows of each table and count
in Python, so every count above 10,000 was silently wrong. These helpers push
the counting into SQL (``COUNT``, ``COUNT(DISTINCT)``, ``GROUP BY``) over the
repositories' JSONB tables, with the same in-memory fallback the repositories
use locally. Field names are validated identifiers; values are bound params.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from decimal import Decimal
from typing import Any, Iterable, Optional

_FIELD = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _field(name: str) -> str:
    if not _FIELD.fullmatch(name):
        raise ValueError(f"invalid field {name!r}")
    return name


def _expr(field: str) -> str:
    return "tenant_id" if field == "tenant_id" else f"data->>'{_field(field)}'"


async def _pool_for(repo: Any) -> Any:
    pool = await repo._ensure_pool()  # noqa: SLF001 - repository internals, same layer
    if pool is not None:
        await repo._ensure_table()  # noqa: SLF001
    return pool


def _rows(repo: Any) -> Iterable[dict[str, Any]]:
    return list(repo._store.values())  # noqa: SLF001 - in-memory fallback


async def count(repo: Any) -> int:
    return await repo.count()


async def count_in(repo: Any, field: str, values: Iterable[str]) -> int:
    """Rows whose ``field`` is one of ``values``."""
    values = sorted({str(v) for v in values})
    if not values:
        return 0
    pool = await _pool_for(repo)
    if pool is None:
        return sum(1 for r in _rows(repo) if str(r.get(field)) in values)
    row = await pool.fetchrow(
        f"SELECT COUNT(*) AS n FROM {repo.table_name} WHERE {_expr(field)} = ANY($1::text[])",
        values)
    return int(row["n"]) if row else 0


async def count_present(repo: Any, field: str) -> int:
    """Rows where ``field`` is set (non-null, non-empty)."""
    pool = await _pool_for(repo)
    if pool is None:
        return sum(1 for r in _rows(repo) if r.get(field) not in (None, ""))
    row = await pool.fetchrow(
        f"SELECT COUNT(*) AS n FROM {repo.table_name} "
        f"WHERE COALESCE({_expr(field)}, '') <> ''")
    return int(row["n"]) if row else 0


async def count_above(repo: Any, field: str, threshold: float) -> int:
    """Rows whose numeric ``field`` exceeds ``threshold`` (non-numeric ignored)."""
    pool = await _pool_for(repo)
    if pool is None:
        return sum(1 for r in _rows(repo) if (_num(r.get(field)) or 0.0) > threshold)
    row = await pool.fetchrow(
        f"SELECT COUNT(*) AS n FROM {repo.table_name} "
        f"WHERE {_expr(field)} ~ '^-?[0-9]+(\\.[0-9]+)?$' AND ({_expr(field)})::numeric > $1",
        threshold)
    return int(row["n"]) if row else 0


async def count_distinct(repo: Any, field: str) -> int:
    pool = await _pool_for(repo)
    if pool is None:
        return len({r.get(field) for r in _rows(repo) if r.get(field) not in (None, "")})
    row = await pool.fetchrow(
        f"SELECT COUNT(DISTINCT {_expr(field)}) AS n FROM {repo.table_name} "
        f"WHERE COALESCE({_expr(field)}, '') <> ''")
    return int(row["n"]) if row else 0


async def top_values(repo: Any, field: str, limit: int = 10) -> list[dict[str, Any]]:
    """The most frequent non-empty values of ``field`` with their counts."""
    limit = max(1, min(int(limit), 100))
    pool = await _pool_for(repo)
    if pool is None:
        counts = Counter(str(r.get(field)) for r in _rows(repo) if r.get(field) not in (None, ""))
        return [{"id": k, "count": v} for k, v in counts.most_common(limit)]
    rows = await pool.fetch(
        f"SELECT {_expr(field)} AS v, COUNT(*) AS n FROM {repo.table_name} "
        f"WHERE COALESCE({_expr(field)}, '') <> '' GROUP BY 1 ORDER BY n DESC, v LIMIT $1",
        limit)
    return [{"id": r["v"], "count": int(r["n"])} for r in rows]


async def latest_in(repo: Any, field: str, values: Iterable[str], *, order_field: str,
                    limit: int = 10) -> list[dict[str, Any]]:
    """The newest rows (by ``order_field``) whose ``field`` is in ``values``."""
    values = sorted({str(v) for v in values})
    limit = max(1, min(int(limit), 100))
    pool = await _pool_for(repo)
    if pool is None:
        rows = [r for r in _rows(repo) if str(r.get(field)) in values]
        rows.sort(key=lambda r: str(r.get(order_field) or ""), reverse=True)
        return rows[:limit]
    rows = await pool.fetch(
        f"SELECT data FROM {repo.table_name} WHERE {_expr(field)} = ANY($1::text[]) "
        f"ORDER BY {_expr(order_field)} DESC NULLS LAST LIMIT $2", values, limit)
    return [_decode(r["data"]) for r in rows]


async def count_live_delegations_to_agents(delegations: Any, agents: Any) -> int:
    """Unrevoked delegations whose grantee is a registered agent (subagents)."""
    pool = await _pool_for(delegations)
    if pool is None:
        agent_ids = {r.get("agent_id") for r in _rows(agents) if r.get("agent_id")}
        return sum(1 for d in _rows(delegations)
                   if d.get("grantee_entity_id") in agent_ids and not d.get("revoked_at"))
    await agents._ensure_table()  # noqa: SLF001
    row = await pool.fetchrow(
        f"SELECT COUNT(*) AS n FROM {delegations.table_name} d "
        f"WHERE COALESCE(d.data->>'revoked_at', '') = '' AND EXISTS ("
        f"SELECT 1 FROM {agents.table_name} a WHERE a.data->>'agent_id' = d.data->>'grantee_entity_id')")
    return int(row["n"]) if row else 0


def _num(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_NUMERIC = "'^-?[0-9]+(\\.[0-9]+)?$'"


def _decode(raw: Any) -> dict[str, Any]:
    return json.loads(raw) if isinstance(raw, str) else dict(raw)


async def group_count_where(repo: Any, group_field: str, field: str, value: str,
                            *, min_count: int = 1, limit: int = 1000) -> list[dict[str, Any]]:
    """Per ``group_field`` value, rows where ``field == value``; groups >= ``min_count``."""
    limit = max(1, min(int(limit), 10_000))
    pool = await _pool_for(repo)
    if pool is None:
        counts = Counter(str(r.get(group_field) or "") for r in _rows(repo)
                         if str(r.get(field)) == value)
        return [{"id": k, "count": v} for k, v in counts.most_common(limit) if v >= min_count]
    rows = await pool.fetch(
        f"SELECT COALESCE({_expr(group_field)}, '') AS g, COUNT(*) AS n FROM {repo.table_name} "
        f"WHERE {_expr(field)} = $1 GROUP BY 1 HAVING COUNT(*) >= $2 ORDER BY n DESC, g LIMIT $3",
        value, int(min_count), limit)
    return [{"id": r["g"], "count": int(r["n"])} for r in rows]


async def sum_by(repo: Any, amount_field: str, group_field: str, *, where: Optional[tuple[str, str]] = None,
                 ) -> dict[str, Decimal]:
    """Exact totals of ``amount_field`` per ``group_field`` value, over rows where ``where`` holds.

    ``where`` is ``(field, text)``; JSON booleans read as ``true`` and ``false``.
    """
    pool = await _pool_for(repo)
    if pool is None:
        totals: dict[str, Decimal] = {}
        for r in _rows(repo):
            if where is not None:
                held = r.get(where[0])
                if (str(held).lower() if isinstance(held, bool) else str(held)) != where[1]:
                    continue
            if re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", str(r.get(amount_field))):
                key = str(r.get(group_field) or "")
                totals[key] = totals.get(key, Decimal(0)) + Decimal(str(r[amount_field]))
        return totals
    amount = _expr(amount_field)
    rows = await pool.fetch(
        f"SELECT COALESCE({_expr(group_field)}, '') AS g, "
        f"SUM(CASE WHEN {amount} ~ {_NUMERIC} THEN ({amount})::numeric END) AS t FROM {repo.table_name} "
        + (f"WHERE {_expr(where[0])} = $1 " if where else "") + "GROUP BY 1",
        *([where[1]] if where else []))
    return {r["g"]: r["t"] for r in rows if r["t"] is not None}


async def spend_by_group(repo: Any, group_field: str, amount_field: str) -> dict[str, Any]:
    """The average per-group numeric total of ``amount_field`` and the group count."""
    pool = await _pool_for(repo)
    if pool is None:
        totals: dict[str, float] = {}
        for r in _rows(repo):
            key = str(r.get(group_field) or "")
            totals[key] = totals.get(key, 0.0) + (_num(r.get(amount_field)) or 0.0)
        avg = sum(totals.values()) / len(totals) if totals else 0.0
        return {"avg": avg, "groups": len(totals)}
    row = await pool.fetchrow(
        f"SELECT COALESCE(AVG(t), 0) AS avg, COUNT(*) AS groups FROM ("
        f"SELECT SUM(CASE WHEN {_expr(amount_field)} ~ {_NUMERIC} "
        f"THEN ({_expr(amount_field)})::numeric ELSE 0 END) AS t FROM {repo.table_name} "
        f"GROUP BY COALESCE({_expr(group_field)}, '')) s")
    return {"avg": float(row["avg"] or 0), "groups": int(row["groups"] or 0)}


async def groups_above_average(repo: Any, group_field: str, amount_field: str, ratio: float,
                               *, limit: int = 1000) -> tuple[float, list[dict[str, Any]]]:
    """(average per-group total, groups whose total exceeds ``ratio`` x average)."""
    limit = max(1, min(int(limit), 10_000))
    summary = await spend_by_group(repo, group_field, amount_field)
    avg = summary["avg"]
    if avg <= 0:
        return avg, []
    pool = await _pool_for(repo)
    if pool is None:
        totals: dict[str, float] = {}
        for r in _rows(repo):
            key = str(r.get(group_field) or "")
            totals[key] = totals.get(key, 0.0) + (_num(r.get(amount_field)) or 0.0)
        out = [{"id": k, "total": v} for k, v in totals.items() if v > avg * ratio]
        out.sort(key=lambda x: -x["total"])
        return avg, out[:limit]
    rows = await pool.fetch(
        f"SELECT COALESCE({_expr(group_field)}, '') AS g, SUM(CASE WHEN {_expr(amount_field)} "
        f"~ {_NUMERIC} THEN ({_expr(amount_field)})::numeric ELSE 0 END) AS t "
        f"FROM {repo.table_name} GROUP BY 1 HAVING SUM(CASE WHEN {_expr(amount_field)} ~ {_NUMERIC} "
        f"THEN ({_expr(amount_field)})::numeric ELSE 0 END) > $1 ORDER BY t DESC LIMIT $2",
        avg * ratio, limit)
    return avg, [{"id": r["g"], "total": float(r["t"])} for r in rows]


async def page_by_numeric(repo: Any, field: str, *, limit: int, offset: int,
                          require_any: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Rows ordered by numeric ``field`` descending (non-numeric last), paged."""
    pool = await _pool_for(repo)
    if pool is None:
        rows = [r for r in _rows(repo)
                if not require_any or any(r.get(f) not in (None, "") for f in require_any)]
        rows.sort(key=lambda r: _num(r.get(field)) if _num(r.get(field)) is not None else float("-inf"),
                  reverse=True)
        return rows[offset: offset + limit]
    where = " OR ".join(f"COALESCE({_expr(f)}, '') <> ''" for f in require_any) or "TRUE"
    rows = await pool.fetch(
        f"SELECT data FROM {repo.table_name} WHERE ({where}) ORDER BY CASE WHEN {_expr(field)} "
        f"~ {_NUMERIC} THEN ({_expr(field)})::numeric END DESC NULLS LAST, id LIMIT $1 OFFSET $2",
        limit, offset)
    return [_decode(r["data"]) for r in rows]


async def page_present(repo: Any, field: str, *, limit: int, offset: int) -> list[dict[str, Any]]:
    """Rows where ``field`` is set, newest ``field`` value first, paged."""
    pool = await _pool_for(repo)
    if pool is None:
        rows = [r for r in _rows(repo) if r.get(field) not in (None, "")]
        rows.sort(key=lambda r: str(r.get(field)), reverse=True)
        return rows[offset: offset + limit]
    rows = await pool.fetch(
        f"SELECT data FROM {repo.table_name} WHERE COALESCE({_expr(field)}, '') <> '' "
        f"ORDER BY {_expr(field)} DESC, id LIMIT $1 OFFSET $2", limit, offset)
    return [_decode(r["data"]) for r in rows]


async def count_any_present(repo: Any, fields: tuple[str, ...]) -> int:
    pool = await _pool_for(repo)
    if pool is None:
        return sum(1 for r in _rows(repo) if any(r.get(f) not in (None, "") for f in fields))
    where = " OR ".join(f"COALESCE({_expr(f)}, '') <> ''" for f in fields)
    row = await pool.fetchrow(f"SELECT COUNT(*) AS n FROM {repo.table_name} WHERE {where}")
    return int(row["n"]) if row else 0


async def page_delegations_touching_agents(delegations: Any, agents: Any, *, limit: int,
                                           offset: int) -> tuple[int, list[dict[str, Any]]]:
    """(total, page) of delegations whose grantee or grantor is a registered agent."""
    pool = await _pool_for(delegations)
    if pool is None:
        agent_ids = {r.get("agent_id") for r in _rows(agents) if r.get("agent_id")}
        rows = [d for d in _rows(delegations)
                if d.get("grantee_entity_id") in agent_ids or d.get("grantor_entity_id") in agent_ids]
        rows.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return len(rows), rows[offset: offset + limit]
    await agents._ensure_table()  # noqa: SLF001
    where = (f"EXISTS (SELECT 1 FROM {agents.table_name} a WHERE a.data->>'agent_id' IN "
             f"(d.data->>'grantee_entity_id', d.data->>'grantor_entity_id'))")
    total = await pool.fetchrow(f"SELECT COUNT(*) AS n FROM {delegations.table_name} d WHERE {where}")
    rows = await pool.fetch(
        f"SELECT d.data FROM {delegations.table_name} d WHERE {where} "
        f"ORDER BY d.data->>'created_at' DESC NULLS LAST, d.id LIMIT $1 OFFSET $2", limit, offset)
    return int(total["n"]) if total else 0, [_decode(r["data"]) for r in rows]


__all__ = [
    "count",
    "count_above",
    "count_distinct",
    "count_in",
    "count_live_delegations_to_agents",
    "count_any_present",
    "count_present",
    "group_count_where",
    "groups_above_average",
    "latest_in",
    "page_by_numeric",
    "page_delegations_touching_agents",
    "page_present",
    "top_values",
]
