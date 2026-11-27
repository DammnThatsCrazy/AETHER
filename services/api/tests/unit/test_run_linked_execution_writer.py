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
