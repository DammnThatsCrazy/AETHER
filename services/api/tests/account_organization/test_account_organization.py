"""Focused account organization tests using only in-process test doubles."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from repositories.repos import reset_in_memory_stores
from tenancy.account_organization.models import (
    InvitationCreateRequest,
    MemberRoleUpdate,
    OrganizationProfileUpdate,
    OrganizationRole,
)
from tenancy.account_organization.repository import OrganizationRepository
from tenancy.account_organization.routes import (
    change_organization_member_role,
    create_organization_invitation,
    get_organization_profile,
    list_organization_invitations,
    list_organization_members,
    remove_organization_member,
    reset_organization_member_two_step,
    revoke_organization_member_sessions,
    revoke_organization_invitation,
    update_organization_profile,
)
from shared.auth.auth import Role, TenantContext
from shared.common.common import BadRequestError, ConflictError, ForbiddenError, NotFoundError


class FakeRequest:
    def __init__(self, tenant: TenantContext) -> None:
        self.state = SimpleNamespace(tenant=tenant)
        self.client = SimpleNamespace(host="203.0.113.7")
        self.headers = {"user-agent": "pytest"}


@pytest.fixture(autouse=True)
def isolated_memory(monkeypatch):
    monkeypatch.setenv("AETHER_ENV", "local")
    reset_in_memory_stores()


@pytest.fixture
async def organization():
    repo = OrganizationRepository()
    profile = await repo.create_profile(
        "tenant-a",
        owner_user_id="owner-a",
        name="Acme",
        slug="acme",
    )
    await repo.add_member(
        "tenant-a", user_id="owner-a", role="owner", email="owner@example.com"
    )
    return repo, profile


def request_for(user_id: str | None, role: str = "viewer", tenant_id: str = "tenant-a") -> FakeRequest:
    return FakeRequest(
        TenantContext(
            tenant_id=tenant_id,
            user_id=user_id,
            role=Role.VIEWER,
            permissions=["read"],
            organization_id=None,
        )
        if role == "viewer"
        else TenantContext(
            tenant_id=tenant_id,
            user_id=user_id,
            role=Role.ADMIN if role == "admin" else Role.VIEWER,
            permissions=["read", "write", "admin"],
            organization_id=None,
        )
    )


@pytest.mark.asyncio
async def test_repository_is_durable_and_tenant_scoped():
    repo = OrganizationRepository()
    first = await repo.create_profile("tenant-a", owner_user_id="owner-a", name="A")
    second = await repo.create_profile("tenant-b", owner_user_id="owner-b", name="B")
    await repo.add_member("tenant-a", user_id="a-user", role="member")
    await repo.add_member("tenant-b", user_id="b-user", role="member")

    assert (await repo.get_profile("tenant-a"))["id"] == first["id"]
    assert (await repo.get_profile("tenant-b"))["id"] == second["id"]
    assert {row["user_id"] for row in await repo.list_members("tenant-a", limit=50, offset=0)} == {"a-user"}
    with pytest.raises(ConflictError):
        await repo.create_profile("tenant-a", owner_user_id="other", name="duplicate")


@pytest.mark.asyncio
async def test_member_listing_is_paginated_and_does_not_cross_tenants(organization):
    repo, _ = organization
    for index in range(4):
        await repo.add_member("tenant-a", user_id=f"user-{index}", role="member")
    await repo.create_profile("tenant-b", owner_user_id="owner-b", name="Other")
    await repo.add_member("tenant-b", user_id="other-user", role="member")

    response = await list_organization_members(request_for("owner-a"), limit=2, offset=1)
    assert len(response["data"]) == 2
    assert response["pagination"] == {
        "total": 5,
        "limit": 2,
        "offset": 1,
        "has_more": True,
    }
    assert all(item["tenant_id"] == "tenant-a" for item in response["data"])


@pytest.mark.asyncio
async def test_permissions_are_role_specific(organization):
    repo, _ = organization
    member = await repo.add_member("tenant-a", user_id="member-a", role="member")
    viewer = await repo.add_member("tenant-a", user_id="viewer-a", role="viewer")

    assert (await get_organization_profile(request_for("viewer-a")))["data"]["name"] == "Acme"
    assert (await list_organization_members(request_for("member-a"), limit=10, offset=0))["pagination"]["total"] == 3

    with pytest.raises(ForbiddenError):
        await update_organization_profile(
            request_for("member-a"), OrganizationProfileUpdate(name="Nope")
        )
    with pytest.raises(ForbiddenError):
        await create_organization_invitation(
            request_for("viewer-a"), InvitationCreateRequest(email="new@example.com")
        )

    admin = await repo.add_member("tenant-a", user_id="admin-a", role="admin")
    updated = await update_organization_profile(
        request_for("admin-a"), OrganizationProfileUpdate(description="Updated")
    )
    assert updated["data"]["description"] == "Updated"
    assert member["role"] == "member" and viewer["role"] == "viewer"


@pytest.mark.asyncio
async def test_invitation_lifecycle_redacts_secret_and_expires(organization):
    repo, _ = organization
    created = await create_organization_invitation(
        request_for("owner-a"),
        InvitationCreateRequest(email="Invitee@Example.com", role=OrganizationRole.MEMBER),
    )
    invitation = created["data"]
    assert invitation["email"] == "invitee@example.com"
    assert len(invitation["token"]) > 20
    assert "token_hash" not in invitation

    with pytest.raises(ConflictError):
        await create_organization_invitation(
            request_for("owner-a"), InvitationCreateRequest(email="invitee@example.com")
        )

    listed = await list_organization_invitations(request_for("owner-a"))
    assert "token" not in listed["data"][0]
    assert "token_hash" not in listed["data"][0]
    revoked = await revoke_organization_invitation(request_for("owner-a"), invitation["invitation_id"])
    assert revoked["data"]["status"] == "revoked"

    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    expired = await repo.create_invitation(
        "tenant-a",
        {
            "email": "expired@example.com",
            "role": "member",
            "status": "pending",
            "invited_by": "owner-a",
            "expires_at": past,
            "token_hash": "digest-only",
        },
    )
    listed = await list_organization_invitations(request_for("owner-a"))
    expired_row = next(row for row in listed["data"] if row["invitation_id"] == expired["invitation_id"])
    assert expired_row["status"] == "expired"


@pytest.mark.asyncio
async def test_owner_transfer_and_removal_safeguards(organization):
    repo, _ = organization
    target = await repo.add_member("tenant-a", user_id="target-a", role="member")
    owner = await repo.get_active_member_by_user("tenant-a", "owner-a")

    with pytest.raises(ConflictError):
        await change_organization_member_role(
            request_for("owner-a"), owner["id"], MemberRoleUpdate(role=OrganizationRole.VIEWER)
        )
    with pytest.raises(ConflictError):
        await remove_organization_member(request_for("owner-a"), owner["id"])

    transferred = await change_organization_member_role(
        request_for("owner-a"), target["id"], MemberRoleUpdate(role=OrganizationRole.OWNER)
    )
    assert transferred["data"]["role"] == "owner"
    profile = await repo.get_profile("tenant-a")
    assert profile["owner_user_id"] == "target-a"
    assert (await repo.get_active_member_by_user("tenant-a", "owner-a"))["role"] == "admin"

    with pytest.raises(ConflictError):
        await change_organization_member_role(
            request_for("owner-a"), target["id"], MemberRoleUpdate(role=OrganizationRole.VIEWER)
        )


@pytest.mark.asyncio
async def test_tenant_admin_first_use_creates_the_profile_so_invitations_work():
    """Nothing else creates an organization profile, so without this every
    organization route (invitations included) 404s for every tenant."""
    admin = request_for("admin-b", role="admin", tenant_id="tenant-b")

    invitation = await create_organization_invitation(
        admin, InvitationCreateRequest(email="Advisor@Example.com", role="member")
    )

    profile = await OrganizationRepository().get_profile("tenant-b")
    assert profile["owner_user_id"] == "admin-b"
    assert invitation["data"]["email"] == "advisor@example.com"


@pytest.mark.asyncio
async def test_non_admin_cannot_create_a_missing_profile():
    from shared.common.common import NotFoundError

    with pytest.raises(NotFoundError):
        await get_organization_profile(request_for("viewer-c", role="viewer", tenant_id="tenant-c"))
    assert await OrganizationRepository().get_profile("tenant-c") is None


@pytest.mark.asyncio
async def test_principal_less_admin_key_does_not_create_an_ownerless_profile():
    """A legacy admin API key has no user; an ownerless organization could never
    be repaired, so creation waits for a principal-backed admin."""
    from shared.common.common import NotFoundError

    with pytest.raises(NotFoundError):
        await get_organization_profile(request_for(None, role="admin", tenant_id="tenant-d"))
    assert await OrganizationRepository().get_profile("tenant-d") is None


@pytest.mark.asyncio
async def test_role_change_and_removal_update_the_session_grant(organization):
    """Human sessions take role, permissions and membership status from the
    user record on every request, so membership changes must reach it."""
    from repositories.repos import UserRepository

    repo, _ = organization
    users = UserRepository()
    await users.insert("member-a", {
        "user_id": "member-a", "tenant_id": "tenant-a", "role": "admin",
        "permissions": ["read", "write", "ingest", "analytics", "billing", "admin"],
        "membership_status": "active",
    })
    await users.insert("other-tenant-user", {
        "user_id": "other-tenant-user", "tenant_id": "tenant-z", "role": "admin",
        "permissions": ["admin"], "membership_status": "active",
    })
    member = await repo.add_member("tenant-a", user_id="member-a", role="admin")
    foreign = await repo.add_member("tenant-a", user_id="other-tenant-user", role="admin")

    await change_organization_member_role(
        request_for("owner-a"), member["id"], MemberRoleUpdate(role=OrganizationRole.VIEWER)
    )
    user = await users.find_by_id("member-a")
    assert (user["role"], user["permissions"], user["membership_status"]) == (
        "viewer", ["read", "analytics"], "active"
    )

    await remove_organization_member(request_for("owner-a"), member["id"])
    user = await users.find_by_id("member-a")
    assert (user["permissions"], user["membership_status"]) == ([], "removed")

    # A user record of another tenant is never rewritten from this one.
    await remove_organization_member(request_for("owner-a"), foreign["id"])
    assert (await users.find_by_id("other-tenant-user"))["permissions"] == ["admin"]


@pytest.mark.asyncio
async def test_removing_a_member_deletes_the_agent_sessions_they_imported(organization):
    from actions.agent_sessions.store import AgentSessionStore

    repo, _ = organization
    sessions = AgentSessionStore().repo
    for row, tenant, person in (("a", "tenant-a", "leaver"), ("b", "tenant-a", "owner-a"), ("c", "tenant-z", "leaver")):
        await sessions.insert(row, {"tenant_id": tenant, "person_id": person, "digest": row})
    member = await repo.add_member("tenant-a", user_id="leaver", role="member")
    await remove_organization_member(request_for("owner-a"), member["id"])
    assert [await sessions.find_by_id(row) is not None for row in "abc"] == [False, True, True]


@pytest.mark.asyncio
async def test_ownership_transfer_grants_the_new_owner_admin(organization):
    from repositories.repos import UserRepository

    repo, _ = organization
    users = UserRepository()
    await users.insert("target-a", {
        "user_id": "target-a", "tenant_id": "tenant-a", "role": "viewer",
        "permissions": ["read", "analytics"], "membership_status": "active",
    })
    target = await repo.add_member("tenant-a", user_id="target-a", role="viewer")

    await change_organization_member_role(
        request_for("owner-a"), target["id"], MemberRoleUpdate(role=OrganizationRole.OWNER)
    )
    user = await users.find_by_id("target-a")
    assert user["role"] == "admin" and "admin" in user["permissions"]


@pytest.mark.asyncio
async def test_failed_grant_write_rolls_back_a_promotion(organization, monkeypatch):
    """A promotion must not leave a raised role behind when the grant write fails."""
    from repositories.repos import UserRepository
    from tenancy.account_organization import grants

    repo, _ = organization
    users = UserRepository()
    await users.insert("viewer-a", {
        "user_id": "viewer-a", "tenant_id": "tenant-a", "role": "viewer",
        "permissions": ["read", "analytics"], "membership_status": "active",
    })
    member = await repo.add_member("tenant-a", user_id="viewer-a", role="viewer")

    async def failing_sync(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(grants, "sync_user_grants", failing_sync)
    with pytest.raises(RuntimeError):
        await change_organization_member_role(
            request_for("owner-a"), member["id"], MemberRoleUpdate(role=OrganizationRole.ADMIN)
        )

    assert (await repo.get_member("tenant-a", member["id"]))["role"] == "viewer"
    user = await users.find_by_id("viewer-a")
    assert (user["role"], user["permissions"]) == ("viewer", ["read", "analytics"])


@pytest.mark.asyncio
async def test_only_owners_and_admins_see_who_has_two_step_on(organization):
    from repositories.repos import UserRepository

    repo, _ = organization
    await repo.add_member("tenant-a", user_id="secured-a", role="member")
    await repo.add_member("tenant-a", user_id="plain-a", role="viewer")
    await repo.add_member("tenant-a", user_id="admin-a", role="admin")
    users = UserRepository()
    await users.insert("secured-a", {"tenant_id": "tenant-a", "mfa_enabled": True, "mfa_totp_secret": "sealed"})
    await users.insert("plain-a", {"tenant_id": "tenant-a"})

    for manager in ("owner-a", "admin-a"):
        listed = await list_organization_members(request_for(manager), limit=50, offset=0)
        status = {m["user_id"]: m["two_step_enabled"] for m in listed["data"]}
        assert status["secured-a"] is True
        assert status["plain-a"] is False
        # No readable user record: unknown, not "off".
        assert status["owner-a"] is None

    seen_by_viewer = await list_organization_members(request_for("plain-a"), limit=50, offset=0)
    assert all(m["two_step_enabled"] is None for m in seen_by_viewer["data"])


@pytest.fixture
def audit_events(monkeypatch):
    from governance.security.audit_ledger import audit_ledger

    events: list[dict] = []

    async def record(**kwargs):
        events.append(kwargs)

    monkeypatch.setattr(audit_ledger, "record", record)
    return events


@pytest.mark.asyncio
async def test_admin_can_reset_a_members_two_step_and_it_is_audited(organization, audit_events):
    from repositories.repos import UserRepository

    repo, _ = organization
    locked_out = await repo.add_member("tenant-a", user_id="locked-a", role="member")
    users = UserRepository()
    await users.insert("locked-a", {
        "tenant_id": "tenant-a", "mfa_enabled": True, "mfa_totp_secret": "sealed",
        "mfa_recovery_hashes": ["h1", "h2"], "mfa_last_counter": 7,
    })

    result = await reset_organization_member_two_step(request_for("owner-a"), locked_out["id"])

    assert result["data"] == {"member_id": locked_out["id"], "two_step_enabled": False}
    user = await users.find_by_id("locked-a")
    assert user["mfa_enabled"] is False
    assert user["mfa_totp_secret"] is None
    assert user["mfa_recovery_hashes"] == []
    assert [e["event_type"] for e in audit_events] == ["organization.member.two_step_reset"]
    assert audit_events[0]["actor_id"] == "owner-a"
    assert audit_events[0]["metadata"]["target_user_id"] == "locked-a"

    # Nothing left to reset.
    with pytest.raises(BadRequestError):
        await reset_organization_member_two_step(request_for("owner-a"), locked_out["id"])


@pytest.mark.asyncio
async def test_member_admin_actions_refuse_non_managers_the_owner_and_self(organization, audit_events):
    repo, _ = organization
    owner = await repo.get_active_member_by_user("tenant-a", "owner-a")
    admin = await repo.add_member("tenant-a", user_id="admin-a", role="admin")
    member = await repo.add_member("tenant-a", user_id="member-a", role="member")

    for action in (reset_organization_member_two_step, revoke_organization_member_sessions):
        with pytest.raises(ForbiddenError):
            await action(request_for("member-a"), admin["id"])
        with pytest.raises(ConflictError):
            await action(request_for("admin-a"), owner["id"])
        with pytest.raises(ConflictError):
            await action(request_for("admin-a"), admin["id"])
        # Another workspace's admin cannot reach this member.
        with pytest.raises(NotFoundError):
            await action(request_for("admin-a", role="admin", tenant_id="tenant-b"), member["id"])
    assert audit_events == []


@pytest.mark.asyncio
async def test_admin_sign_out_ends_only_that_members_sessions(organization, audit_events):
    from tenancy.auth.sessions import session_service

    repo, _ = organization
    target = await repo.add_member("tenant-a", user_id="target-a", role="viewer")
    await repo.add_member("tenant-a", user_id="admin-a", role="admin")
    first = await session_service.create_session("tenant-a", "target-a")
    second = await session_service.create_session("tenant-a", "target-a")
    admins = await session_service.create_session("tenant-a", "admin-a")
    elsewhere = await session_service.create_session("tenant-b", "target-a")

    result = await revoke_organization_member_sessions(request_for("admin-a"), target["id"])

    assert result["data"] == {"member_id": target["id"], "revoked_count": 2}
    repo_sessions = session_service._repo
    for issued, status in ((first, "revoked"), (second, "revoked"), (admins, "active"), (elsewhere, "active")):
        assert (await repo_sessions.find_by_id(issued.session_id))["status"] == status
    assert [e["event_type"] for e in audit_events] == ["organization.member.sessions_revoked"]
    assert audit_events[0]["metadata"]["revoked_count"] == 2
