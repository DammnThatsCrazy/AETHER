"""Seeded campaign journey, driven only through public routes.

Run as a script. Boots ``main.app`` with the staging release flag set on local
in-memory storage (same pattern as ``seeded_agentic_journey.py``), then walks
what a tenant running a campaign does:

1. sign in (loopback development session) on a plan that includes campaigns;
2. create a campaign (``POST /v1/campaigns``) with its UTM parameters;
3. record the visitor's consent;
4. send the visitor's web session through the SDK intake (``POST /v1/batch``)
   with the full canonical envelope a real Web SDK sends (surface, sequence,
   schemaVersion) and the campaign attribution context (UTMs, click id,
   canonical campaign id), ending in a conversion;
5. read Campaign 360 and Value 360 frames for the campaign over HTTP.

It prints one JSON document with each slot's state and reason codes.
``test_seeded_campaign_journey.py`` asserts what those frames must present.
The plan assignment is the only write that bypasses a route: plan tiers are
set by billing or an operator, not by the tenant.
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

from seeded_agentic_journey import _apply_staging_flags  # noqa: E402
from seeded_profile_journey import VISIT_IP  # noqa: E402

TENANT = "local-development"
ANONYMOUS = "seed-campaign-anon-1"
# WORLD_USER (world_probe.py) makes every journey act for one shared person.
USER = os.environ.get("WORLD_USER", "seed-campaign-user-1")
SESSION = "seed-campaign-session-1"
#: A well-formed canonical campaign UUID the seeded tenant does not own.
MARKOV_HISTORY_CONVERTING = 1000
MARKOV_HISTORY_NULL = 200
FORGED_CAMPAIGN_ID = "00000000-0000-4000-8000-00000000f0f0"
SURFACES = (("campaign360", "campaign"), ("value360", "campaign"))
TARGET_CLUSTER = "seed-campaign-cluster-prospects"
EXCLUDED_CLUSTER = "seed-campaign-cluster-existing-customers"
UTM = {
    "utm_source": "newsletter",
    "utm_medium": "email",
    "utm_campaign": "seed-spring-launch",
}


def _context(campaign_id: str, sequence: int, page: dict) -> dict:
    return {
        "library": {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"},
        "surface": "web",
        "schemaVersion": "1.0.0",
        "sequence": {"event": sequence, "session": 1},
        "consent": {"purposes": ["analytics", "marketing", "commerce", "location"]},
        "page": page,
        "timezone": "America/Los_Angeles",
        "utcOffsetMinutes": -480,
        "timeZoneSource": "device",
        "clockSource": "device",
        "campaign": {
            "source": UTM["utm_source"],
            "medium": UTM["utm_medium"],
            "campaign": UTM["utm_campaign"],
            "clickId": "seed-click-1",
            "canonicalCampaignId": campaign_id,
        },
        "acquisitionEvidence": {
            "utmSource": UTM["utm_source"],
            "utmMedium": UTM["utm_medium"],
            "utmCampaign": UTM["utm_campaign"],
            "canonicalCampaignId": campaign_id,
            "landingPage": "https://shop.example/spring?utm_source=newsletter",
        },
    }


def _install_vpn_egress_geo() -> None:
    """The buyer browses through a hosted VPN: a coarse place on a datacenter network."""
    from ingestion.ingestion import context_enricher
    from ingestion.ingestion.geo_provider import DeterministicTestGeoProvider, GeoLookup

    geo = DeterministicTestGeoProvider({VISIT_IP: GeoLookup(
        state="ready", country_code="US", region_code="CA", city="San Francisco",
        time_zone="America/Los_Angeles", asn_class="datacenter", datacenter_likelihood=0.6, provider="deterministic_test")})
    context_enricher.default_geo_provider = lambda: geo


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(
                    json.dumps({"failed_step": f"{method} {path}", "status": response.status_code,
                                "body": response.text[:800], "steps": steps})
                )
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        campaign = call("POST", "/v1/campaigns", {
            "name": "Seed spring launch", "channel": "email",
            "start_date": "2026-11-01", "end_date": "2026-11-30", "budget_usd": 500.0,
            "utm_params": UTM,
        })["data"]
        campaign_id = campaign["campaign_id"]
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER,
            "purposes": ["analytics", "marketing", "commerce", "location"], "granted": True,
            "source": "seeded_campaign_journey", "mode": "opt_in",
            "idempotency_key": "seed-campaign-consent-1",
        })
        # The tenant records network-egress places, so the campaign landing's
        # coarse place is recorded keyed by the SDK event it arrived with, and
        # Location360 joins it to that event's campaign touchpoint. The buyer's
        # hosted VPN egress is a datacenter network: the same lookup becomes the
        # person's geographic risk citing that event (Location360 risk).
        call("PUT", "/v1/geo/policy", {"enabled_sources": ["network_egress"]})
        _install_vpn_egress_geo()
        visitor = TestClient(main.app, base_url="https://testserver",
                             client=(VISIT_IP, 50000), cookies=client.cookies)
        landing = {"url": "https://shop.example/spring?utm_source=newsletter&utm_medium=email"
                          "&utm_campaign=seed-spring-launch", "path": "/spring", "title": "Spring"}
        checkout = {"url": "https://shop.example/checkout", "path": "/checkout", "title": "Checkout"}
        events = [
            ("page", "2026-11-21T10:00:00.000Z", {"url": landing["url"]}, landing),
            ("identify", "2026-11-21T10:00:30.000Z",
             {"traits": {"name": "Seed buyer", "email": "seed-buyer@example.com"}}, landing),
            ("checkout_started", "2026-11-21T10:02:00.000Z", {"value": 42.5, "currency": "USD"}, checkout),
            # order_completed is the canonical purchase conversion.
            ("order_completed", "2026-11-21T10:03:00.000Z",
             {"orderId": "seed-order-1", "revenue": 42.5, "currency": "USD",
              "products": [{"product_id": "sku-1", "price": 42.5, "quantity": 1}]}, checkout),
            # A generic conversion (e.g. a newsletter upgrade) is canonical too.
            ("conversion", "2026-11-21T10:04:00.000Z",
             {"conversion_name": "newsletter_upgrade", "value": 5, "currency": "USD",
              "external_conversion_id": "seed-upgrade-1"}, checkout),
        ]
        # The buyer is a known customer: an earlier identify (not from the
        # visitor's address, so it records no place) resolves the person, and
        # the newsletter landing then records the visit's place keyed by the
        # landing event, which carries the campaign touchpoint.
        known = client.post("/v1/batch", json={
            "sentAt": "2026-11-20T09:00:05.000Z",
            "batch": [{"id": "seed-campaign-known-identify", "type": "identify",
                       "timestamp": "2026-11-20T09:00:00.000Z", "sessionId": "seed-campaign-session-0",
                       "anonymousId": ANONYMOUS, "userId": USER,
                       "properties": {"traits": {"name": "Seed buyer", "email": "seed-buyer@example.com"}},
                       "context": {key: value for key, value in _context(campaign_id, 0, landing).items()
                                   if key not in {"campaign", "acquisitionEvidence", "page"}}}],
        })
        steps.append({"step": "POST /v1/batch (known customer)", "status": known.status_code})
        from repositories.repos import _IN_MEMORY_STORES

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if client.post("/v1/profile/resolve", json={"user_id": USER}).status_code == 200:
                break
            time.sleep(0.25)
        batch_response = visitor.post("/v1/batch", json={
            "sentAt": "2026-11-21T10:03:05.000Z",
            "batch": [
                {"id": f"seed-campaign-evt-{index}", "type": name, "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": props, "context": _context(campaign_id, index + 1, page)}
                for index, (name, at, props, page) in enumerate(events)
            ],
        })
        steps.append({"step": "POST /v1/batch (visitor)", "status": batch_response.status_code})
        if batch_response.status_code >= 300:
            raise SystemExit(json.dumps({"failed_step": "POST /v1/batch (visitor)",
                                         "body": batch_response.text[:800], "steps": steps}))
        batch = batch_response.json()
        # The outbox relay projects Bronze to Silver asynchronously.
        from repositories.repos import _IN_MEMORY_STORES

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            outbox = _IN_MEMORY_STORES.get("event_outbox", {})
            if outbox and all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
                break
            time.sleep(0.25)
        time.sleep(1)

        # After the purchase, a forged link reaches the buyer: the landing claims
        # a canonical campaign id this tenant does not own (another tenant's or
        # a fabricated one). Campaign resolution rejects it, and the claim is
        # campaign-spoofing poisoning evidence on the person (Risk360).
        forged = client.post("/v1/batch", json={
            "sentAt": "2026-11-21T10:05:05.000Z",
            "batch": [{"id": "seed-campaign-forged-link", "type": "page",
                       "timestamp": "2026-11-21T10:05:00.000Z", "sessionId": SESSION,
                       "anonymousId": ANONYMOUS, "userId": USER,
                       "properties": {"url": landing["url"]},
                       "context": _context(FORGED_CAMPAIGN_ID, 9, landing)}],
        })
        steps.append({"step": "POST /v1/batch (forged campaign link)", "status": forged.status_code})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            outbox = _IN_MEMORY_STORES.get("event_outbox", {})
            if outbox and all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
                break
            time.sleep(0.25)
        time.sleep(1)

        # Attribution runs automatically: writing a canonical conversion queues
        # attribution.conversion_run, which the jobs worker executes. Wait for a
        # run per conversion instead of triggering one.
        conversions = call("GET", "/v1/conversions?limit=50").get("data") or []
        wanted = {str(c.get("conversion_id")) for c in conversions if c.get("conversion_id")}
        attribution_runs: list = []
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            runs = call("GET", "/v1/attribution/runs?limit=200").get("data") or []
            by_conversion = {str(r.get("conversion_id")): r.get("status") for r in runs}
            if wanted and wanted <= set(by_conversion):
                attribution_runs = sorted(by_conversion[c] for c in wanted)
                break
            time.sleep(0.5)

        # The tenant trains its Markov chain on its own journey history (the
        # buyer's converting path plus earlier journeys over the same channels,
        # converting and not), then runs Markov attribution for each campaign
        # conversion: the run records the training version, and each credit
        # carries the chain's training coverage as its model confidence.
        from journeys.measurement.repositories.journey_repo import JourneyRepository

        async def _seed_history() -> list[str]:
            repo = JourneyRepository()
            current = await repo.list_current(TENANT, limit=200)
            # Converting paths end at the conversion: the buyer's compiled
            # journey carries that bounded sequence, and so does each seeded
            # converting history journey.
            paths = [list(j.get("conversion_channel_sequence") or []) for j in current
                     if j.get("conversion_ids") and j.get("conversion_channel_sequence")]
            path = paths[0] if paths else []
            if path:
                for i in range(MARKOV_HISTORY_CONVERTING + MARKOV_HISTORY_NULL):
                    converted = i < MARKOV_HISTORY_CONVERTING
                    version = {
                        "tenant_id": TENANT, "journey_id": f"seed-markov-history-{i}",
                        "journey_state": "closed",
                        "channel_sequence": path if converted else path[:1] + ["direct"],
                        "conversion_ids": [f"seed-markov-history-conv-{i}"] if converted else [],
                    }
                    if converted:
                        version["conversion_channel_sequence"] = path
                    await repo.create_version(version)
            return path

        markov_path = client.portal.call(_seed_history)
        # The tenant's ad importer delivers the campaign's spend for its whole
        # run and attests the ledger is complete across every platform for
        # November (the spend ledger's coverage watermark).
        spend_import = call("POST", "/v1/spend/imports", {
            "records": [
                {"platform": "meta", "campaign_id": campaign_id, "source_record_id": "seed-spend-meta-1",
                 "period_start": "2026-11-01T00:00:00Z", "period_end": "2026-11-16T00:00:00Z",
                 "media_spend": "60.00", "platform_fees": "2.00"},
                {"platform": "google", "campaign_id": campaign_id, "source_record_id": "seed-spend-google-1",
                 "period_start": "2026-11-16T00:00:00Z", "period_end": "2026-12-01T00:00:00Z",
                 "media_spend": "38.00"},
            ],
            "coverage": [{"campaign_id": campaign_id, "covered_from": "2026-11-01T00:00:00Z",
                          "covered_through": "2026-12-01T00:00:00Z"}],
        })["data"]
        markov_training = call("POST", "/v1/attribution/markov/train", {})["data"]
        markov_runs = [
            call("POST", "/v1/attribution/runs",
                 {"conversion_id": conversion_id, "model_type": "markov"})["data"]
            for conversion_id in sorted(wanted)
        ] if markov_training.get("state") == "trained" else []

        # The tenant declares who the campaign must not reach (existing
        # customers), snapshots eligibility, then records what the ad provider
        # reported reaching. The provider reached the excluded cluster, so the
        # observation derives an exclusion-leakage finding for the campaign
        # (Campaign 360 anomalies).
        intent = call("POST", "/v1/targeting-intelligence/intents", {
            "campaignId": campaign_id, "source": "tenant_declared",
            "includeClusters": [TARGET_CLUSTER], "excludeClusters": [EXCLUDED_CLUSTER],
        })["data"]["intent"]
        snapshot = call("POST", f"/v1/targeting-intelligence/intents/{intent['id']}/eligibility-snapshot",
                        {})["data"]["snapshot"]
        observation = call("POST", "/v1/targeting-intelligence/observations", {
            "campaignId": campaign_id, "targetingIntentId": intent["id"],
            "eligibilitySnapshotId": snapshot["snapshotId"], "sourceProvider": "meta_ads",
            "reachedClusters": [TARGET_CLUSTER], "reachedIncludedClusters": [TARGET_CLUSTER],
            "reachedExcludedClusters": [EXCLUDED_CLUSTER],
            "providerMappingQuality": {"mappingRate": 0.9, "touchpointResolutionRate": 0.9,
                                       "identityResolutionRate": 0.9, "clusterAssignmentRate": 0.9},
        })["data"]
        leakage_findings = len(observation.get("leakageFindings") or [])

        # Signals360 describes the exact landing event, linked to the campaign
        # by its tenant-scoped touchpoint.
        reads = [(surface, kind, campaign_id, surface) for surface, kind in SURFACES]
        reads.append(("signals360", "event", "seed-campaign-evt-0", "signals360:event"))
        # The buyer's canonical person, as the Profile page resolves it.
        resolved = client.post("/v1/profile/resolve", json={"user_id": USER})
        profile_id = (resolved.json().get("data") or {}).get("canonical_entity_id") \
            if resolved.status_code == 200 else None
        if profile_id:
            reads.append(("location360", "entity", profile_id, "location360"))
            reads.append(("risk360", "entity", profile_id, "risk360:entity"))
        # The tenant segments the campaign's buyers: a marketing-consented
        # cluster, the buyer added through the governed membership path
        # (MEMBER_OF edge with ledger provenance), and the cluster linked to
        # the campaign as its audience (Campaign 360 cohorts and syndicates).
        if profile_id:
            from repositories.repos import EntityRepository

            if not client.portal.call(lambda: EntityRepository().find_by_id(profile_id)):
                call("POST", "/v1/entities", {"entity_id": profile_id, "entity_type": "human",
                                              "display_name": "Seed buyer"})
            # Segment consent is the resolved person's own receipt (marketing for
            # the segment, analytics for relationship reads between members).
            call("POST", "/v1/consent/records", {
                "user_id": profile_id, "purposes": ["analytics", "marketing"], "granted": True,
                "source": "seeded_campaign_journey", "mode": "opt_in",
                "idempotency_key": "seed-campaign-segment-consent-1"})
            cluster = call("POST", "/v1/population/groups", {
                "name": "Seed spring buyers", "population_type": "cluster",
                "definition": {"rule": "converted_on_campaign", "campaign_id": campaign_id},
                "consent_purpose": "marketing",
            })["data"]
            call("POST", f"/v1/population/groups/{cluster['id']}/members",
                 {"entity_ids": [profile_id]})
            call("POST", f"/v1/campaigns/{campaign_id}/population-links", {
                "population_id": cluster["id"], "event_type": "linked",
                "source_record_id": f"audience:{cluster['id']}",
                "source_revision_id": str(cluster.get("definition_version") or "1"),
                "source_event_id": "seed-campaign-audience-link-1",
                "source_observed_at": "2026-11-21T10:10:00+00:00",
                "effective_at": "2026-11-21T10:10:00+00:00",
            })
        for surface, kind, subject_id, key in reads:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject_id}})
            frames[key] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", [])}
                for slot in frame["slots"]
            ]
    return {"steps": steps, "batch_accepted": batch.get("accepted"),
            "spend_coverage": (spend_import.get("coverage") or {}).get("state"),
            "batch_events": batch.get("events"), "conversions": len(conversions),
            "attribution_runs": attribution_runs, "leakage_findings": leakage_findings,
            "markov_path": markov_path, "markov_training_state": markov_training.get("state"),
            "markov_runs": [{"model_type": r.get("model_type"), "model_version": r.get("model_version"),
                             "status": r.get("status"), "model_confidence": r.get("model_confidence")}
                            for r in markov_runs],
            "frames": frames}


if __name__ == "__main__":
    _apply_staging_flags()
    # Journey rebuilds are debounced per identity (30 s by default); a short
    # window lets the fixture observe the compiled journey without waiting.
    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")
    # The landing's coarse network place is server-derived context enrichment.
    os.environ.setdefault("AETHER_CONTEXT_ENRICHMENT_ENABLED", "true")
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey()))
