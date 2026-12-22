"""A fund trace follows every transfer by its own ID and asset."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from value.flow_trace.scoring import score_path
from value.flow_trace.traversal import FlowTraceEngine


class Ledger:
    """The transfer store, read by equality filters like the real one."""

    def __init__(self, rows, *, reverse=False):
        self.rows = [
            {"id": i, "transfer_id": i, "tenant_id": "demo", "from_entity_id": s,
             "to_entity_id": d, "amount": a, "asset_id": asset}
            for i, s, d, a, asset in rows
        ]
        if reverse:
            self.rows.reverse()

    async def find_many(self, filters, limit, **_):
        return [r for r in self.rows if all(r.get(k) == v for k, v in filters.items())][:limit]


def _trace(rows, anchor="A", *, reverse=False, **kwargs):
    engine = FlowTraceEngine(Ledger(rows, reverse=reverse))
    result = asyncio.run(engine.trace("demo", anchor, **kwargs))
    return result, {n.entity_id: n for n in result["nodes"]}


def _routes(result):
    return sorted((tuple(p.path_nodes), tuple(p.path_edges)) for p in result["paths"])


FAN = [("t1", "A", "B", "10", "USD"), ("t2", "A", "B", "20", "USD"), ("t3", "B", "C", "8", "USD")]


@pytest.mark.parametrize("reverse", [False, True])
def test_two_transfers_between_the_same_pair_total_30(reverse):
    _, nodes = _trace(FAN, reverse=reverse)
    assert nodes["B"].received_by_asset == {"USD": "30"}
    assert nodes["A"].sent_by_asset == {"USD": "30"}
    assert nodes["B"].total_received_usd == 30.0
    assert nodes["C"].received_by_asset == {"USD": "8"}


@pytest.mark.parametrize("reverse", [False, True])
def test_a_path_lists_its_transfers_in_order(reverse):
    result, _ = _trace(FAN, reverse=reverse)
    assert _routes(result) == [(("A", "B", "C"), ("t1", "t3")), (("A", "B", "C"), ("t2", "t3"))]
    first = next(p for p in result["paths"] if p.path_edges[0] == "t1")
    assert first.hop_count == 2
    assert [a.model_dump() for a in first.amounts] == [
        {"transfer_id": "t1", "asset_id": "USD", "amount": "10"},
        {"transfer_id": "t3", "asset_id": "USD", "amount": "8"},
    ]


def test_the_path_really_taken_is_shown_not_a_shortcut():
    result, _ = _trace(
        [("t1", "A", "B", "9", "USD"), ("t2", "B", "C", "9", "USD"), ("t3", "C", "D", "9", "USD")])
    assert _routes(result) == [(("A", "B", "C", "D"), ("t1", "t2", "t3"))]


def test_an_upstream_path_runs_the_way_the_money_went():
    result, _ = _trace(
        [("t1", "A", "B", "9", "USD"), ("t2", "B", "C", "9", "USD")], anchor="C", direction="upstream")
    assert _routes(result) == [(("A", "B", "C"), ("t1", "t2"))]


def test_both_directions_never_invent_a_path_between_two_payers():
    """X→A and A→B: one path in, one path out. Y also paid B, and never paid A."""
    result, nodes = _trace(
        [("t1", "X", "A", "9", "USD"), ("t2", "A", "B", "9", "USD"), ("t3", "Y", "B", "9", "USD")],
        direction="both")
    assert _routes(result) == [(("A", "B"), ("t2",)), (("X", "A"), ("t1",))]
    assert nodes["B"].received_by_asset == {"USD": "18"}


def test_a_transfer_seen_from_both_ends_counts_once():
    _, nodes = _trace(FAN, anchor="B", direction="both")
    assert nodes["B"].received_by_asset == {"USD": "30"}
    assert nodes["B"].sent_by_asset == {"USD": "8"}


def test_assets_are_never_added_together():
    result, nodes = _trace(
        [("t1", "A", "B", "10", "USD"), ("t2", "A", "B", "20", "EUR"), ("t3", "B", "C", "5", "EUR")])
    assert nodes["B"].received_by_asset == {"USD": "10", "EUR": "20"}
    assert nodes["B"].total_received_usd == 10.0
    assert nodes["C"].total_received_usd == 0.0
    # A path whose currency changes on the way has no combined total.
    assert {p.path_edges[0]: p.total_amount_usd for p in result["paths"]} == {"t1": None, "t2": None}


def test_exact_decimals_survive_large_and_tiny_amounts():
    _, nodes = _trace([("t1", "A", "B", "100000000000000000000000000000.1", "USD"),
                       ("t2", "A", "B", "0.2", "USD")])
    assert nodes["B"].received_by_asset == {"USD": "100000000000000000000000000000.3"}
    assert Decimal(nodes["B"].received_by_asset["USD"]) > 0


@pytest.mark.parametrize("amount", ["ten", None, "", "NaN", "Infinity", "-5", "1e999999", True])
def test_an_unreadable_amount_is_unknown_and_not_zero(amount):
    result, nodes = _trace([("t1", "A", "B", "10", "USD"), ("t2", "A", "B", amount, "USD")])
    assert nodes["B"].received_by_asset == {"USD": "unknown"}
    assert nodes["B"].total_received_usd is None
    unread = next(p for p in result["paths"] if p.path_edges == ["t2"])
    assert unread.total_amount_usd is None
    assert unread.amounts[0].amount == "unknown"
    assert result["partial"] is True
    assert "amount_unreadable" in result["partial_reasons"]


def test_an_amount_without_an_asset_is_not_called_usd():
    result, nodes = _trace([("t1", "A", "B", "10", None)])
    assert nodes["B"].received_by_asset == {"unknown": "10"}
    assert nodes["B"].total_received_usd is None
    assert result["paths"][0].total_amount_usd is None
    assert "asset_not_stated" in result["partial_reasons"]


def test_a_usd_minimum_does_not_drop_what_it_cannot_compare():
    result, nodes = _trace(
        [("t1", "A", "B", "5", "USD"), ("t2", "A", "B", "50", "USD"), ("t3", "A", "C", "5", "ETH"),
         ("t4", "A", "D", "ten", "USD")],
        min_amount_usd=10)
    assert nodes["B"].received_by_asset == {"USD": "50"}
    assert {"C", "D"} <= set(nodes)
    assert "t1" not in {e for p in result["paths"] for e in p.path_edges}


def test_more_than_200_transfers_is_partial():
    rows = [(f"t{i:03}", "A", "B", "1", "USD") for i in range(201)]
    result, _ = _trace(rows)
    assert result["partial"] is True
    assert "transfers_per_entity_limit" in result["partial_reasons"]
    exact, nodes = _trace(rows[:200])
    assert (exact["partial"], exact["partial_reasons"]) == (False, [])
    assert nodes["B"].received_by_asset == {"USD": "200"}


def test_a_cycle_ends_and_does_not_hide_other_paths():
    result, nodes = _trace([("t1", "A", "B", "10", "USD"), ("t2", "B", "A", "9", "USD"),
                            ("t3", "B", "C", "8", "USD"), ("t4", "A", "D", "7", "USD")])
    assert _routes(result) == [
        (("A", "B", "A"), ("t1", "t2")), (("A", "B", "C"), ("t1", "t3")), (("A", "D"), ("t4",))]
    cyclic = [p for p in result["paths"] if p.contains_cycle]
    assert [p.path_nodes for p in cyclic] == [["A", "B", "A"]]
    # Only the path that came back is a round trip.
    assert [p.path_edges for p in result["paths"] if "round_trip" in p.pattern_tags] == [["t1", "t2"]]
    assert result["cycle_detected"] is True and set(result["cycle_nodes"]) == {"A", "B"}
    assert nodes["B"].received_by_asset == {"USD": "10"}


def test_too_many_paths_stops_and_says_partial():
    # Ten layers of three transfers each: 3**6 paths within six hops.
    rows = [(f"t{h}-{i}", f"N{h}", f"N{h + 1}", "1", "USD") for h in range(6) for i in range(3)]
    result, nodes = _trace(rows, anchor="N0")
    from value.flow_trace.traversal import MAX_PATHS

    assert MAX_PATHS == 500
    assert len(result["paths"]) == 500
    assert len(_routes(result)) == len(set(_routes(result)))
    assert "path_limit" in result["partial_reasons"]
    # Totals come from the transfers, so the path limit does not change them.
    assert nodes["N6"].received_by_asset == {"USD": "3"}


def test_a_converter_is_neither_source_nor_sink():
    result, _ = _trace([("t1", "A", "B", "10", "USD"), ("t2", "B", "C", "9", "EUR")])
    assert result["source_nodes"] == []
    assert result["sink_nodes"] == ["C"]


def test_an_unknown_total_is_left_out_of_the_score():
    known = dict(hop_count=2, contains_cycle=True, passes_through_sink=False,
                 passes_through_source=False, pattern_count=0)
    unknown = score_path(total_amount_usd=None, **known)
    assert unknown > score_path(total_amount_usd=0.0, **known)
    assert unknown == pytest.approx((5 + 20) / 0.75, abs=1e-3)


def test_one_transfer_downstream():
    result, nodes = _trace([("t1", "A", "B", "10", "USD")])
    assert nodes["B"].total_received_usd == 10.0
    assert [p.path_nodes for p in result["paths"]] == [["A", "B"]]
    assert result["sink_nodes"] == ["B"]


def test_a_trace_that_stops_at_the_hop_limit_says_so_and_names_no_final_recipient():
    chain = [(f"t{i}", f"n{i}", f"n{i + 1}", "9", "USD") for i in range(12)]
    result, nodes = _trace(chain, anchor="n0", max_hops=5)
    assert (result["partial"], result["partial_reasons"]) == (True, ["hop_limit"])
    assert result["sink_nodes"] == [] and nodes["n5"].is_sink is False
    assert "mule_chain" not in result["pattern_tags"]


def test_a_chain_that_ends_before_the_hop_limit_is_complete():      # control
    result, _ = _trace([("t1", "A", "B", "9", "USD"), ("t2", "B", "C", "9", "USD")], max_hops=5)
    assert (result["partial"], result["sink_nodes"]) == (False, ["C"])


class Assets:
    def __init__(self, **rows):
        self.rows, self.reads = rows, []

    async def find_by_id(self, asset_id):
        self.reads.append(asset_id)
        return self.rows.get(asset_id)


def _dollar(**kw):
    return {"tenant_id": "demo", "asset_type": "fiat", "symbol": "usd", "chain": None, **kw}


def _with_assets(assets, rows, **kwargs):
    return asyncio.run(FlowTraceEngine(Ledger(rows), assets).trace("demo", "A", **kwargs))


def test_a_registered_currency_is_known_by_its_code():
    assets = Assets(**{"id-1": _dollar()})
    rows = [("t1", "A", "B", "50000", "id-1"), ("t2", "A", "B", "5", "id-1"), ("t3", "A", "B", "7", "USD")]
    result = _with_assets(assets, rows)
    assert {n.entity_id: n.total_received_usd for n in result["nodes"]}["B"] == 50012.0
    assert sorted(p.total_amount_usd for p in result["paths"]) == [5.0, 7.0, 50000.0]
    assert assets.reads == ["id-1"]                                         # looked up once, and never for a code
    assert len(_with_assets(assets, rows, min_amount_usd=10)["paths"]) == 1


@pytest.mark.parametrize("row", [
    _dollar(asset_type="token"), _dollar(chain="solana"), _dollar(tenant_id="other"), _dollar(symbol=""), None])
def test_only_the_tenants_own_registered_currency_is_a_dollar(row):
    """Anyone can name a token USD, so only an asset registered as a currency counts."""
    result = _with_assets(Assets(**{"id-1": row}), [("t1", "A", "B", "9", "id-1")])
    assert result["paths"][0].total_amount_usd is None
    assert result["paths"][0].amounts[0].asset_id == "id-1"
