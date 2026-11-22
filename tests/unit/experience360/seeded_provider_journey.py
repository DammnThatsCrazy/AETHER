"""Seeded provider-connector journey, driven only through public routes.

Run as a script (``python seeded_provider_journey.py``). It boots ``main.app``
with the staging release flag set plus the provider flags staging lists as
``credential_gated`` (on once a tenant's provider credentials exist), on local
in-memory storage, then walks a commerce tenant's journey:

1. sign in (loopback development session) on a plan that includes the runtime;
2. declare the shop owner's organization entity;
3. connect Shopify (``POST /v1/provider-connections``), store its REST and
   webhook credentials, discover and select the shop account (which provisions
   the shop's organization_system source grant);
4. deliver a Shopify-signed ``orders/create`` webhook from a recorded order
   (``services/api/tests/fixtures/provider_payloads/shopify_orders.json``) to
   ``POST /v1/provider-webhooks/{identity_key}``;
5. read Account 360 and Commerce 360 frames over HTTP.

Provider-side replay: Shopify's authenticated ``/shop.json`` lookup (required
before a shop can be selected) is answered from a recorded response installed
at the account adapter's ``_http_client`` seam. Any other outbound request is
refused, so the journey never reaches the network. Everything on Aether's side
(routing, route policy, credentials, rights admission, webhook verification,
normalization, Bronze, outbox, ledgers, frames) runs unchanged.

It prints one JSON document; ``test_seeded_provider_journey.py`` asserts on it.
The plan assignment is the only write that bypasses a route: plan tiers are
set by billing or an operator, not by the tenant.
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

ROOT = Path(__file__).resolve().parents[3]
TENANT = "local-development"
SHOP = "seed-shop.myshopify.com"
SHOP_ID = 71000000001
WEBHOOK_SECRET = "seed-webhook-secret"
DELIVERY_ID = "seed-delivery-0001"
ORGANIZATION = "seed-org-1"
IDENTITY_KEY = "shopify.admin.orders_read"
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


def _install_recorded_shopify() -> None:
    import httpx

    from connectors.providers.shopify import account as shopify_account

    def recorded(request: httpx.Request) -> httpx.Response:
        if request.url.host == SHOP and request.url.path.endswith("/shop.json"):
            return httpx.Response(
                200, json={"shop": {"id": SHOP_ID, "name": "Seed Shop", "currency": "USD"}}
            )
        raise RuntimeError(f"no recorded provider response for {request.url}")

    shopify_account._http_client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(recorded)
    )


def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    import repositories.repos as repos
    from repositories.repos import AdminRepository
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

    order = json.loads(
        (ROOT / "services/api/tests/fixtures/provider_payloads/shopify_orders.json").read_text()
    )["orders"][0]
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
            "provider_identity": IDENTITY_KEY, "display_name": "Seed shop",
            "config": {"shop_domain": SHOP, "orders_api": "rest_webhook",
                       "source_account_realm": "test"},
        })["data"]
        connection_id = connection["connection_id"]
        call("POST", f"/v1/provider-connections/{connection_id}/credentials", {
            "type": "multi", "credentials": {
                "api_key": {"type": "api_key", "api_key": "seed-key"},
                "password": {"type": "api_key", "api_key": "seed-pass"},
                "webhook_secret": {"type": "api_key", "api_key": WEBHOOK_SECRET},
            },
        })
        accounts = call("GET", f"/v1/provider-connections/{connection_id}/accounts")["data"]["items"]
        selected = call("POST", f"/v1/provider-connections/{connection_id}/accounts/select",
                        {"account_id": f"shop:{SHOP}"})["data"]

        body = json.dumps(order).encode()
        signature = base64.b64encode(
            hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).digest()
        ).decode()
        delivery = client.post(
            f"/v1/provider-webhooks/{IDENTITY_KEY}", content=body,
            headers={
                "X-Aether-Tenant-ID": TENANT, "X-Shopify-Hmac-SHA256": signature,
                "X-Shopify-Shop-Domain": SHOP, "X-Shopify-Topic": "orders/create",
                "X-Shopify-Webhook-Id": DELIVERY_ID, "Content-Type": "application/json",
            },
        )
        steps.append({"step": f"POST /v1/provider-webhooks/{IDENTITY_KEY}",
                      "status": delivery.status_code})
        if delivery.status_code >= 300:
            raise SystemExit(json.dumps({"failed_step": "webhook", "status": delivery.status_code,
                                         "body": delivery.text[:500], "steps": steps}))

        # The outbox relay publishes asynchronously.
        deadline = time.monotonic() + 20
        outbox: list[dict] = []
        while time.monotonic() < deadline:
            outbox = list(repos._IN_MEMORY_STORES.get("event_outbox", {}).values())
            if outbox and all(row.get("status") == "published" for row in outbox):
                break
            time.sleep(0.25)

        ledger = client.portal.call(lambda: CommerceOrderPaymentLedger().list_for_tenant(TENANT))
        stores = {
            name: len(repos._IN_MEMORY_STORES.get(name, {}))
            for name in ("bronze_provider_records", "rights_decisions", "bronze_sdk_events",
                         "event_outbox", "provider_accounts")
        }
        for surface, kind, subject_id in (("account360", "entity", ORGANIZATION),
                                          ("commerce360", "entity", ORGANIZATION)):
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject_id}})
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
        "ledger_refs": sorted(str(row.get("commerceOrderRef")) for row in ledger),
        "frames": frames,
    }


if __name__ == "__main__":
    _apply_flags()
    logging.disable(logging.WARNING)
    _install_recorded_shopify()
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))
