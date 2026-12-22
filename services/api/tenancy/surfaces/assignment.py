"""WO-15 tenant surface assignment at ingestion.

When ``FEATURE_TENANT_SURFACES`` is on, ingestion adds
``context.tenant_surface = {id, status, rule, mapping_version}`` to each
accepted observation. The raw values stay as they are; the assignment is derived
from them and cites the mapping version that produced it.

Identifiers read from an SDK event:

* ``sdk_key``: the site the publishable key is bound to (``X-Aether-Site``,
  which the route policy has already matched to the key). A secret tenant-wide
  key has no site and contributes nothing.
* ``page_host``: the host of ``context.page.url`` (client-reported, so it has
  the lowest precedence).

Other intake paths (step 2g) call ``assign_observed`` with their own
identifiers: the provider bridge with ``provider_source_account`` (the account's
shop domain, else its provider id), and agent correlation with the account
bound for the observation's provider family.

A request origin is never used. When the registry cannot be read, nothing is
stamped (the observation stays unassigned, never wrongly assigned), and the
miss is counted.

Auto-proposal: a bound site key that no surface has ever held is proposed once
(state ``proposed``) so a tenant only has to confirm it. Only the server-bound
site key is proposed; a client-reported page host never creates a surface. A
retired or merged surface keeps its identifiers, so a retired key is not
proposed again.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from shared.logger.logger import get_logger, metrics
from shared.tenant_surfaces.contracts import TenantSurfaceError, assign_tenant_surface, normalize_identifier
from tenancy.surfaces.registry import SurfaceRegistry, TenantSurfaceStore

logger = get_logger("aether.tenant_surfaces.assignment")

CACHE_TTL_SECONDS = 60.0


def surfaces_enabled() -> bool:
    from config.settings import settings

    return bool(settings.tenant_surface_communication.tenant_surfaces_enabled)


def _page_host(context: dict[str, Any]) -> Optional[str]:
    page = context.get("page")
    if not isinstance(page, dict):
        return None
    url = page.get("url")
    if isinstance(url, str) and url.strip():
        try:
            host = urlsplit(url.strip()).hostname
        except ValueError:
            return None
        return host or None
    return None


def observed_identifiers(normalized: dict[str, Any], *, declared_site: Optional[str]) -> dict[str, str]:
    """Identifier values an SDK observation carries, keyed by identifier type."""
    context = normalized.get("context") if isinstance(normalized.get("context"), dict) else {}
    observed: dict[str, str] = {}
    if isinstance(declared_site, str) and declared_site.strip():
        observed["sdk_key"] = declared_site.strip()
    host = _page_host(context)
    if host:
        observed["page_host"] = host
    return observed


def assign_observed(
    registry: Optional[SurfaceRegistry],
    observed: dict[str, str],
    *,
    at: datetime,
    environment: Optional[str] = None,
    path: str = "sdk",
) -> Optional[dict[str, Optional[str]]]:
    """The ``context.tenant_surface`` value for one observation from any intake path, or None.

    ``observed`` maps contract identifier types to the raw values the path
    carries. None means not stamped (feature off or registry unreadable).
    """
    if registry is None:
        return None
    try:
        assignment = assign_tenant_surface(
            registry.surfaces, observed, at=at, mapping_version=registry.mapping_version, environment=environment)
    except TenantSurfaceError:
        metrics.increment("tenant_surface_assignment_failed_total",
                          labels={"tenant_id": registry.tenant_id, "path": path})
        return None
    metrics.increment("tenant_surface_assignment_total",
                      labels={"tenant_id": registry.tenant_id, "status": assignment.status, "path": path})
    return assignment.as_context()


def stamp_tenant_surface(
    normalized: dict[str, Any],
    registry: Optional[SurfaceRegistry],
    *,
    at: datetime,
    declared_site: Optional[str],
    environment: Optional[str] = None,
) -> Optional[dict[str, Optional[str]]]:
    """Add ``context.tenant_surface`` to one accepted observation; returns it (or None when not stamped)."""
    stamp = assign_observed(registry, observed_identifiers(normalized, declared_site=declared_site),
                            at=at, environment=environment)
    if stamp is None:
        return None
    context = dict(normalized.get("context") or {})
    context["tenant_surface"] = stamp
    normalized["context"] = context
    return stamp


@dataclass
class RegistryCache:
    """Per-process, per-tenant registry cache for the ingestion hot path."""

    store_factory: Callable[[], Any] = TenantSurfaceStore
    ttl_seconds: float = CACHE_TTL_SECONDS
    clock: Callable[[], float] = time.monotonic
    _entries: dict[str, tuple[float, SurfaceRegistry]] = field(default_factory=dict)

    async def get(self, tenant_id: str) -> Optional[SurfaceRegistry]:
        cached = self._entries.get(tenant_id)
        now = self.clock()
        if cached and now - cached[0] < self.ttl_seconds:
            return cached[1]
        try:
            registry = await self.store_factory().load(tenant_id)
        except Exception as exc:  # noqa: BLE001 - an unreadable registry leaves events unassigned
            metrics.increment("tenant_surface_registry_unreadable_total", labels={"tenant_id": tenant_id})
            logger.warning("tenant surface registry unreadable tenant=%s error=%s", tenant_id, type(exc).__name__)
            return None
        self._entries[tenant_id] = (now, registry)
        return registry

    def invalidate(self, tenant_id: str) -> None:
        self._entries.pop(tenant_id, None)


_CACHE = RegistryCache()


async def registry_for_ingestion(tenant_id: str) -> Optional[SurfaceRegistry]:
    """The tenant's registry for one batch, or None when the feature is off or the registry is unreadable."""
    if not surfaces_enabled():
        return None
    return await _CACHE.get(tenant_id)


def invalidate_registry(tenant_id: str) -> None:
    _CACHE.invalidate(tenant_id)


_MOBILE_PLATFORMS = frozenset({"ios", "android", "react_native", "react-native", "flutter"})
_PROPOSED: set[tuple[str, str]] = set()
MAX_PROPOSAL_MEMORY = 10_000


def proposal_kind(credential_platform: Optional[str]) -> str:
    return "mobile_app" if (credential_platform or "").lower() in _MOBILE_PLATFORMS else "web_storefront"


async def propose_from_ingestion(
    tenant_id: str,
    registry: Optional[SurfaceRegistry],
    *,
    declared_site: Optional[str],
    credential_platform: Optional[str],
    at: datetime,
    store_factory: Callable[[], Any] = TenantSurfaceStore,
) -> Optional[str]:
    """Propose a surface for a bound site key no surface has held; returns the new id, else None.

    Runs at most once per (tenant, key) per process and never raises: a failed
    proposal is counted and retried by a later batch in another process.
    """
    site = (declared_site or "").strip()
    if registry is None or not site:
        return None
    try:
        if registry.ever_held("sdk_key", site):
            return None
        memo = (tenant_id, normalize_identifier("sdk_key", site))
    except TenantSurfaceError:
        return None
    if memo in _PROPOSED:
        return None
    if len(_PROPOSED) >= MAX_PROPOSAL_MEMORY:
        _PROPOSED.clear()
    _PROPOSED.add(memo)
    store = store_factory()
    try:
        current = await store.load(tenant_id)
        if current.ever_held("sdk_key", site):
            return None
        after, sid = current.propose("sdk_key", site, kind=proposal_kind(credential_platform),
                                     environment="live", observed_at=at)
        await store.save(current, after)
    except Exception as exc:  # noqa: BLE001 - ingestion never fails on a proposal
        _PROPOSED.discard(memo)
        metrics.increment("tenant_surface_proposal_failed_total", labels={"tenant_id": tenant_id})
        logger.info("tenant surface proposal skipped tenant=%s error=%s", tenant_id, type(exc).__name__)
        return None
    invalidate_registry(tenant_id)
    metrics.increment("tenant_surface_proposed_total", labels={"tenant_id": tenant_id, "source": "ingestion"})
    return sid


__all__ = [
    "CACHE_TTL_SECONDS", "RegistryCache", "assign_observed", "invalidate_registry", "observed_identifiers", "propose_from_ingestion",
    "proposal_kind", "registry_for_ingestion", "stamp_tenant_surface", "surfaces_enabled",
]
