"""A file gives the same records as the API, or says which row is wrong."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import ContractError
from intelligence.work_evidence.economics.importer import read_csv

HEAD = "record_id,source_system,source_ref,verification,operation,line_kind,mandate,at,category,money.amount,money.asset,money.decimals\n"
ROW = "l1,bank,b1,provider_reported,op1,cost,desk,2026-01-02T00:00:00Z,tools,1500,USD,2\n"


def test_a_row_becomes_one_record_with_a_nested_amount():
    found = read_csv("line", "\ufeff" + HEAD + ROW)
    assert found["errors"] == [] and found["records"][0]["money"] == {"amount": "1500", "asset": "USD", "decimals": 2}


def test_yes_and_no_and_lists():
    text = ("record_id,source_system,source_ref,mandate,period_start,period_end,bills_complete,receipts_complete\n"
            "c,s,r,desk,2026-01-01T00:00:00Z,2026-02-01T00:00:00Z,yes,No\n")
    [found] = read_csv("coverage", text)["records"]
    assert (found["bills_complete"], found["receipts_complete"]) == (True, False)
    text = "record_id,source_system,source_ref,organizations,authorized_by,valid_from\ng,s,r,a; b,u,2026-01-01T00:00:00Z\n"
    assert read_csv("group", text)["records"][0]["organizations"] == ["a", "b"]


@pytest.mark.parametrize("bad", [
    ROW.replace("1500", "15.00"), ROW.replace(",2\n", ",two\n"), ROW.replace("cost", "gift"), "l1,bank\n",
    ROW.replace("\n", ",extra\n")])
def test_a_bad_row_is_named_by_its_number_and_the_good_one_is_kept(bad):
    found = read_csv("line", HEAD + ROW + bad)
    assert len(found["records"]) == 1 and [e["row"] for e in found["errors"]] == [3]


def test_a_misspelled_column_is_an_error():
    assert read_csv("line", HEAD.replace("category", "categry") + ROW)["errors"]


@pytest.mark.parametrize(("kind", "text"), [("nothing", HEAD + ROW), ("line", HEAD), ("line", HEAD + ROW * 501)])
def test_a_file_that_cannot_be_read_at_all(kind, text):
    with pytest.raises(ContractError):
        read_csv(kind, text)


def test_a_route_leg_keeps_its_position_as_written():
    text = ("record_id,source_system,source_ref,operation,protocol,leg,state,network,at,tx_ref,position\n"
            "r,chain,r,op,direct,destination_payout,final,base,2026-01-01T00:00:00Z,0x1,block-a:4\n"
            "s,chain,s,op,direct,destination_payout,final,base,2026-01-01T00:00:00Z,0x1,7\n")
    found = read_csv("route_leg", text)
    assert found["errors"] == [] and [r["position"] for r in found["records"]] == ["block-a:4", "7"]
