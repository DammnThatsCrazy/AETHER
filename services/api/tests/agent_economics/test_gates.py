"""Gates, the cohort scorecard and the run label: missing evidence never passes."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import gates


def full():
    out = {}
    for gate in gates.GATES:
        row = {"value": 0 if gate.rule == "none" else True, "evidence_ref": f"run:{gate.id}", "basis": "observed"}
        if gate.rule == "none":
            row["checked"] = 10
        if gate.rule == "signed":
            row["signed_by"] = "user:reviewer"
        out[gate.id] = row
    return out


def state(evidence, gate):
    return next(g for g in gates.release_gates(evidence)["gates"] if g["id"] == gate)["state"]


def test_all_gates_met_is_ready_for_review_and_still_approves_nothing():
    out = gates.release_gates(full())
    assert (out["state"], out["blocked_by"]) == ("ready_for_review", [])
    assert "approves nothing" in out["text"]


def test_no_evidence_meets_no_gate():
    out = gates.release_gates({})
    assert out["state"] == "blocked" and len(out["blocked_by"]) == len(gates.GATES)
    assert {g["state"] for g in out["gates"]} == {"missing"}


@pytest.mark.parametrize("gate", [g.id for g in gates.GATES])
def test_any_single_missing_gate_blocks(gate):
    evidence = full()
    del evidence[gate]
    assert gates.release_gates(evidence)["blocked_by"] == [gate]


@pytest.mark.parametrize("gate, change, want", [
    ("duplicate_amounts", {"value": 1}, "not_met"),
    ("duplicate_amounts", {"checked": 0}, "missing"),
    ("duplicate_amounts", {"checked": None}, "missing"),
    ("duplicate_amounts", {"value": False}, "missing"),
    ("rewind_shown", {"value": False}, "not_met"),
    ("rewind_shown", {"evidence_ref": ""}, "missing"),
    ("legal_review", {"signed_by": None}, "missing"),
    ("precision_target", {"basis": "synthetic"}, "missing"),
    ("pilot_results", {"basis": "synthetic"}, "missing"),
])
def test_weak_evidence_does_not_pass(gate, change, want):
    evidence = full()
    evidence[gate] = {**evidence[gate], **change}
    assert state(evidence, gate) == want


def test_an_unknown_gate_is_refused():
    with pytest.raises(ValueError, match="unknown_gate"):
        gates.release_gates({"looks_fine": {"value": True}})


# ------------------------------------------------------------------ cohorts

USD = {"asset": "USD", "decimals": 2}


def cohort(**change):
    return {"cohort": "first", "reviews": 100, "review_seconds": 6000, "baseline_reviews": 100,
            "baseline_seconds": 9000, "discrepancies": 12, "baseline_discrepancies": 10,
            "mistakes": 1, "baseline_mistakes": 1,
            "tenants_offered": 4, "tenants_active": 3, "provider_expense": {"amount": "1200", **USD},
            "support_cost": {"amount": "900", **USD}, "rights_hold": True, **change}


def test_a_better_cohort_supports_expanding_and_shows_its_denominators():
    row = gates.cohort_scorecard([cohort()])["cohorts"][0]
    assert row["decision"] == "supports expanding"
    assert row["seconds_per_review"] == {"numerator": 6000, "denominator": 100}
    assert row["adoption"] == {"numerator": 3, "denominator": 4, "basis_points": 7500}
    assert row["provider_expense"] == {"amount": "1200", **USD}


@pytest.mark.parametrize("change, want", [
    ({"review_seconds": 9000}, "does not support expanding"),
    ({"mistakes": 2}, "does not support expanding"),
    ({"discrepancies": 9}, "does not support expanding"),
    ({"tenants_active": 0}, "does not support expanding"),
    ({"rights_hold": False}, "does not support expanding"),
    ({"rights_hold": None}, "not enough evidence"),
    ({"reviews": 1, "review_seconds": 1}, "not enough evidence"),
    ({"support_cost": None}, "not enough evidence"),
    ({"mistakes": None}, "not enough evidence"),
])
def test_time_saved_alone_is_not_enough(change, want):
    assert gates.cohort_scorecard([cohort(**change)])["decision"] == want


def test_every_cohort_must_support_it():
    assert gates.cohort_scorecard([])["decision"] == "not enough evidence"
    assert gates.cohort_scorecard([cohort(), cohort(mistakes=5)])["decision"] == "does not support expanding"
    assert gates.cohort_scorecard([cohort(), cohort(reviews=1)])["decision"] == "not enough evidence"


@pytest.mark.parametrize("change", [{"review_seconds": 1.5}, {"reviews": -1}, {"cohort": None}])
def test_a_malformed_cohort_is_refused(change):
    with pytest.raises(ValueError):
        gates.cohort_scorecard([cohort(**change)])


# ------------------------------------------------------------------ run label

def label(**change):
    values = {"release_sha": "a" * 40, "source_run": "run/1", "manifest_checksum": "b" * 64, "deployment_run": "run/2",
              "api_digest": "sha256:" + "c" * 64, "worker_digest": "sha256:" + "d" * 64,
              "schema_revision": "20261224_x",
              "effective_flags": {"FEATURE_WORK_EVIDENCE": True}, "tenant_scope": ["demo"],
              "fixture_results": "12 passed", "rollback_proof": "run/3", "unknowns": []}
    return {**{k: {"value": v, "source": gates.RUN_LABEL_FIELDS[k]} for k, v in values.items()}, **change}


def test_a_full_label_is_complete_and_no_known_unknowns_may_be_stated():
    assert gates.run_label(label())["state"] == "complete"
    assert gates.run_label(label(unknowns=None))["empty"] == ["unknowns"]


@pytest.mark.parametrize("name", [n for n, s in gates.RUN_LABEL_FIELDS.items() if s == "runtime"])
@pytest.mark.parametrize("source", ["build", "test", None])
def test_a_build_or_a_test_cannot_fill_a_runtime_field(name, source):
    out = gates.run_label(label(**{name: {**label()[name], "source": source}}))
    assert out["empty"] == [name] and out["fields"][name]["value"] is None
    assert "running system" in out["fields"][name]["reason"]


@pytest.mark.parametrize("name, value", [
    ("api_digest", "latest"), ("release_sha", "abc1234"), ("effective_flags", {})])
def test_a_tag_or_an_empty_value_is_not_a_record(name, value):
    assert gates.run_label(label(**{name: {**label()[name], "value": value}}))["empty"] == [name]


def test_an_empty_record_lists_every_field():
    assert gates.run_label({})["empty"] == list(gates.RUN_LABEL_FIELDS)
