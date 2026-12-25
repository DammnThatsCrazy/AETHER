"""
GET /v1/capabilities — feature_flags carries the Data Exchange plane switch.

The Data Exchange routers are mounted in main.py only when
``settings.data_exchange.enabled`` is on.  Frontend surfaces therefore read the
canonical capability contract (always-mounted /v1/capabilities) to decide
whether to mount Data Exchange sections at all — so the flag must be present and
mirror the same setting the router mount reads.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from config.settings import DataExchangeConfig, settings
from tenancy.capabilities.routes import router


def _make_app() -> FastAPI:
    """Build a minimal app with the capabilities router and a stubbed tenant.

    Mirror of the route harness used elsewhere (e.g. the suggestion-routes
    smoke suite): a middleware injects a synthetic tenant into
    ``request.state``, and provider-health / consent lookups fall back to the
    guarded ``None`` paths inside the handler.
    """
    app = FastAPI()

    @app.middleware("http")
    async def inject_tenant(request: Request, call_next):
        tenant = MagicMock()
        tenant.tenant_id = "tenant_caps_test"
        tenant.user_id = "user_caps_test"
        tenant.require_permission = MagicMock()
        request.state.tenant = tenant
        return await call_next(request)

    app.include_router(router)
    return app


def _get_feature_flags(client: TestClient) -> dict[str, bool]:
    response = client.get("/v1/capabilities")
    assert response.status_code == 200, response.text
    envelope = response.json()
    return envelope["data"]["feature_flags"]


@pytest.fixture
def client():
    return TestClient(_make_app())


def test_capabilities_feature_flags_include_data_exchange_disabled_by_default(client) -> None:
    """A default (plane-OFF) deployment advertises data_exchange_enabled=false."""
    flags = _get_feature_flags(client)
    assert flags["data_exchange_enabled"] is False


def test_capabilities_feature_flags_mirror_settings_data_exchange_enabled(
    client, monkeypatch
) -> None:
    """The flag tracks settings.data_exchange.enabled exactly (mirrors the
    main.py router-mount gate)."""
    monkeypatch.setattr(settings, "data_exchange", DataExchangeConfig(enabled=True))
    flags = _get_feature_flags(client)
    assert flags["data_exchange_enabled"] is True


@pytest.mark.parametrize(
    ("manual_review", "activation_dashboard"),
    [(False, False), (True, True)],
)
def test_capabilities_identity_flags_mirror_settings(
    client, monkeypatch, manual_review, activation_dashboard
):
    from dataclasses import replace
    from config.settings import settings

    monkeypatch.setattr(
        settings,
        "identity_continuity",
        replace(
            settings.identity_continuity,
            manual_review_enabled=manual_review,
            activation_dashboard_enabled=activation_dashboard,
        ),
    )

    flags = _get_feature_flags(client)
    assert flags["identity_manual_review_enabled"] is manual_review
    assert flags["tenant_identity_activation_dashboard_enabled"] is activation_dashboard


@pytest.mark.parametrize(
    ("enabled", "probes", "expect_probes"),
    [(False, True, False), (True, False, False), (True, True, True)],
)
def test_capabilities_ai_visibility_flags_mirror_settings(client, monkeypatch, enabled, probes, expect_probes):
    from dataclasses import replace
    from config.settings import settings

    monkeypatch.setattr(settings, "ai_visibility",
                        replace(settings.ai_visibility, enabled=enabled, probes_enabled=probes))
    flags = _get_feature_flags(client)
    assert flags["ai_visibility_enabled"] is enabled
    assert flags["ai_visibility_probes_enabled"] is expect_probes


@pytest.mark.parametrize(
    ("enabled", "marketplace", "expect_marketplace"),
    [(False, True, False), (True, False, False), (True, True, True)],
)
def test_capabilities_work_evidence_flags_mirror_settings(client, monkeypatch, enabled, marketplace,
                                                          expect_marketplace):
    from dataclasses import replace
    from config.settings import settings

    monkeypatch.setattr(settings, "work_evidence",
                        replace(settings.work_evidence, enabled=enabled, marketplace_enabled=marketplace))
    flags = _get_feature_flags(client)
    assert flags["work_evidence_enabled"] is enabled
    assert flags["work_evidence_marketplace_enabled"] is expect_marketplace


@pytest.mark.parametrize(
    ("enabled", "labels", "expect_labels"),
    [(False, True, False), (True, False, False), (True, True, True)],
)
def test_capabilities_trading_flags_mirror_settings(client, monkeypatch, enabled, labels, expect_labels):
    from dataclasses import replace
    from config.settings import settings

    monkeypatch.setattr(settings, "trading_observability",
                        replace(settings.trading_observability, enabled=enabled, platform_labels_enabled=labels))
    flags = _get_feature_flags(client)
    assert flags["trading_observability_enabled"] is enabled
    assert flags["trading_platform_labels_enabled"] is expect_labels


@pytest.mark.parametrize("enabled", [False, True])
def test_capabilities_say_whether_choice360_is_on(client, monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    monkeypatch.setattr(settings, "choice360", replace(settings.choice360, enabled=enabled))
    assert _get_feature_flags(client)["choice360_enabled"] is enabled
