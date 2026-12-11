"""Seeded Social360 journey (WO-08), through public routes only.

Run as a script. A tenant registers three people, then reports their social
records from its own systems through ``POST /v1/social360/records``: each
person's X identity (bound to the canonical person by the tenant's server
credential), mutual follows, a reply and a like, a post, membership of one
community, and a follower-count metric. Social360 is then read for the first
person.

Prints one JSON document; ``test_seeded_social_journey.py`` asserts it.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

ALICE, BOB, CAROL = "soc-person-1", "soc-person-2", "soc-person-3"
ALICE_X, BOB_X, CAROL_X = "x:alice", "x:bob", "x:carol"
FLOWS_TRANSFERS = "/v1/flows/transfers"
COMMUNITY = "x:community:builders"
AT = "2026-11-26T09:00:00Z"
# Two app users sign in on one shared device: one from the web app, one from
# the iOS app. Independent surfaces put two people on one device.
SHARED_DEVICE = "soc-shared-device-1"
DEVICE_USERS = (("soc-device-user-1", "web", "@olympuslabs/aether-web"),
                ("soc-device-user-2", "ios", "AetherSDK-iOS"))


def _records() -> list[dict]:
    return [
        {"kind": "identity", "provider_record_id": "acct-alice", "occurred_at": AT,
         "fields": {"social_identity_id": ALICE_X, "provider_account_id": "acct-alice", "handle": "alice",
                    "account_type": "person", "verification_state": "self_asserted",
                    "canonical_entity_ref": ALICE}},
        {"kind": "identity", "provider_record_id": "acct-bob", "occurred_at": AT,
         "fields": {"social_identity_id": BOB_X, "provider_account_id": "acct-bob", "handle": "bob",
                    "account_type": "person", "verification_state": "self_asserted",
                    "canonical_entity_ref": BOB}},
        {"kind": "identity", "provider_record_id": "acct-carol", "occurred_at": AT,
         "fields": {"social_identity_id": CAROL_X, "provider_account_id": "acct-carol", "handle": "carol",
                    "account_type": "person", "verification_state": "self_asserted",
                    "canonical_entity_ref": CAROL}},
        {"kind": "connection", "provider_record_id": "follow-bob-carol", "occurred_at": AT,
         "fields": {"source_social_identity_ref": BOB_X, "target_social_identity_ref": CAROL_X,
                    "connection_type": "follow", "observed_at": AT}},
        {"kind": "connection", "provider_record_id": "follow-alice-bob", "occurred_at": AT,
         "fields": {"source_social_identity_ref": ALICE_X, "target_social_identity_ref": BOB_X,
                    "connection_type": "follow", "observed_at": AT}},
        {"kind": "connection", "provider_record_id": "follow-bob-alice", "occurred_at": AT,
         "fields": {"source_social_identity_ref": BOB_X, "target_social_identity_ref": ALICE_X,
                    "connection_type": "follow", "observed_at": AT}},
        {"kind": "content", "provider_record_id": "post-1", "occurred_at": AT,
         "fields": {"author_social_identity_ref": ALICE_X, "provider_content_id": "post-1",
                    "content_type": "post", "published_at": AT}},
        {"kind": "interaction", "provider_record_id": "reply-1", "occurred_at": "2026-11-26T09:05:00Z",
         "fields": {"actor_social_identity_ref": BOB_X, "interaction_type": "reply",
                    "target_social_identity_ref": ALICE_X, "content_ref": "post-1",
                    "occurred_at": "2026-11-26T09:05:00Z"}},
        {"kind": "interaction", "provider_record_id": "like-1", "occurred_at": "2026-11-26T09:06:00Z",
         "fields": {"actor_social_identity_ref": BOB_X, "interaction_type": "like",
                    "target_social_identity_ref": ALICE_X, "content_ref": "post-1",
                    "occurred_at": "2026-11-26T09:06:00Z"}},
        {"kind": "community_membership", "provider_record_id": "member-alice", "occurred_at": AT,
         "fields": {"social_identity_ref": ALICE_X, "community_ref": COMMUNITY,
                    "membership_role": "member", "observed_at": AT}},
        {"kind": "community_membership", "provider_record_id": "member-bob", "occurred_at": AT,
         "fields": {"social_identity_ref": BOB_X, "community_ref": COMMUNITY,
                    "membership_role": "member", "observed_at": AT}},
        {"kind": "metric", "provider_record_id": "followers-alice", "occurred_at": AT,
         "fields": {"metric_name": "follower_count", "value": 1, "unit": "count",
                    "social_identity_ref": ALICE_X, "observed_at": AT}},
    ]


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if not outbox or all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
            return
        time.sleep(0.25)


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                             "body": response.text[:600], "steps": steps}))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        for person, name in ((ALICE, "Alice"), (BOB, "Bob"), (CAROL, "Carol")):
            call("POST", "/v1/entities", {"entity_id": person, "entity_type": "human", "display_name": name})
            call("POST", "/v1/consent/records", {
                "user_id": person, "purposes": ["analytics", "marketing", "personalization"],
                "granted": True, "source": "seeded_social_journey", "mode": "opt_in",
                "idempotency_key": f"social-consent-{person}"})
        ingest = call("POST", "/v1/social360/records", {"platform": "x", "records": _records()})
        _wait_for_outbox()
        time.sleep(2.0)
        # The tenant operator asserts that Bob trusts Alice (an explicit,
        # authenticated operator assertion on the exact entity pair).
        call("POST", "/v1/social360/evidence/trust-edges", {
            "source_observation_id": "trust-obs-1", "source_revision_id": "trust-rev-1",
            "source_event_id": "trust-evt-1", "source_entity_id": BOB, "target_entity_id": ALICE,
            "observed_at": AT, "effective_at": AT,
            "assertion_note": "Bob vouched for Alice during community onboarding"})
        # Money goes round: Alice pays Bob, Bob pays Carol, Carol pays Alice
        # back. The tenant traces Alice's outflows; the closed cycle is
        # transaction risk on each of the three, citing the three transfers,
        # and Risk360 reads the cycle as a financial contagion path.
        for transfer_id, src, dst, amount in (("rt-1", ALICE, BOB, "100.00"),
                                              ("rt-2", BOB, CAROL, "95.00"),
                                              ("rt-3", CAROL, ALICE, "90.00")):
            call("POST", FLOWS_TRANSFERS, {"transfer_id": transfer_id, "from_entity_id": src,
                                           "to_entity_id": dst, "asset_id": "USD", "amount": amount})
            time.sleep(0.01)
        trace = call("POST", "/v1/flow-trace/trace", {"tenant_id": TENANT, "anchor_entity_id": ALICE,
                                                      "direction": "downstream", "max_hops": 4,
                                                      "label": "seeded round trip"})
        trace_id = trace.get("id") or trace.get("trace_id")
        paths = call("GET", f"/v1/flow-trace/{trace_id}/paths?tenant_id={TENANT}")
        path_rows = paths.get("paths") or paths.get("data") or paths.get("items") or []
        cycle_path = next((p.get("id") for p in path_rows if p.get("contains_cycle")), None)
        frames: dict[str, list[dict]] = {}
        if cycle_path:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": "risk360", "subject": {"kind": "contagion_path", "id": cycle_path}})
            frames["risk360:contagion_path"] = [
                {"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", []),
                 "evidenceCount": len(s.get("evidenceRefs") or [])} for s in frame["slots"]]
        for surface in ("social360", "risk360"):
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": "entity", "id": ALICE}})
            frames[surface] = [{"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", []),
                                "evidenceCount": len(s.get("evidenceRefs") or [])} for s in frame["slots"]]
        device_people = []
        for index, (user, surface, library) in enumerate(DEVICE_USERS):
            call("POST", "/v1/consent/records", {
                "anonymous_id": f"soc-device-anon-{index}", "user_id": user,
                "purposes": ["analytics", "marketing", "personalization"],
                "granted": True, "source": "seeded_social_journey", "mode": "opt_in",
                "idempotency_key": f"social-device-consent-{user}"})
            call("POST", "/v1/batch", {"sentAt": f"2026-11-26T10:0{index}:05.000Z", "batch": [
                {"id": f"soc-device-{kind}-{index}", "type": kind,
                 "timestamp": f"2026-11-26T10:0{index}:0{offset}.000Z",
                 "sessionId": f"soc-device-session-{index}", "anonymousId": f"soc-device-anon-{index}",
                 "userId": user, "properties": props,
                 "context": {"library": {"name": library, "version": "0.1.0-alpha.0"},
                             "surface": surface, "schemaVersion": "1.0.0",
                             "consent": {"purposes": ["analytics", "marketing", "personalization"]},
                             "sequence": {"event": offset + 1}}}
                for offset, (kind, props) in enumerate((
                    ("identify", {"traits": {"name": f"Device user {index + 1}",
                                            "email": f"device-user-{index + 1}@example.com"}}),
                    ("login_succeeded", {"method": "password", "deviceId": SHARED_DEVICE}),
                ))]})
            deadline = time.monotonic() + 20
            person = None
            while time.monotonic() < deadline and person is None:
                resolved = client.post("/v1/profile/resolve", json={"user_id": user})
                if resolved.status_code == 200:
                    person = (resolved.json().get("data") or {}).get("canonical_entity_id")
                if person is None:
                    time.sleep(0.25)
            device_people.append(person)
            if person:
                call("POST", "/v1/consent/records", {
                    "user_id": person, "purposes": ["analytics", "marketing", "personalization"],
                    "granted": True, "source": "seeded_social_journey", "mode": "opt_in",
                    "idempotency_key": f"social-device-consent-{person}"})
        # The second sign-in lands after both people resolve; re-send it so the
        # device's sightings are inferred with both owners known.
        call("POST", "/v1/batch", {"sentAt": "2026-11-26T10:05:05.000Z", "batch": [
            {"id": "soc-device-login-again", "type": "login_succeeded",
             "timestamp": "2026-11-26T10:05:00.000Z", "sessionId": "soc-device-session-1",
             "anonymousId": "soc-device-anon-1", "userId": DEVICE_USERS[1][0],
             "properties": {"method": "password", "deviceId": SHARED_DEVICE},
             "context": {"library": {"name": DEVICE_USERS[1][2], "version": "0.1.0-alpha.0"},
                         "surface": "ios", "schemaVersion": "1.0.0",
                         "consent": {"purposes": ["analytics", "marketing", "personalization"]},
                         "sequence": {"event": 3}}}]})
        _wait_for_outbox()
        time.sleep(1.0)
        if device_people[0]:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": "social360", "subject": {"kind": "entity", "id": device_people[0]}})
            frames["social360:shared_device"] = [
                {"id": s["id"], "state": s["state"], "reasonCodes": s.get("reasonCodes", []),
                 "evidenceCount": len(s.get("evidenceRefs") or [])} for s in frame["slots"]]
    return {"steps": steps, "ingest": ingest, "frames": frames, "cycle_path": cycle_path,
            "device_people": device_people}


if __name__ == "__main__":
    _apply_staging_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_SOCIAL_RESULT " + json.dumps(_journey(), default=str))
