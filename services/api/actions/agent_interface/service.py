"""Agent Interface (AX): what agents did through Aether, with the evidence.

A keyset-paged read over the tamper-evident audit ledger. Every Access Kit call (MCP, CLI,
server SDK) already writes one ``access.interaction`` row there, carrying the
actor, protocol, capability, operation, outcome and request id. This module
adds no store and no inference. It groups those rows by the calling client so
a human can see which agent tools are connected, what they read, what was
blocked, and the audit and request references behind each call.

``client_reported`` is the label the calling client sent (the harness
User-Agent). It is evidence of what the client claims to be, never identity.
Each recent row also carries the name registry's reading of that label
(provider, product, surface, each with its evidence state and the mapping
version used). Totals and client groups cover the returned page only
(``summary_scope: "page"``); ``next_cursor`` continues the read.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Iterable, Optional

from shared.temporal.instant import coerce_utc_lenient

EVENT_TYPE = "access.interaction"
UNREPORTED = "unreported"
DEFAULT_LIMIT = 100
MAX_LIMIT = 500
BATCH = 500
MAX_SCAN = 5000


def encode_cursor(created_at: str, row_id: str) -> str:
    raw = json.dumps([created_at, row_id], separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_cursor(cursor: str) -> tuple[str, str]:
    """Inverse of ``encode_cursor``; ``ValueError`` on anything else."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise ValueError("invalid cursor") from exc
    if not (isinstance(value, list) and len(value) == 2 and all(isinstance(v, str) and v for v in value)):
        raise ValueError("invalid cursor")
    return value[0], value[1]


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    return coerce_utc_lenient(ts)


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
              since: Optional[str] = None, limit: int = 50) -> dict[str, Any]:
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
        "truncated": False,
        "matched": len(rows),
        "totals": {"interactions": len(rows), **{k: outcomes.get(k, 0) for k in ("allowed", "blocked", "failed")}},
        "clients": client_list,
        "recent": rows[: max(1, min(limit, MAX_LIMIT))],
        "client_label_basis": "client_reported (the calling tool's own User-Agent); not verified identity",
    }


def _identity(row: dict[str, Any]) -> None:
    from shared.agents.name_registry import resolve_agent_name

    label = row.get("client_reported")
    names = resolve_agent_name(user_agent=None if label == UNREPORTED else label)
    row["identity"] = {
        "provider": names.provider.to_dict(),
        "product": names.product.to_dict(),
        "surface": names.surface.to_dict(),
        "relay": names.relay,
    }
    row["mapping_version"] = names.mapping_version


async def agent_activity(tenant_id: str, *, repo: Any = None, filters: Optional[dict[str, Optional[str]]] = None,
                         since: Optional[str] = None, limit: int = DEFAULT_LIMIT,
                         cursor: Optional[str] = None) -> dict[str, Any]:
    """One page of access interactions, newest first, continuing from ``cursor``.

    Reads batches until ``limit`` rows match the filters or ``MAX_SCAN`` rows
    were read, so a sparse filter still advances: the page may be empty while
    ``next_cursor`` is set. Rows older than ``since`` end the read.
    """
    if repo is None:
        from governance.security.repositories import SecurityAuditEventRepository
        repo = SecurityAuditEventRepository()
    filters = filters or {}
    limit = max(1, min(int(limit), MAX_LIMIT))
    since_dt = _parse(since)
    before = decode_cursor(cursor) if cursor else None
    matched: list[dict[str, Any]] = []
    scanned = 0
    last: Optional[tuple[str, str]] = None
    exhausted = False
    while len(matched) < limit and scanned < MAX_SCAN and not exhausted:
        requested = min(BATCH, MAX_SCAN - scanned)
        page = await repo.find_page_desc({"tenant_id": tenant_id, "event_type": EVENT_TYPE}, before=before,
                                         limit=requested)
        consumed = 0
        for record in page:
            consumed += 1
            scanned += 1
            last = (str(record.get("created_at") or ""), str(record.get("id") or ""))
            if since_dt is not None:
                occurred = _parse(record.get("created_at"))
                if occurred is None or occurred < since_dt:
                    exhausted = True
                    break
            if record.get("tenant_id") == tenant_id and _matches(_row(record), filters, None):
                matched.append(record)
                if len(matched) >= limit:
                    break
        if not exhausted and consumed == len(page) and len(page) < requested:
            exhausted = True  # the store has nothing past this page
        before = last
    out = summarize(matched, filters=filters, since=since, limit=limit)
    for row in out["recent"]:
        _identity(row)
    next_cursor = encode_cursor(*last) if (last is not None and not exhausted) else None
    out.update({
        "scanned": scanned,
        "next_cursor": next_cursor,
        "truncated": next_cursor is not None,
        "summary_scope": "page",
    })
    return out
