"""Writers for the Commerce 360 product/offer catalog.

Providers are authoritative; the SDK only fills gaps.

* :func:`record_provider_product_event` turns a provider
  ``commerce.product.updated`` delivery (a canonical AetherEvent that already
  passed provider ingress, source-rights admission and the outbox) into an
  immutable product revision plus one offer revision per variant, keyed by the
  provider's event revision so a replay is idempotent. Provider product and
  offer IDs are qualified ``{provider}:{account}:{native_id}`` so the same
  native ID from two providers (or two shops) never collides; the native ID
  and account are kept on the record. A delivery is a snapshot of the
  product, so offers missing from it are retired (unless the provider marked
  the variant list incomplete, ``variants_complete: false``), and a retired
  product's offers are all written retired.
* :func:`fill_catalog_gap_from_sdk` turns an SDK ``product_viewed`` event into
  a ``source_provider="sdk"`` product revision only when the catalog has no
  entry for that product (neither the SDK's ID nor a provider product with
  that native ID), so SDK data never competes with a provider record.
* Readers rank any provider revision above SDK revisions
  (``product_offer_catalog``), so a later SDK revision cannot displace one.
"""

from __future__ import annotations

from typing import Any, Optional

from graph.operational_intelligence.models import EvidenceRef
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.commerce.catalog_sources")

SDK_SOURCE_PROVIDER = "sdk"
PROVIDER_PRODUCT_EVENT_TYPES = frozenset({"commerce.product.updated"})
_LIFECYCLE = {"active": "active", "draft": "draft", "archived": "retired", "retired": "retired"}


def is_provider_product_event(payload: dict[str, Any]) -> bool:
    return payload.get("event_type") in PROVIDER_PRODUCT_EVENT_TYPES


def qualified_catalog_id(provider: str, account_id: str, native_id: str) -> str:
    """Canonical provider catalog key: ``{provider}:{account}:{native_id}``."""
    return f"{provider}:{account_id or 'default'}:{native_id}"


def _text(value: Any, limit: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or any(ord(char) < 32 for char in text):
        return None
    return text[:limit]


async def record_provider_product_event(payload: dict[str, Any]) -> int:
    """Write one provider product delivery; returns revisions written."""
    from value.commerce.product_offer_catalog import (
        CommerceOfferRecord,
        CommerceProductOfferCatalogRepository,
        CommerceProductRecord,
    )

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    tenant_id = _text(payload.get("tenant_id"), 128)
    provider = _text(payload.get("provider"), 96)
    account_id = _text(payload.get("account_id"), 96) or "default"
    source_record_id = _text(payload.get("source_record_id"), 512)
    native_product_id = _text(str(data.get("product_id") or ""), 120)
    title = _text(data.get("title"), 256)
    revision = _text(payload.get("event_revision_id") or payload.get("event_id"), 400)
    observed_at = payload.get("observed_at") or payload.get("occurred_at")
    if not all((tenant_id, provider, source_record_id, native_product_id, title, revision, observed_at)):
        metrics.increment("commerce_catalog_provider_product_skipped_total")
        return 0
    product_id = qualified_catalog_id(provider, account_id, native_product_id)
    lifecycle = _LIFECYCLE.get(str(data.get("status") or "active").lower(), "active")
    evidence = [EvidenceRef(id=source_record_id, type="event", source=provider)]
    repo = CommerceProductOfferCatalogRepository()
    await repo.record_product(
        CommerceProductRecord(
            tenant_id=tenant_id, product_id=product_id, title=title,
            description=_text(data.get("description"), 2048), lifecycle_state=lifecycle,
            observed_at=observed_at, source_provider=provider,
            source_record_id=source_record_id, source_revision_id=revision,
            evidence_refs=evidence, native_id=native_product_id, source_account_id=account_id,
        )
    )
    written = 1
    seen: set[str] = set()
    for variant in data.get("variants") or []:
        if not isinstance(variant, dict):
            continue
        native_offer_id = _text(str(variant.get("variant_id") or ""), 120)
        if not native_offer_id:
            continue
        offer_id = qualified_catalog_id(provider, account_id, native_offer_id)
        if offer_id in seen:
            continue
        seen.add(offer_id)
        await repo.record_offer(
            CommerceOfferRecord(
                tenant_id=tenant_id, offer_id=offer_id, product_id=product_id,
                title=_text(variant.get("title"), 256) or title, lifecycle_state=lifecycle,
                observed_at=observed_at, source_provider=provider,
                source_record_id=source_record_id, source_revision_id=f"{revision}:{offer_id}",
                evidence_refs=evidence, native_id=native_offer_id, source_account_id=account_id,
            )
        )
        written += 1
    if data.get("variants_complete") is False:
        return written
    written += await _retire_missing_offers(
        repo, tenant_id=tenant_id, product_id=product_id, provider=provider,
        keep=seen, revision=revision, observed_at=observed_at,
        source_record_id=source_record_id, evidence=evidence,
    )
    return written


async def _retire_missing_offers(
    repo: Any,
    *,
    tenant_id: str,
    product_id: str,
    provider: str,
    keep: set[str],
    revision: str,
    observed_at: Any,
    source_record_id: str,
    evidence: list[EvidenceRef],
) -> int:
    """Retire this provider's live offers that the snapshot no longer lists."""
    from value.commerce.product_offer_catalog import CommerceOfferRecord

    retired = 0
    offers, _truncated = await repo.list_offers_for_product(tenant_id, product_id, limit=1001)
    for offer in offers:
        if offer.offer_id in keep or offer.source_provider != provider:
            continue
        if offer.lifecycle_state in ("retired", "expired"):
            continue
        await repo.record_offer(
            CommerceOfferRecord(
                tenant_id=tenant_id, offer_id=offer.offer_id, product_id=product_id,
                title=offer.title, description=offer.description, lifecycle_state="retired",
                observed_at=observed_at, source_provider=provider,
                source_record_id=source_record_id,
                source_revision_id=f"{revision}:{offer.offer_id}:retired",
                evidence_refs=evidence, native_id=offer.native_id,
                source_account_id=offer.source_account_id,
            )
        )
        retired += 1
    if retired:
        metrics.increment("commerce_catalog_offers_retired_total", value=retired)
    return retired


async def fill_catalog_gap_from_sdk(envelope: dict[str, Any]) -> bool:
    """Write an SDK product revision only when the product is not catalogued."""
    from value.commerce.product_offer_catalog import (
        CommerceProductOfferCatalogRepository,
        CommerceProductRecord,
    )

    if envelope.get("type") != "product_viewed":
        return False
    props = envelope.get("properties") if isinstance(envelope.get("properties"), dict) else {}
    context = envelope.get("context") if isinstance(envelope.get("context"), dict) else {}
    tenant_id = _text(context.get("tenantId") or envelope.get("tenantId"), 128)
    product_id = _text(str(props.get("productId") or props.get("product_id") or ""), 256)
    title = _text(props.get("name") or props.get("title"), 256)
    message_id = _text(envelope.get("messageId"), 512)
    observed_at = envelope.get("timestamp")
    if not all((tenant_id, product_id, title, message_id, observed_at)):
        return False
    repo = CommerceProductOfferCatalogRepository()
    if await repo.get_product(tenant_id, product_id) is not None:
        return False
    # A provider owns this product under its qualified ID; the SDK reports the
    # storefront's native ID, so match on that too.
    if await repo.find_provider_products_by_native_id(tenant_id, product_id, limit=1):
        return False
    await repo.record_product(
        CommerceProductRecord(
            tenant_id=tenant_id, product_id=product_id, title=title,
            lifecycle_state="active", observed_at=observed_at,
            source_provider=SDK_SOURCE_PROVIDER, source_record_id=message_id,
            source_revision_id=f"sdk:{product_id}",
            evidence_refs=[EvidenceRef(id=message_id, type="event", source=SDK_SOURCE_PROVIDER)],
        )
    )
    return True
