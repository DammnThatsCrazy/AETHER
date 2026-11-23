"""WooCommerce products for the Commerce 360 catalog (``woocommerce.admin.products_read``).

GET ``{base}/products`` (base = ``https://<site>/wp-json/wc/v3``, the SSRF-validated
host with the path pinned in code), paged with ``page``/``X-WP-TotalPages`` and
windowed by ``modified_after`` (the product's last modification, unlike the
creation-date ``after`` filter). A variable product's variations are read from
``{base}/products/{id}/variations`` so every record is a whole product snapshot.

Cursor: ``modified:<iso>`` / ``modified:<iso>:page:<n>`` / ``page:<n>``; the
last page of a window emits ``modified:<max date_modified_gmt>``.

The normalizer emits ``commerce.product.updated`` in the shape
``value.commerce.catalog_sources`` writes: a simple product is one offer, a
variable product one offer per variation. ``publish`` is active; ``draft``,
``pending`` and ``private`` are drafts; ``trash`` is archived.
"""

from __future__ import annotations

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
from shared.security.ssrf import UnsafeDestinationError

from connectors.providers.woocommerce.auth import (
    _base_url,
    _credential_dict,
    _destination_refused,
    _get,
    _json_items,
    _raw_site_url,
    _site_host,
)

STREAM_ID = "products"
NORMALIZER_VERSION = "1"
_MAX_PER_PAGE = 100
_MAX_VARIATIONS = 100
_STATUS = {"publish": "active", "draft": "draft", "pending": "draft", "private": "draft", "trash": "archived"}


_MAX_VARIATION_PAGES = 20


async def _all_variations(base: str, product_id: int, cred: dict[str, Any]) -> list[dict[str, Any]]:
    """Every variation of a variable product, following ``X-WP-TotalPages``.

    A product is persisted as a complete snapshot, so a truncated variation
    list would silently drop offers on every poll; past the page budget the
    read fails retryably instead of storing an incomplete snapshot.
    """
    variations: list[dict[str, Any]] = []
    page = 1
    while True:
        url = (f"{base}/products/{product_id}/variations?"
               + urllib.parse.urlencode({"per_page": str(_MAX_VARIATIONS), "page": str(page)}))
        response = await _fetch_json(url, cred)
        variations.extend(_json_items(response, "variations"))
        raw_pages = response.headers.get("X-WP-TotalPages")
        total = int(raw_pages) if raw_pages and raw_pages.isdigit() else 1
        if page >= total:
            return variations
        if page >= _MAX_VARIATION_PAGES:
            raise _fail(AdapterStatus.RETRYABLE_ERROR, "variations_page_budget_exceeded",
                        "too many variation pages to read one product snapshot")
        page += 1


class _Failure(Exception):
    def __init__(self, result: AdapterResult[Any]) -> None:
        super().__init__(result.error_code)
        self.result = result


def _fail(status: AdapterStatus, code: str, detail: str, retry_after_ms: Optional[float] = None) -> _Failure:
    return _Failure(AdapterResult(
        success=False, status=status, error_code=code,
        retryable=status in (AdapterStatus.RETRYABLE_ERROR, AdapterStatus.RATE_LIMITED),
        rate_limit=RateLimitInfo(retry_after_ms=retry_after_ms) if retry_after_ms is not None else None,
        data={"detail": detail},
    ))


def _parse_cursor(cursor: Optional[str]) -> tuple[Optional[str], int]:
    if not cursor:
        return None, 1
    if cursor.startswith("modified:"):
        head, _, page = cursor[len("modified:"):].partition(":page:")
        return head or None, int(page) if page.isdigit() else 1
    if cursor.startswith("page:"):
        page = cursor[len("page:"):]
        return None, int(page) if page.isdigit() else 1
    return None, 1


async def _fetch_json(url: str, cred: dict[str, Any]):
    try:
        response = await _get(url, cred)
    except UnsafeDestinationError as exc:
        raise _Failure(_destination_refused(exc)) from None
    except Exception as exc:  # noqa: BLE001 - classified, no exception text
        raise _fail(AdapterStatus.RETRYABLE_ERROR, "connection_failed",
                    f"connection failed: {type(exc).__name__}") from None
    status = response.status_code
    if status == 429:
        raw = response.headers.get("Retry-After")
        retry = float(raw) * 1000.0 if raw and raw.replace(".", "", 1).isdigit() else None
        raise _fail(AdapterStatus.RATE_LIMITED, "rate_limited", "woocommerce rate-limited (HTTP 429)", retry)
    if status in (401, 403):
        raise _fail(AdapterStatus.UNAUTHORIZED, "unauthorized",
                    f"woocommerce rejected the consumer credential (HTTP {status})")
    if 500 <= status < 600:
        raise _fail(AdapterStatus.RETRYABLE_ERROR, f"http_{status}", f"woocommerce returned HTTP {status}")
    if status != 200:
        raise _fail(AdapterStatus.PERMANENT_ERROR, f"http_{status}", f"woocommerce returned HTTP {status}")
    return response


class WooCommerceProductsPullAdapter:
    def __init__(self, *, provider_identity: str) -> None:
        self.provider_identity = provider_identity

    async def initial_backfill(self, context: AcquisitionContext) -> AdapterResult[ReadBatch]:
        return await self.fetch(context, cursor=None)

    async def fetch(
        self, context: AcquisitionContext, *, cursor: Optional[str], limit: Optional[int] = None
    ) -> AdapterResult[ReadBatch]:
        if context.stream_id not in (None, STREAM_ID):
            return _fail(AdapterStatus.PERMANENT_ERROR, "stream_mismatch", "not the products stream").result
        cred = _credential_dict(context)
        if not _raw_site_url(context):
            return _fail(AdapterStatus.PERMANENT_ERROR, "site_url_missing", "site_url is required for pull").result
        if not _site_host(context):
            return _fail(AdapterStatus.PERMANENT_ERROR, "site_url_invalid",
                         "site_url is not a valid public https host").result
        missing = [n for n in ("consumer_key", "consumer_secret") if not str(cred.get(n) or "").strip()]
        if missing:
            return _fail(AdapterStatus.PERMANENT_ERROR, "credential_missing_fields",
                         f"missing credential fields: {', '.join(missing)}").result
        base = _base_url(context)
        modified, page = _parse_cursor(cursor)
        params = {"per_page": str(max(1, min(int(limit or _MAX_PER_PAGE), _MAX_PER_PAGE))),
                  "orderby": "modified", "order": "asc"}
        if modified:
            params["modified_after"] = modified
        if page > 1:
            params["page"] = str(page)
        try:
            response = await _fetch_json(f"{base}/products?" + urllib.parse.urlencode(params), cred)
            products = [p for p in _json_items(response, "products") if p.get("id") is not None]
            records = []
            for product in products:
                variations: list[dict[str, Any]] = []
                if product.get("type") == "variable":
                    variations = await _all_variations(base, int(product["id"]), cred)
                payload = {"product": product, "variations": variations}
                records.append(make_raw_record(
                    provider_identity=self.provider_identity,
                    provider_record_id=str(product["id"]),
                    provider_record_type="product",
                    # A product is a mutable snapshot: the store host keys the
                    # account and the snapshot checksum is the revision, so a
                    # changed price or title lands as a new Bronze revision
                    # while an exact re-read stays idempotent. WooCommerce has
                    # no test mode, so the realm is live.
                    source_account_key=_site_host(context),
                    source_account_realm="live",
                    source_object_type="product",
                    source_object_id=str(product["id"]),
                    source_revision_key=f"snapshot:{compute_checksum(payload)}",
                    schema_version="2",
                    stream_id=STREAM_ID,
                    provider_occurred_at=product.get("date_modified_gmt") or product.get("date_modified"),
                    payload=payload,
                    acquisition_mode="poll",
                    account_id=context.account_id,
                    connection_id=context.connection_id,
                    tenant_id=context.tenant_id,
                    cursor=cursor,
                ))
        except _Failure as exc:
            return exc.result
        raw_pages = response.headers.get("X-WP-TotalPages")
        total_pages = int(raw_pages) if raw_pages and raw_pages.isdigit() else None
        if total_pages is not None and page < total_pages:
            next_cursor = f"modified:{modified}:page:{page + 1}" if modified else f"page:{page + 1}"
            more = True
        else:
            stamps = [str(p.get("date_modified_gmt") or p.get("date_modified") or "") for p in products]
            stamps = [s for s in stamps if s]
            next_cursor = f"modified:{max(stamps)}" if stamps else cursor
            more = False
        return AdapterResult.ok(ReadBatch(records=records, next_cursor=next_cursor, has_more=more))


def _offer(item: dict[str, Any], title: str, currency: Optional[str]) -> Optional[dict[str, Any]]:
    if item.get("id") is None:
        return None
    attributes = [
        str(a.get("option")) for a in item.get("attributes") or []
        if isinstance(a, dict) and a.get("option")
    ]
    return {
        "variant_id": str(item["id"]),
        "title": f"{title} ({', '.join(attributes)})" if attributes else title,
        "sku": item.get("sku") or None,
        "price": str(item.get("price")) if item.get("price") not in (None, "") else None,
        "currency": currency,
        "available": item.get("stock_status") == "instock" and item.get("purchasable", True) is not False,
    }


class WooCommerceProductNormalizer:
    normalizer_version = NORMALIZER_VERSION

    def normalize(self, raw: RawProviderRecord) -> NormalizationResult:
        def drop(reason: str) -> NormalizationResult:
            return NormalizationResult(events=[], skipped=0, dropped=[f"{raw.record_id}:{reason}"],
                                       normalizer_version=NORMALIZER_VERSION)

        if raw.provider_record_type != "product":
            return drop(str(raw.provider_record_type))
        payload = raw.payload if isinstance(raw.payload, dict) else {}
        product = payload.get("product") if isinstance(payload.get("product"), dict) else {}
        title = str(product.get("name") or "").strip()
        if product.get("id") is None or not title:
            return drop("unparseable:missing_id_or_name")
        status = _STATUS.get(str(product.get("status") or "publish"))
        if status is None:
            return drop(f"known_unsupported_behavior:status:{product.get('status')}")
        currency = payload.get("currency")
        items = payload.get("variations") if product.get("type") == "variable" else [product]
        variants = [v for v in (_offer(i, title, currency) for i in items or [] if isinstance(i, dict)) if v]
        data = {
            "product_id": str(product["id"]),
            "title": title,
            "description": product.get("short_description") or product.get("description") or None,
            "status": status,
            "variants": variants,
            "provider": {"type": product.get("type"), "permalink": product.get("permalink"),
                         "sku": product.get("sku") or None},
        }
        event_type = "commerce.product.updated"
        return NormalizationResult(
            events=[AetherEvent(
                event_id=f"{raw.record_id}:{event_type}", event_type=event_type, event_family="commerce",
                tenant_id=raw.tenant_id, provider="woocommerce", provider_identity=raw.provider_identity,
                source_record_id=raw.record_id, occurred_at=raw.provider_occurred_at or raw.observed_at,
                observed_at=raw.observed_at, account_id=raw.account_id or "default", data=data,
                context={"acquisition_mode": raw.acquisition_mode, "connection_id": raw.connection_id,
                         "raw_provider_event_type": "product.snapshot", "raw_provider_payload": payload},
                schema_version="1",
            )],
            skipped=0, dropped=[], normalizer_version=NORMALIZER_VERSION,
        )


__all__ = ["STREAM_ID", "WooCommerceProductNormalizer", "WooCommerceProductsPullAdapter"]
