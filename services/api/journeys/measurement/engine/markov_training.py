"""Tenant Markov attribution training and its persisted model.

The Markov removal-effect model (``algorithmic_attribution``) trains on the
tenant's own current journey versions, each one path of ``channel:source``
labels reduced to channels (the vocabulary attributed touchpoints carry). A
version that records a canonical conversion (``conversion_ids``) is a
converting path built from ``conversion_channel_sequence``, the sequence that
ends at the first conversion, so activity after a purchase never reads as part
of the path to it; a converted version without that bounded sequence (compiled
before it existed, or with unorderable times) is left out and counted as
``unbounded_converting_journeys``. Other versions are non-converting paths
over their full ``channel_sequence``. A path longer than 64 channel states is
left out and counted as ``overlong_journeys`` rather than truncated, since a
prefix would carry the outcome without the channels closest to it. The
model trains only on at least 1,000 converting journeys and a complete read;
fewer journeys, or a read past the bound, persist an untrained state rather
than a model.

The persisted record names an exact ``model_version`` (a hash of the training
paths), the normalized removal effects, the journey counts and the channels it
covers. Attribution runs that request ``markov`` use this record, record its
version, and report the share of the conversion's attributed touchpoints whose
channel the trained chain covers as ``model_confidence`` (training coverage,
not calibrated accuracy).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository

from journeys.measurement.engine.algorithmic_attribution import (
    _MIN_CONVERTING_JOURNEYS,
    MarkovAttributionModel,
)

TABLE = "attribution_markov_models"
MAX_TRAINING_JOURNEYS = 50_000
_MAX_PATH_LENGTH = 64


class MarkovModelRepository(BaseRepository):
    """One current trained Markov model per tenant."""

    def __init__(self) -> None:
        super().__init__(TABLE)

    async def current(self, tenant_id: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(record_id(tenant_id))
        return row if isinstance(row, dict) and row.get("tenant_id") == tenant_id else None


def record_id(tenant_id: str) -> str:
    return f"markov:{tenant_id}"


def _path(journey: dict[str, Any], field: str = "channel_sequence") -> Optional[list[str]]:
    raw = journey.get(field)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(raw, list):
        return []
    # The compiler labels transitions ``channel:source``; attributed
    # touchpoints carry the channel alone, so the chain's states are channels
    # (consecutive repeats collapse into one state).
    path: list[str] = []
    for label in raw:
        if not isinstance(label, str):
            continue
        channel = label.split(":", 1)[0].strip()
        if channel and (not path or path[-1] != channel):
            path.append(channel)
    # A truncated prefix would carry the journey's outcome without the
    # channels closest to it, so an overlong path is not a training path.
    return path if len(path) <= _MAX_PATH_LENGTH else None


def _converted(journey: dict[str, Any]) -> bool:
    raw = journey.get("conversion_ids")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return False
    return isinstance(raw, list) and any(str(c).strip() for c in raw)


async def train_tenant_markov(
    tenant_id: str, *, journeys: Any = None, repository: Optional[MarkovModelRepository] = None,
) -> dict[str, Any]:
    """Train and persist the tenant's Markov model from its current journeys."""
    if journeys is None:
        from journeys.measurement.repositories.journey_repo import JourneyRepository

        journeys = JourneyRepository()
    repo = repository or MarkovModelRepository()
    rows = await journeys.list_current(tenant_id, limit=MAX_TRAINING_JOURNEYS + 1)
    if not isinstance(rows, list):
        raise ValueError("journey read returned no rows")
    truncated = len(rows) > MAX_TRAINING_JOURNEYS
    converting: list[list[str]] = []
    null: list[list[str]] = []
    unbounded = 0
    overlong = 0
    for row in rows[:MAX_TRAINING_JOURNEYS]:
        if not isinstance(row, dict) or row.get("tenant_id") != tenant_id:
            raise ValueError("journey read crossed the tenant scope")
        if _converted(row):
            path = _path(row, "conversion_channel_sequence")
            if path is None and row.get("conversion_channel_sequence"):
                overlong += 1
            elif not path:
                unbounded += 1
            else:
                converting.append(path)
            continue
        path = _path(row)
        if path is None and row.get("channel_sequence"):
            overlong += 1
        elif path:
            null.append(path)
    counts = Counter(
        ("c" if i < len(converting) else "n", tuple(path))
        for i, path in enumerate(converting + null)
    )
    version = "markov-" + hashlib.sha256(
        json.dumps(sorted([[k[0], list(k[1]), v] for k, v in counts.items()]),
                   separators=(",", ":")).encode()
    ).hexdigest()[:16]
    now = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "tenant_id": tenant_id,
        "model_type": "markov",
        "model_version": version,
        "converting_journeys": len(converting),
        "null_journeys": len(null),
        "unbounded_converting_journeys": unbounded,
        "overlong_journeys": overlong,
        "minimum_converting_journeys": _MIN_CONVERTING_JOURNEYS,
        "trained_at": now,
        "removal_effects": {},
        "channels": [],
    }
    if truncated:
        record["state"] = "source_truncated"
    elif len(converting) < _MIN_CONVERTING_JOURNEYS:
        record["state"] = "insufficient_data"
    else:
        model = MarkovAttributionModel()
        model.train(converting, null)
        effects = model.removal_effects if model.trained else {}
        record["state"] = "trained" if effects else "insufficient_data"
        record["removal_effects"] = effects
        record["channels"] = sorted(effects)
    return await repo.insert(record_id(tenant_id), record)


async def load_trained_model(
    tenant_id: str, *, repository: Optional[MarkovModelRepository] = None,
) -> tuple[MarkovAttributionModel, dict[str, Any]]:
    """The tenant's trained model and its record; ``ValueError`` when untrained."""
    record = await (repository or MarkovModelRepository()).current(tenant_id)
    if not record or record.get("state") != "trained":
        raise ValueError("markov_model_not_trained")
    model = MarkovAttributionModel.from_removal_effects(
        record.get("removal_effects") or {},
        training_journey_count=int(record.get("converting_journeys") or 0),
    )
    if not model.trained:
        raise ValueError("markov_model_not_trained")
    return model, record


def training_coverage(credited_channels: list[str], model: MarkovAttributionModel) -> Optional[float]:
    """Share of attributed touchpoints whose channel the trained chain covers."""
    if not credited_channels:
        return None
    effects = model.removal_effects
    covered = sum(1 for channel in credited_channels if channel in effects)
    return round(covered / len(credited_channels), 4)


__all__ = [
    "MAX_TRAINING_JOURNEYS",
    "MarkovModelRepository",
    "load_trained_model",
    "train_tenant_markov",
    "training_coverage",
]
