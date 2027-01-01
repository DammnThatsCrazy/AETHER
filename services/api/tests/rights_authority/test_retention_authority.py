"""WO-01: the retention authority decides from stored authorities (blueprint §9)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from repositories.repos import reset_in_memory_stores
from tenancy.rights_authority import retention_authority as RA

T = "tenant-retention"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


def _lifecycle():
    from shared.storage.lifecycle import StorageLifecycle

    return StorageLifecycle()


async def test_a_legal_hold_outranks_the_storage_policy():
    lifecycle = _lifecycle()
    await lifecycle.place_hold(T, reason="litigation", resource_type="bronze_sdk_events")
    decision = await RA.resolve_retention(T, "bronze_sdk_events", lifecycle=lifecycle)
    assert decision.action == "legal_hold" and decision.basis == "level_2_legal_hold"
    assert not decision.allows_removal
    # Without the hold the storage policy decides.
    other = await RA.resolve_retention("tenant-no-hold", "bronze_sdk_events", lifecycle=lifecycle)
    assert other.action == "hard_delete" and other.basis == "level_8_storage_policy"
    assert other.allows_removal


async def test_a_subject_scoped_hold_binds_only_that_subject_for_a_subject_decision():
    lifecycle = _lifecycle()
    await lifecycle.place_hold(T, reason="claim", resource_type="bronze_sdk_events", subject_ref="p-1")
    held = await RA.resolve_retention(T, "bronze_sdk_events", subject_ref="p-1", lifecycle=lifecycle)
    free = await RA.resolve_retention(T, "bronze_sdk_events", subject_ref="p-2", lifecycle=lifecycle)
    swept = await RA.resolve_retention(T, "bronze_sdk_events", lifecycle=lifecycle)  # not subject-scoped
    assert held.action == "legal_hold" and free.action == "hard_delete" and swept.action == "legal_hold"


@pytest.mark.parametrize("resource_type,action", [
    ("agent_invocation_claims", "preserve"),        # legal retention class
    ("comms_sync_runs", "preserve"),                # delete_behavior preserve
    ("consent_receipts", "preserve"),               # legal class, tombstone behavior
    ("provider_credential_versions", "tombstone"),  # standard tombstone
])
async def test_the_storage_policy_level_follows_retention_class_and_delete_behavior(resource_type, action):
    decision = await RA.resolve_retention(T, resource_type, lifecycle=_lifecycle(), persist=False)
    assert (decision.action, decision.basis) == (action, "level_8_storage_policy")


async def test_a_terminated_grant_deletes_and_an_active_silent_grant_is_not_decisive():
    revoked = SimpleNamespace(data_rights_grant_id="g-1", status="revoked", revoked_at="2026-11-01T00:00:00Z")
    decision = await RA.resolve_retention(T, "provider_credential_versions", grant=revoked,
                                          lifecycle=_lifecycle(), persist=False)
    assert (decision.action, decision.basis) == ("delete", "level_5_grant")
    assert decision.inputs["grant"]["basis"] == "grant_terminated"

    active = SimpleNamespace(data_rights_grant_id="g-2", status="active", revoked_at=None,
                             retention_authority=None, termination_authority=None)
    decision = await RA.resolve_retention(T, "provider_credential_versions", grant=active,
                                          lifecycle=_lifecycle(), persist=False)
    assert decision.basis == "level_8_storage_policy"  # fell through: the grant said nothing


async def test_the_grants_own_retention_authority_decides_at_the_grant_level():
    grant = SimpleNamespace(data_rights_grant_id="g-3", status="active", revoked_at=None,
                            retention_authority=SimpleNamespace(lifecycle_defaults=["preserve"]),
                            termination_authority=None)
    decision = await RA.resolve_retention(T, "bronze_sdk_events", grant=grant,
                                          lifecycle=_lifecycle(), persist=False)
    assert (decision.action, decision.basis) == ("preserve", "level_5_grant")


async def test_nothing_known_falls_to_the_retention_safe_platform_default_and_names_missing_levels():
    decision = await RA.resolve_retention(T, None, persist=False)
    assert (decision.action, decision.basis) == ("preserve", "level_9_platform_default")
    assert set(decision.unavailable_levels) == set(RA.UNAVAILABLE_LEVELS)


async def test_the_rights_decision_records_the_authoritys_retention_not_a_placeholder():
    from connectors.integrations.data_rights.models import DataRightsGrantCreate
    from connectors.integrations.data_rights.service import data_rights_service
    from tenancy.rights_authority.contracts import RightsDecisionRequest
    from tenancy.rights_authority.resolver import EffectiveRightsResolver

    grant = await data_rights_service.create_grant(DataRightsGrantCreate(
        tenant_id=T, source_id="src-ret", connector_id="csv_import", connector_class="tenant_import",
        data_category="customer", raw_data_owner="tenant", source_relationship="organization_system",
        tenant_lake_allowed=True, tenant_graph_allowed=True, tenant_insights_allowed=True,
        legal_basis="contract"), granted_by_user_id="admin")
    resolver = EffectiveRightsResolver()
    decision = await resolver.resolve_request(RightsDecisionRequest(
        tenant_id=T, source_id="src-ret", artifact_ref="a-1", artifact_class="bronze_sdk_events",
        actor="u", actor_role="tenant_reader", requested_use="render_insights",
        purpose="tenant_projection_read", destination="tenant_internal"))
    assert decision.retention == "hard_delete"
    assert "lifecycle:level_8_storage_policy" in decision.evidence_refs
    assert decision.retention not in ("per_policy", "governed")
    assert grant.data_rights_grant_id in decision.source_grant_refs


async def test_the_sweep_records_decisions_in_shadow_and_skips_disallowed_removal_in_enforce(monkeypatch):
    lifecycle = _lifecycle()
    report: dict = {}
    monkeypatch.setenv(RA.ROLLOUT_ENV_VAR, "off")
    assert await lifecycle._retention_authority_allows(T, "bronze_sdk_events", report) is True  # noqa: SLF001
    assert "retention_authority" not in report

    monkeypatch.setenv(RA.ROLLOUT_ENV_VAR, "shadow")
    assert await lifecycle._retention_authority_allows(T, "bronze_sdk_events", report) is True  # noqa: SLF001
    assert report["retention_authority"]["decisions"] == 1
    assert report["retention_authority"]["bases"] == {"level_8_storage_policy": 1}

    async def preserve(*_a, **_k):
        return RA.RetentionDecision(tenant_id=T, resource_type="bronze_sdk_events", action="preserve",
                                    basis="level_5_grant", reason_codes=("grant_rule",))
    monkeypatch.setattr(RA, "resolve_retention", preserve)
    shadow_report: dict = {}
    assert await lifecycle._retention_authority_allows(T, "bronze_sdk_events", shadow_report) is True  # noqa: SLF001
    assert shadow_report["retention_authority"]["would_block"] == 1
    monkeypatch.setenv(RA.ROLLOUT_ENV_VAR, "enforce")
    enforce_report: dict = {}
    assert await lifecycle._retention_authority_allows(T, "bronze_sdk_events", enforce_report) is False  # noqa: SLF001
    assert enforce_report["retention_authority"]["blocked"] == 1

    async def broken(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(RA, "resolve_retention", broken)
    assert await lifecycle._retention_authority_allows(T, "bronze_sdk_events", {}) is False  # noqa: SLF001
    monkeypatch.setenv(RA.ROLLOUT_ENV_VAR, "shadow")
    assert await lifecycle._retention_authority_allows(T, "bronze_sdk_events", {}) is True  # noqa: SLF001


async def test_the_sweep_decides_per_source_and_keeps_an_event_for_its_own_class(monkeypatch):
    """One tenant, one sweep: every row follows its own source's grant and its own event class."""
    from datetime import datetime, timedelta, timezone

    from connectors.integrations.data_rights.service import data_rights_service
    from repositories.repos import _IN_MEMORY_STORES

    now = datetime(2029, 1, 1, tzinfo=timezone.utc)

    def grant(source, **extra):
        return SimpleNamespace(data_rights_grant_id=f"g-{source}", source_id=source, status="active",
                               revoked_at=None, retention_authority=None, termination_authority=None, **extra)

    keep = grant("keeps")
    keep.retention_authority = SimpleNamespace(lifecycle_defaults=["retain"])
    gone = grant("withdrawn")
    gone.status, gone.revoked_at = "revoked", "2028-01-01T00:00:00+00:00"
    grants = {"keeps": keep, "withdrawn": gone}

    async def effective(_tenant, source):
        found = grants.get(source)
        return found if found and found.status == "active" else None

    async def listed(*, tenant_id):
        return list(grants.values())

    monkeypatch.setattr(data_rights_service, "get_effective_grant", effective)
    monkeypatch.setattr(data_rights_service, "list_grants", listed)

    def seed():
        rows = _IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})
        rows.clear()
        for key, kind, source, days in (
            ("plain", "page", None, 400), ("kept", "page", "keeps", 400),
            ("financial", "payment_completed", None, 400), ("old_financial", "payment_completed", None, 2600),
            ("withdrawn", "payment_completed", "withdrawn", 400),
        ):
            rows[key] = {"id": key, "event_id": key, "tenant_id": T,
                         "received_at": (now - timedelta(days=days)).isoformat(),
                         "payload": {"type": kind, "observation_envelope": {"rights": source and {"source_id": source}}}}
        return rows

    for mode, left in (("off", set()), ("shadow", set()), ("enforce", {"kept", "financial"})):
        monkeypatch.setenv(RA.ROLLOUT_ENV_VAR, mode)
        rows = seed()
        report = await _lifecycle().apply_retention("bronze_sdk_events", now=now)
        assert set(rows) == left, mode
        if mode != "off":
            assert report["retention_authority"]["would_block"] == 2
            assert report["retention_authority"]["bases"]["level_5_grant"] == 2


def test_a_class_window_that_passed_decides_nothing_and_an_unknown_event_has_none():
    from datetime import timedelta

    assert RA.event_class_running("payment_completed", timedelta(days=2000)) == "financial_7y"
    assert RA.event_class_running("payment_completed", timedelta(days=2600)) is None
    assert RA.event_class_running("never_registered", timedelta(days=1)) is None
