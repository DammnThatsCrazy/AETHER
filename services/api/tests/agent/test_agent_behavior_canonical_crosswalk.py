"""WO-13 decision 1: behavior risk under a runtime ref reaches its canonical Agent
only through an exact tenant-admin binding."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
from ingestion.silver import writer as silver_writer
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior import scheduler
from intelligence.risk360.agent_crosswalk import (
    BINDING_SOURCE, canonical_agent_for_runtime_ref, crosswalk_signals,
)
from intelligence.risk360.store import RiskAssessmentRepository, RiskSignalRepository
from repositories.repos import reset_in_memory_stores

T = "tenant-xwalk"
NOW = datetime(2026, 11, 2, 3, 0, tzinfo=timezone.utc)
RUNTIME, CANONICAL = "claude-src-1", "agent-claude"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


async def _failing_tool_calls(agent: str = RUNTIME, n: int = 30) -> None:
    for i in range(n):
        r = AgentExecutionProjector().project({
            "messageId": f"{agent}-{i:03d}", "type": "agent_tool_invocation_observed", "tenantId": T,
            "timestamp": f"2026-11-01T10:00:{i:02d}Z",
            "properties": {"agentId": agent, "toolName": "t", "status": "failed"}})
        await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)


async def _bind(ref: str = RUNTIME, canonical: str = CANONICAL, namespace: str = "anthropic_claude") -> None:
    await AgentDeploymentIdentityBindingRepository().bind(
        tenant_id=T, source_namespace=namespace, source_agent_ref=ref,
        canonical_agent_entity_id=canonical, bound_by="admin-1", source_deployment_id=f"dep-{ref}")


async def _signals(subject_id: str) -> list[dict]:
    return await RiskSignalRepository().list_by_subject(T, "agent", subject_id, limit=50)


async def _assessments(subject_id: str) -> list[dict]:
    return [r for r in await RiskAssessmentRepository().find_many(filters={"tenant_id": T}, limit=50)
            if r.get("subject_id") == subject_id]


@pytest.mark.asyncio
async def test_a_bound_runtime_ref_assesses_its_canonical_agent_with_the_binding_cited():
    await _failing_tool_calls()
    await _bind()
    report = await scheduler.run_once(NOW, agents=[(T, RUNTIME)])
    assert report.assessments_persisted == 1 and report.canonical_assessments_persisted == 1
    assert not report.errors
    runtime, canonical = await _signals(RUNTIME), await _signals(CANONICAL)
    assert runtime and len(canonical) == len(runtime)
    for row in canonical:
        assert row["subject_id"] == CANONICAL
        assert any(ref["source"] == BINDING_SOURCE for ref in row["evidence_refs"])
        assert ".via_runtime_binding:" in row["source"]
    # The runtime assessment is untouched; the canonical agent has its own.
    assert await _assessments(RUNTIME) and await _assessments(CANONICAL)


@pytest.mark.asyncio
async def test_rerunning_the_pass_does_not_duplicate_canonical_signals():
    await _failing_tool_calls()
    await _bind()
    await scheduler.run_once(NOW, agents=[(T, RUNTIME)])
    first = {row["signal_id"] for row in await _signals(CANONICAL)}
    await scheduler.run_once(NOW, agents=[(T, RUNTIME)])
    assert {row["signal_id"] for row in await _signals(CANONICAL)} == first


@pytest.mark.asyncio
async def test_an_unbound_runtime_ref_writes_nothing_for_any_canonical_agent():
    await _failing_tool_calls()
    report = await scheduler.run_once(NOW, agents=[(T, RUNTIME)])
    assert report.assessments_persisted == 1 and report.canonical_assessments_persisted == 0
    assert await _signals(CANONICAL) == []


@pytest.mark.asyncio
async def test_a_canonical_agent_bound_to_several_runtime_refs_is_not_crosswalked():
    await _bind()
    await _bind(ref="claude-src-2")
    assert await canonical_agent_for_runtime_ref(T, RUNTIME) is None


@pytest.mark.asyncio
async def test_a_runtime_ref_bound_to_two_canonical_agents_stays_a_source_ref():
    await _bind(namespace="anthropic_claude")
    await _bind(canonical="agent-other", namespace="custom")
    assert await canonical_agent_for_runtime_ref(T, RUNTIME) is None


@pytest.mark.asyncio
async def test_a_binding_scan_past_its_cap_fails_closed():
    """Five bindings to one Agent must not hide a sixth to another Agent."""
    for i in range(5):
        await _bind(namespace=f"ns-{i}")
    assert await canonical_agent_for_runtime_ref(T, RUNTIME) is not None
    await _bind(canonical="agent-other", namespace="ns-5")
    assert await canonical_agent_for_runtime_ref(T, RUNTIME) is None


@pytest.mark.asyncio
async def test_a_reverse_scan_past_its_cap_fails_closed():
    await _bind()
    for i in range(5):
        await _bind(ref=f"claude-src-{i}", namespace=f"ns-{i}")
    assert await canonical_agent_for_runtime_ref(T, RUNTIME) is None


@pytest.mark.asyncio
async def test_a_binding_in_another_tenant_never_resolves():
    await _bind()
    assert await canonical_agent_for_runtime_ref("tenant-other", RUNTIME) is None
    binding = await canonical_agent_for_runtime_ref(T, RUNTIME)
    assert binding is not None and binding.canonical_agent_entity_id == CANONICAL


@pytest.mark.asyncio
async def test_a_signal_of_another_subject_is_never_crosswalked():
    from intelligence.risk360.contracts import RiskSignal

    await _bind()
    binding = await canonical_agent_for_runtime_ref(T, RUNTIME)
    foreign = RiskSignal(signal_id="rsk_x", tenant_id=T, subject_kind="agent", subject_id="someone-else",
                         risk_dimension="execution", source="agent_behavior.low_tool_success")
    with pytest.raises(ValueError):
        crosswalk_signals([foreign], binding)


@pytest.mark.asyncio
async def test_risk360_for_the_canonical_agent_reads_the_crosswalked_assessment():
    from intelligence.risk360.provider import Risk360Provider
    from shared.intelligence_projections import ProjectionSubject
    from shared.intelligence_projections.contracts import ProjectionContext, ProjectionRequest

    await _failing_tool_calls()
    await _bind()
    await scheduler.run_once(NOW, agents=[(T, RUNTIME)])
    request = ProjectionRequest(projectionId="risk360", tenantId=T,
                                subject=ProjectionSubject(kind="agent", id=CANONICAL),
                                includeSections=["summary", "evidence", "findings"], includeClaims=True)
    context = ProjectionContext(projectionId="risk360", tenantId=T, registryState="in_flight",
                                dependencyState=[], warnings=[])
    result = await Risk360Provider().project(request, context)
    sections = {s.id: s for s in result.sections}
    assert sections["evidence"].state in {"available", "degraded"}
    sources = {ref["source"] for ref in sections["evidence"].content["evidence"]}
    assert BINDING_SOURCE in sources
