"""Retention presets for captured agent communication bodies (WO-15 3.7b).

Metadata (the observation, fingerprint, resolution and surface) follows the
platform retention class for ``agent_communication_observations``. Bodies are
the sensitive part, so a tenant deployment chooses how long they are kept:

* ``metadata_only`` — bodies are never stored; language and covert-text signals
  are still computed at ingest while the body is in hand, then it is dropped.
* ``bodies_7d`` / ``bodies_30d`` / ``bodies_90d`` — bodies are kept that many
  days after the message, then deleted with their cached translations.

The sweep deletes expired bodies and translations, and marks each observation
``payload_stored: false`` with ``payload_retention: "expired_by_preset"`` so a
later open answers "not available" rather than "never captured".
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

RETENTION_PRESETS: dict[str, Optional[int]] = {
    "metadata_only": 0,
    "bodies_7d": 7,
    "bodies_30d": 30,
    "bodies_90d": 90,
}
DEFAULT_PRESET = "bodies_30d"


def body_days(preset: str) -> int:
    if preset not in RETENTION_PRESETS:
        raise ValueError(f"retention preset must be one of {sorted(RETENTION_PRESETS)}")
    return int(RETENTION_PRESETS[preset] or 0)


def stores_bodies(preset: str) -> bool:
    return body_days(preset) > 0


def body_cutoff(preset: str, now: Optional[datetime] = None) -> datetime:
    return (now or datetime.now(timezone.utc)) - timedelta(days=body_days(preset))


def expired(row: dict[str, Any], cutoff: datetime) -> bool:
    try:
        at = datetime.fromisoformat(str(row.get("occurred_at")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return bool(row.get("payload_stored")) and at < cutoff


__all__ = ["DEFAULT_PRESET", "RETENTION_PRESETS", "body_cutoff", "body_days", "expired", "stores_bodies"]
