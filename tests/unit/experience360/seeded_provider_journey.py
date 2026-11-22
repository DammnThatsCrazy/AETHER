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
5. records storefront consent and sends the SDK ``product_viewed`` and
   ``order_completed`` (with the same ``commerceOrderRef``) through
   ``POST /v1/batch``;
6. reads Account 360 and Commerce 360 (organization entity and product).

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
USER = "seed-buyer-1"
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

        # The storefront's SDK reports the same order (owning the activity) and
        # a product view that fills the catalog gap for a product no provider owns.
        purposes = sorted({*CONSENT_PURPOSES, "commerce"})
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": purposes,
            "granted": True, "source": "seeded_provider_journey", "mode": "opt_in",
            "idempotency_key": "seed-consent-provider",
        })
        sdk_events = [
            ("product_viewed", "2026-11-22T10:00:00.000Z",
             {"productId": PRODUCT_ID, "name": "Seed Mug", "price": 50, "currency": "USD"}),
            ("order_completed", "2026-11-22T10:01:00.000Z",
             {"orderId": ORDER_ID, "revenue": 58.0, "currency": "USD",
              "commerceOrderRef": COMMERCE_ORDER_REF, "productId": PRODUCT_ID}),
        ]
        sdk_batch = call("POST", "/v1/batch", {
            "sentAt": "2026-11-22T10:01:30.000Z",
            "batch": [
                {"id": f"seed-provider-sdk-{index}", "type": kind, "timestamp": at,
                 "sessionId": "seed-provider-session", "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": properties,
                 "context": {**_context(index), "consent": {"purposes": purposes}}}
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
        stores = {
            name: len(repos._IN_MEMORY_STORES.get(name, {}))
            for name in ("bronze_provider_records", "rights_decisions", "bronze_sdk_events",
                         "event_outbox", "provider_accounts")
        }
        for surface, kind, subject_id in (("account360", "entity", ORGANIZATION),
                                          ("commerce360", "entity", ORGANIZATION),
                                          ("commerce360_product", "product", PRODUCT_ID)):
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface.split("_")[0], "subject": {"kind": kind, "id": subject_id}})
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
        "outbox": [{"status": row.get("status"),
                    "event_type": (row.get("payload") or {}).get("event_type")} for row in outbox],
        "stores": stores,
        "sdk_accepted": sdk_batch.get("accepted"),
        "sdk_rejected": [e for e in sdk_batch.get("events", []) if e.get("status") != "accepted"],
        "revenue": revenue,
        "catalog_product": (
            {"source_provider": catalog_product.source_provider, "title": catalog_product.title}
            if catalog_product else None
        ),
        "frames": frames,
    }


if __name__ == "__main__":
    _apply_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
