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
