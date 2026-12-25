from __future__ import annotations

from datetime import datetime, timedelta, timezone

from actions.origin import coverage as coverage_mod
from actions.origin.coverage import origin_coverage
from actions.origin.receipts import mint_receipt, record_receipt_use

from .test_ingest import rec
from .test_resolver import put

START = datetime(2026, 12, 18, tzinfo=timezone.utc)
END = datetime(2026, 12, 20, tzinfo=timezone.utc)


async def test_coverage_counts_states_per_hop(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("initiation", "i1"))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", request_id="r1",
                                               parent_refs=[{"relation": "initiated_by", "ref": "i1"}]))
    await put(service, keyring, tenant_id, rec("application_entry", "e2", request_id="r2"))
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["entries_considered"] == 2 and out["sampled"] is False
    assert out["by_hop"]["application_entry"] == {"unknown": 2}  # no authenticated caller reported
    assert out["by_hop"]["initiation"] == {"unknown": 1, "missing": 1}
    assert out["no_initiation"] == 1 and out["user_unknown"] == 2


async def test_coverage_ignores_entries_outside_window(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("application_entry", "old", occurred_at="2026-01-01T00:00:00Z"))
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["entries_considered"] == 0


async def test_coverage_counts_replays_and_child_model_unknown(service, keyring, tenant_id):
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience="shop-app", request_id="req-1")
    await record_receipt_use(service.keys, tenant_id, receipt.receipt_id, "x", "req-OTHER")
    await put(service, keyring, tenant_id, rec("run", "child", root_task="ctk_rootrootrootroot", child_task="c1"))
    await put(service, keyring, tenant_id, rec("application_entry", "e1", receipt=receipt.token,
                                               parent_refs=[{"relation": "entered_from", "ref": "child"}]))
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["receipts_replayed"] == 1 and out["child_model_unknown"] == 1


async def test_coverage_samples_beyond_cap(service, keyring, tenant_id, monkeypatch):
    monkeypatch.setattr(coverage_mod, "MAX_ENTRIES", 3)
    for i in range(5):
        await put(service, keyring, tenant_id, rec("application_entry", f"e{i}", request_id=f"r{i}"))
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["sampled"] is True and out["entries_considered"] == 3


async def test_unknown_labels_listed(service, keyring, tenant_id):
    for i, producer in enumerate(["Zeta Agent", "Zeta Agent", "Claude Desktop"]):
        await put(service, keyring, tenant_id, rec("initiation", f"i{i}", producer=producer))
        await put(service, keyring, tenant_id, rec("application_entry", f"e{i}", request_id=f"r{i}",
                                                   parent_refs=[{"relation": "initiated_by", "ref": f"i{i}"}]))
    out = await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True)
    assert out["unknown_labels"] == [{"label": "zeta agent", "count": 2}]


def test_coverage_window_over_31_days_is_422(origin_client):
    base = "/v1/observability/agent/origins/coverage"
    assert origin_client.get(base, params={"from": "2026-01-01T00:00:00Z", "to": "2026-03-01T00:00:00Z"}).status_code == 422
    assert origin_client.get(base, params={"from": "2026-12-19T00:00:00Z", "to": "2026-12-18T00:00:00Z"}).status_code == 422
    ok = origin_client.get(base)
    assert ok.status_code == 200 and ok.json()["data"]["window"]["days"] == 7
    assert origin_client.get(base, params={"from": "garbage"}).status_code == 422


def test_window_default_is_seven_days():
    start, end = coverage_mod.parse_window(None, None, now=END)
    assert end - start == timedelta(days=7)


# ── Is anything reporting origins while agents work? (WO-25) ─────────


async def _work(tenant_id, task, at):
    from ingestion.silver import writer
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

    result = AgentExecutionProjector().project({
        "messageId": f"{task}-{at}", "type": "agent_task_started", "tenantId": tenant_id, "timestamp": at,
        "properties": {"agentId": "a1", "taskId": task}})
    await writer.SilverFactWriter()._persist_generic(result.table, result.rows)


async def _reporting(tenant_id):
    return (await origin_coverage(tenant_id, start=START, end=END, caller_is_admin=True))["reporting"]


async def test_work_with_no_origin_records_is_reported_as_silent(tenant_id):
    await _work(tenant_id, "t1", "2026-12-18T10:00:00Z")
    await _work(tenant_id, "t1", "2026-12-18T11:00:00Z")
    await _work(tenant_id, "t2", "2026-12-19T10:00:00Z")
    await _work(tenant_id, "t0", "2026-12-01T10:00:00Z")  # before the window
    await _work(tenant_id + "x", "t9", "2026-12-19T10:00:00Z")  # another workspace
    out = await _reporting(tenant_id)
    assert (out["state"], out["agent_tasks"], out["origin_records"]) == ("silent", 2, 0)
    assert out["tasks_complete"] is True and out["next_step"]


async def test_records_that_stop_while_work_goes_on_are_noticed(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("initiation", "i1", occurred_at="2026-12-18T01:00:00Z"))
    await _work(tenant_id, "t1", "2026-12-18T02:00:00Z")
    assert (await _reporting(tenant_id))["state"] == "reporting"
    await _work(tenant_id, "t2", "2026-12-19T12:00:00Z")
    out = await _reporting(tenant_id)
    assert (out["state"], out["tasks_after_last_record"]) == ("stopped", 1)
    assert out["last_record_at"].startswith("2026-12-18T01:00:00")


async def test_a_workspace_where_nothing_happened_is_quiet_not_silent(tenant_id):
    out = await _reporting(tenant_id)
    assert (out["state"], out["agent_tasks"]) == ("quiet", 0) and out["next_step"] is None


async def test_unreadable_work_is_unknown_not_quiet(tenant_id, monkeypatch):
    async def fail(*_args, **_kwargs):
        raise ConnectionError("store")

    monkeypatch.setattr(coverage_mod, "_agent_tasks", fail)
    out = await _reporting(tenant_id)
    assert (out["state"], out["agent_tasks"]) == ("unknown", None)


async def test_records_that_were_not_all_read_are_unknown_not_missing(service, keyring, tenant_id, monkeypatch):
    await put(service, keyring, tenant_id, rec("initiation", "old", occurred_at="2026-12-18T01:00:00Z"))
    await put(service, keyring, tenant_id, rec("initiation", "n1", occurred_at="2027-02-01T01:00:00Z"))
    await put(service, keyring, tenant_id, rec("initiation", "n2", occurred_at="2027-02-01T02:00:00Z"))
    await _work(tenant_id, "t1", "2026-12-18T02:00:00Z")
    monkeypatch.setattr(coverage_mod, "PAGE", 1)
    monkeypatch.setattr(coverage_mod, "MAX_SCAN", 2)
    out = await _reporting(tenant_id)
    assert (out["state"], out["records_complete"]) == ("unknown", False)
    assert "origin records" in out["next_step"].lower()
    monkeypatch.setattr(coverage_mod, "MAX_SCAN", 10)
    out = await _reporting(tenant_id)
    assert (out["state"], out["records_complete"]) == ("reporting", True)


# ── What providers say happened, and the check that nobody has to ask for ─────────


async def _provider(service, tenant_id, name, at, *, role="system_of_record", provider="stripe"):
    from shared.integration_contracts.correlation import CorrelationObservation

    await service.observations.save(CorrelationObservation(
        tenant_id=tenant_id, observation_id=name, source_role=role, occurred_at=at,
        provider_family=provider), provider=provider, kind="payment")


async def test_what_providers_recorded_is_counted_by_itself(service, tenant_id):
    for n, (at, role, provider) in enumerate([
            ("2026-12-18T10:00:00Z", "system_of_record", "stripe"), ("2026-12-18T11:00:00Z", "system_of_record", "shopify"),
            ("2026-12-18T12:00:00Z", "system_of_record", "stripe"), ("2026-12-18T12:00:00Z", "agent_runtime", "openai"),
            ("2026-12-01T12:00:00Z", "system_of_record", "stripe")]):
        await _provider(service, tenant_id, f"o{n}", at, role=role, provider=provider)
    await _provider(service, tenant_id + "x", "other", "2026-12-18T10:00:00Z")
    out = await _reporting(tenant_id)
    assert out["provider_outcomes"] == {"count": 3, "by_provider": {"shopify": 1, "stripe": 2}, "complete": True}
    # Something did happen, so this is not a quiet workspace; whether an agent did it is not known.
    assert out["state"] == "outcomes_only" and "cannot tell" in out["next_step"]


async def test_requests_runs_and_results_are_counted_apart(service, keyring, tenant_id):
    await put(service, keyring, tenant_id, rec("run", "run-1", root_task="ctk_rootrootrootroot", child_task="c1"))
    for name, request in (("a1", "r1"), ("a2", "r1"), ("a3", "r2")):   # one request was tried twice
        await put(service, keyring, tenant_id, rec("application_entry", name, request_id=request))
    out = await _reporting(tenant_id)
    assert (out["attempts"], out["unique_requests"], out["active_runs"], out["origin_records"]) == (3, 2, 1, 4)


async def test_outcomes_that_could_not_be_read_are_unknown(tenant_id, monkeypatch):
    async def fail(*_args, **_kwargs):
        raise ConnectionError("store")

    monkeypatch.setattr(coverage_mod, "_provider_outcomes", fail)
    out = await _reporting(tenant_id)
    assert out["provider_outcomes"] == {"count": None, "by_provider": {}, "complete": False} and out["state"] == "unknown"


async def test_workspaces_whose_reports_stopped_are_found_without_anybody_asking(service, keyring, tenant_id, monkeypatch):
    sent = {}
    name = "agent_origin_workspaces_not_reporting"
    monkeypatch.setattr(coverage_mod.metrics, "gauge", lambda gauge, value, labels=None: sent.update(
        {(gauge, *(labels or {}).values()): value} if gauge == name else {}))
    silent, stopped, quiet = tenant_id, tenant_id + "-b", tenant_id + "-c"
    await _work(silent, "t1", "2026-12-19T10:00:00Z")
    await put(service, keyring, stopped, rec("initiation", "i1", occurred_at="2026-12-18T01:00:00Z"))
    await _work(stopped, "t2", "2026-12-19T12:00:00Z")
    found = await coverage_mod.check_reporting([silent, stopped, quiet], now=END)
    assert found == {"silent": 1, "stopped": 1, "unknown": 0}
    assert sent == {(name, "silent"): 1, (name, "stopped"): 1, (name, "unknown"): 0}
    assert (await coverage_mod.check_reporting([quiet], now=END))["silent"] == 0 and sent[(name, "silent")] == 0


async def test_the_repair_worker_checks_every_workspace_with_a_registered_agent(monkeypatch):
    from types import SimpleNamespace

    from actions.agent import deployments
    from actions.agent_correlation import repair

    asked = []

    async def deployed():
        return [{"tenant_id": "b"}, {"tenant_id": "a"}, {"tenant_id": "b"}, {}]

    async def check(tenants, **_kwargs):
        asked.extend(tenants)
        return {}

    monkeypatch.setattr(deployments, "get_deployment_repository", lambda: SimpleNamespace(list_all=deployed))
    monkeypatch.setattr(coverage_mod, "check_reporting", check)
    await repair.check_origins()
    assert asked == ["a", "b"]
