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

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from graph.operational_intelligence.models import EvidenceRef
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.commerce.catalog_sources")

SDK_SOURCE_PROVIDER = "sdk"
PROVIDER_PRODUCT_EVENT_TYPES = frozenset({"commerce.product.updated"})
_LIFECYCLE = {"active": "active", "draft": "draft", "archived": "retired", "retired": "retired"}


def is_provider_product_event(payload: dict[str, Any]) -> bool:
    return payload.get("event_type") in PROVIDER_PRODUCT_EVENT_TYPES


#: Catalog ids and revision ids are bounded columns (256 / 512 characters).
_CATALOG_ID_LIMIT = 256
_REVISION_ID_LIMIT = 512


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def qualified_catalog_id(provider: str, account_id: str, native_id: str) -> str:
    """Canonical provider catalog key: ``{provider}:{account}:{native_id}``.

    The full account always takes part: when the key would exceed the catalog
    id limit, the account is replaced by a digest of the whole account rather
    than truncated, so two long accounts never collapse into one.
    """
    account = account_id or "default"
    key = f"{provider}:{account}:{native_id}"
    if len(key) <= _CATALOG_ID_LIMIT:
        return key
    return f"{provider}:acct-{_digest(account)}:{native_id}"


def _revision_id(*parts: str) -> str:
    joined = ":".join(parts)
    return joined if len(joined) <= _REVISION_ID_LIMIT else f"rev-{hashlib.sha256(joined.encode()).hexdigest()}"


def _instant(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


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
    account_id = _text(payload.get("account_id"), 256) or "default"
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
                source_record_id=source_record_id, source_revision_id=_revision_id(revision, offer_id),
                evidence_refs=evidence, native_id=native_offer_id, source_account_id=account_id,
                **_offer_commercial_terms(variant),
            )
        )
        written += 1
    if data.get("variants_complete") is False:
        return written
    written += await _retire_missing_offers(
        repo, tenant_id=tenant_id, product_id=product_id, provider=provider,
        account_id=account_id, keep=seen, revision=revision, observed_at=observed_at,
        title=title, source_record_id=source_record_id, evidence=evidence,
    )
    return written


def _offer_commercial_terms(variant: dict[str, Any]) -> dict[str, Any]:
    """The provider-reported price, availability and stock for one variant.

    Each term is kept only when the snapshot states it in a usable form; an
    unparseable price or a price without its currency is dropped rather than
    guessed, so a reader sees "not reported" instead of a wrong value.
    """
    from decimal import Decimal, InvalidOperation

    terms: dict[str, Any] = {}
    amount, currency = variant.get("price"), variant.get("currency")
    if amount not in (None, "") and isinstance(currency, str):
        try:
            parsed = Decimal(str(amount))
        except InvalidOperation:
            parsed = None
        code = currency.strip().upper()
        if (
            parsed is not None and parsed.is_finite() and parsed >= 0
            and len(code) == 3 and code.isalpha()
        ):
            terms["price_amount"] = str(parsed)
            terms["price_currency"] = code
    if isinstance(variant.get("available"), bool):
        terms["available_for_sale"] = variant["available"]
    quantity = variant.get("inventory_quantity")
    if isinstance(quantity, int) and not isinstance(quantity, bool) and quantity >= 0:
        terms["inventory_quantity"] = quantity
    return terms


async def _retire_missing_offers(
    repo: Any,
    *,
    tenant_id: str,
    product_id: str,
    provider: str,
    account_id: str,
    keep: set[str],
    revision: str,
    observed_at: Any,
    title: str,
    source_record_id: str,
    evidence: list[EvidenceRef],
) -> int:
    """Retire, as of this snapshot, this provider's offers the snapshot omits.

    * Every offer of the product is scanned (paged), however many there are.
    * An offer whose latest revision is older than this snapshot gets a
      retirement revision at this snapshot's time, even if it is already
      retired, so a delayed older snapshot that still lists it cannot win.
    * An offer with a newer revision (snapshots delivered out of order) is
      retired at this snapshot's time too, when it existed as of the snapshot,
      so as-of reads show the interval it was absent; the newer revision still
      decides the current state.
    * The retirement revision is built only from this snapshot (its product
      title and the offer id), so replaying the snapshot later writes the same
      content even if the offer changed in between.
    """
    from value.commerce.product_offer_catalog import CommerceOfferRecord

    snapshot_at = _instant(observed_at)
    if snapshot_at is None:
        return 0
    prefix = qualified_catalog_id(provider, account_id, "")
    retired = 0
    after: Optional[str] = None
    while True:
        offers, truncated = await repo.list_offers_for_product(
            tenant_id, product_id, limit=_RETIRE_PAGE, after=after,
        )
        for offer in offers:
            if offer.offer_id in keep or offer.source_provider != provider:
                continue
            if offer.observed_at >= snapshot_at:
                # A newer revision exists (snapshots arrived out of order). The
                # omission still holds for this snapshot's interval, so record it
                # when the offer existed as of the snapshot. Readers pick the
                # newer revision for the current state; as-of reads see the gap.
                if offer.observed_at == snapshot_at or await repo.get_offer(
                    tenant_id, offer.offer_id, as_of=snapshot_at,
                ) is None:
                    continue
            # The stored native id is authoritative: a long key hashes the
            # account, so the unhashed prefix cannot recover it.
            native = offer.native_id or (
                offer.offer_id[len(prefix):] if offer.offer_id.startswith(prefix) else None
            )
            await repo.record_offer(
                CommerceOfferRecord(
                    tenant_id=tenant_id, offer_id=offer.offer_id, product_id=product_id,
                    title=title, lifecycle_state="retired",
                    observed_at=observed_at, source_provider=provider,
                    source_record_id=source_record_id,
                    source_revision_id=_revision_id(revision, offer.offer_id, "retired"),
                    evidence_refs=evidence, native_id=native, source_account_id=account_id,
                )
            )
            retired += 1
        if not truncated or not offers:
            break
        after = offers[-1].offer_id
    if retired:
        metrics.increment("commerce_catalog_offers_retired_total", value=retired)
    return retired


_RETIRE_PAGE = 500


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
