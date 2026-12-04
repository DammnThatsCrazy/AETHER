"""Run-linked AgentExecution writer (WO-08): exact references only."""

from __future__ import annotations

from typing import Any

import pytest

import actions.agent.run_linked_execution_writer as writer
import repositories.repos as repos_module

TENANT = "tenant-a"
AGENT = "agent-entity-a"


class FakeExecutions:
    rows: dict[str, dict[str, Any]] = {}

    async def find_by_id(self, execution_id: str):
        return self.rows.get(execution_id)

    async def record(self, **kwargs: Any):
        row = dict(kwargs)
        self.rows[kwargs["execution_id"]] = row
        return row

    async def record_if_unchanged(self, existing, **kwargs: Any):
        # Conditional like the repository: the stored row must still be the one read.
        if self.rows.get(kwargs["execution_id"]) is not existing:
            return None
        return await self.record(**kwargs)


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch):
    FakeExecutions.rows = {}
    monkeypatch.setattr(repos_module, "AgentExecutionRepository", FakeExecutions)
    state: dict[str, Any] = {"agent": AGENT, "invocations": ["inv-1"], "trigger": None, "link": None}

    async def agent_for(tenant_id, deployment_id):
        return state["agent"]

    async def invocations(tenant_id, run_id, execution_id, agent_id):
        return list(state["invocations"])

    async def trigger(tenant_id, event_id):
        return state["trigger"] if event_id else None

    async def link(*args, **kwargs):
        return state["link"]

    monkeypatch.setattr(writer, "canonical_agent_for_deployment", agent_for)
    monkeypatch.setattr(writer, "_linked_invocation_ids", invocations)
    monkeypatch.setattr(writer, "_verified_trigger_event", trigger)
    monkeypatch.setattr(writer, "_definition_link", link)
    return state


def _event(event_type: str, at: str, **properties: Any) -> dict[str, Any]:
    props = {"runId": "run-1", "workflowRunId": "wf-run-1", **properties}
    return {
        "type": event_type,
        "timestamp": at,
        "properties": props,
        "validated_agent_deployment": {"deployment_id": "dep-1"},
    }


def _row(**extra: Any) -> dict[str, Any]:
    return {"tenant_id": TENANT, "run_correlation_source": "run_id", "source_event_id": "evt-1", **extra}


@pytest.mark.asyncio
async def test_lifecycle_records_run_linked_execution_for_bound_agent(fakes) -> None:
    fakes["trigger"] = "trigger-1"
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z", triggerEventId="trigger-1"), _row(),
    )
    assert record["agent_id"] == AGENT
    assert record["workflow_run_id"] == "wf-run-1"
    assert record["workflow_run_invocation_ids"] == ["inv-1"]
    assert record["triggered_by_event_id"] == "trigger-1"
    assert record["status"] == "running"

    done = await writer.record_lifecycle_execution(
        _event("agent_execution_succeeded", "2026-01-01T00:00:05Z"), _row(),
    )
    assert done["status"] == "succeeded"
    assert done["started_at"].startswith("2026-01-01T00:00:01")
    assert done["ended_at"].startswith("2026-01-01T00:00:05")

    # An out-of-order start never reopens a finished execution.
    late = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:02Z"), _row(),
    )
    assert late["status"] == "succeeded"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "event,row",
    [
        (_event("agent_execution_started", "2026-01-01T00:00:01Z", workflowRunId=None), _row()),
        (_event("agent_execution_started", "2026-01-01T00:00:01Z", runId=None), _row()),
        (_event("agent_execution_started", "2026-01-01T00:00:01Z"), _row(run_correlation_source="heuristic")),
        ({**_event("agent_execution_started", "2026-01-01T00:00:01Z"), "validated_agent_deployment": {}}, _row()),
        (_event("agent_execution_started", "not-a-time"), _row()),
        (_event("agent_heartbeat", "2026-01-01T00:00:01Z"), _row()),
    ],
)
async def test_lifecycle_requires_exact_references(fakes, event, row) -> None:
    assert await writer.record_lifecycle_execution(event, row) is None
    assert FakeExecutions.rows == {}


@pytest.mark.asyncio
async def test_lifecycle_writes_nothing_for_unbound_deployment(fakes) -> None:
    fakes["agent"] = None
    assert await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z"), _row(),
    ) is None
    assert FakeExecutions.rows == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "existing",
    [
        {"tenant_id": "tenant-b", "agent_id": AGENT, "workflow_run_id": "wf-run-1"},
        {"tenant_id": TENANT, "agent_id": "agent-other", "workflow_run_id": "wf-run-1"},
        {"tenant_id": TENANT, "agent_id": AGENT, "workflow_run_id": "wf-run-other"},
    ],
)
async def test_lifecycle_never_overwrites_conflicting_row(fakes, existing) -> None:
    FakeExecutions.rows = {"run-1": dict(existing)}
    assert await writer.record_lifecycle_execution(
        _event("agent_execution_succeeded", "2026-01-01T00:00:05Z"), _row(),
    ) is None
    assert FakeExecutions.rows["run-1"] == existing


@pytest.mark.asyncio
async def test_unverified_trigger_and_definition_are_not_recorded(fakes) -> None:
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z", triggerEventId="nope", workflowId="wf"),
        _row(),
    )
    assert record["triggered_by_event_id"] is None
    assert record["workflow_definition_link"] is None


@pytest.mark.asyncio
async def test_invocation_fact_links_only_to_matching_execution(fakes) -> None:
    FakeExecutions.rows = {"run-1": {
        "execution_id": "run-1", "tenant_id": TENANT, "agent_id": AGENT,
        "workflow_run_id": "wf-run-1", "workflow_run_invocation_ids": [], "status": "running",
        "started_at": "2026-01-01T00:00:01+00:00",
    }}
    fact = {"tenant_id": TENANT, "action_id": "run-1", "workflow_run_id": "wf-run-1", "agent_id": AGENT}
    linked = await writer.link_invocation_fact(fact)
    assert linked["workflow_run_invocation_ids"] == ["inv-1"]

    assert await writer.link_invocation_fact({**fact, "agent_id": "agent-other"}) is None
    assert await writer.link_invocation_fact({**fact, "tenant_id": "tenant-b"}) is None
    assert await writer.link_invocation_fact({**fact, "workflow_run_id": "wf-run-other"}) is None
    assert await writer.link_invocation_fact({**fact, "action_id": "run-missing"}) is None


@pytest.mark.asyncio
async def test_canonical_agent_requires_one_explicit_active_binding(monkeypatch) -> None:
    import actions.agent.deployments as deployments
    import actions.agent_marketplace.identity_binding as binding_module

    class Deployments:
        async def get_record(self, tenant_id, deployment_id):
            return {"tenant_id": TENANT, "agent_source_namespace": "Local", "agent_id": "src-1"}

    bindings: list[dict[str, Any]] = []

    class Bindings:
        async def find_for_source(self, tenant_id, namespace, source_ref):
            return bindings

    monkeypatch.setattr(deployments, "get_deployment_repository", lambda: Deployments())
    monkeypatch.setattr(binding_module, "AgentDeploymentIdentityBindingRepository", Bindings)
    good = {
        "tenant_id": TENANT, "source_namespace": "local", "source_agent_ref": "src-1",
        "status": "active", "binding_authority": "tenant_admin_explicit",
        "canonical_agent_entity_id": AGENT,
    }
    assert await writer.canonical_agent_for_deployment(TENANT, "dep-1") is None
    bindings.append(good)
    assert await writer.canonical_agent_for_deployment(TENANT, "dep-1") == AGENT
    bindings.append({**good, "canonical_agent_entity_id": "agent-b"})
    assert await writer.canonical_agent_for_deployment(TENANT, "dep-1") is None
    bindings[:] = [{**good, "binding_authority": "inferred"}]
    assert await writer.canonical_agent_for_deployment(TENANT, "dep-1") is None


@pytest.mark.asyncio
async def test_trigger_event_must_resolve_to_exactly_one_tenant_event(monkeypatch) -> None:
    import dependencies.providers as providers

    result: list[dict[str, Any]] = []

    class Analytics:
        def __init__(self, cache):
            pass

        async def query_events(self, tenant_id, filters, limit=2):
            return result

    monkeypatch.setattr(repos_module, "AnalyticsRepository", Analytics)
    monkeypatch.setattr(providers, "get_cache", lambda: None)
    assert await writer._verified_trigger_event(TENANT, "evt") is None
    result.append({"tenant_id": TENANT, "event_id": "evt"})
    assert await writer._verified_trigger_event(TENANT, "evt") == "evt"
    result.append({"tenant_id": TENANT, "event_id": "evt"})
    assert await writer._verified_trigger_event(TENANT, "evt") is None
    result[:] = [{"tenant_id": "tenant-b", "event_id": "evt"}]
    assert await writer._verified_trigger_event(TENANT, "evt") is None


class FakeGateway:
    def __init__(self) -> None:
        self.intents: list[Any] = []

    async def apply(self, intent):
        self.intents.append(intent)


@pytest.mark.asyncio
async def test_tool_call_edge_requires_existing_run_linked_execution(fakes, monkeypatch) -> None:
    import shared.graph.mutation_gateway as gateway_module

    gateway = FakeGateway()
    monkeypatch.setattr(gateway_module, "get_mutation_gateway", lambda: gateway)
    event = _event("agent_tool_invocation_observed", "2026-01-01T00:00:03Z", toolName="search")
    event["properties"].pop("workflowRunId")

    assert await writer.record_tool_call_edge(event, _row()) is None
    assert gateway.intents == []

    FakeExecutions.rows = {"run-1": {"tenant_id": TENANT, "agent_id": "agent-other", "workflow_run_id": "wf-run-1"}}
    assert await writer.record_tool_call_edge(event, _row()) is None
    FakeExecutions.rows = {"run-1": {"tenant_id": TENANT, "agent_id": AGENT, "workflow_run_id": None}}
    assert await writer.record_tool_call_edge(event, _row()) is None
    assert gateway.intents == []

    FakeExecutions.rows = {"run-1": {"tenant_id": TENANT, "agent_id": AGENT, "workflow_run_id": "wf-run-1"}}
    await writer.record_tool_call_edge(event, _row())
    vertex_intent, edge_intent = gateway.intents
    assert vertex_intent.vertex.vertex_id == f"{TENANT}:tool:search"
    assert vertex_intent.vertex.properties["tool_id"] == "search"
    edge = edge_intent.edge
    assert edge.from_vertex_id == f"{TENANT}:agent:{AGENT}"
    assert edge.to_vertex_id == f"{TENANT}:tool:search"
    assert edge.properties["execution_id"] == "run-1"
    assert edge.properties["source_event_id"] == "evt-1"
    assert edge.properties["called_at"].startswith("2026-01-01T00:00:03")
    assert edge.properties["tenant_id"] == TENANT


@pytest.mark.asyncio
async def test_tool_call_edge_ignores_non_tool_events_and_unbound_agents(fakes, monkeypatch) -> None:
    import shared.graph.mutation_gateway as gateway_module

    gateway = FakeGateway()
    monkeypatch.setattr(gateway_module, "get_mutation_gateway", lambda: gateway)
    FakeExecutions.rows = {"run-1": {"tenant_id": TENANT, "agent_id": AGENT, "workflow_run_id": "wf-run-1"}}
    assert await writer.record_tool_call_edge(
        _event("agent_execution_started", "2026-01-01T00:00:03Z", toolName="search"), _row(),
    ) is None
    fakes["agent"] = None
    assert await writer.record_tool_call_edge(
        _event("agent_tool_called", "2026-01-01T00:00:03Z", toolName="search"), _row(),
    ) is None
    assert gateway.intents == []


@pytest.mark.asyncio
async def test_a_delayed_start_rechecks_the_definition_link_at_the_real_start(fakes, monkeypatch) -> None:
    calls: list[tuple[Any, Any]] = []

    async def link(tenant_id, workflow_run_id, workflow_id, revision, agent_id, started_at):
        calls.append((workflow_id, started_at))
        return {"workflow_id": workflow_id, "reference_checked_at": started_at.isoformat()}

    monkeypatch.setattr(writer, "_definition_link", link)
    done = await writer.record_lifecycle_execution(
        _event("agent_execution_succeeded", "2026-01-01T00:00:05Z", workflowId="wf"), _row(),
    )
    assert done["workflow_definition_link"]["reference_checked_at"] == "2026-01-01T00:00:05+00:00"

    # The start arrives late and without the workflow id: the link is checked
    # again as of the real start, for the workflow the run already named.
    started = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z"), _row(),
    )
    assert started["started_at"] == "2026-01-01T00:00:01+00:00"
    assert calls[-1][0] == "wf" and calls[-1][1].isoformat() == "2026-01-01T00:00:01+00:00"
    assert started["workflow_definition_link"]["reference_checked_at"] == "2026-01-01T00:00:01+00:00"

    # Nothing moved: the checked link is kept, not re-read.
    before = len(calls)
    await writer.record_lifecycle_execution(
        _event("agent_execution_succeeded", "2026-01-01T00:00:09Z", workflowId="wf"), _row(),
    )
    assert len(calls) == before


@pytest.mark.asyncio
async def test_a_late_step_keeps_its_invocations_in_a_long_run(monkeypatch) -> None:
    from shared.store import get_store, reset_in_memory_stores
    from value.economic.ai_aggregation import AI_EXECUTION_FACTS_STORE

    reset_in_memory_stores()
    store = get_store(AI_EXECUTION_FACTS_STORE)
    for i in range(writer._MAX_INVOCATIONS + 50):
        await store.set(f"early-{i}", {
            "tenant_id": TENANT, "workflow_run_id": "wf-run-1", "action_id": "step-early",
            "agent_id": AGENT, "invocation_id": f"inv-early-{i}",
            "observed_at": f"2026-01-01T00:00:{i % 60:02d}+00:00",
        })
    await store.set("late", {
        "tenant_id": TENANT, "workflow_run_id": "wf-run-1", "action_id": "step-late",
        "agent_id": AGENT, "invocation_id": "inv-late", "observed_at": "2026-01-01T09:00:00+00:00",
    })

    assert await writer._linked_invocation_ids(TENANT, "wf-run-1", "step-late", AGENT) == ["inv-late"]


@pytest.mark.asyncio
async def test_relinking_and_lifecycle_updates_keep_approval_and_policy_evidence(monkeypatch) -> None:
    from repositories.repos import AgentExecutionRepository, reset_in_memory_stores

    reset_in_memory_stores()
    invocations = {"ids": ["inv-1"]}

    async def linked(tenant_id, run_id, execution_id, agent_id):
        return list(invocations["ids"])

    async def agent_for(tenant_id, deployment_id):
        return AGENT

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(writer, "_linked_invocation_ids", linked)
    monkeypatch.setattr(writer, "canonical_agent_for_deployment", agent_for)
    monkeypatch.setattr(writer, "_verified_trigger_event", nothing)
    monkeypatch.setattr(writer, "_definition_link", nothing)
    repo = AgentExecutionRepository()
    evidence = {
        "approval_id": "approval-1", "approval_decision_id": "decision-1",
        "policy_log": {"rule": "spend_cap", "decision": "allow"},
        "action_association": {"kind": "approval", "record_id": "approval-1"},
        "reasoning": "approved spend", "confidence": 0.9,
    }
    await repo.record(
        execution_id="run-1", agent_id=AGENT, tenant_id=TENANT, delegation_id=None,
        triggered_by_event_id=None, status="running", started_at="2026-01-01T00:00:01+00:00",
        workflow_run_id="wf-run-1", workflow_run_invocation_ids=[], **evidence,
    )

    def assert_evidence_kept(row: dict) -> None:
        for key, value in evidence.items():
            assert row[key] == value, key

    fact = {"tenant_id": TENANT, "action_id": "run-1", "workflow_run_id": "wf-run-1", "agent_id": AGENT}
    await writer.link_invocation_fact(fact)
    row = await repo.find_by_id("run-1")
    assert row["workflow_run_invocation_ids"] == ["inv-1"]
    assert_evidence_kept(row)

    invocations["ids"] = ["inv-1", "inv-2"]
    await writer.record_lifecycle_execution(
        _event("agent_execution_succeeded", "2026-01-01T00:00:05Z"), _row(),
    )
    row = await repo.find_by_id("run-1")
    assert row["status"] == "succeeded"
    assert row["workflow_run_invocation_ids"] == ["inv-1", "inv-2"]
    assert_evidence_kept(row)


@pytest.mark.asyncio
async def test_a_delayed_start_keeps_the_reported_failure_evidence(fakes) -> None:
    failed = await writer.record_lifecycle_execution(
        _event("agent_execution_failed", "2026-01-01T00:00:05Z", errorCode="provider_timeout"),
        _row(source_event_id="failure-event"),
    )
    assert failed["error"] == {"reason_code": "provider_timeout", "source_event_id": "failure-event"}

    late_start = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z"), _row(source_event_id="start-event"),
    )
    assert late_start["status"] == "failed"
    assert late_start["started_at"].startswith("2026-01-01T00:00:01")
    assert late_start["error"] == {"reason_code": "provider_timeout", "source_event_id": "failure-event"}


@pytest.mark.asyncio
@pytest.mark.parametrize("late_writer", ["start", "invocation_link"])
async def test_a_stale_concurrent_write_never_overwrites_an_accepted_failure(monkeypatch, late_writer) -> None:
    """A writer that read the run before a failure landed re-reads instead of overwriting it."""
    import asyncio

    from repositories.repos import AgentExecutionRepository, reset_in_memory_stores

    reset_in_memory_stores()
    read_done, failure_saved = asyncio.Event(), asyncio.Event()
    invocations = {"ids": ["inv-1"]}
    paused = {"once": False}

    async def linked(tenant_id, run_id, execution_id, agent_id):
        # The late writer pauses here, after its read and before its write,
        # until the failure handler has saved ``failed``.
        if asyncio.current_task().get_name() == "late" and not paused["once"]:
            paused["once"] = True
            read_done.set()
            await asyncio.wait_for(failure_saved.wait(), timeout=2)
        return list(invocations["ids"])

    async def agent_for(tenant_id, deployment_id):
        return AGENT

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(writer, "_linked_invocation_ids", linked)
    monkeypatch.setattr(writer, "canonical_agent_for_deployment", agent_for)
    monkeypatch.setattr(writer, "_verified_trigger_event", nothing)
    monkeypatch.setattr(writer, "_definition_link", nothing)

    await writer.record_lifecycle_execution(_event("agent_execution_started", "2026-01-01T00:00:01Z"), _row())
    invocations["ids"] = ["inv-1", "inv-2"]

    async def fail() -> None:
        await read_done.wait()
        await writer.record_lifecycle_execution(
            _event("agent_execution_failed", "2026-01-01T00:00:09Z", errorCode="provider_timeout"),
            _row(source_event_id="failure-event"),
        )
        failure_saved.set()

    if late_writer == "start":
        late = writer.record_lifecycle_execution(_event("agent_execution_started", "2026-01-01T00:00:00Z"), _row())
    else:
        late = writer.link_invocation_fact({
            "tenant_id": TENANT, "action_id": "run-1", "workflow_run_id": "wf-run-1", "agent_id": AGENT,
        })
    await asyncio.gather(asyncio.create_task(late, name="late"), fail())

    row = await AgentExecutionRepository().find_by_id("run-1")
    assert row["status"] == "failed"
    assert row["ended_at"] == "2026-01-01T00:00:09+00:00"
    assert row["error"] == {"reason_code": "provider_timeout", "source_event_id": "failure-event"}
    assert row["workflow_run_invocation_ids"] == ["inv-1", "inv-2"]


class FakeDelegations:
    grants: list[dict[str, Any]] = []
    calls: list[tuple[str, str]] = []

    async def active_for(self, grantee_entity_id: str, tenant_id: str):
        self.calls.append((grantee_entity_id, tenant_id))
        return [g for g in self.grants if g["grantee_entity_id"] == grantee_entity_id
                and g["tenant_id"] == tenant_id]


@pytest.fixture
def delegations(monkeypatch: pytest.MonkeyPatch):
    FakeDelegations.grants = [{
        "delegation_id": "grant-1", "tenant_id": TENANT, "grantee_entity_id": AGENT,
        "scope": {"actions": ["purchase"], "resources": ["sku:*"], "max_amount": "50.00"},
    }]
    FakeDelegations.calls = []
    monkeypatch.setattr(repos_module, "DelegationRepository", FakeDelegations)
    import actions.delegation.engine as engine_module

    monkeypatch.setattr(engine_module, "DelegationRepository", FakeDelegations)
    return FakeDelegations


@pytest.mark.asyncio
async def test_start_records_the_delegation_engine_decision_for_the_requested_action(
    fakes, delegations,
) -> None:
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z",
               action="purchase", resource="sku:123", amount="20.00"), _row(),
    )
    check = record["policy_log"]["delegation_check"]
    assert check["allowed"] is True
    assert check["delegation_id"] == "grant-1"
    assert check["matched_scope"]["actions"] == ["purchase"]
    assert check["evaluated_at"]
    assert record["policy_log"]["delegation_check_tenant_id"] == TENANT
    assert record["input_snapshot"] == {"action": "purchase", "resource": "sku:123", "amount": "20.00"}
    assert record["delegation_id"] == "grant-1"
    assert delegations.calls == [(AGENT, TENANT)]

    # Later lifecycle events keep the recorded decision and never re-evaluate.
    done = await writer.record_lifecycle_execution(
        _event("agent_execution_succeeded", "2026-01-01T00:00:05Z",
               action="purchase", resource="sku:999"), _row(),
    )
    assert done["policy_log"] == record["policy_log"]
    assert done["input_snapshot"] == record["input_snapshot"]
    assert delegations.calls == [(AGENT, TENANT)]


@pytest.mark.asyncio
async def test_start_records_a_deny_when_no_grant_covers_the_request(fakes, delegations) -> None:
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z",
               action="purchase", resource="sku:123", amount="500.00"), _row(),
    )
    check = record["policy_log"]["delegation_check"]
    assert check["allowed"] is False
    assert check["delegation_id"] is None
    assert record["delegation_id"] is None

    # The deny is observed risk on this execution: an agentic signal and an
    # assessment for subject execution:<id>, which Workflow360 risk joins.
    from intelligence.risk360.store import RiskAssessmentRepository, RiskSignalRepository

    signals = await RiskSignalRepository().list_by_subject(TENANT, "execution", record["execution_id"])
    assert [(s["risk_dimension"], s["claim_state"], s["score"]) for s in signals] == [
        ("agentic", "observed", None)]
    assessments = await RiskAssessmentRepository().list_by_subject(
        TENANT, "execution", record["execution_id"])
    assert len(assessments) == 1


@pytest.mark.asyncio
async def test_an_allowed_request_produces_no_execution_risk(fakes, delegations, monkeypatch) -> None:
    from intelligence.risk360 import assessment_producer

    assessed: list = []

    async def fake_assess(**kwargs):
        assessed.append(kwargs)
        return await original(**kwargs)

    original = assessment_producer.assess_subject_signals
    monkeypatch.setattr(assessment_producer, "assess_subject_signals", fake_assess)
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z",
               action="purchase", resource="sku:123", amount="20.00"), _row(),
    )
    assert record["policy_log"]["delegation_check"]["allowed"] is True
    assert assessed == []


@pytest.mark.asyncio
@pytest.mark.parametrize("props", [{}, {"action": "purchase"}, {"action": "purchase", "resource": "sku:1", "amount": 5}])
async def test_start_without_an_exact_request_records_no_decision(fakes, delegations, props) -> None:
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z", **props), _row(),
    )
    assert "delegation_check" not in record["policy_log"]
    assert delegations.calls == []


@pytest.mark.asyncio
async def test_engine_failure_leaves_the_decision_unknown(fakes, monkeypatch) -> None:
    class Broken:
        async def active_for(self, *args):
            raise RuntimeError("down")

    import actions.delegation.engine as engine_module

    monkeypatch.setattr(repos_module, "DelegationRepository", Broken)
    monkeypatch.setattr(engine_module, "DelegationRepository", Broken)
    record = await writer.record_lifecycle_execution(
        _event("agent_execution_started", "2026-01-01T00:00:01Z", action="purchase", resource="sku:1"), _row(),
    )
    assert record["status"] == "running"
    assert "delegation_check" not in record["policy_log"]
