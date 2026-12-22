"""Tenant data-boundary fences in the identity resolver.

A tenant that raises a data category to a fence forbidding identity linking
(``electric`` or ``vault``) keeps that category's identifiers out of linking and
merging, exactly like a suppressed identifier. Categories the tenant has not
raised keep the resolver's own rules, and an unreadable fence store blocks
resolution instead of linking.
"""
from __future__ import annotations

import os
import sys

import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from governance.policy import fences  # noqa: E402
from identity.identity.models import IdentitySignalType, MergeDecision  # noqa: E402
from repositories.repos import reset_in_memory_stores  # noqa: E402
from tests.identity.test_resolution_replay import (  # noqa: E402
    LINK_CONSENT,
    _build_resolver,
    _make_two_email_fragments,
)

TENANT = "tenant_fenced_identity"


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    fences.fence_resolver.clear_cache()
    yield
    fences.fence_resolver.clear_cache()


def _event(email_hash: str, tenant: str = TENANT) -> dict:
    return {
        "event_id": "evt-fence-1",
        "tenant_id": tenant,
        "context": {"consent": LINK_CONSENT},
        "_pre_hashed_signals": [{"type": "email_hash", "hash": email_hash}],
    }


async def _raise(category: str, fence: str, tenant: str = TENANT) -> None:
    await fences.fence_resolver.set_override(
        tenant_id=tenant, data_category=category, fence=fence, actor_id="admin-1",
    )


@pytest.mark.asyncio
async def test_unraised_category_links_as_before():
    resolver, repo = _build_resolver()
    e1, e2, email_hash = await _make_two_email_fragments(repo, TENANT, "plain@example.com")

    decision = await resolver.resolve_event(_event(email_hash), TENANT)

    assert decision.canonical_entity_id in {e1, e2}
    assert "fence_unavailable" not in decision.reason_codes


@pytest.mark.asyncio
async def test_electric_fence_keeps_email_out_of_linking():
    resolver, repo = _build_resolver()
    e1, e2, email_hash = await _make_two_email_fragments(repo, TENANT, "fenced@example.com")
    await _raise("pii_hash", "electric")

    decision = await resolver.resolve_event(_event(email_hash), TENANT)

    assert decision.canonical_entity_id not in {e1, e2}
    assert decision.decision is not MergeDecision.MERGE
    # The two fragments stay separate: the fenced identifier never joined them.
    s1 = await repo.get_subject_by_canonical_entity_id(TENANT, e1)
    s2 = await repo.get_subject_by_canonical_entity_id(TENANT, e2)
    assert not (s1 or {}).get("merged_into_entity_id")
    assert not (s2 or {}).get("merged_into_entity_id")


@pytest.mark.asyncio
async def test_fence_of_one_tenant_does_not_reach_another():
    resolver, repo = _build_resolver()
    other = "tenant_unfenced_identity"
    e1, e2, email_hash = await _make_two_email_fragments(repo, other, "other@example.com")
    await _raise("pii_hash", "vault")  # raised for TENANT only

    decision = await resolver.resolve_event(_event(email_hash, other), other)

    assert decision.canonical_entity_id in {e1, e2}


@pytest.mark.asyncio
async def test_wrought_iron_raise_on_a_picket_category_still_links():
    resolver, repo = _build_resolver()
    e1, e2, email_hash = await _make_two_email_fragments(repo, TENANT, "iron@example.com")
    await _raise("pii_hash", "wrought_iron")  # wrought iron permits identity linking

    decision = await resolver.resolve_event(_event(email_hash), TENANT)

    assert decision.canonical_entity_id in {e1, e2}


@pytest.mark.asyncio
async def test_unreadable_fence_store_blocks_resolution(monkeypatch):
    resolver, repo = _build_resolver()
    _e1, _e2, email_hash = await _make_two_email_fragments(repo, TENANT, "broken@example.com")

    async def _broken(*_a, **_k):
        raise RuntimeError("fence store down")

    monkeypatch.setattr(fences.fence_resolver, "list_overrides", _broken)

    decision = await resolver.resolve_event(_event(email_hash), TENANT)

    assert decision.decision is MergeDecision.BLOCKED
    assert decision.blocked_reason == "fence_unavailable"


def test_identity_signal_types_map_to_matrix_categories():
    # Every identity signal the resolver emits that the matrix fences resolves
    # to a category, so a tenant raise always reaches it.
    expected = {
        IdentitySignalType.EMAIL_HASH: "pii_hash",
        IdentitySignalType.EMAIL_OWNERSHIP_VERIFIED: "pii_hash",
        IdentitySignalType.PHONE_HASH: "pii_hash",
        IdentitySignalType.WALLET_ADDRESS: "wallet",
        IdentitySignalType.WALLET_SIGNATURE_VERIFIED: "wallet",
        IdentitySignalType.DEVICE_FINGERPRINT: "fingerprint",
        IdentitySignalType.ANONYMOUS_ID: "pseudonymous",
        IdentitySignalType.USER_ID: "deterministic_identity",
        IdentitySignalType.COMMERCE_CUSTOMER_ID: "commerce",
    }
    for sig, cat in expected.items():
        assert fences.signal_category(sig.value) == cat, sig
