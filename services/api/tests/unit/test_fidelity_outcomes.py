import pytest

from intelligence.intelligence.outcome_ledger import OutcomeLedgerAggregator
from intelligence.risk360.fanout_calibration import replay_periods


def test_historical_error_rates_require_labels_and_evidence():
    good = {"confirmed": False, "signals": {"authority_failure_rate": 0.01}}
    bad = {"confirmed": True, "signals": {"authority_failure_rate": 0.3}}
    earlier, later = replay_periods([
        ("2026-05-02T00:00:00Z", [bad, {**bad, "confirmed": False}, {"confirmed": True}]),
        ("2026-05-01T00:00:00Z", [good, {**good, "confirmed": True}]),
    ])
    assert earlier["false_negative_rate"] == 1 and earlier["false_positive_rate"] == 0
    assert later["change"] == {"false_positive_rate": 1, "false_negative_rate": -1}
    assert later["excluded"] == 1 and not later["sufficient"]


@pytest.mark.parametrize("change,observed", [
    ({}, True), ({"tenant_id": "foreign"}, False), ({"action_id": "wrong"}, False),
    ({"currency": "EUR"}, False), ({"value": None}, False), ({"observed_window": {}}, False),
])
def test_only_comparable_post_action_observations_measure_a_claim(change, observed):
    base = {"tenant_id": "t", "recommendation_id": "r"}
    candidate = {"action_key": "renew", "action_type": "contact", "currency": "USD"}
    rec = {**base, "entity_id": "e", "recommendation_type": "retention", "expected_value": 10,
           "recommended_action": candidate, "computed_at": "2026-01-01T00:00:00Z"}
    decision = {**base, "selected_action": candidate, "decision_id": "d", "decision_status": "approved",
                "created_at": "2026-01-01T12:00:00Z"}
    action = {**base, "action_id": "a", "decision_id": "d", "status": "executed", "action_type": "contact",
              "created_at": "2026-01-02T00:00:00Z"}
    outcome = {**base, "action_id": "a", "outcome_id": "o", "entity_id": "e", "outcome_type": "retention",
               "currency": "USD", "value": 12.25, "computed_at": "2026-02-02T00:00:00Z",
               "observed_window": {"start": "2026-01-03T00:00:00Z", "end": "2026-02-01T00:00:00Z"}, **change}
    ledger = OutcomeLedgerAggregator()
    report = ledger.build([rec], [decision], [action], [outcome])
    evidence = report["items"][0]["claim_comparison"]
    assert evidence["difference"] == ("2.25" if observed else None)
    assert evidence["causal"] is False
    assert ledger.build([rec], [], [], [])["items"][0]["observed_value"] is None


def test_mixed_currencies_are_not_totaled_and_foreign_tenant_outcomes_are_excluded():
    rec = {"tenant_id": "t", "recommendation_id": "r"}
    dollar = {**rec, "currency": "USD", "value": 2}
    ledger = OutcomeLedgerAggregator()
    mixed = ledger.build([rec], [], [], [dollar, {**dollar, "currency": "EUR"}])
    assert mixed["summary"]["observed_value"] is None
    assert mixed["by_entity"][0]["observed_value"] is None
    other = ledger.build([rec], [], [], [dollar, {**dollar, "tenant_id": "other"}])
    assert other["summary"]["observed_value"] == 2
