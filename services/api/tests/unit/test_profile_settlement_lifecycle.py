"""Settlement attempts resolve to one outcome per payment before value is summed."""

from identity.profile.aggregator import _resolve_settlement_lifecycle


def _ev(intent, status, at, amount="100"):
    return {"intent_id": intent, "status": status, "occurred_at": at, "amount": amount, "currency": "USD",
            "settlement_event_id": f"{intent}-{status}-{at}"}


def test_a_retried_payment_is_one_settled_payment():
    out = _resolve_settlement_lifecycle([
        _ev("pi-1", "submitted", "2026-01-01T00:00:00Z"),
        _ev("pi-1", "failed", "2026-01-01T00:01:00Z"),
        _ev("pi-1", "settled", "2026-01-01T00:02:00Z"),
    ])
    assert out["operations"] == 1
    assert len(out["settled"]) == 1 and out["settled"][0]["status"] == "settled"
    assert out["failed"] == [] and out["pending"] == []


def test_a_reversal_takes_the_payment_out_of_settled():
    out = _resolve_settlement_lifecycle([
        _ev("pi-1", "settled", "2026-01-01T00:00:00Z"),
        _ev("pi-1", "reversed", "2026-01-02T00:00:00Z"),
        _ev("pi-2", "settled", "2026-01-01T00:00:00Z"),
        _ev("pi-3", "timeout", "2026-01-01T00:00:00Z"),
        _ev("pi-4", "submitted", "2026-01-01T00:00:00Z"),
    ])
    assert out["operations"] == 4
    assert [e["intent_id"] for e in out["settled"]] == ["pi-2"]
    assert [e["intent_id"] for e in out["reversed"]] == ["pi-1"]
    assert [e["intent_id"] for e in out["failed"]] == ["pi-3"]
    assert [e["intent_id"] for e in out["pending"]] == ["pi-4"]


def test_events_without_an_intent_are_their_own_operation():
    out = _resolve_settlement_lifecycle([
        {"status": "settled", "settlement_event_id": "a"}, {"status": "settled", "settlement_event_id": "b"},
    ])
    assert out["operations"] == 2 and len(out["settled"]) == 2
