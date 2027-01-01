"""Kyber lineage fleet observability and investigation workflow (WO-10).

**Fleet.** Every reconcile records the tenant's latest lineage status in
``agent_lineage_fleet_status`` (one row per tenant: mode, as-of, facts read and
applied, restatements, fan-out signals, the engine's stats, run count, last
failure). ``fleet_status`` reads them for operators: tenants whose last
reconcile failed first, then the most restated.

**Investigations.** An operator opens an investigation on a tenant principal: the
current investigation read is frozen into the case (counts, clusters, risk) and
each cluster becomes a hypothesis of common control, ``inferred``. A reviewer
then concludes each hypothesis:

* ``dismissed`` or ``needs_more_evidence``: recorded as given;
* ``confirmed_common_control``: needs at least one evidence reference and is
  recorded as ``reviewer_asserted`` with the reviewer and time.

A conclusion never changes the lineage projection: the attribution class of an
agent stays what the engine derived, so an inferred relationship can never
silently become verified control. The case closes when every hypothesis has a
conclusion.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS

CONCLUSIONS = ("dismissed", "needs_more_evidence", "confirmed_common_control")
MAX_HYPOTHESES = 25
_STATUS_KEYS = ("mode", "as_of", "facts_read", "facts_applied", "restatements",
                "fanout_signals_published", "checkpointed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LineageFleetStatusRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("agent_lineage_fleet_status")


class LineageInvestigationRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("agent_lineage_investigations")


async def record_reconcile(tenant_id: str, result: Optional[dict[str, Any]] = None, *,
                           error: Optional[str] = None, repo: Any = None) -> dict[str, Any]:
    """Keep the tenant's latest reconcile outcome (success or failure)."""
    repo = repo or LineageFleetStatusRepository()
    existing = await repo.find_by_id(tenant_id) or {}
    row = {
        "tenant_id": tenant_id,
        "reconciled_at": _now(),
        "runs": int(existing.get("runs") or 0) + 1,
        "last_ok": error is None,
        "last_error": error,
        "consecutive_failures": 0 if error is None else int(existing.get("consecutive_failures") or 0) + 1,
    }
    if result:
        row.update({k: result.get(k) for k in _STATUS_KEYS})
        row["stats"] = {k: v for k, v in result.items()
                        if k not in _STATUS_KEYS and k not in ("tenant_id", "automated_labels")
                        and isinstance(v, (int, float))}
    elif existing:  # a failure keeps the last good figures, marked by last_ok
        row.update({k: existing.get(k) for k in (*_STATUS_KEYS, "stats") if k in existing})
    await (repo.update(tenant_id, row) if existing else repo.insert(tenant_id, row))
    return row


async def fleet_status(*, limit: int = 500, repo: Any = None) -> dict[str, Any]:
    rows = [r for r in await (repo or LineageFleetStatusRepository()).find_many(limit=limit) if r.get("tenant_id")]
    rows.sort(key=lambda r: (bool(r.get("last_ok", True)), -int(r.get("restatements") or 0), r["tenant_id"]))
    return {
        "tenants": rows,
        "totals": {
            "tenants": len(rows),
            "failing": sum(1 for r in rows if r.get("last_ok") is False),
            "facts_applied": sum(int(r.get("facts_applied") or 0) for r in rows),
            "restatements": sum(int(r.get("restatements") or 0) for r in rows),
        },
    }


def _hypotheses(investigation: dict[str, Any]) -> list[dict[str, Any]]:
    clusters = (investigation.get("clusters") or {}).get("items") or []
    out = []
    for cluster in clusters[:MAX_HYPOTHESES]:
        cid = str(cluster.get("cluster_id") or cluster.get("id") or f"cluster-{len(out)}")
        out.append({
            "hypothesis_id": f"h-{cid}",
            "kind": "common_control",
            "cluster_id": cid,
            "basis": {k: cluster.get(k) for k in ("kind", "label", "member_count", "active_count",
                                                   "risk_flagged_count", "bases", "attribution_class",
                                                   "implies_common_control", "sample_agent_ids") if k in cluster},
            # What the engine derived, unchanged by any conclusion.
            "state": "verified" if cluster.get("implies_common_control") else "inferred",
            "conclusion": None,
        })
    return out


async def open_investigation(tenant_id: str, principal_id: str, *, operator: str, service: Any,
                             repo: Any = None) -> dict[str, Any]:
    read = await service.investigation(tenant_id, principal_id)
    case_id = f"lininv_{uuid.uuid4().hex[:16]}"
    case = {
        "id": case_id, "tenant_id": tenant_id, "principal_entity_id": principal_id,
        "opened_by": operator, "opened_at": _now(), "status": "open",
        "snapshot": {"summary": read.get("summary"), "linkage": read.get("linkage"),
                     "risk": read.get("risk"),
                     "cluster_count": len((read.get("clusters") or {}).get("items") or [])},
        "hypotheses": _hypotheses(read),
    }
    if not case["hypotheses"]:
        case["status"] = "closed"
        case["closed_reason"] = "no_cluster_to_investigate"
    await (repo or LineageInvestigationRepository()).insert(case_id, case)
    return case


class InvestigationError(ValueError):
    pass


async def conclude(tenant_id: str, case_id: str, hypothesis_id: str, *, conclusion: str,
                   reviewer: str, evidence_refs: Optional[list[str]] = None, note: str = "",
                   repo: Any = None) -> dict[str, Any]:
    repo = repo or LineageInvestigationRepository()
    case = await repo.find_by_id(case_id)
    if not case or case.get("tenant_id") != tenant_id:
        raise LookupError("investigation not found")
    if case.get("status") == "closed":
        raise InvestigationError("investigation is closed")
    if conclusion not in CONCLUSIONS:
        raise InvestigationError(f"conclusion must be one of {list(CONCLUSIONS)}")
    refs = [str(r) for r in (evidence_refs or []) if str(r).strip()]
    if conclusion == "confirmed_common_control" and not refs:
        raise InvestigationError("confirming common control needs at least one evidence reference")
    target = next((h for h in case["hypotheses"] if h["hypothesis_id"] == hypothesis_id), None)
    if target is None:
        raise LookupError("hypothesis not found")
    target["conclusion"] = {
        "conclusion": conclusion, "reviewer": reviewer, "concluded_at": _now(),
        "evidence_refs": refs, "note": note[:2000],
        "claim_state": "reviewer_asserted" if conclusion == "confirmed_common_control" else "reviewed",
        "projection_changed": False,
    }
    if all(h.get("conclusion") for h in case["hypotheses"]):
        case["status"] = "closed"
        case["closed_at"] = _now()
    await repo.update(case_id, case)
    return case


async def list_investigations(tenant_id: str, *, repo: Any = None, limit: int = 100) -> list[dict[str, Any]]:
    rows = await (repo or LineageInvestigationRepository()).find_many(filters={"tenant_id": tenant_id}, limit=limit)
    return sorted((r for r in rows if r.get("tenant_id") == tenant_id),
                  key=lambda r: r.get("opened_at") or "", reverse=True)


async def get_investigation(tenant_id: str, case_id: str, *, repo: Any = None) -> Optional[dict[str, Any]]:
    case = await (repo or LineageInvestigationRepository()).find_by_id(case_id)
    return case if case and case.get("tenant_id") == tenant_id else None


async def erase_investigations(tenant_id: str, refs: Any, *, repo: Any = None) -> int:
    """DSR: delete cases about an erased principal or naming an erased agent."""
    wanted = {str(r) for r in (refs or []) if r}
    if not wanted:
        return 0
    repo = repo or LineageInvestigationRepository()
    deleted = 0
    for case in await repo.find_many(filters={"tenant_id": tenant_id}, limit=ALL_ROWS):
        if case.get("tenant_id") != tenant_id:
            continue
        named = {case.get("principal_entity_id")} | {
            str(a) for h in case.get("hypotheses") or [] for a in (h.get("basis") or {}).get("sample_agent_ids") or []}
        if named & wanted:
            await repo.delete(case["id"])
            deleted += 1
    return deleted


__all__ = [
    "CONCLUSIONS", "InvestigationError", "LineageFleetStatusRepository", "LineageInvestigationRepository",
    "conclude", "erase_investigations", "fleet_status", "get_investigation", "list_investigations", "open_investigation",
    "record_reconcile",
]
