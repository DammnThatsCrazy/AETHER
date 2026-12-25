"""Simple checks against the ledger, the study's measures, and the least data that keeps an answer right."""
from __future__ import annotations

import json

import pytest

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics import engine, measures, methods, minimum, study, synthetic
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.store import as_records, standing

from .conftest import cut_of, raw
from .test_accounts import SHARED, day, link, mandate, row, spend
from .test_routes import P, World, load, world  # noqa: F401 (fixture)
from .test_rules import stored

G, NOW = synthetic.GROUP, parse_time(synthetic.NOW, "now")


def back(case: str) -> dict:
    rows = raw(case)
    found = methods.look_back(cut_of(rows), [parse_record(r) for r in rows], G)
    return {**found, **{m["method"]: m["result"] for m in found["methods"]}}


# ------------------------------------------------------------------ methods

def test_money_in_looks_like_income_when_a_sponsor_pays():
    found = back("sponsor")
    assert (found["happened"], found["inflow"], found["chain_only"], found["instrumented"]) == (
        "shortfall", "wrong", "wrong", "right")
    assert found["registry"] == "no_answer"


def test_the_ledgers_own_forecast_is_scored_the_same_way_and_can_be_wrong():
    assert back("shock")["instrumented"] == "wrong"  # a customer left, and no record could have said so
    assert back("missing")["state"] == "not_settled"
    assert back("uncertain")["instrumented"] == "no_answer"


def test_freezing_lets_nothing_later_leak_in():
    order = row("engagement", "o", buyer="c", supplier="ma", ordered_at=day(5), delivered_at=day(40),
                acceptance="accepted", accepted_at=day(41))
    rows = [mandate("ma", "a", revoked_at=day(50)), order, spend("s1", "ma", day(10)), spend("s2", "ma", day(30)),
            row("coverage", "c1", mandate="ma", period_start=day(0), period_end=day(30), bills_complete=True,
                receipts_complete=True)]
    kept = {r.record_id: r for r in methods.freeze([parse_record(r) for r in rows], day(30))}
    assert set(kept) == {"ma", "o", "s1", "c1"} and kept["ma"].revoked_at is None
    assert (kept["o"].delivered_at, kept["o"].acceptance) == (None, "unknown")


def test_an_address_hides_two_agents_and_the_ledger_tells_them_apart():
    cut = cut_of([*SHARED, spend("x", "ma"), spend("y", "mb")])
    one, two = methods.actor(cut, "x"), methods.actor(cut, "y")
    assert one["chain_only"]["answer"] == two["chain_only"]["answer"]
    assert (one["instrumented"]["answer"], two["instrumented"]["answer"]) == ("a", "b")
    assert methods.actors(cut)["on_a_shared_account"] == 2


def test_a_balance_check_reads_the_account_and_says_nothing_about_who_filled_it():
    rows = [mandate("ma", "a"), link("l", "a"), spend("s", "ma", money={"amount": "900", "asset": "USD", "decimals": 2}),
            row("balance", "b", account_ref=link("l", "a")["account_ref"], at=day(20),
                total={"amount": "100000", "asset": "USD", "decimals": 2})]
    said = methods.coverage(cut_of(rows, periods=1), "mandate/ma")
    assert (said["balance"]["answer"], said["inflow"]["answer"], said["instrumented"]["answer"]) == (
        "covered", "shortfall", None)
    rows[-1]["total"]["asset"] = "ETH"  # no rate is looked up
    assert methods.coverage(cut_of(rows, periods=1), "mandate/ma")["balance"]["answer"] is None


def test_the_other_questions_are_answered_only_from_what_each_method_can_see():
    order = row("engagement", "o", buyer="client", supplier="ma", ordered_at=day(1), due_at=day(5))
    sale = row("line", "p", operation="p", line_kind="sale", stage="collected", mandate="ma", at=day(2), order="o",
               payer="client", relation="independent", account_ref="eip155:1:0x1",
               money={"amount": "100", "asset": "USD", "decimals": 2})
    listed = link("reg", "a", "creator", proof="registry_entry")
    move = row("move", "mv", actor_ref="a", what="account", before="old", after="new", at=day(3), proof="provider_record")
    cut = cut_of([mandate("ma", "a", revoked_at=day(9)), order, sale, listed, move])

    def said(found):
        return tuple(found[m]["answer"] for m in study.METHODS)

    assert said(methods.delivered(cut, "o")) == ("delivered", None, "not_delivered")
    assert said(methods.payee(cut, "a")) == ("working", "working", None)
    assert said(methods.allowed(cut, "ma")) == (None, None, "ended")
    assert said(methods.moved(cut, "old>new")) == ("different", None, "same")
    assert said(methods.moved(cut, "old>other")) == ("different", None, None)


def test_the_study_answers_from_the_command_line_and_the_answers_fit_a_case(tmp_path, capsys):
    assert study.main(["register", "cost_coverage", "--cutoff", synthetic.day(90)]) == 0
    held = capsys.readouterr().out
    (tmp_path / "p.json").write_text(held)
    (tmp_path / "r.json").write_text(json.dumps(raw("sponsor")))
    assert study.main(["answer", str(tmp_path / "p.json"), str(tmp_path / "r.json"), G]) == 0
    said = json.loads(capsys.readouterr().out)[G]
    assert set(said) == {*study.METHODS, *study.SIMPLE_BASELINES}
    assert all(study.Answer.model_validate(a).blinded for a in said.values())
    assert (said["inflow"]["answer"], said["instrumented"]["answer"]) == ("covered", "shortfall")
    study.main(["register", "review_effort", "--cutoff", synthetic.day(90)])
    (tmp_path / "p.json").write_text(capsys.readouterr().out)
    assert study.main(["answer", str(tmp_path / "p.json"), str(tmp_path / "r.json"), "x"]) == 1


# ------------------------------------------------------------------ measures

def test_every_measure_a_question_names_is_worked_out_somewhere():
    named = {m for q in study.QUESTIONS for m in q.measures}
    assert named <= set(measures.SOURCES)
    given = measures.measures(cut_of(raw()), synthetic.stored("baseline"), [], now=NOW)
    assert set(given) == {m for m, where in measures.SOURCES.items() if where == "records"}


def test_the_measures_count_what_the_records_show():
    late = row("engagement", "o", buyer="ma", supplier="shop", ordered_at=day(1), due_at=day(5))
    paid = row("line", "h", operation="h", line_kind="hire", stage="settled", mandate="ma", supplier="shop", at=day(2),
               order="o", money={"amount": "500", "asset": "USD", "decimals": 2})
    rows = [*stored(mandate("ma", "a"), mandate("ma", "a", revoked_at=day(8))), *stored(late), *stored(paid)]
    review = {"record_id": "s", "opened_at": day(6), "closed_at": day(9), "opened_by": "user:1", "order": "o"}
    cut = engine.build_cut(as_records(standing(rows)), tenant="t", start=day(0))
    found = measures.measures(cut, rows, [review, {**review, "record_id": "t", "closed_at": None}], now=NOW)
    assert found["undelivered_spend"] == {"orders": 1, "amount": "500", "not_known": 0}
    assert (found["time_to_detect"]["median_days"], found["correction_lag"]["median_days"]) == (3, 10)
    assert found["review_time"] == {"count": 1, "median_days": 3, "longest_days": 3}
    assert found["repeat_use"] == {"reviewers": 1, "came_back": 1}


def test_only_a_refund_after_the_review_opened_was_recovered():
    sale = row("line", "p", operation="p", line_kind="sale", stage="collected", mandate="ma", at=day(2), payer="client",
               relation="independent", money={"amount": "500", "asset": "USD", "decimals": 2})
    back_ = {**{k: v for k, v in sale.items() if k not in ("payer", "relation")}, "record_id": "r", "source_ref": "r",
             "operation": "r", "line_kind": "refund", "original": "p", "at": day(8)}
    cut = cut_of([mandate("ma", "a"), sale, back_])
    for opened, amount in ((day(5), "500"), (day(9), "0")):
        review = {"record_id": "s", "opened_at": opened, "opened_by": "user:1", "operation": "p"}
        assert measures.measures(cut, [], [review], now=NOW)["recovered_value"]["amount"] == amount


# ------------------------------------------------------------------ least data

def least(rows, **more):
    return minimum.minimum(rows, tenant="t", now=NOW, start=synthetic.START, **more)


@pytest.mark.parametrize("case", synthetic.CASES)
def test_leaving_data_out_makes_an_answer_unknown_and_never_false(case):
    found = least(synthetic.stored(case))
    for g in found["groups"]:
        assert g["kept"] + g["lost"] + g["wrong"] == found["answers"]
        assert g["wrong"] == 0, g
    assert found["with_tokens"]["kept"] == found["answers"]


def test_a_group_that_carries_an_answer_is_never_called_unneeded():
    rule = mandate("ma", "a", per_purchase={"amount": "1", "asset": "USDC", "decimals": 6}, project_ref="p1")
    chose = row("decision", "d", operation="x", at=day(1), chosen_by="person", approval="person_approved")
    rows = [x for b in (rule, chose, link("la", "a", mandate="ma"), spend("x", "ma")) for x in stored(b)]
    found = least(rows)
    assert not {"rules", "choices", "projects", "accounts"} & set(found["not_needed"])
    unused = next(g for g in found["groups"] if g["group"] == "moves")
    assert unused["in_use"] is False


def test_a_withdrawn_record_leaves_the_reading_of_one_that_was_never_sent():
    rows = synthetic.stored("baseline")
    line = next(r for r in rows if r["kind"] == "line")
    gone = {**line, "revision": 9, "state": "withdrawn", "body": None}
    clean = [{**r, "body": None} if r["key"] == line["key"] else r for r in rows]
    assert least([*clean, gone])["deletion"] == {"withdrawn": 1, "still_holding_content": 0, "same_as_never_sent": True}
    assert least([*rows, gone])["deletion"]["still_holding_content"] == 1


def test_the_same_ids_in_two_tenants_never_meet(world):  # noqa: F811
    load(world.client("a"), raw("sponsor"))
    load(world.client("b"), raw("baseline"))
    views = {t: world.client(t).get(f"{P}/overview").json()["projection"]["views"][G] for t in ("a", "b")}
    assert views["a"]["independent_coverage"] != views["b"]["independent_coverage"]
    line = next(r for r in raw() if r["kind"] == "line")
    gone = world.client("a").post(f"{P}/records/withdraw", json={"kind": "line", "record_id": line["record_id"],
                                                                 "reason": "x"})
    assert gone.status_code == 200
    assert world.client("b").get(f"{P}/overview").json()["projection"]["views"][G] == views["b"]
