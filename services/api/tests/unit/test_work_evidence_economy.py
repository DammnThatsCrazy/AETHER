"""Executable boundaries for the synthetic economics projection."""

from dataclasses import replace

import pytest

from connectors.dune_feeder.models import DuneQueryResult
from graph.interop.providers import layerzero_abi as abi
from graph.interop.providers.layerzero_v2 import LayerZeroV2Adapter
from intelligence.work_evidence.contracts import CostRecord
from intelligence.work_evidence.economy import Scenario, expense, project
from intelligence.work_evidence.economy_demo import START, day, scenario
from intelligence.work_evidence.economy_sources import source_candidates


def run(s):
    return project(s, tenant="demo")


def test_multi_mandate_actor_and_shared_wallet_do_not_merge_roles():
    s = scenario("baseline")
    views = run(s)["views"]
    assert s.bindings["base"].account == s.bindings["shared"].account
    assert views["actor/atlas"]["roles"] == ["desk", "research"]
    assert views["actor/lee"]["roles"] == ["review", "support"]
    assert views["org/north"]["roles"] == ["desk", "review"]
    assert views["role/desk"]["periods"][0]["budget_remaining"] == 1000
    assert views["actor/atlas"]["periods"][0]["budget_remaining"] is None
    assert views["role/audit"]["periods"][0]["contract_income"] == 4000
    assert views["role/audit"]["periods"][0]["service_margin"] == 1000
    assert views["role/audit"]["independent_coverage"] == "shortfall"
    p = views["portfolio"]["periods"][0]
    assert p["seed"] == 20000 and p["transfer"] == 25000 and p["prepay"] == 4000
    assert p["eliminated"] == 5000 and p["spend"] == 8000
    assert p["without_largest_payer"] == -6000
    assert (
        sum(v["periods"][0]["service_margin"] for k, v in views.items() if k.startswith("role/"))
        == p["service_margin"]
    )


@pytest.mark.parametrize(
    "case,state,margin",
    [
        ("baseline", "covered_all_three", 6000),
        ("sponsor", "shortfall", -6000),
        ("missing", "unknown", 8000),
        ("recycle", "shortfall", -6000),
        ("shock", "shortfall", -6000),
        ("refund", "shortfall", -4000),
        ("uncertain", "unknown", -6000),
    ],
)
def test_three_windows(case, state, margin):
    result = run(scenario(case))
    assert result["basis"] == "synthetic_only"
    assert result["hire_cycle_periods"] == ([1, 2, 3] if case == "recycle" else [])
    group = result["views"]["portfolio"]
    assert group["independent_coverage"] == state
    assert group["periods"][2]["independent_margin"] == margin


def test_replay_and_conflicts():
    s = scenario("baseline")
    expected = run(s)
    s.operations.append(s.operations[0])
    s.operations.reverse()
    assert run(s) == expected
    s.operations.append(s.operations[0].model_copy(update={"amount": 1}))
    with pytest.raises(ValueError, match="conflicting"):
        run(s)


@pytest.mark.parametrize(
    "key,change,reason",
    [
        ("client-0", {"binding": "shared"}, "binding"),
        ("client-0", {"at": day(90)}, "outside"),
        ("client-0", {"payer": "atlas"}, "payer"),
        ("other-0", {"relation": "related"}, "payer"),
        ("job-1", {"supplier": "desk"}, "supplier"),
        ("job-1", {"task": None}, "attribution"),
        ("job-1", {"evidence": "bill-1"}, "reused"),
        ("reversal-2", {"amount": 12001}, "excess"),
        ("reversal-2", {"original": "other-1"}, "original"),
    ],
)
def test_ambiguous_inputs_rejected(key, change, reason):
    s = scenario("refund")
    i = next(i for i, x in enumerate(s.operations) if x.operation == key)
    s.operations[i] = s.operations[i].model_copy(update=change)
    with pytest.raises(ValueError, match=reason):
        run(s)


def test_scope_and_exclusive_revocation():
    s = scenario("baseline")
    with pytest.raises(ValueError, match="tenant"):
        project(s, tenant="another")
    s.bindings["base"] = s.bindings["base"].model_copy(update={"end": day(65)})
    with pytest.raises(ValueError, match="binding"):
        run(s)


@pytest.mark.parametrize(
    "change", [{"amount": 1.5}, {"unit": "USDC"}, {"amount": True}, {"tenant": "other"}]
)
def test_closed_inputs(change):
    raw = scenario("baseline").model_dump()
    raw["operations"][0].update(change)
    with pytest.raises(ValueError):
        Scenario.model_validate(raw)


def test_missing_receipts_and_zero_spend_do_not_pass():
    s = scenario("baseline")
    s.operations[:] = [op for op in s.operations if op.kind == "sale"]
    s.roles["desk"].plans[0] = (
        s.roles["desk"].plans[0].model_copy(update={"receipts_complete": False})
    )
    p = run(s)["views"]["portfolio"]["periods"][0]
    assert p["gaps"] == ["missing_receipts", "no_cost_basis"] and p["coverage"] == "unknown"


def test_usage_only_once_in_cents():
    record = CostRecord(
        "c", "case", "tool", "4.20", "USD", START, verification="verified", source_ref="fee"
    )
    assert expense(record, role="r", operation="o").amount == 420
    for change in (
        {"verification": "claimed"},
        {"kind": "settlement"},
        {"stage": "estimated"},
        {"amount": "0.001"},
        {"source_ref": None},
        {"asset": "EUR"},
    ):
        with pytest.raises(ValueError):
            expense(replace(record, **change), role="r", operation="o")


def test_dune_source_comparison_handles_multiple_layerzero_packets():
    tx = "0x" + "ab" * 32
    adapter = LayerZeroV2Adapter()

    def packet(n):
        payload = abi.encode_packet(n, 30184, bytes(32), 30110, bytes(32), b"work")
        return adapter.decode_log(
            dict(
                network_id="base-mainnet",
                transactionHash=tx,
                blockNumber="0x64",
                logIndex=hex(n),
                blockHash="0x" + "cd" * 32,
                topics=[abi.TOPIC_PACKET_SENT],
                data=abi.encode_packet_sent_data(payload, b"", "0x" + "ef" * 20),
            )
        )

    base = dict(tx_hash=tx, block_number=100, blockchain="base")
    result = DuneQueryResult(
        query_id="1",
        execution_id="run",
        query_name="synthetic",
        pulled_at=START,
        rows=[base, dict(base, block_number=99), dict(base, blockchain="ethereum"), {}],
    )
    first = packet(1)
    assert [lead["state"] for lead in source_candidates(result, [first, first])] == [
        "candidate",
        "unmatched",
        "unmatched",
        "unusable",
    ]
    assert source_candidates(result, [first, packet(2)])[0]["state"] == "ambiguous"
    assert source_candidates(result, [dict(first, phase="delivered")])[0]["state"] == "unmatched"
