"""
Aether Service — Customer Self-Service

Profile, API key management, and account endpoints for authenticated tenants.
All operations are scoped to request.state.tenant.tenant_id.

Endpoints:
    GET    /v1/me                   Tenant profile + plan + billing summary
    GET    /v1/me/usage             Current-period usage stats (quota, RPM, days remaining)
    GET    /v1/me/api-keys          List caller's API keys (paginated, keys masked)
    POST   /v1/me/api-keys          Create a new API key
    PATCH  /v1/me/api-keys/{id}     Rename a key
    DELETE /v1/me/api-keys/{id}     Revoke a key
    GET    /v1/me/sessions          List active and historical human sessions
    DELETE /v1/me/sessions/{id}     Revoke one human session
    POST   /v1/me/sessions/revoke-others  Revoke every session except this one
    DELETE /v1/me/account           Self-service account deletion
    GET    /v1/me/mfa               Two-step verification status
    POST   /v1/me/mfa/enroll        Start authenticator enrolment
    POST   /v1/me/mfa/enroll/confirm  Confirm with a code; returns recovery codes once
    POST   /v1/me/mfa/disable       Turn off (current code or recovery code)
    POST   /v1/me/mfa/recovery-codes  Replace recovery codes
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from shared.auth.auth import (
    KEY_CLASS_PUBLISHABLE,
    KEY_CLASS_SECRET,
)
from shared.common.common import (
    APIResponse,
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
)
from shared.logger.logger import get_logger, metrics
from repositories.repos import APIKeyRepository
from ingestion.client_sync.emitter import enqueue_sync_change
from tenancy.me.key_issuance import mint_api_key

logger = get_logger("aether.service.me")
router = APIRouter(prefix="/v1/me", tags=["Me"])

_key_repo = APIKeyRepository()

_VALID_PERMISSIONS = {"read", "write", "ingest", "analytics", "billing"}
_VALID_PLATFORMS = {"web", "ios", "android", "react-native", "node", "other"}


class APIKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    permissions: list[str] = Field(default_factory=lambda: ["read"])
    platform: str | None = Field(
        default=None,
        description="Optional SDK platform this key is intended for "
        "(web|ios|android|react-native|node|other).",
    )
    key_class: str = Field(
        default=KEY_CLASS_SECRET,
        pattern=f"^({KEY_CLASS_SECRET}|{KEY_CLASS_PUBLISHABLE})$",
        description="'secret' for server-side use (default), or 'publishable' "
        "for a key that ships in page HTML via the CDN loader.",
    )
    site_ids: list[str] | None = Field(
        default=None,
        description="Sites a publishable key is bound to. Required for "
        "publishable keys: a publicly readable key must not be usable "
        "against the tenant's other sites.",
    )


class APIKeyRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


def _require_tenant(request: Request):
    tenant = getattr(request.state, "tenant", None)
    if tenant is None:
        from shared.common.common import UnauthorizedError
        raise UnauthorizedError("Authentication required")
    return tenant


def _safe_key(key: dict) -> dict:
    """Strip key_hash from a key record before returning to the caller."""
    return {k: v for k, v in key.items() if k != "key_hash"}


def _assert_owns_key(key: dict, tenant_id: str) -> None:
    if key.get("tenant_id") != tenant_id:
        raise ForbiddenError("Key does not belong to this tenant")


@router.get("")
async def get_my_profile(request: Request):
    """Return the calling tenant's profile: plan, billing, key count."""
    tenant = _require_tenant(request)
    from shared.plans.catalog import PLAN_CATALOG
    from shared.billing import stripe_repository
    from shared.auth.auth import PlanTier
    from repositories.repos import AdminRepository

    plan_tier = getattr(tenant, "plan_tier", None)
    plan = PLAN_CATALOG.get(plan_tier) if plan_tier else None

    # Tenant record (name, contact_email)
    try:
        repo = AdminRepository()
        tenant_record = await repo.find_by_id(tenant.tenant_id) or {}
    except Exception as exc:
        raise ServiceUnavailableError("Tenant profile repository unavailable") from exc

    # Billing account (subscription status, period)
    try:
        acct = await stripe_repository.get_billing_account(tenant.tenant_id)
        billing = (
            {
                "subscription_status": acct.get("subscription_status"),
                "current_period_end": acct.get("current_period_end"),
                "stripe_customer_id": acct.get("stripe_customer_id"),
            }
            if acct
            else None
        )
    except Exception as exc:
        raise ServiceUnavailableError("Billing repository unavailable") from exc

    key_count = await _key_repo.count(filters={"tenant_id": tenant.tenant_id})

    return APIResponse(data={
        "tenant_id": tenant.tenant_id,
        # Graph authority is server-owned.  The current product model has one
        # workspace per tenant and one logical serving environment; neither
        # value is derived from deployment configuration or client input.
        "graph_scope": {
            "tenant_id": tenant.tenant_id,
            "workspace_id": tenant.tenant_id,
            "environment_id": "production",
            "scope_model": "single_workspace_tenant_v1",
        },
        "name": tenant_record.get("name"),
        "contact_email": tenant_record.get("contact_email"),
        "plan": {
            "plan_id": plan.plan_id if plan else (plan_tier.value if plan_tier else None),
            "display_name": plan.display_name if plan else None,
            "monthly_quota": plan.monthly_quota if plan else None,
            "burst_rpm": plan.burst_rpm if plan else None,
        } if plan_tier else None,
        "billing": billing,
        "api_key_count": key_count,
        # Whether the caller may manage tenant-wide SDK remote config
        # (publish / rollback). Drives admin-gated controls in the dashboard.
        "is_admin": tenant.has_permission("admin"),
    }).to_dict()


@router.get("/usage")
async def get_my_usage(request: Request):
    """Return current-period usage stats: quota consumption, peak RPM, and days remaining.

    Events-used and RPM-peak are derived from the ingestion metrics store.
    Missing observations are explicitly unavailable and repository failures
    propagate as dependency failures rather than measured zeroes.
    """
    tenant = _require_tenant(request)
    from shared.plans.catalog import PLAN_CATALOG
    from shared.auth.auth import PlanTier

    plan_tier = getattr(tenant, "plan_tier", None)
    plan = PLAN_CATALOG.get(plan_tier) if plan_tier else None

    monthly_quota = plan.monthly_quota if plan else None
    burst_rpm = plan.burst_rpm if plan else None

    # Billing period: calendar month (1st → last day).
    today = date.today()
    period_start = today.replace(day=1)
    # First day of next month minus one day = last day of this month.
    if today.month == 12:
        period_end = date(today.year + 1, 1, 1) - timedelta(days=1)
    else:
        period_end = date(today.year, today.month + 1, 1) - timedelta(days=1)
    days_remaining = (period_end - today).days

    # Try to pull real event counts from the ingestion metrics layer.
    try:
        from repositories.repos import AdminRepository
        repo = AdminRepository()
        usage_record = await repo.get_tenant_usage(
            tenant_id=tenant.tenant_id,
            period_start=period_start.isoformat(),
            period_end=period_end.isoformat(),
        )
    except Exception as exc:
        raise ServiceUnavailableError("Usage repository unavailable") from exc

    events_used = usage_record.get("events_used") if usage_record else None
    rpm_peak = usage_record.get("rpm_peak") if usage_record else None
    overage_events = (
        max(0, events_used - monthly_quota)
        if isinstance(events_used, int) and isinstance(monthly_quota, int)
        else None
    )

    metrics.increment("me_usage_fetched")
    return APIResponse(data={
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "events_used": events_used,
        "events_quota": monthly_quota,
        "rpm_peak": rpm_peak,
        "rpm_limit": burst_rpm,
        "overage_events": overage_events,
        "days_remaining": days_remaining,
        "availability": "available" if usage_record else "insufficient_evidence",
    }).to_dict()


@router.get("/api-keys")
async def list_my_api_keys(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """List API keys for the calling tenant (paginated)."""
    tenant = _require_tenant(request)
    keys = await _key_repo.find_many(
        filters={"tenant_id": tenant.tenant_id},
        limit=limit,
        offset=offset,
    )
    total = await _key_repo.count(filters={"tenant_id": tenant.tenant_id})
    return APIResponse(data={
        "tenant_id": tenant.tenant_id,
        "api_keys": [_safe_key(k) for k in keys],
        "count": len(keys),
        "total": total,
        "limit": limit,
        "offset": offset,
    }).to_dict()


@router.post("/api-keys")
async def create_my_api_key(body: APIKeyCreateRequest, request: Request):
    """Create a new API key scoped to the calling tenant."""
    tenant = _require_tenant(request)

    # Validate permissions
    invalid = [p for p in body.permissions if p not in _VALID_PERMISSIONS]
    if invalid:
        raise BadRequestError(f"Invalid permissions: {invalid}. Valid: {sorted(_VALID_PERMISSIONS)}")

    # Validate optional platform tag
    if body.platform is not None and body.platform not in _VALID_PLATFORMS:
        raise BadRequestError(
            f"Invalid platform: {body.platform!r}. Valid: {sorted(_VALID_PLATFORMS)}"
        )

    issued = await mint_api_key(
        tenant=tenant,
        name=body.name,
        key_class=body.key_class,
        requested_permissions=body.permissions,
        site_ids=body.site_ids,
        platform=body.platform,
        repo=_key_repo,
    )

    return APIResponse(data={
        "api_key": issued["raw_key"],
        "id": issued["record"]["id"],
        "name": body.name,
        # The resolved grant, not what was requested: reporting the request
        # would tell a publishable-key caller their key holds permissions it
        # was deliberately never issued.
        "permissions": issued["permissions"],
        "key_class": body.key_class,
        "site_ids": issued["site_ids"],
        "platform": body.platform,
        "message": "Store this key securely — it will not be shown again.",
    }).to_dict()


@router.patch("/api-keys/{key_id}")
async def rename_my_api_key(key_id: str, body: APIKeyRenameRequest, request: Request):
    """Rename an API key owned by the calling tenant."""
    tenant = _require_tenant(request)
    key = await _key_repo.find_by_id(key_id)
    if not key:
        raise NotFoundError(f"API key {key_id}")
    _assert_owns_key(key, tenant.tenant_id)

    updated = await _key_repo.update(key_id, {"name": body.name})
    return APIResponse(data=_safe_key(updated)).to_dict()


@router.delete("/api-keys/{key_id}")
async def revoke_my_api_key(key_id: str, request: Request):
    """Revoke an API key owned by the calling tenant."""
    tenant = _require_tenant(request)
    key = await _key_repo.find_by_id(key_id)
    if not key:
        raise NotFoundError(f"API key {key_id}")
    _assert_owns_key(key, tenant.tenant_id)

    await _key_repo.delete(key_id)

    # Evict from Redis auth cache
    try:
        key_hash = key.get("key_hash", "")
        if key_hash:
            from dependencies.providers import get_registry
            from shared.cache.cache import CacheKey
            registry = get_registry()
            cache_key = CacheKey.api_key(key_hash)
            await registry.cache.delete(cache_key)
    except Exception as e:
        logger.debug(f"Cache eviction failed: {e}")

    metrics.increment("api_keys_revoked_self_service")
    logger.info(f"API key revoked (self-service): tenant={tenant.tenant_id} key_id={key_id}")
    return APIResponse(data={"revoked": True, "id": key_id}).to_dict()


@router.get("/sessions")
async def list_my_sessions(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """List the signed-in person's sessions (the tenant's for a credential with no user)."""
    tenant = _require_tenant(request)
    from tenancy.auth.sessions import session_service

    sessions, total = await session_service.list_for_tenant(
        tenant.tenant_id, limit=limit, offset=offset,
        principal_id=getattr(tenant, "user_id", None),
    )
    return APIResponse(data={
        "sessions": sessions,
        "count": len(sessions),
        "total": total,
        "limit": limit,
        "offset": offset,
    }).to_dict()


@router.delete("/sessions/{session_id}")
async def revoke_my_session(session_id: str, request: Request):
    """Revoke one of the signed-in person's sessions; other people's and other tenants' read as not found."""
    tenant = _require_tenant(request)
    from tenancy.auth.sessions import session_service

    if not await session_service.revoke_for_tenant(
        tenant.tenant_id, session_id, principal_id=getattr(tenant, "user_id", None),
    ):
        raise NotFoundError(f"Session {session_id}")
    metrics.increment("human_sessions_revoked")
    await enqueue_sync_change(
        scope_key=f"t:{tenant.tenant_id}",
        principal_id=tenant.user_id or tenant.tenant_id,
        change_type="session_revoked",
        resource_id=session_id,
    )
    return APIResponse(data={"revoked": True, "id": session_id}).to_dict()


@router.post("/sessions/revoke-others")
async def revoke_my_other_sessions(request: Request):
    """Revoke all other sessions using the caller's validated session identity."""
    tenant = _require_tenant(request)
    raw_token = request.cookies.get("aether_session") or request.headers.get("X-Session-Token")
    if not raw_token:
        from shared.common.common import BadRequestError
        raise BadRequestError("A human session credential is required")
    from tenancy.auth.sessions import session_service

    try:
        current = await session_service.validate_session(raw_token)
    except Exception as exc:
        raise ForbiddenError("Current session is invalid") from exc
    if current.get("tenant_id") != tenant.tenant_id:
        raise ForbiddenError("Current session does not belong to this tenant")
    current_session_id = current["id"]
    # Only this person's other sessions: never sign out the rest of the team.
    principal_id = current.get("principal_id") or getattr(tenant, "user_id", None)
    if not principal_id:
        raise ForbiddenError("Current session has no signed-in user")
    revoked = await session_service.revoke_other_sessions(
        tenant.tenant_id, current_session_id, principal_id=principal_id,
    )
    metrics.increment("human_sessions_revoked", value=revoked)
    if revoked:
        await enqueue_sync_change(
            scope_key=f"t:{tenant.tenant_id}",
            principal_id=tenant.user_id or tenant.tenant_id,
            change_type="session_revoked",
        )
    return APIResponse(data={"revoked_count": revoked}).to_dict()


# ──────────────────────────────────────────────────────────────────────
# Two-step verification (opt-in, per user)
# ──────────────────────────────────────────────────────────────────────

class MfaCodeRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=16)


async def _mfa_user(request: Request) -> tuple[str, dict]:
    """The signed-in human user; API keys and service credentials cannot manage 2FA."""
    tenant = _require_tenant(request)
    user_id = getattr(tenant, "user_id", None)
    if not user_id:
        raise ForbiddenError("Two-step verification is managed from a signed-in user session.")
    from repositories.repos import UserRepository
    user = await UserRepository().find_by_id(user_id)
    if not user or user.get("tenant_id") not in (None, tenant.tenant_id):
        raise ForbiddenError("Two-step verification is managed from a signed-in user session.")
    return user_id, user


def _mfa_check_current(user: dict, code: str) -> dict:
    """Accept a current authenticator code or a recovery code; return the record update."""
    from tenancy.auth import mfa
    secret = mfa.unseal_secret(user["mfa_totp_secret"])
    counter = mfa.match_totp(secret, code, last_counter=user.get("mfa_last_counter"))
    if counter is not None:
        return {"mfa_last_counter": counter}
    remaining = mfa.consume_recovery_code(list(user.get("mfa_recovery_hashes") or []), code)
    if remaining is None:
        raise BadRequestError("Incorrect code.")
    return {"mfa_recovery_hashes": remaining}


def _cache():
    from tenancy.auth import mfa
    return mfa.get_cache()


async def _locked_user(user_id: str):
    """Re-read the user inside the per-user two-step lock (see mfa.user_lock)."""
    from repositories.repos import UserRepository
    return await UserRepository().find_by_id(user_id) or {}


def _lock_busy() -> ServiceUnavailableError:
    return ServiceUnavailableError("Another two-step change for this account is in progress. Try again.")


@router.get("/mfa")
async def get_my_mfa(request: Request):
    """Whether two-step verification is on for the signed-in user."""
    from tenancy.auth import mfa
    _, user = await _mfa_user(request)
    enabled = mfa.is_enabled(user)
    return APIResponse(data={
        "enabled": enabled,
        "method": "totp" if enabled else None,
        "enrolled_at": user.get("mfa_enrolled_at") if enabled else None,
        "recovery_codes_remaining": len(user.get("mfa_recovery_hashes") or []) if enabled else 0,
    }).to_dict()


@router.post("/mfa/enroll")
async def start_my_mfa_enrolment(request: Request):
    """Start authenticator enrolment; nothing changes until a code confirms it."""
    from tenancy.auth import mfa
    user_id, user = await _mfa_user(request)
    if mfa.is_enabled(user):
        raise BadRequestError("Two-step verification is already on. Turn it off first to change authenticator.")
    secret = mfa.generate_secret()
    await mfa.stash_pending_enrolment(_cache(), user_id, mfa.seal_secret(secret))
    account = user.get("email") or user_id
    return APIResponse(data={
        "secret": secret,
        "otpauth_uri": mfa.provisioning_uri(secret, account),
        "expires_in_seconds": mfa.PENDING_ENROLMENT_TTL_SECONDS,
    }).to_dict()


@router.post("/mfa/enroll/confirm")
async def confirm_my_mfa_enrolment(body: MfaCodeRequest, request: Request):
    """Turn two-step verification on once the authenticator shows a matching code."""
    from datetime import datetime, timezone
    from repositories.repos import UserRepository
    from tenancy.auth import mfa
    user_id, _ = await _mfa_user(request)
    cache = _cache()
    try:
        async with mfa.user_lock(cache, user_id):
            if mfa.is_enabled(await _locked_user(user_id)):
                raise BadRequestError("Two-step verification is already on.")
            sealed = await mfa.take_pending_enrolment(cache, user_id)
            if not sealed:
                raise BadRequestError("Enrolment expired. Start again.")
            counter = mfa.match_totp(mfa.unseal_secret(sealed), body.code)
            if counter is None:
                raise BadRequestError("That code does not match. Check the time on your device and try again.")
            codes = mfa.generate_recovery_codes()
            await UserRepository().update(user_id, {
                "mfa_enabled": True,
                "mfa_totp_secret": sealed,
                "mfa_last_counter": counter,
                "mfa_recovery_hashes": [mfa.hash_recovery_code(c) for c in codes],
                "mfa_enrolled_at": datetime.now(timezone.utc).isoformat(),
            })
            await mfa.clear_pending_enrolment(cache, user_id)
    except mfa.UserLockTimeout as exc:
        raise _lock_busy() from exc
    metrics.increment("auth_mfa_enrolled")
    logger.info(f"Two-step verification enabled: user={user_id}")
    return APIResponse(data={"enabled": True, "recovery_codes": codes}).to_dict()


@router.post("/mfa/disable")
async def disable_my_mfa(body: MfaCodeRequest, request: Request):
    """Turn two-step verification off; requires a current code or a recovery code."""
    from repositories.repos import UserRepository
    from tenancy.auth import mfa
    user_id, _ = await _mfa_user(request)
    try:
        async with mfa.user_lock(_cache(), user_id):
            user = await _locked_user(user_id)
            if not mfa.is_enabled(user):
                raise BadRequestError("Two-step verification is not on.")
            _mfa_check_current(user, body.code)
            await UserRepository().update(user_id, {
                "mfa_enabled": False,
                "mfa_totp_secret": None,
                "mfa_last_counter": None,
                "mfa_recovery_hashes": [],
                "mfa_enrolled_at": None,
            })
    except mfa.UserLockTimeout as exc:
        raise _lock_busy() from exc
    metrics.increment("auth_mfa_disabled")
    logger.info(f"Two-step verification disabled: user={user_id}")
    return APIResponse(data={"enabled": False}).to_dict()


@router.post("/mfa/recovery-codes")
async def regenerate_my_recovery_codes(body: MfaCodeRequest, request: Request):
    """Replace every recovery code; requires a current code or a recovery code."""
    from repositories.repos import UserRepository
    from tenancy.auth import mfa
    user_id, _ = await _mfa_user(request)
    try:
        async with mfa.user_lock(_cache(), user_id):
            user = await _locked_user(user_id)
            if not mfa.is_enabled(user):
                raise BadRequestError("Two-step verification is not on.")
            update = _mfa_check_current(user, body.code)
            codes = mfa.generate_recovery_codes()
            update["mfa_recovery_hashes"] = [mfa.hash_recovery_code(c) for c in codes]
            await UserRepository().update(user_id, update)
    except mfa.UserLockTimeout as exc:
        raise _lock_busy() from exc
    return APIResponse(data={"recovery_codes": codes}).to_dict()
