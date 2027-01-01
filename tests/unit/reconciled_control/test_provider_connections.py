"""Provider connections under the Reconciled Control Plane, from registration to recovery."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from connectors.managed_integrations import scheduler
from connectors.managed_integrations.activation import RuntimeActivationDecision, runtime_capabilities
from connectors.managed_integrations.actuators import registry_with_authorities
from connectors.managed_integrations.change_sets_repository import get_change_set_repository
from connectors.managed_integrations.contracts import ChangeSpec
from connectors.managed_integrations.repository import get_managed_integration_repository
from connectors.provider_runtime.connection import (
    ConnectionOrchestrator,
    ProviderConnection,
    ProviderConnectionRepository,
)
from connectors.provider_runtime.control_plane import (
    NEEDS_A_PERSON,
    ConnectionRecovery,
    connection_evidence,
    register_missing_connections,
)
from shared.integration_contracts.lifecycle import ConnectionState

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
TENANT = "t-conn"


@pytest.fixture(autouse=True)
def _stores(monkeypatch, rcp_flags):
    import repositories.repos as repos

    async def none():
        return None

    for module in ("repository", "change_sets_repository", "execution_records_repository", "admission_repository"):
        monkeypatch.setattr(f"connectors.managed_integrations.{module}.get_pool", none)
    monkeypatch.setattr(repos, "get_pool", none)
    repos._IN_MEMORY_STORES.pop("provider_connections", None)
    rcp_flags(enabled=True, scheduler_enabled=True)
    yield
    repos._IN_MEMORY_STORES.pop("provider_connections", None)


async def _connect(key: str, state: str, *, tenant: str = TENANT, ref: str = "cred", config=None) -> ProviderConnection:
    return await ProviderConnectionRepository().upsert(ProviderConnection(
        connection_id=key, tenant_id=tenant, provider_identity="demo", state=ConnectionState(state),
        credential_ref=ref, config=config or {}))


class _At:
    def __init__(self, state="fully_managed"):
        self.state = state

    async def resolve(self, **_):
        return RuntimeActivationDecision(state=self.state, capabilities=runtime_capabilities(self.state),
                                         blockers=(), global_state=self.state)


async def _sweep(minutes=0, state="fully_managed", registry=None):
    await register_missing_connections()
    return await scheduler.run_scheduler_pass(
        now=NOW + timedelta(minutes=minutes), evidence_loader=connection_evidence,
        activation_resolver=_At(state), registry=registry)


async def test_connections_are_registered_once_and_only_while_the_plane_is_on(rcp_flags):
    await _connect("conn_a", "connected", config={"environment": "sandbox"})
    await _connect("conn_b", "connected")
    rcp_flags(enabled=False)
    assert await register_missing_connections() == 0
    rcp_flags(enabled=True)
    assert await register_missing_connections() == 2
    assert await register_missing_connections() == 0
    rows = {r["managed_integration_id"]: r for r in await get_managed_integration_repository().list(tenant_id=TENANT)}
    assert rows["conn_a"]["environment_id"] == "sandbox" and rows["conn_b"]["environment_id"] == "unknown"
    assert rows["conn_a"]["integration_kind"] == "provider_runtime_connection"


@pytest.mark.parametrize("state,ref,expected", [
    ("connected", "cred", "match"), ("rate_limited", "cred", "match"), ("revoked", "cred", "match"),
    ("disabled", "cred", "match"), ("authorization_pending", "", "match"),
    ("credential_waiting", "", "blocked"), ("failed", "cred", "actionable_drift"), ("failed", "", "actionable_drift"),
    *[(s.value, "cred", "actionable_drift") for s in sorted(NEEDS_A_PERSON)],
])
async def test_each_state_reads_as_what_it_is(state, ref, expected):
    await _connect("conn_s", state, ref=ref)
    summary = await _sweep(state="detect")
    assert summary["errors"] == [] and summary["reconcile_results"]["conn_s"]["result"] == expected


async def test_a_deleted_connection_is_unobserved_and_another_tenants_is_refused():
    await _connect("conn_gone", "connected")
    await _sweep(state="detect")
    await ProviderConnectionRepository().delete("conn_gone")
    summary = await _sweep(10, state="detect")
    assert summary["reconcile_results"]["conn_gone"]["result"] == "unknown"
    await _connect("conn_gone", "connected", tenant="t-other")
    summary = await _sweep(20, state="detect")
    assert "another tenant" in summary["errors"][0]


async def test_a_lasting_problem_is_planned_once_and_again_when_it_returns():
    await _connect("conn_p", "reauthorization_required")
    plans = get_change_set_repository()
    first = await _sweep(0)
    assert len(first["plans_created"]) == 1
    assert first["execution_outcomes"][0]["reached_status"] == "blocked"  # nobody can be notified from here
    again = await _sweep(10)
    assert again["plans_created"] == [] and again["plans_kept"] == 1
    await _connect("conn_p", "connected")
    assert (await _sweep(20))["reconcile_results"]["conn_p"]["result"] == "match"
    await _connect("conn_p", "reauthorization_required")
    assert len((await _sweep(30))["plans_created"]) == 1
    assert len(await plans.list(tenant_id=TENANT)) == 2


async def test_a_resting_plan_is_replaced_once_execution_is_granted():
    await _connect("conn_r", "sync_failed")
    resting = (await _sweep(0, state="plan"))["plans_created"][0]
    assert (await _sweep(10, state="plan"))["plans_kept"] == 1
    granted = await _sweep(20)
    assert len(granted["plans_created"]) == len(granted["execution_outcomes"]) == 1
    assert (await get_change_set_repository().get_by_key(resting))["status"] == "superseded"


async def test_the_sweep_reaches_every_page(monkeypatch):
    monkeypatch.setattr(scheduler, "SWEEP_PAGE", 2)
    for i in range(5):
        await _connect(f"conn_{i}", "connected")
    summary = await _sweep(state="detect")
    assert summary["integrations_scanned"] == len(summary["reconcile_results"]) == 5


class _Plugins:
    def __init__(self, answer):
        self.answer, self.tests = answer, 0

    def get(self, _identity):
        async def test(_context):
            self.tests += 1
            if isinstance(self.answer, Exception):
                raise self.answer
            return SimpleNamespace(success=self.answer)
        return SimpleNamespace(auth=lambda: SimpleNamespace(test=test))


def _recovery(answer):
    plugins = _Plugins(answer)

    async def resolve(_tenant, _ref):
        return None

    return ConnectionRecovery(ConnectionOrchestrator(broker=SimpleNamespace(resolve=resolve)), plugins), plugins


async def test_recovery_waits_for_an_approval():
    await _connect("conn_f", "failed")
    recovery, plugins = _recovery(True)
    summary = await _sweep(registry=registry_with_authorities({"provider_runtime_change": recovery}))
    assert summary["execution_outcomes"][0]["missing_tokens"] == ["gate:simulation"]
    assert plugins.tests == 0


@pytest.mark.parametrize("answer,outcome,state", [
    (True, "applied", "verified"), (False, "applied", "failed"), (RuntimeError("down"), "not_applied", "failed")])
async def test_recovery_tests_the_connection_through_the_runtime(answer, outcome, state):
    await _connect("conn_f", "failed")
    recovery, _ = _recovery(answer)
    change = ChangeSpec(action="provider_runtime_change", target_ref="conn_f")
    assert (await recovery.apply(change, None)).outcome == outcome
    assert (await ProviderConnectionRepository().find("conn_f")).state.value == state
    assert (await recovery.verify(change, None)).technical == ("passed" if state == "verified" else "failed")


async def test_recovery_leaves_a_connection_that_moved_on():
    await _connect("conn_f", "disabled")
    recovery, plugins = _recovery(True)
    result = await recovery.apply(ChangeSpec(action="provider_runtime_change", target_ref="conn_f"), None)
    assert result.outcome == "not_applied" and plugins.tests == 0
