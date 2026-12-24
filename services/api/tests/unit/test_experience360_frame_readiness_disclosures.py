"""A permanent disclosure is shown on a slot but never stops the frame being ready."""

from __future__ import annotations

from shared.intelligence_projections.composition import (
    _DISCLOSURE_REASON_CODES,
    _aggregate_frame_state,
)
from shared.intelligence_projections.contracts import (
    Experience360FrameSlot,
    Experience360PolicyDisposition,
)


def _slot(reasons):
    return Experience360FrameSlot(
        id="s", requirement="required", state="empty",
        policyDisposition=Experience360PolicyDisposition(state="allowed"),
        limitations=list(reasons), reasonCodes=list(reasons),
    )


def test_disclosed_limitations_do_not_block_the_frame():
    disclosure = next(code for code in _DISCLOSURE_REASON_CODES if code != "slot_disclosed_limitations")
    assert _aggregate_frame_state([_slot(["slot_disclosed_limitations", disclosure])]) == "empty"


def test_a_build_gap_or_unevaluated_freshness_still_blocks():
    assert _aggregate_frame_state([_slot(["slot_partial_implementation"])]) == "partial"
    assert _aggregate_frame_state([_slot(["freshness_not_evaluated"])]) == "partial"
