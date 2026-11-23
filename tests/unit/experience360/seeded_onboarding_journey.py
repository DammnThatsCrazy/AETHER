"""Seeded tenant onboarding journey: from activation to first data, via public routes.

Run as a script. It boots ``main.app`` with the staging release flags on local
in-memory storage and walks what a new tenant does:

1. signs in (loopback development session) and reads activation status;
2. selects a plan and the Web SDK, and creates an SDK key (returned once);
3. sends the dashboard test event (``POST /v1/activation/test-event``);
4. installs the SDK: a separate client with no session sends consent-bearing
   ``identify`` and ``page`` events through ``POST /v1/batch`` using only the
   newly created key, as an installed SDK would;
5. reads first value and completes activation;
6. resolves the identified person's profile and reads Profile 360.

It prints one JSON document; ``test_seeded_onboarding_journey.py`` asserts it.
Selecting a plan records intent; the applied plan is set the way billing would
(one direct tenant write), and SDK keys carry the applied plan.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TENANT = "local-development"
USER = "seed-onboard-user-1"
ANONYMOUS = "seed-onboard-anon-1"
SESSION = "seed-onboard-session-1"


def _apply_flags() -> None:
    import yaml

    manifest = yaml.safe_load(
        (ROOT / "config/release/feature_flags/staging.yaml").read_text(encoding="utf-8")
    )
    for flag in manifest["runtime"]["flags"]["on"]:
        os.environ[flag] = "true"
    os.environ["AETHER_ENV"] = "local"
    os.environ.setdefault("JWT_SECRET", "seeded-journey-secret")
    sys.path.insert(0, str(ROOT / "services" / "api"))


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    import repositories.repos as repos
    from seeded_profile_journey import CONSENT_PURPOSES, _context

    steps: list[dict] = []
    out: dict = {}
    with TestClient(main.app, base_url="https://testserver") as client, \
            TestClient(main.app, base_url="https://testserver") as sdk:

        def call(target, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
            response = target.request(method, path, json=body, headers=headers or {})
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"{method} {path}", "status": response.status_code,
                    "body": response.text[:600], "steps": steps,
                }))
            return response.json() if response.content else {}

        call(client, "POST", "/v1/auth/development-session")
        out["status_before"] = call(client, "GET", "/v1/activation/status")["data"].get("state")
        call(client, "POST", "/v1/activation/select-plan", {"plan_tier": "gamma"})
        # Selecting records intent; billing applies the plan to the tenant (the
        # one write here that bypasses a route, as in the other journeys). Keys
        # created afterwards carry the applied plan.
        from repositories.repos import AdminRepository

        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        call(client, "POST", "/v1/activation/sdk-selection", {"platforms": ["web"]})
        keys = call(client, "POST", "/v1/activation/create-sdk-keys",
                    {"count": 1, "label": "seeded onboarding web"})["data"]
        raw_keys = [k.get("raw_key") or k.get("key") for k in keys.get("keys", [])]
        out["key_count"] = len([k for k in raw_keys if k])
        raw_key = raw_keys[0]
        # Exactly what the onboarding page's "Send test event" sends.
        out["test_event"] = call(client, "POST", "/v1/activation/test-event", {
            "event_type": "track",
            "properties": {"event": "onboarding_test_event", "source": "onboarding"},
        })["data"]

        # The installed SDK: no session cookie, only the newly created key.
        purposes = sorted(set(CONSENT_PURPOSES))
        auth = {"X-API-Key": raw_key}
        call(sdk, "POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": purposes, "granted": True,
            "source": "seeded_onboarding_journey", "mode": "opt_in",
            "idempotency_key": "seed-onboard-consent",
        }, headers=auth)
        events = [
            ("identify", "2026-11-23T10:00:00.000Z", {}),
            ("page", "2026-11-23T10:00:05.000Z", {"path": "/pricing", "title": "Pricing"}),
        ]
        batch = call(sdk, "POST", "/v1/batch", {
            "sentAt": "2026-11-23T10:00:06.000Z",
            "batch": [
                {"id": f"seed-onboard-evt-{index}", "type": kind, "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": properties,
                 "traits": {"plan": "trial"} if kind == "identify" else {},
                 "context": _context(index)}
                for index, (kind, at, properties) in enumerate(events)
            ],
        }, headers=auth)
        out["sdk_accepted"] = batch.get("accepted")

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            outbox = list(repos._IN_MEMORY_STORES.get("event_outbox", {}).values())
            if outbox and all(row.get("status") == "published" for row in outbox):
                break
            time.sleep(0.25)
        time.sleep(1.0)

        first_value = call(client, "GET", "/v1/activation/first-value")["data"]
        out["first_value"] = {"state": first_value.get("state"), "ready": first_value.get("ready")}
        status = call(client, "GET", "/v1/activation/status")["data"]
        out["first_sdk_event"] = bool(status.get("first_sdk_event"))
        out["completed"] = call(client, "POST", "/v1/activation/complete")["data"].get("state")
        # /v1/onboarding/* reads the operator-led implementation plan, which a
        # self-serve tenant does not have; activation status is its onboarding state.
        out["status_after"] = call(client, "GET", "/v1/activation/status")["data"].get("state")

        resolved = call(client, "POST", "/v1/profile/resolve", {"user_id": USER})["data"]
        profile_id = resolved.get("canonical_entity_id")
        out["profile_id"] = profile_id
        frame = call(client, "POST", "/v1/experience360/frames",
                     {"surfaceId": "profile360", "subject": {"kind": "entity", "id": profile_id}})
        out["profile360"] = [
            {"id": slot["id"], "state": slot["state"], "reasonCodes": slot.get("reasonCodes", [])}
            for slot in frame["slots"]
        ]
    out["steps"] = steps
    return out


if __name__ == "__main__":
    _apply_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
