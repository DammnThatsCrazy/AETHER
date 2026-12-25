"""Workstream E, Task 3: the ``executions explain`` reader (T08, T09, T14, T16).

The reader joins one action's server execution, its server model-call facts,
any client reports of those calls, the installations named on them and the
agent's recorded roles and grant. Every field carries a grade:
``observed`` (server fact), ``declared`` (client or configured claim) or
``unavailable`` (nothing recorded, or the source could not be read).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import pytest

from actions.agent.execution_explain import (
    ExecutionExplainReader,
    ExplainNotFound,
    ExplainUnavailable,
)
from shared.temporal.clock import FixedClock

TENANT = "tenant-a"
ACTION = "exec-1"


def _fact(invocation_id: str, **over: Any) -> dict[str, Any]:
    row = {
        "invocation_id": invocation_id,
        "tenant_id": TENANT,
        "action_id": ACTION,
        "workflow_run_id": "run-1",
        "agent_id": "agent-1",
        "observed_at": "2026-12-01T10:00:00+00:00",
        "provider": "openai",
        "model": "gpt-x",
        "model_version": None,
        "requested_model": None,
        "compute_site": "cloud",
        "executing_installation_id": None,
        "request_installation_id": None,
        "retry_of_invocation_id": None,
        "status": "success",
        "selected_cost": None,
        "cost_basis": "unknown",
        "currency": "USD",
        "outcome_id": None,
        "deployment_id": None,
    }
    row.update(over)
    return row


def _report(invocation_id: str, **over: Any) -> dict[str, Any]:
    row = {
        "invocation_id": invocation_id,
        "tenant_id": TENANT,
        "action_id": ACTION,
        "workflow_run_id": "run-1",
        "agent_id": "agent-1",
        "installation_id": "inst-phone",
        "observed_at": "2026-12-01T10:00:00+00:00",
        "provider": "apple",
        "model": "on-device",
        "model_version": None,
        "requested_model": None,
        "compute_site": "device",
        "retry_of_invocation_id": None,
        "status": "timeout",
        "estimated_cost": None,
        "currency": None,
        "evidence_grade": "declared",
        "installation_state": "resolved",
        "server_fact_state": "pending",
    }
    row.update(over)
    return row


class FakeSources:
    def __init__(
        self,
        *,
        execution: Optional[dict] = None,
        facts: Optional[list[dict]] = None,
        reports: Optional[list[dict]] = None,
        installations: Optional[dict[str, dict]] = None,
        config: Optional[dict] = None,
        delegation: Optional[dict] = None,
        fail: tuple[str, ...] = (),
    ) -> None:
        self._execution = execution
        self._facts = facts or []
        self._reports = reports or []
        self._installations = installations or {}
        self._config = config
        self._delegation = delegation
        self._fail = fail

    def _maybe_fail(self, name: str) -> None:
        if name in self._fail:
            raise RuntimeError(f"{name} down")

    async def execution(self, tenant_id: str, action_id: str) -> Optional[dict]:
        self._maybe_fail("execution")
        row = self._execution
        if row and row.get("tenant_id") == tenant_id and row.get("execution_id") == action_id:
            return row
        return None

    async def model_calls(self, tenant_id: str, action_id: str) -> list[dict]:
        self._maybe_fail("model_calls")
        return [f for f in self._facts if f["tenant_id"] == tenant_id and f["action_id"] == action_id]

    async def client_reports(self, tenant_id: str, action_id: str) -> list[dict]:
        self._maybe_fail("client_reports")
        return [r for r in self._reports if r["tenant_id"] == tenant_id and r["action_id"] == action_id]

    async def installation(self, tenant_id: str, installation_id: str) -> Optional[dict]:
        self._maybe_fail("installations")
        row = self._installations.get(installation_id)
        if row and row.get("tenant_scope") == f"t:{tenant_id}":
            return row
        return None

    async def agent_config(self, tenant_id: str, agent_id: str) -> Optional[dict]:
        self._maybe_fail("agent_config")
        row = self._config
        if row and row.get("tenant_id") == tenant_id and row.get("agent_id") == agent_id:
            return row
        return None

    async def delegation(self, tenant_id: str, delegation_id: str) -> Optional[dict]:
        self._maybe_fail("delegation")
        row = self._delegation
        if row and row.get("tenant_id") == tenant_id and row.get("delegation_id") == delegation_id:
            return row
        return None

    async def model_record(self, tenant_id: str, provider: str, model: str, at: datetime) -> dict[str, Any]:
        return {"state": "unknown"}

    async def model_file(self, tenant_id: str, digest: str, at: datetime) -> dict[str, Any]:
        return {"state": "not_listed"}


def _execution(**over: Any) -> dict[str, Any]:
    row = {
        "execution_id": ACTION,
        "agent_id": "agent-1",
        "tenant_id": TENANT,
        "workflow_run_id": "run-1",
        "initiating_principal_user_id": "user-7",
        "delegation_id": "del-1",
        "triggered_by_event_id": "evt-1",
        "status": "completed",
        "started_at": "2026-12-01T09:59:00+00:00",
        "ended_at": "2026-12-01T10:01:00+00:00",
    }
    row.update(over)
    return row


_PHONE = {
    "id": "inst-phone",
    "tenant_scope": f"t:{TENANT}",
    "principal_id": "user-7",
    "platform": "ios",
    "app_kind": "aether-mobile",
    "environment": "production",
    "device_name": "Ana's iPhone",
    "trust_state": "trusted",
    "revoked_at": None,
}


def _reader(sources: FakeSources) -> ExecutionExplainReader:
    return ExecutionExplainReader(sources, clock=FixedClock(datetime(2026, 12, 2, tzinfo=timezone.utc)))


async def _t14() -> dict[str, Any]:
    """Local model times out on the phone; the cloud retry costs $0.012."""
    sources = FakeSources(
        execution=_execution(),
        facts=[
            _fact(
                "inv-cloud",
                observed_at="2026-12-01T10:00:05+00:00",
                retry_of_invocation_id="inv-local",
                requested_model="fast",
                model="gpt-x",
                model_version="2026-11-01",
                compute_site="cloud",
                request_installation_id="inst-phone",
                selected_cost=0.012,
                cost_basis="actual",
                routing_reason="local_timeout",
            )
        ],
        reports=[
            _report(
                "inv-local",
                requested_model="fast",
                status="timeout",
                compute_site="device",
            )
        ],
        installations={"inst-phone": _PHONE},
        config={"agent_id": "agent-1", "tenant_id": TENANT, "owner_entity_id": "org-1",
                "asserted_by_entity_id": "user-2"},
        delegation={"delegation_id": "del-1", "tenant_id": TENANT, "grantor_entity_id": "user-7",
                    "grantee_entity_id": "agent-1", "scope": "orders:write",
                    "starts_at": "2026-11-01T00:00:00+00:00", "ends_at": None, "revoked_at": None},
    )
    return await _reader(sources).explain(TENANT, ACTION, workflow_run_id="run-1")


@pytest.mark.asyncio
async def test_t14_local_timeout_then_cloud_retry_is_one_action_two_attempts():
    out = await _t14()
    assert out["action"]["action_id"] == ACTION
    assert [a["invocation_id"] for a in out["attempts"]] == ["inv-local", "inv-cloud"]
    local, cloud = out["attempts"]
    assert local["compute_site"] == "device"
    assert local["grades"]["compute_site"] == "declared"
    assert local["status"] == "timeout"
    assert local["cost"] is None and local["grades"]["cost"] == "unavailable"
    assert cloud["compute_site"] == "cloud"
    assert cloud["grades"]["compute_site"] == "observed"
    assert cloud["cost"] == "0.012" and cloud["currency"] == "USD"
    assert cloud["grades"]["cost"] == "observed"
    assert cloud["retry_of_invocation_id"] == "inv-local"
    assert cloud["grades"]["retry_of_invocation_id"] == "observed"
    assert local["grades"]["retry_of_invocation_id"] == "unavailable"
    assert out["cost_total"] is None
    assert out["total_state"] == "partial"
    assert out["known_cost_by_currency"] == {"USD": "0.012"}


@pytest.mark.asyncio
async def test_t14_roles_grant_and_origin_carry_grades():
    out = await _t14()
    agent = out["agent"]
    assert agent["agent_id"] == "agent-1"
    assert agent["owner"] == {"id": "org-1", "grade": "declared"}
    assert agent["creator"] == {"id": "user-2", "grade": "declared"}
    assert agent["operator"] == {"id": "user-7", "grade": "observed"}
    assert agent["parent"] == {"id": "user-7", "grade": "observed"}
    assert out["grant"]["delegation_id"] == "del-1"
    assert out["grant"]["scope"] == "orders:write"
    assert out["grant"]["state"] == "not_revoked"
    assert out["grant"]["grade"] == "observed"
    origin = out["request_origin"]
    assert origin["principal_id"] == "user-7"
    assert origin["installation"]["installation_id"] == "inst-phone"
    assert origin["installation"]["platform"] == "ios"
    # No device name or other raw identifiers leave the reader.
    assert "Ana" not in repr(out)


@pytest.mark.asyncio
async def test_alias_switch_keeps_each_attempts_served_version():
    sources = FakeSources(
        execution=_execution(),
        facts=[
            _fact("inv-1", requested_model="fast", model="gpt-x", model_version="v1",
                  status="error"),
            _fact("inv-2", requested_model="fast", model="gpt-x", model_version="v2",
                  retry_of_invocation_id="inv-1", observed_at="2026-12-01T10:00:09+00:00"),
        ],
    )
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    assert [(a["requested_model"], a["model_version"]) for a in out["attempts"]] == [
        ("fast", "v1"),
        ("fast", "v2"),
    ]
    assert all(a["grades"]["model_version"] == "observed" for a in out["attempts"])


@pytest.mark.asyncio
async def test_undisclosed_on_device_model_is_unavailable_not_guessed():
    sources = FakeSources(
        execution=_execution(),
        reports=[_report("inv-local", requested_model="fast", model_version=None)],
        installations={"inst-phone": _PHONE},
    )
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    (attempt,) = out["attempts"]
    assert attempt["model_version"] is None
    assert attempt["grades"]["model_version"] == "unavailable"
    assert attempt["requested_model"] == "fast"


@pytest.mark.asyncio
async def test_client_report_beside_server_fact_stays_separate():
    """A client value never fills a server attempt, even where the server recorded nothing."""
    sources = FakeSources(
        execution=_execution(),
        facts=[_fact("inv-0", status="error", selected_cost=0.1, cost_basis="actual"),
               _fact("inv-1", model_version=None, selected_cost=0.5, cost_basis="actual",
                     observed_at="2026-12-01T10:00:01+00:00")],
        reports=[_report("inv-1", model_version="client-says-v9", compute_site="cloud", status="success",
                         retry_of_invocation_id="inv-0", server_fact_state="matched",
                         estimated_cost="0.4", currency="USD")],
    )
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    attempt = out["attempts"][1]
    assert attempt["model_version"] is None and attempt["grades"]["model_version"] == "unavailable"
    assert attempt["model"] == "gpt-x" and attempt["grades"]["model"] == "observed"
    assert attempt["retry_of_invocation_id"] is None
    assert attempt["cost"] == "0.5" and attempt["grades"]["cost"] == "observed"
    assert attempt["client_report"] == "matched"
    assert attempt["executing_installation"] is None
    reported = attempt["client_reported"]
    assert reported["grade"] == "declared"
    assert (reported["model_version"], reported["model"], reported["retry_of_invocation_id"],
            reported["estimated_cost"], reported["currency"], reported["installation_id"]) == (
        "client-says-v9", "on-device", "inv-0", "0.4", "USD", "inst-phone")
    # The two sources disagree on provider and model; that is stated, not resolved.
    assert {"code": "client_report_conflict", "invocation_id": "inv-1",
            "fields": ["provider", "model"]} in out["gaps"]
    assert out["cost_total"] == {"amount": "0.6", "currency": "USD"}


@pytest.mark.asyncio
async def test_an_agreeing_client_report_is_not_a_conflict():
    sources = FakeSources(
        execution=_execution(), facts=[_fact("inv-1")],
        reports=[_report("inv-1", provider="openai", model="gpt-x", compute_site="cloud", status="success")])
    out = await _reader(sources).explain(TENANT, ACTION)
    assert not [g for g in out["gaps"] if g["code"] == "client_report_conflict"]


@pytest.mark.asyncio
async def test_a_reporting_phone_is_the_executor_only_by_its_own_claim_that_it_ran_there():
    async def executing(site: str) -> Any:
        sources = FakeSources(execution=_execution(), reports=[_report("inv-1", compute_site=site)],
                              installations={"inst-phone": _PHONE})
        return (await _reader(sources).explain(TENANT, ACTION))["attempts"][0]["executing_installation"]

    local = await executing("device")
    assert (local["installation_id"], local["state"], local["grade"]) == ("inst-phone", "registered", "declared")
    # The phone reported a cloud call; it did not run it.
    assert await executing("cloud") is None


def _paid(invocation_id: str, **over: Any) -> dict[str, Any]:
    return _fact(invocation_id, selected_cost=0.5, cost_basis="actual", **over)


@pytest.mark.asyncio
@pytest.mark.parametrize("facts, fail, gap", [
    ([_paid("inv-1"), _paid("inv-3", retry_of_invocation_id="inv-2")], (), "attempt_missing"),
    ([_paid("inv-1", retry_of_invocation_id="inv-2"), _paid("inv-2", retry_of_invocation_id="inv-1")], (),
     "retry_cycle"),
    ([_paid("inv-1"), _paid("inv-2", workflow_run_id=None)], (), "attempts_without_run"),
    ([_paid("inv-1")], ("client_reports",), "source_unavailable"),
    ([_paid(f"inv-{i}") for i in range(201)], (), "attempts_truncated"),
])
async def test_a_total_is_never_complete_when_an_attempt_may_be_missing(facts, fail, gap):
    out = await _reader(FakeSources(execution=_execution(), facts=facts, fail=fail)).explain(
        TENANT, ACTION, workflow_run_id="run-1")
    assert gap in {g["code"] for g in out["gaps"]}
    assert (out["cost_total"], out["total_state"]) == (None, "partial")


@pytest.mark.asyncio
async def test_a_call_the_execution_recorded_but_nobody_reported_is_a_missing_attempt():
    execution = {**_execution(), "workflow_run_invocation_ids": ["inv-1", "inv-2"]}
    out = await _reader(FakeSources(execution=execution, facts=[_paid("inv-1")])).explain(
        TENANT, ACTION, workflow_run_id="run-1")
    assert [g for g in out["gaps"] if g["code"] == "attempt_missing"] == [
        {"code": "attempt_missing", "invocation_id": "inv-2"}]
    assert (out["state"], out["cost_total"], out["total_state"]) == ("partial", None, "partial")
    # A retry that names the same missing call does not report it twice.
    out = await _reader(FakeSources(execution=execution, facts=[
        _paid("inv-1"), _paid("inv-3", retry_of_invocation_id="inv-2")])).explain(TENANT, ACTION, workflow_run_id="run-1")
    assert [g["code"] for g in out["gaps"]].count("attempt_missing") == 1
    # Every recorded call present: complete.
    out = await _reader(FakeSources(execution=execution, facts=[_paid("inv-1"), _paid("inv-2")])).explain(
        TENANT, ACTION, workflow_run_id="run-1")
    assert out["total_state"] == "complete"
    assert "attempt_missing" not in {g["code"] for g in out["gaps"]}


@pytest.mark.asyncio
async def test_missing_middle_attempt_is_a_gap():
    sources = FakeSources(
        execution=_execution(),
        facts=[
            _fact("inv-1", status="error"),
            _fact("inv-3", retry_of_invocation_id="inv-2", observed_at="2026-12-01T10:00:09+00:00"),
        ],
    )
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    assert [a["invocation_id"] for a in out["attempts"]] == ["inv-1", "inv-3"]
    assert {"code": "attempt_missing", "invocation_id": "inv-2"} in out["gaps"]
    assert out["cost_total"] is None and out["total_state"] == "partial"
    assert out["state"] == "partial"


@pytest.mark.asyncio
async def test_clones_and_concurrent_instances_are_one_agent():
    sources = FakeSources(
        execution=_execution(),
        facts=[
            _fact("inv-1", deployment_id="dep-a"),
            _fact("inv-2", deployment_id="dep-b", observed_at="2026-12-01T10:00:01+00:00"),
        ],
    )
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    assert out["agent"]["agent_id"] == "agent-1"
    assert out["agent"]["instances"] == ["dep-a", "dep-b"]
    assert not [g for g in out["gaps"] if g["code"] == "agent_conflict"]


@pytest.mark.asyncio
async def test_other_tenant_is_not_found_never_an_empty_explanation():
    sources = FakeSources(execution=_execution(), facts=[_fact("inv-1")])
    with pytest.raises(ExplainNotFound):
        await _reader(sources).explain("tenant-b", ACTION, workflow_run_id=None)


@pytest.mark.asyncio
async def test_wrong_run_is_not_found():
    sources = FakeSources(execution=_execution(), facts=[_fact("inv-1")])
    with pytest.raises(ExplainNotFound):
        await _reader(sources).explain(TENANT, ACTION, workflow_run_id="run-other")


@pytest.mark.asyncio
async def test_failed_source_read_is_unavailable():
    sources = FakeSources(execution=_execution(), facts=[_fact("inv-1")], fail=("model_calls",))
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    assert out["snapshot"]["sources"]["model_calls"] == "unavailable"
    assert out["cost_total"] is None
    assert out["total_state"] == "unavailable"
    assert {"code": "source_unavailable", "source": "model_calls"} in out["gaps"]
    assert out["state"] == "partial"
    assert out["snapshot"]["read_at"] == "2026-12-02T00:00:00+00:00"


@pytest.mark.asyncio
async def test_execution_source_outage_with_no_facts_is_unavailable_not_404():
    sources = FakeSources(execution=_execution(), fail=("execution",))
    with pytest.raises(ExplainUnavailable):
        await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)


@pytest.mark.asyncio
async def test_execution_source_outage_with_facts_still_explains():
    sources = FakeSources(execution=_execution(), facts=[_fact("inv-1")], fail=("execution",))
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id=None)
    assert out["action"]["grade"] == "unavailable"
    assert {"code": "source_unavailable", "source": "execution"} in out["gaps"]
    assert out["agent"]["agent_id"] == "agent-1"


@pytest.mark.asyncio
async def test_repository_sources_read_real_stores(monkeypatch):
    import dataclasses
    import uuid

    from actions.agent.execution_explain import RepositoryExplainSources
    from config.settings import settings
    from ingestion.silver.projectors.ai_invocation_projector import fact_key
    from repositories.repos import AgentExecutionRepository
    from shared.store import get_store

    monkeypatch.setattr(
        settings,
        "ai_economics",
        dataclasses.replace(settings.ai_economics, execution_facts_enabled=True),
    )
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    action = f"exec-{uuid.uuid4().hex[:8]}"
    await AgentExecutionRepository().record(
        action, "agent-1", tenant, None, None, "completed", workflow_run_id="run-1"
    )
    await get_store("ai_execution_facts").set(
        fact_key(tenant, "inv-1"),
        _fact("inv-1", tenant_id=tenant, action_id=action, selected_cost=0.25, cost_basis="actual"),
    )
    reader = ExecutionExplainReader(
        RepositoryExplainSources(), clock=FixedClock(datetime(2026, 12, 2, tzinfo=timezone.utc))
    )
    out = await reader.explain(tenant, action, workflow_run_id="run-1")
    assert out["action"]["grade"] == "observed"
    assert [a["invocation_id"] for a in out["attempts"]] == ["inv-1"]
    assert out["cost_total"] == {"amount": "0.25", "currency": "USD"}
    with pytest.raises(ExplainNotFound):
        await reader.explain("tenant-other", action, workflow_run_id=None)
    # Other runs of the same action never crowd this run's attempts out of the read.
    for i in range(202):
        await get_store("ai_execution_facts").set(
            fact_key(tenant, f"old-{i}"),
            _fact(f"old-{i}", tenant_id=tenant, action_id=action, workflow_run_id="run-0",
                  observed_at="2026-11-01T10:00:00+00:00"),
        )
    out = await reader.explain(tenant, action, workflow_run_id="run-1")
    assert [a["invocation_id"] for a in out["attempts"]] == ["inv-1"]


@pytest.mark.asyncio
async def test_an_unresolved_requesting_device_makes_the_explanation_partial():
    sources = FakeSources(
        execution=_execution(delegation_id=None),
        facts=[_paid("inv-1", request_installation_id="inst-gone", executing_installation_id=None)],
    )
    out = await _reader(sources).explain(TENANT, ACTION, workflow_run_id="run-1")
    assert [g["code"] for g in out["gaps"]] == ["installation_unresolved"]
    assert (out["state"], out["reason"]) == ("partial", "installation_unresolved")


class _Catalog(FakeSources):
    """Knows one hosted name, and records what it was asked."""

    asked: list[tuple]

    async def model_record(self, tenant_id: str, provider: str, model: str, at: datetime) -> dict[str, Any]:
        self.asked = [*getattr(self, "asked", []), (tenant_id, provider, model, at.isoformat())]
        self._maybe_fail("model_record")
        return {"state": "listed", "listed_model": "openai/gpt-oss-120b", "revision": None}


@pytest.mark.asyncio
async def test_each_call_says_what_was_known_about_its_model_that_day():
    sources = _Catalog(facts=[_fact("a", provider="deepinfra", model="openai/gpt-oss-120b"), _fact("b", model=None)])
    result = await ExecutionExplainReader(sources).explain(TENANT, ACTION, workflow_run_id="run-1")
    known, unnamed = result["attempts"]
    assert known["model_record"]["listed_model"] == "openai/gpt-oss-120b" and known["model_version"] is None
    assert unnamed["model_record"] is None
    assert sources.asked == [(TENANT, "deepinfra", "openai/gpt-oss-120b", "2026-12-01T10:00:00+00:00")]


@pytest.mark.asyncio
async def test_a_catalog_outage_changes_nothing_else_about_the_run():
    up, down = _Catalog(facts=[_fact("a")]), _Catalog(facts=[_fact("a")], fail=("model_record",))
    first, second = [await ExecutionExplainReader(s, clock=FixedClock(datetime(2026, 12, 2, tzinfo=timezone.utc)))
                     .explain(TENANT, ACTION, workflow_run_id="run-1") for s in (up, down)]
    assert second["attempts"][0].pop("model_record") == {"state": "unavailable"}
    first["attempts"][0].pop("model_record")
    assert first == second
