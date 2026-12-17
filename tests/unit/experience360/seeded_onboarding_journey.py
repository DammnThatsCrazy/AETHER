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


def _web_context(library: str):
    def build(sequence: int, purposes: list[str]) -> dict:
        from seeded_profile_journey import _context

        context = _context(sequence)
        context["library"] = {"name": library, "version": "0.1.0-alpha.0"}
        context["consent"] = {"purposes": purposes}
        return context
    return build


def _native_context(library: str, surface: str):
    """The context the native SDK builds (Aether.swift / Aether.kt buildContext)."""
    def build(sequence: int, purposes: list[str]) -> dict:
        return {
            "library": {"name": library, "version": "0.1.0-alpha.0"},
            "schemaVersion": "1.0.0",
            "surface": surface,
            "sequence": {"event": sequence},
            "consent": {purpose: True for purpose in purposes},
            "timezone": "UTC", "utcOffsetMinutes": 0,
            "timeZoneSource": "device", "clockSource": "device",
        }
    return build


def _server_context(sequence: int, purposes: list[str]) -> dict:
    """The context the Server SDK builds (packages/sdk/server/src/index.ts)."""
    return {
        "library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"},
        "schemaVersion": "1.0.0", "surface": "server",
        "sequence": {"event": sequence}, "consent": {"purposes": purposes},
    }


# The SDK options of the onboarding page (apps/aether-web/src/pages/onboarding/
# onboarding-model.ts): browser and native SDKs register a site and use a
# site-bound publishable key; the server SDK uses a secret key.
SDK_OPTIONS = [
    {"id": "web", "key": "publishable", "site_platform": "web", "native": False,
     "binding": {"origins": ["https://shop.example.com"]},
     "context": _web_context("@olympuslabs/aether-web")},
    {"id": "react", "key": "publishable", "site_platform": "web", "native": False,
     "binding": {"origins": ["https://app.example.com"]},
     "context": _web_context("@olympuslabs/aether-react")},
    {"id": "react-native", "key": "publishable", "site_platform": "react_native", "native": True,
     "binding": {"app_ids": ["com.example.rnapp"]},
     # React Native sends through the native SDKs (bridge.ts → AetherNative).
     "context": _native_context("aether-ios", "ios")},
    {"id": "ios", "key": "publishable", "site_platform": "ios", "native": True,
     "binding": {"app_ids": ["com.example.iosapp"]},
     "context": _native_context("aether-ios", "ios")},
    {"id": "android", "key": "publishable", "site_platform": "android", "native": True,
     "binding": {"app_ids": ["com.example.androidapp"]},
     "context": _native_context("aether-android", "android")},
    {"id": "server", "key": "secret", "native": False, "context": _server_context},
]

# Same columns, new rows: the next export of the same list.
REIMPORT_CSV = (
    "email,first_name,last_name,plan\n"
    "katherine@example.com,Katherine,Johnson,pro\n"
)

IMPORT_CSV = (
    "email,first_name,last_name,plan\n"
    "ada@example.com,Ada,Lovelace,pro\n"
    "grace@example.com,Grace,Hopper,team\n"
)


_CONNECT_ACTIONS = ("create_tenant_integration", "configure_credential", "enable_connection", "first_sync")


def _walk_connect(attempt, family: str, next_action) -> dict:
    """Follow one integration's connect machine; stop where the popover stops."""
    statuses: list[int] = []
    actions: list[str] = []
    first_next_action = None
    stop = "done"
    for _ in range(6):
        if next_action not in _CONNECT_ACTIONS:
            break
        if next_action == "configure_credential":
            stop = "needs_credential"
            break
        code, body = attempt("POST", "/v1/activation/connect-action", json={"family": family, "action": next_action})
        statuses.append(code)
        actions.append(next_action)
        data = body.get("data") or {}
        if first_next_action is None:
            first_next_action = data.get("next_action")
        if code >= 300:
            stop = "http_error"
            break
        if data.get("ok") is False:
            stop = "reported_failure"
            break
        if next_action == "first_sync" or data.get("connection_state") == "connected":
            stop = "connected"
            break
        if data.get("can_act") is False:
            stop = "cannot_act"
            break
        next_action = data.get("next_action")
    return {"statuses": statuses, "actions": actions, "stop": stop, "first_next_action": first_next_action}


def _connection_options(client, steps: list[dict]) -> dict:
    """The onboarding sources step: connectors (goals → plan → connect) and file import.

    Each request is recorded; a failure is reported per option, not raised, so
    one broken option does not hide the others.
    """
    def attempt(method: str, path: str, **kwargs):
        response = client.request(method, path, **kwargs)
        steps.append({"step": f"{method} {path.split('?')[0]}", "status": response.status_code})
        body = response.json() if response.content and "json" in response.headers.get("content-type", "") else {}
        return response.status_code, body

    result: dict = {}
    # Connectors: pick every goal, read the recommended plan, and walk every
    # recommended integration through the connect machine the way the connect
    # popover does (apps/aether-web/src/pages/onboarding/connect-popover.tsx):
    # follow next_action until a step needs the visitor's credential, the
    # connection is connected, or the step reports an honest failure.
    _, intents = attempt("GET", "/v1/activation/intents")
    tokens = [i["token"] for i in (intents.get("data") or {}).get("intents", [])]
    attempt("POST", "/v1/activation/intents", json={"intents": tokens})
    _, plan = attempt("GET", "/v1/activation/plan")
    categories = (plan.get("data") or {}).get("categories", [])
    integrations = {i["family"]: i for c in categories for i in c.get("integrations", [])}
    result["plan"] = {"goals": len(tokens), "categories": len(categories), "integrations": len(integrations)}
    walks: dict[str, dict] = {}
    for family, integration in sorted(integrations.items()):
        walks[family] = {**_walk_connect(attempt, family, integration.get("next_action")),
                         "connectable": integration.get("connectable"),
                         "connect_path": integration.get("connect_path")}
    result["connect_walks"] = walks
    first = next(iter(sorted(integrations)), None)
    if first:
        result["connect"] = {"family": first, "status": walks[first]["statuses"][0] if walks[first]["statuses"] else None,
                             "next_action": walks[first]["first_next_action"]}

    # File import, as the import panel drives it.
    code, created = attempt("POST", "/v1/imports", json={})
    session = created.get("data") or created
    import_id = (session.get("import_id") or session.get("id")) if code < 300 else None
    result["import"] = {"create": code}
    if import_id:
        for label, method, path, kwargs in (
            ("upload", "POST", f"/v1/imports/{import_id}/files?filename=customers.csv",
             {"content": IMPORT_CSV.encode(), "headers": {"Content-Type": "text/csv"}}),
            ("analyze", "POST", f"/v1/imports/{import_id}/analyze", {"json": {}}),
        ):
            code, body = attempt(method, path, **kwargs)
            result["import"][label] = code
            if code >= 300:
                result["import"]["error"] = str(body)[:300]
                return result
        # The panel shows the suggested mapping and the visitor accepts it as-is.
        code, suggestion = attempt("GET", f"/v1/imports/{import_id}/mapping/suggested")
        suggestion = suggestion.get("data") or suggestion
        result["import"]["suggested"] = {
            "status": code, "source": suggestion.get("source"),
            "template": (suggestion.get("template") or {}).get("id"),
            "unmapped": suggestion.get("unmapped"),
        }
        code, accepted = attempt("POST", f"/v1/imports/{import_id}/accept", json={
            "fields": suggestion.get("fields") or [], "template_name": "Customers",
        })
        accepted = accepted.get("data") or accepted
        result["import"]["accept"] = {"status": code, "state": accepted.get("status"),
                                      "template_saved": bool(accepted.get("template_id"))}
        if code >= 300:
            result["import"]["error"] = str(accepted)[:300]
            return result
        job = accepted.get("job") or {}
        job_id = job.get("job_id") or job.get("id")
        if job_id:
            # Run the queued commit as the worker would, then read the session.
            result["import"]["committed"] = _run_commit_job(client, session.get("tenant_id"), import_id)
        _, after = attempt("GET", f"/v1/imports/{import_id}")
        result["import"]["final_status"] = ((after.get("data") or after).get("session") or {}).get("status")
        result["reimport"] = _reimport_with_saved_template(attempt, client)
    return result


def _reimport_with_saved_template(attempt, client) -> dict:
    """A second file with the same columns: the saved template is proposed and accepted as-is."""
    code, created = attempt("POST", "/v1/imports", json={})
    session = created.get("data") or created
    import_id = (session.get("import_id") or session.get("id")) if code < 300 else None
    if not import_id:
        return {"create": code}
    attempt("POST", f"/v1/imports/{import_id}/files?filename=customers-2.csv",
            content=REIMPORT_CSV.encode(), headers={"Content-Type": "text/csv"})
    attempt("POST", f"/v1/imports/{import_id}/analyze", json={})
    code, suggestion = attempt("GET", f"/v1/imports/{import_id}/mapping/suggested")
    suggestion = suggestion.get("data") or suggestion
    code, accepted = attempt("POST", f"/v1/imports/{import_id}/accept",
                             json={"fields": suggestion.get("fields") or []})
    accepted = accepted.get("data") or accepted
    committed = _run_commit_job(client, session.get("tenant_id"), import_id) if code < 300 else None
    return {"suggested_source": suggestion.get("source"), "accept_status": code,
            "state": accepted.get("status"), "committed": (committed or {}).get("status")}


def _run_commit_job(client, tenant_id: str, import_id: str) -> dict:
    """Run the queued ``import.commit`` job the way the worker does.

    The app's own job worker runs in the same lifespan and may claim the job
    first; then the import is already committed and its record is read back.
    """
    from ingestion.imports.commit import commit_import
    from shared.common.common import ConflictError

    try:
        record = client.portal.call(commit_import, tenant_id, import_id)
    except ConflictError:
        # The worker holds the job: read the session back (the GET wraps it in
        # ``session``) and wait for the worker's commit to finish.
        import time

        record = {}
        for _ in range(100):
            response = client.request("GET", f"/v1/imports/{import_id}")
            body = response.json().get("data") or response.json()
            record = body.get("session") or body
            if record.get("status") not in {"committing", "queued", "pending"}:
                break
            time.sleep(0.05)
    return {"status": record.get("status"), "error": record.get("failure_reason") or record.get("error")}


class _CookielessClient:
    """SDK requests on the shared client, without the operator's session cookie."""

    def __init__(self, client) -> None:
        self._client = client

    def request(self, method: str, path: str, **kwargs):
        saved = dict(self._client.cookies)
        self._client.cookies.clear()
        try:
            return self._client.request(method, path, **kwargs)
        finally:
            for name, value in saved.items():
                self._client.cookies.set(name, value)



def _with_forged_attestation(context: dict, sdk_id: str, index: int) -> dict:
    """The Android install's screen view carries a forged device-integrity
    token, as a tampered client would send; ingestion keeps only the server
    verdict (invalid_token), which is risk evidence on that exact event."""
    if sdk_id == "android" and index == 1:
        device = dict(context.get("device") or {})
        device["integrity"] = {"token": "forged-attestation-token"}
        context = {**context, "device": device}
    return context

def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    import repositories.repos as repos
    from seeded_profile_journey import CONSENT_PURPOSES, _context

    steps: list[dict] = []
    out: dict = {}
    # One lifespan, one event loop: a second lifespan client would start the
    # app's background workers again on another loop and share their locks.
    with TestClient(main.app, base_url="https://testserver") as client:
        sdk = _CookielessClient(client)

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
        # Every SDK option the onboarding page offers (onboarding-model.ts).
        call(client, "POST", "/v1/activation/sdk-selection",
             {"platforms": ["web", "react-native", "ios", "android", "server"]})
        keys = call(client, "POST", "/v1/activation/create-sdk-keys",
                    {"count": 1, "label": "seeded onboarding server"})["data"]
        raw_keys = [k.get("raw_key") or k.get("key") for k in keys.get("keys", [])]
        out["key_count"] = len([k for k in raw_keys if k])
        server_key = raw_keys[0]
        # Exactly what the onboarding page's "Send test event" sends.
        out["test_event"] = call(client, "POST", "/v1/activation/test-event", {
            "event_type": "track",
            "properties": {"event": "onboarding_test_event", "source": "onboarding"},
        })["data"]

        # Browser and native SDKs get a site (origins or app IDs) and a
        # site-bound publishable key; the server SDK uses the secret key above.
        purposes = sorted(set(CONSENT_PURPOSES))
        out["sdks"] = {}
        for option in SDK_OPTIONS:
            sdk_id = option["id"]
            if option["key"] == "publishable":
                site = call(client, "POST", "/v1/sdk/sites", {
                    "name": f"Seed {sdk_id}", "platform": option["site_platform"],
                    **option["binding"],
                })["data"]["site"]
                site_id = site.get("site_id") or site["id"]
                issued = call(client, "POST", f"/v1/sdk/sites/{site_id}/keys",
                              {"name": f"Seed {sdk_id} key"})["data"]
                auth = {"X-API-Key": issued["api_key"], "X-Aether-Site": site_id}
            else:
                auth = {"X-API-Key": server_key}
            user, anonymous = f"{USER}-{sdk_id}", f"{ANONYMOUS}-{sdk_id}"
            # An install key records the device's own receipt; consent naming a
            # person is recorded with the secret key (server-side).
            receipt = {"anonymous_id": anonymous, "purposes": purposes, "granted": True,
                       "source": f"seeded_onboarding_{sdk_id}", "mode": "opt_in",
                       "idempotency_key": f"seed-onboard-consent-{sdk_id}"}
            if option["key"] != "publishable":
                receipt["user_id"] = user
            call(sdk, "POST", "/v1/consent/records", receipt, headers=auth)
            view = "screen" if option["native"] else "page"
            events = [
                ("identify", "2026-11-23T10:00:00.000Z", {}),
                (view, "2026-11-23T10:00:05.000Z",
                 {"name": "Pricing"} if option["native"] else {"path": "/pricing", "title": "Pricing"}),
            ]
            if sdk_id == "web":
                # The web loader's own install heartbeat (heartbeat.ts), which
                # the install verifier reads back for the site's health.
                beat = {"siteId": site_id, "installMode": "snippet"}
                events += [("sdk_loaded", "2026-11-23T09:59:58.000Z", beat),
                           ("sdk_initialized", "2026-11-23T09:59:59.000Z", beat)]
            response = sdk.request("POST", "/v1/batch", json={
                "sentAt": "2026-11-23T10:00:06.000Z",
                "batch": [
                    {"id": f"seed-onboard-{sdk_id}-{index}", "type": kind, "timestamp": at,
                     "sessionId": f"{SESSION}-{sdk_id}", "anonymousId": anonymous, "userId": user,
                     "properties": properties,
                     "traits": {"plan": "trial"} if kind == "identify" else {},
                     "context": _with_forged_attestation(option["context"](index, purposes), sdk_id, index)}
                    for index, (kind, at, properties) in enumerate(events)
                ],
            }, headers=auth)
            steps.append({"step": f"POST /v1/batch [{sdk_id}]", "status": response.status_code})
            body = response.json() if response.content else {}
            out["sdks"][sdk_id] = {
                "status": response.status_code,
                "accepted": body.get("accepted"),
                "rejected": [e.get("reason") for e in body.get("events", []) if e.get("status") != "accepted"],
            }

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

        out["connections"] = _connection_options(client, steps)
        resolved = call(client, "POST", "/v1/profile/resolve", {"user_id": f"{USER}-web"})["data"]
        profile_id = resolved.get("canonical_entity_id")
        out["profile_id"] = profile_id
        frame = call(client, "POST", "/v1/experience360/frames",
                     {"surfaceId": "profile360", "subject": {"kind": "entity", "id": profile_id}})
        out["profile360"] = [
            {"id": slot["id"], "state": slot["state"], "reasonCodes": slot.get("reasonCodes", [])}
            for slot in frame["slots"]
        ]
        # Signals360 describes one exact SDK event: the web site's page view,
        # with its gateway validation and the site's install health.
        frame = call(client, "POST", "/v1/experience360/frames",
                     {"surfaceId": "signals360", "subject": {"kind": "event", "id": "seed-onboard-android-1"}})
        out["signals360_attested_event"] = [
            {"id": slot["id"], "state": slot["state"], "reasonCodes": slot.get("reasonCodes", [])}
            for slot in frame["slots"]
        ]
        frame = call(client, "POST", "/v1/experience360/frames",
                     {"surfaceId": "signals360", "subject": {"kind": "event", "id": "seed-onboard-web-1"}})
        out["signals360_event"] = [
            {"id": slot["id"], "state": slot["state"], "reasonCodes": slot.get("reasonCodes", [])}
            for slot in frame["slots"]
        ]
    out["steps"] = steps
    return out


if __name__ == "__main__":
    _apply_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
