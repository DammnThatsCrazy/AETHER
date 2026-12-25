"""Availability is not permission to act: action eligibility over 360 frames."""

from __future__ import annotations

import os

import pytest
from fastapi import HTTPException

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from shared.intelligence_projections.action_eligibility import (  # noqa: E402
    evaluate_action_eligibility,
    slot_use,
)


def _slot(sid, state, *, freshness="fresh", quality="adequate", policy="allowed", requirement="required"):
    return {"id": sid, "state": state, "requirement": requirement,
            "freshness": {"state": freshness}, "quality": {"state": quality},
            "policyDisposition": {"state": policy}}


@pytest.mark.parametrize("slot,expected", [
    (_slot("a", "available"), "use"),
    (_slot("a", "empty", quality="not_applicable"), "use"),
    (_slot("a", "available", quality="unknown"), "validate_first"),
    (_slot("a", "available", freshness="unknown"), "refresh_first"),
    (_slot("a", "stale"), "refresh_first"),
    (_slot("a", "degraded"), "verified_inputs_only"),
    (_slot("a", "conflicted"), "stop"),
    (_slot("a", "unknown"), "do_not_infer"),
    (_slot("a", "not_applicable"), "do_not_retry"),
    (_slot("a", "suppressed"), "do_not_use"),
    (_slot("a", "available", policy="redacted"), "do_not_use"),
    # An empty read of a partly implemented slot is not evidenced absence.
    ({**_slot("a", "empty"), "reasonCodes": ["slot_partial_implementation"]}, "do_not_infer"),
    # A disclosed limitation qualifies the slot without blocking it.
    ({**_slot("a", "empty"), "reasonCodes": ["slot_disclosed_limitations"]}, "use"),
])
def test_slot_use_follows_the_operating_rules(slot, expected):
    assert slot_use(slot) == expected


def test_a_consequential_action_needs_every_required_slot_usable():
    frame = {"surfaceId": "profile360", "state": "partial", "slots": [
        _slot("timezone", "available"), _slot("consent", "available", quality="unknown"),
        _slot("extra", "unknown", requirement="optional"),
    ]}
    verdict = evaluate_action_eligibility(frame, action="schedule_outreach")
    assert verdict["eligible"] is False and verdict["verdict"] == "validate_first"
    assert verdict["blockingSlots"] == ["consent"]
    # Only the slots the action names count; an investigation may always read.
    assert evaluate_action_eligibility(frame, action="x", required_slot_ids=["timezone"])["eligible"] is True
    investigate = evaluate_action_eligibility(frame, action="investigate", consequential=False)
    assert investigate["eligible"] is True and investigate["verdict"] == "validate_first"
    # A named slot the frame does not carry is unknown, never assumed fine.
    assert evaluate_action_eligibility(frame, action="x", required_slot_ids=["nope"])["verdict"] == "do_not_infer"


@pytest.mark.asyncio
async def test_eligibility_route_composes_the_frame_through_the_governed_path():
    from shared.intelligence_projections.generated_registry import PRODUCT_360_SURFACE_DEFINITIONS
    from shared.intelligence_projections.routes import (
        Experience360EligibilityBody,
        post_experience360_frame_eligibility,
    )
    from tests.unit.test_experience360_surface_matrix import _AllowedPolicy, _EmptyProjectionRuntime

    events: list = []
    app_state = type("S", (), {"experience360_policy_evaluator": _AllowedPolicy(events),
                               "experience360_projection_runtime": _EmptyProjectionRuntime(events)})()
    tenant = type("T", (), {"tenant_id": "tenant-eligibility",
                            "require_permission": lambda _self, _p: None})()
    request = type("R", (), {"state": type("RS", (), {"tenant": tenant})(),
                             "app": type("A", (), {"state": app_state})()})()
    surface_id = "commerce360"
    kind = PRODUCT_360_SURFACE_DEFINITIONS[surface_id]["subjectKinds"][0]
    body = Experience360EligibilityBody(surfaceId=surface_id, subject={"kind": kind, "id": "s-1"},
                                        action="adjust_campaign_spend")
    result = await post_experience360_frame_eligibility(body, request)
    assert events and events[0][0] == "policy"  # policy evaluated before any read
    assert result["action"] == "adjust_campaign_spend" and result["eligible"] is False
    assert result["slots"] and result["blockingSlots"]

    bad = Experience360EligibilityBody(surfaceId=surface_id, subject={"kind": kind, "id": "s-1"},
                                       action="x", actionSlotIds=["no_such_slot"])
    with pytest.raises(HTTPException) as exc:
        await post_experience360_frame_eligibility(bad, request)
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_an_empty_partly_implemented_slot_never_makes_an_action_eligible(monkeypatch):
    """choice360.fulfilled is unknown until delivery is joined, even when its read is empty."""
    from types import SimpleNamespace

    from config.settings import settings
    from shared.intelligence_projections.routes import (
        Experience360EligibilityBody,
        post_experience360_frame_eligibility,
    )
    from tests.unit.test_experience360_surface_matrix import _AllowedPolicy, _EmptyProjectionRuntime

    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=True))
    events: list = []
    app_state = type("S", (), {"experience360_policy_evaluator": _AllowedPolicy(events),
                               "experience360_projection_runtime": _EmptyProjectionRuntime(events)})()
    tenant = type("T", (), {"tenant_id": "tenant-eligibility",
                            "require_permission": lambda _self, _p: None})()
    request = type("R", (), {"state": type("RS", (), {"tenant": tenant})(),
                             "app": type("A", (), {"state": app_state})()})()
    body = Experience360EligibilityBody(surfaceId="choice360", subject={"kind": "decision", "id": "d-1"},
                                        action="close_decision", actionSlotIds=["fulfilled"])
    result = await post_experience360_frame_eligibility(body, request)
    assert result["eligible"] is False
    assert result["blockingSlots"] == ["fulfilled"]
    assert result["slots"]["fulfilled"]["use"] == "do_not_infer"
