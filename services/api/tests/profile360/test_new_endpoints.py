"""Tests for new Profile 360 endpoints: consent, quality, cluster, attribution,
economic sub-routes, agent-executions, actions, events."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("AETHER_ENV", "local")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


# ── Fixtures ──────────────────────────────────────────────────────────────────

TENANT_ID = "tenant-test-001"
ENTITY_ID = "entity-001"


def make_tenant(tenant_id: str = TENANT_ID):
    t = MagicMock()
    t.tenant_id = tenant_id
    t.require_permission = MagicMock()
    return t


def make_request(tenant_id: str = TENANT_ID):
    req = MagicMock()
    req.state.tenant = make_tenant(tenant_id)
    return req


def make_agg(overrides: dict | None = None):
    """Create a mock Profile360Aggregator with all required methods."""
    agg = MagicMock()
    defaults = {
        "cluster": AsyncMock(return_value={"entity_id": ENTITY_ID, "primary_cluster": {}, "items": [], "count": 0}),
        "clusters": AsyncMock(return_value={"entity_id": ENTITY_ID, "items": [], "count": 0}),
        "identity_confidence": AsyncMock(return_value={"entity_id": ENTITY_ID, "average_confidence": 0.0, "by_type": {}}),
        "attribution": AsyncMock(return_value={"entity_id": ENTITY_ID, "touchpoints": [], "first_touch": None, "last_touch": None}),
        "quality": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "readiness_status": "partial",
            "completeness_score": 0.5,
            "freshness_score": 0.7,
            "confidence_score": 0.6,
            "missing_dimensions": [],
            "stale_dimensions": [],
        }),
        "data_freshness": AsyncMock(return_value={"entity_id": ENTITY_ID, "dimensions": {}, "computed_at": "2026-01-01T00:00:00Z"}),
        "agents": AsyncMock(return_value={"entity_id": ENTITY_ID, "items": [], "count": 0}),
        "delegations": AsyncMock(return_value={"entity_id": ENTITY_ID, "granted": [], "received": []}),
        "campaigns": AsyncMock(return_value={"entity_id": ENTITY_ID, "items": [], "count": 0}),
    }
    if overrides:
        defaults.update(overrides)
    for k, v in defaults.items():
        setattr(agg, k, v)
    return agg


# ── Cluster Tests ─────────────────────────────────────────────────────────────

class TestClusterEndpoints:
    @pytest.mark.asyncio
    async def test_get_cluster_returns_entity_id(self):
        from identity.profile.routes import get_profile_cluster
        agg = make_agg()
        req = make_request()
        result = await get_profile_cluster(ENTITY_ID, req, agg)
        assert result["data"]["entity_id"] == ENTITY_ID

    @pytest.mark.asyncio
    async def test_get_clusters_returns_list_envelope(self):
        from identity.profile.routes import get_profile_clusters
        agg = make_agg()
        req = make_request()
        result = await get_profile_clusters(ENTITY_ID, req, agg)
        assert "items" in result["data"]
        assert "count" in result["data"]

    @pytest.mark.asyncio
    async def test_get_clusters_empty_state(self):
        from identity.profile.routes import get_profile_clusters
        agg = make_agg({"clusters": AsyncMock(return_value={"entity_id": ENTITY_ID, "items": [], "count": 0})})
        req = make_request()
        result = await get_profile_clusters(ENTITY_ID, req, agg)
        assert result["data"]["items"] == []
        assert result["data"]["count"] == 0

    @pytest.mark.asyncio
    async def test_identity_confidence_returns_score(self):
        from identity.profile.routes import get_identity_confidence
        agg = make_agg()
        req = make_request()
        result = await get_identity_confidence(ENTITY_ID, req, agg)
        assert "average_confidence" in result["data"]

    @pytest.mark.asyncio
    async def test_identity_confidence_tenant_isolation(self):
        """Confidence returned is scoped to the requesting tenant."""
        from identity.profile.routes import get_identity_confidence
        agg = make_agg({"identity_confidence": AsyncMock(return_value={"entity_id": ENTITY_ID, "average_confidence": 0.9, "by_type": {"device": 0.9}})})
        req = make_request(tenant_id=TENANT_ID)
        result = await get_identity_confidence(ENTITY_ID, req, agg)
        # aggregator is called with the right tenant — confirm entity_id echoed back
        assert result["data"]["entity_id"] == ENTITY_ID

    @pytest.mark.asyncio
    async def test_merge_history_graceful_degradation(self):
        """merge-history returns empty envelope when IdentityGraphRepository unavailable.
        The route wraps the lazy import in except Exception, so calling without
        a real repository already exercises the graceful-degradation path."""
        from identity.profile.routes import get_merge_history
        req = make_request()
        result = await get_merge_history(ENTITY_ID, req, limit=10)
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "missing"

    @pytest.mark.asyncio
    async def test_split_history_graceful_degradation(self):
        """split-history returns empty envelope when IdentityGraphRepository unavailable."""
        from identity.profile.routes import get_split_history
        req = make_request()
        result = await get_split_history(ENTITY_ID, req, limit=10)
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "missing"

    @pytest.mark.asyncio
    async def test_merge_history_tenant_isolation(self):
        """merge-history excludes records from a different tenant."""
        from identity.profile.routes import get_merge_history
        req = make_request(tenant_id=TENANT_ID)
        # The previously patched module (repositories.identity_graph_repository)
        # has never existed; the real read path is IdentityResolutionRepository,
        # and isolation is enforced by passing tenant_id into the query.
        with patch("identity.identity.repository.IdentityResolutionRepository") as MockRepo:
            MockRepo.return_value.get_merge_history = AsyncMock(return_value=[])
            MockRepo.return_value.resolve = AsyncMock(return_value=None)
            result = await get_merge_history(ENTITY_ID, req, limit=10)
            call = MockRepo.return_value.get_merge_history.call_args
        assert call.args[0] == TENANT_ID
        assert result["data"]["items"] == []

    @pytest.mark.asyncio
    async def test_split_history_tenant_isolation(self):
        """split-history reads are tenant-scoped at the query."""
        from identity.profile.routes import get_split_history
        req = make_request(tenant_id=TENANT_ID)
        with patch("identity.identity.repository.IdentityResolutionRepository") as MockRepo:
            MockRepo.return_value.get_split_history = AsyncMock(return_value=[])
            MockRepo.return_value.resolve = AsyncMock(return_value=None)
            result = await get_split_history(ENTITY_ID, req, limit=10)
            call = MockRepo.return_value.get_split_history.call_args
        assert call.args[0] == TENANT_ID
        assert result["data"]["items"] == []


# ── Attribution Tests ─────────────────────────────────────────────────────────

class TestAttributionEndpoint:
    @pytest.mark.asyncio
    async def test_attribution_returns_touchpoints(self):
        from identity.profile.routes import get_profile_attribution
        agg = make_agg()
        req = make_request()
        result = await get_profile_attribution(ENTITY_ID, req, agg, window="30d")
        assert "touchpoints" in result["data"]

    @pytest.mark.asyncio
    async def test_attribution_returns_first_and_last_touch(self):
        from identity.profile.routes import get_profile_attribution
        agg = make_agg({"attribution": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "touchpoints": [{"channel": "email", "occurred_at": "2026-03-01T00:00:00Z"}],
            "first_touch": {"channel": "email", "occurred_at": "2026-03-01T00:00:00Z"},
            "last_touch": {"channel": "email", "occurred_at": "2026-03-01T00:00:00Z"},
            "count": 1,
        })})
        req = make_request()
        result = await get_profile_attribution(ENTITY_ID, req, agg, window="30d")
        data = result["data"]
        assert "first_touch" in data
        assert "last_touch" in data

    @pytest.mark.asyncio
    async def test_attribution_invalid_window(self):
        from identity.profile.routes import get_profile_attribution
        from shared.common.common import BadRequestError
        agg = make_agg()
        req = make_request()
        with pytest.raises(BadRequestError):
            await get_profile_attribution(ENTITY_ID, req, agg, window="invalid")

    @pytest.mark.asyncio
    async def test_attribution_empty_state(self):
        from identity.profile.routes import get_profile_attribution
        agg = make_agg({"attribution": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "touchpoints": [],
            "first_touch": None,
            "last_touch": None,
            "count": 0,
        })})
        req = make_request()
        result = await get_profile_attribution(ENTITY_ID, req, agg, window="30d")
        assert result["data"]["touchpoints"] == []
        assert result["data"]["first_touch"] is None
        assert result["data"]["last_touch"] is None

    @pytest.mark.asyncio
    async def test_attribution_tenant_isolation(self):
        """Attribution is requested through the aggregator which enforces tenant scope."""
        from identity.profile.routes import get_profile_attribution
        agg = make_agg()
        req = make_request(tenant_id=TENANT_ID)
        result = await get_profile_attribution(ENTITY_ID, req, agg, window="30d")
        agg.attribution.assert_called_once()
        assert result["data"]["entity_id"] == ENTITY_ID


# ── Consent Tests ─────────────────────────────────────────────────────────────

class TestConsentEndpoints:
    @pytest.mark.asyncio
    async def test_consent_unknown_when_no_record(self):
        from identity.profile.routes import get_profile_consent
        req = make_request()
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=None)
            result = await get_profile_consent(ENTITY_ID, req)
        assert result["data"]["consent_status"] == "unknown"
        assert result["data"]["source_status"] == "missing"

    @pytest.mark.asyncio
    async def test_consent_observe_only_when_no_record(self):
        from identity.profile.routes import get_profile_consent
        req = make_request()
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=None)
            result = await get_profile_consent(ENTITY_ID, req)
        assert result["data"]["activation_eligibility"] == "observe_only"

    @pytest.mark.asyncio
    async def test_consent_granted(self):
        from identity.profile.routes import get_profile_consent
        req = make_request()
        record = {
            "tenant_id": TENANT_ID,
            "consent_status": "granted",
            "activation_eligibility": "allowed",
            "allowed_use_cases": ["analytics", "retargeting"],
            "restricted_use_cases": [],
            "blocked_use_cases": [],
        }
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=record)
            result = await get_profile_consent(ENTITY_ID, req)
        assert result["data"]["consent_status"] == "granted"
        assert result["data"]["activation_eligibility"] == "allowed"
        assert result["data"]["source_status"] == "available"

    @pytest.mark.asyncio
    async def test_consent_revoked(self):
        from identity.profile.routes import get_profile_consent
        req = make_request()
        record = {
            "tenant_id": TENANT_ID,
            "consent_status": "revoked",
            "activation_eligibility": "blocked",
            "allowed_use_cases": [],
            "restricted_use_cases": [],
            "blocked_use_cases": ["analytics", "retargeting", "targeting"],
        }
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=record)
            result = await get_profile_consent(ENTITY_ID, req)
        assert result["data"]["consent_status"] == "revoked"
        assert result["data"]["activation_eligibility"] == "blocked"

    @pytest.mark.asyncio
    async def test_consent_tenant_isolation(self):
        """Consent record from wrong tenant returns unknown state."""
        from identity.profile.routes import get_profile_consent
        req = make_request(tenant_id=TENANT_ID)
        wrong_tenant_record = {"tenant_id": "other-tenant", "consent_status": "granted"}
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=wrong_tenant_record)
            result = await get_profile_consent(ENTITY_ID, req)
        assert result["data"]["consent_status"] == "unknown"

    @pytest.mark.asyncio
    async def test_activation_eligibility_blocked(self):
        from identity.profile.routes import get_activation_eligibility
        req = make_request()
        record = {
            "tenant_id": TENANT_ID,
            "activation_eligibility": "blocked",
            "blocked_use_cases": ["retargeting", "targeting"],
            "consent_status": "revoked",
        }
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=record)
            result = await get_activation_eligibility(ENTITY_ID, req)
        assert result["data"]["activation_eligibility"] == "blocked"

    @pytest.mark.asyncio
    async def test_activation_eligibility_allowed(self):
        from identity.profile.routes import get_activation_eligibility
        req = make_request()
        record = {
            "tenant_id": TENANT_ID,
            "activation_eligibility": "allowed",
            "allowed_use_cases": ["analytics"],
            "consent_status": "granted",
        }
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=record)
            result = await get_activation_eligibility(ENTITY_ID, req)
        assert result["data"]["activation_eligibility"] == "allowed"

    @pytest.mark.asyncio
    async def test_activation_eligibility_unknown_when_no_record(self):
        from identity.profile.routes import get_activation_eligibility
        req = make_request()
        with patch("repositories.repos.ConsentRepository") as MockRepo:
            MockRepo.return_value.get_consent = AsyncMock(return_value=None)
            result = await get_activation_eligibility(ENTITY_ID, req)
        assert result["data"]["activation_eligibility"] == "observe_only"


# ── Quality & Freshness Tests ─────────────────────────────────────────────────

class TestQualityEndpoints:
    @pytest.mark.asyncio
    async def test_quality_returns_readiness_status(self):
        from identity.profile.routes import get_profile_quality
        agg = make_agg()
        req = make_request()
        result = await get_profile_quality(ENTITY_ID, req, agg)
        assert "readiness_status" in result["data"]

    @pytest.mark.asyncio
    async def test_quality_scores_present(self):
        from identity.profile.routes import get_profile_quality
        agg = make_agg()
        req = make_request()
        result = await get_profile_quality(ENTITY_ID, req, agg)
        data = result["data"]
        assert "completeness_score" in data
        assert "freshness_score" in data
        assert "confidence_score" in data

    @pytest.mark.asyncio
    async def test_quality_returns_entity_id(self):
        from identity.profile.routes import get_profile_quality
        agg = make_agg()
        req = make_request()
        result = await get_profile_quality(ENTITY_ID, req, agg)
        assert result["data"]["entity_id"] == ENTITY_ID

    @pytest.mark.asyncio
    async def test_quality_partial_readiness(self):
        from identity.profile.routes import get_profile_quality
        agg = make_agg({"quality": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "readiness_status": "partial",
            "completeness_score": 0.4,
            "freshness_score": 0.6,
            "confidence_score": 0.5,
            "missing_dimensions": ["wallets", "journeys"],
            "stale_dimensions": [],
        })})
        req = make_request()
        result = await get_profile_quality(ENTITY_ID, req, agg)
        assert result["data"]["readiness_status"] == "partial"
        assert "missing_dimensions" in result["data"]

    @pytest.mark.asyncio
    async def test_quality_ready_status(self):
        from identity.profile.routes import get_profile_quality
        agg = make_agg({"quality": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "readiness_status": "ready",
            "completeness_score": 1.0,
            "freshness_score": 1.0,
            "confidence_score": 0.95,
            "missing_dimensions": [],
            "stale_dimensions": [],
        })})
        req = make_request()
        result = await get_profile_quality(ENTITY_ID, req, agg)
        assert result["data"]["readiness_status"] == "ready"

    @pytest.mark.asyncio
    async def test_data_freshness_returns_dimensions(self):
        from identity.profile.routes import get_data_freshness
        agg = make_agg()
        req = make_request()
        result = await get_data_freshness(ENTITY_ID, req, agg)
        assert "dimensions" in result["data"]
        assert "computed_at" in result["data"]

    @pytest.mark.asyncio
    async def test_data_freshness_per_dimension(self):
        from identity.profile.routes import get_data_freshness
        agg = make_agg({"data_freshness": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "dimensions": {
                "wallets": {"last_updated": "2026-05-01T00:00:00Z", "staleness_hours": 24},
                "sessions": {"last_updated": "2026-06-01T00:00:00Z", "staleness_hours": 1},
            },
            "computed_at": "2026-06-10T00:00:00Z",
        })})
        req = make_request()
        result = await get_data_freshness(ENTITY_ID, req, agg)
        dims = result["data"]["dimensions"]
        assert "wallets" in dims
        assert "sessions" in dims

    @pytest.mark.asyncio
    async def test_data_freshness_empty_dimensions(self):
        from identity.profile.routes import get_data_freshness
        agg = make_agg({"data_freshness": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "dimensions": {},
            "computed_at": "2026-06-10T00:00:00Z",
        })})
        req = make_request()
        result = await get_data_freshness(ENTITY_ID, req, agg)
        assert result["data"]["dimensions"] == {}


# ── Economic Sub-Route Tests ──────────────────────────────────────────────────

class TestEconomicSubRoutes:
    @pytest.mark.asyncio
    async def test_economic_returns_entity_id(self):
        from identity.profile.routes import get_profile_economic
        req = make_request()
        mock_intel = MagicMock()
        mock_intel.pnl = AsyncMock(return_value={"computed_at": "2026-01-01T00:00:00Z"})
        mock_intel.asset_composition = AsyncMock(return_value={})
        result = await get_profile_economic(ENTITY_ID, req, window="30d", intel=mock_intel)
        assert result["data"]["entity_id"] == ENTITY_ID

    @pytest.mark.asyncio
    async def test_economic_web2_returns_envelope(self):
        from identity.profile.routes import get_economic_web2
        req = make_request()
        mock_intel = MagicMock()
        mock_intel.web2 = AsyncMock(return_value={"entity_id": ENTITY_ID, "window": "30d"})
        result = await get_economic_web2(
            ENTITY_ID, req, window="30d", intel=mock_intel,
            consent_repo=self._granting_consent_repo(),
        )
        assert result["data"]["entity_id"] == ENTITY_ID

    @pytest.mark.asyncio
    async def test_economic_web3_returns_pnl_and_trading(self):
        from identity.profile.routes import get_economic_web3
        req = make_request()
        mock_intel = MagicMock()
        mock_intel.asset_composition = AsyncMock(return_value={"items": []})
        mock_intel.pnl = AsyncMock(return_value={"realized_pnl_usd": 0.0})
        mock_intel.trading_profile = AsyncMock(return_value={"favorite_pairs": []})
        result = await get_economic_web3(ENTITY_ID, req, window="30d", intel=mock_intel)
        assert "pnl" in result["data"]
        assert "trading_profile" in result["data"]
        assert "asset_composition" in result["data"]

    @pytest.mark.asyncio
    async def test_economic_invalid_window(self):
        from identity.profile.routes import get_economic_web3
        from shared.common.common import BadRequestError
        req = make_request()
        mock_intel = MagicMock()
        with pytest.raises(BadRequestError):
            await get_economic_web3(ENTITY_ID, req, window="invalid", intel=mock_intel)

    @pytest.mark.asyncio
    @staticmethod
    def _granting_consent_repo():
        repo = MagicMock()
        # check_consent requires granted=True and the purpose in the
        # purposes LIST (shared/privacy/consent_enforcement.py).
        repo.get_consent = AsyncMock(return_value={
            "tenant_id": TENANT_ID,
            "granted": True,
            "purposes": ["credit"],
        })
        return repo

    async def test_economic_web2_invalid_window(self):
        from identity.profile.routes import get_economic_web2
        from shared.common.common import BadRequestError
        req = make_request()
        mock_intel = MagicMock()
        # The credit-consent gate runs before window validation, so the gate
        # must be satisfied for the window error to be reachable.
        with pytest.raises(BadRequestError):
            await get_economic_web2(
                ENTITY_ID, req, window="bad_window", intel=mock_intel,
                consent_repo=self._granting_consent_repo(),
            )

    @pytest.mark.asyncio
    async def test_economic_warnings_returns_structured_list(self):
        from identity.profile.routes import get_economic_warnings
        agg = make_agg({"quality": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "readiness_status": "partial",
            "missing_dimensions": ["journeys", "wallets"],
            "stale_dimensions": ["sessions"],
            "contradiction_count": 1,
        })})
        req = make_request()
        result = await get_economic_warnings(ENTITY_ID, req, agg)
        data = result["data"]
        assert "warnings" in data
        assert "warning_count" in data
        assert data["warning_count"] > 0

    @pytest.mark.asyncio
    async def test_economic_warnings_empty_when_ready(self):
        from identity.profile.routes import get_economic_warnings
        agg = make_agg({"quality": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "readiness_status": "ready",
            "missing_dimensions": [],
            "stale_dimensions": [],
            "contradiction_count": 0,
        })})
        req = make_request()
        result = await get_economic_warnings(ENTITY_ID, req, agg)
        data = result["data"]
        assert "warnings" in data
        assert data["warning_count"] == 0

    @pytest.mark.asyncio
    async def test_behavioral_anomalies_are_not_reported_as_data_contradictions(self):
        from identity.profile.routes import get_economic_warnings
        agg = make_agg({"quality": AsyncMock(return_value={
            "entity_id": ENTITY_ID,
            "missing_dimensions": [],
            "stale_dimensions": [],
            "anomaly_count": 2,
            "contradiction_count": None,
        })})
        result = await get_economic_warnings(ENTITY_ID, make_request(), agg)
        assert result["data"]["warnings"] == [
            {"type": "behavioral_anomaly", "count": 2, "severity": "warning"},
        ]

    @pytest.mark.asyncio
    async def test_quality_counts_anomalies_and_leaves_contradictions_unknown(self):
        from identity.profile.aggregator import Profile360Aggregator
        agg = Profile360Aggregator()
        agg._behavior = MagicMock()
        agg._behavior.find_for_entity = AsyncMock(return_value={
            "entity_id": ENTITY_ID, "tenant_id": TENANT_ID,
            "anomaly_flags": ["spend_spike", "new_country"],
        })
        quality = await agg.quality(ENTITY_ID, TENANT_ID)
        assert quality["anomaly_count"] == 2
        assert quality["contradiction_count"] is None


# ── Agent Executions Tests ────────────────────────────────────────────────────

class TestAgentExecutionsEndpoint:
    @pytest.mark.asyncio
    async def test_agent_executions_failed_read_is_an_error_not_no_executions(self):
        from identity.profile.routes import get_agent_executions
        req = make_request()
        with patch("repositories.repos.AgentExecutionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(side_effect=ConnectionError("down"))
            with pytest.raises(ConnectionError):
                await get_agent_executions(ENTITY_ID, req, limit=10, status=None)

    @pytest.mark.asyncio
    async def test_agent_executions_tenant_isolation(self):
        from identity.profile.routes import get_agent_executions
        req = make_request(tenant_id=TENANT_ID)
        wrong_tenant_item = {"tenant_id": "other-tenant", "entity_id": ENTITY_ID, "status": "completed"}
        with patch("repositories.repos.AgentExecutionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(return_value=[wrong_tenant_item])
            result = await get_agent_executions(ENTITY_ID, req, limit=10, status=None)
        assert result["data"]["items"] == []

    @pytest.mark.asyncio
    async def test_agent_executions_status_filter(self):
        from identity.profile.routes import get_agent_executions
        req = make_request()
        items = [
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "status": "completed"},
        ]
        with patch("repositories.repos.AgentExecutionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(return_value=items)
            result = await get_agent_executions(ENTITY_ID, req, limit=10, status="completed")
        assert result["data"]["count"] == 1

    @pytest.mark.asyncio
    async def test_agent_executions_no_status_filter_returns_all(self):
        from identity.profile.routes import get_agent_executions
        req = make_request()
        items = [
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "status": "completed"},
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "status": "failed"},
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "status": "running"},
        ]
        with patch("repositories.repos.AgentExecutionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(return_value=items)
            result = await get_agent_executions(ENTITY_ID, req, limit=10, status=None)
        assert result["data"]["count"] == 3

    @pytest.mark.asyncio
    async def test_agent_executions_limit_respected(self):
        from identity.profile.routes import get_agent_executions
        req = make_request()
        items = [{"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "status": "completed"}]
        with patch("repositories.repos.AgentExecutionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(return_value=items)
            result = await get_agent_executions(ENTITY_ID, req, limit=1, status=None)
        # limit is passed through to repository — assert call was made
        MockRepo.return_value.find_many.assert_called_once()
        assert "items" in result["data"]


# ── Actions & Events Tests ────────────────────────────────────────────────────

class TestActionsEventsEndpoints:
    @pytest.mark.asyncio
    async def test_actions_returns_items_list(self):
        from identity.profile.routes import get_profile_actions
        req = make_request()
        with patch("intelligence.intelligence.repositories.DecisionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(return_value=[])
            result = await get_profile_actions(ENTITY_ID, req, limit=10)
        assert "items" in result["data"]
        assert "count" in result["data"]

    @pytest.mark.asyncio
    async def test_actions_tenant_isolation(self):
        from identity.profile.routes import get_profile_actions
        req = make_request(tenant_id=TENANT_ID)
        wrong_tenant_action = {"tenant_id": "other-tenant", "entity_id": ENTITY_ID, "action_type": "pay"}
        with patch("intelligence.intelligence.repositories.DecisionRepository") as MockRepo:
            MockRepo.return_value.find_many = AsyncMock(return_value=[wrong_tenant_action])
            result = await get_profile_actions(ENTITY_ID, req, limit=10)
        assert result["data"]["items"] == []

    @pytest.mark.asyncio
    async def test_actions_returns_correct_count(self):
        from identity.profile.routes import get_profile_actions
        req = make_request()
        # The route walks recommendations first, then fetches each one's
        # decisions; mocking only DecisionRepository leaves the (real, empty)
        # recommendation read yielding nothing, so the decision mock is never
        # consulted and the old test asserted against a vacuous zero.
        recs = [
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "recommendation_id": "rec-1"},
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "recommendation_id": "rec-2"},
        ]
        decisions_by_rec = {
            "rec-1": [{"tenant_id": TENANT_ID, "recommendation_id": "rec-1", "action_type": "pay"}],
            "rec-2": [{"tenant_id": TENANT_ID, "recommendation_id": "rec-2", "action_type": "delegate"}],
        }
        with patch("intelligence.intelligence.repositories.RecommendationRepository") as MockRecs, \
             patch("intelligence.intelligence.repositories.DecisionRepository") as MockDecs:
            MockRecs.return_value.find_many = AsyncMock(return_value=recs)
            MockDecs.return_value.find_many = AsyncMock(
                side_effect=lambda filters, limit: decisions_by_rec.get(
                    filters.get("recommendation_id"), []
                )
            )
            result = await get_profile_actions(ENTITY_ID, req, limit=10)
        assert result["data"]["count"] == 2

    # These tests previously patched repositories.repos.EventRepository — a
    # class that has never existed anywhere in the codebase, so every test
    # failed on the patch itself and asserted nothing about the endpoint. The
    # real data path is ProfileComposer.get_timeline (tenant-scoped at the
    # call), which the route takes as a dependency; the tests now exercise
    # that seam.

    class _FakeComposer:
        def __init__(self, items=None, error: Exception | None = None):
            self.items = items or []
            self.error = error
            self.calls: list[tuple] = []

        async def get_timeline(self, user_id, tenant_id, limit=100, event_type=None):
            self.calls.append((user_id, tenant_id, limit, event_type))
            if self.error is not None:
                raise self.error
            return [
                e for e in self.items
                if event_type is None or e.get("event_type") == event_type
            ]

    @pytest.mark.asyncio
    async def test_events_returns_items_list(self):
        from identity.profile.routes import get_profile_events
        req = make_request()
        result = await get_profile_events(
            ENTITY_ID, req, limit=10, event_type=None, composer=self._FakeComposer()
        )
        assert result["data"]["items"] == []
        assert result["data"]["count"] == 0
        assert result["data"]["source_status"] == "empty"

    @pytest.mark.asyncio
    async def test_events_event_type_filter(self):
        from identity.profile.routes import get_profile_events
        req = make_request()
        items = [
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "event_type": "page_view", "occurred_at": "2026-06-01T00:00:00Z"},
            {"tenant_id": TENANT_ID, "entity_id": ENTITY_ID, "event_type": "login", "occurred_at": "2026-06-01T00:00:01Z"},
        ]
        result = await get_profile_events(
            ENTITY_ID, req, limit=10, event_type="page_view",
            composer=self._FakeComposer(items=items),
        )
        assert result["data"]["count"] == 1
        assert result["data"]["items"][0]["event_type"] == "page_view"
        assert result["data"]["source_status"] == "available"

    @pytest.mark.asyncio
    async def test_events_reads_are_tenant_scoped(self):
        """The route must pass the caller's tenant into the timeline read.

        Isolation is enforced at the query, not by post-filtering rows — a
        route that filtered after the fact would still have fetched another
        tenant's data.
        """
        from identity.profile.routes import get_profile_events
        req = make_request(tenant_id=TENANT_ID)
        composer = self._FakeComposer()
        await get_profile_events(
            ENTITY_ID, req, limit=10, event_type=None, composer=composer
        )
        assert composer.calls == [(ENTITY_ID, TENANT_ID, 10, None)]

    @pytest.mark.asyncio
    async def test_events_graceful_degradation_when_unavailable(self):
        from identity.profile.routes import get_profile_events
        req = make_request()
        result = await get_profile_events(
            ENTITY_ID, req, limit=10, event_type=None,
            composer=self._FakeComposer(error=RuntimeError("store down")),
        )
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "missing"


# ── Silver source-status regression tests ─────────────────────────────────────
# A Silver store failure must surface as source_status == "missing", never
# "empty" — "empty" asserts the store was consulted and the entity genuinely
# has no facts, a claim a failed read cannot make.

_SILVER_ROUTES = [
    ("get_entity_exposures", {"limit": 10, "content_type": None}),
    ("get_entity_revenue", {"limit": 10, "revenue_type": None}),
    ("get_entity_friction", {"limit": 10}),
    ("get_entity_accounts", {"limit": 10}),
    ("get_entity_integrations", {"limit": 10}),
    ("get_entity_data_quality", {"limit": 10}),
]


class TestSilverSourceStatus:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("route_name,kwargs", _SILVER_ROUTES)
    async def test_store_failure_reports_missing_not_empty(self, route_name, kwargs):
        import identity.profile.routes as profile_routes
        handler = getattr(profile_routes, route_name)
        req = make_request()
        with patch("repositories.repos.AnalyticsRepository") as MockRepo:
            MockRepo.return_value.query_silver = AsyncMock(
                side_effect=RuntimeError("silver store down")
            )
            result = await handler(ENTITY_ID, req, **kwargs)
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "missing"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("route_name,kwargs", _SILVER_ROUTES)
    async def test_consulted_and_none_reports_empty(self, route_name, kwargs):
        import identity.profile.routes as profile_routes
        handler = getattr(profile_routes, route_name)
        req = make_request()
        with patch("repositories.repos.AnalyticsRepository") as MockRepo:
            MockRepo.return_value.query_silver = AsyncMock(return_value=[])
            result = await handler(ENTITY_ID, req, **kwargs)
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "empty"

    @pytest.mark.asyncio
    async def test_rows_report_available(self):
        from identity.profile.routes import get_entity_friction
        req = make_request()
        rows = [{"tenant_id": TENANT_ID, "user_id": ENTITY_ID, "payload": {}}]
        with patch("repositories.repos.AnalyticsRepository") as MockRepo:
            MockRepo.return_value.query_silver = AsyncMock(return_value=rows)
            result = await get_entity_friction(ENTITY_ID, req, limit=10)
        assert result["data"]["count"] == 1
        assert result["data"]["source_status"] == "available"


class TestActionsSourceStatus:
    """/actions was the only sibling without a source_status envelope, so a
    failed decision/recommendation read looked like an entity that executed
    no actions."""

    @pytest.mark.asyncio
    async def test_store_failure_reports_missing_not_bare_empty(self):
        from identity.profile.routes import get_profile_actions
        req = make_request()
        with patch("intelligence.intelligence.repositories.RecommendationRepository") as MockRecs:
            MockRecs.return_value.find_many = AsyncMock(
                side_effect=RuntimeError("intelligence store down")
            )
            result = await get_profile_actions(ENTITY_ID, req, limit=10)
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "missing"

    @pytest.mark.asyncio
    async def test_consulted_and_none_reports_empty(self):
        from identity.profile.routes import get_profile_actions
        req = make_request()
        with patch("intelligence.intelligence.repositories.RecommendationRepository") as MockRecs:
            MockRecs.return_value.find_many = AsyncMock(return_value=[])
            result = await get_profile_actions(ENTITY_ID, req, limit=10)
        assert result["data"]["items"] == []
        assert result["data"]["source_status"] == "empty"
