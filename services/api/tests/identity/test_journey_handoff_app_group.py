"""Handoff tokens bind to the site's app group, so mobile can hand off to web."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from journeys.handoff import routes
from repositories.repos import reset_in_memory_stores

T = "t-handoff-group"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


async def _site(site_id: str, *, tenant: str = T, group: str | None = None) -> None:
    from ingestion.sdk_distribution.sites import SDKSiteRepository

    await SDKSiteRepository().insert(site_id, {"tenant_id": tenant, "platform": "web",
                                               "app_group": group, "status": "active"})


def _request(site_id: str, tenant: str = T):
    return SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id=tenant, site_ids=[site_id])))


async def test_sites_in_one_app_group_share_the_handoff_namespace():
    await _site("site-ios", group="assistant")
    await _site("site-web", group="assistant")
    assert await routes._scope(_request("site-ios"), None) == (T, "group:assistant")
    assert await routes._scope(_request("site-web"), None) == (T, "group:assistant")


async def test_an_ungrouped_site_keeps_its_own_namespace_and_groups_stay_apart():
    await _site("site-solo")
    await _site("site-other", group="other-app")
    assert await routes._scope(_request("site-solo"), None) == (T, "site-solo")
    assert await routes._scope(_request("site-other"), None) == (T, "group:other-app")


async def test_another_tenants_site_never_lends_its_group():
    await _site("site-foreign", tenant="t-other", group="assistant")
    assert await routes._scope(_request("site-foreign"), None) == (T, "site-foreign")


async def test_a_grouped_handoff_redeems_across_sites_but_not_across_groups():
    from journeys.handoff.service import issue_handoff, redeem_handoff

    issued = await issue_handoff(tenant_id=T, app_namespace="group:assistant", journey_id="j",
                                 session_id="mob", anonymous_id="a-mob", platform="ios")
    wrong = await redeem_handoff(tenant_id=T, app_namespace="group:other", token=issued["token"],
                                 session_id="web", anonymous_id="a-web", platform="web")
    assert wrong[0] is None
    link, _ = await redeem_handoff(tenant_id=T, app_namespace="group:assistant", token=issued["token"],
                                   session_id="web", anonymous_id="a-web", platform="web")
    assert link and link.get("link_basis") == "explicit_handoff"
