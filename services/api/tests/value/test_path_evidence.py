"""Disputes and risk findings on the exact transfers of a trace (WO-46, WO-52)."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from intelligence.risk360.assessment_producer import assess_round_trip_flow_paths
from intelligence.risk360.store import RiskSignalRepository
from journeys.measurement.repositories import adjustment_repo, conversion_repo
from repositories.repos import FlowTracePathRepository, TransferRepository, reset_in_memory_stores
from shared.auth.auth import Role, TenantContext
from value.flow_trace import path_evidence, routes
from value.flow_trace.traversal import FlowTraceEngine

T = "t-paths"
AT = "2026-12-01T10:0{}:00+00:00"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.setattr(adjustment_repo, "_local_store", {})
    monkeypatch.setattr(conversion_repo, "_local_store", {})
    monkeypatch.setattr(routes, "_require_feature", lambda: None)


def tenant(*permissions, name=T):
    return TenantContext(tenant_id=name, user_id="u", role=Role.VIEWER, permissions=list(permissions or ("fraud:read",)))


async def move(ref, src, dst, amount, *, event=None, minute=0, name=T):
    await TransferRepository().insert(ref, {
        "transfer_id": ref, "tenant_id": name, "from_entity_id": src, "to_entity_id": dst, "asset_id": "USD",
        "amount": amount, "occurred_at": AT.format(minute), "attributed_event_id": event})


async def dispute(event, amount, *, name=T):
    """A purchase reported by ``event`` and a chargeback on it."""
    conversion, ref = str(uuid4()), str(uuid4())
    conversion_repo._local_store[conversion] = {"tenant_id": name, "conversion_id": conversion, "source_event_id": event}
    await adjustment_repo.AdjustmentRepository().append({
        "tenant_id": name, "adjustment_id": ref, "conversion_id": conversion, "adjustment_type": "chargeback", "amount": f"-{amount}",
        "currency": "USD", "occurred_at": AT.format(9), "idempotency_key": ref})
    return ref


async def trace(anchor="A", name=T, direction="downstream"):
    result = await FlowTraceEngine(TransferRepository()).trace(tenant_id=name, anchor_entity_id=anchor, direction=direction, max_hops=5)
    kept = []
    for path in result["paths"]:
        kept.append(await FlowTracePathRepository().create({
            "id": path.id, "trace_id": "tr", "tenant_id": name, "path_nodes": path.path_nodes, "path_edges": path.path_edges,
            "contains_cycle": path.contains_cycle}))
    return kept


async def test_two_hops_keep_three_accounts_and_two_transfers_and_claim_no_reuse():
    await move("in", "A", "B", "100")
    await move("out", "B", "C", "8", minute=1)
    (path,) = await trace()
    assert (path["path_nodes"], path["path_edges"]) == (["A", "B", "C"], ["in", "out"])
    seen = await path_evidence.evidence_of(tenant(), [path])
    # The middle account's USD 8 payment is there, and nothing says that it came out of the USD 100.
    assert seen["same_money"] == "not_known"
    assert seen["moved"] == {"USD": "108"} and (seen["disputed"], seen["loss"]) == ({}, None)


async def test_a_parallel_transfer_keeps_its_own_dispute():
    await move("one", "A", "B", "10", event="buy-1")
    await move("two", "A", "B", "20", event="buy-2")
    ref = await dispute("buy-2", "20")
    seen = await path_evidence.evidence_of(tenant(), await trace())
    assert {t["id"]: t["disputes"] for t in seen["transfers"]} == {"one": [], "two": [ref]}


async def test_one_dispute_on_two_paths_is_counted_once_and_its_neighbour_gets_no_finding():
    await move("in", "A", "B", "100", event="buy")
    await move("left", "B", "C", "30", minute=1)
    await move("right", "B", "D", "20", minute=1)
    ref = await dispute("buy", "100")
    await RiskSignalRepository().insert("sig", {
        "signal_id": "sig", "tenant_id": T, "subject_kind": "entity", "subject_id": "B", "risk_dimension": "payment",
        "claim_state": "observed", "source": "tenant.reported_chargeback", "evidence_refs": [{"id": "in"}]})
    paths = await trace()
    assert len(paths) == 2
    seen = await path_evidence.evidence_of(tenant(), paths)
    assert [(d["id"], len(d["paths"]), d["transfers"]) for d in seen["disputes"]] == [(ref, 2, ["in"])]
    assert seen["disputed"] == {"USD": "100"} and seen["moved"] == {"USD": "150"}
    assert (seen["loss"], seen["loss_reason"]) == (None, "a_dispute_is_not_a_final_loss")
    assert {a["id"]: [f["id"] for f in a["findings"]] for a in seen["accounts"]} == {"A": [], "B": ["sig"], "C": [], "D": []}


async def test_a_round_trip_cites_the_transfers_of_its_own_path_even_beside_a_parallel_one():
    await move("there", "A", "B", "100")
    await move("also", "A", "B", "5")
    await move("back", "B", "A", "90", minute=1)
    paths = [p for p in await trace() if p["path_edges"] == ["there", "back"]]
    assert len(paths) == 1
    assert await assess_round_trip_flow_paths(tenant_id=T, paths=paths) == 3
    (signal,) = await RiskSignalRepository().list_by_subject(T, "entity", "A")
    assert [e["id"] for e in signal["evidence_refs"]] == ["there", "back"]


async def test_a_round_trip_found_by_looking_back_is_assessed_too():
    # Looking back from A, the path is read in payment order: it opens at A and is fed onwards to nobody.
    await move("there", "A", "B", "100")
    await move("back", "B", "A", "90", minute=1)
    paths = [p for p in await trace(direction="upstream") if p["contains_cycle"]]
    assert paths and await assess_round_trip_flow_paths(tenant_id=T, paths=paths) == 3


async def test_a_step_whose_transfer_is_gone_or_moved_is_not_replaced_by_another():
    await move("one", "A", "B", "10")
    assert await path_evidence.transfers_on(T, [("A", "B", "gone")]) == ([], "financial_transfer_edge_missing")
    assert await path_evidence.transfers_on(T, [("B", "C", "one")]) == ([], "financial_transfer_edge_mismatch")
    seen = await path_evidence.evidence_of(tenant(), [{"id": "p", "path_nodes": ["A", "B"], "path_edges": ["gone"]}])
    assert (seen["missing"], seen["transfers"]) == (["gone"], [])


async def test_every_possible_explanation_is_named_and_none_is_chosen(monkeypatch):
    for n, payee in enumerate("BCD"):
        await move(f"to-{payee}", "A", payee, "10", minute=n)
    await move("back", "B", "A", "10", minute=5)
    paths = await trace()

    class Store:
        async def list(self, _):
            return [{"run_id": "r"}]

        async def get(self, *_):
            pair = [{"subject_id": "B"}, {"subject_id": "C"}]
            return {"withheld": None, "run": {"episodes": [
                {"episode_id": "e1", "classification": "coordinated", "adopters": pair},
                {"episode_id": "e2", "classification": "organic", "adopters": pair},
                {"episode_id": "e3", "classification": "organic", "adopters": pair[:1]}]}}

    from config import settings as config

    monkeypatch.setattr(config, "settings", SimpleNamespace(social360=SimpleNamespace(propagation_lens_enabled=True)))
    accounts = list("ABCD")
    refused = await path_evidence.moved_together(tenant(), accounts, store=Store())
    assert refused == {"state": "not_permitted"}
    allowed = await path_evidence.moved_together(tenant("analytics", "derivatives:read"), accounts, store=Store())
    assert (allowed["coordinated_activity"], allowed["same_market_move"]) == (["e1"], ["e2"])
    transfers = {r["transfer_id"]: r for r in await TransferRepository().by_ids(T, ["to-B", "to-C", "to-D", "back"])}
    found = path_evidence.place(paths, transfers, together=allowed)["explanations"]
    assert {e["kind"]: e["state"] for e in found} == dict.fromkeys(
        ("circular_funding", "one_common_source", "coordinated_activity", "same_market_move"), "found")
    assert "chosen" not in found[0]


async def test_a_partial_trace_never_says_that_something_was_not_found():
    await move("one", "A", "B", "10")
    seen = await path_evidence.evidence_of(tenant(), await trace(), partial=True)
    assert {e["kind"]: e["state"] for e in seen["explanations"]}["circular_funding"] == "not_known"


async def test_a_record_leads_back_to_its_paths_and_never_to_another_tenants():
    await move("one", "A", "B", "10", event="buy")
    await move("theirs", "A", "B", "10", event="buy", name="other")
    ref, (path,) = await dispute("buy", "10"), await trace()
    for named, kind in (("one", "transfer"), ("buy", "purchase"), (ref, "dispute")):
        back = await path_evidence.paths_holding(T, named)
        assert (back["kind"], [p["id"] for p in back["paths"]]) == (kind, [path["id"]])
    assert (await path_evidence.paths_holding(T, "theirs"))["kind"] == "not_found"
    assert (await path_evidence.paths_holding("other", ref))["kind"] == "not_found"
