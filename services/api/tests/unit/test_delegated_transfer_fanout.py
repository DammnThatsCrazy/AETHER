"""Delegated transfer fan-out: Risk360 agent_amplification's evidence-backed signal."""

from __future__ import annotations

from intelligence.risk360.provider import _is_agent_amplification_signal
from intelligence.risk360.signals import (
    DELEGATED_FANOUT_MIN_TARGETS,
    signal_from_delegated_transfer_fanout,
)

TENANT = "t1"
AGENT = "agent-1"
DELEGATION = {
    "delegation_id": "del-1", "tenant_id": TENANT, "grantee_entity_id": AGENT,
    "starts_at": "2026-11-01T00:00:00+00:00", "ends_at": None, "revoked_at": None,
}


def _transfer(index: int, **overrides):
    row = {
        "transfer_id": f"tx-{index}", "tenant_id": TENANT, "attributed_agent_id": AGENT,
        "delegation_id": "del-1", "to_entity_id": f"r-{index}",
        "occurred_at": f"2026-11-0{2 + index}T00:00:00+00:00",
    }
    row.update(overrides)
    return row


def test_five_recipients_under_one_delegation_yield_a_cited_signal():
    signals = signal_from_delegated_transfer_fanout(
        DELEGATION, [_transfer(i) for i in range(5)], tenant_id=TENANT, agent_id=AGENT,
    )
    assert len(signals) == 1
    signal = signals[0]
    assert signal.subject_kind == "agent" and signal.subject_id == AGENT
    assert signal.score is None
    assert [ref.id for ref in signal.evidence_refs] == ["del-1", "tx-0", "tx-1", "tx-2", "tx-3", "tx-4"]
    assert _is_agent_amplification_signal(signal, "agent")


def test_below_threshold_or_repeated_recipients_yield_nothing():
    four = [_transfer(i) for i in range(DELEGATED_FANOUT_MIN_TARGETS - 1)]
    assert signal_from_delegated_transfer_fanout(DELEGATION, four, tenant_id=TENANT, agent_id=AGENT) == []
    same = [_transfer(i, to_entity_id="r-0") for i in range(6)]
    assert signal_from_delegated_transfer_fanout(DELEGATION, same, tenant_id=TENANT, agent_id=AGENT) == []


def test_transfers_outside_the_grant_or_scope_do_not_count():
    rows = [_transfer(i) for i in range(4)] + [
        _transfer(4, occurred_at="2026-10-01T00:00:00+00:00"),  # before the grant
        _transfer(5, tenant_id="other"),
        _transfer(6, delegation_id="del-2"),
        _transfer(7, attributed_agent_id="agent-2"),
    ]
    assert signal_from_delegated_transfer_fanout(DELEGATION, rows, tenant_id=TENANT, agent_id=AGENT) == []
    revoked = dict(DELEGATION, revoked_at="2026-11-04T00:00:00+00:00")
    five = [_transfer(i) for i in range(5)]
    assert signal_from_delegated_transfer_fanout(revoked, five, tenant_id=TENANT, agent_id=AGENT) == []


def test_a_delegation_to_another_grantee_yields_nothing():
    other = dict(DELEGATION, grantee_entity_id="agent-2")
    five = [_transfer(i) for i in range(5)]
    assert signal_from_delegated_transfer_fanout(other, five, tenant_id=TENANT, agent_id=AGENT) == []
