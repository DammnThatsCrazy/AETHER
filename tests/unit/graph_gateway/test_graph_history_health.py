"""Graph history health for Kyber: latest parity status, tenant and fleet reads, routes."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "api"))

from graph.temporal360 import history_health as H  # noqa: E402


class _Repo:
    def __init__(self, rows=None):
        self.rows = dict(rows or {})

    async def find_by_id(self, key):
        return self.rows.get(key)

    async def insert(self, key, row):
        self.rows[key] = dict(row)

    async def update(self, key, row):
        self.rows[key] = dict(row)

    async def find_many(self, filters=None, limit=100):
        return list(self.rows.values())[:limit]


class _Checkpoints:
    async def list_for_tenant(self, tenant_id):
        return [{"ledger_offset": 900, "row_count": 900, "digest": "d9"}]


def _result(tenant, passed=True, **extra):
    return {"tenant_id": tenant, "ledger_rows": 900, "last_offset": 900, "ledger_digest": "L",
            "projection_digest": "L" if passed else "P", "parity_verified": passed,
            "digest_verified": passed, "truncated": False, **extra}


async def test_every_run_is_recorded_and_failures_are_counted():
    repo = _Repo()
    await H.record_parity_status(_result("t1", passed=False), repo=repo)
    row = await H.record_parity_status(_result("t1", passed=False), repo=repo)
    assert row["passed"] is False and row["consecutive_failures"] == 2 and row["runs"] == 2
    row = await H.record_parity_status(_result("t1", enforcement={"promoted": True}), repo=repo)
    assert row["passed"] is True and row["consecutive_failures"] == 0 and row["promoted"] is True
    # No payloads, only digests and counts.
    assert set(row) <= {"tenant_id", "ledger_rows", "last_offset", "ledger_digest", "projection_digest",
                        "parity_verified", "digest_verified", "truncated", "checkpoint_id", "passed",
                        "ran_at", "runs", "consecutive_failures", "promoted"}


async def test_a_truncated_ledger_never_counts_as_passed():
    row = await H.record_parity_status(_result("t1", truncated=True), repo=_Repo())
    assert row["passed"] is False


async def test_tenant_health_is_ready_only_when_enforced_and_verified(monkeypatch):
    from graph.temporal360 import enforcement

    async def mode(global_mode, tenant_id, *, auto_enforce):
        return "enforce" if tenant_id == "t-ok" else global_mode

    monkeypatch.setattr(enforcement, "effective_mode", mode)
    status = _Repo({"t-ok": {**_result("t-ok"), "passed": True},
                    "t-bad": {**_result("t-bad", passed=False), "passed": False}})
    ok = await H.tenant_history_health("t-ok", status_repo=status, promotions=_Repo({"t-ok": {"tenant_id": "t-ok"}}),
                                       checkpoints=_Checkpoints())
    assert ok["ready"] is True and ok["blocking"] == [] and ok["checkpoints"][0]["ledger_offset"] == 900
    bad = await H.tenant_history_health("t-bad", status_repo=status, promotions=_Repo(), checkpoints=_Checkpoints())
    assert bad["ready"] is False and "last_parity_failed" in bad["blocking"]
    assert any(b.startswith("gateway_") for b in bad["blocking"])
    none = await H.tenant_history_health("t-new", status_repo=status, promotions=_Repo(), checkpoints=_Checkpoints())
    assert "no_parity_run" in none["blocking"]


async def test_fleet_lists_failures_after_promotion_first():
    status = _Repo({"a": {"tenant_id": "a", "passed": True}, "b": {"tenant_id": "b", "passed": False},
                    "c": {"tenant_id": "c", "passed": True}})
    promotions = _Repo({"c": {"tenant_id": "c", "promoted_at": "x", "last_parity_failed": {"at": "y"}},
                        "a": {"tenant_id": "a", "promoted_at": "x"}})
    fleet = await H.fleet_history_health(status_repo=status, promotions=promotions)
    assert [t["tenant_id"] for t in fleet["tenants"]] == ["c", "b", "a"]
    assert fleet["totals"] == {"tenants": 3, "promoted": 2, "failing": 1, "failed_after_promotion": 1}


async def test_the_parity_job_records_the_status(monkeypatch):
    from graph.temporal360 import enforcement, parity

    recorded = []

    async def verify(tenant_id, **_):
        return _result(tenant_id, passed=False)

    async def promote(result, **_):
        return {"promoted": False}

    async def record(result, **_):
        recorded.append(result)
        return {}

    monkeypatch.setattr(parity, "verify_history_parity", verify)
    monkeypatch.setattr(enforcement, "record_parity_result", promote)
    monkeypatch.setattr(H, "record_parity_status", record)
    from workers.jobs.handlers import HANDLER_REGISTRY

    HANDLER_REGISTRY.pop(parity.HISTORY_PARITY_JOB_TYPE, None)
    parity.register_history_parity_handler()
    handler = HANDLER_REGISTRY[parity.HISTORY_PARITY_JOB_TYPE]
    handle = getattr(handler, "handler", handler)
    outcome = await handle({}, SimpleNamespace(tenant_id="t9"))
    assert outcome.status == "failed" and recorded and recorded[0]["tenant_id"] == "t9"


def test_the_routes_are_operator_only_and_declared():
    import yaml

    from graph.temporal360 import kyber_routes
    from governance.security.request_context import require_kyber_operator

    for route in kyber_routes.router.routes:
        assert any(dep.call is require_kyber_operator for dep in route.dependant.dependencies), route.path
    declared = {r["route"] for r in yaml.safe_load((ROOT / "config/route_registry.yaml").read_text())["kyber_routes"]}
    assert {"GET /v1/kyber/graph-history", "GET /v1/kyber/graph-history/tenants/{tenant_id}",
            "POST /v1/kyber/graph-history/tenants/{tenant_id}/parity"} <= declared
