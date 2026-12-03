"""Customer-session lifecycle and authoritative authorization tests."""
from __future__ import annotations

import pytest

from middleware.middleware import _resolve_session_token
from repositories.repos import AdminRepository, UserRepository, reset_in_memory_stores
from tenancy.auth.sessions.service import SessionService
from shared.auth.auth import PlanTier, Role


@pytest.fixture(autouse=True)
def clean_stores():
    reset_in_memory_stores()


async def _principal(*, plan: str = "beta", role: str = "admin", permissions=None):
    await AdminRepository().insert("tenant-a", {
        "status": "active", "plan_tier": plan, "name": "Acme"
    })
    await UserRepository().insert("user-a", {
        "tenant_id": "tenant-a",
        "status": "active",
        "membership_status": "active",
        "role": role,
        "permissions": permissions or ["read", "write", "billing"],
    })


@pytest.mark.asyncio
async def test_session_context_rehydrates_mutable_plan_role_and_permissions():
    await _principal()
    service = SessionService()
    issued = await service.create_session("tenant-a", "user-a")

    context = await _resolve_session_token(issued.token)
    assert context is not None
    assert context.plan_tier is PlanTier.BETA
    assert context.role is Role.ADMIN
    assert context.permissions == ["read", "write", "billing"]

    await AdminRepository().update("tenant-a", {"plan_tier": "alpha"})
    await UserRepository().update("user-a", {
        "role": "viewer", "permissions": ["read"]
    })
    changed = await _resolve_session_token(issued.token)
    assert changed is not None
    assert changed.plan_tier is PlanTier.ALPHA
    assert changed.role is Role.VIEWER
    assert changed.permissions == ["read"]


@pytest.mark.asyncio
async def test_session_authority_fails_closed_without_plan_or_principal():
    service = SessionService()
    issued = await service.create_session("tenant-missing", "user-missing")
    assert await _resolve_session_token(issued.token) is None


@pytest.mark.asyncio
async def test_session_listing_redacts_hash_and_revocation_is_tenant_scoped():
    service = SessionService()
    first = await service.create_session("tenant-a", "user-a")
    second = await service.create_session("tenant-a", "user-a")
    foreign = await service.create_session("tenant-b", "user-b")

    sessions, total = await service.list_for_tenant("tenant-a", limit=1)
    assert total == 2
    assert len(sessions) == 1
    assert "token_hash" not in sessions[0]
    assert not await service.revoke_for_tenant("tenant-a", foreign.session_id)

    assert await service.revoke_for_tenant("tenant-a", first.session_id)
    assert await service.revoke_other_sessions("tenant-a", first.session_id) == 1
    listed, _ = await service.list_for_tenant("tenant-a")
    assert {record["status"] for record in listed} == {"revoked"}
    assert (await service.list_for_tenant("tenant-b"))[1] == 1


@pytest.mark.asyncio
async def test_one_persons_session_actions_never_touch_a_teammates_sessions():
    """Self-service listing and revocation are scoped to the caller, not the whole tenant."""
    service = SessionService()
    mine = await service.create_session("tenant-a", "user-a")
    my_other = await service.create_session("tenant-a", "user-a")
    teammate = await service.create_session("tenant-a", "user-b")

    listed, total = await service.list_for_tenant("tenant-a", principal_id="user-a")
    assert total == 2 and {s["id"] for s in listed} == {mine.session_id, my_other.session_id}

    # A teammate's session reads as not found, and is left active.
    assert not await service.revoke_for_tenant("tenant-a", teammate.session_id, principal_id="user-a")

    # Signing out my other sessions signs out only mine.
    assert await service.revoke_other_sessions("tenant-a", mine.session_id, principal_id="user-a") == 1
    statuses = {s["id"]: s["status"] for s in (await service.list_for_tenant("tenant-a"))[0]}
    assert statuses == {mine.session_id: "active", my_other.session_id: "revoked", teammate.session_id: "active"}


@pytest.mark.asyncio
async def test_signing_a_member_out_reaches_sessions_beyond_a_page_of_history():
    service = SessionService()
    issued = await service.create_session("tenant-a", "user-a")
    # 1,000 newer, already-revoked sessions must not hide the older active one.
    for index in range(1000):
        await service._repo.insert(f"old-{index}", {
            "tenant_id": "tenant-a", "principal_id": "user-a", "status": "revoked",
            "created_at": f"2999-01-01T00:00:{index % 60:02d}+00:00",
        })
    second = await service.create_session("tenant-a", "user-a")

    assert await service.revoke_all_for_principal("tenant-a", "user-a") == 2
    for session in (issued, second):
        record = await service._repo.find_by_id(session.session_id)
        assert record["status"] == "revoked"
