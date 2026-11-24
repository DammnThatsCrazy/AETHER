"""WO-10: Kyber lineage fleet status and the investigation workflow."""
from __future__ import annotations

import pytest

from actions.agent_lineage import fleet as F


class _Repo:
    def __init__(self):
        self.rows = {}

    async def find_by_id(self, key):
        return self.rows.get(key)

    async def insert(self, key, row):
        self.rows[key] = dict(row)

    async def update(self, key, row):
        self.rows[key] = dict(row)

    async def delete(self, key):
        return self.rows.pop(key, None) is not None

    async def find_many(self, filters=None, limit=100):
        return [r for r in self.rows.values()
                if not filters or all(r.get(k) == v for k, v in filters.items())][:limit]


async def test_every_reconcile_is_recorded_and_failures_keep_the_last_good_figures():
    repo = _Repo()
    await F.record_reconcile("t1", {"mode": "full", "facts_applied": 10, "restatements": 2, "agents": 7},
                             repo=repo)
    failed = await F.record_reconcile("t1", None, error="TimeoutError", repo=repo)
    assert failed["last_ok"] is False and failed["consecutive_failures"] == 1
    assert failed["facts_applied"] == 10 and failed["runs"] == 2 and failed["stats"] == {"agents": 7}
    ok = await F.record_reconcile("t1", {"mode": "incremental", "facts_applied": 1}, repo=repo)
    assert ok["consecutive_failures"] == 0 and ok["last_ok"] is True


async def test_the_fleet_lists_failing_tenants_first():
    repo = _Repo()
    await F.record_reconcile("a", {"restatements": 9}, repo=repo)
    await F.record_reconcile("b", None, error="X", repo=repo)
    await F.record_reconcile("c", {"restatements": 1}, repo=repo)
    fleet = await F.fleet_status(repo=repo)
    assert [t["tenant_id"] for t in fleet["tenants"]] == ["b", "a", "c"]
    assert fleet["totals"]["failing"] == 1 and fleet["totals"]["restatements"] == 10


class _Service:
    def __init__(self, clusters):
        self.clusters = clusters

    async def investigation(self, tenant_id, principal):
        return {"summary": {"agent_count": 12}, "linkage": {"inferred_links": 11}, "risk": {"temporal": {}},
                "clusters": {"items": self.clusters}}


def _cluster(cid, verified=False):
    return {"cluster_id": cid, "kind": "agent_fleet", "member_count": 6,
            "attribution_class": "verified" if verified else "inferred",
            "implies_common_control": verified, "sample_agent_ids": [f"{cid}-a1", f"{cid}-a2"]}


async def test_opening_freezes_the_read_and_clusters_become_hypotheses():
    repo = _Repo()
    case = await F.open_investigation("t1", "person-1", operator="op@k", service=_Service(
        [_cluster("c1"), _cluster("c2", verified=True)]), repo=repo)
    assert case["status"] == "open" and case["snapshot"]["cluster_count"] == 2
    assert [h["state"] for h in case["hypotheses"]] == ["inferred", "verified"]
    empty = await F.open_investigation("t1", "person-2", operator="op", service=_Service([]), repo=repo)
    assert empty["status"] == "closed" and empty["closed_reason"] == "no_cluster_to_investigate"


async def test_confirming_control_needs_evidence_and_never_upgrades_the_inference():
    repo = _Repo()
    case = await F.open_investigation("t1", "person-1", operator="op", service=_Service(
        [_cluster("c1"), _cluster("c2")]), repo=repo)
    hid = case["hypotheses"][0]["hypothesis_id"]
    with pytest.raises(F.InvestigationError, match="evidence"):
        await F.conclude("t1", case["id"], hid, conclusion="confirmed_common_control", reviewer="r", repo=repo)
    with pytest.raises(F.InvestigationError):
        await F.conclude("t1", case["id"], hid, conclusion="obviously_guilty", reviewer="r", repo=repo)
    with pytest.raises(LookupError):
        await F.conclude("other-tenant", case["id"], hid, conclusion="dismissed", reviewer="r", repo=repo)
    case = await F.conclude("t1", case["id"], hid, conclusion="confirmed_common_control", reviewer="r",
                            evidence_refs=["doc:contract-1"], repo=repo)
    first = case["hypotheses"][0]
    assert first["state"] == "inferred"  # the engine's derivation is unchanged
    assert first["conclusion"]["claim_state"] == "reviewer_asserted"
    assert first["conclusion"]["projection_changed"] is False and case["status"] == "open"
    case = await F.conclude("t1", case["id"], case["hypotheses"][1]["hypothesis_id"],
                            conclusion="dismissed", reviewer="r", repo=repo)
    assert case["status"] == "closed"
    with pytest.raises(F.InvestigationError, match="closed"):
        await F.conclude("t1", case["id"], hid, conclusion="dismissed", reviewer="r", repo=repo)


async def test_erasure_removes_cases_about_the_principal_or_naming_its_agents():
    repo = _Repo()
    a = await F.open_investigation("t1", "person-1", operator="op", service=_Service([_cluster("c1")]), repo=repo)
    b = await F.open_investigation("t1", "person-2", operator="op", service=_Service([_cluster("c9")]), repo=repo)
    assert await F.erase_investigations("t1", ["c9-a2"], repo=repo) == 1
    assert set(repo.rows) == {a["id"]}
    assert await F.erase_investigations("t1", ["person-1"], repo=repo) == 1 and not repo.rows
    assert b["id"] not in repo.rows


def test_the_kyber_routes_are_operator_gated():
    import inspect

    from actions.agent_lineage import routes

    for name in ("kyber_lineage_fleet", "kyber_open_investigation", "kyber_list_investigations",
                 "kyber_get_investigation", "kyber_conclude"):
        assert "_operator(request)" in inspect.getsource(getattr(routes, name)), name
