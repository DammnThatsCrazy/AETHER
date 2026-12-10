"""Seeded Web SDK tenant journey, driven only through public routes.

Run as a script (``python seeded_profile_journey.py``). It boots ``main.app``
with the staging release flag set on local in-memory storage (the same setup
as ``seeded_agentic_journey.py``), then walks the core tenant data flow:

1. sign in (loopback development session);
2. record the visitor's consent receipt;
3. send identify / page / track events through the SDK intake
   (``POST /v1/batch``) with the envelope the Web SDK stamps on every event
   (``surface``, ``schemaVersion``, monotonic ``sequence``, consent, library);
4. read Profile 360 (subject ``entity`` = the profile id), Journey 360 and
   Identity 360 frames over HTTP.

It prints one JSON document with each slot's state and reason codes, the
batch result, and diagnostics. ``test_seeded_profile_journey.py`` asserts what
those frames must present.
"""

from __future__ import annotations

import json
import os
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

# WORLD_USER (world_probe.py) makes every journey act for one shared person.
USER = os.environ.get("WORLD_USER", "seed-user-1")
ANONYMOUS = "seed-anon-p1"
SESSION = "seed-session-p1"
LIBRARY = {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"}
CONSENT_PURPOSES = ["analytics", "marketing", "personalization"]
#: The visitor's public network address. A fixture geo table stands in for the
#: GeoLite2 database CI does not ship (see _install_visit_geo).
VISIT_IP = "9.9.9.9"
#: The address the later purchase arrives from: a second city, so the purchase's
#: own SDK event is that place's source observation.
PURCHASE_IP = "8.8.4.4"
PURCHASE_EVENT = "seed-web-purchase-1"
EVENTS = [
    ("identify", "2026-11-21T10:00:00.000Z",
     {"traits": {"email": "seed-user@example.com", "name": "Seed User"}}),
    ("page", "2026-11-21T10:00:05.000Z",
     {"url": "https://shop.example/", "path": "/", "title": "Home"}),
    ("track", "2026-11-21T10:01:00.000Z",
     {"event": "product_viewed", "sku": "sku-1"}),
    ("page", "2026-11-21T10:02:00.000Z",
     {"url": "https://shop.example/checkout", "path": "/checkout", "title": "Checkout"}),
    # The site reports that the person left checkout: an explicit abandonment.
    ("journey_abandoned", "2026-11-21T10:03:00.000Z",
     {"journeyName": "checkout", "step": "checkout", "reason": "left_page"}),
]


def _context(sequence: int) -> dict:
    """The envelope the Web SDK stamps on every event (packages/sdk/web)."""
    return {
        "library": LIBRARY,
        "surface": "web",
        "schemaVersion": "1.0.0",
        "sequence": {"event": sequence},
        "consent": {"purposes": CONSENT_PURPOSES},
        "locale": "en-US",
        "timezone": "UTC",
        "utcOffsetMinutes": 0,
        "timeZoneSource": "device",
        "clockSource": "device",
    }


def _install_visit_geo() -> None:
    """Coarse network-egress places for the visit and purchase addresses."""
    from ingestion.ingestion import context_enricher
    from ingestion.ingestion.geo_provider import DeterministicTestGeoProvider, GeoLookup

    geo = DeterministicTestGeoProvider({VISIT_IP: GeoLookup(
        state="ready", country_code="US", region_code="CA", city="San Francisco",
        provider="deterministic_test"), PURCHASE_IP: GeoLookup(
        state="ready", country_code="US", region_code="CA", city="Oakland",
        provider="deterministic_test")})
    context_enricher.default_geo_provider = lambda: geo


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    diagnostics: dict = {}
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
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": CONSENT_PURPOSES,
            "granted": True, "source": "seeded_profile_journey", "mode": "opt_in",
            "idempotency_key": "seed-consent-p1",
        })
        # The tenant records network-egress places and the person allows
        # location use, so the visit's coarse network place is recorded at
        # ingestion, keyed by the SDK event it arrived with (location360).
        call("PUT", "/v1/geo/policy", {"enabled_sources": ["network_egress"]})
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": ["location"],
            "granted": True, "source": "seeded_profile_journey", "mode": "opt_in",
            "idempotency_key": "seed-consent-location-p1",
        })
        _install_visit_geo()
        # The SDK batch itself arrives from the visitor's public address.
        visitor = TestClient(main.app, base_url="https://testserver",
                             client=(VISIT_IP, 50000), cookies=client.cookies)
        response = visitor.post("/v1/batch", json={
            "sentAt": "2026-11-21T10:02:30.000Z",
            "batch": [
                {"id": f"seed-web-evt-{index}", "type": kind, "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": properties, "context": _context(index)}
                for index, (kind, at, properties) in enumerate(EVENTS)
            ],
        })
        steps.append({"step": "POST /v1/batch (visitor)", "status": response.status_code})
        if response.status_code >= 300:
            raise SystemExit(json.dumps({"failed_step": "POST /v1/batch (visitor)",
                                         "body": response.text[:500], "steps": steps}))
        batch = response.json()
        # The outbox relay projects Bronze to Silver and identity asynchronously.
        from repositories.repos import _IN_MEMORY_STORES

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            outbox = _IN_MEMORY_STORES.get("event_outbox", {})
            if outbox and all(row.get("status") == "published" for row in outbox.values()):
                break
            time.sleep(0.25)
        time.sleep(3.0)
        # Later the person buys from another city: the purchase's own SDK event
        # records that place, so the canonical conversion it produced is value
        # recorded there (location360 value).
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": ["commerce"],
            "granted": True, "source": "seeded_profile_journey", "mode": "opt_in",
            "idempotency_key": "seed-consent-commerce-p1",
        })
        buyer = TestClient(main.app, base_url="https://testserver",
                           client=(PURCHASE_IP, 50000), cookies=client.cookies)
        purchase = buyer.post("/v1/batch", json={
            "sentAt": "2026-11-21T11:00:05.000Z",
            "batch": [{
                "id": PURCHASE_EVENT, "type": "order_completed",
                "timestamp": "2026-11-21T11:00:00.000Z", "sessionId": SESSION,
                "anonymousId": ANONYMOUS, "userId": USER,
                "properties": {"orderId": "seed-profile-order-1", "revenue": 30, "currency": "USD",
                               "products": [{"product_id": "sku-p1", "price": 30, "quantity": 1}]},
                "context": _context(len(EVENTS)),
            }],
        })
        steps.append({"step": "POST /v1/batch (purchase)", "status": purchase.status_code})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            outbox = _IN_MEMORY_STORES.get("event_outbox", {})
            if outbox and all(row.get("status") == "published" for row in outbox.values()):
                break
            time.sleep(0.25)
        time.sleep(1.0)
        diagnostics["stores"] = sorted(
            name for name, rows in _IN_MEMORY_STORES.items() if rows
        )
        from journeys.measurement.repositories import activity_repo, journey_repo, touchpoint_repo

        diagnostics["touchpoints"] = len(touchpoint_repo._local_store)
        diagnostics["journey_versions"] = [
            {k: v.get(k) for k in ("journey_id", "journey_version_id", "identity_type", "identity_id",
                                   "profile_id", "cluster_id", "anonymous_id", "journey_type", "is_current", "step_count")}
            for v in journey_repo._local_store.values()
        ]
        diagnostics["activity_identity"] = [
            {k: v.get(k) for k in ("profile_id", "canonical_entity_id", "anonymous_id", "user_id", "cluster_id", "identity_type")}
            for v in list(activity_repo._local_store.values())[:2]
        ]
        diagnostics["activity_attrs"] = [n for n in dir(activity_repo) if n.startswith("_local")]
        diagnostics["activities"] = sum(
            len(v) if isinstance(v, (dict, list)) else 0
            for n in diagnostics["activity_attrs"] for v in [getattr(activity_repo, n)]
        )
        profile_id = _resolve_profile_id(client, diagnostics)
        # Journeys are compiled per activity profile id, which canonical activity
        # carries as the SDK user id (not the canonical entity id); read the
        # compiled journey under that id, as the Journey page does.
        journey_id = _compiled_journey_id(client, USER, diagnostics)

        stored = next(
            (row.get("canonical_entity_id")
             for row in _IN_MEMORY_STORES.get("source_identities", {}).values()
             if row.get("user_id") == USER),
            None,
        )
        diagnostics["resolution_matches_store"] = bool(profile_id) and profile_id == stored
        reads = [
            ("profile360", "entity", profile_id), ("identity360", "entity", profile_id),
            ("location360", "entity", profile_id),
        ] if profile_id else []
        journey_steps: list[dict] = []
        stage_definition: dict = {}
        if journey_id:
            # The tenant declares its journey stages; Journey360 maps this
            # journey's exact steps onto them. Retention is never reached.
            stage_definition = call("PUT", "/v1/journeys/stage-definitions", {"stages": [
                {"stage_id": "browse", "name": "Browse", "activity_types": ["page_view"]},
                {"stage_id": "purchase", "name": "Purchase",
                 "activity_types": ["conversion_purchase", "order_completed"]},
                {"stage_id": "retention", "name": "Retention",
                 "activity_types": ["subscription_renewed", "repeat_purchase"]},
            ]}).get("data") or {}
            reads.append(("journey360", "journey", journey_id))
            listed = call("GET", f"/v1/journeys/{journey_id}/steps?limit=200")
            journey_steps = [
                {k: row.get(k) for k in ("step_position", "activity_type", "activity_family", "journey_role")}
                for row in (listed.get("data") or [])
            ]
        if profile_id:
            # The tenant's behavioral scan derives signal observations for the
            # profile from its own events; Signals360 then reads them.
            scan = call("POST", f"/v1/behavioral/scan/{profile_id}")
            diagnostics["behavioral_signals_computed"] = (scan.get("data") or {}).get("signals_computed")
            # The tenant opts a cohort into Syndicates and adds the person
            # through the governed membership path: a consent-checked
            # MEMBER_OF edge through the mutation gateway, then the row.
            group = call("POST", "/v1/population/groups", {
                "name": "Seeded early adopters", "population_type": "cohort",
                "source_tag": "seeded_profile_journey", "consent_purpose": "analytics",
                "metadata": {"syndicates_group": True,
                             "syndicates_identity_merge_policy": "union"},
            })
            population_id = (group.get("data") or {}).get("id")
            diagnostics["syndicate_population_created"] = bool(population_id)
            if population_id:
                # Membership is processed under the cohort's analytics purpose,
                # granted by the canonical person.
                call("POST", "/v1/consent/records", {
                    "user_id": profile_id, "purposes": ["analytics"], "granted": True,
                    "source": "seeded_profile_journey", "mode": "opt_in",
                    "idempotency_key": "seed-syndicate-consent"})
                call("POST", f"/v1/population/groups/{population_id}/members",
                     {"entity_ids": [profile_id]})
                # Social360 reads the same verified membership.
                reads.append(("social360", "entity", profile_id))
            reads.append(("signals360", "entity", profile_id))
            # The scan's derived signals feed the person's Risk360 assessment.
            reads.append(("risk360", "entity", profile_id))
            # An analyst reviews the person's risk read, selects one signal
            # with a single source event as an anomaly alert (Gold
            # materialization verifies the signal/event binding), and proposes
            # a human review grounded on the persisted assessment.
            risk = call("POST", "/v1/experience360/frames",
                        {"surfaceId": "risk360", "subject": {"kind": "entity", "id": profile_id}})
            signal_context = list({
                item["signalId"]: item
                for slot in risk.get("slots") or []
                for section in (slot.get("content") or {}).get("sections") or []
                for item in (section.get("content") or {}).get("signalContext") or []
                if item.get("signalId")
            }.values())
            alertable = sorted(
                item["signalId"] for item in signal_context
                if sum(1 for ref in item.get("evidenceRefs") or [] if ref.get("type") == "event") == 1
            )
            diagnostics["risk_signals"] = len(signal_context)
            if alertable:
                call("POST", "/v1/lake/materialize", {
                    "domain": "identity", "metric_name": "anomaly_alert",
                    "entity_id": profile_id, "entity_type": "entity", "value": 1,
                    "dimensions": {"risk_signal_id": alertable[0]},
                    "source_tag": "seeded_profile_journey",
                })
                diagnostics["anomaly_alert_signal"] = alertable[0]
            decision = call("POST", "/v1/intelligence/risk-interventions", {
                "subject_kind": "entity", "subject_id": profile_id,
                "intervention_type": "require_human_review", "decision_state": "proposed",
                "label": "Review this person's derived behavioral risk",
                "idempotency_key": "seeded-profile-review-1",
            })
            diagnostics["intervention_decision"] = ((decision.get("data") or {}).get("record") or {}).get(
                "decision_state")
        if profile_id:
            # The tenant reports the person's X follows from its own systems:
            # person -> friend -> friend-of-friend is a bounded observed path
            # Risk360 reads beside the person's persisted assessment.
            diagnostics["social_ingest"] = _seed_follow_path(call, profile_id)
            diagnostics["person_vertex"] = client.portal.call(_vertex_markers, profile_id)
            diagnostics["friend_vertex"] = client.portal.call(_vertex_markers, FRIEND)
        # Signals360 is built around one exact SDK event: read it for the
        # tenant's own tracked product view as well as for the person.
        reads.append(("signals360", "event", "seed-web-evt-2"))
        if journey_id and __import__("os").environ.get("SEEDED_DIAG_SECTION_REFS"):
            diagnostics["section_ref_mismatches"] = client.portal.call(
                _section_ref_mismatches, journey_id)
        episode_ids: list[str] = []
        declared_stages: list[dict] = []
        for surface, kind, subject_id in reads:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject_id}})
            if surface == "journey360":
                # The person's session episode, as the Journey page lists it.
                episode_ids = sorted({
                    episode.get("episodeId")
                    for slot in frame["slots"] if slot["id"] == "episodes"
                    for section in ((slot.get("content") or {}).get("sections") or [])
                    for episode in ((section.get("content") or {}).get("episodes") or [])
                    if episode.get("episodeId")
                })
                reads.extend(("episode360", "episode", episode_id) for episode_id in episode_ids[:1])
            if surface == "journey360":
                stage_slot = next((slot for slot in frame["slots"] if slot["id"] == "stages"), {})
                declared_stages = [
                    {k: stage.get(k) for k in ("stageId", "status", "boundaryStepId", "matchedBy")}
                    for section in ((stage_slot.get("content") or {}).get("sections") or [])
                    for stage in ((section.get("content") or {}).get("declaredStages") or [])
                ]
            frames[surface if kind != "event" else f"{surface}:event"] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", [])}
                for slot in frame["slots"]
            ]
    return {
        "steps": steps,
        "section_ref_mismatches": diagnostics.pop("section_ref_mismatches", None),
        "batch_accepted": batch.get("accepted"),
        "batch_events": batch.get("events"),
        "profile_id": profile_id,
        "journey_id": journey_id,
        "journey_steps": journey_steps,
        "stage_definition_version": stage_definition.get("version"),
        "declared_stages": declared_stages,
        "frames": frames,
        "diagnostics": diagnostics,
    }


FRIEND, FRIEND_OF_FRIEND = "seed-friend-1", "seed-friend-2"
SOCIAL_AT = "2026-11-21T10:05:00Z"


def _seed_follow_path(call, profile_id: str) -> dict:
    """Bind the person and two friends to X identities and report follows."""
    for person, name in ((profile_id, None), (FRIEND, "Friend"), (FRIEND_OF_FRIEND, "Friend of friend")):
        if name:
            # The friends are tenant-registered; the person is not: identity
            # resolution already made them a graph vertex.
            call("POST", "/v1/entities", {"entity_id": person, "entity_type": "human", "display_name": name})
        call("POST", "/v1/consent/records", {
            "user_id": person, "purposes": ["analytics"], "granted": True,
            "source": "seeded_profile_journey", "mode": "opt_in",
            "idempotency_key": f"seed-social-consent-{person}"})
    people = ((profile_id, "x:seed-person"), (FRIEND, "x:seed-friend"),
              (FRIEND_OF_FRIEND, "x:seed-friend-of-friend"))
    records = [
        {"kind": "identity", "provider_record_id": f"acct-{handle}", "occurred_at": SOCIAL_AT,
         "fields": {"social_identity_id": handle, "provider_account_id": f"acct-{handle}",
                    "handle": handle.split(":", 1)[1], "account_type": "person",
                    "verification_state": "self_asserted", "canonical_entity_ref": person}}
        for person, handle in people
    ] + [
        {"kind": "connection", "provider_record_id": f"follow-{index}", "occurred_at": SOCIAL_AT,
         "fields": {"source_social_identity_ref": source, "target_social_identity_ref": target,
                    "connection_type": "follow", "observed_at": SOCIAL_AT}}
        for index, (source, target) in enumerate((
            ("x:seed-person", "x:seed-friend"), ("x:seed-friend", "x:seed-friend-of-friend")))
    ]
    ingest = call("POST", "/v1/social360/records", {"platform": "x", "records": records})
    from repositories.repos import _IN_MEMORY_STORES

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        outbox = _IN_MEMORY_STORES.get("event_outbox", {})
        if all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
            break
        time.sleep(0.25)
    time.sleep(2.0)
    return ingest


async def _vertex_markers(entity_id: str) -> dict | None:
    """Diagnostic: how the person's graph vertex came to exist."""
    from dependencies.providers import get_graph

    vertex = await get_graph().get_vertex_for_tenant(TENANT, entity_id)
    if vertex is None:
        return None
    return {key: vertex.properties.get(key)
            for key in ("identity_resolved", "tenant_registered", "registration_source")}


async def _section_ref_mismatches(journey_id: str) -> list[dict]:
    """Diagnostic: section refs a bound section cites outside the catalog."""
    from shared.intelligence_projections.contracts import ProjectionRequest, ProjectionSubject
    from shared.intelligence_projections.generated_registry import (
        INTELLIGENCE_PROJECTION_DEFINITIONS, PRODUCT_360_SURFACE_DEFINITIONS,
    )
    from shared.intelligence_projections.registry import projection_registry

    results = {}
    out = []
    for slot in PRODUCT_360_SURFACE_DEFINITIONS["journey360"]["domainSlots"]:
        slot_refs = set(slot.get("canonicalAuthorityRefs") or ())
        for binding in slot["projectionBindings"]:
            pid = binding["projectionId"]
            if "journey" not in (binding.get("subjectKinds") or ()):
                continue
            if pid not in results:
                request = ProjectionRequest(projectionId=pid, tenantId=TENANT,
                                            subject=ProjectionSubject(kind="journey", id=journey_id))
                context = await projection_registry.build_context(pid, request)
                results[pid] = await projection_registry.require(pid).project(request, context)
            projection_refs = set(INTELLIGENCE_PROJECTION_DEFINITIONS[pid].get("canonicalAuthorities") or ())
            for section in results[pid].sections:
                if section.id in binding["sectionIds"] and section.canonicalAuthorityRefs is not None:
                    refs = set(section.canonicalAuthorityRefs)
                    if not refs <= slot_refs or not refs <= projection_refs:
                        out.append({"slot": slot["id"], "projection": pid, "section": section.id,
                                    "missing_from_slot": sorted(refs - slot_refs),
                                    "missing_from_projection": sorted(refs - projection_refs)})
    return out


def _resolve_profile_id(client, diagnostics: dict) -> str | None:
    """Find the canonical entity the ingestion worker resolved for the SDK user.

    Nothing calls ``POST /v1/identity/resolve``: the identify event sent through
    ``/v1/batch`` is resolved by the identity ingestion worker. The profile
    resolve route must answer that canonical id, and it must be the entity the
    worker owns the user id alias with (no second person minted elsewhere).
    """
    from repositories.repos import _IN_MEMORY_STORES

    profile_resolve = client.post("/v1/profile/resolve", json={"user_id": USER})
    diagnostics["profile_resolve_status"] = profile_resolve.status_code
    if profile_resolve.status_code != 200:
        diagnostics["profile_resolve_body"] = profile_resolve.text[:300]
        return None
    resolved = profile_resolve.json().get("data") or {}
    canonical = resolved.get("canonical_entity_id")
    alias_owners = {
        row.get("canonical_entity_id")
        for row in _IN_MEMORY_STORES.get("identity_aliases", {}).values()
        if row.get("alias_type") == "user_id"
    }
    diagnostics["profile_resolve_matches_canonical"] = bool(canonical) and alias_owners == {canonical}
    diagnostics["human_entities"] = sum(
        1 for row in _IN_MEMORY_STORES.get("entities", {}).values()
        if row.get("entity_type") == "human"
    )
    return canonical if isinstance(canonical, str) and canonical else None


def _compiled_journey_id(client, profile_id: str, diagnostics: dict) -> str | None:
    """The profile's compiled journey id, read the way the Journey page reads it."""
    response = client.get(f"/v1/profile/{profile_id}/unified-journey")
    diagnostics["unified_journey_status"] = response.status_code
    if response.status_code != 200:
        diagnostics["unified_journey_body"] = response.text[:300]
        return None
    body = response.json()
    data = body.get("data", body) if isinstance(body, dict) else {}
    summary = data.get("summary") or {}
    meta = data.get("meta") or {}
    journey_id = summary.get("journey_id") or meta.get("journey_id")
    diagnostics["unified_journey_steps"] = len(data.get("steps") or [])
    return journey_id if isinstance(journey_id, str) and journey_id else None


if __name__ == "__main__":
    _apply_staging_flags()
    # Journey rebuilds are debounced per identity (30 s by default); a short
    # window lets the fixture observe the compiled journey without waiting.
    import os

    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")
    os.environ.setdefault("AETHER_CONTEXT_ENRICHMENT_ENABLED", "true")
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))

