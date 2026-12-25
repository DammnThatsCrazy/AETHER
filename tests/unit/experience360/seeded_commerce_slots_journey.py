"""Seeded commerce journey for the commerce-group 360 slots, driven only through public routes.

Run as a script. It boots ``main.app`` with the staging release flag set plus
staging's credential-gated provider flags on local in-memory storage, then
walks what a Shopify merchant running a campaign does:

1. signs in (loopback development session) on a plan that includes providers;
2. creates a campaign (``POST /v1/campaigns``) and declares the merchant
   organization entity (``POST /v1/entities``);
3. connects Shopify orders in ``rest_webhook`` mode
   (``POST /v1/provider-connections``), stores its credentials, discovers and
   selects the shop (the shop lookup is served locally from a recorded
   ``shop.json`` response, no network);
4. delivers a Shopify-signed ``orders/update`` webhook for a paid order to
   ``POST /v1/provider-webhooks/shopify.admin.orders_read``; the payload is a
   recorded fixture shaped from a real test-store order, sent as a live
   one, so the provider order
   reaches the commerce order/payment ledger under its cross-provider
   ``commerce_order_ref``;
5. records the buyer's consent and sends the storefront's SDK session through
   ``POST /v1/batch``: identify, a campaign landing page and ``order_completed``
   carrying the same ``commerceOrderRef`` and the canonical campaign context;
6. reads Commerce 360 (buyer profile and campaign), Value 360 (buyer
   profile), Campaign 360 and Account 360 frames over HTTP.

It prints one JSON document with each slot's state, reason codes and evidence
count. ``test_seeded_commerce_slots_journey.py`` asserts what they must present.
The plan assignment is the only write that bypasses a route: plan tiers are set
by billing or an operator, not by the tenant.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT, _apply_staging_flags  # noqa: E402

SHOPIFY_IDENTITY = "shopify.admin.orders_read"
SHOP_DOMAIN = "seed-commerce.myshopify.com"
SHOP_ACCOUNT = f"shop:{SHOP_DOMAIN}"
WEBHOOK_SECRET = "seed-shopify-webhook-secret"
ORGANIZATION = "seed-commerce-org-1"
AGENT = "seed-commerce-agent-1"
# WORLD_USER (world_probe.py) makes every journey act for one shared person.
USER = os.environ.get("WORLD_USER", "seed-commerce-buyer-1")
ANONYMOUS = "seed-commerce-anon-1"
SESSION = "seed-commerce-session-1"
WORKFLOW_RUN = "seed-commerce-workflow-run-1"
FIXTURES = HERE / "fixtures"
# The recording comes from a test store, whose orders are no sales and never enter
# the ledger. The journey is about a sale, so it replays the order as a live one.
ORDER = {**json.loads((FIXTURES / "shopify_order_paid.json").read_text(encoding="utf-8")), "test": False}
SHOP = json.loads((FIXTURES / "shopify_shop.json").read_text(encoding="utf-8"))
ORDER_ID = str(ORDER["id"])
COMMERCE_ORDER_REF = f"shopify:{SHOP_ACCOUNT}:{ORDER_ID}"
# A second buyer's order, paid by exactly one card PaymentIntent and outside
# the campaign: Value360 reconciles it to the ledger by exact ids. (The first
# order is paid twice, card and onramp, which the ledger flags as a possible
# double count, so it never reconciles.)
USER_2 = "seed-commerce-buyer-2"
ANONYMOUS_2 = "seed-commerce-anon-2"
SESSION_2 = "seed-commerce-session-2"
ORDER_2 = {**ORDER, "id": ORDER["id"] + 1000, "name": "#1002",
           "admin_graphql_api_id": f"gid://shopify/Order/{ORDER['id'] + 1000}"}
ORDER_2_ID = str(ORDER_2["id"])
COMMERCE_ORDER_REF_2 = f"shopify:{SHOP_ACCOUNT}:{ORDER_2_ID}"


def _drain_outbox(repos) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        outbox = repos._IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
            break
        time.sleep(0.25)
    time.sleep(3.0)


def _walk(value):
    """Every dict nested in a frame slot's content."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)

UTM = {"utm_source": "newsletter", "utm_medium": "email", "utm_campaign": "seed-commerce-launch"}
CONSENT_PURPOSES = ["agent", "analytics", "commerce", "marketing", "personalization"]
CREDENTIAL_GATED_PROVIDER_FLAGS = ("AETHER_PROVIDER_RUNTIME_ENABLED", "PROVIDER_GATEWAY_ENABLED")


def _apply_flags() -> None:
    import yaml

    _apply_staging_flags()
    root = HERE.parents[2]
    manifest = yaml.safe_load(
        (root / "config/release/feature_flags/staging.yaml").read_text(encoding="utf-8")
    )
    credential_gated = set(manifest.get("release_surface", {}).get("credential_gated", []))
    for flag in CREDENTIAL_GATED_PROVIDER_FLAGS:
        if flag not in credential_gated:
            raise SystemExit(f"{flag} is no longer credential_gated in staging; update the journey")
        os.environ[flag] = "true"
    # Named settings staging's task definitions carry (the graph mutation
    # gateway runs in shadow there, so MEMBER_OF writes reach the mutation
    # ledger that Account 360 membership reads replay).
    for name, value in (manifest["runtime"]["flags"].get("task_settings") or {}).items():
        os.environ[name] = str(value)
    # Journey rebuilds are debounced per identity (30 s by default).
    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")


def _context(campaign_id: str, sequence: int, page: dict) -> dict:
    return {
        "library": {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"},
        "surface": "web",
        "schemaVersion": "1.0.0",
        "sequence": {"event": sequence, "session": 1},
        "page": page,
        "consent": {"purposes": CONSENT_PURPOSES},
        "locale": "en-US",
        "timezone": "UTC",
        "utcOffsetMinutes": 0,
        "timeZoneSource": "device",
        "clockSource": "device",
        "campaign": {
            "source": UTM["utm_source"], "medium": UTM["utm_medium"],
            "campaign": UTM["utm_campaign"], "clickId": "seed-commerce-click-1",
            "canonicalCampaignId": campaign_id,
        },
        "acquisitionEvidence": {
            "utmSource": UTM["utm_source"], "utmMedium": UTM["utm_medium"],
            "utmCampaign": UTM["utm_campaign"], "canonicalCampaignId": campaign_id,
            "landingPage": "https://seed-commerce.example/launch?utm_source=newsletter",
        },
    }


def _slots(frame: dict) -> list[dict]:
    return [
        {"id": slot["id"], "state": slot["state"],
         "reasonCodes": slot.get("reasonCodes", []),
         "evidenceRefs": len(slot.get("evidenceRefs") or [])}
        for slot in frame["slots"]
    ]


STRIPE_WEBHOOK_SECRET = "whsec_seed_commerce_stripe"  # local fixture value, never a real secret
STRIPE_ONRAMP_TX = "0xseedcommerceonramp0000000000000000000000000000000000000000000001"


def _stripe_payments(client, call, steps: list[dict]) -> str:
    """The tenant connects Stripe payment rails and Stripe reports two payments
    for the Shopify order: a card PaymentIntent and a crypto onramp session.

    Credentials go through the credential API (create, test, activate), the
    webhook endpoint is minted by the tenant, and each event is Stripe-signed
    (``t=<unix>,v1=<hmac>``) with that endpoint's secret.
    """
    slot = "/v1/providers/credentials/stripe/slots/webhook_signing_secret"
    created = call("PUT", f"{slot}?environment=sandbox",
                   {"value": STRIPE_WEBHOOK_SECRET, "idempotency_key": "seed-commerce-stripe-whsec"})
    version = (created.get("data") or created).get("credential_version") or 1
    call("POST", f"{slot}/test?environment=sandbox")
    call("POST", f"{slot}/activate?environment=sandbox", {"credential_version": version})
    endpoint = call("POST", "/v1/integrations/providers/stripe/webhook-endpoints",
                    {"environment": "sandbox"})
    endpoint_id = (endpoint.get("data") or endpoint).get("endpoint_id") or (endpoint.get("data") or endpoint).get("id")
    amount_minor = int(round(float(ORDER["total_price"]) * 100))
    events = [
        {"id": "evt_seed_commerce_pi", "type": "payment_intent.succeeded", "created": 1763974980,
         "data": {"object": {"id": "pi_seed_commerce_1", "object": "payment_intent",
                             "amount": amount_minor, "amount_received": amount_minor,
                             "currency": ORDER["currency"].lower(), "status": "succeeded",
                             "payment_method_types": ["card"],
                             "metadata": {"aether_order_ref": COMMERCE_ORDER_REF}}}},
        {"id": "evt_seed_commerce_onramp", "type": "crypto.onramp_session_updated", "created": 1763974990,
         "data": {"object": {"id": "cos_seed_commerce_1", "object": "crypto.onramp_session",
                             "status": "fulfillment_complete",
                             "metadata": {"commerce_order_ref": COMMERCE_ORDER_REF},
                             "transaction_details": {
                                 "source_amount": ORDER["total_price"], "source_currency": "usd",
                                 "destination_amount": "42.400000", "destination_currency": "usdc",
                                 "destination_network": "base", "transaction_id": "ot_seed_commerce_1",
                                 "transaction_hash": STRIPE_ONRAMP_TX,
                                 "wallet_address": "0x00000000000000000000000000000000000c0ffe",
                                 "fees": {"network_fee": "0.01", "transaction_fee": "0.09"}}}}},
        # The organization's Stripe subscription: the tenant tags it with the
        # exact account id, so it becomes Account360's contract record.
        {"id": "evt_seed_commerce_sub", "type": "customer.subscription.created", "created": 1763975000,
         "data": {"object": {"id": "sub_seed_commerce_1", "object": "subscription",
                             "status": "active", "currency": "usd", "customer": "cus_seed_commerce_org",
                             "start_date": 1763974800, "current_period_end": 1766566800,
                             "cancel_at_period_end": False,
                             "metadata": {"aether_account_id": ORGANIZATION},
                             "items": {"data": [{"price": {
                                 "id": "price_seed_team_monthly", "product": "prod_seed_team",
                                 "currency": "usd", "lookup_key": "team_monthly",
                                 "recurring": {"interval": "month", "interval_count": 1,
                                               "usage_type": "licensed"}}}]}}}},
    ]
    for event in events:
        _send_stripe_event(client, endpoint_id, event, steps)
    return endpoint_id


def _send_stripe_event(client, endpoint_id: str, event: dict, steps: list[dict]) -> None:
    body = json.dumps(event).encode()
    stamp = str(int(time.time()))
    mac = hmac.new(STRIPE_WEBHOOK_SECRET.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    path = f"/v1/integrations/webhooks/payment-rails/stripe/{endpoint_id}"
    response = client.post(path, content=body, headers={
        "Stripe-Signature": f"t={stamp},v1={mac}", "Content-Type": "application/json"})
    steps.append({"step": f"POST {path} [{event['type']}]", "status": response.status_code})
    if response.status_code >= 300:
        raise SystemExit(json.dumps({"failed_step": f"stripe {event['type']}",
                                     "status": response.status_code,
                                     "body": response.text[:800], "steps": steps}))


def _journey() -> dict:
    import httpx
    from fastapi.testclient import TestClient

    import main
    import repositories.repos as repos
    from connectors.providers.shopify import account as shopify_account
    from repositories.repos import AdminRepository, EntityRepository

    # The shop lookup during discovery is answered from the recorded response.
    shopify_account._http_client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=SHOP))
    )
    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    diagnostics: dict = {}
    contents: dict = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"{method} {path}", "status": response.status_code,
                    "body": response.text[:800], "steps": steps,
                }))
            return response.json() if response.content else {}

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        campaign_id = call("POST", "/v1/campaigns", {
            "name": "Seed commerce launch", "channel": "email",
            "start_date": "2026-11-01", "budget_usd": 500.0, "utm_params": UTM,
        })["data"]["campaign_id"]
        call("POST", "/v1/entities", {"entity_id": ORGANIZATION, "entity_type": "organization",
                                      "display_name": "Seed Commerce Inc"})
        # The merchant's storefront agent: a canonical agent entity owned by
        # the organization, registered, and recorded as its member.
        call("POST", "/v1/entities", {"entity_id": AGENT, "entity_type": "agent",
                                      "display_name": "Seed storefront agent"})
        call("POST", "/v1/agents", {"agent_id": AGENT, "owner_entity_id": ORGANIZATION,
                                    "model": "model-x", "tools": ["catalog_search"]})
        call("POST", f"/v1/entities/{AGENT}/membership",
             {"organization_entity_id": ORGANIZATION, "role": "storefront_agent"})

        connection_id = call("POST", "/v1/provider-connections", {
            "provider_identity": SHOPIFY_IDENTITY, "display_name": "Seed Shopify orders",
            "config": {"shop_domain": SHOP_DOMAIN, "orders_api": "rest_webhook"},
        })["data"]["connection_id"]
        call("POST", f"/v1/provider-connections/{connection_id}/credentials", {
            "type": "multi", "credentials": {
                "api_key": {"type": "api_key", "api_key": "seed-shopify-api-key"},
                "password": {"type": "api_key", "api_key": "seed-shopify-password"},
                "webhook_secret": {"type": "api_key", "api_key": WEBHOOK_SECRET},
            },
        })
        accounts = call("GET", f"/v1/provider-connections/{connection_id}/accounts")["data"]["items"]
        call("POST", f"/v1/provider-connections/{connection_id}/accounts/select",
             {"account_id": SHOP_ACCOUNT})

        def deliver_order(order: dict, delivery_id: str):
            body = json.dumps(order).encode()
            signature = base64.b64encode(
                hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).digest()
            ).decode()
            delivery = client.post(
                f"/v1/provider-webhooks/{SHOPIFY_IDENTITY}", content=body,
                headers={"X-Aether-Tenant-ID": TENANT, "X-Shopify-Hmac-SHA256": signature,
                         "X-Shopify-Shop-Domain": SHOP_DOMAIN, "X-Shopify-Topic": "orders/update",
                         "X-Shopify-Webhook-Id": delivery_id,
                         "Content-Type": "application/json"},
            )
            steps.append({"step": f"POST /v1/provider-webhooks/{SHOPIFY_IDENTITY}",
                          "status": delivery.status_code})
            if delivery.status_code >= 300:
                raise SystemExit(json.dumps({"failed_step": "webhook", "status": delivery.status_code,
                                             "body": delivery.text[:800], "steps": steps}))
            return delivery

        delivery = deliver_order(ORDER, "seed-commerce-delivery-1")
        stripe_endpoint = _stripe_payments(client, call, steps)
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": CONSENT_PURPOSES,
            "granted": True, "source": "seeded_commerce_slots_journey", "mode": "opt_in",
            "idempotency_key": "seed-commerce-consent-1",
        })
        landing = {"url": "https://seed-commerce.example/launch?utm_source=newsletter&utm_medium=email"
                          "&utm_campaign=seed-commerce-launch", "path": "/launch", "title": "Launch"}
        checkout = {"url": "https://seed-commerce.example/checkout", "path": "/checkout", "title": "Checkout"}
        total = ORDER["total_price"]
        events = [
            ("identify", "2026-11-24T09:00:00.000Z", {"traits": {"name": "Seed buyer"}}, landing),
            ("page", "2026-11-24T09:00:05.000Z", {"url": landing["url"]}, landing),
            ("order_completed", "2026-11-24T09:03:00.000Z",
             {"orderId": ORDER_ID, "revenue": float(total), "currency": ORDER["currency"],
              "commerceOrderRef": COMMERCE_ORDER_REF}, checkout),
        ]
        batch = call("POST", "/v1/batch", {
            "sentAt": "2026-11-24T09:03:05.000Z",
            "batch": [
                {"id": f"seed-commerce-evt-{index}", "type": kind, "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": props, "context": _context(campaign_id, index + 1, page)}
                for index, (kind, at, props, page) in enumerate(events)
            ],
        })

        _drain_outbox(repos)
        # The shop later refunds part of the order and reports it, naming the
        # same order: a revenue adjustment on that exact canonical purchase.
        refund = call("POST", "/v1/batch", {
            "sentAt": "2026-11-24T09:30:05.000Z",
            "batch": [{
                "id": "seed-commerce-refund-1", "type": "order_refunded",
                "timestamp": "2026-11-24T09:30:00.000Z", "sessionId": SESSION,
                "anonymousId": ANONYMOUS, "userId": USER,
                "properties": {"orderId": ORDER_ID, "commerceOrderRef": COMMERCE_ORDER_REF,
                               "refund": 5.0, "currency": ORDER["currency"],
                               "reason": "damaged_item"},
                "context": _context(campaign_id, len(events) + 1, checkout),
            }, {
                # The tenant's processor reported a dispute on the same order:
                # observed payment risk on the buyer (Value360 financial_risk).
                "id": "seed-commerce-chargeback-1", "type": "chargeback_observed",
                "timestamp": "2026-11-24T09:31:00.000Z", "sessionId": SESSION,
                "anonymousId": ANONYMOUS, "userId": USER,
                "properties": {"orderId": ORDER_ID, "commerceOrderRef": COMMERCE_ORDER_REF,
                               "amount": 7.5, "currency": ORDER["currency"],
                               "reason": "product_not_received"},
                "context": _context(campaign_id, len(events) + 2, checkout),
            }],
        })
        diagnostics["refund_accepted"] = refund.get("accepted")
        _drain_outbox(repos)

        # The second buyer: their own Shopify order, one card PaymentIntent for
        # it, and their storefront session naming the same order reference.
        deliver_order(ORDER_2, "seed-commerce-delivery-2")
        amount_minor = int(round(float(ORDER_2["total_price"]) * 100))
        _send_stripe_event(client, stripe_endpoint, {
            "id": "evt_seed_commerce_pi_2", "type": "payment_intent.succeeded", "created": 1763975100,
            "data": {"object": {"id": "pi_seed_commerce_2", "object": "payment_intent",
                                "amount": amount_minor, "amount_received": amount_minor,
                                "currency": ORDER_2["currency"].lower(), "status": "succeeded",
                                "payment_method_types": ["card"],
                                "metadata": {"aether_order_ref": COMMERCE_ORDER_REF_2}}}}, steps)
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS_2, "user_id": USER_2, "purposes": CONSENT_PURPOSES,
            "granted": True, "source": "seeded_commerce_slots_journey", "mode": "opt_in",
            "idempotency_key": "seed-commerce-consent-2",
        })
        plain = {"library": {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"},
                 "surface": "web", "schemaVersion": "1.0.0", "page": checkout,
                 "consent": {"purposes": CONSENT_PURPOSES}, "locale": "en-US", "timezone": "UTC",
                 "utcOffsetMinutes": 0, "timeZoneSource": "device", "clockSource": "device"}
        call("POST", "/v1/batch", {
            "sentAt": "2026-11-24T10:03:05.000Z",
            "batch": [
                {"id": "seed-commerce-2-evt-0", "type": "identify", "timestamp": "2026-11-24T10:00:00.000Z",
                 "sessionId": SESSION_2, "anonymousId": ANONYMOUS_2, "userId": USER_2,
                 "properties": {"traits": {"name": "Second buyer"}},
                 "context": {**plain, "sequence": {"event": 1, "session": 1}}},
                {"id": "seed-commerce-2-evt-1", "type": "order_completed",
                 "timestamp": "2026-11-24T10:03:00.000Z",
                 "sessionId": SESSION_2, "anonymousId": ANONYMOUS_2, "userId": USER_2,
                 "properties": {"orderId": ORDER_2_ID, "revenue": float(ORDER_2["total_price"]),
                                "currency": ORDER_2["currency"],
                                "commerceOrderRef": COMMERCE_ORDER_REF_2},
                 "context": {**plain, "sequence": {"event": 2, "session": 1}}},
            ],
        })
        _drain_outbox(repos)
        buyer_2 = (call("POST", "/v1/profile/resolve", {"user_id": USER_2}).get("data") or {}
                   ).get("canonical_entity_id")

        resolved = call("POST", "/v1/profile/resolve", {"user_id": USER}).get("data") or {}
        profile_id = resolved.get("canonical_entity_id")
        from journeys.measurement.repositories import activity_repo

        diagnostics["activities"] = [
            {k: row.get(k) for k in ("activity_family", "profile_id", "campaign_id",
                                     "commerce_order_ref", "silver_table")}
            for row in activity_repo._local_store.values()
        ]
        # The buyer is also the organization's owner: the tenant registers the
        # resolved person and records the human MEMBER_OF edge, so Account 360
        # joins the member's own Profile 360 journeys.
        if profile_id:
            if not client.portal.call(lambda: EntityRepository().find_by_id(profile_id)):
                call("POST", "/v1/entities", {"entity_id": profile_id, "entity_type": "human",
                                              "display_name": "Seed commerce buyer"})
            call("POST", f"/v1/entities/{profile_id}/membership",
                 {"organization_entity_id": ORGANIZATION, "role": "owner"})
        from repositories.graph_mutation_ledger import GraphMutationLedgerRepository

        ledger_rows = client.portal.call(
            lambda: GraphMutationLedgerRepository().list_records(TENANT, limit=500))
        diagnostics["member_ledger"] = [
            {k: row.get(k) for k in ("aggregate_type", "aggregate_id", "ledger_offset")}
            | {"kind": (row.get("payload") or {}).get("kind"),
               "edge_type": (row.get("payload") or {}).get("edge_type")}
            for row in ledger_rows if "MEMBER" in str(row.get("aggregate_id"))
        ]
        diagnostics["ledger_count"] = len(ledger_rows)
        reads = [
            ("commerce360:profile", "commerce360", "entity", profile_id),
            ("commerce360:campaign", "commerce360", "campaign", campaign_id),
            ("value360:profile", "value360", "entity", profile_id),
            ("value360:buyer2", "value360", "entity", buyer_2),
            ("campaign360", "campaign360", "campaign", campaign_id),
            ("account360", "account360", "entity", ORGANIZATION),
        ]
        for key, surface, kind, subject_id in reads:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject_id}})
            frames[key] = _slots(frame)
            if key in {"value360:profile", "value360:buyer2"}:
                slot = next((s for s in frame["slots"] if s["id"] == "reconciliation"), {})
                diagnostics.setdefault("reconciliation_claims", {})[key] = sorted(
                    claim.get("kind") for claim in ((slot.get("content") or {}).get("claims") or [])
                )
                purchase_ids = sorted({
                    row.get("conversionId")
                    for slot in frame["slots"] if slot["id"] == "conversion_inventory"
                    for row in _walk(slot.get("content"))
                    if row.get("conversionType") == "purchase" and row.get("conversionId")
                })
            if key == "commerce360:campaign":
                contents = {slot["id"]: slot.get("content") for slot in frame["slots"]
                            if slot["id"] in {"purchase", "value", "campaign_links"}}
        # The tenant's shopping agent runtime reads the purchase's canonical
        # conversion over the public frames route, then reports (server
        # credential) the model call its workflow run made, naming that
        # canonical purchase outcome by exact outcome id.
        diagnostics["purchase_conversion_ids"] = purchase_ids
        if len(purchase_ids) == 1:
            invocation = call("POST", "/v1/batch", {"sentAt": "2026-11-24T09:04:00.000Z", "batch": [
                {"id": "seed-commerce-ai-invocation-1", "type": "ai_invocation_observed",
                 "timestamp": "2026-11-24T09:03:30.000Z", "userId": USER,
                 "anonymousId": "seed-commerce-agent-anon-1", "sessionId": "seed-commerce-agent-session-1",
                 "properties": {
                     "invocation_id": "seed-commerce-ai-invocation-1",
                     "observed_at": "2026-11-24T09:03:30.000Z",
                     "workflow_run_id": WORKFLOW_RUN, "entity_id": USER,
                     "outcome_id": f"conversion:{purchase_ids[0]}",
                     "task_type": "checkout_assist", "provider": "model-provider", "model": "model-x",
                     "status": "succeeded", "currency": "USD", "input_tokens": 900, "output_tokens": 120,
                     "latency_ms": 610.0,
                     "provenance": {"source": "sdk", "raw_event_hash": "seed-hash-commerce-ai-invocation-1",
                                    "schema_version": "ai.execution.v1"}},
                 "context": {"library": {"name": "@olympuslabs/aether-node", "version": "0.1.0-alpha.0"}}},
            ]})
            diagnostics["invocation_accepted"] = invocation.get("accepted")
            _drain_outbox(repos)
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": "workflow360", "subject": {"kind": "workflow_run", "id": WORKFLOW_RUN}})
            frames["workflow360"] = _slots(frame)
        # The buyer's session episode, found the way the Journey page finds it:
        # the compiled journey for the SDK user, then its episodes slot.
        from seeded_profile_journey import _compiled_journey_id

        journey_id = _compiled_journey_id(client, USER, diagnostics)
        diagnostics["journey_id"] = journey_id
        if journey_id:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": "journey360", "subject": {"kind": "journey", "id": journey_id}})
            frames["journey360"] = _slots(frame)
            episode_ids = sorted({
                episode.get("episodeId")
                for slot in frame["slots"] if slot["id"] == "episodes"
                for section in ((slot.get("content") or {}).get("sections") or [])
                for episode in ((section.get("content") or {}).get("episodes") or [])
                if episode.get("episodeId")
            })
            diagnostics["episode_ids"] = episode_ids
            for episode_id in episode_ids[:1]:
                frame = call("POST", "/v1/experience360/frames",
                             {"surfaceId": "episode360", "subject": {"kind": "episode", "id": episode_id}})
                frames["episode360"] = _slots(frame)
    return {
        "commerce_contents": contents,
        "steps": steps,
        "accounts": [account.get("account_id") for account in accounts],
        "webhook": delivery.json().get("data"),
        "batch_accepted": batch.get("accepted"),
        "batch_events": batch.get("events"),
        "profile_id": profile_id,
        "campaign_id": campaign_id,
        "diagnostics": diagnostics,
        "frames": frames,
    }


if __name__ == "__main__":
    _apply_flags()
    # Journey rebuilds are debounced per identity; a short window lets the
    # fixture read the compiled journey (as the profile journey does).
    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
