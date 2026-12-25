"""The study: registration, exact statistics, a clean split, blinding, controls and safe aggregates."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from intelligence.work_evidence.economics import study
from intelligence.work_evidence.economics.study import StudyError

CUTOFF = datetime(2026, 4, 1, tzinfo=timezone.utc)
AT = datetime(2026, 6, 1, tzinfo=timezone.utc)


def protocol(**change):
    return study.Protocol(**{**study.QUESTIONS[0].model_dump(), "cutoff": CUTOFF, "minimum_sample": 4,
                             "cohorts": ("agent", "human"), **change})


def answer(value, **more):
    return {"blinded": True, "answer": value, **more}


def case(i, truth="atlas", *, said="atlas", **change):
    return {"case_id": f"c{i}", "cohort": "agent", "operator": f"op-{i}",
            "at": (CUTOFF + timedelta(days=1)).isoformat(),
            "side": "holdout", "status": "completed", "labels": (truth, truth), "value": "100", "cost": "10",
            "methods": {"instrumented": answer(said, amount="100", unknown_cost="0")}, **change}


def run(cases, **change):
    p = protocol(**change)
    return study.evaluate(cases, protocol=p, digest=study.register(p)["digest"])


# ------------------------------------------------------------------ registration

def test_all_eight_questions_can_be_registered_and_hash_apart():
    digests = {study.register(q)["digest"] for q in study.QUESTIONS}
    assert len(study.QUESTIONS) == len(digests) == 8
    assert all((q.freeze_days, q.prediction_days) == (90, 30) for q in study.QUESTIONS)


def test_a_changed_protocol_no_longer_matches_its_digest():
    held = study.register(protocol())
    assert study.check_registered(protocol(), held["digest"])
    changed = protocol(minimum_sample=1)
    assert not study.check_registered(changed, held["digest"])
    with pytest.raises(StudyError) as refused:
        study.evaluate([case(1)], protocol=changed, digest=held["digest"])
    assert refused.value.code == "protocol_not_registered"


def test_a_protocol_without_a_cutoff_cannot_be_scored():
    with pytest.raises(StudyError, match="cutoff_not_registered"):
        run([case(1)], cutoff=None)


# ------------------------------------------------------------------ statistics

def test_no_miss_in_300_gives_the_exact_lower_bound():
    assert study.clopper_pearson_lower(300, 300, 0.95) == pytest.approx(0.05 ** (1 / 300), abs=1e-12)
    assert study.clopper_pearson_lower(300, 300, 0.95) > 0.99


@pytest.mark.parametrize("hits, n, want", [(9, 10, 0.605836), (1, 2, 0.025321), (0, 5, 0.0), (299, 300, 0.984285)])
def test_the_lower_bound_solves_the_binomial_tail(hits, n, want):
    assert study.clopper_pearson_lower(hits, n, 0.95) == pytest.approx(want, abs=1e-5)


def test_the_clean_sample_for_99_percent_is_299():
    n = study.needed_clean_sample(0.99, 0.95)
    assert n == 299
    assert study.clopper_pearson_lower(n - 1, n - 1) < 0.99 <= study.clopper_pearson_lower(n, n)


def test_wilson_matches_the_published_example_and_has_no_answer_for_nothing():
    assert study.wilson(9, 10) == pytest.approx({"low": 0.59585, "high": 0.98212}, abs=1e-4)
    assert study.wilson(0, 0) is None


@pytest.mark.parametrize("sizes, want", [([], 0), ([1] * 7, 7), ([5, 5, 5], 3), ([100, 1, 1], 1)])
def test_cases_of_one_operator_count_as_one(sizes, want):
    assert study.effective_sample(sizes) == want


def test_kappa_is_agreement_beyond_chance():
    pairs = [("a", "a")] * 20 + [("a", "b")] * 5 + [("b", "a")] * 10 + [("b", "b")] * 15
    assert study.cohen_kappa(pairs) == pytest.approx(0.4)
    assert study.cohen_kappa([("a", "a")] * 3) is None


# ------------------------------------------------------------------ split

def _items():
    return [{"id": f"{op}-{d}", "op": op, "wallet": f"w-{op}", "at": (CUTOFF + timedelta(days=d)).isoformat()}
            for op in "abcdef" for d in (-10, 10)]


def test_no_operator_is_on_both_sides_and_time_is_respected():
    out = study.split(_items(), operator_key="op", time_key="at", cutoff=CUTOFF)
    left, right = ({i["op"] for i in out[side]} for side in ("development", "holdout"))
    assert left and right and not left & right and left | right == set("abcdef")
    assert all("--10" in i["id"] for i in out["development"])
    assert not any("--10" in i["id"] for i in out["holdout"])
    assert len(out["excluded"]) == 6
    again = study.split(_items()[::-1], operator_key="op", time_key="at", cutoff=CUTOFF)
    assert {i["op"] for i in again["holdout"]} == right


def test_operators_that_share_a_wallet_stay_together():
    items = _items()
    for item in items:
        if item["op"] in "abc":
            item["wallet"] = "shared"
    out = study.split(items, operator_key=lambda i: (i["op"], i["wallet"]), time_key="at", cutoff=CUTOFF)
    for side in ("development", "holdout"):
        assert {i["op"] for i in out[side]} & set("abc") in (set(), set("abc"))


def test_an_item_with_no_operator_is_left_out_with_a_reason():
    out = study.split([{"at": CUTOFF}], operator_key="op", time_key="at", cutoff=CUTOFF)
    assert [x["reason"] for x in out["excluded"]] == ["unknown_operator"]


# ------------------------------------------------------------------ comparison

def test_failed_unobserved_and_inactive_cases_stay_in_the_denominators():
    cases = [case(1), case(2, status="failed", methods={}), case(3, status="unobserved", truth=None, methods={}),
             case(4, status="inactive", methods={})]
    out = run(cases)
    mine = out["methods"]["instrumented"]["all"]
    assert out["sample"]["by_status"] == {"completed": 1, "failed": 1, "unobserved": 1, "inactive": 1}
    assert (mine["precision"]["numerator"], mine["precision"]["denominator"]) == (1, 1)
    assert (mine["recall"]["numerator"], mine["recall"]["denominator"]) == (1, 3)
    assert (mine["abstention"]["numerator"], mine["abstention"]["denominator"]) == (3, 4)
    assert mine["reconciled_value"] == {"amount": "100", "of": "400", "share": 0.25}
    assert mine["unknown_cost"]["amount"] == "30"
    assert "unobserved_cases" in {b["code"] for b in out["bias"]}


def test_wrong_answers_merges_and_overstatement_are_counted():
    cases = [case(1), case(2, truth="iris"), case(3, truth="iris"), case(4, truth=None),
             case(5, methods={"instrumented": answer("atlas", amount="250")})]
    mine = run(cases)["methods"]["instrumented"]["all"]
    assert mine["precision"]["numerator"] == 2 and mine["precision"]["denominator"] == 5
    assert mine["false_merges"] == 1  # iris was merged into atlas, twice
    assert mine["overstatement"] == "150"
    assert mine["unknown_cost"]["amount"] == "10"  # it did not say, so none of that cost counts as seen


def test_many_cases_of_one_operator_are_not_enough():
    out = run([case(i, operator="same") for i in range(50)])
    assert out["state"] == "insufficient_evidence"
    assert out["methods"]["instrumented"]["all"]["state"] == "insufficient_evidence"
    assert out["methods"]["instrumented"]["all"]["meets_precision_target"] is None
    assert out["sample"]["independent_cases"] == 1
    assert "one_operator_dominates" in {b["code"] for b in out["bias"]}


def test_the_target_needs_enough_independent_answers():
    few = run([case(i) for i in range(298)], minimum_sample=200)["methods"]["instrumented"]["all"]
    enough = run([case(i) for i in range(299)], minimum_sample=200)["methods"]["instrumented"]["all"]
    assert (few["meets_precision_target"], enough["meets_precision_target"]) == (False, True)


def test_a_small_cohort_is_insufficient_when_the_whole_is_not():
    out = run([*(case(i) for i in range(4)), case(9, cohort="human")])
    states = {k: v["state"] for k, v in out["methods"]["instrumented"].items()}
    assert states == {"all": "measured", "agent": "measured", "human": "insufficient_evidence"}


def test_full_records_must_beat_a_simple_baseline():
    both = {"instrumented": answer("atlas"), "balance": answer("atlas"), "inflow": answer(None)}
    out = run([case(i, methods=both) for i in range(5)])["against_simple_baselines"]
    assert out["instrumented"] == {"balance": "adds_little", "inflow": "baseline_gave_no_answer"}
    assert out["registry"]["balance"] == "insufficient_evidence"


def test_reviewers_agreement_and_adjudications_are_shown():
    cases = [case(1), case(2, truth="iris", said="iris"), case(3),
             case(4, labels=("atlas", "iris"), adjudicated="atlas")]
    out = run(cases)["reviewers"]
    assert (out["cases"], out["agreed"], out["adjudicated"]) == (4, 3, 1)
    assert out["kappa"] == pytest.approx(0.5)


@pytest.mark.parametrize("change, code", [
    ({"methods": {"registry": {"answer": "atlas", "blinded": False}}}, "not_blinded"),
    ({"methods": {"registry": {"answer": "atlas"}}}, "not_blinded"),
    ({"methods": {"guess": answer("atlas")}}, "method_not_registered"),
    ({"operator": "op-1", "side": "development", "at": (CUTOFF - timedelta(days=1)).isoformat()}, "split_leaked"),
    ({"operator": ("op-9", "op-1"), "side": "development", "at": (CUTOFF - timedelta(days=1)).isoformat()},
     "split_leaked"),
    ({"at": (CUTOFF - timedelta(days=1)).isoformat()}, "split_leaked"),
    ({"at": (CUTOFF + timedelta(days=30)).isoformat()}, "split_leaked"),
    ({"labels": ("atlas", "iris")}, "labels_not_adjudicated"),
    ({"cohort": "robot"}, "cohort_not_registered"),
    ({"case_id": "c1"}, "duplicate_case"),
])
def test_an_unsound_comparison_is_refused(change, code):
    with pytest.raises(StudyError) as refused:
        run([case(1), case(2, **change)])
    assert refused.value.code == code


# ------------------------------------------------------------------ negative controls

def test_every_negative_control_gives_the_answer_it_must():
    found = {row["control"]: row for row in study.run_negative_controls()}
    assert {name for name, row in found.items() if row["state"] == "failed"} == set()
    held = {name for name, row in found.items() if row["state"] == "held"}
    assert held == {"self_pay", "related_buyers", "off_chain_bill_missing", "hidden_subsidy", "replacement_keys",
                    "own_account_as_buyer"}
    assert all(found[name]["found"]["coverage"] != "covered" for name in held)
    assert set(study.QUESTIONS[0].negative_controls) <= set(found)


def test_what_the_engine_cannot_see_is_said_plainly():
    limits = [row for row in study.run_negative_controls() if row["state"] == "known_limit"]
    assert "sybil_wallets" in {row["control"] for row in limits}
    assert all(row["known_limit"].endswith(".") for row in limits)


# ------------------------------------------------------------------ aggregates

def _right(tenant, **change):
    return {"kind": "rights", "record_id": f"r-{tenant}", "source_system": "s", "source_ref": f"r-{tenant}",
            "verification": "verified", "purpose": "aggregate_research", "granted_by": "user:admin",
            "valid_from": "2026-01-01T00:00:00Z", **change}


TENANTS = [f"tenant-{i}" for i in range(6)]


def _export(amounts=None, rights=None, **options):
    rows = [{"tenant": t, "cell": "agents", "measure": "spend", "amount": str((amounts or {}).get(t, 100)),
             "asset": "USD", "decimals": 2} for t in TENANTS]
    held = {t: [_right(t)] for t in TENANTS}
    return study.aggregate_export(rows, rights={**held, **(rights or {})}, at=AT, **options)


def test_an_aggregate_holds_no_tenant():
    out = _export()
    assert out["cells"] == [{"cell": "agents", "measure": "spend", "asset": "USD", "decimals": 2, "state": "shown",
                             "tenants": 6, "sum": "600"}]
    assert "tenant-" not in str(out)


@pytest.mark.parametrize("change", [
    {"withdrawn_at": "2026-05-01T00:00:00Z"}, {"valid_to": "2026-05-01T00:00:00Z"},
    {"valid_from": "2026-07-01T00:00:00Z"}, {"purpose": "reconciliation"}, {"verification": "claimed"},
])
def test_a_tenant_without_a_live_research_right_is_left_out(change):
    out = _export(rights={"tenant-0": [_right("tenant-0", **change)]})
    assert out["cells"][0]["tenants"] == 5
    out = _export(rights={t: [_right(t, **change)] for t in TENANTS[:2]})
    assert out["cells"][0] == {"cell": "agents", "measure": "spend", "asset": "USD", "decimals": 2,
                               "state": "suppressed", "reason": "too_few_tenants"}


def test_a_sum_that_one_tenant_dominates_is_held_back():
    assert _export({"tenant-0": 500})["cells"][0]["state"] == "shown"  # exactly half
    cell = _export({"tenant-0": 501})["cells"][0]
    assert cell["reason"] == "one_tenant_dominates" and "sum" not in cell


def test_unsafe_exports_are_refused():
    with pytest.raises(StudyError, match="minimum_too_low"):
        _export(minimum_tenants=4)
    with pytest.raises(StudyError, match="label_names_a_tenant"):
        study.aggregate_export([{"tenant": "tenant-0", "cell": "tenant-0/agents", "measure": "spend", "amount": "1",
                                 "asset": "USD", "decimals": 2}], rights={"tenant-0": [_right("tenant-0")]}, at=AT)


def test_the_command_registers_scores_and_refuses(tmp_path, capsys):
    assert study.main(["controls"]) == 0
    assert "known_limit" in capsys.readouterr().out
    assert study.main(["register", "cost_coverage", "--cutoff", "2026-04-01T00:00:00Z"]) == 0
    held = capsys.readouterr().out
    protocol, cases = tmp_path / "protocol.json", tmp_path / "cases.json"
    protocol.write_text(held)
    cases.write_text("[]")
    digest = json.loads(held)["digest"]
    assert study.main(["score", str(protocol), str(cases), "--digest", digest]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "insufficient_evidence"
    assert study.main(["score", str(protocol), str(cases), "--digest", "sha256:0"]) == 1
    assert "protocol_not_registered" in capsys.readouterr().out


def test_a_cohort_cannot_take_the_name_of_the_total():
    with pytest.raises(ValueError, match="all"):
        protocol(cohorts=("all", "human"))
