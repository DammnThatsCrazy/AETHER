"""Seeded provider-connected commerce journey, driven through public routes.

Run as a script. It boots ``main.app`` with the staging release flag set plus
staging's credential-gated provider flags on local in-memory storage, then:

1. signs in (loopback development session) on a plan that includes providers;
2. declares the merchant organization entity;
3. connects TikTok Shop (``POST /v1/provider-connections``; a commerce provider
   marked available in the local environment, as connection creation enforces
   per-environment availability), stores its credentials, discovers and
   selects the shop from the stored credential, which provisions the shop's
   organization_system source grant;
4. delivers a TikTok-signed order webhook to
   ``POST /v1/provider-webhooks/{identity_key}``;
5. connects TikTok Shop products and runs a sync (``POST
   /v1/provider-connections/{id}/sync``) against a locally served product
   search response, so the provider's product reaches the catalog;
6. records storefront consent and sends the SDK ``product_viewed`` events (one
   for a product no provider owns, one for the provider's product) and
   ``order_completed`` (with the same ``commerceOrderRef``) through
   ``POST /v1/batch``;
7. reads Account 360 and Commerce 360 (organization entity and both products).

No outbound network request is made: TikTok discovery resolves the shop from
the stored ``shop_id`` and the webhook is delivered locally.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TENANT = "local-development"
SHOP_ID = "seed-shop-7710"
ACCOUNT_ID = f"shop:{SHOP_ID}"
WEBHOOK_SECRET = "seed-webhook-secret"
ORGANIZATION = "seed-org-1"
# TikTok Shop is a commerce provider marked available in the local environment
# (readiness level 3); connection creation enforces per-environment availability.
IDENTITY_KEY = "tiktok.shop.orders_read"
ORDER_ID = "5770001"
COMMERCE_ORDER_REF = f"tiktok:{ACCOUNT_ID}:{ORDER_ID}"
PRODUCT_ID = "seed-product-1"
SUPPORT_CASE, SUPPORT_AGENT = "ticket-1001", "seed-support-agent"
HELPDESK_REQUESTER, HELPDESK_THREAD = "seed-helpdesk-requester-1", "ticket-1001-thread"
# A product the provider owns: synced from TikTok Shop's product search (served
# locally, no network), then also viewed through the SDK, which must not
# displace the provider revision.
PROVIDER_PRODUCT_ID = "seed-product-2"
# Provider catalog entries are keyed ``{provider}:{account}:{native_id}``; the
# SDK still reports the storefront's native ID.
CATALOG_PROVIDER_PRODUCT_ID = f"tiktok:{ACCOUNT_ID}:{PROVIDER_PRODUCT_ID}"
PRODUCTS_IDENTITY_KEY = "tiktok.shop.products_read"
PRODUCT_SEARCH_RESPONSE = {
    "code": 0, "message": "Success",
    "data": {"next_page_token": "", "products": [{
        "id": PROVIDER_PRODUCT_ID, "title": "Seed Kettle", "status": "ACTIVATE",
        "update_time": 1763805000,
        "skus": [{"id": "seed-sku-21", "seller_sku": "KET-1",
                  "price": {"currency": "USD", "sale_price": "39.00"},
                  "inventory": [{"quantity": 3}]}],
    }]},
}
# WORLD_USER (world_probe.py) makes every journey act for one shared person.
USER = os.environ.get("WORLD_USER", "seed-buyer-1")
ANONYMOUS = "seed-buyer-anon-1"
ORDER = {
    "order_id": ORDER_ID,
    "order_status": "AWAITING_SHIPMENT",
    "create_time": 1763805600,
    "update_time": 1763805600,
    "currency": "USD",
    "payment": {
        "sub_total": {"amount": "50.00", "currency": "USD"},
        "shipping_fee": {"amount": "5.00", "currency": "USD"},
        "tax_amount": {"amount": "3.00", "currency": "USD"},
        "total_amount": {"amount": "58.00", "currency": "USD"},
    },
    "line_items": [{"id": "li-1", "product_name": "Seed Mug", "seller_sku": "MUG-1",
                    "quantity": "1", "sale_price": {"amount": "50.00", "currency": "USD"}}],
}
# Flags staging lists under credential_gated: switched on once provider
# credentials are configured. The journey proves that switch is safe.
# AETHER_CONNECTORS_ENABLED is also credential_gated but mounts routes under
# /v1/integrations, the payments domain's gated (unclassified) prefix, so it
# cannot boot under route enforcement until that gate is resolved.
CREDENTIAL_GATED_PROVIDER_FLAGS = (
    "AETHER_PROVIDER_RUNTIME_ENABLED",
    "PROVIDER_GATEWAY_ENABLED",
)


def _apply_flags() -> None:
    import yaml

    manifest = yaml.safe_load(
        (ROOT / "config/release/feature_flags/staging.yaml").read_text(encoding="utf-8")
    )
    for flag in manifest["runtime"]["flags"]["on"]:
        os.environ[flag] = "true"
    credential_gated = set(manifest.get("release_surface", {}).get("credential_gated", []))
    for flag in CREDENTIAL_GATED_PROVIDER_FLAGS:
        if flag not in credential_gated:
            raise SystemExit(f"{flag} is no longer credential_gated in staging; update the journey")
        os.environ[flag] = "true"
    os.environ["AETHER_ENV"] = "local"
    os.environ.setdefault("JWT_SECRET", "seeded-journey-secret")
    sys.path.insert(0, str(ROOT / "services" / "api"))


FRIEND, FRIEND_OF_FRIEND = "seed-buyer-friend-1", "seed-buyer-friend-2"
SOCIAL_AT, CONTAGION_AT = "2026-11-24T10:00:00Z", "2026-11-24T10:05:00Z"


def _seed_social_contagion(call, client) -> str:
    """Report the buyer's X follows and source-reported contagion evidence.

    friend-of-friend -> friend -> buyer is an observed FOLLOWS path. The
    tenant then records, through the Social360 evidence route, that its
    verified TikTok Shop source reported risk along that path: the evidence
    cites the provider's own product-sync observation (the exact source
    record) and the buyer's persisted chargeback RiskSignal. It stays a
    correlated observation; causality is never asserted.
    """
    import repositories.repos as repos

    buyer, signal_id = next(
        (row["subject_id"], row["signal_id"])
        for row in repos._IN_MEMORY_STORES.get("risk_signals", {}).values()
        if row.get("subject_kind") == "entity" and row.get("source") == "tenant.reported_chargeback"
    )
    source_id, event_id = next(
        (rights["source_id"], row["event_id"])
        for row in repos._IN_MEMORY_STORES.get("bronze_sdk_events", {}).values()
        for rights in [((row.get("payload") or {}).get("observation_envelope") or {}).get("rights") or {}]
        if rights.get("source_id")
    )
    for person, name in ((FRIEND, "Buyer's friend"), (FRIEND_OF_FRIEND, "Friend of the buyer's friend")):
        call("POST", "/v1/entities", {"entity_id": person, "entity_type": "human", "display_name": name})
    for person in (buyer, FRIEND, FRIEND_OF_FRIEND):
        call("POST", "/v1/consent/records", {
            "user_id": person, "purposes": ["analytics"], "granted": True,
            "source": "seeded_provider_journey", "mode": "opt_in",
            "idempotency_key": f"seed-provider-social-consent-{person}"})
    people = ((buyer, "x:seed-buyer"), (FRIEND, "x:seed-buyer-friend"),
              (FRIEND_OF_FRIEND, "x:seed-buyer-friend-of-friend"))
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
            ("x:seed-buyer-friend-of-friend", "x:seed-buyer-friend"),
            ("x:seed-buyer-friend", "x:seed-buyer")))
    ]
    call("POST", "/v1/social360/records", {"platform": "x", "records": records})
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        outbox = repos._IN_MEMORY_STORES.get("event_outbox", {})
        if all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
            break
        time.sleep(0.25)
    time.sleep(1.0)
    call("POST", "/v1/social360/evidence/contagion", {
        "source_id": source_id, "source_observation_id": event_id,
        "source_revision_id": f"{event_id}:r1", "source_event_id": event_id,
        "source_entity_id": FRIEND_OF_FRIEND, "target_entity_id": buyer,
        "path_entity_ids": [FRIEND_OF_FRIEND, FRIEND, buyer],
        "observed_at": CONTAGION_AT, "effective_at": CONTAGION_AT,
        "risk_signal_ids": [signal_id]})
    return buyer


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    import repositories.repos as repos
    from repositories.repos import AdminRepository
    from ingestion.silver import writer as silver
    from seeded_profile_journey import CONSENT_PURPOSES, _context
    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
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
        call("POST", "/v1/entities", {"entity_id": ORGANIZATION, "entity_type": "organization",
                                      "display_name": "Seed Shop Inc"})
        connection = call("POST", "/v1/provider-connections", {
            "provider_identity": IDENTITY_KEY, "display_name": "Seed TikTok shop",
            "config": {"source_account_realm": "test"},
        })["data"]
        connection_id = connection["connection_id"]
        call("POST", f"/v1/provider-connections/{connection_id}/credentials", {
            "type": "multi", "credentials": {
                "app_key": {"type": "api_key", "api_key": "seed-app-key"},
                "app_secret": {"type": "api_key", "api_key": "seed-app-secret"},
                "shop_id": {"type": "api_key", "api_key": SHOP_ID},
                "webhook_secret": {"type": "api_key", "api_key": WEBHOOK_SECRET},
            },
        })
        accounts = call("GET", f"/v1/provider-connections/{connection_id}/accounts")["data"]["items"]
        selected = call("POST", f"/v1/provider-connections/{connection_id}/accounts/select",
                        {"account_id": ACCOUNT_ID})["data"]

        body = json.dumps({"type": 1, "shop_id": SHOP_ID, "data": ORDER}).encode()
        signature = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
        delivery = client.post(
            f"/v1/provider-webhooks/{IDENTITY_KEY}", content=body,
            headers={"X-Aether-Tenant-ID": TENANT, "X-Tiktok-Shop-Sign": signature,
                     "Content-Type": "application/json"},
        )
        steps.append({"step": f"POST /v1/provider-webhooks/{IDENTITY_KEY}",
                      "status": delivery.status_code})
        if delivery.status_code >= 300:
            raise SystemExit(json.dumps({"failed_step": "webhook", "status": delivery.status_code,
                                         "body": delivery.text[:500], "steps": steps}))

        # TikTok re-sends the same order webhook (a duplicate delivery), then
        # delivers a second order from the shop. The bridge records each
        # outcome against the source, so its reliability evaluation covers an
        # accepted, a duplicate and a second accepted record (risk360
        # source_trust).
        second_order = dict(ORDER, order_id="5770002", create_time=ORDER["create_time"] + 3600,
                            update_time=ORDER["update_time"] + 3600)
        for label, payload in (("redelivered", ORDER), ("second order", second_order)):
            resend = json.dumps({"type": 1, "shop_id": SHOP_ID, "data": payload}).encode()
            response = client.post(
                f"/v1/provider-webhooks/{IDENTITY_KEY}", content=resend,
                headers={"X-Aether-Tenant-ID": TENANT,
                         "X-Tiktok-Shop-Sign": hmac.new(WEBHOOK_SECRET.encode(), resend,
                                                        hashlib.sha256).hexdigest(),
                         "Content-Type": "application/json"},
            )
            steps.append({"step": f"POST /v1/provider-webhooks/{IDENTITY_KEY} ({label})",
                          "status": response.status_code})

        # Provider product sync: TikTok Shop products, same shop and credential.
        # The product search is served locally (no outbound request).
        import httpx
        from connectors.providers.tiktok import pull as tiktok_pull

        tiktok_pull._http_client = lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=PRODUCT_SEARCH_RESPONSE))
        )
        products_connection = call("POST", "/v1/provider-connections", {
            "provider_identity": PRODUCTS_IDENTITY_KEY, "display_name": "Seed TikTok products",
            "config": {"source_account_realm": "test"},
        })["data"]["connection_id"]
        call("POST", f"/v1/provider-connections/{products_connection}/credentials", {
            "type": "multi", "credentials": {
                "app_key": {"type": "api_key", "api_key": "seed-app-key"},
                "app_secret": {"type": "api_key", "api_key": "seed-app-secret"},
                "shop_id": {"type": "api_key", "api_key": SHOP_ID},
            },
        })
        # The lifecycle a tenant follows: the connection test (offline for
        # TikTok) verifies it, choosing the shop moves it to initial sync.
        call("POST", f"/v1/provider-connections/{products_connection}/test", {})
        call("GET", f"/v1/provider-connections/{products_connection}/accounts")
        call("POST", f"/v1/provider-connections/{products_connection}/accounts/select",
             {"account_id": ACCOUNT_ID})
        product_sync = call("POST", f"/v1/provider-connections/{products_connection}/sync", {})["data"]

        # The storefront's SDK reports the same order (owning the activity) and
        # a product view that fills the catalog gap for a product no provider owns.
        purposes = sorted({*CONSENT_PURPOSES, "commerce"})
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": purposes,
            "granted": True, "source": "seeded_provider_journey", "mode": "opt_in",
            "idempotency_key": "seed-consent-provider",
        })
        # Match the SDK snapshot to the purposes in the receipt above. The
        # recommendation exposure requires both analytics and personalization.
        consent_snapshot = {purpose: True for purpose in purposes}
        sdk_events = [
            ("product_viewed", "2026-11-22T10:00:00.000Z",
             {"productId": PRODUCT_ID, "name": "Seed Mug", "price": 50, "currency": "USD"}),
            ("product_viewed", "2026-11-22T10:00:30.000Z",
             {"productId": PROVIDER_PRODUCT_ID, "name": "SDK Kettle Name", "price": 41, "currency": "USD"}),
            # The storefront's recommendation module shows the mug, and the
            # shopper adds it to the cart and starts checkout: exact
            # catalog-keyed exposure and cart/checkout observations.
            ("recommendation_exposed", "2026-11-22T10:00:10.000Z",
             {"contentType": "product", "contentId": PRODUCT_ID, "recommendationId": "seed-reco-1",
              "position": 1}),
            ("cart_item_added", "2026-11-22T10:00:40.000Z",
             {"productId": PRODUCT_ID, "cartId": "seed-cart-1", "quantity": 1}),
            ("checkout_started", "2026-11-22T10:00:50.000Z",
             {"productId": PRODUCT_ID, "cartId": "seed-cart-1", "checkoutId": "seed-checkout-1"}),
            ("order_completed", "2026-11-22T10:01:00.000Z",
             {"orderId": ORDER_ID, "revenue": 58.0, "currency": "USD",
              "commerceOrderRef": COMMERCE_ORDER_REF, "productId": PRODUCT_ID,
              "products": [{"product_id": PRODUCT_ID, "quantity": 1, "price": 50}]}),
        ]
        sdk_batch = call("POST", "/v1/batch", {
            "sentAt": "2026-11-22T10:01:30.000Z",
            "batch": [
                {"id": f"seed-provider-sdk-{index}", "type": kind, "timestamp": at,
                 "sessionId": "seed-provider-session", "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": properties,
                 "context": {**_context(index), "consent": consent_snapshot}}
                for index, (kind, at, properties) in enumerate(sdk_events)
            ],
        })

        # The outbox relay publishes asynchronously.
        deadline = time.monotonic() + 20
        outbox: list[dict] = []
        while time.monotonic() < deadline:
            outbox = list(repos._IN_MEMORY_STORES.get("event_outbox", {}).values())
            if outbox and all(row.get("status") == "published" for row in outbox):
                break
            time.sleep(0.25)

        time.sleep(1.0)
        # The tenant's processor then reports a dispute on the order: observed
        # payment risk on the catalog product the purchase named (Commerce360
        # risk), after the order and the catalog product are both recorded.
        chargeback = call("POST", "/v1/batch", {
            "sentAt": "2026-11-24T09:31:30.000Z",
            "batch": [{
                "id": "seed-provider-chargeback-1", "type": "chargeback_observed",
                "timestamp": "2026-11-24T09:31:00.000Z", "sessionId": "seed-provider-session",
                "anonymousId": ANONYMOUS, "userId": USER,
                "properties": {"orderId": ORDER_ID, "commerceOrderRef": COMMERCE_ORDER_REF,
                               "amount": 58.0, "currency": "USD", "reason": "product_not_received"},
                "context": {**_context(len(sdk_events)), "consent": consent_snapshot},
            }],
        })
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            outbox = list(repos._IN_MEMORY_STORES.get("event_outbox", {}).values())
            if outbox and all(row.get("status") == "published" for row in outbox):
                break
            time.sleep(0.25)
        time.sleep(1.0)
        revenue = [
            {"commerce_order_ref": row.get("commerce_order_ref"),
             "revenue_type": row.get("revenue_type"),
             "surface": row.get("surface")}
            for row in silver._local_tables.get("silver_revenue_facts", {}).values()
        ]
        from value.commerce.product_offer_catalog import CommerceProductOfferCatalogRepository

        catalog_product = client.portal.call(
            lambda: CommerceProductOfferCatalogRepository().get_product(TENANT, PRODUCT_ID)
        )
        provider_product = client.portal.call(
            lambda: CommerceProductOfferCatalogRepository().get_product(TENANT, CATALOG_PROVIDER_PRODUCT_ID)
        )
        # A customer-service ticket from the same verified TikTok Shop
        # connection: opened, assigned to the tenant's support agent, a
        # callback scheduled and completed, then resolved.
        call("POST", "/v1/entities", {"entity_id": SUPPORT_AGENT, "entity_type": "agent",
                                      "display_name": "Seed support agent"})
        case = call("POST", "/v1/support/cases/ingest", {
            "connection_id": products_connection, "source_case_id": SUPPORT_CASE,
            "source_event_id": "ticket-evt-1", "event_type": "support_case_created",
            "occurred_at": "2026-11-22T11:00:00Z"})["data"]
        case_id = case["case_id"]
        call("POST", f"/v1/support/cases/{case_id}/assignments/ingest", {
            "connection_id": products_connection, "source_assignment_id": "assign-1",
            "source_revision_id": "assign-1-r1", "source_event_id": "ticket-evt-2",
            "event_type": "support_agent_assigned", "agent_entity_id": SUPPORT_AGENT,
            "source_observed_at": "2026-11-22T11:01:00Z", "effective_at": "2026-11-22T11:01:00Z"})
        # The helpdesk's requester record is identity evidence; the tenant
        # resolves it to the buyer's canonical profile, then the helpdesk
        # reports the buyer's message on the ticket: a support communication
        # fact on the exact case connection and source case id (support360
        # conversation_history).
        buyer_profile = (call("POST", "/v1/profile/resolve", {"user_id": USER}).get("data")
                         or {}).get("canonical_entity_id")
        # The ticket's own provider reports its messages.
        HELPDESK = PRODUCTS_IDENTITY_KEY
        helpdesk = {"provider": HELPDESK, "provider_account_id": ACCOUNT_ID,
                    "provider_profile_id": HELPDESK_REQUESTER}
        call("POST", "/v1/comms/webhook", {"provider": HELPDESK, "events": [{
            "event_type": f"{HELPDESK}.profile", "external_id": HELPDESK_REQUESTER,
            "occurred_at": "2026-11-22T10:59:00Z",
            "properties": {**helpdesk, "recipient_email": "buyer@seed-provider.example"},
        }]})
        requester_identity = next(
            row["identity_id"]
            for row in call("GET", "/v1/comms/identities/provisional")["data"]["items"]
            if row.get("provider_profile_id") == HELPDESK_REQUESTER)
        call("POST", f"/v1/comms/identities/{requester_identity}/resolve",
             {"canonical_entity_id": buyer_profile})
        # The buyer's analytics consent, recorded for the canonical person the
        # communication consent gate evaluates.
        call("POST", "/v1/consent/records", {
            "user_id": buyer_profile, "purposes": ["analytics"], "granted": True,
            "source": "seeded_provider_journey_helpdesk", "mode": "opt_in",
            "idempotency_key": "seed-provider-consent-helpdesk",
        })
        # The message carries the provider's signed roster for the ticket
        # thread on the connection's selected account: the requester bound to
        # the buyer is its one participant (support360 participants).
        from governance.security.integration_security import sign_payload

        comms_secret = call("POST", "/v1/comms/webhook-secret")["data"]["webhook_secret"]

        def roster_evidence(ref: str) -> dict:
            return {"id": ref, "type": "event", "source": HELPDESK,
                    "observedAt": "2026-11-22T11:00:30+00:00"}

        message_body = json.dumps({"provider": HELPDESK, "events": [{
            "event_type": "message_received_observed", "external_id": "ticket-msg-1",
            "occurred_at": "2026-11-22T11:00:30Z",
            "properties": {**helpdesk, "message_category": "support", "channel": "message",
                           "source_connector_id": products_connection,
                           "support_case_id": SUPPORT_CASE,
                           "external_thread_id": HELPDESK_THREAD,
                           "external_message_id": "ticket-msg-1"},
            "participant_roster": {
                "conversation_id": HELPDESK_THREAD, "provider_account_id": ACCOUNT_ID,
                "completeness_state": "complete", "expected_binding_count": 1,
                "completeness_evidence_refs": [roster_evidence("ticket-roster-snapshot-1")],
                "bindings": [{
                    "binding_id": "ticket-binding-requester-1",
                    "source_identity": {"provider_profile_id": HELPDESK_REQUESTER},
                    "role": "actor", "valid_from": "2026-11-22T11:00:00+00:00",
                    "evidence_refs": [roster_evidence("ticket-roster-role-1")],
                }],
            },
        }]}).encode()
        signed_message = client.request("POST", "/v1/comms/webhook", content=message_body, headers={
            **sign_payload(comms_secret, message_body), "Content-Type": "application/json"})
        steps.append({"step": "POST /v1/comms/webhook (signed)", "status": signed_message.status_code})
        if signed_message.status_code >= 300:
            raise SystemExit(json.dumps({"failed_step": "POST /v1/comms/webhook (signed)",
                                         "body": signed_message.text[:500], "steps": steps}))
        call("POST", "/v1/support/cases/callbacks/ingest", {
            "connection_id": products_connection, "case_id": case_id, "source_callback_id": "cb-1",
            "source_event_id": "ticket-evt-3", "event_type": "support_callback_scheduled",
            "occurred_at": "2026-11-22T11:02:00Z", "scheduled_for": "2026-11-22T12:00:00Z"})
        call("POST", "/v1/support/cases/callbacks/ingest", {
            "connection_id": products_connection, "case_id": case_id, "source_callback_id": "cb-1",
            "source_event_id": "ticket-evt-4", "event_type": "support_callback_completed",
            "occurred_at": "2026-11-22T12:00:00Z"})
        # The tenant adopts the provider's first-response SLA policy for this
        # case, then the provider reports the timer starting and being met:
        # exact policy-bound timer events (support360 sla).
        call("POST", f"/v1/support/cases/{case_id}/sla/contracts", {
            "connection_id": products_connection, "source_sla_id": "sla-1",
            "source_policy_id": "policy-frt", "source_policy_version": "v1",
            "timer_kind": "first_response", "target_duration_seconds": 3600})
        for event_id, event_type, timer_state, at in (
            ("sla-evt-1", "support_sla_timer_started", "running", "2026-11-22T11:00:00Z"),
            ("sla-evt-2", "support_sla_timer_stopped", "stopped", "2026-11-22T11:01:00Z"),
            ("sla-evt-3", "support_sla_timer_met", "met", "2026-11-22T11:01:00Z"),
        ):
            call("POST", f"/v1/support/cases/{case_id}/sla/ingest", {
                "connection_id": products_connection, "event": {
                    "case_id": case_id, "source_sla_id": "sla-1",
                    "source_revision_id": f"sla-1-{event_id}", "source_event_id": event_id,
                    "event_type": event_type, "timer_kind": "first_response",
                    "source_policy_id": "policy-frt", "source_policy_version": "v1",
                    "source_timer_state": timer_state, "target_duration_seconds": 3600,
                    "source_observed_at": at, "effective_at": at}})
        # The provider links the ticket to the buyer's compiled journey: an
        # exact source-reported link to a current canonical journey
        # (support360 journey_links).
        from seeded_profile_journey import _compiled_journey_id

        link_diagnostics: dict = {}
        linked_journey = _compiled_journey_id(client, USER, link_diagnostics)
        if linked_journey:
            call("POST", f"/v1/support/cases/{case_id}/journey-links/ingest", {
                "connection_id": products_connection, "event": {
                    "case_id": case_id, "source_link_id": "link-1",
                    "source_revision_id": "link-1-r1", "source_event_id": "link-evt-1",
                    "journey_id": linked_journey, "event_type": "support_case_journey_linked",
                    "source_observed_at": "2026-11-22T11:03:00Z",
                    "effective_at": "2026-11-22T11:03:00Z"}})
        # The provider escalates the ticket before resolving it: an observed
        # operational Risk360 signal on the exact case (support360 risk).
        call("POST", "/v1/support/cases/ingest", {
            "connection_id": products_connection, "source_case_id": SUPPORT_CASE,
            "source_event_id": "ticket-evt-4b", "event_type": "support_case_escalated",
            "occurred_at": "2026-11-22T12:02:00Z"})
        call("POST", "/v1/support/cases/ingest", {
            "connection_id": products_connection, "source_case_id": SUPPORT_CASE,
            "source_event_id": "ticket-evt-5", "event_type": "support_case_resolved",
            "occurred_at": "2026-11-22T12:05:00Z"})
        frame = call("POST", "/v1/experience360/frames",
                     {"surfaceId": "support360", "subject": {"kind": "support_case", "id": case_id}})
        frames["support360"] = [
            {"id": slot["id"], "state": slot["state"],
             "reasonCodes": slot.get("reasonCodes", []),
             "evidenceRefs": len(slot.get("evidenceRefs") or [])}
            for slot in frame["slots"]
        ]
        stores = {
            name: len(repos._IN_MEMORY_STORES.get(name, {}))
            for name in ("bronze_provider_records", "rights_decisions", "bronze_sdk_events",
                         "event_outbox", "provider_accounts", "source_ingestion_outcomes",
                         "source_reliability_evaluations")
        }
        # A signed-in tenant user declares purchase intent for the synced
        # kettle: the explicit declaration authority (commerce360 intent),
        # mounted by IG_COMMERCE_LAYER (on in staging).
        call("POST", "/v1/commerce/intents", {
            "idempotency_key": "seed-provider-kettle-intent-1",
            "subject_kind": "product", "subject_id": CATALOG_PROVIDER_PRODUCT_ID,
            "intent_kind": "purchase",
        })
        buyer = _seed_social_contagion(call, client)
        # social360:origin reads from the friend-of-friend, where the observed
        # FOLLOWS paths start (the buyer only has inbound follows).
        # The provider bridge recorded every rights-admitted record's ingestion
        # outcome against its source; the source with the most outcomes is
        # the one the frame reads (risk360 source_trust).
        outcome_counts: dict[str, int] = {}
        for row in repos._IN_MEMORY_STORES.get("source_ingestion_outcomes", {}).values():
            data = row.get("data", row) if isinstance(row, dict) else {}
            if isinstance(data, dict) and data.get("source_id"):
                outcome_counts[data["source_id"]] = outcome_counts.get(data["source_id"], 0) + 1
        trusted_source = max(sorted(outcome_counts), key=lambda key: outcome_counts[key]) if outcome_counts else None
        source_reads = (("risk360:source", "source", trusted_source),) if trusted_source else ()
        for surface, kind, subject_id in source_reads + (("social360", "entity", buyer), ("risk360", "entity", buyer),
                                          ("social360:origin", "entity", FRIEND_OF_FRIEND),
                                          ("account360", "entity", ORGANIZATION),
                                          ("commerce360", "entity", ORGANIZATION),
                                          ("commerce360:product", "product", PRODUCT_ID),
                                          ("commerce360:providerproduct", "product", CATALOG_PROVIDER_PRODUCT_ID)):
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface.split(":")[0], "subject": {"kind": kind, "id": subject_id}})
            frames[surface] = [
                {"id": slot["id"], "state": slot["state"],
                 "reasonCodes": slot.get("reasonCodes", []),
                 "evidenceRefs": len(slot.get("evidenceRefs") or [])}
                for slot in frame["slots"]
            ]
    return {
        "steps": steps,
        "accounts": accounts,
        "source_grant_id": selected.get("source_grant_id"),
        "webhook": delivery.json().get("data"),
        "source_outcomes": sorted(
            (data.get("source_id"), data.get("outcome"), data.get("event_id"))
            for row in repos._IN_MEMORY_STORES.get("source_ingestion_outcomes", {}).values()
            for data in [row.get("data", row) if isinstance(row, dict) else {}]
            if isinstance(data, dict)
        ),
        "trusted_source": trusted_source,
        "outbox": [{"status": row.get("status"),
                    "event_type": (row.get("payload") or {}).get("event_type")} for row in outbox],
        "stores": stores,
        "sdk_accepted": sdk_batch.get("accepted"),
        "chargeback_accepted": chargeback.get("accepted"),
        "sdk_rejected": [e for e in sdk_batch.get("events", []) if e.get("status") != "accepted"],
        "revenue": revenue,
        "catalog_product": (
            {"source_provider": catalog_product.source_provider, "title": catalog_product.title}
            if catalog_product else None
        ),
        "product_sync": product_sync,
        "provider_product": (
            {"source_provider": provider_product.source_provider, "title": provider_product.title}
            if provider_product else None
        ),
        "frames": frames,
    }


if __name__ == "__main__":
    _apply_flags()
    # Journey rebuilds are debounced per identity (30 s by default); a short
    # window lets the support ticket link to the buyer's compiled journey.
    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
