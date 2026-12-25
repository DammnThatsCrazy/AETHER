"""The frames both 360 clients check are the server's own.

``tests/fixtures/experience360/frame-contract-cases.json`` holds the cases the
web app (``apps/aether-web/src/features/experience-frame/frame-contract.ts``)
and the Access Kit (``packages/access-kit/src/experience360.mjs``) run their
frame contract check against:

- every product 360 surface and subject kind, composed here by the real frame
  runtime (both the projection path and the direct Account/Identity path), plus
  a requested-slot read with ``asOf``; each must pass with no violation;
- hand-built breaches of one server guarantee each, with the exact violation
  codes both clients must report.

Real frames are reduced to the fields the check reads, and their instants are
pinned, so the file is stable. This test fails when the committed file no
longer matches what the server composes. Regenerate after a reviewed change:

    UPDATE_FRAME_CONTRACT_FIXTURES=1 python -m pytest tests/unit/test_experience360_frame_contract_fixture.py
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from shared.intelligence_projections.contracts import (  # noqa: E402
    Experience360FrameRequest,
    ProjectionSubject,
)
from shared.intelligence_projections.frame_runtime import build_experience360_frame  # noqa: E402
from shared.intelligence_projections.generated_registry import (  # noqa: E402
    PRODUCT_360_SURFACE_DEFINITIONS,
)

FIXTURE = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "experience360" / "frame-contract-cases.json"
GENERATED_AT = "2026-10-18T12:00:00Z"
SOURCE_AS_OF = "2026-10-18T11:00:00Z"
_DIRECT_SURFACES = {"account360", "identity360"}


def _reduce_slot(slot: dict) -> dict:
    reduced = {"id": slot["id"], "requirement": slot["requirement"], "state": slot["state"]}
    if slot.get("content") is not None:
        reduced["content"] = {"present": True}
    freshness = slot.get("freshness") or {}
    if freshness.get("state"):
        reduced["freshness"] = {"state": freshness["state"]}
        if freshness.get("sourceAsOf"):
            reduced["freshness"]["sourceAsOf"] = SOURCE_AS_OF
    quality = slot.get("quality") or {}
    if quality.get("state"):
        reduced["quality"] = {"state": quality["state"]}
    policy = slot.get("policyDisposition") or {}
    if policy.get("state"):
        reduced["policyDisposition"] = {"state": policy["state"]}
    return reduced


def _reduce_frame(frame: dict, *, requested_as_of=None) -> dict:
    reduced = {
        "surfaceId": frame["surfaceId"],
        "subject": {"kind": frame["subject"]["kind"], "id": frame["subject"]["id"]},
        "state": frame["state"],
        "generatedAt": frame["generatedAt"],
        "slots": [_reduce_slot(slot) for slot in frame["slots"]],
        "warnings": sorted(set(frame.get("warnings") or [])),
        "ownsCanonicalTruth": frame["ownsCanonicalTruth"],
    }
    if frame.get("asOf"):
        # Without a requested asOf the frame anchors on the providers' read time;
        # pin that one. A requested asOf is the server's echo and is kept as sent.
        reduced["asOf"] = frame["asOf"] if requested_as_of else SOURCE_AS_OF
    return reduced


async def _real_frames() -> list[dict]:
    from dependencies.projection_plane import register_implemented_projection_providers
    from identity.account360_provider import Account360Provider
    from shared.intelligence_projections.registry import ProviderRegistry
    from shared.projection_engine.executor import ProjectionExecutor
    from shared.projection_engine.runtime import ProjectionRuntime
    from tests.unit.test_experience360_surface_matrix import (
        _AccountSource,
        _AllowedPolicy,
        _IdentityReader,
    )

    registry = ProviderRegistry()
    register_implemented_projection_providers(registry)
    runtime = ProjectionRuntime(executor=ProjectionExecutor(registry=registry))

    async def build(surface_id, kind, *, slot_ids=None, as_of=None):
        events: list = []
        wire = {"surfaceId": surface_id, "subject": {"kind": kind, "id": f"{surface_id}-{kind}"}}
        if slot_ids is not None:
            wire["requestedSlotIds"] = list(slot_ids)
        if as_of is not None:
            wire["asOf"] = as_of
        request = Experience360FrameRequest(
            surfaceId=surface_id, tenantId="tenant-frame-contract",
            subject=ProjectionSubject(kind=kind, id=wire["subject"]["id"]),
            includeEvidence=True, requestedSlotIds=slot_ids, asOf=as_of,
        )
        frame = await build_experience360_frame(
            request, policy_evaluator=_AllowedPolicy(events), projection_runtime=runtime,
            account360_provider=(Account360Provider(source=_AccountSource(events))
                                 if surface_id == "account360" else None),
            identity360_provider=_IdentityReader(events) if surface_id == "identity360" else None,
            generated_at=GENERATED_AT,
        )
        label = f"server: {surface_id}/{kind}" + (" requested slots" if slot_ids else "") + (" asOf" if as_of else "")
        return {"name": label, "request": wire,
                "frame": _reduce_frame(json.loads(frame.model_dump_json(exclude_none=True)),
                                       requested_as_of=as_of),
                "expect": []}

    cases = []
    for surface_id, surface in PRODUCT_360_SURFACE_DEFINITIONS.items():
        for kind in surface["subjectKinds"]:
            cases.append(await build(surface_id, kind))
    profile_slots = [slot["id"] for slot in PRODUCT_360_SURFACE_DEFINITIONS["profile360"]["domainSlots"]][:2]
    cases.append(await build("profile360", "entity", slot_ids=profile_slots, as_of="2026-10-18T07:00:00-05:00"))
    assert {case["request"]["surfaceId"] for case in cases} >= _DIRECT_SURFACES
    return cases


def _ready_frame() -> tuple[dict, dict]:
    """A frame the server would call ready: every required slot usable."""
    slots = [slot["id"] for slot in PRODUCT_360_SURFACE_DEFINITIONS["profile360"]["domainSlots"]][:3]
    request = {"surfaceId": "profile360", "subject": {"kind": "entity", "id": "ready-1"}, "requestedSlotIds": slots}
    usable = {"freshness": {"state": "fresh", "sourceAsOf": SOURCE_AS_OF}, "quality": {"state": "adequate"},
              "policyDisposition": {"state": "allowed"}}
    frame = {
        "surfaceId": "profile360", "subject": {"kind": "entity", "id": "ready-1"}, "state": "ready",
        "generatedAt": GENERATED_AT,
        "slots": [
            {"id": slots[0], "requirement": "required", "state": "available", "content": {"present": True}, **usable},
            {"id": slots[1], "requirement": "required", "state": "empty", "quality": {"state": "not_applicable"},
             "policyDisposition": {"state": "allowed"}},
            {"id": slots[2], "requirement": "optional", "state": "not_applicable",
             "policyDisposition": {"state": "allowed"}},
        ],
        "warnings": [], "ownsCanonicalTruth": False,
    }
    return request, frame


def _suppress_first_slot_keeping_content(frame: dict) -> None:
    frame["slots"][0]["state"] = "suppressed"
    frame["state"] = "partial"  # a suppressed required slot is never ready


def _breach_cases() -> list[dict]:
    request, ready = _ready_frame()

    def case(name, expect, mutate=None, mutate_request=None):
        r, f = copy.deepcopy(request), copy.deepcopy(ready)
        if mutate_request:
            mutate_request(r)
        if mutate:
            mutate(f)
        return {"name": name, "request": r, "frame": f, "expect": sorted(expect)}

    def set_(path, value):
        def apply(frame):
            target = frame
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
        return apply

    return [
        case("a ready frame with every required slot usable", []),
        case("asOf echoed at the same instant in another offset", [],
             mutate=set_(["asOf"], "2026-10-18T05:00:00-05:00"),
             mutate_request=lambda r: r.__setitem__("asOf", "2026-10-18T10:00:00Z")),
        case("another surface than requested", ["surface_mismatch"], set_(["surfaceId"], "agent360")),
        case("another subject than requested", ["subject_mismatch"], set_(["subject", "id"], "someone-else")),
        case("the same slot twice", ["slot_id_duplicate"],
             lambda f: f["slots"].append(copy.deepcopy(f["slots"][0]))),
        case("a slot the surface does not have", ["slot_not_in_surface"],
             lambda f: f["slots"].append({"id": "made_up_slot", "requirement": "optional", "state": "unknown"})),
        case("a requested slot left out", ["requested_slot_missing"], lambda f: f["slots"].pop()),
        case("a slot that was not requested", ["slot_not_requested"],
             mutate_request=lambda r: r["requestedSlotIds"].pop()),
        case("generatedAt without a timezone", ["generated_at_invalid"], set_(["generatedAt"], "2026-10-18 12:00:00")),
        case("asOf that is not a real instant", ["as_of_invalid"], set_(["asOf"], "2026-02-30T00:00:00Z")),
        case("asOf at another instant than requested", ["as_of_mismatch"],
             mutate=set_(["asOf"], "2026-10-17T10:00:00Z"),
             mutate_request=lambda r: r.__setitem__("asOf", "2026-10-18T10:00:00Z")),
        case("a fresh slot whose source is dated in the future", ["slot_fresh_with_future_source"],
             set_(["slots", 0, "freshness", "sourceAsOf"], "2026-10-18T12:05:00Z")),
        case("ready with a required slot whose quality is not established", ["ready_with_unusable_required_slot"],
             set_(["slots", 0, "quality", "state"], "unknown")),
        case("ready with a required slot that is stale", ["ready_with_unusable_required_slot"],
             set_(["slots", 1, "state"], "stale")),
        case("a suppressed slot that still carries content", ["withheld_slot_carries_content"],
             _suppress_first_slot_keeping_content),
        case("a not-applicable slot that carries content", ["withheld_slot_carries_content"],
             set_(["slots", 2, "content"], {"present": True})),
        case("policy denied but the slot is not suppressed",
             ["policy_withheld_slot_not_suppressed", "ready_with_unusable_required_slot"],
             set_(["slots", 0, "policyDisposition", "state"], "denied")),
    ]


def _cases() -> dict:
    return {
        "description": (
            "Generated by services/api/tests/unit/test_experience360_frame_contract_fixture.py. "
            "Each case: the request a client sent, the frame it received, and the exact frame "
            "contract violation codes it must report (sorted, unique)."
        ),
        "cases": asyncio.run(_real_frames()) + _breach_cases(),
    }


def test_frame_contract_cases_match_what_the_server_composes():
    current = _cases()
    if os.environ.get("UPDATE_FRAME_CONTRACT_FIXTURES") == "1":
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    committed = json.loads(FIXTURE.read_text())
    assert committed == json.loads(json.dumps(current)), (
        "The composed 360 frames changed; review the client frame contract checks "
        "(apps/aether-web/src/features/experience-frame/frame-contract.ts and "
        "packages/access-kit/src/experience360.mjs), then regenerate with "
        "UPDATE_FRAME_CONTRACT_FIXTURES=1"
    )


def test_real_frames_keep_the_guarantees_the_clients_enforce():
    """Server-side mirror of the two rules that need no catalog or request."""
    for case in asyncio.run(_real_frames()):
        for slot in case["frame"]["slots"]:
            policy = (slot.get("policyDisposition") or {}).get("state")
            assert not (policy in {"denied", "redacted", "unknown"} and slot["state"] != "suppressed"), case["name"]
            assert not (slot["state"] in {"suppressed", "not_applicable"} and "content" in slot), case["name"]
