"""Workstream C: the new Access Kit reads are named on their real routes, the
campaign list stays open to every tenant credential with ``read`` (members,
viewers and standard keys use it), and the reads that need more than ``read`` are kept off the delegated OAuth allowlist."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import middleware.middleware as mw
from journeys.campaign import routes as campaign_routes
from shared.common.common import ForbiddenError

NEW_READS = {
    ("GET", "/v1/campaign-sources/overview"): "ads.sources.read",
    ("GET", "/v1/campaigns"): "campaigns.list",
    ("GET", "/v1/ai-visibility/overview"): "visibility.overview.read",
    ("GET", "/v1/ai-visibility/gaps"): "visibility.gaps.read",
}


def test_new_reads_are_named_query_capabilities():
    for key, capability in NEW_READS.items():
        assert mw._ACCESS_KIT_CAPABILITIES[key] == capability
        assert mw._access_kit_class(capability) == "query"


def test_reads_needing_more_than_read_are_not_on_the_delegated_allowlist():
    for (_method, path) in NEW_READS:
        assert path not in mw._MCP_OAUTH_READ_ROUTES, path
    # The read-only origin and governed reads stay on it.
    assert "/v1/governed-reads/sources" in mw._MCP_OAUTH_READ_ROUTES


def test_new_routes_are_served():
    from intelligence.ai_visibility import routes as visibility_routes

    served = {(m, r.path) for router in (campaign_routes.router, campaign_routes.sources_router,
                                         visibility_routes.router)
              for r in router.routes for m in getattr(r, "methods", set()) or set()}
    for key in NEW_READS:
        assert key in served, key


class _Tenant(SimpleNamespace):
    def require_permission(self, permission):
        if permission not in self.permissions:
            raise ForbiddenError(f"Missing permission: {permission}")


@pytest.mark.asyncio
async def test_campaign_list_does_not_require_campaign_read(monkeypatch):
    """Members, viewers and standard keys hold read and analytics, never
    campaign:read; the web app and SDK list campaigns with them."""
    async def _rows(*_a, **_k):
        return []
    monkeypatch.setattr(campaign_routes._registry_repo, "list_campaigns", _rows)
    request = SimpleNamespace(state=SimpleNamespace(tenant=_Tenant(tenant_id="t-a", permissions=["read"])))
    result = await campaign_routes.list_campaigns(request, limit=10, cursor=None, status=None, channel=None)
    assert result["data"] == []
