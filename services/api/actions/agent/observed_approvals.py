"""Observed approval decisions for run-linked AgentExecutions.

Aether never approves anything (ADR-012: observation only). A tenant's own
server reports that a person resolved an approval for one exact execution, as
an ``approval_resolved`` event. This module records that report as an observed
decision and links it to the execution it names, so Workflow360 can show the
approval. An execution's outcome is never read as an approval.

The link is exact: the event must name the execution (``runId``), the approval
and the decision, the execution must already exist for the same tenant, and an
execution that already carries a different approval is left as it is. A
decision ID is reserved for one execution and approval with a conditional
write before any execution is linked, so concurrent reports reusing it for
different executions cannot both link.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.agent.observed_approvals")

OBSERVED_APPROVAL_EVENT = "approval_resolved"
OBSERVED_APPROVALS_STORE = "observed_approval_decisions"
EVIDENCE_BASIS = "source_reported_approval_decision"
_ACTIONS = frozenset({"approve", "reject", "escalate", "revoke"})
_WRITE_ATTEMPTS = 3


def _identifier(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 256 or any(ch.isspace() for ch in text):
        return None
    return text


def _instant(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.utcoffset() is None:
        return None
    return parsed.isoformat()


def _store():
    from shared.store import get_store

    return get_store(OBSERVED_APPROVALS_STORE)


def decision_key(tenant_id: str, decision_id: str) -> str:
    return f"{tenant_id}:{decision_id}"


async def get_observed_decision(tenant_id: str, decision_id: str) -> Optional[dict[str, Any]]:
    row = await _store().get(decision_key(tenant_id, decision_id))
    return row if isinstance(row, dict) and row.get("tenant_id") == tenant_id else None


async def _reserve_decision(
    tenant_id: str, decision_id: str, decision: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Atomically bind a decision ID to one execution and approval.

    The first report to write the key owns it; a concurrent or later report
    that reuses the decision ID for another execution or approval gets None
    and links nothing. A report for the same binding reuses the stored row.
    """
    store = _store()
    key = decision_key(tenant_id, decision_id)
    for _attempt in range(_WRITE_ATTEMPTS):
        try:
            current, token = await store.get_versioned(key)
        except NotImplementedError:
            # No conditional write on this backend: never risk a shared
            # decision key bound to two executions.
            metrics.increment("observed_approval_skipped", labels={"reason": "store_not_conditional"})
            return None
        if isinstance(current, dict) and current.get("tenant_id") == tenant_id:
            if (current.get("approval_id"), current.get("execution_id")) != (
                decision["approval_id"], decision["execution_id"],
            ):
                return None
            return current
        if await store.set_if_unchanged(key, decision, token):
            return decision
    return None


async def record_observed_approval(
    event: dict[str, Any], *, tenant_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Record one reported approval decision and link it to its exact execution."""
    from repositories.repos import AgentExecutionRepository

    if event.get("type") != OBSERVED_APPROVAL_EVENT:
        return None
    properties = event.get("properties") or {}
    tenant_id = _identifier(tenant_id)
    execution_id = _identifier(properties.get("runId") or properties.get("run_id"))
    approval_id = _identifier(properties.get("approvalId") or properties.get("approval_id"))
    decision_id = _identifier(properties.get("decisionId") or properties.get("decision_id"))
    decided_by = _identifier(properties.get("decidedBy") or properties.get("decided_by"))
    action = properties.get("decision") or properties.get("action")
    decided_at = _instant(properties.get("decidedAt") or properties.get("decided_at") or event.get("timestamp"))
    if (
        tenant_id is None or execution_id is None or approval_id is None or decision_id is None
        or decided_by is None or action not in _ACTIONS or decided_at is None
    ):
        metrics.increment("observed_approval_skipped", labels={"reason": "incomplete_reference"})
        return None

    repo = AgentExecutionRepository()
    for _attempt in range(_WRITE_ATTEMPTS):
        execution = await repo.find_by_id(execution_id)
        if not isinstance(execution, dict) or execution.get("tenant_id") != tenant_id:
            metrics.increment("observed_approval_skipped", labels={"reason": "execution_not_found"})
            return None
        linked = (execution.get("approval_id"), execution.get("approval_decision_id"))
        if linked not in ((None, None), (approval_id, decision_id)):
            metrics.increment("observed_approval_skipped", labels={"reason": "execution_links_other_approval"})
            return None
        decision = {
            "tenant_id": tenant_id,
            "decision_id": decision_id,
            "approval_id": approval_id,
            "execution_id": execution_id,
            "action": action,
            "decided_by": decided_by,
            "decided_at": decided_at,
            "source_event_id": _identifier(event.get("messageId") or event.get("id") or event.get("event_id")),
            "evidence_basis": EVIDENCE_BASIS,
        }
        reserved = await _reserve_decision(tenant_id, decision_id, decision)
        if reserved is None:
            metrics.increment("observed_approval_skipped", labels={"reason": "decision_id_conflict"})
            return None
        decision = reserved
        if linked == (approval_id, decision_id):
            return decision
        fields = {key: execution.get(key) for key in (
            "execution_id", "agent_id", "tenant_id", "delegation_id", "triggered_by_event_id", "status",
            "reasoning", "confidence", "policy_log", "input_snapshot", "output", "error", "started_at",
            "ended_at", "initiating_principal_user_id", "workflow_run_id", "workflow_run_invocation_ids",
            "workflow_definition_link", "action_association",
        )}
        fields["confidence"] = fields.get("confidence") or 0.0
        fields["reasoning"] = fields.get("reasoning") or ""
        record = await repo.record_if_unchanged(
            execution, **fields, approval_id=approval_id, approval_decision_id=decision_id,
        )
        if record is not None:
            metrics.increment("observed_approval_recorded", labels={"action": action})
            return decision
        metrics.increment("observed_approval_write_conflict")
    metrics.increment("observed_approval_skipped", labels={"reason": "write_contention"})
    return None
