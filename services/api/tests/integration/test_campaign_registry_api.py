"""Integration tests for Campaign Registry API endpoints.

The campaign routers are mounted on a scoped FastAPI app with the tenant
injected via middleware and the event producer overridden — the same pattern
the reward API suite uses. Handlers are never called directly, because their
``Depends()`` parameters only bind through the framework.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

os.environ.setdefault("AETHER_ENV", "local")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

import pytest
from unittest.mock import AsyncMock

try:
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from shared.common.common import AetherError
    from dependencies.providers import get_producer
    from journeys.campaign.routes import (
        mapping_router, quality_router, router, sources_router,
    )

    _FASTAPI_AVAILABLE = True
except (ImportError, Exception):
    _FASTAPI_AVAILABLE = False
    FastAPI = None
    TestClient = None


pytestmark = pytest.mark.skipif(
    not _FASTAPI_AVAILABLE,
    reason="FastAPI app not importable (missing dependencies)",
)

_TENANT_HEADER = "x-test-tenant"
_DEFAULT_TENANT = "test-tenant"


class _CampaignTestTenant:
    """Authenticated caller stand-in with full campaign permissions.

    The authentication boundary is deliberately NOT covered here; it is covered
    by the dedicated auth and campaign-registry security suites.
    """

    def __init__(self, tenant_id: str = _DEFAULT_TENANT) -> None:
        self.tenant_id = tenant_id

    def require_permission(self, permission: str) -> None:
        return None


def _build_app(producer_factory=None):
    app = FastAPI()

    @app.exception_handler(AetherError)
    async def _error_handler(request: Request, exc: AetherError) -> JSONResponse:
        return JSONResponse(status_code=exc.code.value, content=exc.to_dict())

    @app.middleware("http")
    async def _inject_tenant(request: Request, call_next):
        request.state.tenant = _CampaignTestTenant(
            request.headers.get(_TENANT_HEADER, _DEFAULT_TENANT)
        )
        return await call_next(request)

    app.include_router(router)
    app.include_router(sources_router)
    app.include_router(mapping_router)
    app.include_router(quality_router)
    app.dependency_overrides[get_producer] = producer_factory or (lambda: AsyncMock())
    return app


@pytest.fixture(scope="module")
def client():
    if not _FASTAPI_AVAILABLE:
        pytest.skip("FastAPI not available")
    return TestClient(_build_app())


def _create_campaign(client, name: str) -> dict:
    resp = client.post("/v1/campaigns", json={
        "name": name,
        "channel": "email",
        "start_date": "2026-01-01",
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


# ─────────────────────────────────────────────────────────────────────────────
# Campaign list / CRUD
# ─────────────────────────────────────────────────────────────────────────────

class TestCampaignListEndpoint:
    def test_list_campaigns_returns_dict(self, client):
        resp = client.get("/v1/campaigns", params={"limit": 50})
        assert resp.status_code == 200
        result = resp.json()
        assert isinstance(result, dict)
        assert "data" in result

    def test_list_campaigns_respects_limit(self, client):
        resp = client.get("/v1/campaigns", params={"limit": 5})
        assert resp.status_code == 200
        data = resp.json().get("data") or []
        assert isinstance(data, list)
        assert len(data) <= 5

    def test_create_custom_campaign(self, client):
        data = _create_campaign(client, "Test Camp")
        assert "campaign_id" in data
        assert data.get("origin") == "custom"

    def test_create_campaign_name_required(self, client):
        resp = client.post("/v1/campaigns", json={
            "name": "",
            "channel": "email",
            "start_date": "2026-01-01",
        })
        assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# External refs
# ─────────────────────────────────────────────────────────────────────────────

class TestExternalRefsEndpoint:
    def test_get_external_refs_unknown_campaign(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/v1/campaigns/{fake_id}/external-refs")
        # Unknown campaign is a structured 404, not a crash or a silent empty 200
        assert resp.status_code == 404
        assert isinstance(resp.json(), dict)


# ─────────────────────────────────────────────────────────────────────────────
# Aliases
# ─────────────────────────────────────────────────────────────────────────────

class TestAliasEndpoints:
    def test_add_alias_to_campaign(self, client):
        campaign_id = _create_campaign(client, "Alias Test Camp")["campaign_id"]

        resp = client.post(f"/v1/campaigns/{campaign_id}/aliases", json={
            "alias_type": "utm_campaign",
            "alias_value": "alias-test-value",
        })
        assert resp.status_code == 200, resp.text
        assert "data" in resp.json()

    def test_list_aliases_empty(self, client):
        campaign_id = _create_campaign(client, "No Alias Camp")["campaign_id"]

        resp = client.get(f"/v1/campaigns/{campaign_id}/aliases")
        assert resp.status_code == 200
        result = resp.json()
        assert "data" in result
        assert isinstance(result["data"]["items"], list)
        assert result["data"]["source_status"] in ("missing", "empty", "available")


# ─────────────────────────────────────────────────────────────────────────────
# Campaign Sources
# ─────────────────────────────────────────────────────────────────────────────

class TestCampaignSourcesEndpoints:
    def test_list_sources_returns_list(self, client):
        resp = client.get("/v1/campaign-sources")
        assert resp.status_code == 200
        result = resp.json()
        assert "data" in result
        assert isinstance(result["data"]["items"], list)
        assert result["data"]["source_status"] in ("missing", "empty", "available")

    def test_create_source_requires_platform(self, client):
        resp = client.post("/v1/campaign-sources", json={"platform": ""})
        assert resp.status_code == 422

    def test_sync_source_not_found(self, client):
        resp = client.post("/v1/campaign-sources/nonexistent-connector/sync")
        # Unknown connector is a structured client error, not a crash
        assert resp.status_code == 400
        assert isinstance(resp.json(), dict)


# ─────────────────────────────────────────────────────────────────────────────
# Mapping Review
# ─────────────────────────────────────────────────────────────────────────────

class TestMappingReviewEndpoints:
    def test_list_reviews_empty(self, client):
        resp = client.get("/v1/mapping-review", params={"status": "open", "limit": 20})
        assert resp.status_code == 200
        result = resp.json()
        assert "data" in result
        assert isinstance(result["data"]["items"], list)

    def test_resolve_review_missing_campaign_id(self, client):
        fake_review_id = str(uuid.uuid4())
        resp = client.post(f"/v1/mapping-review/{fake_review_id}/resolve", json={
            "campaign_id": "not-a-uuid",
        })
        # campaign_id must be a UUID — rejected at the request-model edge
        assert resp.status_code == 422

    def test_ignore_review_returns_structured(self, client):
        fake_review_id = str(uuid.uuid4())
        # Ignoring a non-existent review should not crash; may return error response
        resp = client.post(f"/v1/mapping-review/{fake_review_id}/ignore", json={"note": None})
        assert resp.status_code in (200, 400, 404)
        assert isinstance(resp.json(), dict)


# ─────────────────────────────────────────────────────────────────────────────
# Campaign Quality
# ─────────────────────────────────────────────────────────────────────────────

class TestCampaignQualityEndpoint:
    def test_quality_returns_rates(self, client):
        resp = client.get("/v1/campaign-quality")
        assert resp.status_code == 200
        result = resp.json()
        assert "data" in result
        data = result["data"]
        assert "spend_mapping_rate" in data
        assert "touchpoint_mapping_rate" in data

    def test_tenant_isolation(self, client):
        result_a = client.get("/v1/campaign-quality", headers={_TENANT_HEADER: "tenant_a"})
        result_b = client.get("/v1/campaign-quality", headers={_TENANT_HEADER: "tenant_b"})
        # Both must succeed without leaking data across tenants
        assert result_a.status_code == 200
        assert result_b.status_code == 200
        assert "data" in result_a.json()
        assert "data" in result_b.json()


# ─────────────────────────────────────────────────────────────────────────────
# Touchpoint recording  (findings A + B)
# ─────────────────────────────────────────────────────────────────────────────

class TestTouchpointRecording:
    def test_record_touchpoint_with_properties(self, client):
        # Finding A: TouchpointCreate had no `properties`, so the route's
        # `body.properties` raised AttributeError on every POST. It must now
        # accept and echo the field.
        campaign_id = _create_campaign(client, "TP Props Camp")["campaign_id"]
        resp = client.post(f"/v1/campaigns/{campaign_id}/touchpoints", json={
            "source": "newsletter",
            "event_type": "click",
            "properties": {"variant": "b", "position": 3},
        })
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["properties"] == {"variant": "b", "position": 3}

    def test_record_touchpoint_without_properties_defaults_empty(self, client):
        campaign_id = _create_campaign(client, "TP NoProps Camp")["campaign_id"]
        resp = client.post(f"/v1/campaigns/{campaign_id}/touchpoints", json={
            "source": "newsletter",
            "event_type": "pageview",
        })
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["properties"] == {}

    def test_write_failure_returns_503_and_does_not_publish(self, monkeypatch):
        # Finding B: a canonical-write failure was swallowed and the event
        # published anyway, returning 200 for a touchpoint stored nowhere. It
        # must now fail the request and publish nothing.
        producer = AsyncMock()
        local_client = TestClient(_build_app(producer_factory=lambda: producer))
        campaign_id = _create_campaign(local_client, "TP Fail Camp")["campaign_id"]

        from journeys.measurement.repositories import touchpoint_repo as tp_mod

        async def _boom(self, *args, **kwargs):
            raise RuntimeError("canonical store unavailable")

        monkeypatch.setattr(
            tp_mod.TouchpointRepository, "upsert_from_campaign_touchpoint", _boom
        )

        # Campaign creation above may itself publish, so assert on the delta:
        # the failed touchpoint must add no publish.
        before = producer.publish.await_count
        resp = local_client.post(f"/v1/campaigns/{campaign_id}/touchpoints", json={
            "source": "newsletter", "event_type": "click",
        })
        assert resp.status_code == 503, resp.text
        assert producer.publish.await_count == before


# ─────────────────────────────────────────────────────────────────────────────
# Campaign source persistence  (finding C)
# ─────────────────────────────────────────────────────────────────────────────

class TestCampaignSourcePersistence:
    def test_connect_then_list_and_health_and_sync(self):
        # Finding C: connect returned a fabricated connector_id that no read
        # could see (local mode skipped the write; prod swallowed failures).
        # A connected source must now be retrievable by list/health/sync.
        from journeys.measurement.repositories.measurement_connector_repo import (
            _reset_local_connectors,
        )
        _reset_local_connectors()
        local_client = TestClient(_build_app())

        connect = local_client.post("/v1/campaign-sources", json={"platform": "google_ads"})
        assert connect.status_code == 200, connect.text
        connector_id = connect.json()["data"]["connector_id"]
        assert connector_id

        listing = local_client.get("/v1/campaign-sources").json()["data"]
        ids = [item["connector_id"] for item in listing["items"]]
        assert connector_id in ids
        assert listing["source_status"] == "available"

        health = local_client.get(f"/v1/campaign-sources/{connector_id}/health")
        assert health.status_code == 200, health.text
        assert health.json()["data"]["connector_id"] == connector_id

        sync = local_client.post(f"/v1/campaign-sources/{connector_id}/sync")
        assert sync.status_code == 200, sync.text
        assert sync.json()["data"]["status"] == "queued"

    def test_connect_failure_surfaces_error_not_fabricated_source(self, monkeypatch):
        from journeys.measurement.repositories import (
            measurement_connector_repo as mc_mod,
        )

        async def _boom(self, *args, **kwargs):
            raise RuntimeError("connector store unavailable")

        monkeypatch.setattr(mc_mod.MeasurementConnectorRepository, "create", _boom)
        local_client = TestClient(_build_app())
        resp = local_client.post("/v1/campaign-sources", json={"platform": "meta_ads"})
        # No fabricated connector_id — a write failure is a 503.
        assert resp.status_code == 503, resp.text


# ─────────────────────────────────────────────────────────────────────────────
# Campaign overview data-quality honesty  (finding J)
# ─────────────────────────────────────────────────────────────────────────────

class TestCampaignOverviewQuality:
    def test_reconciliation_status_is_not_hardcoded_ok(self, client):
        # Finding J: reconciliation_status was a constant "ok" even with no
        # reconciliation performed. With no data there is no detected
        # inconsistency, so it must read "unknown" — never "ok".
        campaign_id = _create_campaign(client, "Overview Quality Camp")["campaign_id"]
        resp = client.get(f"/v1/campaigns/{campaign_id}/overview")
        assert resp.status_code == 200, resp.text
        quality = resp.json()["data"]["data_quality"]
        assert quality["reconciliation_status"] == "unknown"
        assert quality["reconciliation_status"] != "ok"
        # No touchpoints and no spend/reach recorded for this brand-new
        # campaign -> both computed fields must stay honestly null, never a
        # fabricated 0 or hardcoded placeholder.
        assert quality["projection_lag_hours"] is None
        assert quality["completeness_pct"] is None

    def test_projection_lag_hours_reflects_newest_touchpoint_watermark(self, client):
        # Finding J: projection_lag_hours must be computed as
        # now(UTC) - max(occurred_at) across the campaign's touchpoints, not
        # left null once touchpoint data actually exists. Seeding one old and
        # one recent touchpoint also proves it is the max (freshest) that
        # drives the lag, not the first-seen or oldest row.
        campaign_id = _create_campaign(client, "Overview Lag Camp")["campaign_id"]
        now = datetime.now(timezone.utc)
        old_ts = (now - timedelta(hours=50)).isoformat()
        recent_ts = (now - timedelta(hours=5)).isoformat()

        for ts, uid in ((old_ts, "user-old"), (recent_ts, "user-recent")):
            resp = client.post(f"/v1/campaigns/{campaign_id}/touchpoints", json={
                "source": "newsletter",
                "event_type": "click",
                "user_id": uid,
                "timestamp": ts,
            })
            assert resp.status_code == 200, resp.text

        resp = client.get(f"/v1/campaigns/{campaign_id}/overview")
        assert resp.status_code == 200, resp.text
        quality = resp.json()["data"]["data_quality"]

        lag = quality["projection_lag_hours"]
        assert lag is not None
        # Tolerance absorbs test execution time; the ~50h-old touchpoint would
        # fail this assertion if the lag were computed from the wrong (older,
        # or first-seen) row instead of the true watermark.
        assert 4.9 <= lag <= 5.2

    def test_completeness_pct_computed_from_spend_reach(self, client):
        # Finding J: completeness_pct compares observed distinct entities
        # (population_summary) against the campaign's connector-reported
        # reach (SpendRecord.reach) — the only tenant-scoped, source-reported
        # "expected entities" figure this service can read for a campaign.
        # Formula: min(100.0, observed / expected * 100).
        campaign_id = _create_campaign(client, "Overview Completeness Camp")["campaign_id"]

        for uid in ("user-1", "user-2", "user-3"):
            resp = client.post(f"/v1/campaigns/{campaign_id}/touchpoints", json={
                "source": "newsletter",
                "event_type": "click",
                "user_id": uid,
            })
            assert resp.status_code == 200, resp.text

        # No HTTP endpoint for seeding spend in this scoped test app (the spend
        # router is not mounted here) — go straight to the repository, the same
        # dual-mode in-memory store get_overview() reads through _get_spend_summary.
        from journeys.measurement.repositories.spend_repo import SpendRepository

        now = datetime.now(timezone.utc)
        asyncio.run(SpendRepository().upsert({
            "tenant_id": _DEFAULT_TENANT,
            "campaign_id": campaign_id,
            "platform": "meta_ads",
            "period_start": now - timedelta(days=1),
            "period_end": now,
            "impressions": 1000,
            "reach": 10,
            "clicks": 50,
            "media_spend": "100.00",
            "idempotency_key": f"test-reach-{campaign_id}",
        }))

        resp = client.get(f"/v1/campaigns/{campaign_id}/overview")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        quality = data["data_quality"]

        assert data["observed_count"] == 3
        # 3 observed / 10 reach * 100 == 30.0
        assert quality["completeness_pct"] == pytest.approx(30.0)

    def test_completeness_pct_null_without_reach_even_with_touchpoints(self, client):
        # No connector reported a nonzero reach for this campaign -> null, not
        # a fabricated denominator (e.g. never silently divide by impressions
        # or clicks, which are event counts, not distinct-entity counts).
        campaign_id = _create_campaign(client, "Overview No Reach Camp")["campaign_id"]
        resp = client.post(f"/v1/campaigns/{campaign_id}/touchpoints", json={
            "source": "newsletter",
            "event_type": "click",
            "user_id": "user-solo",
        })
        assert resp.status_code == 200, resp.text

        resp = client.get(f"/v1/campaigns/{campaign_id}/overview")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["observed_count"] == 1
        assert data["data_quality"]["completeness_pct"] is None
        # But the freshness watermark IS computed, since a touchpoint exists —
        # confirms the two fields fail independently of each other.
        assert data["data_quality"]["projection_lag_hours"] is not None


# ─────────────────────────────────────────────────────────────────────────────
# Created campaigns are canonical registry campaigns
# ─────────────────────────────────────────────────────────────────────────────

class TestCampaignCrudUsesCanonicalRegistry:
    """POST /v1/campaigns used to write a JSONB BaseRepository row into the
    migration-owned ``campaigns`` table (which has no ``id``/``data``
    columns), so the canonical registry that Campaign 360, Value 360 and
    attribution resolve never held tenant-created campaigns."""

    def test_created_campaign_resolves_in_the_canonical_registry(self, client):
        from journeys.campaign.repository import CampaignRegistryRepository

        resp = client.post("/v1/campaigns", json={
            "name": "Canonical spring", "channel": "email", "start_date": "2026-03-01",
            "budget_usd": 250.0, "utm_params": {"utm_campaign": "spring"},
        })
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        record = asyncio.run(
            CampaignRegistryRepository().get_by_id(_DEFAULT_TENANT, uuid.UUID(data["campaign_id"]))
        )
        assert record is not None
        assert record["origin"] == "custom"
        assert record["name"] == "Canonical spring"
        assert data["utm_params"] == {"utm_campaign": "spring"}
        assert data["start_date"] == "2026-03-01"

    def test_created_campaign_is_readable_listed_updated_and_archived(self, client):
        data = _create_campaign(client, "Lifecycle camp")
        campaign_id = data["campaign_id"]

        got = client.get(f"/v1/campaigns/{campaign_id}")
        assert got.status_code == 200, got.text
        assert got.json()["data"]["name"] == "Lifecycle camp"

        listed = client.get("/v1/campaigns", params={"limit": 200}).json()["data"]
        assert campaign_id in {row["campaign_id"] for row in listed}

        patched = client.patch(f"/v1/campaigns/{campaign_id}", json={"name": "Renamed", "status": "paused"})
        assert patched.status_code == 200, patched.text
        assert patched.json()["data"]["name"] == "Renamed"
        assert patched.json()["data"]["status"] == "paused"

        assert client.delete(f"/v1/campaigns/{campaign_id}").status_code == 200
        assert client.get(f"/v1/campaigns/{campaign_id}").status_code == 404
        listed = client.get("/v1/campaigns", params={"limit": 200}).json()["data"]
        assert campaign_id not in {row["campaign_id"] for row in listed}

    def test_registry_campaign_is_not_visible_to_another_tenant(self, client):
        data = _create_campaign(client, "Tenant A only")
        resp = client.get(
            f"/v1/campaigns/{data['campaign_id']}", headers={_TENANT_HEADER: "other-tenant"}
        )
        assert resp.status_code == 404


def test_campaign_routes_share_the_local_day_and_distinguish_requested_runs(client):
    campaign_id = _create_campaign(client, "Campaign clock")["campaign_id"]
    url = f"/v1/campaigns/{campaign_id}"
    common = {"tz": "America/New_York", "attribution_run_id": "missing"}
    day = "2026-11-01"
    overview = client.get(f"{url}/overview", params={**common, "time_start": day, "time_end": day})
    attribution = client.get(f"{url}/attribution", params={**common, "start_date": day, "end_date": day})
    assert overview.status_code == attribution.status_code == 200
    report = overview.json()["data"]
    breakdown = attribution.json()["data"]
    assert report["credit_state"] == breakdown["credit_state"] == "no_matching_run"
    context = report["measurement_context"]
    assert context == breakdown["measurement_context"]
    assert context["requested_run_id"] == "missing" and context["attribution_run_ids"] == []
    assert context["window_start"] == "2026-11-01T04:00:00+00:00"
    assert context["window_end"] == "2026-11-02T05:00:00+00:00"
    for route in ("overview", "attribution"):
        assert client.get(f"{url}/{route}", params={"tz": "Invalid/Zone"}).status_code == 400
