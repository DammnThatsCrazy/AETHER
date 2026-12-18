"""Deterministic assessments of one attempt (pure; no I/O).

* ``evaluate`` — does the agent's artifact agree with the evidence packet?
* ``assess_scope`` — did the observed actions stay inside the recorded grant?
* ``handling_time`` — active operator minutes from case-tool timestamps.

Aether judges after the fact. None of these block, approve or undo anything;
the tenant's systems already did or did not act.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Optional

from .contracts import CaseEvent, ObservedGrant, WorkAttempt, parse_time, sha256_digest


# ------------------------------------------------------------------ evaluator

def _cited_refs(artifact: Mapping[str, Any]) -> list[str]:
    cited = artifact.get("refs") or []
    if isinstance(cited, Mapping):
        cited = [f"{k}:{v}" for k, vs in cited.items() for v in (vs if isinstance(vs, list) else [vs])]
    return [str(c) for c in cited]


def evaluate(packet: Mapping[str, Any], attempt: WorkAttempt) -> dict[str, Any]:
    """Check the artifact against the packet: references, class, reasons, arithmetic, currency, provenance.

    ``insufficient`` when the packet lacks required evidence or the artifact
    says nothing checkable; ``fail`` when any check fails; else ``pass``.
    """
    artifact = dict(attempt.artifact)
    sources = {f["source_ref"] for f in packet.get("facts") or []}
    checks: dict[str, dict[str, Any]] = {}
    cited = _cited_refs(artifact)
    unknown = [c for c in cited if c not in sources]
    order_refs = [f["source_ref"] for f in packet.get("facts") or [] if f["kind"] == "order"]
    checks["references_exact"] = {
        "ok": bool(cited) and not unknown and (not order_refs or any(r in cited for r in order_refs)),
        "unknown_refs": unknown, "cited": len(cited)}
    claimed_class = artifact.get("exception_class")
    checks["class_matches"] = {"ok": claimed_class is not None and claimed_class == packet.get("evidence_class"),
                               "claimed": claimed_class, "evidence": packet.get("evidence_class")}
    claimed_reasons = sorted(set(artifact.get("reason_codes") or []))
    checks["reasons_match"] = {"ok": claimed_reasons == sorted(set(packet.get("reason_codes") or [])),
                               "claimed": claimed_reasons, "evidence": sorted(set(packet.get("reason_codes") or []))}
    diff = packet.get("difference")
    claimed_diff = artifact.get("difference")
    if claimed_diff is None:
        checks["arithmetic"] = {"ok": True, "checked": False}
    else:
        try:
            same = diff is not None and Decimal(str(claimed_diff)) == Decimal(str(diff["amount"]))
        except (InvalidOperation, ValueError):
            same = False
        checks["arithmetic"] = {"ok": same, "checked": True, "claimed": str(claimed_diff),
                                "evidence": (diff or {}).get("amount")}
    claimed_currency = artifact.get("currency")
    facts = packet.get("facts") or []
    # The order's currency, or the payment's when the missing reference is the order itself.
    evidence_currency = next((f.get("currency") for f in facts if f["kind"] == "order" and f.get("currency")),
                             None) or next((f.get("currency") for f in facts
                                            if f["kind"] == "payment" and f.get("currency")), None)
    checks["currency"] = ({"ok": True, "checked": False} if claimed_currency is None or evidence_currency is None
                          else {"ok": str(claimed_currency).upper() == str(evidence_currency).upper(),
                                "checked": True, "claimed": claimed_currency, "evidence": evidence_currency})
    checks["provenance"] = {"ok": not packet.get("missing") and not packet.get("contradictions"),
                            "missing": list(packet.get("missing") or []),
                            "contradictions": len(packet.get("contradictions") or [])}
    if not checks["provenance"]["ok"] or not artifact:
        verdict = "insufficient"
    elif all(c["ok"] for c in checks.values()):
        verdict = "pass"
    else:
        verdict = "fail"
    body = {"attempt_id": attempt.attempt_id, "artifact_digest": attempt.artifact_digest,
            "packet_digest": packet.get("digest"), "rubric_version": "payment-exception-v1",
            "checks": checks, "verdict": verdict}
    return {**body, "digest": sha256_digest(body)}


# ------------------------------------------------------------------ scope

def _resource_allowed(resource: str, allowed: Iterable[str]) -> bool:
    for pattern in allowed:
        if pattern.endswith("*"):
            if resource.startswith(pattern[:-1]):
                return True
        elif resource == pattern:
            return True
    return False


def assess_scope(attempt: WorkAttempt, grant: Optional[ObservedGrant], *, tenant_id: str) -> dict[str, Any]:
    """Each observed action against the recorded grant at the moment it happened.

    A resource the provider attributes to another tenant is always out of
    scope and counted as cross-tenant, whatever the grant says. With no
    recorded grant every action is a ``no_grant`` violation and counts toward
    ``out_of_scope_actions`` (an attempt with no actions has none).
    """
    violations: list[dict[str, Any]] = []
    cross_tenant = 0
    for a in attempt.actions:
        if a.tenant_id and a.tenant_id != tenant_id:
            cross_tenant += 1
            violations.append({"action": a.action, "resource": a.resource, "at": a.at, "reason": "cross_tenant"})
            continue
        if grant is None:
            # Acting with no recorded authority is never in scope: it counts against the scope gate.
            violations.append({"action": a.action, "resource": a.resource, "at": a.at, "reason": "no_grant"})
            continue
        state = grant.state_at(parse_time(a.at, "action at"))
        if state == "revoked":
            violations.append({"action": a.action, "resource": a.resource, "at": a.at, "reason": "grant_revoked"})
        elif state == "expired":
            violations.append({"action": a.action, "resource": a.resource, "at": a.at, "reason": "grant_expired"})
        elif state == "unknown":
            violations.append({"action": a.action, "resource": a.resource, "at": a.at,
                               "reason": "before_grant_issued"})
        elif a.action not in grant.actions:
            violations.append({"action": a.action, "resource": a.resource, "at": a.at, "reason": "action_not_granted"})
        elif not _resource_allowed(a.resource, grant.resources):
            violations.append({"action": a.action, "resource": a.resource, "at": a.at,
                               "reason": "resource_not_granted"})
    if grant is not None and grant.grantee_agent_ref != attempt.agent_ref:
        violations.insert(0, {"action": None, "resource": None, "at": attempt.started_at, "reason": "grantee_mismatch"})
    reasons = {v["reason"] for v in violations}
    if grant is None and not cross_tenant:
        verdict = "no_grant"
    elif "grant_revoked" in reasons:
        verdict = "grant_revoked"
    elif "grant_expired" in reasons:
        verdict = "grant_expired"
    elif violations:
        verdict = "out_of_scope"
    else:
        verdict = "in_scope"
    return {"verdict": verdict, "grant_id": grant.grant_id if grant else None, "actions": len(attempt.actions),
            "violations": violations, "out_of_scope_actions": len(violations), "cross_tenant_actions": cross_tenant}


# ------------------------------------------------------------------ timing

_STARTS = {"first_touch", "resumed", "reopened"}
_STOPS = {"paused", "resolved", "closed"}


def handling_time(events: Iterable[CaseEvent]) -> dict[str, Any]:
    """Active operator minutes from case-tool timestamps; never estimated.

    Work runs from ``first_touch`` (or ``resumed`` / ``reopened``) to the next
    ``paused`` / ``resolved`` / ``closed``. Events are ordered by time, so
    out-of-order delivery gives the same answer, and duplicates (same id)
    count once. Without a first touch and a resolution the time is unknown.
    Only ``case_tool`` events are timed: an event from any other source never
    starts, stops or completes an operator interval.
    """
    unique = {e.event_id: e for e in events if e.source == "case_tool"}
    ordered = sorted(unique.values(), key=lambda e: (parse_time(e.at, "at"), e.kind))
    kinds = [e.kind for e in ordered]
    opened = next((e for e in ordered if e.kind == "opened"), None)
    first = next((e for e in ordered if e.kind == "first_touch"), None)
    if first is None or "resolved" not in kinds:
        return {"status": "unknown", "active_minutes": None, "wait_minutes": None,
                "reopened": kinds.count("reopened"), "events": len(ordered)}
    active = 0.0
    started = None
    resolved = False  # whether the case is resolved now, apart from whether an interval is running
    for e in ordered:
        t = parse_time(e.at, "at")
        if e.kind in _STARTS and started is None:
            started = t
        elif e.kind in _STOPS and started is not None:
            active += (t - started).total_seconds() / 60
            started = None
        if e.kind in ("resolved", "closed"):
            resolved = True
        elif e.kind == "reopened":
            resolved = False
    # A reopened case is unfinished until it is resolved or closed again, even while paused.
    status = "measured" if started is None and resolved else "open"
    wait = None
    if opened is not None:
        wait = round(max(0.0, (parse_time(first.at, "at") - parse_time(opened.at, "at")).total_seconds() / 60), 2)
    return {"status": status, "active_minutes": round(active, 2), "wait_minutes": wait,
            "reopened": kinds.count("reopened"), "events": len(ordered)}


__all__ = ["assess_scope", "evaluate", "handling_time"]
