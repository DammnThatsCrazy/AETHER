"""Routes across networks, and two indexes of the same messages."""
from __future__ import annotations

import json
from typing import Any

import pytest

from connectors.dune_feeder.models import DuneQueryResult
from graph.interop.providers import layerzero_abi as abi
from graph.interop.providers.layerzero_v2 import LayerZeroV2Adapter
from intelligence.work_evidence.economics import engine
from intelligence.work_evidence.economics.synthetic import day
from intelligence.work_evidence.economics.transport import compare_sources, instrument_ref, routes

from .conftest import cut_of, raw


def leg(record_id: str, name: str, state: str = "final", amount: int | None = None, **fields: Any) -> dict[str, Any]:
    out = {"kind": "route_leg", "record_id": record_id, "source_system": "solver", "source_ref": record_id,
           "verification": "provider_reported", "operation": "client-2", "protocol": "near_intents", "leg": name,
           "state": state, "network": "base" if name in ("destination_payout", "message_delivered") else "arbitrum",
           "at": day(65), "tx_ref": f"tx-{record_id}", **fields}
    if amount is not None:
        out["money"] = {"amount": str(amount), "asset": "USDC", "decimals": 6}
    return {k: v for k, v in out.items() if v is not None}


DEPOSIT = leg("dep", "origin_deposit", amount=1_005_000)
PAYOUT = leg("pay", "destination_payout", amount=1_000_000)


def route(*legs: dict[str, Any]) -> dict[str, Any]:
    [found] = routes(cut_of([*raw(), *legs]))
    return found


def notes(found):
    return [n["code"] for n in found["notes"]]


def uses(found):
    return {x["record_id"]: x["use"] for x in found["legs"]}


@pytest.mark.parametrize("legs, state", [
    ([leg("q", "origin_deposit", verification="claimed")], "offered"),
    ([leg("q", "origin_deposit", "reported")], "pending"),
    ([DEPOSIT], "pending"),
    ([DEPOSIT, PAYOUT], "delivered"),
    ([DEPOSIT, leg("ref", "refund_return", amount=1_004_000)], "refunded"),
    ([DEPOSIT, leg("ref", "refund_return", "reported", 1_004_000)], "pending"),
    ([DEPOSIT, leg("hold", "destination_payout", "held")], "held"),
    ([DEPOSIT, leg("hold", "origin_deposit", "held", tx_ref="tx-dep", at=day(66))], "held"),
    ([DEPOSIT, leg("no", "destination_payout", "failed")], "failed"),
    ([DEPOSIT, leg("p", "destination_payout", amount=600_000), leg("ref", "refund_return", amount=400_000)], "partial"),
    ([DEPOSIT, PAYOUT, leg("two", "destination_payout", "reported")], "partial"),
    ([leg("gone", "origin_deposit", "reorged")], "reorged"),
    ([DEPOSIT, PAYOUT, leg("ref", "refund_return", amount=1_005_000)], "conflicting"),
])
def test_the_state_follows_the_supported_legs(legs, state):
    assert route(*legs)["state"] == state


def test_a_deposit_is_never_the_merchants_payment():
    found = route(DEPOSIT)
    assert found["deposit_is_not_payment"] and not found["payout_final"] and found["paid_out"] == []
    assert found["deposited"] == [{"network": "arbitrum", "asset": "USDC", "decimals": 6, "amount": "1005000"}]


def test_the_gap_between_deposit_and_payment_is_never_called_a_fee():
    found = route(DEPOSIT, PAYOUT)
    assert notes(found) == ["difference_is_not_a_fee"] and not any("fee" in key for key in found)
    assert (found["deposited"][0]["amount"], found["paid_out"][0]["amount"]) == ("1005000", "1000000")


def test_buffer_returned_after_success_does_not_reverse_the_sale():
    found = route(DEPOSIT, PAYOUT, leg("buf", "buffer_return", amount=3_000))
    assert found["state"] == "delivered" and "buffer_return" in notes(found)
    assert (found["returned"], found["buffer_returned"][0]["amount"]) == ([], "3000")


def test_failed_and_held_routes_leave_the_money_outstanding():
    for state in ("failed", "held"):
        assert "funds_outstanding" in notes(route(DEPOSIT, leg("x", "destination_payout", state)))


def test_a_delivered_message_is_not_a_payment():
    found = route(leg("m", "message_delivered"))
    assert found["state"] == "pending" and notes(found) == ["message_is_not_payment"]


def test_amounts_in_different_assets_and_networks_stay_apart():
    other = {**leg("near", "origin_deposit", network="near"), "money": {"amount": "7", "asset": "NEAR", "decimals": 24}}
    found = route(DEPOSIT, other, leg("d3", "origin_deposit", amount=1, network="base"))
    assert [(x["network"], x["asset"], x["amount"]) for x in found["deposited"]] == [
        ("arbitrum", "USDC", "1005000"), ("base", "USDC", "1"), ("near", "NEAR", "7")]


def test_a_reorg_withdraws_a_leg_and_a_later_block_brings_it_back():
    gone = {**PAYOUT, "record_id": "reorg", "source_ref": "reorg", "state": "reorged", "at": day(66)}
    found = route(DEPOSIT, PAYOUT, gone)
    assert (found["state"], found["paid_out"], uses(found)["pay"]) == ("pending", [], "reorged")
    again = {**PAYOUT, "record_id": "again", "source_ref": "again", "at": day(67), "position": "block-b:4"}
    found = route(DEPOSIT, {**PAYOUT, "position": "block-a:4"}, gone, again)
    assert (found["state"], found["paid_out"][0]["amount"]) == ("delivered", "1000000")


def test_a_replaced_leg_leaves_the_state_and_a_claim_cannot_replace_a_fact():
    new = leg("new", "destination_payout", "failed", replaces="pay")
    assert route(DEPOSIT, PAYOUT, new)["state"] == "failed"
    assert route(DEPOSIT, PAYOUT, {**new, "verification": "claimed"})["state"] == "delivered"


def test_reports_of_one_movement_count_once():
    again = {**PAYOUT, "record_id": "webhook", "source_ref": "webhook"}
    status = leg("status", "destination_payout", source_system="facilitator", tx_ref=None)
    found = route(DEPOSIT, PAYOUT, again, status)
    assert found["paid_out"][0]["amount"] == "1000000" and found["state"] == "delivered"
    assert sorted(uses(found).values()) == ["corroborating", "corroborating", "counted", "counted"]


def test_two_movements_in_one_transaction_need_a_position_to_be_told_apart():
    a, b = ({**leg(n, "destination_payout", amount=500_000), "tx_ref": "t", "position": f"block:{n}"} for n in "ab")
    vague = {**leg("c", "destination_payout", amount=500_000), "tx_ref": "t"}
    found = route(a, b, vague)
    assert found["paid_out"][0]["amount"] == "1000000" and uses(found)["c"] == "movement_unknown"
    dropped = {**vague, "record_id": "drop", "state": "reorged", "at": day(66)}
    assert route(a, b, dropped)["state"] == "reorged"


@pytest.mark.parametrize("change", [{"state": "failed"}, {"money": {"amount": "1", "asset": "USDC", "decimals": 6}}])
def test_reports_of_one_movement_that_disagree_are_conflicting(change):
    found = route(DEPOSIT, PAYOUT, {**PAYOUT, "record_id": "other", "source_ref": "other", **change})
    assert found["state"] == "conflicting" and found["paid_out"] == []


@pytest.mark.parametrize("owed, state", [(1_000_000, "delivered"), (1_500_000, "partial"), (900_000, "conflicting")])
def test_a_payout_is_checked_against_the_sale_it_fills(owed, state):
    rows = raw()
    sale = next(r for r in rows if r["kind"] == "line" and r["operation"] == "client-2")
    sale["money"] = {"amount": str(owed), "asset": "USDC", "decimals": 6}
    [found] = routes(cut_of([*rows, DEPOSIT, PAYOUT]))
    assert found["state"] == state


def test_one_instrument_in_two_operations_is_shown_and_merges_nothing():
    legs = [{**DEPOSIT, "instrument": "inst_1"}, {**PAYOUT, "operation": "other-2", "instrument": "inst_1"}]
    first, second = routes(cut_of([*raw(), *legs]))
    assert first["state"] == "pending"
    assert (first["same_instrument"], second["same_instrument"]) == (["other-2"], ["client-2"])
    assert "instrument_reused" in notes(first)


def test_a_route_never_changes_a_dollar():
    with_route = engine.project(cut_of([*raw(), DEPOSIT, PAYOUT]))
    assert with_route["views"] == engine.project(cut_of(raw()))["views"]


def test_routes_do_not_depend_on_input_order():
    rows = [*raw(), DEPOSIT, PAYOUT, leg("buf", "buffer_return", amount=3_000)]
    assert json.dumps(routes(cut_of(rows))) == json.dumps(routes(cut_of(rows[::-1])))


# ------------------------------------------------------------------ two indexes

TX = "0x" + "ab" * 32
PULLED = "2026-06-01T01:00:00Z"


def packet(n: int, *, tx: str = TX, block: int = 100, seen: str = "2026-06-01T00:00:00Z", source: int = 30184) -> dict:
    payload = abi.encode_packet(n, source, bytes(32), 30110, bytes(32), b"work")
    network = {30184: "base-mainnet", 30999: "lz2-eid:30999"}[source]
    return LayerZeroV2Adapter().decode_log(dict(
        network_id=network, transactionHash=tx, blockNumber=hex(block), logIndex=hex(n), blockHash="0x" + "cd" * 32,
        observed_at=seen, topics=[abi.TOPIC_PACKET_SENT],
        data=abi.encode_packet_sent_data(payload, b"", "0x" + "ef" * 20)))


def delivery(sent: dict) -> dict:
    return {**sent, "phase": "delivered", "endpoint_ref": {**sent["endpoint_ref"], "network_id": "arbitrum-mainnet"}}


def dune(*rows: dict, **fields: Any) -> DuneQueryResult:
    return DuneQueryResult(**{"query_id": "1", "execution_id": "run-1", "query_name": "synthetic",
                              "query_version": "v1", "pulled_at": PULLED, "rows": list(rows), **fields})


ROW = {"tx_hash": TX, "block_number": 100, "blockchain": "base", "block_time": "2026-06-01 00:00:00.000 UTC"}


def reasons(found):
    return {d["reason"]: d["count"] for d in found["disagreements"]}


def test_a_match_is_a_lead_and_not_independent_proof():
    found = compare_sources(dune(ROW), [packet(1), delivery(packet(1))])
    assert found["counts"]["candidate"] == 1 and found["disagreements"] == []
    assert found["independent"] is False and "not independent proof" in found["independence"]
    assert (found["rows"][0]["lag_seconds"], found["lag_seconds"]) == (3600, {"smallest": 3600, "largest": 3600})


def test_several_messages_in_one_transaction_stay_ambiguous():
    found = compare_sources(dune(ROW), [packet(1), packet(2), delivery(packet(1)), delivery(packet(2))])
    assert found["rows"][0]["state"] == "ambiguous" and reasons(found) == {"several_packets": 1}
    assert found["packets_without_row"] == []


def test_a_message_with_no_row_says_whether_the_query_could_have_had_it():
    late = "2026-06-01T02:00:00Z"
    packets = [packet(1), packet(2, tx="0x" + "11" * 32), packet(3, tx="0x" + "22" * 32, seen=late),
               packet(4, tx="0x" + "33" * 32, source=30999)]
    found = compare_sources(dune(ROW), [*packets, *map(delivery, packets)])
    assert reasons(found) == {"packet_without_row": 1, "seen_after_pull": 1, "network_not_covered": 1}
    assert [p["reason"] for p in found["packets_without_row"]].count("seen_after_pull") == 1


def test_missing_delivery_and_bad_rows_are_counted():
    found = compare_sources(dune(ROW, ROW, {}, {**ROW, "block_number": 7}), [packet(1)])
    assert reasons(found) == {"row_unusable": 1, "row_without_packet": 1, "duplicate_row": 1, "missing_delivery": 1}
    assert found["missing_delivery"] == [packet(1)["correlation_key"]]


def test_a_reorg_removes_the_message_until_it_is_seen_again():
    fork = {"provider_id": "layerzero_v2", "phase": "reorged", "network_id": "base-mainnet", "from_block": 100,
            "observed_at": "2026-06-01T00:10:00Z"}
    found = compare_sources(dune(ROW), [packet(1), fork])
    assert found["reorged"] == [packet(1)["correlation_key"]] and found["rows"][0]["state"] == "unmatched"
    again = packet(1, seen="2026-06-01T00:20:00Z")
    assert compare_sources(dune(ROW), [packet(1), fork, again])["rows"][0]["state"] == "candidate"


def test_a_pinned_query_must_match_in_every_pinned_field():
    want = {"query_id": "1", "query_version": "v1", "execution_id": "run-1"}
    assert compare_sources(dune(), [])["pinned"]["state"] == "not_checked"
    assert compare_sources(dune(), [], expected=want)["pinned"] == {"state": "match", "differences": []}
    found = compare_sources(dune(query_version=None), [], expected=want)
    assert found["pinned"]["differences"] == [{"field": "query_version", "expected": "v1", "found": None}]
    assert reasons(found) == {"query_mismatch": 1}
    with pytest.raises(ValueError, match="expected may pin only"):
        compare_sources(dune(), [], expected={"query": "1"})


@pytest.mark.parametrize("change", [{"endpoint_ref": None}, {"endpoint_ref": {}}, {"phase": "reorged"}])
def test_a_packet_that_is_not_decoded_output_is_refused(change):
    with pytest.raises(ValueError, match="not decoded adapter output"):
        compare_sources(dune(ROW), [{**packet(1), **change}])


def test_a_row_dated_after_the_pull_is_a_clock_problem_and_not_a_lag():
    late = {**ROW, "block_time": "2026-06-01 03:00:00.000 UTC"}
    found = compare_sources(dune(late), [packet(1), delivery(packet(1))])
    assert reasons(found) == {"clock_order": 1} and found["lag_seconds"] is None


# ------------------------------------------------------------------ instrument reference

KEY = b"k" * 32


def test_an_instrument_reference_is_stable_opaque_and_separate_per_tenant():
    ref = instrument_ref("t1", "arbitrum", "0xAbC", "memo", key=KEY)
    assert ref == instrument_ref("t1", "arbitrum", "0xAbC", "memo", key=KEY) and "0xAbC" not in ref
    others = [("t2", "arbitrum", "0xAbC", "memo"), ("t1", "base", "0xAbC", "memo"), ("t1", "arbitrum", "0xabc", "memo"),
              ("t1", "arbitrum", "0xAbC", None), ("t1", "arbitrum", "0xAbCm", "emo")]
    assert len({ref, instrument_ref("t1", "arbitrum", "0xAbC", "memo", key=b"z" * 32),
                *(instrument_ref(*o, key=KEY) for o in others)}) == 7
    assert instrument_ref("t1", "near", "a", "", key=KEY) == instrument_ref("t1", "near", "a", None, key=KEY)


def test_a_short_key_or_a_missing_value_is_refused():
    with pytest.raises(ValueError, match="32 bytes"):
        instrument_ref("t", "n", "a", None, key=b"short")
    with pytest.raises(ValueError, match="required"):
        instrument_ref("", "n", "a", None, key=KEY)


def test_a_token_with_other_decimals_on_another_network_is_the_same_money():
    wide = {**PAYOUT, "money": {"amount": str(10 ** 18), "asset": "USDC", "decimals": 18}}
    assert route(DEPOSIT, wide)["state"] == route(DEPOSIT, PAYOUT)["state"] == "delivered"
    again = {**wide, "record_id": "again", "source_system": "other", "source_ref": "again"}
    assert route(DEPOSIT, PAYOUT, again)["state"] == "delivered"
    rows = raw()
    sale = next(r for r in rows if r["kind"] == "line" and r["operation"] == "client-2")
    sale["money"] = PAYOUT["money"]
    for paid, state in ((10 ** 18, "delivered"), (10 ** 18 + 1, "conflicting")):
        [found] = routes(cut_of([*rows, DEPOSIT, {**wide, "money": {**wide["money"], "amount": str(paid)}}]))
        assert found["state"] == state
