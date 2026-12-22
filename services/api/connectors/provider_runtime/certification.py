"""Contract certification harness for the Universal Provider Runtime.

:func:`certify_provider` runs a fixed set of honesty checks against a provider
plugin and returns a :class:`~shared.integration_contracts.certification.CertificationReport`.
Every check produces a :class:`CertificationCheck` with an explicit pass/fail
verdict — a dishonest plugin must yield ``passed=False`` with a *failing* check,
never a false pass.

Honesty invariants enforced here:

* the identity parses and all three segments are non-empty;
* the manifest passes §32 ``validate_manifest``;
* the capability set is honest (``connectors.provider_runtime.validation.capability_violations``);
* an optional secret is covered by a complete, explicit credential profile;
  without profiles the original required-secret rule remains unchanged;
* ``webhooks.supported`` implies a verification scheme AND a webhook adapter;
* the normalizer never raises on an opaque record (events or dropped);
* auth/pull adapters (when present) return an ``AdapterResult`` — never raise —
  for a no-credential context, without leaking secrets into ``safe_message``;
* declared outputs/destinations are non-empty, cleanly-parseable strings;
* readiness is never overclaimed: the report's readiness is the manifest's own
  claim verbatim, and the claimed ``level`` may never exceed the evidence its
  state token supports.

NO live network calls are made during certification: adapters are exercised with
a no-credential :class:`~shared.integration_contracts.acquisition.AcquisitionContext`
so a conforming adapter short-circuits without a network call. When an adapter's
no-credential behavior cannot be proven without a call, the check is recorded as
a structural check (adapter present + returns ``AdapterResult``) and the detail
says so.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from shared.certification.readiness import CredentialReadiness
from shared.integration_contracts.acquisition import AcquisitionContext, ProviderAccount
from shared.integration_contracts.certification import (
    CertificationCheck,
    CertificationReport,
)
from shared.integration_contracts.events import make_raw_record
from shared.integration_contracts.identity import IdentityError, parse_identity
from shared.integration_contracts.manifest import (
    ManifestValidationError,
    credential_profile_violations,
    validate_manifest,
)
from shared.integration_contracts.normalization import NormalizationResult
from shared.integration_contracts.plugin import (
    PluginValidationError,
    plugin_identity_key,
)
from shared.integration_contracts.results import AdapterResult

__all__ = ["certify_provider", "run_live_certification"]


# Highest productization level a given readiness token's evidence supports.
# Readiness is NEVER upgraded by the harness — the report carries the manifest's
# claim as-is — but a manifest claiming a *level* beyond its state token's
# evidence is an overclaim and must fail certification.
_STATE_LEVEL_CEILING: dict[CredentialReadiness, int] = {
    CredentialReadiness.SCAFFOLDED: 1,
    CredentialReadiness.CREDENTIAL_WAITING: 2,
    CredentialReadiness.REPLAY_VALIDATED: 3,
    CredentialReadiness.SANDBOX_VALIDATED: 4,
    CredentialReadiness.PARTNER_LIVE: 5,
    CredentialReadiness.DEGRADED: 2,
    CredentialReadiness.DISABLED: 1,
}


def _capability_violations(plugin: Any) -> list[str]:
    """Delegate to Team A's capability-honesty validator.

    Kept behind a module-level indirection so tests can inject a fake without
    importing Team A's module. Raises ``ImportError`` (loudly) when the contract
    validator is not installed.
    """
    from connectors.provider_runtime.validation import capability_violations

    return capability_violations(plugin)


def _run_async(coro_factory: Any) -> Any:
    """Run a coroutine from this sync harness.

    Uses ``asyncio.run`` when no loop is running; when a loop IS already running
    (e.g. inside an async test), the coroutine is run in a private worker-thread
    loop so the sync harness never deadlocks the caller's loop.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro_factory()).result()


def _resolve_identity(plugin: Any) -> str:
    """Best-effort canonical identity, tolerating broken plugins.

    Prefers the cross-checked ``plugin_identity_key``; falls back to the plugin's
    own identity/manifest surfaces. Never raises — a broken plugin surfaces as a
    failed ``identity_wellformed`` check instead of crashing the harness.
    """
    try:
        return plugin_identity_key(plugin)
    except (PluginValidationError, AttributeError):
        pass
    try:
        return str(plugin.identity().key)  # type: ignore[attr-defined]
    except Exception:
        pass
    try:
        return str(plugin.manifest().identity_key)  # type: ignore[attr-defined]
    except Exception:
        pass
    return "unknown"


def _plugin_version(plugin: Any) -> str:
    """Plugin version attribute/accessor, or ``""`` when absent."""
    value = getattr(plugin, "version", None)
    if callable(value):
        try:
            value = value()
        except Exception:
            value = None
    if not value:
        value = getattr(plugin, "plugin_version", None)
        if callable(value):
            try:
                value = value()
            except Exception:
                value = None
    return str(value) if value else ""


def _check_passed(name: str, detail: str = "") -> CertificationCheck:
    return CertificationCheck(name=name, passed=True, detail=detail)


def _check_failed(name: str, detail: str) -> CertificationCheck:
    return CertificationCheck(name=name, passed=False, detail=detail)


def _safe_failure_detail(exc: Exception, *, fallback: str) -> str:
    """Build a check-failure detail from an exception WITHOUT leaking secrets.

    Only ``safe_message`` (Team D) is ever used; the raw exception string and
    its ``details`` dict are deliberately never surfaced.
    """
    safe = getattr(exc, "safe_message", None)
    if isinstance(safe, str) and safe.strip():
        return f"{fallback}: {safe}"
    return fallback


# ── Individual checks ──────────────────────────────────────────────────────


async def _identity_wellformed(plugin: Any) -> CertificationCheck:
    try:
        key = plugin_identity_key(plugin)
        identity = parse_identity(key)
    except (PluginValidationError, IdentityError, AttributeError, ValueError) as exc:
        return _check_failed(
            "identity_wellformed",
            f"plugin identity does not parse to family.product.capability: "
            f"{_safe_failure_detail(exc, fallback='invalid identity')}",
        )
    parts = (identity.family, identity.product, identity.capability)
    if not all(str(p).strip() for p in parts):
        return _check_failed(
            "identity_wellformed",
            f"identity {key!r} has an empty segment",
        )
    return _check_passed("identity_wellformed", f"identity {key!r} is well-formed")


async def _manifest_honest(plugin: Any) -> CertificationCheck:
    try:
        manifest = plugin.manifest()  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "manifest_honest",
            _safe_failure_detail(exc, fallback="manifest() raised"),
        )
    try:
        validate_manifest(manifest)
    except ManifestValidationError as exc:
        violations = "; ".join(exc.violations)
        return _check_failed("manifest_honest", f"manifest violates §32 honesty: {violations}")
    except Exception as exc:  # pragma: no cover - defensive
        return _check_failed(
            "manifest_honest",
            _safe_failure_detail(exc, fallback="manifest validation raised"),
        )
    return _check_passed("manifest_honest", "manifest passes §32 honesty validation")


async def _capability_honest(plugin: Any) -> CertificationCheck:
    try:
        violations = list(_capability_violations(plugin))
    except Exception as exc:
        return _check_failed(
            "capability_honest",
            _safe_failure_detail(exc, fallback="capability_violations raised"),
        )
    if violations:
        return _check_failed(
            "capability_honest", f"capability overclaims: {'; '.join(str(v) for v in violations)}"
        )
    return _check_passed("capability_honest", "capability set matches adapter accessors")


async def _credential_schema_honest(plugin: Any) -> CertificationCheck:
    try:
        manifest = plugin.manifest()  # type: ignore[attr-defined]
        schema = manifest.authentication.credential_schema
        profiles = manifest.authentication.credential_profiles
    except Exception as exc:
        return _check_failed(
            "credential_schema_honest",
            _safe_failure_detail(exc, fallback="credential schema unavailable"),
        )
    violations: list[str] = []
    violations.extend(credential_profile_violations(manifest))
    profiled_fields = {
        field for profile in profiles for field in profile.required_fields
    }
    for field in schema:
        name = str(getattr(field, "name", "") or "").strip()
        if not name:
            violations.append("a credential field has an empty name")
        secret = bool(getattr(field, "secret", False))
        required = bool(getattr(field, "required", False))
        if secret and not required and name not in profiled_fields:
            violations.append(f"secret field {name!r} is declared optional (required=False)")
    if violations:
        return _check_failed("credential_schema_honest", "; ".join(violations))
    return _check_passed(
        "credential_schema_honest",
        "each optional secret is required by an explicit mode profile; field names are non-empty",
    )


async def _webhook_scheme_honest(plugin: Any) -> CertificationCheck:
    try:
        webhooks = plugin.manifest().webhooks  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "webhook_scheme_honest",
            _safe_failure_detail(exc, fallback="webhooks declaration unavailable"),
        )
    if not bool(getattr(webhooks, "supported", False)):
        return _check_passed("webhook_scheme_honest", "webhooks not declared; nothing to verify")
    scheme = str(getattr(webhooks, "verification_scheme", "") or "").strip()
    if not scheme:
        return _check_failed(
            "webhook_scheme_honest",
            "webhooks.supported=True requires a non-empty verification_scheme",
        )
    try:
        adapter = plugin.webhook()  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "webhook_scheme_honest",
            _safe_failure_detail(exc, fallback="webhook adapter accessor raised"),
        )
    if adapter is None:
        return _check_failed(
            "webhook_scheme_honest",
            f"manifest claims webhooks (scheme={scheme!r}) but no webhook adapter is present",
        )
    return _check_passed(
        "webhook_scheme_honest", f"webhook scheme {scheme!r} declared and adapter present"
    )


async def _normalizer_roundtrip(plugin: Any) -> CertificationCheck:
    identity = _resolve_identity(plugin)
    record = make_raw_record(
        provider_identity=identity,
        provider_record_id="__cert_probe__",
        provider_record_type="certification_probe",
        payload={"opaque": True, "certification": "probe"},
    )
    try:
        normalizer = plugin.normalizer()  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "normalizer_roundtrip",
            _safe_failure_detail(exc, fallback="normalizer() accessor raised"),
        )
    if normalizer is None:
        return _check_failed("normalizer_roundtrip", "plugin exposes no normalizer")
    try:
        result = normalizer.normalize(record)
    except Exception as exc:
        return _check_failed(
            "normalizer_roundtrip",
            _safe_failure_detail(exc, fallback="normalizer raised on an opaque record"),
        )
    if not isinstance(result, NormalizationResult):
        return _check_failed(
            "normalizer_roundtrip",
            f"normalizer returned {type(result).__name__}, expected NormalizationResult",
        )
    dropped = len(result.dropped)
    events = len(result.events)
    return _check_passed(
        "normalizer_roundtrip",
        f"normalizer returned a NormalizationResult ({events} events, {dropped} dropped)",
    )


async def _auth_contract(plugin: Any) -> CertificationCheck:
    try:
        auth = plugin.auth()  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "auth_contract",
            _safe_failure_detail(exc, fallback="auth adapter accessor raised"),
        )
    if auth is None:
        return _check_passed("auth_contract", "no auth adapter declared; nothing to verify")
    identity = _resolve_identity(plugin)
    context = AcquisitionContext(tenant_id="__cert__", provider_identity=identity, credential=None)
    try:
        result = await auth.validate_credentials(context)
    except Exception as exc:
        return _check_failed(
            "auth_contract",
            _safe_failure_detail(
                exc,
                fallback="auth adapter raised for a no-credential context (never a network call)",
            ),
        )
    if not isinstance(result, AdapterResult):
        return _check_failed(
            "auth_contract",
            f"auth adapter returned {type(result).__name__}, expected AdapterResult",
        )
    # Structural no-credential check: the adapter short-circuited with a result
    # (typically not_supported / unauthorized) without raising. Whether it made
    # a network call cannot be proven here; the no-credential contract is that
    # it MUST NOT need one.
    return _check_passed(
        "auth_contract",
        f"auth adapter returned AdapterResult(status={result.status.value}) "
        "for a no-credential context",
    )


async def _pull_contract(plugin: Any) -> CertificationCheck:
    try:
        pull = plugin.pull()  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "pull_contract",
            _safe_failure_detail(exc, fallback="pull adapter accessor raised"),
        )
    if pull is None:
        return _check_passed("pull_contract", "no pull adapter declared; nothing to verify")
    identity = _resolve_identity(plugin)
    context = AcquisitionContext(tenant_id="__cert__", provider_identity=identity, credential=None)
    try:
        result = await pull.fetch(context, cursor=None)
    except Exception as exc:
        return _check_failed(
            "pull_contract",
            _safe_failure_detail(
                exc,
                fallback="pull adapter raised for a no-credential context (never a network call)",
            ),
        )
    if not isinstance(result, AdapterResult):
        return _check_failed(
            "pull_contract",
            f"pull adapter returned {type(result).__name__}, expected AdapterResult",
        )
    return _check_passed(
        "pull_contract",
        f"pull adapter returned AdapterResult(status={result.status.value}) "
        "for a no-credential context",
    )


def _clean_output(value: Any) -> Optional[str]:
    """A claim is clean when it is a non-empty string with no stray whitespace."""
    if not isinstance(value, str):
        return f"output {value!r} is not a string"
    stripped = value.strip()
    if not stripped:
        return "output entry is empty"
    if stripped != value:
        return f"output {value!r} has leading/trailing whitespace"
    if any(ch in value for ch in "\r\n\t"):
        return f"output {value!r} contains control whitespace"
    return None


async def _outputs_claimed(plugin: Any) -> CertificationCheck:
    try:
        manifest = plugin.manifest()  # type: ignore[attr-defined]
        outputs = list(getattr(manifest, "data_outputs", None) or [])
        destinations = list(getattr(manifest, "product_destinations", None) or [])
    except Exception as exc:
        return _check_failed(
            "outputs_claimed",
            _safe_failure_detail(exc, fallback="data_outputs/product_destinations unavailable"),
        )
    problems: list[str] = []
    for claim in (*outputs, *destinations):
        problem = _clean_output(claim)
        if problem:
            problems.append(problem)
    if problems:
        return _check_failed("outputs_claimed", "; ".join(problems))
    return _check_passed(
        "outputs_claimed",
        f"{len(outputs)} data output(s) and {len(destinations)} product destination(s) are clean",
    )


async def _readiness_not_overclaimed(plugin: Any) -> CertificationCheck:
    try:
        readiness = plugin.manifest().readiness  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "readiness_not_overclaimed",
            _safe_failure_detail(exc, fallback="readiness declaration unavailable"),
        )
    raw_level = getattr(readiness, "level", 0)
    try:
        level = int(raw_level)
    except (TypeError, ValueError):
        return _check_failed(
            "readiness_not_overclaimed",
            f"readiness.level={raw_level!r} is not a valid integer level",
        )
    state = getattr(readiness, "state", None)
    if not 1 <= level <= 5:
        return _check_failed(
            "readiness_not_overclaimed",
            f"readiness.level={level} is outside the allowed 1..5 range",
        )
    ceiling = _STATE_LEVEL_CEILING.get(state)
    if ceiling is not None and level > ceiling:
        return _check_failed(
            "readiness_not_overclaimed",
            f"readiness.level={level} exceeds the evidence for state={state!r} "
            f"(max {ceiling}); the manifest overclaims productization",
        )
    return _check_passed(
        "readiness_not_overclaimed",
        f"readiness.level={level} matches state={state!r} evidence (never upgraded)",
    )


async def _live_evidence_supports_claim(plugin: Any) -> CertificationCheck:
    """A sandbox or live readiness claim needs committed live evidence.

    The level ceiling above only bounds a level by its state token. This check
    makes the token itself honest: ``sandbox_validated`` / ``partner_live``
    require a passing, fresh, version-matching record from a real run of this
    plugin's adapters (``shared.integration_contracts.live_evidence``).
    """
    from shared.integration_contracts.live_evidence import evidence_problem, required_realm

    try:
        state = plugin.manifest().readiness.state  # type: ignore[attr-defined]
    except Exception as exc:
        return _check_failed(
            "live_evidence_supports_claim",
            _safe_failure_detail(exc, fallback="readiness declaration unavailable"),
        )
    if required_realm(state) is None:
        return _check_passed(
            "live_evidence_supports_claim", f"state={state!r} needs no live evidence"
        )
    problem = evidence_problem(_resolve_identity(plugin), _plugin_version(plugin), state)
    if problem:
        return _check_failed("live_evidence_supports_claim", problem)
    return _check_passed(
        "live_evidence_supports_claim", f"state={state!r} is backed by a committed live record"
    )


# ── The harness ────────────────────────────────────────────────────────────


async def _run_checks(plugin: Any) -> list[CertificationCheck]:
    return [
        await _identity_wellformed(plugin),
        await _manifest_honest(plugin),
        await _capability_honest(plugin),
        await _credential_schema_honest(plugin),
        await _webhook_scheme_honest(plugin),
        await _normalizer_roundtrip(plugin),
        await _auth_contract(plugin),
        await _pull_contract(plugin),
        await _outputs_claimed(plugin),
        await _readiness_not_overclaimed(plugin),
        await _live_evidence_supports_claim(plugin),
    ]


def certify_provider(plugin: Any, *, environment: str = "local") -> CertificationReport:
    """Certify one provider plugin against the fixed contract surface.

    Returns a :class:`CertificationReport` whose ``readiness`` is the manifest's
    own claim VERBATIM — the harness never upgrades readiness. ``passed`` is the
    conjunction of every check; a dishonest plugin yields ``passed=False`` with a
    failing check, never a false pass.
    """
    identity = _resolve_identity(plugin)
    checks = _run_async(lambda: _run_checks(plugin))

    manifest_readiness = None
    try:
        manifest_readiness = plugin.manifest().readiness  # type: ignore[attr-defined]
    except Exception:
        pass
    if manifest_readiness is None:
        from shared.integration_contracts.manifest import ManifestReadiness

        manifest_readiness = ManifestReadiness(
            state=CredentialReadiness.SCAFFOLDED, level=1
        )

    return CertificationReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        identity=identity,
        plugin_version=_plugin_version(plugin),
        readiness=manifest_readiness,
        environment=environment,
        checks=checks,
        passed=all(check.passed for check in checks),
    )


# ── Live certification (supplied credential, real provider sandbox) ─────────
#
# Unlike certify_provider, this makes network calls: it runs a plugin's own
# adapters with a supplied credential (validation, connection test, account
# discovery and selection, one pull page, normalization) and summarizes the run
# as a record for config/provider_live_certification.json. Only safe facts are
# kept: check names, pass/fail, adapter error codes, counts, event types, drop
# reason codes, the realm and the API host. Never the credential, a payload, an
# account name or a customer field. scripts/certify_provider_live.py drives it.

_LIVE_DROP_REASON = re.compile(r"^[^:]+:(.+)$")


def _live_check(name: str, passed: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def _drop_reason(dropped: str) -> str:
    """``<record_id>:<reason>`` → ``<reason>`` (record ids are not evidence)."""
    match = _LIVE_DROP_REASON.match(dropped)
    return match.group(1) if match else "unspecified"


async def run_live_certification(
    plugin: Any,
    *,
    credential: Any,
    config: dict[str, Any],
    stream_id: Optional[str],
    api_host: str,
    pull_config: Callable[[ProviderAccount], dict[str, Any]] = lambda _account: {},
    tenant_id: str = "live-certification",
    connection_id: str = "live-certification",
) -> dict[str, Any]:
    identity = plugin.identity().key
    checks: list[dict[str, Any]] = []
    realm: Optional[str] = config.get("source_account_realm")
    counts = {"records": 0, "events": 0, "dropped": 0}
    event_types: set[str] = set()
    drop_reasons: set[str] = set()

    def ctx(**extra: Any) -> AcquisitionContext:
        return AcquisitionContext(
            tenant_id=tenant_id,
            provider_identity=identity,
            connection_id=connection_id,
            credential=credential,
            **extra,
        )

    validated = await plugin.auth().validate_credentials(ctx(config=dict(config)))
    checks.append(_live_check("validate_credentials", validated.success, validated.error_code or "ok"))
    tested = await plugin.auth().test(ctx(config=dict(config)))
    checks.append(_live_check("connection_test", tested.success, tested.error_code or "ok"))
    if tested.success and isinstance(tested.data, dict):
        realm = tested.data.get("source_account_realm") or realm

    account: Optional[ProviderAccount] = None
    if tested.success:
        discovered = await plugin.account().discover_accounts(ctx(config=dict(config)))
        verified = [a for a in (discovered.data or []) if a.external_id] if discovered.success else []
        account = verified[0] if verified else None
        checks.append(
            _live_check(
                "account_discovery",
                account is not None,
                "verified account" if account is not None else (discovered.error_code or "no verified account"),
            )
        )
        account_realm = (account.metadata or {}).get("source_account_realm") if account else None
        realm = account_realm or realm
    if account is not None:
        selected = await plugin.account().select_account(
            ctx(config=dict(config)), account_id=account.account_id
        )
        checks.append(_live_check("account_selection", selected.success, selected.error_code or "ok"))
        page_config = {**config, **pull_config(account)}
        fetched = await plugin.pull().fetch(
            ctx(config=page_config, account_id=account.account_id, stream_id=stream_id),
            cursor=None,
        )
        records = list(fetched.data.records) if fetched.success else []
        counts["records"] = len(records)
        checks.append(
            _live_check(
                "pull_page",
                fetched.success and bool(records),
                f"{len(records)} record(s)" if fetched.success else (fetched.error_code or "failed"),
            )
        )
        normalizer = plugin.normalizer()
        failures = 0
        for record in records:
            if record.source_account_realm not in (None, realm):
                failures += 1
                continue
            try:
                result = normalizer.normalize(record)
            except Exception:  # noqa: BLE001 - a raising normalizer fails the check
                failures += 1
                continue
            counts["events"] += len(result.events)
            counts["dropped"] += len(result.dropped)
            event_types.update(event.event_type for event in result.events)
            drop_reasons.update(_drop_reason(item) for item in result.dropped)
        checks.append(
            _live_check(
                "normalize",
                bool(records) and failures == 0 and counts["events"] > 0,
                f"{counts['events']} event(s), {counts['dropped']} drop(s), {failures} failure(s)",
            )
        )

    return {
        "identity": identity,
        "plugin_version": str(getattr(plugin, "version", "")),
        "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source_account_realm": realm,
        "api_host": api_host,
        "stream_id": stream_id,
        "checks": checks,
        "counts": counts,
        "event_types": sorted(event_types),
        "drop_reasons": sorted(drop_reasons),
        "passed": bool(checks) and all(check["passed"] for check in checks)
        and {c["name"] for c in checks} >= {
            "validate_credentials", "connection_test", "account_discovery", "pull_page", "normalize"
        },
    }
