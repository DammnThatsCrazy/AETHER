"""Seeded release scenarios (v4 acceptance scenario 3, WO-12), through public routes.

Run as a script. It boots ``main.app`` with the staging release flags on local
in-memory storage, with rights enforcement on for governed reads
(``RIGHTS_PROJECTION_READ_ROLLOUT=enforce``), and walks the release cases on one
tenant:

* **success**: a consented person identifies and acts; Profile 360 is served;
* **missing evidence**: a subject Aether never observed gets a frame that says
  so slot by slot and fabricates nothing;
* **ambiguous identity**: one browser identifies as two different people; they
  stay two people (no unsafe merge);
* **cross-tenant isolation**: a second tenant's key cannot resolve or read the
  first tenant's person;
* **denied rights / source revocation**: with an active grant the read is
  allowed; once the source's grant is revoked the same read answers 403
  ``rights_restricted`` naming the source;
* **erasure**: a DSR erasure for the person is accepted and the person can no
  longer be resolved.

It prints one JSON document; ``test_seeded_release_scenarios.py`` asserts it.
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

PERSON, ANON = "rs-person-1", "rs-anon-1"
AMBIGUOUS_ANON, AMBIGUOUS_A, AMBIGUOUS_B = "rs-anon-shared", "rs-person-a", "rs-person-b"
OTHER_TENANT = "rs-tenant-b"
SOURCE = "rs-source-crm"
PURPOSES = ["analytics", "agent", "personalization"]


def _context(sequence: int) -> dict:
    return {
        "library": {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"},
        "surface": "web", "schemaVersion": "1.0.0", "sequence": {"event": sequence},
        "consent": {"purposes": PURPOSES}, "locale": "en-US", "timezone": "UTC",
        "utcOffsetMinutes": 0, "timeZoneSource": "device", "clockSource": "device",
    }


def _wait_for_outbox(seconds: float = 20.0) -> None:
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") == "published" for row in outbox.values()):
            return
        time.sleep(0.25)


def _slots(frame: dict) -> list[dict]:
    return [{"id": s["id"], "state": s["state"], "has_content": s.get("content") not in (None, {}, []),
             "reasonCodes": s.get("reasonCodes") or [], "limitations": s.get("limitations") or []}
            for s in frame.get("slots") or []]


def _run() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    out: dict = {"steps": []}
    with TestClient(main.app, base_url="https://testserver") as client:

        def raw(method: str, path: str, body: dict | None = None, headers: dict | None = None):
            response = client.request(method, path, json=body, headers=headers)
            out["steps"].append({"step": f"{method} {path}", "status": response.status_code})
            return response

        def call(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
            response = raw(method, path, body, headers)
            if response.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": f"{method} {path}",
                                             "status": response.status_code,
                                             "body": response.text[:600], "steps": out["steps"]}))
            return response.json() if response.content else {}

        def resolve(user_id: str, headers: dict | None = None) -> dict:
            response = raw("POST", "/v1/profile/resolve", {"user_id": user_id}, headers)
            body = response.json() if response.content else {}
            return {"status": response.status_code,
                    "canonical_entity_id": (body.get("data") or {}).get("canonical_entity_id")}

        def frame(surface: str, kind: str, subject: str, headers: dict | None = None) -> dict:
            response = raw("POST", "/v1/experience360/frames",
                           {"surfaceId": surface, "subject": {"kind": kind, "id": subject}}, headers)
            body = response.json() if response.content else {}
            return {"status": response.status_code,
                    "slots": _slots(body) if response.status_code == 200 else [],
                    "detail": body.get("detail") if response.status_code != 200 else None}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))

        # ── success ────────────────────────────────────────────────────────
        for anon, user in ((ANON, PERSON), (AMBIGUOUS_ANON, AMBIGUOUS_A), (AMBIGUOUS_ANON, AMBIGUOUS_B)):
            call("POST", "/v1/consent/records", {
                "anonymous_id": anon, "user_id": user, "purposes": PURPOSES, "granted": True,
                "source": "seeded_release", "mode": "opt_in", "idempotency_key": f"rs-consent-{anon}-{user}",
            })
        call("POST", "/v1/batch", {"sentAt": "2026-11-26T09:00:05.000Z", "batch": [
            {"id": "rs-1", "type": "identify", "timestamp": "2026-11-26T09:00:00.000Z", "sessionId": "rs-s1",
             "anonymousId": ANON, "userId": PERSON, "traits": {"plan": "pro"}, "context": _context(1)},
            {"id": "rs-2", "type": "track", "event": "Checkout Started", "timestamp": "2026-11-26T09:00:02.000Z",
             "sessionId": "rs-s1", "anonymousId": ANON, "userId": PERSON, "properties": {"value": 42},
             "context": _context(2)},
            # ── ambiguous identity: one browser, two people ──
            {"id": "rs-3", "type": "identify", "timestamp": "2026-11-26T09:01:00.000Z", "sessionId": "rs-s2",
             "anonymousId": AMBIGUOUS_ANON, "userId": AMBIGUOUS_A, "context": _context(3)},
            {"id": "rs-4", "type": "identify", "timestamp": "2026-11-26T09:02:00.000Z", "sessionId": "rs-s3",
             "anonymousId": AMBIGUOUS_ANON, "userId": AMBIGUOUS_B, "context": _context(4)},
        ]})
        _wait_for_outbox()
        time.sleep(2.0)
        person = resolve(PERSON)
        out["success"] = {"resolve": person,
                          "profile_frame": frame("profile360", "entity", person["canonical_entity_id"] or PERSON)}

        # ── missing evidence ───────────────────────────────────────────────
        out["missing_evidence"] = frame("profile360", "entity", "rs-never-observed")

        # ── ambiguous identity ─────────────────────────────────────────────
        out["ambiguous_identity"] = {"a": resolve(AMBIGUOUS_A), "b": resolve(AMBIGUOUS_B)}

        # ── cross-tenant isolation ─────────────────────────────────────────
        from dependencies.providers import get_registry

        other_key = "ak_rs_other_tenant_key_0001"
        client.portal.call(lambda: get_registry().api_key_validator.register_api_key(
            api_key=other_key, tenant_id=OTHER_TENANT, role="editor", tier="gamma",
            permissions=["read", "write"]))
        other = {"X-API-Key": other_key}
        target = person["canonical_entity_id"] or PERSON
        record = raw("GET", f"/v1/profile/{target}/record", headers=other)
        record_body = record.json() if record.content else {}
        out["cross_tenant"] = {
            "resolve": resolve(PERSON, other),
            "profile_frame": frame("profile360", "entity", target, other),
            "record_status": record.status_code,
            "record_ready_sections": [s["section"] for s in (record_body.get("data") or {}).get("sections") or []
                                      if s.get("state") == "ready"],
        }

        # ── denied rights / source revocation ──────────────────────────────
        from connectors.integrations.data_rights.models import DataRightsGrantCreate, DataRightsGrantRevoke
        from connectors.integrations.data_rights.service import data_rights_service

        grant = client.portal.call(lambda: data_rights_service.create_grant(DataRightsGrantCreate(
            tenant_id=TENANT, source_id=SOURCE, connector_id="csv_import", connector_class="tenant_import",
            data_category="customer", data_sensitivity="sensitive_pii", raw_data_owner="tenant",
            source_relationship="organization_system", tenant_lake_allowed=True, tenant_graph_allowed=True,
            tenant_insights_allowed=True, legal_basis="contract",
        ), granted_by_user_id="rs-admin"))
        allowed = frame("profile360", "entity", target)
        client.portal.call(lambda: data_rights_service.revoke_grant(
            grant.data_rights_grant_id,
            DataRightsGrantRevoke(revocation_reason="customer withdrew the source", revoked_by_user_id="rs-admin"),
            tenant_id=TENANT))
        from tenancy.rights_authority.projection_shadow import reset_cache

        reset_cache()
        denied = frame("profile360", "entity", target)
        denied_record = raw("GET", f"/v1/profile/{target}/record")
        out["rights"] = {"with_grant": {"status": allowed["status"]}, "after_revocation": denied,
                         "record_after_revocation": {"status": denied_record.status_code,
                                                     "detail": (denied_record.json() or {}).get("detail")
                                                     if denied_record.content else None}}

        # ── erasure ────────────────────────────────────────────────────────
        dsr = call("POST", "/v1/consent/dsr", {"request_type": "erasure", "user_id": PERSON})
        # The jobs worker is its own process in a deployment; run the erasure
        # job here the way it would.
        from workers.jobs.service import get_jobs_service
        from workers.jobs.worker import JobWorker

        worker = JobWorker(job_types=["consent.erasure"])
        for _ in range(10):
            if not client.portal.call(worker.run_once):
                break
        job_id = (dsr.get("data") or {}).get("erasure_job_id")
        job = client.portal.call(lambda: get_jobs_service().get_job(TENANT, job_id)) if job_id else None
        from repositories.repos import _IN_MEMORY_STORES

        aliases_left = [r for r in _IN_MEMORY_STORES.get("identity_aliases", {}).values()
                        if r.get("canonical_entity_id") == person["canonical_entity_id"]]
        out["erasure"] = {"dsr": dsr.get("data"), "resolve_after": resolve(PERSON),
                          "aliases_remaining": len(aliases_left),
                          "job_status": (job or {}).get("status") if isinstance(job, dict) else
                          getattr(job, "status", None)}
    return out


if __name__ == "__main__":
    _apply_staging_flags()
    os.environ["RIGHTS_PROJECTION_READ_ROLLOUT"] = "enforce"
    logging.disable(logging.WARNING)
    print("SEEDED_RELEASE_RESULT " + json.dumps(_run(), default=str))
