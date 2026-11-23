"""Shopify products for the Commerce 360 catalog (``shopify.admin.products_read``).

GraphQL Admin API only, with the two GraphQL credential profiles the orders
capability uses: ``graphql`` (a stored ``shop_access_token``) and
``graphql_app`` (the app's client pair minting short-lived tokens, see
``app_token``). The mode lives in the ``admin_api`` config field.

The connection test and account discovery prove the shop identity (immutable
Shop GID) and the ``read_products`` scope. The pull pages products by
``updatedAt`` ascending from a lower bound (inclusive, so a same-instant update
is never skipped; the snapshot checksum is the revision key, so a re-read is
idempotent). Each record is one product with its variants and the shop
currency; the normalizer emits ``commerce.product.updated`` in the shape
``value.commerce.catalog_sources`` writes. Products and variants are keyed by
their numeric ids (``legacyResourceId``), the ids storefront events carry.
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from typing import Any, Optional

from shared.integration_contracts.acquisition import AcquisitionContext, ProviderAccount
from shared.integration_contracts.events import (
    AetherEvent,
    RawProviderRecord,
    ReadBatch,
    compute_checksum,
    make_raw_record,
)
from shared.integration_contracts.normalization import NormalizationResult
from shared.integration_contracts.results import AdapterResult, AdapterStatus

from connectors.providers.shopify.app_token import (
    GRAPHQL_APP_MODE,
    GRAPHQL_MODES,
    AdminTokenUnavailable,
    credential_present,
    resolve_admin_token,
)
from connectors.providers.shopify.auth import (
    _credential_dict,
    _raw_shop_domain,
    _shop_domain,
    _source_account_realm,
)
from connectors.providers.shopify import graphql_pull as _gql

STREAM_ID = "products"
MODE_FIELD = "admin_api"
PAYLOAD_SCHEMA_VERSION = "shopify-product-gql-2026-07"
NORMALIZER_VERSION = "1"
_DEFAULT_PAGE = 25
_PROBE = "query AetherProductsProbe { shop { id name currencyCode } currentAppInstallation { accessScopes { handle } } }"
_PRODUCTS_QUERY = """
query AetherProducts($first: Int!, $after: String, $search: String) {
  shop { currencyCode }
  products(first: $first, after: $after, query: $search, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id legacyResourceId title descriptionHtml status updatedAt createdAt vendor productType handle
      variants(first: 100) {
        pageInfo { hasNextPage endCursor }
        nodes { id legacyResourceId title sku price availableForSale }
      }
    }
  }
}
"""
# A product's remaining variants beyond the first page, so a snapshot is never
# persisted with offers silently missing.
_VARIANTS_QUERY = """
query AetherProductVariants($id: ID!, $after: String) {
  product(id: $id) {
    variants(first: 100, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { id legacyResourceId title sku price availableForSale }
    }
  }
}
"""
_MAX_VARIANT_PAGES = 20


async def _complete_variants(context: AcquisitionContext, node: dict[str, Any]) -> None:
    """Fetch every variant page of ``node`` into it (bounded), in place.

    A product with more variants than one page would otherwise be persisted as
    a complete snapshot missing the rest of its offers. Past the page budget
    the snapshot is marked ``variants_incomplete`` rather than passed as whole.
    """
    variants = node.get("variants") if isinstance(node.get("variants"), dict) else {}
    info = variants.get("pageInfo") or {}
    collected = list(variants.get("nodes") or [])
    pages = 0
    while info.get("hasNextPage") and info.get("endCursor"):
        if pages >= _MAX_VARIANT_PAGES:
            node["variants_incomplete"] = True
            break
        body = await _call(context, _VARIANTS_QUERY, {"id": node["id"], "after": info["endCursor"]})
        page = (((body.get("data") or {}).get("product") or {}).get("variants") or {})
        collected.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        pages += 1
    # pageInfo is request plumbing, not product state: keep the snapshot (and
    # its checksum) stable across reads.
    node["variants"] = {"nodes": collected}


def _mode(context: AcquisitionContext) -> str:
    return str(context.config.get(MODE_FIELD) or "graphql").strip().lower()


def _failure(status: AdapterStatus, code: str) -> AdapterResult[Any]:
    return AdapterResult(
        success=False, status=status, error_code=code,
        retryable=status in (AdapterStatus.RETRYABLE_ERROR, AdapterStatus.RATE_LIMITED),
        data={"detail": code.replace("_", " ")},
    )


def _structural(context: AcquisitionContext) -> Optional[AdapterResult[Any]]:
    mode = _mode(context)
    if mode not in GRAPHQL_MODES:
        return _failure(AdapterStatus.PERMANENT_ERROR, "admin_api_invalid")
    if not _source_account_realm(context):
        return _failure(AdapterStatus.PERMANENT_ERROR, "source_account_realm_invalid")
    if not credential_present(mode, _credential_dict(context)):
        fields = "client_id, client_secret" if mode == GRAPHQL_APP_MODE else "shop_access_token"
        return AdapterResult(
            success=False, status=AdapterStatus.PERMANENT_ERROR,
            error_code="credential_missing_fields", retryable=False,
            data={"detail": f"missing credential fields: {fields}"},
        )
    if not _raw_shop_domain(context):
        return _failure(AdapterStatus.PERMANENT_ERROR, "shop_domain_missing")
    if not _shop_domain(context):
        return _failure(AdapterStatus.PERMANENT_ERROR, "shop_domain_invalid")
    return None


async def _call(context: AcquisitionContext, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    shop = _shop_domain(context)
    url = f"https://{shop}/admin/api/{_gql.GRAPHQL_API_VERSION}/graphql.json"
    async with _gql._http_client() as client:
        try:
            token = await resolve_admin_token(client, _mode(context), shop, _credential_dict(context))
        except AdminTokenUnavailable as exc:
            raise _gql._GraphQLFailure(exc.status, exc.code) from None
        return await _gql._post(client, url, token, query, variables)


async def _probe(context: AcquisitionContext) -> dict[str, Any]:
    body = await _call(context, _PROBE, {})
    data = body.get("data") or {}
    shop = data.get("shop")
    if not isinstance(shop, dict) or not _gql._SHOP_GID_RE.fullmatch(str(shop.get("id") or "")):
        raise _gql._GraphQLFailure(AdapterStatus.RETRYABLE_ERROR, "shop_identity_missing")
    installation = data.get("currentAppInstallation")
    scopes = installation.get("accessScopes") if isinstance(installation, dict) else None
    if not isinstance(scopes, list):
        raise _gql._GraphQLFailure(AdapterStatus.RETRYABLE_ERROR, "scope_evidence_missing")
    handles = {s.get("handle") for s in scopes if isinstance(s, dict)}
    if "read_products" not in handles and "write_products" not in handles:
        raise _gql._GraphQLFailure(AdapterStatus.PERMANENT_ERROR, "read_products_required")
    return shop


class ShopifyProductsAuthAdapter:
    async def validate_credentials(self, context: AcquisitionContext) -> AdapterResult[Any]:
        return _structural(context) or AdapterResult.ok({})

    async def test(self, context: AcquisitionContext) -> AdapterResult[Any]:
        failure = _structural(context)
        if failure is not None:
            return failure
        start = time.perf_counter()
        try:
            await _probe(context)
        except _gql._GraphQLFailure as exc:
            return _failure(exc.status, exc.code)
        return AdapterResult.ok(
            {"detail": "shop reachable; products readable", "status": "ok",
             "source_account_realm": _source_account_realm(context)},
            latency_ms=(time.perf_counter() - start) * 1000.0,
        )


class ShopifyProductsAccountAdapter:
    async def discover_accounts(self, context: AcquisitionContext) -> AdapterResult[list[ProviderAccount]]:
        failure = _structural(context)
        if failure is not None:
            return failure
        try:
            shop = await _probe(context)
        except _gql._GraphQLFailure as exc:
            return _failure(exc.status, exc.code)
        domain = _shop_domain(context)
        return AdapterResult.ok([
            ProviderAccount(
                account_id=f"shop:{domain}", display_name=str(shop.get("name") or domain),
                external_id=shop["id"], currency=shop.get("currencyCode"),
                metadata={"shop_domain": domain, "shop_gid": shop["id"],
                          "source_account_realm": _source_account_realm(context)},
            )
        ])

    async def select_account(self, context: AcquisitionContext, *, account_id: str) -> AdapterResult[Any]:
        if account_id == f"shop:{_shop_domain(context)}" and _shop_domain(context):
            return AdapterResult.ok({"account_id": account_id})
        return _failure(AdapterStatus.PERMANENT_ERROR, "account_mismatch")


def _encode(state: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, sort_keys=True).encode()).decode()


def _decode(cursor: str, context: AcquisitionContext, shop: str) -> dict[str, Any]:
    try:
        state = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise _gql._GraphQLFailure(AdapterStatus.PERMANENT_ERROR, "cursor_invalid") from exc
    if (
        not isinstance(state, dict) or state.get("v") != 1 or state.get("stream") != STREAM_ID
        or state.get("connection") != context.connection_id or state.get("shop") != shop
    ):
        raise _gql._GraphQLFailure(AdapterStatus.PERMANENT_ERROR, "cursor_invalid")
    return state


class ShopifyProductsPullAdapter:
    def __init__(self, *, provider_identity: str) -> None:
        self.provider_identity = provider_identity

    async def initial_backfill(self, context: AcquisitionContext) -> AdapterResult[ReadBatch]:
        return await self.fetch(context, cursor=None)

    async def fetch(
        self, context: AcquisitionContext, *, cursor: Optional[str], limit: Optional[int] = None
    ) -> AdapterResult[ReadBatch]:
        if context.stream_id not in (None, STREAM_ID):
            return _failure(AdapterStatus.PERMANENT_ERROR, "stream_mismatch")
        failure = _structural(context)
        if failure is not None:
            return failure
        shop = _shop_domain(context)
        if context.account_id != f"shop:{shop}":
            return _failure(AdapterStatus.PERMANENT_ERROR, "account_mismatch")
        shop_gid = context.config.get("_verified_shop_gid")
        if not isinstance(shop_gid, str) or not _gql._SHOP_GID_RE.fullmatch(shop_gid):
            return _failure(AdapterStatus.PERMANENT_ERROR, "selected_shop_unverified")
        realm = _source_account_realm(context)
        page = max(1, min(int(limit or _DEFAULT_PAGE), 100))
        try:
            state = (
                _decode(cursor, context, shop) if cursor
                else {"v": 1, "stream": STREAM_ID, "connection": context.connection_id,
                      "shop": shop, "lower": None, "after": None, "max_seen": None}
            )
            search = f"updated_at:>='{state['lower']}'" if state.get("lower") else None
            body = await _call(context, _PRODUCTS_QUERY,
                               {"first": page, "after": state.get("after"), "search": search})
        except _gql._GraphQLFailure as exc:
            return _failure(exc.status, exc.code)
        data = body.get("data") or {}
        currency = (data.get("shop") or {}).get("currencyCode")
        products = (data.get("products") or {})
        nodes = [n for n in products.get("nodes") or [] if isinstance(n, dict) and n.get("legacyResourceId")]
        try:
            for node in nodes:
                await _complete_variants(context, node)
        except _gql._GraphQLFailure as exc:
            return _failure(exc.status, exc.code)
        max_seen = state.get("max_seen")
        records = []
        for node in nodes:
            updated = str(node.get("updatedAt") or "")
            max_seen = max(max_seen or updated, updated)
            payload = {"product": node, "shop_currency": currency}
            records.append(make_raw_record(
                provider_identity=self.provider_identity,
                provider_record_id=str(node["legacyResourceId"]),
                provider_record_type="product",
                source_account_key=shop_gid,
                source_account_realm=realm,
                source_object_type="product",
                source_object_id=str(node["id"]),
                source_revision_key=f"snapshot:{compute_checksum(payload)}",
                stream_id=STREAM_ID,
                provider_occurred_at=updated or None,
                payload=payload,
                payload_schema_version=PAYLOAD_SCHEMA_VERSION,
                schema_version="2",
                acquisition_mode="poll",
                account_id=context.account_id,
                connection_id=context.connection_id,
                tenant_id=context.tenant_id,
                cursor=cursor,
            ))
        info = products.get("pageInfo") or {}
        more = bool(info.get("hasNextPage")) and bool(nodes)
        if more:
            next_state = dict(state, after=info.get("endCursor"), max_seen=max_seen)
        else:
            next_state = dict(state, lower=max_seen or state.get("lower"), after=None, max_seen=None)
        return AdapterResult.ok(ReadBatch(records=records, next_cursor=_encode(next_state), has_more=more))


class ShopifyProductNormalizer:
    normalizer_version = NORMALIZER_VERSION

    def normalize(self, raw: RawProviderRecord) -> NormalizationResult:
        def drop(reason: str) -> NormalizationResult:
            return NormalizationResult(events=[], skipped=0, dropped=[f"{raw.record_id}:{reason}"],
                                       normalizer_version=NORMALIZER_VERSION)

        if raw.provider_record_type != "product":
            return drop(str(raw.provider_record_type))
        payload = raw.payload if isinstance(raw.payload, dict) else {}
        node = payload.get("product") if isinstance(payload.get("product"), dict) else {}
        title = str(node.get("title") or "").strip()
        if not node.get("legacyResourceId") or not title:
            return drop("unparseable:missing_id_or_title")
        status = str(node.get("status") or "ACTIVE").lower()
        currency = payload.get("shop_currency")
        variants = []
        for variant in (node.get("variants") or {}).get("nodes") or []:
            if not isinstance(variant, dict) or not variant.get("legacyResourceId"):
                continue
            variants.append({
                "variant_id": str(variant["legacyResourceId"]),
                "title": variant.get("title") if variant.get("title") not in (None, "Default Title") else title,
                "sku": variant.get("sku") or None,
                "price": variant.get("price"),
                "currency": currency,
                "available": bool(variant.get("availableForSale")),
            })
        data = {
            "product_id": str(node["legacyResourceId"]),
            "title": title,
            "description": node.get("descriptionHtml") or None,
            "status": status if status in ("active", "draft", "archived") else "active",
            "variants": variants,
            # A snapshot past the variant page budget lists only some variants;
            # the catalog must not retire the ones it could not read.
            "variants_complete": not node.get("variants_incomplete"),
            "provider": {"vendor": node.get("vendor"), "product_type": node.get("productType"),
                         "handle": node.get("handle"), "gid": node.get("id")},
        }
        event_type = "commerce.product.updated"
        return NormalizationResult(
            events=[AetherEvent(
                event_id=f"{raw.record_id}:{event_type}",
                event_type=event_type,
                event_family="commerce",
                tenant_id=raw.tenant_id,
                provider="shopify",
                provider_identity=raw.provider_identity,
                source_record_id=raw.record_id,
                occurred_at=raw.provider_occurred_at or raw.observed_at,
                observed_at=raw.observed_at,
                account_id=raw.account_id or "default",
                data=data,
                context={"acquisition_mode": raw.acquisition_mode, "connection_id": raw.connection_id,
                         "raw_provider_event_type": "product.snapshot", "raw_provider_payload": payload},
                schema_version="1",
            )],
            skipped=0, dropped=[], normalizer_version=NORMALIZER_VERSION,
        )


__all__ = [
    "MODE_FIELD",
    "STREAM_ID",
    "ShopifyProductNormalizer",
    "ShopifyProductsAccountAdapter",
    "ShopifyProductsAuthAdapter",
    "ShopifyProductsPullAdapter",
]
