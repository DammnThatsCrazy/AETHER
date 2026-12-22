"""Observed approval decisions (observation only): exact execution links."""

from __future__ import annotations

from typing import Any

import pytest

import actions.agent.observed_approvals as observed
import repositories.repos as repos_module

TENANT = "tenant-a"


class FakeExecutions:
    rows: dict[str, dict[str, Any]] = {}

    async def find_by_id(self, execution_id: str):
        return self.rows.get(execution_id)

    async def record_if_unchanged(self, existing, **kwargs: Any):
        if self.rows.get(kwargs["execution_id"]) is not existing:
            return None
        self.rows[kwargs["execution_id"]] = dict(kwargs)
        return self.rows[kwargs["execution_id"]]


class FakeStore:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.versions: dict[str, int] = {}

    async def get(self, key: str):
        return self.rows.get(key)

    async def set(self, key: str, value: dict, ttl_seconds: int = 0):
        self.rows[key] = dict(value)
        self.versions[key] = self.versions.get(key, 0) + 1

    async def get_versioned(self, key: str):
        return (dict(self.rows[key]) if key in self.rows else None), self.versions.get(key, 0)

    async def set_if_unchanged(self, key: str, value: dict, token: Any, ttl_seconds: int = 0):
        if self.versions.get(key, 0) != token:
            return False
        await self.set(key, value)
        return True


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    FakeExecutions.rows = {"run-1": {"execution_id": "run-1", "tenant_id": TENANT, "agent_id": "agent-a",
                                      "status": "succeeded", "workflow_run_id": "wf-run-1"}}
    monkeypatch.setattr(repos_module, "AgentExecutionRepository", FakeExecutions)
    fake = FakeStore()
    monkeypatch.setattr(observed, "_store", lambda: fake)
    return fake


def _event(**overrides: Any) -> dict[str, Any]:
    properties = {"runId": "run-1", "approvalId": "apr-1", "decisionId": "dec-1", "decision": "approve",
                  "decidedBy": "user-1", "decidedAt": "2026-12-01T10:00:00Z"}
    properties.update(overrides)
    return {"type": "approval_resolved", "messageId": "evt-1", "properties": properties}


@pytest.mark.asyncio
async def test_reported_decision_is_recorded_and_linked_to_its_exact_execution(store: FakeStore) -> None:
    decision = await observed.record_observed_approval(_event(), tenant_id=TENANT)

    assert decision is not None
    assert decision["evidence_basis"] == "source_reported_approval_decision"
    assert decision["source_event_id"] == "evt-1"
    assert store.rows[f"{TENANT}:dec-1"]["execution_id"] == "run-1"
    row = FakeExecutions.rows["run-1"]
    assert (row["approval_id"], row["approval_decision_id"]) == ("apr-1", "dec-1")
    # The execution's own status and outcome are untouched: an approval is
    # never derived from, nor written into, the execution's result.
    assert row["status"] == "succeeded"


@pytest.mark.asyncio
async def test_unknown_execution_or_other_tenant_is_not_linked(store: FakeStore) -> None:
    assert await observed.record_observed_approval(_event(runId="run-404"), tenant_id=TENANT) is None
    assert await observed.record_observed_approval(_event(), tenant_id="tenant-b") is None
    assert store.rows == {}


@pytest.mark.asyncio
async def test_execution_with_another_approval_keeps_it(store: FakeStore) -> None:
    FakeExecutions.rows["run-1"].update({"approval_id": "apr-0", "approval_decision_id": "dec-0"})

    assert await observed.record_observed_approval(_event(), tenant_id=TENANT) is None
    assert FakeExecutions.rows["run-1"]["approval_id"] == "apr-0"


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [{"decision": "maybe"}, {"decidedBy": None}, {"decisionId": ""},
                                      {"decidedAt": "not-a-time"}])
async def test_incomplete_reports_are_skipped(store: FakeStore, override: dict[str, Any]) -> None:
    assert await observed.record_observed_approval(_event(**override), tenant_id=TENANT) is None
    assert "approval_id" not in FakeExecutions.rows["run-1"]


@pytest.mark.asyncio
async def test_a_reused_decision_id_for_another_execution_is_rejected(store: FakeStore) -> None:
    store.rows[f"{TENANT}:dec-1"] = {"tenant_id": TENANT, "decision_id": "dec-1", "approval_id": "apr-9",
                                     "execution_id": "run-9"}

    assert await observed.record_observed_approval(_event(), tenant_id=TENANT) is None
    assert "approval_id" not in FakeExecutions.rows["run-1"]


@pytest.mark.asyncio
async def test_concurrent_reports_reusing_a_decision_id_link_only_one_execution(store: FakeStore) -> None:
    import asyncio

    FakeExecutions.rows["run-2"] = {"execution_id": "run-2", "tenant_id": TENANT, "agent_id": "agent-a",
                                    "status": "succeeded", "workflow_run_id": "wf-run-2"}
    first = _event()
    second = _event()
    second["properties"] = {**second["properties"], "runId": "run-2"}
    # Both reports read an empty decision key before either writes it.
    real_get = store.get_versioned
    gate = asyncio.Event()
    readers = 0

    async def racing_get(key: str):
        nonlocal readers
        result = await real_get(key)
        readers += 1
        if readers == 2:
            gate.set()
        await gate.wait()
        return result

    store.get_versioned = racing_get
    results = await asyncio.gather(
        observed.record_observed_approval(first, tenant_id=TENANT),
        observed.record_observed_approval(second, tenant_id=TENANT),
    )
    store.get_versioned = real_get
    assert sum(result is not None for result in results) == 1
    linked = [row["execution_id"] for row in FakeExecutions.rows.values() if row.get("approval_decision_id")]
    assert linked == [store.rows[f"{TENANT}:dec-1"]["execution_id"]]


@pytest.mark.asyncio
async def test_a_store_without_conditional_writes_links_nothing(store: FakeStore) -> None:
    async def unsupported(key: str):
        raise NotImplementedError

    store.get_versioned = unsupported
    assert await observed.record_observed_approval(_event(), tenant_id=TENANT) is None
    assert not any(row.get("approval_decision_id") for row in FakeExecutions.rows.values())
