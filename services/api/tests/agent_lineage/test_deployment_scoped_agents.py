"""Sub-agents under a validated deployment keep their identity, scoped to it (C4).

The projector used to replace every claimed agent id with the deployment's
registered agent, so a worker spawned inside an orchestrator's deployment was
indistinguishable from the orchestrator. Now a claimed id becomes
``<deployment agent>/<claimed id>``: it keeps its own trail and lineage, and a
deployment can never describe an agent outside its own namespace.
"""
from __future__ import annotations

from ingestion.silver.projectors.agent_execution_projector import (
    AgentExecutionProjector,
    scoped_agent_ref,
)

T = "tenant-scope"


def _row(properties, *, deployment="orch", event="agent_tool_invocation_observed"):
    event_body = {
        "messageId": "m-1", "tenantId": T, "type": event, "timestamp": "2026-11-01T10:00:00Z",
        "properties": properties, "context": {},
    }
    if deployment:
        event_body["validated_agent_deployment"] = {"agentId": deployment, "deploymentId": "dep-1"}
    return AgentExecutionProjector().project(event_body).rows[0]


def test_scoping_is_idempotent_and_leaves_the_registered_agent_alone():
    assert scoped_agent_ref("orch", "worker") == "orch/worker"
    assert scoped_agent_ref("orch", "orch") == "orch"
    assert scoped_agent_ref("orch", "orch/worker") == "orch/worker"
    assert scoped_agent_ref("orch", None) is None
    assert scoped_agent_ref("orch", "w" * 300) is None  # would exceed the reference bound


def test_a_sub_agent_keeps_its_id_inside_the_deployment_namespace():
    row = _row({"agentId": "worker-7", "runId": "r1", "parentAgentId": "orch"})
    assert row["agent_id"] == "orch/worker-7"
    assert row["parent_agent_ref"] == "orch"
    assert row["execution_verification_state"] == "deployment_verified"


def test_the_registered_agent_and_an_unclaimed_event_are_the_deployment_agent():
    assert _row({"runId": "r1"})["agent_id"] == "orch"
    assert _row({"agentId": "orch"})["agent_id"] == "orch"


def test_a_deployment_cannot_name_another_deployments_agent():
    # "billing-bot" is some other agent in the tenant; orch can only describe orch/billing-bot.
    spawn = _row({"agentId": "orch", "parentAgentId": "orch", "childAgentId": "billing-bot"},
                 event="agent_subagent_spawned")
    assert spawn["child_agent_ref"] == "orch/billing-bot"
    assert spawn["delegated_to_ref"] == "orch/billing-bot"


def test_delegation_to_a_non_agent_namespace_is_left_as_reported():
    row = _row({"agentId": "worker", "delegatedToAgentId": "acct-9", "delegatedToNamespace": "vendor"},
               event="agent_delegated_task")
    assert row["delegated_to_ref"] == "acct-9"


def test_without_a_validated_deployment_ids_stay_unverified_claims():
    row = _row({"agentId": "worker", "parentAgentId": "orch"}, deployment=None)
    assert row["agent_id"] == "worker"
    assert row["parent_agent_ref"] == "orch"
    assert row["execution_verification_state"] == "source_reported"


def test_the_batch_event_model_accepts_the_registry_declared_lineage_blocks():
    from ingestion.ingestion.batch import BaseEvent

    event = BaseEvent(
        id="e1", type="agent_tool_invocation_observed", timestamp="2026-11-01T10:00:00Z",
        sessionId="s1", anonymousId="a1", properties={"agentId": "worker"},
        context={
            "actor_context": {"reported_principal_ref": "human:h", "reported_principal_namespace": "human"},
            "authority_context": {"authority_ref": "grant-1"},
            "execution_context": {"parent_run_id": "run-0"},
            "protocol_context": {"protocol": "mcp"},
        },
    )
    assert event.context.actor_context["reported_principal_ref"] == "human:h"
    assert event.context.execution_context == {"parent_run_id": "run-0"}


def test_lineage_agent_routes_resolve_scoped_ids():
    from starlette.routing import Match

    from actions.agent_lineage.routes import kyber_router, router

    def resolve(routes, path, method="GET"):
        for route in routes:
            matched, child = route.matches({"type": "http", "path": path, "method": method})
            if matched == Match.FULL:
                return route.name, child["path_params"]["agent_id"]
        return None

    base = "/v1/agent-lineage/agents"
    assert resolve(router.routes, f"{base}/orch/worker/trail") == ("agent_trail", "orch/worker")
    assert resolve(router.routes, f"{base}/orch/worker/descendants") == ("agent_descendants", "orch/worker")
    assert resolve(router.routes, f"{base}/orch/worker") == ("agent_detail", "orch/worker")
    assert resolve(router.routes, f"{base}/orch") == ("agent_detail", "orch")
    assert resolve(router.routes, f"{base}/orch/worker/adjudication", "PUT") == ("adjudicate_agent", "orch/worker")
    kyber = "/v1/admin/kyber/agent-lineage/tenants/t/agents/orch/worker"
    assert resolve(kyber_router.routes, kyber) == ("kyber_agent", "orch/worker")
