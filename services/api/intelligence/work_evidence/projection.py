"""Work evidence in the Agent 360 and Execution 360 frames (WO-17, ADR-014).

Two bounded, tenant-scoped views attached under ``workEvidence`` to the
``interactions`` section (see :func:`attach`):

* **Agent 360** — the agent's recorded attempts on payment-exception cases,
  joined only where the attempt's ``agent_ref`` exactly equals one of the
  frame's references for that agent (its source agent id, as given and as
  ``agent:<id>``, and the canonical entity id identity resolution bound), with the case tool's review verdicts (observed verdicts outrank
  Aether annotations) and an acceptance tally. Never a score Aether made up.
* **Execution 360** (execution / workflow_run subject) — the attempts whose
  ``task_ref`` or ``trace_id`` is the run's id, so a run shows which case it
  worked and how the reviewer judged it.

Metadata only: artifacts appear as their digest. ``FEATURE_WORK_EVIDENCE`` off
→ ``disabled`` (nothing read); a failed read → ``unavailable``; a historical
window → ``unknown`` (attempts are current state, not bitemporal).
"""
from __future__ import annotations

import logging
from collections import Counter
from typing import Any, Optional

from .contracts import instant_key

logger = logging.getLogger("aether.work_evidence.projection")

MAX_ATTEMPTS = 200
# Rows read per reference before sorting; the store cannot order by started_at,
# so the newest MAX_ATTEMPTS are chosen from at most this many.
SCAN_LIMIT = 5000
KEY = "workEvidence"
CASE_ROUTE = "/v1/work-evidence/cases/{case_id}/evidence"
_LIFTABLE = frozenset({"empty", "missing", "unknown"})
_SHOWN = frozenset({"available", "degraded"})


def _enabled() -> bool:
    from config.settings import settings

    return bool(settings.work_evidence.enabled)


def _state(state: str, reason: str) -> dict[str, Any]:
    return {"state": state, "reason": reason, "attempts": [], "evidenceRefs": []}


def _latest_verdicts(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per attempt: the newest observed case-tool verdict, else the newest annotation."""
    best: dict[str, dict[str, Any]] = {}
    for v in rows:
        current = best.get(v["attempt_id"])
        rank = (v.get("source") == "case_tool", instant_key(v.get("at")), v.get("verdict_id") or "")
        if current is None or rank > (current.get("source") == "case_tool", instant_key(current.get("at")),
                                      current.get("verdict_id") or ""):
            best[v["attempt_id"]] = v
    return best


async def _view(tenant_id: str, attempts: list[dict[str, Any]], verdict_repo: Any, *,
                scan_capped: bool = False) -> dict[str, Any]:
    ordered = sorted(attempts, key=lambda a: (instant_key(a.get("started_at")), a.get("attempt_id") or ""),
                     reverse=True)
    attempts = ordered[:MAX_ATTEMPTS]
    if not attempts:
        return _state("empty", "no recorded attempts")
    verdicts: list[dict[str, Any]] = []
    for case_id in sorted({a["case_id"] for a in attempts}):
        verdicts.extend(await verdict_repo.list_all(tenant_id, case_id=case_id))
    latest = _latest_verdicts([v for v in verdicts if v.get("attempt_id")])
    rows, tally = [], Counter()
    for a in attempts:
        v = latest.get(a["attempt_id"])
        tally[v["verdict"] if v else "unreviewed"] += 1
        rows.append({"attemptId": a["attempt_id"], "caseId": a["case_id"], "caseRevision": a.get("case_revision"),
                     "agentRef": a.get("agent_ref"), "state": a.get("state"), "startedAt": a.get("started_at"),
                     "finishedAt": a.get("finished_at"), "actions": len(a.get("actions") or []),
                     "artifactDigest": a.get("artifact_digest"),
                     "verdict": ({"verdict": v["verdict"], "source": v.get("source"), "at": v.get("at")}
                                 if v else None),
                     "caseEvidence": CASE_ROUTE.format(case_id=a["case_id"])})
    reviewed = sum(n for k, n in tally.items() if k != "unreviewed")
    return {"state": "available", "attempts": rows, "tally": dict(sorted(tally.items())),
            "acceptedShare": round(tally["accepted"] / reviewed, 4) if reviewed else None,
            "truncated": len(ordered) > MAX_ATTEMPTS or scan_capped,
            "scanCapped": scan_capped,
            "evidenceRefs": [{"id": r["attemptId"], "type": "record", "source": "work_evidence_attempts",
                              "observedAt": r["startedAt"]} for r in rows[:25]]}


def agent_refs(*ids: Optional[str]) -> list[str]:
    """Every exact reference an attempt may carry for one agent: each id as given and as ``agent:<id>``."""
    refs: list[str] = []
    for value in ids:
        if not value:
            continue
        for candidate in (value, value if value.startswith("agent:") else f"agent:{value}"):
            if candidate not in refs:
                refs.append(candidate)
    return refs


async def agent_view(tenant_id: str, agent_id: Any, *, historical: bool = False,
                     attempts: Any = None, verdicts: Any = None) -> dict[str, Any]:
    """``agent_id`` is one reference or several (see :func:`agent_refs`); matched exactly, never fuzzily."""
    if not _enabled():
        return _state("disabled", "FEATURE_WORK_EVIDENCE is off; nothing was read")
    if historical:
        return _state("unknown", "work attempts are current state; no historical window")
    refs = [agent_id] if isinstance(agent_id, str) else [r for r in (agent_id or []) if r]
    if not refs:
        return _state("unknown", "agent identity unresolved; work attempts were not read")
    try:
        from .store import AttemptRepository, VerdictRepository

        repo, vrepo = attempts or AttemptRepository(), verdicts or VerdictRepository()
        seen: dict[str, dict[str, Any]] = {}
        capped = False
        for ref in refs:
            rows = await repo.list(tenant_id, agent_ref=ref, limit=SCAN_LIMIT)
            capped = capped or len(rows) >= SCAN_LIMIT
            for row in rows:
                seen[row["attempt_id"]] = row
        return await _view(tenant_id, list(seen.values()), vrepo, scan_capped=capped)
    except Exception as exc:  # a failed read is unavailable, never empty
        logger.warning("work_evidence_projection_read_failed: %s", type(exc).__name__)
        return _state("unavailable", f"read_failed:{type(exc).__name__}")


async def run_view(tenant_id: str, run_id: str, *, attempts: Any = None, verdicts: Any = None) -> dict[str, Any]:
    if not _enabled():
        return _state("disabled", "FEATURE_WORK_EVIDENCE is off; nothing was read")
    try:
        from .store import AttemptRepository, VerdictRepository

        repo, vrepo = attempts or AttemptRepository(), verdicts or VerdictRepository()
        seen: dict[str, dict[str, Any]] = {}
        capped = False
        for field in ("task_ref", "trace_id"):
            rows = await repo.list(tenant_id, limit=SCAN_LIMIT, **{field: run_id})
            capped = capped or len(rows) >= SCAN_LIMIT
            for row in rows:
                seen[row["attempt_id"]] = row
        return await _view(tenant_id, list(seen.values()), vrepo, scan_capped=capped)
    except Exception as exc:
        logger.warning("work_evidence_projection_read_failed: %s", type(exc).__name__)
        return _state("unavailable", f"read_failed:{type(exc).__name__}")


WORK_EVIDENCE_CAPABILITY = "work_evidence"


def work_evidence_authorized(context: Any, tenant_id: str, projection_id: str, subject: Any) -> bool:
    """True when the frame carries a server-derived ``work_evidence`` read decision for
    exactly this tenant, projection and subject (``analytics`` parity with the REST reads)."""
    return any(
        auth.capabilityKey == WORK_EVIDENCE_CAPABILITY
        and auth.policyState == "allowed"
        and auth.tenantId == tenant_id
        and auth.targetProjectionId == projection_id
        and auth.sourceSubject.kind == subject.kind
        and auth.sourceSubject.id == subject.id
        for auth in getattr(context, "experience360ReadAuthorizations", None) or ()
    )


def not_authorized() -> dict[str, Any]:
    if not _enabled():
        return _state("disabled", "FEATURE_WORK_EVIDENCE is off; nothing was read")
    return _state("suppressed", "work evidence requires the analytics permission; it was not read")


def attach(sections: list[Any], view: dict[str, Any], *, section_id: str = "interactions") -> None:
    """Add ``view`` under ``workEvidence``; lift an empty/missing/unknown section only when the view cites evidence."""
    from shared.intelligence_projections.contracts import ProjectionSection

    shown = view.get("state") in _SHOWN and bool(view.get("evidenceRefs"))
    found: Optional[Any] = None
    for section in sections:
        if getattr(section, "id", None) != section_id:
            continue
        found = section
        if section.content is None:
            section.content = {}
        if isinstance(section.content, dict):
            section.content[KEY] = view
            if shown and section.state in _LIFTABLE:
                section.state = view["state"]
    if found is None and shown:
        sections.append(ProjectionSection(id=section_id, state=view["state"], title="Work evidence",
                                          content={KEY: view}))


__all__ = ["WORK_EVIDENCE_CAPABILITY", "agent_refs", "agent_view", "attach", "not_authorized", "run_view",
           "work_evidence_authorized"]
