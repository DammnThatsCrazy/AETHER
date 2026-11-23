#!/usr/bin/env python3
"""Record or check live certification evidence for provider plugins.

    python scripts/certify_provider_live.py record --provider stripe.api.charges_read
    python scripts/certify_provider_live.py check

``record`` runs the plugin's own adapters against the provider's sandbox with a
credential from the environment and writes the summary into
``config/provider_live_certification.json``. Nothing secret is written; see
``connectors.provider_runtime.certification.run_live_certification``.

Credentials (environment only, never arguments):

* ``stripe.api.charges_read`` and ``stripe.api.products_read``:
  ``STRIPE_SANDBOX_SECRET_KEY`` (an ``sk_test_`` or ``rk_test_`` key) and
  ``STRIPE_SANDBOX_ACCOUNT_ID``.
* ``shopify.admin.orders_read`` and ``shopify.admin.products_read``: ``SHOPIFY_SANDBOX_SHOP``,
  ``SHOPIFY_SANDBOX_CLIENT_ID`` and ``SHOPIFY_SANDBOX_CLIENT_SECRET``
  (``graphql_app`` profile).

``check`` exits non-zero when a registered plugin claims sandbox or live
readiness that the committed evidence does not support.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
os.environ.setdefault("AETHER_ENV", "local")


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is not set")
    return value


def _stripe():
    from connectors.providers.stripe_payments.plugin import StripeChargesPlugin
    from shared.credentials.types import ApiKeyCredential

    return dict(
        plugin=StripeChargesPlugin(),
        credential=ApiKeyCredential(api_key=_env("STRIPE_SANDBOX_SECRET_KEY")),
        config={"stripe_account_id": _env("STRIPE_SANDBOX_ACCOUNT_ID"), "source_account_realm": "test"},
        stream_id="charges",
        api_host="api.stripe.com",
        pull_config=lambda account: {"_verified_stripe_account_id": account.external_id},
    )


def _shopify():
    from connectors.providers.shopify.plugin import ShopifyOrdersPlugin
    from shared.credentials.types import ClientSecretCredential

    return dict(
        plugin=ShopifyOrdersPlugin(),
        credential=ClientSecretCredential(
            client_id=_env("SHOPIFY_SANDBOX_CLIENT_ID"),
            client_secret=_env("SHOPIFY_SANDBOX_CLIENT_SECRET"),
        ),
        config={
            "orders_api": "graphql_app",
            "shop_domain": _env("SHOPIFY_SANDBOX_SHOP"),
            "source_account_realm": "test",
        },
        stream_id="orders_app",
        api_host="myshopify.com",
        # read_orders covers the last 60 days; without read_all_orders the
        # adapter refuses an unbounded backfill, so record the recent window.
        pull_config=lambda account: {
            "_verified_shop_gid": account.external_id,
            "updated_since": _days_ago(30),
        },
    )


def _days_ago(days: int) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


def _stripe_products():
    from connectors.providers.stripe_payments.plugin import StripeProductsPlugin

    profile = _stripe()
    profile.update(plugin=StripeProductsPlugin(), stream_id="products")
    return profile


def _shopify_products():
    from connectors.providers.shopify.plugin import ShopifyProductsPlugin

    profile = _shopify()
    config = dict(profile["config"])
    config["admin_api"] = config.pop("orders_api")
    profile.update(
        plugin=ShopifyProductsPlugin(),
        config=config,
        stream_id="products",
        pull_config=lambda account: {"_verified_shop_gid": account.external_id},
    )
    return profile


PROFILES = {
    "stripe.api.charges_read": _stripe,
    "stripe.api.products_read": _stripe_products,
    "shopify.admin.orders_read": _shopify,
    "shopify.admin.products_read": _shopify_products,
}


async def _record(identities: list[str]) -> int:
    from connectors.provider_runtime.certification import run_live_certification
    from shared.integration_contracts.live_evidence import (
        EVIDENCE_PATH,
        SCHEMA_VERSION,
        load_evidence,
    )

    document = load_evidence()
    failed = 0
    for identity in identities:
        record = await run_live_certification(**PROFILES[identity]())
        status = "PASS" if record["passed"] else "FAIL"
        print(f"{status} {identity}")
        for check in record["checks"]:
            print(f"  {'ok ' if check['passed'] else 'FAIL'} {check['name']}: {check['detail']}")
        if record["passed"]:
            document["records"][identity] = record
        else:
            failed += 1
    document["schema_version"] = SCHEMA_VERSION
    document["records"] = dict(sorted(document["records"].items()))
    EVIDENCE_PATH.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 1 if failed else 0


def _check() -> int:
    from connectors.provider_runtime.registry import ProviderRegistry
    from shared.integration_contracts.live_evidence import evidence_problem

    registry = ProviderRegistry()
    registry.load_all()
    problems = []
    for plugin in registry.list():
        problem = evidence_problem(
            plugin.identity().key,
            str(getattr(plugin, "version", "")),
            plugin.manifest().readiness.state,
        )
        if problem:
            problems.append(f"{plugin.identity().key}: {problem}")
    for line in problems:
        print(f"FAIL {line}")
    if not problems:
        print(f"live evidence supports every sandbox/live readiness claim ({len(registry)} plugins)")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    record = sub.add_parser("record")
    record.add_argument("--provider", action="append", choices=sorted(PROFILES), required=True)
    sub.add_parser("check")
    args = parser.parse_args()
    if args.command == "record":
        return asyncio.run(_record(args.provider))
    return _check()


if __name__ == "__main__":
    raise SystemExit(main())
