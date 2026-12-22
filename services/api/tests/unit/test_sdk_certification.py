"""U5 server-side certification for the shared mobile SDK script.

``packages/shared/contracts/sdk-certification-v1.json`` is the one script every
mobile SDK (React Native, iOS, Android) is certified against. Each SDK's own
test drives its public API and checks the emitted type and properties. This
test checks the server side of the same script: every expected event, in the
shape a mobile SDK sends it, passes the ``POST /v1/batch`` contract, uses a
registered canonical type, and interprets to the listed semantic fact.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingestion.ingestion.batch import BatchRequest
from shared.semantic import fact_from_sdk_event

ROOT = Path(__file__).resolve().parents[4]
VECTOR = json.loads((ROOT / "packages/shared/contracts/sdk-certification-v1.json").read_text())
REGISTERED = {e["type"] for e in json.loads((ROOT / "packages/shared/contracts/event-registry.json").read_text())["events"]}
PLATFORMS = {
    "ios": {"name": "@olympuslabs/aether-ios", "version": "0.1.0-alpha.0"},
    "android": {"name": "@olympuslabs/aether-android", "version": "0.1.0-alpha.0"},
    "react-native": {"name": "@olympuslabs/aether-react-native", "version": "0.1.0-alpha.0"},
}


def _mobile_event(step: dict, index: int, platform: str) -> dict:
    expected = step["expected"]
    return {
        "id": f"cert-{platform}-{index}",
        "type": expected["type"],
        "timestamp": "2026-11-23T10:00:00.000Z",
        "sessionId": f"cert-session-{platform}",
        "anonymousId": f"cert-anon-{platform}",
        "userId": expected["userId"],
        "properties": dict(expected["properties"]),
        "context": {
            "library": PLATFORMS[platform],
            "surface": platform if platform != "react-native" else "ios",
            "schemaVersion": "1.0.0",
            "sequence": {"event": index},
            "tenantId": "t-cert",
            "consent": {"purposes": ["analytics", "commerce"]},
        },
    }


def test_every_step_uses_a_registered_canonical_type():
    assert {step["expected"]["type"] for step in VECTOR["steps"]} <= REGISTERED


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
def test_the_script_passes_the_batch_contract(platform):
    batch = [_mobile_event(step, i, platform) for i, step in enumerate(VECTOR["steps"])]
    request = BatchRequest.model_validate({"batch": batch, "sentAt": "2026-11-23T10:00:01.000Z"})
    assert [event.type for event in request.batch] == [s["expected"]["type"] for s in VECTOR["steps"]]


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
def test_every_step_interprets_to_the_certified_fact(platform):
    for index, step in enumerate(VECTOR["steps"]):
        fact = fact_from_sdk_event(_mobile_event(step, index, platform))
        want = step["fact"]
        assert fact is not None, step["call"]
        assert fact.binding == "registry", step["call"]
        assert (fact.action, fact.object.kind, fact.object.id) == (
            want["action"], want["objectKind"], want["objectId"]), step["call"]
        if "value" in want:
            assert (fact.value.amount, fact.value.currency) == (want["value"]["amount"], want["value"]["currency"])
        assert fact.actor.ref.id == VECTOR["userId"]


def test_all_platforms_produce_the_same_meaning():
    def meaning(platform):
        return [
            (f.action, f.object.kind, f.object.id, f.value)
            for f in (fact_from_sdk_event(_mobile_event(s, i, platform)) for i, s in enumerate(VECTOR["steps"]))
        ]

    assert meaning("ios") == meaning("android") == meaning("react-native")
