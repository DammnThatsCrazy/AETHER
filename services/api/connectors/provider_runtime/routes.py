"""Universal Provider Runtime — API routers.

* ``router`` (``/v1/provider-connections``) — tenant-scoped provider connection
  lifecycle: providers, connections, credentials, test, accounts, sync, health,
  raw records.
* ``admin_router`` (``/v1/admin/kyber/provider-connections``) — operator-gated,
  aggregate-only Kyber views (overview / health / certify / tenant drill-down).
* ``webhook_public_router`` (``/v1/provider-webhooks``) — UNAUTHENTICATED by API
  key (listed in ``PUBLIC_PATH_PREFIXES``); security is enforced inside the
  handler via provider signature verification.

Every tenant route mirrors the auth dependency pattern from
``services/api/connectors/integrations/connectors/routes.py``. Errors surface ONLY
``ProviderRuntimeError.safe_message`` (Team D) — never ``details`` or raw
exception text — with a proper HTTP status.

Routers are importable WITHOUT the feature flag (the flag only controls mounting
in main.py). Orchestrators/gateways are constructor-injected singletons resolved
lazily so tests can inject fakes by patching the accessors below.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from shared.common.all_rows import ALL_ROWS
from shared.common.common import (
    AetherError,
    APIResponse,
    BadRequestError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UnauthorizedError,
    utc_now,
)
from shared.integration_contracts.lifecycle import ConnectionState
from shared.logger.logger import get_logger

logger = get_logger("aether.provider_runtime.routes")


def _now_iso() -> str:
    """Current UTC time in ISO-8601 form (caller-supplied timestamps)."""
    return utc_now().isoformat()


router = APIRouter(prefix="/v1/provider-connections", tags=["Provider Runtime — Connections"])
admin_router = APIRouter(
    prefix="/v1/admin/kyber/provider-connections", tags=["Admin — Kyber Provider Runtime"]
)
# Public webhook router — no API key auth; signature-verified in the gateway.
webhook_public_router = APIRouter(
    prefix="/v1/provider-webhooks", tags=["Provider Runtime — Webhooks"]
)

_MAX_LIST_LIMIT = 200
_MAX_SYNC_STREAM_IDS = 32
_MAX_SYNC_STREAM_ID_LENGTH = 128


# ── Dependency seam (module singletons; tests inject fakes) ────────────────

_REGISTRY: Any = None
_ORCHESTRATOR: Any = None
_COORDINATOR: Any = None
_GATEWAY: Any = None
_HEALTH_ENGINE: Any = None


def _get_registry() -> Any:
    """The provider registry singleton (Team C: ``provider_registry``)."""
    global _REGISTRY
    if _REGISTRY is None:
        from connectors.provider_runtime import registry as _registry_module

        _REGISTRY = getattr(
            _registry_module,
            "provider_registry",
            getattr(_registry_module, "registry", None),
        )
        if _REGISTRY is None:
            raise ImportError(
                "connectors.provider_runtime.registry exposes neither "
                "'provider_registry' nor 'registry'"
            )
    return _REGISTRY


def _get_orchestrator() -> Any:
    """The connection orchestrator singleton (Team D: ``ConnectionOrchestrator``)."""
    global _ORCHESTRATOR
    if _ORCHESTRATOR is None:
        from connectors.provider_runtime.connection import ConnectionOrchestrator

        _ORCHESTRATOR = ConnectionOrchestrator()
    return _ORCHESTRATOR


def _get_coordinator() -> Any:
    """The acquisition coordinator singleton (Team D: ``AcquisitionCoordinator``)."""
    global _COORDINATOR
    if _COORDINATOR is None:
        from connectors.provider_runtime.acquisition import AcquisitionCoordinator

        _COORDINATOR = AcquisitionCoordinator()
    return _COORDINATOR


def _get_gateway() -> Any:
    """The webhook gateway singleton (Team E: ``WebhookGateway``)."""
    global _GATEWAY
    if _GATEWAY is None:
        from connectors.provider_runtime.webhook import WebhookGateway

        _GATEWAY = WebhookGateway()
    return _GATEWAY


def _get_health_engine() -> Any:
    """The health engine singleton (Team E: ``HealthEngine``)."""
    global _HEALTH_ENGINE
    if _HEALTH_ENGINE is None:
        from connectors.provider_runtime.health import HealthEngine

        _HEALTH_ENGINE = HealthEngine()
    return _HEALTH_ENGINE


# ── Auth / tenant / operator dependencies ───────────────────────────────────


def _tenant_id(request: Request, permission: str = "read") -> str:
    request.state.tenant.require_permission(permission)
    tid = getattr(request.state.tenant, "tenant_id", None)
    if not tid:
        raise ForbiddenError("Tenant context is required")
    return tid


def _require_operator(request: Request):
    from governance.security.request_context import require_kyber_operator

    return require_kyber_operator(request)


def _provider_migrations_available() -> bool:
    """WS6 migration routes are gated on the runtime master flag AND the
    migrations follow-on flag (DECISION 3). With the follow-on flag off the
    routes are inert — a real gate, never a no-op claim."""
    from config.settings import settings

    return bool(
        settings.provider_runtime.enabled and settings.provider_runtime.provider_migrations_enabled
    )


def _legacy_decommission_available() -> bool:
    """WS7 decommission route is gated on the runtime master flag AND the
    legacy-decommission follow-on flag (DECISION 3). With the follow-on flag
    off the route is inert — a real gate, never a no-op claim."""
    from config.settings import settings

    return bool(
        settings.provider_runtime.enabled and settings.provider_runtime.provider_legacy_decommission
    )


# ── Error translation (safe_message only; never details / raw text) ─────────


def _raise_runtime_error(exc: Exception) -> None:
    """Translate a provider-runtime error to a tenant-safe HTTP error.

    Only ``safe_message`` ever reaches the response. Unrecognized errors become
    a 500 with a generic message (never ``str(exc)``).
    """
    from connectors.provider_runtime import errors as perrors

    # An already-typed AetherError from a seam keeps its own status (404/400...).
    if isinstance(exc, AetherError):
        raise exc  # noqa: B904

    safe = getattr(exc, "safe_message", None)
    message = safe if isinstance(safe, str) and safe.strip() else "provider runtime error"

    if isinstance(exc, perrors.ProviderNotInstalled):
        raise NotFoundError(message)  # noqa: B904
    if isinstance(exc, (perrors.AuthorizationFailed, perrors.CredentialMissing)):
        raise UnauthorizedError(message)  # noqa: B904
    if isinstance(exc, (perrors.PermissionMissing, perrors.WebhookVerificationFailed)):
        raise ForbiddenError(message)  # noqa: B904
    if isinstance(exc, perrors.ProviderRateLimited):
        raise AetherError(ErrorCode.RATE_LIMITED, message)  # noqa: B904
    if isinstance(exc, perrors.ConnectionStateViolation):
        raise AetherError(ErrorCode.CONFLICT, message)  # noqa: B904
    if isinstance(exc, perrors.ProviderRuntimeError):
        raise BadRequestError(message)  # noqa: B904
    logger.warning("provider runtime route: unexpected error type=%s", type(exc).__name__)
    raise AetherError(ErrorCode.INTERNAL, message)  # noqa: B904


async def _await_or_error(awaitable: Any) -> Any:
    """Await a seam coroutine, translating runtime errors to HTTP errors.

    ``_raise_runtime_error`` always raises, so the ``await`` completes only on
    success. A ``ProviderNotInstalled`` becomes 404, an illegal transition 409,
    a rate limit 429, etc. — never an unhandled 500.
    """
    try:
        return await awaitable
    except Exception as exc:
        _raise_runtime_error(exc)


# ── Serialization helpers ───────────────────────────────────────────────────


def _as_dict(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return value
    return value


def _manifest_to_dict(value: Any) -> Any:
    return _as_dict(value)


def _entry_identity(entry: Any) -> str:
    """Extract an identity key from a registry ``list()`` entry, shape-agnostic."""
    if isinstance(entry, dict):
        return str(entry.get("identity_key") or entry.get("identity") or entry.get("key") or "")
    if isinstance(entry, tuple) and entry:
        return str(entry[0])
    return str(getattr(entry, "identity_key", "") or getattr(entry, "identity", "") or "")


def _registry_source(entry: Any) -> str:
    if isinstance(entry, dict):
        return str(entry.get("source") or "")
    if isinstance(entry, tuple) and len(entry) >= 2:
        return str(entry[1] if isinstance(entry[1], str) else "")
    return str(getattr(entry, "source", "") or "")


async def _load_connection(orchestrator: Any, connection_id: str, tenant_id: str) -> Any:
    """Load a connection and enforce tenant ownership (cross-tenant ids are 404)."""
    connection = await orchestrator.connections.find(connection_id)
    if connection is None or connection.tenant_id != tenant_id:
        raise NotFoundError("connection")
    return connection


def _config_field_errors(plugin: Any, config: dict[str, Any]) -> list[str]:
    """Validate config against the plugin manifest's declared field spec.

    Validation runs only when the plugin is installed AND declares config
    fields; otherwise the config is accepted unvalidated (there is no manifest
    surface to validate against).
    """
    if plugin is None:
        return []
    manifest = plugin.manifest()
    fields = list(getattr(getattr(manifest, "configuration", None), "fields", None) or [])
    if not fields:
        return []
    declared = {str(getattr(f, "name", "") or ""): f for f in fields}
    errors: list[str] = []
    for name, spec in declared.items():
        if getattr(spec, "required", False) and name not in config:
            errors.append(f"config field {name!r} is required")
    for key in config:
        if key not in declared:
            errors.append(f"unknown config field {key!r}")
    return errors


# ── Request bodies ──────────────────────────────────────────────────────────


class ConnectionCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_identity: str
    display_name: str = ""
    config: dict[str, Any] = Field(default_factory=dict)


class ConnectionUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Optional[str] = None
    config: Optional[dict[str, Any]] = None


class AccountSelectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str


class SyncTriggerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    since: Optional[str] = None
    stream_ids: list[str] = Field(default_factory=list, max_length=_MAX_SYNC_STREAM_IDS)

    @field_validator("stream_ids")
    @classmethod
    def _validate_stream_ids(cls, value: list[str]) -> list[str]:
        if any(
            not stream_id.strip() or len(stream_id) > _MAX_SYNC_STREAM_ID_LENGTH
            for stream_id in value
        ):
            raise ValueError("stream IDs must be non-empty and at most 128 characters")
        if len(set(value)) != len(value):
            raise ValueError("stream_ids must not contain duplicates")
        return value


class CertifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identity_key: str


class ConfirmSignalBody(BaseModel):
    """An SDK commerce signal to confirm against Bronze lineage (WS2).

    Mirrors ``SDKCommerceSignal``'s closed field set exactly; converted into the
    S2 model inside the handler. ``lineage`` values are optional refs.
    """

    model_config = ConfigDict(extra="forbid")

    signal_id: str
    signal_type: str
    occurred_at: str
    source_url: str
    lineage: dict[str, Optional[str]] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


# ── Providers (merged manifest surface) ─────────────────────────────────────


def _plugin_identity_key(plugin: Any) -> str:
    """Best-effort canonical identity for a plugin object (shape-agnostic)."""
    try:
        from shared.integration_contracts.plugin import plugin_identity_key

        return plugin_identity_key(plugin)
    except Exception:
        pass
    try:
        return str(plugin.identity().key)  # type: ignore[attr-defined]
    except Exception:
        pass
    return str(getattr(plugin, "identity_key", "") or "")


def _capability_badges(plugin: Any) -> dict[str, bool]:
    """Capability badges read from the plugin's HONEST adapter accessors.

    A capability is true only when the accessor returns a non-None adapter — the
    same surface the registry's ``assert_plugin_honest`` derives from, so the
    badge can never overclaim a manifest claim the plugin does not back.
    """
    badges: dict[str, bool] = {}
    for name in (
        "auth",
        "account",
        "pull",
        "webhook",
        "report",
        "stream",
        "reconciliation",
    ):
        try:
            accessor = getattr(plugin, name, None)
            value = accessor() if callable(accessor) else accessor
            badges[name] = value is not None
        except Exception:  # pragma: no cover - a broken accessor is no badge
            badges[name] = False
    return badges


def _stringify(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _environment_flags(env: Any) -> dict[str, bool]:
    return {
        "local": bool(getattr(env, "local", False)),
        "integration": bool(getattr(env, "integration", False)),
        "staging": bool(getattr(env, "staging", False)),
        "production": bool(getattr(env, "production", False)),
    }


def _admin_provider_item(plugin: Any, source: str) -> dict[str, Any]:
    """Merged operator manifest surface for one installed provider plugin.

    Identity + honest manifest fields + capability badges from the plugin's
    accessors + a certification verdict. Never echoes config or credential
    material.
    """
    manifest = plugin.manifest()
    readiness = getattr(manifest, "readiness", None)
    availability = getattr(manifest, "availability", None)
    auth = getattr(manifest, "authentication", None)
    certification_state = "unknown"
    try:
        from connectors.provider_runtime.certification import certify_provider

        report = certify_provider(plugin)
        certification_state = "certified" if report.passed else "not_certified"
    except Exception:
        certification_state = "unknown"
    return {
        "identity": _plugin_identity_key(plugin),
        "display_name": str(getattr(manifest, "display_name", "") or ""),
        "category": str(getattr(manifest, "category", "") or ""),
        "readiness": {
            "level": int(getattr(readiness, "level", 0) or 0),
            "state": _stringify(getattr(readiness, "state", "")),
        },
        "availability": {
            "environments": _environment_flags(getattr(availability, "environments", None)),
        },
        "authentication": {
            "type": _stringify(getattr(auth, "type", "") or ""),
        },
        "capabilities": _capability_badges(plugin),
        "certification_state": certification_state,
        "source": source,
    }


def _project_connection_migration(connection: Any) -> Any:
    """Build a MigrationProjection for a loaded legacy connection (WS6).

    The connector type is the connection's provider family (legacy identities
    are ``<family>.ingestion.connector``); config/credential come from the
    connection's own stored non-secret config + credential ref (never secrets).
    """
    from connectors.provider_runtime.migration_projections import project_connection

    connector_type = str(connection.provider_identity).split(".")[0]
    return project_connection(
        connection.tenant_id,
        connector_type,
        dict(connection.config or {}),
        str(connection.credential_ref or ""),
    )


def _merged_manifests(reg: Any) -> list[Any]:
    """Merged manifest surface (catalog + installed), source-attributed.

    Prefers ``ManifestService.merged_manifests()`` (Team C); falls back to
    ``reg.manifests()`` (a ``{key: manifest}`` map or a flat iterable), then to
    per-plugin ``manifest()`` when the registry only exposes the item surface.
    ``source`` is attached from ``reg.sources()`` when available.
    """
    merged: dict[str, Any] = {}
    try:
        from connectors.provider_runtime.manifest_service import ManifestService

        # ManifestService(reg) — not the module singleton — so an injected
        # registry (tests) is honored, not the global one.
        merged = dict(ManifestService(reg).merged_manifests())
    except Exception as exc:
        logger.warning("provider merged_manifests() unavailable (%s); falling back", exc)

    if not merged:
        manifests_fn = getattr(reg, "manifests", None)
        if callable(manifests_fn):
            try:
                raw = manifests_fn()
                if isinstance(raw, dict):
                    merged = dict(raw)
                else:
                    merged = {_entry_identity(entry): entry for entry in raw}
            except Exception as exc:
                logger.warning("provider registry manifests() failed (%s); falling back", exc)

    if not merged:
        for entry in reg.list():
            identity = _entry_identity(entry)
            plugin = reg.get(identity) if identity else None
            if plugin is not None and hasattr(plugin, "manifest"):
                merged[identity] = plugin.manifest()

    sources: dict[str, str] = {}
    sources_fn = getattr(reg, "sources", None)
    if callable(sources_fn):
        try:
            sources = dict(sources_fn())
        except Exception:
            sources = {}

    items: list[Any] = []
    for key, manifest in merged.items():
        payload = _manifest_to_dict(manifest)
        if isinstance(payload, dict):
            payload = dict(payload)
            source = sources.get(str(key), "") if sources else ""
            if source:
                payload.setdefault("source", source)
        items.append(payload)
    return items


@router.get("/providers")
async def list_providers(request: Request):
    _tenant_id(request)
    manifests = _merged_manifests(_get_registry())
    return APIResponse(data={"providers": manifests, "count": len(manifests)}).to_dict()


@router.get("/providers/{identity_key}")
async def get_provider_manifest(identity_key: str, request: Request):
    _tenant_id(request)
    plugin = _get_registry().get(identity_key)
    if plugin is None:
        raise NotFoundError("provider")
    return APIResponse(data=_manifest_to_dict(plugin.manifest())).to_dict()


@router.get("/migrations")
async def list_migration_candidates(request: Request):
    """WS6 — tenant-scoped list of projectable legacy connector families.

    Built families carry their native identity + confidence;
    ``requires_manual_mapping=True`` families are explicitly unbuilt. Families
    the tenant has already migrated are excluded. Gated on
    ``provider_migrations_enabled`` (DECISION 3).
    """
    if not _provider_migrations_available():
        raise NotFoundError("provider migrations are not enabled")
    tenant_id = _tenant_id(request)
    from connectors.provider_runtime.migration_projections import list_projectable

    candidates = await _await_or_error(list_projectable(tenant_id))
    items = [c.model_dump() for c in candidates]
    return APIResponse(data={"items": items, "count": len(items)}).to_dict()


# ── Connection lifecycle ────────────────────────────────────────────────────


def _current_environment() -> str:
    """The provider-availability environment name for this deployment."""
    from config.settings import settings

    env = str(getattr(settings.env, "value", settings.env) or "local").lower()
    if env in {"staging", "production", "integration"}:
        return env
    return "local"


def _provider_available_here(plugin: Any) -> bool:
    """Whether the provider's manifest marks the current environment available.

    Reads a manifest model or a plain dict; a manifest without availability
    information fails closed.
    """
    try:
        manifest = plugin.manifest()
    except Exception:  # noqa: BLE001 - an unreadable manifest is not available
        return False
    if isinstance(manifest, dict):
        environments = (manifest.get("availability") or {}).get("environments") or {}
        return bool(environments.get(_current_environment(), False))
    availability = getattr(manifest, "availability", None)
    environments = getattr(availability, "environments", None)
    return bool(getattr(environments, _current_environment(), False))


@router.post("")
async def create_connection(body: ConnectionCreateBody, request: Request):
    tenant_id = _tenant_id(request, "write")
    # Fail fast: a connection for a provider that is not installed is unusable.
    plugin = _get_registry().get(body.provider_identity)
    if plugin is None:
        raise NotFoundError("provider")
    # Availability per environment is enforced for new connections only;
    # existing connections keep running.
    if not _provider_available_here(plugin):
        raise ForbiddenError(
            f"provider_not_available_in_environment: {body.provider_identity} is not "
            f"available in {_current_environment()}"
        )
    connection = await _await_or_error(
        _get_orchestrator().create_connection(
            tenant_id=tenant_id,
            provider_identity=body.provider_identity,
            display_name=body.display_name,
            config=body.config,
        )
    )
    return APIResponse(data=_as_dict(connection)).to_dict()


@router.get("/{connection_id}")
async def get_connection(connection_id: str, request: Request):
    tenant_id = _tenant_id(request)
    connection = await _load_connection(_get_orchestrator(), connection_id, tenant_id)
    return APIResponse(data=_as_dict(connection)).to_dict()


@router.patch("/{connection_id}")
async def update_connection(connection_id: str, body: ConnectionUpdateBody, request: Request):
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    if body.display_name is not None:
        connection.display_name = body.display_name
    if body.config is not None:
        merged = {**(connection.config or {}), **body.config}
        plugin = _get_registry().get(connection.provider_identity)
        errors = _config_field_errors(plugin, merged)
        if errors:
            raise BadRequestError("; ".join(errors))
        connection.config = merged
    connection.updated_at = _now_iso()
    stored = await _await_or_error(orchestrator.connections.upsert(connection))
    return APIResponse(data=_as_dict(stored)).to_dict()


@router.delete("/{connection_id}")
async def delete_connection(connection_id: str, request: Request):
    tenant_id = _tenant_id(request, "admin")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    try:
        connection = orchestrator.transition(connection, ConnectionState.DISABLED)
    except Exception as exc:
        _raise_runtime_error(exc)
    await _await_or_error(orchestrator.connections.upsert(connection))
    return APIResponse(
        data={"connection_id": connection_id, "state": ConnectionState.DISABLED.value}
    ).to_dict()


@router.post("/{connection_id}/credentials")
async def store_credential(connection_id: str, body: dict[str, Any], request: Request):
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    from shared.credentials.types import as_structured

    try:
        credential = as_structured(body)
    except Exception:
        raise BadRequestError("credential payload is not a valid structured credential")
    stored = await _await_or_error(orchestrator.store_credential(connection, credential))
    # Never echo secrets: ProviderConnection carries only the credential_ref.
    return APIResponse(data=_as_dict(stored)).to_dict()


@router.delete("/{connection_id}/credentials")
async def delete_credential(connection_id: str, request: Request):
    """Hard-delete this connection's broker credential for explicit cleanup."""
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    await _await_or_error(orchestrator.delete_credential(connection))
    # A successful response means the ref is absent. The underlying backend's
    # boolean distinguishes newly deleted from already absent; both are safe
    # idempotent cleanup outcomes.
    return APIResponse(data={"connection_id": connection_id, "credential_deleted": True}).to_dict()


@router.post("/{connection_id}/test")
async def test_connection(connection_id: str, request: Request):
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    plugin = _get_registry().get(connection.provider_identity)
    result = await _await_or_error(orchestrator.test_connection(connection, plugin=plugin))
    return APIResponse(data=_as_dict(result)).to_dict()


# ── Accounts (discovery + selection) ────────────────────────────────────────


async def _stored_credential(orchestrator: Any, connection: Any) -> Any:
    """Reveal the connection's stored credential for adapter calls (never returned)."""
    if connection.credential_ref and getattr(orchestrator, "broker", None):
        return await _await_or_error(
            orchestrator.broker.reveal(connection.tenant_id, connection.credential_ref)
        )
    return None


@router.get("/{connection_id}/accounts")
async def list_accounts(connection_id: str, request: Request):
    tenant_id = _tenant_id(request)
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    plugin = _get_registry().get(connection.provider_identity)
    # Discovery resolves accounts from the stored credential whenever there is
    # one (e.g. TikTok Shop's shop_id, Shopify's live shop identity).
    credential = await _stored_credential(orchestrator, connection)
    if connection.provider_identity == "shopify.admin.orders_read":
        from connectors.provider_runtime.errors import CredentialMissing

        graphql = str((connection.config or {}).get("orders_api") or "rest").lower() in (
            "graphql",
            "graphql_app",
        )
        if graphql and credential is None:
            _raise_runtime_error(
                CredentialMissing("Shopify GraphQL account discovery requires a stored credential")
            )
    result = await _await_or_error(
        _get_coordinator().discover_accounts(connection, plugin=plugin, credential=credential)
    )
    accounts = result.data if isinstance(result.data, list) else []
    return APIResponse(
        data={
            "items": [_as_dict(account) for account in accounts],
            "adapter": _as_dict(result),
        }
    ).to_dict()


@router.post("/{connection_id}/accounts/select")
async def select_account(connection_id: str, body: AccountSelectBody, request: Request):
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    plugin = _get_registry().get(connection.provider_identity)
    credential = await _stored_credential(orchestrator, connection)
    connection = await _await_or_error(
        _get_coordinator().select_account(
            connection, account_id=body.account_id, plugin=plugin, credential=credential
        )
    )
    await _await_or_error(orchestrator.connections.upsert(connection))
    data = _as_dict(connection)
    if body.account_id in (connection.selected_accounts or []):
        # A selected tenant account is a source the tenant owns: provision its
        # organization_system grant so the first sync is admitted.
        from connectors.provider_runtime.organization_grants import (
            GrantProvisioningBusy,
            ensure_organization_system_grant,
        )

        tenant = getattr(request.state, "tenant", None)
        try:
            data["source_grant_id"] = await ensure_organization_system_grant(
                connection,
                body.account_id,
                actor=str(getattr(tenant, "user_id", None) or tenant_id),
            )
        except GrantProvisioningBusy as exc:
            raise ServiceUnavailableError(
                "This account's source grant is being set up by another request. Select it again shortly."
            ) from exc
    return APIResponse(data=data).to_dict()


# ── Sync ────────────────────────────────────────────────────────────────────


@router.post("/{connection_id}/sync")
async def trigger_sync(connection_id: str, body: SyncTriggerBody, request: Request):
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    result = await _await_or_error(
        orchestrator.run_sync(
            connection,
            since=body.since,
            stream_ids=body.stream_ids,
        )
    )
    return APIResponse(data=_as_dict(result)).to_dict()


@router.get("/{connection_id}/sync-runs")
async def list_sync_runs(connection_id: str, request: Request, limit: int = 50):
    tenant_id = _tenant_id(request)
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    from journeys.comms.sync_runs import SyncRunService

    runs = await _await_or_error(
        SyncRunService().list_for_connector(
            tenant_id, connection_id, limit=max(1, min(limit, _MAX_LIST_LIMIT))
        )
    )
    return APIResponse(data={"items": runs, "count": len(runs)}).to_dict()


# ── Migration projections (WS6) ─────────────────────────────────────────────


@router.get("/{connection_id}/migrations")
async def get_connection_migration(connection_id: str, request: Request):
    """WS6 — projection of one legacy connection onto a native identity.

    Derives the connector family, config, and credential ref from the loaded
    connection (never from request-supplied secrets). Unbuilt families and
    invalid legacy input surface as tenant-safe 4xx errors. Gated on
    ``provider_migrations_enabled`` (DECISION 3).
    """
    if not _provider_migrations_available():
        raise NotFoundError("provider migrations are not enabled")
    tenant_id = _tenant_id(request)
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    try:
        projection = _project_connection_migration(connection)
    except Exception as exc:
        _raise_runtime_error(exc)
    return APIResponse(data=_as_dict(projection)).to_dict()


@router.post("/{connection_id}/migrations")
async def apply_connection_migration(connection_id: str, request: Request):
    """WS6 — apply a legacy connection's projection: store the migrated
    structured credential (refs-only) and create the native ProviderConnection.

    The legacy credential is revealed only through the auditable
    ``to_plaintext_dict`` seam; the returned connection carries only a
    ``credential_ref``. Tenant-host validation (S1) is enforced inside
    ``apply_projection`` — a bad provider host fails closed. Gated on
    ``provider_migrations_enabled`` (DECISION 3).
    """
    if not _provider_migrations_available():
        raise NotFoundError("provider migrations are not enabled")
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    from connectors.provider_runtime.migration_projections import apply_projection

    connector_type = str(connection.provider_identity).split(".")[0]
    native = await _await_or_error(
        apply_projection(
            tenant_id,
            connector_type,
            dict(connection.config or {}),
            str(connection.credential_ref or ""),
        )
    )
    return APIResponse(data=_as_dict(native)).to_dict()


# ── Server-side confirmation (WS2) ──────────────────────────────────────────


@router.post("/{connection_id}/confirm")
async def confirm_interaction_route(connection_id: str, body: ConfirmSignalBody, request: Request):
    """WS2 — confirm an SDK commerce signal against Bronze raw-record lineage.

    The signal's lineage is resolved against the connection's provider records
    in Bronze ``provider_records``; the reconciliation verdict (matched /
    unconfirmed / replay / not_found) comes from the S2 bridge. Replay-safe with
    no new store (confirmed signal ids persist on the existing raw record).
    """
    tenant_id = _tenant_id(request, "write")
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    from shared.integration_contracts.commerce_bridge import SDKCommerceSignal

    try:
        signal = SDKCommerceSignal(**body.model_dump())
    except Exception:
        raise BadRequestError("invalid commerce signal payload")  # noqa: B904
    from connectors.provider_runtime.confirmation import ConfirmInteractionService

    result = await _await_or_error(
        ConfirmInteractionService().confirm(
            signal,
            tenant_id=tenant_id,
            provider_identity=connection.provider_identity,
        )
    )
    return APIResponse(data=_as_dict(result)).to_dict()


# ── Health ──────────────────────────────────────────────────────────────────


@router.get("/{connection_id}/health")
async def connection_health(connection_id: str, request: Request):
    tenant_id = _tenant_id(request)
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    report = await _await_or_error(_get_health_engine().report(connection))
    return APIResponse(data=_as_dict(report)).to_dict()


@router.get("/{connection_id}/raw-records")
async def raw_records(connection_id: str, request: Request, limit: int = 50):
    tenant_id = _tenant_id(request)
    orchestrator = _get_orchestrator()
    connection = await _load_connection(orchestrator, connection_id, tenant_id)
    from repositories.lake import BronzeRepository
    from tenancy.rights_authority.projection_shadow import require_governed_read, sources_named

    own = sources_named(f"provider-account:{connection.connection_id}:", f"provider-stream:{connection.connection_id}:")
    await require_governed_read(request, scope_id="provider_raw_records", source_ids=own,
                                subject_kind="provider_connection", subject_id=connection.connection_id)
    # Only what this connection delivered: another account of the same provider has its own connection.
    rows, total = await _await_or_error(BronzeRepository("provider_records").find_connection_raw(
        tenant_id, connection.connection_id, limit=max(1, min(limit, _MAX_LIST_LIMIT))))
    return APIResponse(
        data={
            "items": rows,
            "count": len(rows),
            "total": total,
            "truncated": total > len(rows),
        }
    ).to_dict()


# ── Kyber operator (aggregate-only) ─────────────────────────────────────────


@admin_router.get("/overview")
async def provider_connections_overview(request: Request):
    """Per-provider connection counts by lifecycle state (aggregate-only)."""
    _require_operator(request)
    orchestrator = _get_orchestrator()
    rows = await _await_or_error(orchestrator.connections.find_many(filters={}, limit=ALL_ROWS))
    by_provider: dict[str, dict[str, int]] = {}
    total = 0
    for row in rows:
        identity = str(row.get("provider_identity") or "unknown")
        raw_state = row.get("state") or "unknown"
        # Repo rows may carry the enum member or its string value.
        state = raw_state.value if hasattr(raw_state, "value") else str(raw_state)
        bucket = by_provider.setdefault(identity, {})
        bucket[state] = bucket.get(state, 0) + 1
        total += 1
    return APIResponse(
        data={
            "providers": by_provider,
            "total": total,
            "truncated": total >= 5000,
            "cap": 5000,
        }
    ).to_dict()


@admin_router.get("/system-sources")
async def system_sources(request: Request):
    """Kyber System Sources: Olympus-owned sources in full, tenant sources in aggregate.

    ``olympus``: every connection and grant under the reserved ``olympus``
    scope — state, whether a credential is stored (never the credential),
    account count, and each grant's relationship and permitted uses.
    ``tenants``: per provider, connection counts by state and active grant
    counts by relationship. No tenant id, config or credential is returned.
    """
    _require_operator(request)
    from connectors.integrations.data_rights.models import GrantStatus
    from connectors.integrations.data_rights.service import data_rights_service
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    cap = 5000
    orchestrator = _get_orchestrator()
    rows = await _await_or_error(orchestrator.connections.find_many(filters={}, limit=cap))
    grants = await data_rights_service.list_grants(status=GrantStatus.ACTIVE)

    def _state(row: dict) -> str:
        raw = row.get("state") or "unknown"
        return raw.value if hasattr(raw, "value") else str(raw)

    olympus_connections = []
    tenants: dict[str, dict[str, Any]] = {}
    tenant_ids: set[str] = set()
    for row in rows:
        identity = str(row.get("provider_identity") or "unknown")
        if row.get("tenant_id") == OLYMPUS_SOURCE_TENANT_ID:
            olympus_connections.append({
                "connection_id": row.get("connection_id") or row.get("id"),
                "provider_identity": identity,
                "display_name": row.get("display_name") or identity,
                "state": _state(row),
                "credential_stored": bool(row.get("credential_ref")),
                "account_count": len(row.get("selected_accounts") or []),
                "updated_at": row.get("updated_at"),
            })
            continue
        tenant_ids.add(str(row.get("tenant_id") or ""))
        bucket = tenants.setdefault(identity, {"connections": {}, "grants": {}})
        bucket["connections"][_state(row)] = bucket["connections"].get(_state(row), 0) + 1

    olympus_grants = []
    for grant in grants:
        if grant.revoked_at is not None:
            continue
        if grant.tenant_id == OLYMPUS_SOURCE_TENANT_ID:
            olympus_grants.append({
                "grant_id": grant.data_rights_grant_id,
                "source_id": grant.source_id,
                "connector_id": grant.connector_id,
                "connector_class": grant.connector_class,
                "olympus_baseline_allowed": grant.olympus_baseline_allowed,
                "model_training_allowed": grant.model_training_allowed,
                "commercial_reuse_allowed": grant.commercial_reuse_allowed,
                "granted_at": grant.granted_at,
            })
            continue
        bucket = tenants.setdefault(str(grant.connector_id or "unknown"), {"connections": {}, "grants": {}})
        relationship = str(getattr(grant, "source_relationship", "") or "unclassified")
        bucket["grants"][relationship] = bucket["grants"].get(relationship, 0) + 1

    return APIResponse(data={
        "olympus": {"connections": olympus_connections, "grants": olympus_grants},
        "tenants": {
            "providers": tenants,
            "tenant_count": len(tenant_ids - {""}),
            "connection_count": sum(sum(b["connections"].values()) for b in tenants.values()),
        },
        "truncated": len(rows) >= cap,
    }).to_dict()


@admin_router.get("/health")
async def provider_runtime_health(request: Request):
    """Registry summary: providers loaded, legacy vs native plugin counts."""
    _require_operator(request)
    reg = _get_registry()
    entries = reg.list()
    sources_fn = getattr(reg, "sources", None)
    if callable(sources_fn):
        try:
            source_values = list(dict(sources_fn()).values())
        except Exception:
            source_values = []
    else:
        source_values = []
    if not source_values:
        source_values = [_registry_source(entry) for entry in entries]
    legacy = sum(1 for source in source_values if source == "legacy")
    native = sum(1 for source in source_values if source and source != "legacy")
    return APIResponse(
        data={
            "providers_loaded": len(entries),
            "legacy_count": legacy,
            "native_count": native,
            "environment": "local",
        }
    ).to_dict()


@admin_router.get("/providers")
async def admin_providers(request: Request):
    """S3 — merged operator manifest surface for every installed provider.

    Consumed by Team D's Kyber provider console. Shape per provider:
    identity, display_name, category, readiness.level/state,
    availability.environments, authentication.type, capability badges read from
    the plugin's honest adapter accessors, and a certification verdict.
    Aggregate-only — never config or credential material.
    """
    _require_operator(request)
    reg = _get_registry()
    sources: dict[str, str] = {}
    sources_fn = getattr(reg, "sources", None)
    if callable(sources_fn):
        try:
            sources = dict(sources_fn())
        except Exception:
            sources = {}
    items: list[dict[str, Any]] = []
    for plugin in reg.list():
        identity = _plugin_identity_key(plugin)
        if not identity:
            continue
        try:
            items.append(_admin_provider_item(plugin, sources.get(identity, "")))
        except Exception as exc:  # pragma: no cover - one broken plugin no-opts
            logger.warning("admin providers: skipped broken plugin %r", identity)
            continue
    return APIResponse(data={"providers": items, "count": len(items)}).to_dict()


@admin_router.post("/certify")
async def certify_provider_route(body: CertifyBody, request: Request):
    """Run the certification harness against an installed provider plugin."""
    _require_operator(request)
    plugin = _get_registry().get(body.identity_key)
    if plugin is None:
        raise NotFoundError("provider")
    from connectors.provider_runtime.certification import certify_provider

    report = certify_provider(plugin)
    return APIResponse(data=_as_dict(report)).to_dict()


@admin_router.get("/tenants/{tenant_id}")
async def provider_runtime_tenant_view(tenant_id: str, request: Request):
    """Connections + health for one tenant (Kyber operator drill-down)."""
    _require_operator(request)
    orchestrator = _get_orchestrator()
    connections = await _await_or_error(
        orchestrator.connections.list_for_tenant(tenant_id, limit=ALL_ROWS)
    )
    items: list[dict[str, Any]] = []
    health_engine = _get_health_engine()
    for connection in connections:
        item: dict[str, Any] = {"connection": _as_dict(connection)}
        try:
            item["health"] = _as_dict(await health_engine.report(connection))
        except Exception as exc:
            safe = getattr(exc, "safe_message", None)
            item["health"] = None
            item["health_error"] = (
                safe if isinstance(safe, str) and safe.strip() else "health unavailable"
            )
        items.append(item)
    return APIResponse(data={"tenant_id": tenant_id, "items": items}).to_dict()


@admin_router.post("/decommission/{connector_type}")
async def decommission_legacy_connector(connector_type: str, request: Request):
    """WS7 — operator-gated, per-provider decommission of a legacy connector.

    Shopify is the only decommissionable legacy connector in this build
    (``DECOMMISSIONABLE_CONNECTOR_TYPES``); the six new providers ship no
    legacy connector, so the surface is intentionally minimal and never
    core-first. Retirement is idempotent — a repeat call is a stable
    ``already_retired`` no-op that preserves the original timestamp. The
    retirement ledger is process-local; persistence across restarts is a
    documented follow-on (WS7, F-3) and out of scope here.

    Operator-gated first (``_require_operator``), then flag-gated on the
    runtime master flag AND ``provider_legacy_decommission`` (DECISION 3) —
    with the follow-on flag off the route is inert, a real gate rather than a
    no-op claim. An unknown type surfaces as a typed 404; a native-only
    provider (registered but outside the decommissionable set) as a 400.
    """
    _require_operator(request)
    if not _legacy_decommission_available():
        raise NotFoundError("legacy decommission is not enabled")
    from connectors.integrations.connectors.registry import (
        CONNECTORS,
        retire_connector_type,
    )

    result = retire_connector_type(CONNECTORS, connector_type)
    if not result.ok:
        # Registry today emits only "unknown" / "not_eligible" for ok=False;
        # the fallback keeps any future typed failure a 4xx, never a 200.
        if result.status == "unknown":
            raise NotFoundError(result.detail)
        raise BadRequestError(result.detail)
    return APIResponse(data=asdict(result)).to_dict()


# ── Public provider webhook ingestion ───────────────────────────────────────
# UNAUTHENTICATED by API key (listed in PUBLIC_PATH_PREFIXES). Security is
# enforced inside the gateway via provider-native signature verification.


@webhook_public_router.post("/{identity_key}")
async def provider_webhook_ingest(identity_key: str, request: Request):
    """Public provider webhook delivery.

    Security: this route is UNAUTHENTICATED by API key (listed in
    ``PUBLIC_PATH_PREFIXES``). Authorization is enforced inside the gateway by
    cryptographic proof that the caller holds the connection's webhook secret:
    a signature scheme requires a verifying signature, and ``endpoint_secret``
    requires a caller-presented per-connection endpoint token. A delivery that
    cannot be proven is DENIED with tenantless bounded-reason telemetry and a
    generic 4xx — never silently accepted or written into a tenant's Bronze
    store. Pre-auth lookup outcomes are not exposed to the caller.

    ``X-Aether-Tenant-ID`` is only a routing hint to locate the connection to
    verify against; it is NOT an authorization signal. Tenant-scoped delivery
    evidence is persisted only after the connection's secret proves the caller
    owns it and the canonical tenant rights authority admits raw storage, so
    the header cannot be forged to inject into another tenant.

    Headers:
      X-Aether-Tenant-ID: <tenant_id>            (routing hint, required)
      X-Signature / X-Aether-Signature: <sig>    (signature schemes)
      X-Aether-Webhook-Endpoint-Token: <token>   (endpoint_secret schemes)
    """
    tenant_id = request.headers.get("X-Aether-Tenant-ID", "").strip()
    if not tenant_id:
        raise BadRequestError("X-Aether-Tenant-ID header is required")
    signature = (
        request.headers.get("X-Signature", "").strip()
        or request.headers.get("X-Aether-Signature", "").strip()
    )
    raw_body = await request.body()
    try:
        result = await _get_gateway().ingest(
            identity_key,
            raw_body=raw_body,
            headers=dict(request.headers),
            signature=signature,
            tenant_id=tenant_id,
        )
    except Exception as exc:
        _raise_runtime_error(exc)
    # Transient persistence/processing failures are retryable by the provider;
    # permanent mode/trust/scope denials stay closed 4xx responses.
    if not result.get("accepted", False):
        reason = str(result.get("reason") or "webhook_rejected")
        if reason in {
            "raw_persist_failed",
            "normalization_failed",
            "event_persist_failed",
        }:
            raise AetherError(ErrorCode.INTERNAL, f"webhook processing failed: {reason}")
        raise ForbiddenError(f"webhook rejected: {reason}")  # noqa: B904
    return APIResponse(data=_as_dict(result)).to_dict()
