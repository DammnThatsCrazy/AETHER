"""Security tests for Campaign Registry — tenant isolation, forgery, permission gates."""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from unittest.mock import MagicMock

os.environ.setdefault("AETHER_ENV", "local")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

import pytest


def _run(coro):
    return asyncio.run(coro)


def _mock_request(tenant_id: str):
    req = MagicMock()
    req.state.tenant = MagicMock()
    req.state.tenant.tenant_id = tenant_id
    return req


def _make_registry():
    from journeys.campaign.repository import (
        CampaignRegistryRepository, ExternalRefRepository,
        AliasRepository, MappingReviewRepository,
    )
    from journeys.campaign.registry import CampaignRegistryService
    return CampaignRegistryService(
        campaign_repo=CampaignRegistryRepository(None),
        external_ref_repo=ExternalRefRepository(None),
        alias_repo=AliasRepository(None),
        review_repo=MappingReviewRepository(None),
    )


def _make_resolver():
    from journeys.campaign.repository import (
        CampaignRegistryRepository, ExternalRefRepository,
        AliasRepository, MappingReviewRepository,
    )
    from journeys.campaign.resolver import CampaignResolver
    return CampaignResolver(
        campaign_repo=CampaignRegistryRepository(None),
        external_ref_repo=ExternalRefRepository(None),
        alias_repo=AliasRepository(None),
        review_repo=MappingReviewRepository(None),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Cross-tenant forgery
# ─────────────────────────────────────────────────────────────────────────────

class TestCrossTenantForgery:
    def test_forged_canonical_campaign_id_rejected(self):
        """A canonical UUID from tenant_a must not be accepted for tenant_b."""
        svc = _make_registry()
        resolver = _make_resolver()
        cid_a = _run(svc.create_custom_campaign("tenant_a", name="Secret Campaign"))
        # Attempt to use tenant_a's UUID in a tenant_b resolution context
        result = _run(resolver.resolve_one("tenant_b", canonical_campaign_id=str(cid_a)))
        # Must not return "resolved" with tenant_a's UUID
        assert result.status != "resolved" or str(result.campaign_id) != str(cid_a)

    def test_cross_tenant_external_ref_not_accessible(self):
        svc = _make_registry()
        resolver = _make_resolver()
        _run(svc.upsert_external_campaign("tenant_a", "google_ads", "acc", "shared-ext-id", external_campaign_name="Camp A"))
        result = _run(resolver.resolve_one("tenant_b", platform="google_ads",
                                           external_account_id="acc", external_campaign_id="shared-ext-id"))
        assert result.status != "resolved"

    def test_cross_tenant_alias_not_accessible(self):
        svc = _make_registry()
        resolver = _make_resolver()
        cid = _run(svc.create_custom_campaign("tenant_a", name="Camp"))
        _run(svc.add_alias("tenant_a", cid, alias_type="utm_campaign", alias_value="secret-alias"))
        result = _run(resolver.resolve_one("tenant_b", utm_campaign="secret-alias"))
        # Must not resolve to tenant_a's campaign
        assert result.status != "resolved" or str(result.campaign_id) != str(cid)


# ─────────────────────────────────────────────────────────────────────────────
# Route-level tenant isolation
# ─────────────────────────────────────────────────────────────────────────────

class TestRoutePermissions:
    def test_campaign_sources_route_requires_permission(self):
        """A caller without ``campaign:read`` must not read campaign sources."""
        req = MagicMock()
        from journeys.campaign.routes import list_campaign_sources
        from shared.auth.auth import Role, TenantContext
        from shared.common.common import ForbiddenError
        req.state.tenant = TenantContext(tenant_id="t1", role=Role.VIEWER, permissions=[])
        with pytest.raises(ForbiddenError):
            _run(list_campaign_sources(req))

    def test_mapping_review_resolve_forbidden_for_readonly(self):
        """Only authorized operators may resolve mapping reviews.

        The mapping-review router is mounted on a scoped app with a read-only
        tenant injected; the route's ``campaign:manage`` permission gate must
        reject the request with 403 before any registry mutation happens.
        """
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse
        from fastapi.testclient import TestClient

        from shared.common.common import AetherError, ForbiddenError
        from journeys.campaign.routes import mapping_router

        class _ReadonlyTenant:
            tenant_id = "readonly-tenant"

            def require_permission(self, permission: str) -> None:
                if permission != "campaign:read":
                    raise ForbiddenError(f"missing permission: {permission}")

        app = FastAPI()

        @app.exception_handler(AetherError)
        async def _error_handler(request: Request, exc: AetherError) -> JSONResponse:
            return JSONResponse(status_code=exc.code.value, content=exc.to_dict())

        @app.middleware("http")
        async def _inject_tenant(request: Request, call_next):
            request.state.tenant = _ReadonlyTenant()
            return await call_next(request)

        app.include_router(mapping_router)
        client = TestClient(app)

        resp = client.post(
            f"/v1/mapping-review/{uuid.uuid4()}/resolve",
            json={"campaign_id": str(uuid.uuid4())},
        )
        assert resp.status_code == 403

    def test_kyber_fleet_health_requires_authentication(self):
        """An unauthenticated request to a Kyber route must be rejected."""
        from journeys.measurement.routes.kyber import campaign_fleet_health
        from shared.common.common import UnauthorizedError
        req = MagicMock()
        req.state.tenant = None  # no kyber tenant
        with pytest.raises(UnauthorizedError):
            _run(campaign_fleet_health(req))

    @pytest.mark.parametrize("open_scope", [None, "another-tenant"])
    def test_kyber_reprocess_forbidden_for_wrong_tenant(self, open_scope):
        """Kyber operator cannot reprocess another tenant's data."""
        from types import SimpleNamespace

        from journeys.measurement.routes.kyber import campaign_tenant_reprocess, CampaignReprocessRequest
        from shared.auth.auth import TenantContext

        scope = SimpleNamespace(tenant_id=open_scope) if open_scope else None
        req = SimpleNamespace(state=SimpleNamespace(
            tenant=TenantContext(tenant_id="operator-tenant"),
            kyber_context=SimpleNamespace(scope=scope),
        ))
        body = CampaignReprocessRequest(limit=10, dry_run=True)
        from shared.common.common import ForbiddenError
        with pytest.raises(ForbiddenError):
            _run(campaign_tenant_reprocess("different-tenant", req, body))


# ─────────────────────────────────────────────────────────────────────────────
# Input validation
# ─────────────────────────────────────────────────────────────────────────────

class TestInputValidation:
    def test_invalid_uuid_canonical_id_no_crash(self):
        resolver = _make_resolver()
        result = _run(resolver.resolve_one("t1", canonical_campaign_id="definitely-not-a-uuid"))
        assert result.status in ("invalid", "unresolved", "not_applicable")

    def test_oversized_utm_campaign_value_handled(self):
        resolver = _make_resolver()
        # 10KB UTM value
        huge_value = "x" * 10_000
        result = _run(resolver.resolve_one("t1", utm_campaign=huge_value))
        assert result.status in ("not_applicable", "unresolved")

    def test_null_bytes_in_evidence_no_crash(self):
        resolver = _make_resolver()
        result = _run(resolver.resolve_one("t1", utm_campaign="normal\x00value"))
        assert result.status in ("not_applicable", "unresolved")

    def test_sql_injection_in_utm_no_crash(self):
        resolver = _make_resolver()
        injection = "'; DROP TABLE campaigns; --"
        result = _run(resolver.resolve_one("t1", utm_campaign=injection))
        # Must not crash; must not resolve
        assert result.status in ("not_applicable", "unresolved")

    def test_campaign_alias_resolve_request_uuid_validated(self):
        from journeys.campaign.routes import ReviewResolve
        from pydantic import ValidationError
        # Should reject non-UUID strings
        with pytest.raises((ValidationError, ValueError)):
            ReviewResolve(campaign_id="not-a-uuid")


# ─────────────────────────────────────────────────────────────────────────────
# Data invariant assertions
# ─────────────────────────────────────────────────────────────────────────────

class TestDataInvariants:
    def test_upsert_always_returns_valid_uuid(self):
        svc = _make_registry()
        for i in range(10):
            campaign = _run(svc.upsert_external_campaign(
                "inv-tenant", "google_ads", "acc", f"camp-{i}", external_campaign_name=f"Camp {i}"
            ))
            uuid.UUID(str(campaign["campaign_id"]))  # must be valid UUID, not provider ID

    def test_provider_ids_are_never_canonical(self):
        """Provider IDs (numeric strings) must differ from canonical UUIDs."""
        svc = _make_registry()
        provider_ids = ["12345678", "9876543210", "23847119283740001", "act_123456"]
        for pid in provider_ids:
            campaign = _run(svc.upsert_external_campaign("inv-tenant-2", "google_ads", "acc", pid, external_campaign_name="Camp"))
            cid = campaign["campaign_id"]
            assert str(cid) != pid
            uuid.UUID(str(cid))  # valid UUID format

    def test_resolver_version_always_set(self):
        resolver = _make_resolver()
        result = _run(resolver.resolve_one("t1"))
        assert result.resolution_version
        assert len(result.resolution_version) > 0

    def test_no_fuzzy_name_matching(self):
        """Name similarity must never trigger automatic resolution."""
        svc = _make_registry()
        resolver = _make_resolver()
        # Create campaign with name — no alias registered
        _run(svc.create_custom_campaign("fuzzy-tenant", name="Black Friday Sale 2026"))
        _run(svc.create_custom_campaign("fuzzy-tenant", name="Black Friday Sale 2025"))
        # Resolution by a near-match name must NOT succeed
        result = _run(resolver.resolve_one("fuzzy-tenant", utm_campaign="Black Friday Sale"))
        assert result.status in ("not_applicable", "unresolved")
