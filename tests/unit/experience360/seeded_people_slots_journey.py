"""Seeded WO-08 people-surface slot scenario, driven only through public routes.

Run as a script (``python seeded_people_slots_journey.py``). It boots
``main.app`` with the staging release flags on local in-memory storage (the
same setup as ``seeded_agentic_journey.py``) and walks the journey that proves
required Profile 360, Identity 360 and Location 360 slots:

1. sign in (loopback development session);
2. a visitor consents and is identified through the Web SDK intake
   (``POST /v1/batch``); the tenant resolves the person
   (``POST /v1/profile/resolve``);
3. the person grants ``location`` consent, the tenant enables declared
   addresses in its location policy (``PUT /v1/geo/policy``) and records the
   person's declared address (``POST /v1/geo/declared``);
4. the same browser is later identified as a different user with the same
   email, a contradictory user binding the identity resolver must hold as an
   open conflict rather than merge;
5. read Profile 360, Identity 360 and Location 360 for the person over HTTP.

It prints one JSON document: each frame's slot states, reason codes and
evidence counts, plus the content facts the test asserts.
``test_seeded_people_slots_journey.py`` asserts them, and
``slot_acceptance.PROOFS["people_slots"]`` names the slots it proves.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

# WORLD_USER (world_probe.py) makes every journey act for one shared person.
USER = os.environ.get("WORLD_USER", "people-user-1")
SECOND_USER = "people-user-2"
ANONYMOUS = "people-anon-1"
SESSION = "people-session-1"
EMAIL = "people-user@example.com"
LIBRARY = {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"}
PURPOSES = ["analytics", "marketing", "personalization"]
EVENTS = (
    ("identify", "2026-11-21T10:00:00.000Z", USER,
     {"traits": {"email": EMAIL, "name": "People User"}}),
    ("page", "2026-11-21T10:00:05.000Z", USER,
     {"url": "https://shop.example/", "path": "/", "title": "Home"}),
    ("track", "2026-11-21T10:01:00.000Z", USER,
     {"event": "product_viewed", "sku": "sku-1"}),
)
CONFLICTING_IDENTIFY = (
    "identify", "2026-11-21T10:10:00.000Z", SECOND_USER, {"traits": {"email": EMAIL}},
)


def _context(sequence: int) -> dict:
    return {
        "library": LIBRARY, "surface": "web", "schemaVersion": "1.0.0",
        "sequence": {"event": sequence}, "consent": {"purposes": PURPOSES},
        "locale": "en-US", "timezone": "UTC", "utcOffsetMinutes": 0,
        "timeZoneSource": "device", "clockSource": "device",
    }


def _event(index: int, kind: str, at: str, user_id: str, body: dict) -> dict:
    event = {"id": f"people-evt-{index}", "type": kind, "timestamp": at,
             "sessionId": SESSION, "anonymousId": ANONYMOUS, "userId": user_id,
             "context": _context(index)}
    if kind == "identify":
        event["traits"] = body["traits"]
    else:
        event["properties"] = body
    return event


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") == "published" for row in outbox.values()):
            return
        time.sleep(0.25)


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    facts: dict[str, object] = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"{method} {path}", "status": response.status_code,
                    "body": response.text[:500], "steps": steps,
                }))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": PURPOSES, "granted": True,
            "source": "seeded_people_slots_journey", "mode": "opt_in",
            "idempotency_key": "people-consent-1",
        })
        visit = call("POST", "/v1/batch", {
            "sentAt": "2026-11-21T10:01:30.000Z",
            "batch": [_event(index, *event) for index, event in enumerate(EVENTS)],
        })
        _wait_for_outbox()
        time.sleep(3.0)
        person = (call("POST", "/v1/profile/resolve", {"user_id": USER}).get("data") or {}).get(
            "canonical_entity_id"
        )
        if not person:
            raise SystemExit(json.dumps({"failed_step": "profile resolve", "steps": steps}))

        call("POST", "/v1/consent/records", {
            "user_id": person, "purposes": ["analytics", "location"], "granted": True,
            "source": "seeded_people_slots_journey", "mode": "opt_in",
            "idempotency_key": "people-consent-location",
        })
        call("PUT", "/v1/geo/policy", {"enabled_sources": ["declared_address"]})
        declared = call("POST", "/v1/geo/declared", {
            "entity_id": person, "country": "US", "region": "CA", "city": "San Francisco",
            "observed_at": "2026-11-21T10:05:00Z",
        })["data"]
        facts["declared_address"] = {
            "recorded": declared.get("recorded"), "graph_precision": declared.get("graph_precision"),
        }

        # The tenant links the person's wallet in its canonical wallet registry.
        call("POST", "/v1/flows/wallets", {
            "wallet_id": "people-wallet-1", "owner_entity_id": person,
            "chain": "eip155:8453", "address": "0x00000000000000000000000000000000000peop1",
        })

        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": SECOND_USER, "purposes": PURPOSES,
            "granted": True, "source": "seeded_people_slots_journey", "mode": "opt_in",
            "idempotency_key": "people-consent-2",
        })
        conflict = call("POST", "/v1/batch", {
            "sentAt": "2026-11-21T10:10:30.000Z",
            "batch": [_event(len(EVENTS), *CONFLICTING_IDENTIFY)],
        })
        _wait_for_outbox()
        time.sleep(2.0)

        for surface in ("profile360", "identity360", "location360"):
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": "entity", "id": person}})
            frames[surface] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", []),
                 "evidenceCount": len(slot.get("evidenceRefs") or [])}
                for slot in frame["slots"]
            ]
            slots = {slot["id"]: slot for slot in frame["slots"]}
            if surface == "identity360":
                read = (slots["conflicts"].get("content") or {}).get("identityAuthorityRead") or {}
                facts["identity_conflicts"] = [
                    {"type": item.get("type"), "status": item.get("status")}
                    for item in (read.get("content") or {}).get("items") or []
                ]
            if surface == "location360":
                facts["location_frame_defects"] = sorted({
                    code for slot in frame["slots"] for code in slot.get("reasonCodes", [])
                    if code == "projection_section_authority_refs_invalid"
                })
    return {
        "steps": steps,
        "person": person,
        "visit_accepted": visit.get("accepted"),
        "conflict_accepted": conflict.get("accepted"),
        "frames": frames,
        "facts": facts,
    }


if __name__ == "__main__":
    _apply_staging_flags()
    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")
    logging.disable(logging.WARNING)
    print("SEEDED_PEOPLE_SLOTS_RESULT " + json.dumps(_journey()))
