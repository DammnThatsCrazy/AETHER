from datetime import datetime, timedelta, timezone

from shared.agents.field_states import FIELD_STATES, Evidence, field_from_evidence, weakest

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def ev(eid, value, strength="reported", **kw):
    return Evidence(evidence_id=eid, value=value, reporter="producer", validation_method="self_reported",
                    strength=strength, scope="tenant", observed_at=T0, **kw)


def test_states_are_exactly_the_spec_set():
    assert set(FIELD_STATES) == {"confirmed", "reported", "candidate", "conflicting", "unknown", "withheld"}


def test_no_evidence_unknown():
    f = field_from_evidence([])
    assert f.state == "unknown" and f.value is None


def test_withheld_hides_value_and_ids():
    f = field_from_evidence([ev("e1", "alice", "confirmed")], visible=False)
    d = f.to_dict()
    assert f.state == "withheld" and d["value"] is None and d["evidence_ids"] == [] and d["conflicting_values"] == []


def test_disagreement_is_conflicting():
    f = field_from_evidence([ev("e1", "claude", "confirmed"), ev("e2", "cursor")])
    assert f.state == "conflicting" and set(f.conflicting_values) == {"claude", "cursor"}
    assert set(f.evidence_ids) == {"e1", "e2"} and f.value is None


def test_strongest_agreeing_strength_wins():
    f = field_from_evidence([ev("e1", "claude", "candidate"), ev("e2", "claude", "confirmed")])
    assert f.state == "confirmed" and f.value == "claude" and set(f.evidence_ids) == {"e1", "e2"}


def test_expired_evidence_ignored():
    old = ev("e1", "claude", "confirmed", valid_from=T0, valid_to=T0 + timedelta(hours=1))
    assert field_from_evidence([old], at=T0 + timedelta(hours=2)).state == "unknown"
    assert field_from_evidence([old], at=T0 + timedelta(minutes=5)).state == "confirmed"


def test_mapping_version_carried():
    assert field_from_evidence([ev("e1", "x")], mapping_version=3).to_dict()["mapping_version"] == 3


def test_weakest_order():
    assert weakest(["confirmed", "reported"]) == "reported"
    assert weakest(["confirmed", "unknown", "candidate"]) == "unknown"
    assert weakest(["conflicting", "withheld"]) == "withheld"
    assert weakest([]) == "unknown"
