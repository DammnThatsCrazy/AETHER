"""Agent Interface (AX): what agents did through Aether, with the evidence.

A read over the tamper-evident audit ledger. Every Access Kit call (MCP, CLI,
server SDK) already writes one ``access.interaction`` row there, carrying the
actor, protocol, capability, operation, outcome and request id. This module
adds no store and no inference. It groups those rows by the calling client so
a human can see which agent tools are connected, what they read, what was
blocked, and the audit and request references behind each call.

``client_reported`` is the label the calling client sent (the harness
User-Agent). It is evidence of what the client claims to be, never identity.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

EVENT_TYPE = "access.interaction"
SCAN_LIMIT = 2000
UNREPORTED = "unreported"


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    try:
        value = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _row(record: dict[str, Any]) -> dict[str, Any]:
    meta = record.get("metadata") or {}
    return {
        "occurred_at": record.get("created_at"),
        "actor_id": record.get("actor_id"),
        "actor_type": record.get("actor_type"),
        "client_reported": meta.get("client_reported") or UNREPORTED,
        "protocol": meta.get("protocol") or meta.get("surface"),
        "surface": meta.get("surface"),
        "credential_class": meta.get("credential_class"),
        "capability_id": record.get("resource_id") or meta.get("capability_id"),
        "interaction_class": meta.get("interaction_class"),
        "operation": record.get("action") or meta.get("operation"),
        "outcome": record.get("outcome") or meta.get("outcome"),
        "http_status": meta.get("http_status"),
        "request_id": meta.get("request_id"),
        "audit_event_id": record.get("audit_event_id"),
        "integrity_hash_present": bool(record.get("integrity_hash")),
    }


def _matches(row: dict[str, Any], filters: dict[str, Optional[str]], since: Optional[datetime]) -> bool:
    for key in ("outcome", "protocol", "client_reported", "capability_id"):
        wanted = filters.get(key)
        if wanted and row.get(key) != wanted:
            return False
    if since is not None:
        occurred = _parse(row.get("occurred_at"))
        if occurred is None or occurred < since:
            return False
    return True


def summarize(records: Iterable[dict[str, Any]], *, filters: Optional[dict[str, Optional[str]]] = None,
              since: Optional[str] = None, limit: int = 50, scanned_limit: int = SCAN_LIMIT) -> dict[str, Any]:
    """Group ledger rows by client and protocol; newest first."""
    filters = filters or {}
    since_dt = _parse(since)
    raw = [r for r in records if r.get("event_type") == EVENT_TYPE]
    rows = [r for r in (_row(x) for x in raw) if _matches(r, filters, since_dt)]
    rows.sort(key=lambda r: str(r.get("occurred_at") or ""), reverse=True)

    clients: dict[tuple[str, str], dict[str, Any]] = {}
    capabilities: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for row in rows:
        key = (row["client_reported"], str(row["protocol"]))
        entry = clients.setdefault(key, {
            "client_reported": row["client_reported"], "protocol": row["protocol"],
            "interactions": 0, "allowed": 0, "blocked": 0, "failed": 0,
            "first_seen": row["occurred_at"], "last_seen": row["occurred_at"], "actors": set(),
        })
        entry["interactions"] += 1
        if row["outcome"] in ("allowed", "blocked", "failed"):
            entry[row["outcome"]] += 1
        entry["first_seen"] = row["occurred_at"]  # rows are newest first
        if row["actor_id"]:
            entry["actors"].add(row["actor_id"])
        capabilities[key][str(row["capability_id"])] += 1

    client_list = []
    for key, entry in clients.items():
        client_list.append({
            **{k: v for k, v in entry.items() if k != "actors"},
            "actor_count": len(entry["actors"]),
            "capabilities": [{"capability_id": cap, "count": n} for cap, n in capabilities[key].most_common()],
        })
    client_list.sort(key=lambda c: str(c["last_seen"] or ""), reverse=True)

    outcomes = Counter(r["outcome"] for r in rows)
    return {
        "source": "audit_ledger:access.interaction",
        "scanned": len(raw),
        "truncated": len(raw) >= scanned_limit,
        "matched": len(rows),
        "totals": {"interactions": len(rows), **{k: outcomes.get(k, 0) for k in ("allowed", "blocked", "failed")}},
        "clients": client_list,
        "recent": rows[: max(1, min(limit, 200))],
        "client_label_basis": "client_reported (the calling tool's own User-Agent); not verified identity",
    }


async def agent_activity(tenant_id: str, *, repo: Any = None, filters: Optional[dict[str, Optional[str]]] = None,
                         since: Optional[str] = None, limit: int = 50) -> dict[str, Any]:
    if repo is None:
        from governance.security.repositories import SecurityAuditEventRepository
        repo = SecurityAuditEventRepository()
    records = await repo.find_many(filters={"tenant_id": tenant_id, "event_type": EVENT_TYPE},
                                   limit=SCAN_LIMIT, sort_by="created_at", sort_order="desc")
    return summarize(records, filters=filters, since=since, limit=limit)
