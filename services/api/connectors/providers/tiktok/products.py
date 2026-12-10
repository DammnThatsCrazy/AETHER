"""TikTok Shop products for the Commerce 360 catalog (``tiktok.shop.products_read``).

POST ``{base}/product/202309/products/search`` (fixed allowlisted host), signed
exactly like the order search (``sign_request`` over the transmitted params,
per-request timestamp and nonce), paged by ``next_page_token`` and windowed by
``update_time_ge`` with the order pull's cursor scheme. ``has_more`` is true only
while TikTok returns a next page token, so a sync ends when the window is read.

The normalizer emits ``commerce.product.updated`` in the shape
``value.commerce.catalog_sources`` writes: one offer per SKU with its sale or
tax-exclusive price and whether any inventory remains. ``ACTIVATE`` is active;
``DRAFT``/``PENDING``/``FAILED`` are drafts; deactivated, frozen and deleted
products are archived.
"""

from __future__ import annotations

import secrets
import time as _time
import urllib.parse
from typing import Any, Optional

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.events import (
    AetherEvent,
    RawProviderRecord,
    ReadBatch,
    compute_checksum,
    make_raw_record,
)
from shared.integration_contracts.normalization import NormalizationResult
from shared.integration_contracts.results import AdapterResult, AdapterStatus, RateLimitInfo

from connectors.providers.tiktok import pull as _orders_pull
from connectors.providers.tiktok.auth import _base_url, _credential_dict, _safe_json, sign_request

STREAM_ID = "products"
NORMALIZER_VERSION = "1"
SEARCH_PATH = "/product/202309/products/search"
_STATUS = {
    "ACTIVATE": "active",
    "DRAFT": "draft", "PENDING": "draft", "FAILED": "draft",
    "SELLER_DEACTIVATED": "archived", "PLATFORM_DEACTIVATED": "archived",
    "FREEZE": "archived", "DELETED": "archived",
}


def _failure(status: AdapterStatus, code: str, detail: str, retry_after_ms: Optional[float] = None):
    return AdapterResult(
        success=False, status=status, error_code=code,
        retryable=status in (AdapterStatus.RETRYABLE_ERROR, AdapterStatus.RATE_LIMITED),
        rate_limit=RateLimitInfo(retry_after_ms=retry_after_ms) if retry_after_ms is not None else None,
        data={"detail": detail},
    )


class TikTokProductsPullAdapter:
    def __init__(self, *, provider_identity: str) -> None:
        self.provider_identity = provider_identity

    async def initial_backfill(self, context: AcquisitionContext) -> AdapterResult[ReadBatch]:
        return await self.fetch(context, cursor=None)

    async def fetch(
        self, context: AcquisitionContext, *, cursor: Optional[str], limit: Optional[int] = None
    ) -> AdapterResult[ReadBatch]:
        if context.stream_id not in (None, STREAM_ID):
            return _failure(AdapterStatus.PERMANENT_ERROR, "stream_mismatch", "not the products stream")
        cred = _credential_dict(context)
        missing = [n for n in ("app_key", "app_secret", "shop_id") if not str(cred.get(n) or "").strip()]
        if missing:
            return _failure(AdapterStatus.PERMANENT_ERROR, "credential_missing_fields",
                            f"missing credential fields: {', '.join(missing)}")
        base = _base_url(context)
        if not base:
            return _failure(AdapterStatus.PERMANENT_ERROR, "api_base_invalid",
                            "tiktok api base failed SSRF allowlist validation")
        body = _orders_pull._build_body(cursor, limit)
        params: dict[str, Any] = {"app_key": cred["app_key"], "shop_id": cred["shop_id"], "path": SEARCH_PATH}
        params.update(body)
        timestamp = int(_time.time())
        nonce = secrets.token_hex(8)
        transmitted = dict(params, timestamp=str(timestamp), nonce=nonce,
                           sign=sign_request(app_secret=cred["app_secret"], params=params,
                                             timestamp=timestamp, nonce=nonce))
        url = f"{base}{SEARCH_PATH}?" + urllib.parse.urlencode(transmitted)
        try:
            async with _orders_pull._http_client() as client:
                response = await client.post(url, json=body, headers={"Content-Type": "application/json",
                                                                       "Accept": "application/json"})
        except Exception as exc:  # noqa: BLE001 - classified, no exception text
            return _failure(AdapterStatus.RETRYABLE_ERROR, "connection_failed",
                            f"connection failed: {type(exc).__name__}")
        status = response.status_code
        if status == 429:
            return _failure(AdapterStatus.RATE_LIMITED, "rate_limited", "tiktok rate-limited (HTTP 429)",
                            _orders_pull._retry_after_ms(response.headers))
        if status in (401, 403):
            return _failure(AdapterStatus.UNAUTHORIZED, "unauthorized",
                            f"tiktok rejected the app credential (HTTP {status})")
        if 500 <= status < 600:
            return _failure(AdapterStatus.RETRYABLE_ERROR, f"http_{status}", f"tiktok returned HTTP {status}")
        if status != 200:
            return _failure(AdapterStatus.PERMANENT_ERROR, f"http_{status}", f"tiktok returned HTTP {status}")
        payload = _safe_json(response)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        products = [p for p in data.get("products") or [] if isinstance(p, dict) and p.get("id")]
        records = [
            make_raw_record(
                provider_identity=self.provider_identity,
                provider_record_id=str(product["id"]),
                provider_record_type="product",
                # Mutable snapshot: the shop keys the account and the snapshot
                # checksum is the revision, so an edit lands as a new Bronze
                # revision and an exact re-read stays idempotent.
                source_account_key=str(cred["shop_id"]),
                source_account_realm="live",
                source_object_type="product",
                source_object_id=str(product["id"]),
                source_revision_key=f"snapshot:{compute_checksum(product)}",
                schema_version="2",
                stream_id=STREAM_ID,
                provider_occurred_at=_orders_pull._occurred_at(product.get("update_time")) or None,
                payload=product,
                acquisition_mode="poll",
                account_id=context.account_id,
                connection_id=context.connection_id,
                tenant_id=context.tenant_id,
                cursor=cursor,
            )
            for product in products
        ]
        window, _ = _orders_pull._parse_cursor(cursor)
        next_cursor = _orders_pull._next_cursor(payload, products, window=window)
        return AdapterResult.ok(ReadBatch(records=records, next_cursor=next_cursor,
                                          has_more=bool(data.get("next_page_token"))))


def _sku_offer(sku: dict[str, Any], title: str) -> Optional[dict[str, Any]]:
    if not sku.get("id"):
        return None
    price = sku.get("price") if isinstance(sku.get("price"), dict) else {}
    amount = price.get("sale_price") or price.get("tax_exclusive_price")
    inventory = [i for i in sku.get("inventory") or [] if isinstance(i, dict)]
    stock = sum(int(i.get("quantity") or 0) for i in inventory) if inventory else None
    attributes = [
        str(a.get("value_name")) for a in sku.get("sales_attributes") or []
        if isinstance(a, dict) and a.get("value_name")
    ]
    return {
        "variant_id": str(sku["id"]),
        "title": f"{title} ({', '.join(attributes)})" if attributes else title,
        "sku": sku.get("seller_sku") or None,
        "price": str(amount) if amount not in (None, "") else None,
        "currency": price.get("currency"),
        "available": stock is None or stock > 0,
        "inventory_quantity": stock,
    }


class TikTokProductNormalizer:
    normalizer_version = NORMALIZER_VERSION

    def normalize(self, raw: RawProviderRecord) -> NormalizationResult:
        def drop(reason: str) -> NormalizationResult:
            return NormalizationResult(events=[], skipped=0, dropped=[f"{raw.record_id}:{reason}"],
                                       normalizer_version=NORMALIZER_VERSION)

        if raw.provider_record_type != "product":
            return drop(str(raw.provider_record_type))
        product = raw.payload if isinstance(raw.payload, dict) else {}
        title = str(product.get("title") or "").strip()
        if not product.get("id") or not title:
            return drop("unparseable:missing_id_or_title")
        status = _STATUS.get(str(product.get("status") or "ACTIVATE").upper())
        if status is None:
            return drop(f"known_unsupported_behavior:status:{product.get('status')}")
        variants = [v for v in (_sku_offer(s, title) for s in product.get("skus") or [] if isinstance(s, dict)) if v]
        data = {
            "product_id": str(product["id"]),
            "title": title,
            "description": product.get("description") or None,
            "status": status,
            "variants": variants,
            "provider": {"status": product.get("status"), "sales_regions": product.get("sales_regions")},
        }
        event_type = "commerce.product.updated"
        return NormalizationResult(
            events=[AetherEvent(
                event_id=f"{raw.record_id}:{event_type}", event_type=event_type, event_family="commerce",
                tenant_id=raw.tenant_id, provider="tiktok", provider_identity=raw.provider_identity,
                source_record_id=raw.record_id, occurred_at=raw.provider_occurred_at or raw.observed_at,
                observed_at=raw.observed_at, account_id=raw.account_id or "default", data=data,
                context={"acquisition_mode": raw.acquisition_mode, "connection_id": raw.connection_id,
                         "raw_provider_event_type": "product.snapshot", "raw_provider_payload": product},
                schema_version="1",
            )],
            skipped=0, dropped=[], normalizer_version=NORMALIZER_VERSION,
        )


__all__ = ["SEARCH_PATH", "STREAM_ID", "TikTokProductNormalizer", "TikTokProductsPullAdapter"]
