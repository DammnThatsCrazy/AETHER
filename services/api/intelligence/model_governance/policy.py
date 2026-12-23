"""Model-governance policy resolution.

Resolves, for a canonical model id, the consent purposes that gate its serving
(``ModelEntry.required_inference_purposes``) and the purposes its training data
is allowed to be drawn from (``ModelEntry.allowed_training_purposes``). The
canonical source is the ML registry's governance metadata
(``services/ml/common/model_registry.ModelEntry``); this module reads it
through a lazy import.

Fail-closed: a model that cannot be resolved, or that declares no inference
purposes, resolves to an empty purpose tuple — the inference gate treats that
as "undeclared" and denies serving.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

_CONSENT_REGISTRY = (
    Path(__file__).resolve().parents[4]
    / "packages" / "shared" / "contracts" / "consent-registry.json"
)

# Models that always fail closed if the registry is unavailable (sensitive).
_FALLBACK_FAIL_CLOSED = frozenset({"bytecode_risk", "trust_score", "identity_resolution"})


def _entry(model_id: str):
    try:
        from common.model_registry import get_model
        return get_model(model_id)
    except Exception:  # pragma: no cover - registry ships with the repo in prod
        return None


def inference_data_categories(model_id: str) -> Optional[tuple[str, ...]]:
    """Signal-use matrix categories this model's serving inputs come from.

    ``()`` when the model declares that it reads no person-level category;
    ``None`` when the model is unknown or undeclared (the inference gate then
    denies serving, fail closed).
    """
    entry = _entry(model_id)
    declared = getattr(entry, "inference_data_categories", None) if entry is not None else None
    if declared is None:
        return None
    return tuple(dict.fromkeys(declared))


def all_inference_data_categories() -> Optional[tuple[str, ...]]:
    """Union of every model's declared categories; ``None`` if any is unknown."""
    try:
        from common.model_registry import list_models
        models = list(list_models())
    except Exception:  # pragma: no cover - registry ships with the repo in prod
        return None
    union: dict[str, None] = {}
    for entry in models:
        declared = getattr(entry, "inference_data_categories", None)
        if declared is None:
            return None
        union.update(dict.fromkeys(declared))
    return tuple(union)


def consent_policy_version() -> Optional[str]:
    """Return the version of the consent contract used by policy decisions.

    A decision without a policy version cannot prove which consent contract
    evaluated an inference, so callers that persist derived outputs fail
    closed when this value is unavailable.
    """
    try:
        import json

        payload = json.loads(_CONSENT_REGISTRY.read_text(encoding="utf-8"))
        version = payload.get("schemaVersion")
        return version.strip() if isinstance(version, str) and version.strip() else None
    except Exception:  # noqa: BLE001 - missing contract version stays unknown
        return None


@lru_cache(maxsize=256)
def serving_required_purposes(model_id: str) -> tuple[str, ...]:
    """Consent purpose(s) a subject must have granted for this model's inference.

    Reads the model's declared ``required_inference_purposes`` (serving scope —
    distinct from ``allowed_training_purposes``, the training-data scope). An
    empty tuple means the model is unknown or declares no inference purposes;
    the inference gate denies serving in that case (fail closed).
    """
    entry = _entry(model_id)
    if entry is None:
        return ()
    required = getattr(entry, "required_inference_purposes", None) or []
    return tuple(dict.fromkeys(required))


@lru_cache(maxsize=256)
def allowed_training_purposes(model_id: str) -> tuple[str, ...]:
    """Purposes this model's training data may legitimately be drawn from.

    Empty tuple means "unspecified" — the training gate then falls back to the
    consent-registry-wide ``allowModelTraining`` rule per record.
    """
    entry = _entry(model_id)
    if entry is not None:
        return tuple(getattr(entry, "allowed_training_purposes", None) or [])
    return ()


@lru_cache(maxsize=256)
def is_fail_closed(model_id: str) -> bool:
    """Whether inference for this model must be enforced (deny on missing consent)."""
    entry = _entry(model_id)
    if entry is not None:
        return bool(getattr(entry, "fail_closed_required", False))
    return model_id in _FALLBACK_FAIL_CLOSED


def inference_enforcement(model_id: str, *, override: Optional[bool] = None) -> bool:
    """Resolve whether the inference gate blocks (vs. records evidence only).

    Precedence (config/governance_domains.yaml ``policy_precedence``):
      1. a fail-closed model (registry ``fail_closed_required``) always
         enforces: no argument, flag or entitlement lowers it,
      2. explicit ``override`` argument (tests / callers),
      3. ``ML_INFERENCE_POLICY_ENFORCE=true`` process env (operator switch;
         it can only raise enforcement).

    Default is evidence-only for other models so enabling the gate never breaks
    live inference before consent plumbing is wired end-to-end. A missing
    consent is still recorded as a denied decision in that mode. Fences block
    in every mode (see the inference gate).
    """
    if is_fail_closed(model_id):
        return True
    if override is not None:
        return override
    return os.getenv("ML_INFERENCE_POLICY_ENFORCE", "false").lower() in ("true", "1")
