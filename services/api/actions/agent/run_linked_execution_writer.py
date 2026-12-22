"""Canonical run-linked AgentExecution writer for tenant agents (WO-08).

Workflow360 (and Execution360 for ``workflow_run`` subjects) project agent
steps, triggers, definition associations and failures only from canonical
``agent_executions`` rows that carry an exact ``workflow_run_id`` and exact AI
invocation IDs. No production path wrote such rows for tenant agents, so every
run-linked section read "no canonical Agent execution".

This writer records them from what a registered agent deployment already
reports, and only from exact references:

* the lifecycle events ``agent_execution_started`` / ``_succeeded`` /
  ``_failed`` / ``_aborted`` accepted from a server-validated, active agent
  deployment, carrying an explicit ``runId`` (the execution id) and
  ``workflowRunId``;
* the canonical Agent is the one the tenant admin explicitly bound to that
  deployment's source reference (``agent_deployment_identity_bindings``); an
  unbound or ambiguous deployment writes nothing;
* invocation links are AI execution facts of the same tenant and run whose
  ``action_id`` equals the execution id and whose ``agent_id`` is that canonical
  Agent; they are (re)linked when either side arrives;
* ``triggered_by_event_id`` is kept only when the caller's ``triggerEventId``
  resolves to exactly one tenant analytics event;
* the workflow definition link is a caller-reported ``workflowId`` (and optional
  ``workflowRevision``) checked against the registered definition revision in
  force at the execution's start, which must declare an agent step for that
  Agent.

* when the start event names the ``action`` and ``resource`` the run asks
  to perform (and optionally an ``amount``), AETHER evaluates its own
  delegation engine for that canonical Agent before the row is first written
  and records the decision in ``policy_log.delegation_check`` (allowed,
  matched grant and scope, reason, ``evaluated_at``) with the requested
  action in ``input_snapshot``. The decision is request-time evidence only; a
  later event never re-evaluates or replaces it.

Nothing is inferred from timing, names or amounts. A conflicting existing row
(other tenant, agent or run) is never overwritten. Failures never fail
ingestion.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.agent.run_linked_execution_writer")

LIFECYCLE_STATUS = {
    "agent_execution_started": "running",
    "agent_execution_succeeded": "succeeded",
    "agent_execution_failed": "failed",
    "agent_execution_aborted": "aborted",
}
_TERMINAL = {"succeeded", "failed", "aborted"}
_MAX_INVOCATIONS = 200


def _identifier(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 256 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    return value


def _instant(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


async def canonical_agent_for_deployment(tenant_id: str, deployment_id: str) -> Optional[str]:
    """The canonical Agent explicitly bound to this active deployment, if exactly one."""
    from actions.agent.deployments import get_deployment_repository
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    record = await get_deployment_repository().get_record(tenant_id, deployment_id)
    if not isinstance(record, dict) or record.get("tenant_id", tenant_id) != tenant_id:
        return None
    namespace = _identifier(str(record.get("agent_source_namespace") or "").lower())
    source_ref = _identifier(record.get("agent_id"))
    if namespace is None or source_ref is None:
        return None
    bindings = await AgentDeploymentIdentityBindingRepository().find_for_source(
        tenant_id, namespace, source_ref,
    )
    active = [
        row for row in bindings or []
        if isinstance(row, dict)
        and row.get("tenant_id") == tenant_id
        and row.get("source_namespace") == namespace
        and row.get("source_agent_ref") == source_ref
        and row.get("status") == "active"
        and row.get("binding_authority") == "tenant_admin_explicit"
    ]
    if len(active) != 1:
        return None
    return _identifier(active[0].get("canonical_agent_entity_id"))


async def _linked_invocation_ids(
    tenant_id: str, workflow_run_id: str, execution_id: str, agent_id: str,
) -> list[str]:
    from value.economic.ai_aggregation import list_facts

    # Filter to this execution and agent before bounding: a long run's later
    # steps must not lose their invocations to the run's first ones.
    facts = await list_facts(
        tenant_id, workflow_run_id=workflow_run_id, action_id=execution_id, agent_id=agent_id,
        limit=_MAX_INVOCATIONS + 1,
    )
    return sorted({
        fact["invocation_id"]
        for fact in facts[:_MAX_INVOCATIONS]
        if isinstance(fact, dict)
        and fact.get("tenant_id") == tenant_id
        and fact.get("workflow_run_id") == workflow_run_id
        and fact.get("action_id") == execution_id
        and fact.get("agent_id") == agent_id
        and _identifier(fact.get("invocation_id"))
    })


async def _verified_trigger_event(tenant_id: str, event_id: Optional[str]) -> Optional[str]:
    if event_id is None:
        return None
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    rows = await AnalyticsRepository(get_cache()).query_events(tenant_id, {"event_id": event_id}, limit=2)
    exact = [
        row for row in rows or []
        if isinstance(row, dict) and row.get("tenant_id") == tenant_id and row.get("event_id") == event_id
    ]
    return event_id if len(exact) == 1 and len(exact) == len(rows or []) else None


async def _definition_link(
    tenant_id: str, workflow_run_id: str, workflow_id: Optional[str], revision: Any,
    agent_id: str, started_at: datetime,
) -> Optional[dict[str, Any]]:
    """The caller-reported definition reference, checked as of the execution start."""
    if workflow_id is None:
        return None
    from intelligence.workflow.definitions import (
        WorkflowDefinitionRepository,
        WorkflowDefinitionRevision,
        workflow_definition_evidence,
    )

    read = await WorkflowDefinitionRepository().read_as_of(tenant_id, workflow_id, started_at)
    if not read.available or not read.complete or read.reason or len(read.rows) != 1:
        return None
    raw = read.rows[0]
    try:
        definition = WorkflowDefinitionRevision.model_validate(
            {key: raw[key] for key in WorkflowDefinitionRevision.model_fields if key in raw}
        )
    except Exception:  # noqa: BLE001 - a malformed definition links nothing
        return None
    reported_revision = revision if isinstance(revision, int) and not isinstance(revision, bool) else None
    evidence = workflow_definition_evidence(definition)
    record_id = getattr(definition, "record_id", None)
    digest = getattr(definition, "definition_digest", None)
    if (
        definition.tenant_id != tenant_id
        or definition.workflow_id != workflow_id
        or definition.status != "active"
        or (reported_revision is not None and definition.revision != reported_revision)
        or definition.created_at > started_at
        or (definition.effective_at is not None and definition.effective_at > started_at)
        or not any(step.kind == "agent" and step.agent_ref == agent_id for step in definition.steps)
        or evidence is None
        or not record_id
        or not digest
    ):
        return None
    return {
        "association_kind": "caller_reported_exact_definition_reference",
        "workflow_run_id": workflow_run_id,
        "workflow_id": workflow_id,
        "revision": definition.revision,
        "definition_record_id": record_id,
        "definition_digest": digest,
        "reference_checked_at": started_at.isoformat(),
        "definition_evidence_ref": evidence.model_dump(mode="json"),
    }


#: Conditional-write attempts before a contended execution update is skipped.
_WRITE_ATTEMPTS = 8


async def _delegation_check(
    tenant_id: str, agent_id: str, properties: dict[str, Any],
) -> Optional[tuple[dict[str, Any], dict[str, Any], Optional[str]]]:
    """Evaluate the delegation engine for the action a starting run requests.

    Returns ``(policy_log, input_snapshot, delegation_id)`` or ``None`` when
    the event names no exact action and resource, or the engine cannot answer
    (the decision then stays unknown rather than defaulting to a deny).
    """
    action = _identifier(properties.get("action"))
    resource = _identifier(properties.get("resource"))
    if action is None or resource is None:
        return None
    raw_amount = properties.get("amount")
    amount = _identifier(raw_amount) if isinstance(raw_amount, str) else None
    if raw_amount is not None and amount is None:
        return None
    try:
        from actions.delegation.engine import DelegationEngine
        from repositories.repos import DelegationRepository

        decision = await DelegationEngine(DelegationRepository()).evaluate(
            agent_id, action, resource, amount=amount, tenant_id=tenant_id,
        )
    except Exception as exc:  # noqa: BLE001 - authority stays unknown, ingestion continues
        logger.warning(f"run-linked delegation check failed: {type(exc).__name__}")
        metrics.increment("run_linked_execution_delegation_check_unavailable")
        return None
    snapshot: dict[str, Any] = {"action": action, "resource": resource}
    if amount is not None:
        snapshot["amount"] = amount
    policy_log = {
        "delegation_check": decision.to_dict(),
        "delegation_check_tenant_id": tenant_id,
    }
    return policy_log, snapshot, decision.delegation_id if decision.allowed else None


async def record_lifecycle_execution(event: dict[str, Any], row: dict[str, Any]) -> Optional[dict]:
    """Record or advance the canonical execution for one lifecycle event."""
    from repositories.repos import AgentExecutionRepository

    status = LIFECYCLE_STATUS.get(str(event.get("type") or ""))
    deployment = event.get("validated_agent_deployment") or {}
    properties = event.get("properties") or {}
    tenant_id = _identifier(row.get("tenant_id"))
    deployment_id = _identifier(deployment.get("deployment_id") or deployment.get("deploymentId"))
    execution_id = _identifier(properties.get("runId") or properties.get("run_id"))
    workflow_run_id = _identifier(properties.get("workflowRunId") or properties.get("workflow_run_id"))
    occurred = _instant(event.get("timestamp"))
    if (
        status is None or tenant_id is None or deployment_id is None or execution_id is None
        or workflow_run_id is None or occurred is None
        or row.get("run_correlation_source") != "run_id"
    ):
        return None
    agent_id = await canonical_agent_for_deployment(tenant_id, deployment_id)
    if agent_id is None:
        metrics.increment("run_linked_execution_skipped", labels={"reason": "agent_unbound"})
        return None

    repo = AgentExecutionRepository()
    event_status = status
    for _attempt in range(_WRITE_ATTEMPTS):
        status = event_status
        existing = await repo.find_by_id(execution_id)
        if isinstance(existing, dict) and (
            existing.get("tenant_id") != tenant_id
            or existing.get("agent_id") != agent_id
            or existing.get("workflow_run_id") not in (None, workflow_run_id)
        ):
            metrics.increment("run_linked_execution_skipped", labels={"reason": "existing_row_conflict"})
            return None
        stored = existing if isinstance(existing, dict) else None
        existing = stored or {}

        started_at = _instant(existing.get("started_at")) if existing else None
        if status == "running" or started_at is None:
            started_at = occurred if started_at is None or occurred < started_at else started_at
        current_status = existing.get("status")
        reported_status = event_status
        if current_status in _TERMINAL and status == "running":
            status = current_status  # an out-of-order start never reopens a finished run
        ended_at = occurred.isoformat() if status in _TERMINAL and status != current_status else existing.get("ended_at")

        trigger = existing.get("triggered_by_event_id") or await _verified_trigger_event(
            tenant_id, _identifier(properties.get("triggerEventId") or properties.get("trigger_event_id")),
        )
        # A definition link is checked as of the execution start. When a delayed
        # start moves ``started_at`` earlier, the cached link was checked at the
        # wrong instant (possibly against a later revision), so check it again.
        existing_link = existing.get("workflow_definition_link")
        if isinstance(existing_link, dict) and _instant(existing_link.get("reference_checked_at")) == started_at:
            link = existing_link
        else:
            link = await _definition_link(
                tenant_id, workflow_run_id,
                _identifier(properties.get("workflowId") or properties.get("workflow_id"))
                or (_identifier(existing_link.get("workflow_id")) if isinstance(existing_link, dict) else None),
                properties.get("workflowRevision") or properties.get("workflow_revision"),
                agent_id, started_at,
            )
        preserved = _preserved_evidence(existing)
        input_snapshot = existing.get("input_snapshot") or {}
        delegation_id = _identifier(row.get("delegation_id")) or existing.get("delegation_id")
        # The delegation decision is made once, before the row is first
        # written, so its evaluation time precedes the record's creation.
        checked = matched_grant = None
        if stored is None and reported_status == "running":
            checked = await _delegation_check(tenant_id, agent_id, properties)
            if checked is not None:
                preserved["policy_log"], input_snapshot, matched_grant = checked
                delegation_id = matched_grant or delegation_id
        error = None
        # Only the failure event itself carries failure evidence. A delayed start
        # after a failure keeps the reported reason and its source event, and a
        # repeated failure report keeps the first one.
        if reported_status == "failed" and current_status != "failed":
            error = {"reason_code": _identifier(properties.get("errorCode") or properties.get("error_code"))
                     or "agent_execution_failed_reported", "source_event_id": row.get("source_event_id")}
        record = await repo.record_if_unchanged(
            stored,
            execution_id=execution_id,
            agent_id=agent_id,
            tenant_id=tenant_id,
            delegation_id=delegation_id,
            triggered_by_event_id=trigger,
            status=status,
            started_at=started_at.isoformat(),
            ended_at=ended_at,
            error=error or existing.get("error"),
            output=existing.get("output"),
            input_snapshot=input_snapshot,
            workflow_run_id=workflow_run_id,
            workflow_run_invocation_ids=await _linked_invocation_ids(
                tenant_id, workflow_run_id, execution_id, agent_id,
            ),
            workflow_definition_link=link,
            initiating_principal_user_id=existing.get("initiating_principal_user_id"),
            **preserved,
        )
        if record is not None:
            metrics.increment("run_linked_execution_recorded", labels={"status": status})
            if trigger:
                # The agent episode its trigger event opened, linked exactly.
                from journeys.measurement.episodes.handoff_linker import link_execution_episodes

                await link_execution_episodes(tenant_id, record)
            if checked is not None and not matched_grant:
                # A denied request is observed risk on this execution (Risk360).
                from intelligence.risk360.assessment_producer import (
                    assess_execution_delegation_denial,
                )

                await assess_execution_delegation_denial(
                    tenant_id=tenant_id, execution=record,
                )
            return record
        # Another worker changed the execution since this read: re-read it
        # and recompute, so its status, end time and evidence are kept.
        metrics.increment("run_linked_execution_write_conflict")
    metrics.increment("run_linked_execution_skipped", labels={"reason": "write_contention"})
    return None


def _preserved_evidence(existing: dict[str, Any]) -> dict[str, Any]:
    """Approval, policy and reasoning evidence an execution row already carries.

    ``AgentExecutionRepository.record`` replaces the whole row and defaults any
    omitted field to empty, so a rewrite that only means to change status or
    invocation links must carry these through or it erases them.
    """
    association = existing.get("action_association")
    return {
        "reasoning": existing.get("reasoning") or "",
        "confidence": existing.get("confidence") or 0.0,
        "policy_log": existing.get("policy_log") or {},
        "approval_id": existing.get("approval_id"),
        "approval_decision_id": existing.get("approval_decision_id"),
        "action_association": association if isinstance(association, dict) else None,
    }


async def link_invocation_fact(fact: dict[str, Any]) -> Optional[dict]:
    """Attach a newly persisted AI invocation fact to its exact execution, if one exists."""
    from repositories.repos import AgentExecutionRepository

    tenant_id = _identifier(fact.get("tenant_id"))
    execution_id = _identifier(fact.get("action_id"))
    workflow_run_id = _identifier(fact.get("workflow_run_id"))
    agent_id = _identifier(fact.get("agent_id"))
    if tenant_id is None or execution_id is None or workflow_run_id is None or agent_id is None:
        return None
    repo = AgentExecutionRepository()
    for _attempt in range(_WRITE_ATTEMPTS):
        existing = await repo.find_by_id(execution_id)
        if (
            not isinstance(existing, dict)
            or existing.get("tenant_id") != tenant_id
            or existing.get("agent_id") != agent_id
            or existing.get("workflow_run_id") != workflow_run_id
        ):
            return None
        linked = await _linked_invocation_ids(tenant_id, workflow_run_id, execution_id, agent_id)
        if linked == list(existing.get("workflow_run_invocation_ids") or []):
            return existing
        record = await repo.record_if_unchanged(
            existing, execution_id=execution_id, agent_id=agent_id, tenant_id=tenant_id,
            delegation_id=existing.get("delegation_id"),
            triggered_by_event_id=existing.get("triggered_by_event_id"),
            status=existing.get("status") or "running",
            started_at=existing.get("started_at"), ended_at=existing.get("ended_at"),
            error=existing.get("error"), output=existing.get("output"),
            input_snapshot=existing.get("input_snapshot") or {},
            workflow_run_id=workflow_run_id, workflow_run_invocation_ids=linked,
            workflow_definition_link=existing.get("workflow_definition_link"),
            initiating_principal_user_id=existing.get("initiating_principal_user_id"),
            **_preserved_evidence(existing),
        )
        if record is not None:
            return record
        metrics.increment("run_linked_execution_write_conflict")
    metrics.increment("run_linked_execution_skipped", labels={"reason": "write_contention"})
    return None


TOOL_CALL_EVENTS = frozenset({"agent_tool_invocation_observed", "agent_tool_called"})


async def record_tool_call_edge(event: dict[str, Any], row: dict[str, Any]) -> Optional[str]:
    """One CALLED_TOOL edge for a tool call inside an existing run-linked execution.

    The edge runs from the canonical Agent vertex to the tenant Tool vertex and
    carries the exact execution id, call time and source event. It is written
    only when the deployment is bound to that Agent and the canonical execution
    with this ``runId`` already exists for the same tenant and Agent; it records
    an observed call, not completion, authorization or an external effect.
    """
    from shared.graph.edge_properties import build_edge_properties
    from shared.graph.mutation_gateway import get_mutation_gateway
    from shared.graph.mutation_intents import edge_intent, vertex_intent
    from repositories.repos import AgentExecutionRepository
    from shared.graph.graph import Edge, EdgeType, Vertex, VertexType

    if str(event.get("type") or "") not in TOOL_CALL_EVENTS:
        return None
    deployment = event.get("validated_agent_deployment") or {}
    properties = event.get("properties") or {}
    tenant_id = _identifier(row.get("tenant_id"))
    deployment_id = _identifier(deployment.get("deployment_id") or deployment.get("deploymentId"))
    execution_id = _identifier(properties.get("runId") or properties.get("run_id"))
    tool_id = _identifier(properties.get("toolName") or properties.get("tool_name"))
    source_event_id = _identifier(row.get("source_event_id"))
    called_at = _instant(event.get("timestamp"))
    if (
        tenant_id is None or deployment_id is None or execution_id is None or tool_id is None
        or source_event_id is None or called_at is None
        or row.get("run_correlation_source") != "run_id"
    ):
        return None
    agent_id = await canonical_agent_for_deployment(tenant_id, deployment_id)
    if agent_id is None:
        return None
    execution = await AgentExecutionRepository().find_by_id(execution_id)
    if (
        not isinstance(execution, dict)
        or execution.get("tenant_id") != tenant_id
        or execution.get("agent_id") != agent_id
        or not execution.get("workflow_run_id")
    ):
        return None
    tool_vertex_id = f"{tenant_id}:tool:{tool_id}"
    agent_vertex_id = f"{tenant_id}:agent:{agent_id}"
    gateway = get_mutation_gateway()
    await gateway.apply(vertex_intent(
        Vertex(vertex_type=VertexType.TOOL, vertex_id=tool_vertex_id,
               properties={"tenant_id": tenant_id, "tenantId": tenant_id, "tool_id": tool_id}),
        operation="node_created", tenant_id=tenant_id, actor_id="run_linked_execution_writer",
    ))
    props = build_edge_properties(
        tenant_id=tenant_id, edge_type=EdgeType.CALLED_TOOL,
        from_vertex_id=agent_vertex_id, to_vertex_id=tool_vertex_id,
        actor_kind="system", actor_id="run_linked_execution_writer",
        provenance="agent_deployment_lifecycle", valid_from=called_at.isoformat(),
        source_event_id=source_event_id, correlation_id=f"{execution_id}:{source_event_id}",
    )
    props.update({"tenantId": tenant_id, "execution_id": execution_id,
                  "called_at": called_at.isoformat(), "source_event_id": source_event_id})
    await gateway.apply(edge_intent(
        Edge(edge_type=EdgeType.CALLED_TOOL, from_vertex_id=agent_vertex_id,
             to_vertex_id=tool_vertex_id, properties=props),
        operation="edge_created", tenant_id=tenant_id, actor_id="run_linked_execution_writer",
        subject_kind="entity", subject_id=agent_id,
    ))
    metrics.increment("run_linked_tool_call_edge_recorded")
    return tool_vertex_id


__all__ = [
    "LIFECYCLE_STATUS",
    "TOOL_CALL_EVENTS",
    "canonical_agent_for_deployment",
    "link_invocation_fact",
    "record_lifecycle_execution",
    "record_tool_call_edge",
]
