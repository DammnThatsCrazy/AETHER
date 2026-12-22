"""
Aether Service — ML Serving
Model inference API, feature serving, and prediction caching.

This service acts as a gateway to the ML serving API (aether-ml). Requests
are validated, cached, and forwarded to the inference backend. When the ML
serving API is unreachable, cached predictions are returned where available.

Model identity is governed entirely by the canonical ML registry.
No hardcoded model lists exist here.

Security:
  - Tenant permission ml:inference required for all prediction endpoints.
  - Batch prediction requires ml:batch permission (privileged/internal only).
  - Pre-request extraction defense is applied before forwarding to serving.
  - Post-response output is taken from PostResponseResult.output.
  - Deprecated model aliases resolve to canonical IDs with a deprecation warning in the response.
"""

from __future__ import annotations

import os
import time
import warnings
from typing import Any, Optional
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from shared.common.common import APIResponse, BadRequestError, ForbiddenError, NotFoundError, ServiceUnavailableError
from shared.cache.cache import CacheClient, CacheKey, TTL
from shared.events.events import Event, EventProducer, Topic
from shared.logger.logger import get_logger, metrics
from dependencies.providers import get_cache, get_producer

logger = get_logger("aether.service.ml_serving")
router = APIRouter(prefix="/v1/ml", tags=["ML Serving"])

# ---------------------------------------------------------------------------
# Lazy-loaded extraction defense layer
# ---------------------------------------------------------------------------

_defense_layer = None

# Per-process model version cache: maps canonical_id → artifact_version string.
# Populated lazily from ml_result when the serving API includes "artifact_version".
# Starts empty; both lookup and set use the same version, so keys are always consistent.
# When the ML serving API is updated to return artifact_version, promotions will
# automatically produce versioned keys that differ from pre-promotion cached keys.
_model_version_cache: dict[str, str] = {}


def _prediction_cache_hash(
    tenant_id: str, features: dict, consent_purposes: list
) -> str:
    """A digest binding the cached prediction to its tenant, feature VALUES, and
    consent scope.

    Without this, the prediction cache key was ``(model, entity_id)`` only, so two
    different feature payloads for the same entity — or a different tenant/consent
    scope — collided on the same cached prediction. Feature-as-of, when present in
    the features, is included by virtue of being part of the feature payload.
    """
    import hashlib
    import json

    payload = json.dumps(
        {
            "tenant": tenant_id,
            "features": features or {},
            "consent": sorted(consent_purposes or []),
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _get_defense_layer():
    """Get the extraction defense layer. Returns None if disabled/unavailable."""
    global _defense_layer
    if _defense_layer is not None:
        return _defense_layer
    try:
        from config.settings import settings
        if not settings.extraction_defense.enabled:
            return None
        from governance.model_extraction_defense import ExtractionDefenseLayer
        _defense_layer = ExtractionDefenseLayer.from_env()
        logger.info("ML serving: extraction defense layer loaded")
    except (ImportError, Exception) as e:
        logger.debug("Extraction defense not available for ML serving: %s", e)
        _defense_layer = None
    return _defense_layer


# ---------------------------------------------------------------------------
# Registry-backed model resolution
# ---------------------------------------------------------------------------

def _resolve_canonical(name_or_alias: str) -> tuple[str, bool]:
    """
    Resolve any model name/alias to a canonical model ID.

    Returns (canonical_id, was_deprecated_alias).
    Raises BadRequestError for unknown names.
    """
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            from common.model_registry import resolve_model_id, list_models
            canonical = resolve_model_id(name_or_alias)
        was_deprecated = any(issubclass(w.category, DeprecationWarning) for w in caught)
    except ImportError as exc:
        raise ServiceUnavailableError("Canonical model registry is unavailable") from exc

    if canonical is None:
        known = sorted(m.model_id for m in list_models())
        raise BadRequestError(
            f"Unknown model: '{name_or_alias}'. "
            f"Known model IDs: {known}. "
            "See docs/operations/ML-TRAINING-GUIDE.md for the full model list."
        )

    return canonical, was_deprecated


def _get_serving_endpoint(canonical_id: str) -> str:
    """Return the ML serving API path for a canonical model ID."""
    try:
        from common.model_registry import get_model
        entry = get_model(canonical_id)
        if entry and entry.serving_endpoint:
            return entry.serving_endpoint
    except ImportError as exc:
        raise ServiceUnavailableError("Canonical model registry is unavailable") from exc
    raise ServiceUnavailableError(f"No serving endpoint is registered for model '{canonical_id}'")


def _batch_requires_privileged(canonical_id: str) -> bool:
    """Return True if batch prediction for this model requires privileged caller."""
    try:
        from common.model_registry import get_model
        entry = get_model(canonical_id)
        if entry is not None:
            return entry.batch_requires_privileged
    except ImportError as exc:
        raise ServiceUnavailableError("Canonical model registry is unavailable") from exc
    return True  # Fail secure for unknown registry records.

# ---------------------------------------------------------------------------
# ML serving URL
# ---------------------------------------------------------------------------

_ML_SERVING_INLINE = os.getenv("ML_SERVING_INLINE", "false").lower() == "true"


def _resolve_serving_url(*, configured: str | None = None, inline: bool | None = None) -> str:
    """Resolve the serving URL without turning inline mode into a dead proxy.

    Terraform intentionally leaves ``ML_SERVING_URL`` empty for consolidated
    profiles.  The gateway still owns the legacy ``/v1/ml`` API, so an empty
    URL must resolve to the backend's own listener when the inline router is
    mounted; otherwise model-list and inference requests silently degrade to
    the registry-only/unreachable fallback even though the serving code is in
    the image.
    """
    is_inline = _ML_SERVING_INLINE if inline is None else inline
    value = os.getenv("ML_SERVING_URL", "") if configured is None else configured
    value = value.strip()
    if value:
        return value.rstrip("/")
    if is_inline:
        return "http://127.0.0.1:8000"
    return "http://localhost:8080"


_ML_SERVING_URL = _resolve_serving_url()

# Shared async HTTP client (thread-safe lazy init)
_http_client: Optional[httpx.AsyncClient] = None
_client_lock = __import__("threading").Lock()


def service_auth_headers() -> dict[str, str]:
    """The credential standalone ML serving requires (``X-Service-Token``).

    services/ml/serving/src/api.py::_require_service_token rejects requests
    without ``ML_SERVICE_TOKEN`` in staging and production unless serving is
    embedded inline. Empty when no token is configured (local / inline)."""
    import os

    token = os.environ.get("ML_SERVICE_TOKEN", "")
    return {"X-Service-Token": token} if token else {}


def _get_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is not None:
        return _http_client
    with _client_lock:
        if _http_client is None:
            _http_client = httpx.AsyncClient(
                base_url=_ML_SERVING_URL,
                timeout=httpx.Timeout(30.0, connect=5.0),
                headers=service_auth_headers(),
            )
    return _http_client


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class PredictionRequest(BaseModel):
    model_name: str
    entity_id: str
    features: dict[str, Any] = Field(default_factory=dict)
    use_cache: bool = True
    # Consent purposes the subject has granted for this inference (§3.9). Optional
    # and additive: absent means "unknown", which records evidence and, under
    # enforcement, fails closed for consent-scoped models.
    consent_purposes: list[str] = Field(default_factory=list)


class BatchPredictionRequest(BaseModel):
    model_name: str
    entities: list[dict[str, Any]] = Field(..., min_length=1, max_length=100)


class ProfileEvaluationRequest(BaseModel):
    model_id: str = Field(min_length=1, max_length=128)
    artifact_version: str = Field(min_length=1, max_length=128)
    window_start: datetime
    window_end: datetime
    split: str = Field(pattern=r"^(evaluation|holdout)$")


# ---------------------------------------------------------------------------
# Payload builders — canonical-ID-based
# ---------------------------------------------------------------------------


@router.post("/model-governance/profile-evaluations")
async def evaluate_profile_model(body: ProfileEvaluationRequest, request: Request):
    """Run a tenant-scoped evaluation from exact persisted predictions/outcomes."""
    tenant = request.state.tenant
    tenant.require_permission("admin")
    actor_id = getattr(tenant, "user_id", None)
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise ForbiddenError("authenticated tenant administrator required")
    from intelligence.model_governance.evaluations import evaluate_profile_artifact
    try:
        result = await evaluate_profile_artifact(
            tenant.tenant_id, body.model_id, body.artifact_version,
            window_start=body.window_start, window_end=body.window_end,
            split=body.split, actor_id=actor_id,
        )
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    return APIResponse(data=result).to_dict()


@router.get("/model-governance/profile-evaluations/{evaluation_id}")
async def read_profile_model_evaluation(evaluation_id: str, request: Request):
    """Read exact tenant evaluation samples for a model-governance admin."""
    tenant = request.state.tenant
    tenant.require_permission("admin")
    from intelligence.model_governance.evaluations import ModelEvaluationRepository
    result = await ModelEvaluationRepository().get_evaluation(tenant.tenant_id, evaluation_id)
    if result is None or result.get("domain") != "profile360":
        raise NotFoundError("profile model evaluation not found")
    return APIResponse(data=result).to_dict()


def _build_payload(canonical_id: str, entity_id: str, features: dict[str, Any]) -> dict[str, Any]:
    """Build the correct payload shape for each model's serving endpoint."""
    if canonical_id in ("intent_prediction", "bot_detection", "session_scorer"):
        return {"session_id": entity_id, "features": features}
    if canonical_id in ("churn_prediction", "ltv_prediction"):
        return {"identity_id": entity_id, "features": features}
    if canonical_id == "journey_prediction":
        # Do NOT fabricate observed events: absent means empty/unknown, not a
        # synthetic "page_view" the caller never actually reported.
        events = features.get("observed_events", [])
        return {"identity_id": entity_id, "observed_events": events}
    if canonical_id == "campaign_attribution":
        touchpoints = features.get("touchpoints", [])
        return {"conversion_id": entity_id, "touchpoints": touchpoints}
    # Generic batch-style for remaining models
    return {"model": canonical_id, "instances": [features]}


# ---------------------------------------------------------------------------
# Prediction-envelope + telemetry-honesty helpers
# ---------------------------------------------------------------------------


def _derive_confidence(ml_result: Any) -> Optional[float]:
    """Honest confidence for telemetry: the model's reported confidence, or None.

    A missing confidence is *unknown*, not zero. Defaulting to ``0.0`` would
    assert a definite "no confidence" the model never expressed (0 is a claim).
    Consumers must treat ``None`` as unknown rather than as a 0.0 datapoint.
    """
    if isinstance(ml_result, dict):
        raw = ml_result.get("confidence")
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                return None
    return None


def _grounded_signal(ml_result: Any) -> Optional[int]:
    """Honest grounding signal for the CIS retrieval trace — never a hardcoded 1.

    These serving models return prediction probabilities/confidence but do NOT
    currently return grounding evidence (citations, sources, retrieved nodes), so
    grounding is genuinely unknown at this call site. We therefore derive it only
    from what the model actually returned:

      * an explicit boolean ``grounded`` field on the result -> that value (0/1),
      * a non-empty evidence collection (citations/sources/evidence/…) -> 1,
      * an empty evidence collection -> 0,
      * nothing to go on -> ``None`` (unknown; we do NOT assert 1).
    """
    if not isinstance(ml_result, dict):
        return None
    if "grounded" in ml_result:
        raw = ml_result.get("grounded")
        return None if raw is None else int(bool(raw))
    for key in ("citations", "sources", "evidence", "retrieved_node_ids", "grounding"):
        if key in ml_result:
            return 1 if ml_result.get(key) else 0
    return None


def _prediction_envelope(
    canonical_id: str,
    tenant_id: str,
    features: dict[str, Any],
    consent_purposes: list,
) -> dict[str, Any]:
    """Bind a prediction to the exact model + feature context that produced it.

    Additive metadata attached to /predict responses:

      * ``feature_schema_hash`` — the model's feature-contract schema hash (same
        source as GET /features); ``None`` if the contract registry is
        unavailable — never fabricated.
      * ``feature_digest`` — the tenant + feature-values + consent digest that
        also keys the prediction cache (see ``_prediction_cache_hash``), so a
        response can be traced back to its exact feature payload.
      * ``calibration_segment`` / ``drift_status`` — honest ``None`` placeholders
        for calibration-segment binding and drift evaluation (not yet computed);
        present so downstream consumers can rely on the fields existing.
    """
    feature_schema_hash: Optional[str] = None
    try:
        from common.feature_contracts import compute_schema_hash
        feature_schema_hash = compute_schema_hash(canonical_id)
    except (ImportError, KeyError):
        feature_schema_hash = None

    return {
        "feature_schema_hash": feature_schema_hash,
        "feature_digest": _prediction_cache_hash(tenant_id, features, consent_purposes),
        "calibration_segment": None,
        "drift_status": None,
    }


# ---------------------------------------------------------------------------
# Route: GET /v1/ml/models
# ---------------------------------------------------------------------------


@router.get("/models")
async def list_models(request: Request):
    """List all available ML models and their serving status.

    Returns the canonical registry-backed model list. Includes live serving
    status when the ML API is reachable and explicit unavailable state otherwise.
    Canonical model IDs are always used; deprecated aliases are listed separately.
    """
    try:
        from common.model_registry import list_models as _list_models
    except ImportError as exc:
        raise ServiceUnavailableError("Canonical model registry is unavailable") from exc
    registry_models = _list_models()
    registry_data = [
        {
            "model_id": m.model_id,
            "display_name": m.display_name,
            "category": m.category,
            "implementation_type": m.implementation_type,
            "tier": m.tier,
            "training_supported": m.training_supported,
            "serving_supported": m.serving_supported,
            "deprecated_aliases": m.deprecated_aliases,
            "current_status": m.current_status,
        }
        for m in registry_models
    ]
    deprecated_aliases = {
        alias: model.model_id
        for model in registry_models
        for alias in model.deprecated_aliases
    }

    # Attempt live status from ML serving
    client = _get_client()
    try:
        api_key = request.headers.get("X-API-Key", "")
        headers = {"X-API-Key": api_key} if api_key else {}
        resp = await client.get("/models", headers=headers)
        if resp.status_code == 200:
            live_data = resp.json()
            # Merge live status into registry data
            live_by_name = {}
            for item in (live_data.get("models") or []):
                live_by_name[item.get("name", "")] = item
            for reg in registry_data:
                live = live_by_name.get(reg["model_id"], {})
                reg["serving_status"] = live.get("status", "unknown")
                reg["artifact_version"] = live.get("version")
        else:
            for reg in registry_data:
                reg["serving_status"] = "unavailable"
                reg["artifact_version"] = None
    except httpx.RequestError:
        logger.debug("ML serving API unreachable for /models — returning registry-only list")
        for reg in registry_data:
            reg["serving_status"] = "unreachable"
            reg["artifact_version"] = None

    return APIResponse(data={
        "models": registry_data,
        "deprecated_aliases": deprecated_aliases,
        "note": (
            "Use canonical model_id values. "
            "Deprecated aliases (identity_gnn, journey_tft) resolve to canonical IDs "
            "but will be removed in a future release."
        ),
    }).to_dict()


# ---------------------------------------------------------------------------
# Route: POST /v1/ml/predict
# ---------------------------------------------------------------------------


@router.post("/predict")
async def predict(
    body: PredictionRequest,
    request: Request,
    cache: CacheClient = Depends(get_cache),
    producer: EventProducer = Depends(get_producer),
):
    """Run inference on a single entity against a model.

    Resolves canonical model ID from name or deprecated alias.
    Applies extraction defense pre-request before forwarding.
    Returns canonical_model_id in all responses.
    """
    tenant = request.state.tenant
    tenant.require_permission("ml:inference")

    # Resolve canonical model ID (handles deprecated aliases)
    canonical_id, was_deprecated_alias = _resolve_canonical(body.model_name)

    # 0. Model-governance inference policy gate (§3.9).
    #    Always records a serve_inference consent evidence decision; blocks only
    #    under enforcement (ML_INFERENCE_POLICY_ENFORCE or a fail-closed model).
    inference_actor_id = getattr(tenant, "user_id", None) or tenant.tenant_id
    try:
        from intelligence.model_governance import inference_policy_gate
        gate = await inference_policy_gate.evaluate(
            tenant_id=tenant.tenant_id,
            actor_id=inference_actor_id,
            model_id=canonical_id,
            granted_purposes=body.consent_purposes,
            subject_ref=body.entity_id,
            ip_address=getattr(request.client, "host", None) if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
        if gate.blocked and gate.fence_denials:
            # The tenant fenced a data category this model reads.
            metrics.increment(
                "ml_inference_fence_denied", labels={"model": canonical_id}
            )
            logger.warning(
                "ML inference blocked by tenant data-boundary fence: model=%s categories=%s",
                canonical_id, sorted(gate.fence_denials),
            )
            raise ForbiddenError(gate.reason or "inference denied: data-boundary fence")
        if gate.blocked:
            metrics.increment(
                "ml_inference_consent_denied", labels={"model": canonical_id}
            )
            logger.warning(
                "ML inference blocked by consent policy: model=%s missing=%s",
                canonical_id, gate.missing_purposes,
            )
            raise ForbiddenError(gate.reason or "inference denied: missing consent")
        request.state.inference_policy_decision_id = gate.policy_decision_id
        request.state.inference_policy_allowed = bool(gate.allowed)
        request.state.inference_policy_version = getattr(
            gate.decision, "consent_policy_version", None
        )
    except ForbiddenError:
        raise
    except Exception as exc:  # governance is additive — never break inference on a gate error
        logger.debug("Inference policy gate unavailable: %s", exc)

    # 1. Pre-request extraction defense
    defense = _get_defense_layer()
    if defense is not None:
        api_key = request.headers.get("X-API-Key", "anon")
        ip_address = getattr(request.client, "host", "0.0.0.0") if request.client else "0.0.0.0"
        pre_result = defense.pre_request(
            api_key=api_key,
            ip_address=ip_address,
            features=body.features,
            model_name=canonical_id,
            batch_size=1,
        )
        if pre_result.blocked:
            status_code = 429 if "rate limit" in pre_result.block_reason.lower() else 403
            metrics.increment(
                "ml_extraction_blocked",
                labels={"model": canonical_id, "reason": "pre_request"},
            )
            logger.warning(
                "ML prediction blocked by extraction defense: model=%s reason=%s",
                canonical_id, pre_result.block_reason,
            )
            raise ForbiddenError(pre_result.block_reason)
        # Store risk info for post-response step
        if pre_result.risk_assessment:
            request.state.extraction_risk = pre_result.risk_assessment.risk_score
        else:
            request.state.extraction_risk = 0.0

    # 2. Cache lookup (versioned by artifact so promotions eventually invalidate via new key)
    if body.use_cache:
        _ver = _model_version_cache.get(canonical_id, "")
        _fhash = _prediction_cache_hash(tenant.tenant_id, body.features, body.consent_purposes)
        cache_key = CacheKey.prediction(canonical_id, body.entity_id, artifact_version=_ver, contract_hash=_fhash)
        cached = await cache.get_json(cache_key)
        if cached:
            metrics.increment("ml_cache_hit", labels={"model": canonical_id})
            response_data = {
                **cached,
                "cached": True,
                "canonical_model_id": canonical_id,
            }
            if was_deprecated_alias:
                response_data["deprecated_alias_used"] = body.model_name
                response_data["alias_warning"] = (
                    f"'{body.model_name}' is a deprecated alias for '{canonical_id}'. "
                    "Update your client to use the canonical model_id."
                )
            return APIResponse(data=response_data).to_dict()

    # 3. Forward to ML serving API
    t0 = time.perf_counter()
    endpoint = _get_serving_endpoint(canonical_id)
    client = _get_client()
    payload = _build_payload(canonical_id, body.entity_id, body.features)

    try:
        api_key = request.headers.get("X-API-Key", "")
        headers = {"X-API-Key": api_key} if api_key else {}
        resp = await client.post(endpoint, json=payload, headers=headers)

        if resp.status_code == 200:
            try:
                ml_result = resp.json()
            except Exception:
                logger.error("ML serving returned invalid JSON for model %s", canonical_id)
                raise ServiceUnavailableError("ML inference returned malformed response")

            latency_ms = (time.perf_counter() - t0) * 1000

            # 4. Post-response extraction defense
            if defense is not None:
                api_key_val = request.headers.get("X-API-Key", "anon")
                risk_score = getattr(request.state, "extraction_risk", 0.0)
                post_result = defense.post_response(
                    api_key=api_key_val,
                    raw_output=ml_result,
                    features=body.features,
                    risk_score=risk_score,
                )
                ml_result = post_result.output  # Correct field: .output

            prediction = {
                "model": canonical_id,
                "canonical_model_id": canonical_id,
                "entity_id": body.entity_id,
                "result": ml_result,
                "latency_ms": round(latency_ms, 2),
                "policy_decision_id": getattr(
                    request.state, "inference_policy_decision_id", None
                ),
            }

            # Prediction envelope — binds this response to its exact model +
            # feature context (feature_schema_hash + feature digest). Additive:
            # existing consumers ignore the extra key. Stored in cache too so a
            # later cache hit carries the same binding.
            prediction["envelope"] = _prediction_envelope(
                canonical_id, tenant.tenant_id, body.features, body.consent_purposes
            )

            # Persist only explicit, fully governed future-state output. Normal
            # inference responses today do not include the required state list,
            # future validity interval, and exact source-event refs, so they
            # remain ordinary model responses and never become Profile360 facts.
            try:
                from identity.profile.prediction_authority import (
                    record_eligible_profile_prediction,
                )

                envelope = prediction["envelope"]
                persisted = await record_eligible_profile_prediction(
                    tenant_id=tenant.tenant_id,
                    requested_subject_id=body.entity_id,
                    actor_id=inference_actor_id,
                    model_id=canonical_id,
                    feature_digest=envelope.get("feature_digest"),
                    feature_schema_hash=envelope.get("feature_schema_hash"),
                    policy_decision_id=getattr(
                        request.state, "inference_policy_decision_id", None
                    ),
                    policy_version=getattr(
                        request.state, "inference_policy_version", None
                    ),
                    policy_allowed=bool(
                        getattr(request.state, "inference_policy_allowed", False)
                    ),
                    model_result=ml_result,
                    cache=cache,
                )
                metrics.increment(
                    "ml_profile_prediction_output",
                    labels={"status": "stored" if persisted.stored else "skipped"},
                )
                if not persisted.stored:
                    logger.debug(
                        "Profile prediction output not admitted: model=%s reason=%s",
                        canonical_id,
                        persisted.reason,
                    )
            except Exception as exc:  # governed projection storage is additive
                logger.debug(
                    "Profile prediction output authority unavailable: %s",
                    type(exc).__name__,
                )

            if was_deprecated_alias:
                prediction["deprecated_alias_used"] = body.model_name
                prediction["alias_warning"] = (
                    f"'{body.model_name}' is a deprecated alias for '{canonical_id}'. "
                    "Update your client to use the canonical model_id."
                )

            # 5. Cache successful prediction (versioned key matches lookup key above)
            _ver = ml_result.get("artifact_version", _model_version_cache.get(canonical_id, "")) if isinstance(ml_result, dict) else _model_version_cache.get(canonical_id, "")
            if _ver:
                _model_version_cache[canonical_id] = _ver
            _fhash = _prediction_cache_hash(tenant.tenant_id, body.features, body.consent_purposes)
            cache_key = CacheKey.prediction(canonical_id, body.entity_id, artifact_version=_ver, contract_hash=_fhash)
            await cache.set_json(cache_key, prediction, TTL.PREDICTION)

            # 6. Publish event only after successful prediction
            await producer.publish(Event(
                topic=Topic.PREDICTION_GENERATED,
                tenant_id=tenant.tenant_id,
                source_service="ml_serving",
                payload=prediction,
            ))

            # 6b. CIS retrieval trace (additive, guarded by CIS_ENABLED)
            try:
                import hashlib as _hl
                import json as _json
                import os as _os
                if _os.getenv("CIS_ENABLED", "false").lower() in ("true", "1"):
                    await producer.publish(Event(
                        topic=Topic.CIS_RETRIEVAL_EXECUTED,
                        tenant_id=tenant.tenant_id,
                        source_service="ml_serving",
                        payload={
                            "query_hash": CacheKey.hash_query(str(body.features)),
                            "model_name": canonical_id,
                            "latency_ms": round(latency_ms, 2),
                            # Honest confidence: the model's value, or None when
                            # omitted — never a fabricated 0.0 (0 is a claim).
                            "confidence_score": _derive_confidence(ml_result),
                            "generation_hash": _hl.sha256(
                                _json.dumps(ml_result, sort_keys=True, default=str).encode()
                            ).hexdigest()[:16],
                            # Honest grounding: derived from what the model
                            # returned; None (unknown) when there is no evidence,
                            # never a hardcoded 1.
                            "grounded": _grounded_signal(ml_result),
                            "synthetic_ratio": float(
                                ml_result.get("synthetic_data", False)
                                if isinstance(ml_result, dict) else False
                            ),
                        },
                    ))
            except Exception:
                pass

            metrics.increment("ml_predictions", labels={"model": canonical_id})
            return APIResponse(data={**prediction, "cached": False}).to_dict()

        if resp.status_code == 404:
            raise ServiceUnavailableError(
                f"Model '{canonical_id}' is not yet available. "
                "Training pipelines must be run before inference is possible. "
                "See docs/operations/ML-TRAINING-GUIDE.md for instructions."
            )
        logger.warning(
            "ML serving API returned %d for model %s",
            resp.status_code, canonical_id,
        )
        raise ServiceUnavailableError(f"ML serving API returned {resp.status_code}")

    except httpx.RequestError as exc:
        logger.error("ML serving API unreachable: %s", exc)
        raise ServiceUnavailableError(
            "ML inference backend is not reachable. "
            "Ensure ML_SERVING_URL is set correctly and the ml-serving container is running."
        )


# ---------------------------------------------------------------------------
# Route: POST /v1/ml/predict/batch
# ---------------------------------------------------------------------------


@router.post("/predict/batch")
async def predict_batch(
    body: BatchPredictionRequest,
    request: Request,
    cache: CacheClient = Depends(get_cache),
    producer: EventProducer = Depends(get_producer),
):
    """Batch inference for multiple entities.

    INTERNAL / PRIVILEGED ONLY. Requires ml:inference + ml:batch permissions.
    Non-privileged callers receive 403.
    Deprecated aliases resolve to canonical IDs.
    """
    tenant = request.state.tenant
    tenant.require_permission("ml:inference")

    # Privileged batch enforcement — derived from RBAC role only.
    # Caller-supplied headers (e.g. X-Batch-Privilege) are NOT trusted.
    is_privileged = (
        getattr(tenant, "role", None) is not None
        and getattr(tenant.role, "value", "") == "service"
    )

    try:
        tenant.require_permission("ml:batch")
    except Exception:
        if not is_privileged:
            metrics.increment("ml_batch_denied", labels={"model": body.model_name})
            raise ForbiddenError(
                "Batch prediction is restricted to privileged/internal callers. "
                "Contact your administrator to enable batch access."
            )

    canonical_id, was_deprecated_alias = _resolve_canonical(body.model_name)

    # Enforce per-model batch policy from registry
    if _batch_requires_privileged(canonical_id) and not is_privileged:
        metrics.increment("ml_batch_denied", labels={"model": canonical_id})
        raise ForbiddenError(
            f"Batch prediction for '{canonical_id}' requires privileged access."
        )

    # Tenant data-boundary fences: a batch serves predictions about many
    # subjects, so a category the tenant fenced against model_inference blocks
    # the whole batch. Fails closed when the fence store cannot be read.
    from intelligence.model_governance.inference_gate import (
        fence_denial_reason,
        inference_fence_denials,
    )
    _categories, batch_fence_denials = await inference_fence_denials(
        tenant.tenant_id, canonical_id
    )
    if batch_fence_denials:
        metrics.increment("ml_inference_fence_denied", labels={"model": canonical_id})
        raise ForbiddenError(fence_denial_reason(batch_fence_denials))

    # Pre-request extraction defense for batch
    defense = _get_defense_layer()
    if defense is not None:
        api_key = request.headers.get("X-API-Key", "anon")
        ip_address = getattr(request.client, "host", "0.0.0.0") if request.client else "0.0.0.0"
        pre_result = defense.pre_request(
            api_key=api_key,
            ip_address=ip_address,
            features=body.entities[0] if body.entities else {},
            model_name=canonical_id,
            batch_size=len(body.entities),
        )
        if pre_result.blocked:
            metrics.increment(
                "ml_extraction_blocked",
                labels={"model": canonical_id, "reason": "batch_pre_request"},
            )
            raise ForbiddenError(pre_result.block_reason)

    client = _get_client()
    payload = {
        "model": canonical_id,
        "instances": [entity.get("features", entity) for entity in body.entities],
    }

    try:
        api_key_hdr = request.headers.get("X-API-Key", "")
        headers = {}
        if api_key_hdr:
            headers["X-API-Key"] = api_key_hdr

        resp = await client.post("/v1/predict/batch", json=payload, headers=headers)

        if resp.status_code == 200:
            ml_result = resp.json()
            metrics.increment("ml_batch_predictions", labels={"model": canonical_id})
            return APIResponse(data={
                "model": canonical_id,
                "canonical_model_id": canonical_id,
                "predictions": ml_result.get("predictions", []),
                "count": ml_result.get("count", len(body.entities)),
                "deprecated_alias_used": body.model_name if was_deprecated_alias else None,
            }).to_dict()

        if resp.status_code == 404:
            raise ServiceUnavailableError(
                f"Model '{canonical_id}' is not yet available. "
                "Run training pipelines before serving batch inference. "
                "See docs/operations/ML-TRAINING-GUIDE.md."
            )
        raise ServiceUnavailableError(f"ML serving API returned {resp.status_code}")

    except httpx.RequestError as exc:
        logger.error("ML serving API unreachable for batch: %s", exc)
        raise ServiceUnavailableError(
            "ML inference backend is not reachable. "
            "Ensure ML_SERVING_URL is set correctly and the ml-serving container is running."
        )


# ---------------------------------------------------------------------------
# Route: GET /v1/ml/features/{entity_id}
# ---------------------------------------------------------------------------


@router.get("/features/{entity_id}")
async def get_features(
    entity_id: str,
    request: Request,
    cache: CacheClient = Depends(get_cache),
    model_id: Optional[str] = None,
):
    """Serve pre-computed features for an entity.

    Looks up cached features from the feature store. Returns empty if
    no features have been computed yet. Optionally filters by model_id
    to return only the features relevant to that model's contract.
    """
    tenant = request.state.tenant
    tenant_id = getattr(tenant, "tenant_id", "unknown")

    # Tenant data-boundary fences on feature generation: the categories of the
    # requested model's inputs, or of every model's when none is named (the
    # entity's cached feature set can hold features for any model). Fails
    # closed when the fence store cannot be read.
    from intelligence.model_governance.inference_gate import (
        fence_denial_reason,
        inference_fence_denials,
    )
    fence_model: Optional[str] = None
    if model_id:
        try:
            fence_model, _ = _resolve_canonical(model_id)
        except BadRequestError:
            fence_model = model_id  # unknown model: its categories are unknown
    _categories, feature_fence_denials = await inference_fence_denials(
        tenant_id, fence_model, use="feature_generation"
    )
    if feature_fence_denials:
        metrics.increment("ml_feature_fence_denied", labels={"model": fence_model or "*"})
        raise ForbiddenError(
            fence_denial_reason(feature_fence_denials).replace(
                "inference_denied:", "features_denied:", 1
            )
        )

    # Enforce tenant isolation — feature keys are tenant-scoped
    cache_key = CacheKey.custom(f"features:{tenant_id}:{entity_id}")
    cached = await cache.get_json(cache_key)

    feature_schema_hash = None
    freshness_sla = None

    if model_id:
        try:
            canonical_id, _ = _resolve_canonical(model_id)
            try:
                from common.feature_contracts import compute_schema_hash
                feature_schema_hash = compute_schema_hash(canonical_id)
            except (ImportError, KeyError):
                pass
            try:
                from common.feature_contracts import get_feature_contract
                contract = get_feature_contract(canonical_id)
                freshness_sla = contract.freshness_sla_seconds
            except (ImportError, KeyError):
                pass
        except BadRequestError:
            pass

    if cached:
        metrics.increment("feature_store_hit")
        return APIResponse(data={
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "features": cached.get("features", {}),
            "computed_at": cached.get("computed_at"),
            "feature_schema_hash": feature_schema_hash,
            "freshness_sla_seconds": freshness_sla,
        }).to_dict()

    metrics.increment("feature_store_miss")
    return APIResponse(data={
        "entity_id": entity_id,
        "tenant_id": tenant_id,
        "features": {},
        "computed_at": None,
        "feature_schema_hash": feature_schema_hash,
        "freshness_sla_seconds": freshness_sla,
        "message": (
            "No pre-computed features available. "
            "Features are populated after the first prediction or via batch pipeline."
        ),
    }).to_dict()
