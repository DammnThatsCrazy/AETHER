"""Committed live-certification evidence for provider plugins.

A provider manifest may claim ``sandbox_validated`` (level 4) or
``partner_live`` (level 5) only when ``config/provider_live_certification.json``
holds a passing record for that capability: written by
``scripts/certify_provider_live.py record`` from a real run of the plugin's own
adapters with a supplied credential (connection test, account discovery, one
pull page, normalization), against the plugin version the manifest ships, and
recorded within :data:`MAX_EVIDENCE_AGE`. A sandbox claim needs a ``test``
realm record; a live claim needs a ``live`` one.

Records hold only safe facts: check names, pass/fail, safe error codes, counts,
event types and the API host. Never a credential, a payload or a customer field.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from shared.temporal.instant import assume_utc

EVIDENCE_PATH = Path(__file__).resolve().parents[4] / "config" / "provider_live_certification.json"
SCHEMA_VERSION = 1
MAX_EVIDENCE_AGE = timedelta(days=90)
REQUIRED_CHECKS = (
    "validate_credentials",
    "connection_test",
    "account_discovery",
    "pull_page",
    "normalize",
)
_STATES_NEEDING_EVIDENCE = {"sandbox_validated": "test", "partner_live": "live"}


def load_evidence(path: Optional[Path] = None) -> dict[str, Any]:
    target = path or EVIDENCE_PATH
    if not target.exists():
        return {"schema_version": SCHEMA_VERSION, "records": {}}
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("records"), dict):
        raise ValueError(f"{target} is not a provider live-certification document")
    return data


def required_realm(state: object) -> Optional[str]:
    """The realm a readiness state must be proven in; ``None`` when none is needed."""
    return _STATES_NEEDING_EVIDENCE.get(str(getattr(state, "value", state)))


def evidence_problem(
    identity: str,
    plugin_version: str,
    state: object,
    *,
    now: Optional[datetime] = None,
    document: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """Why the committed evidence does not support ``state``; ``None`` when it does."""
    realm = required_realm(state)
    if realm is None:
        return None
    try:
        records = (document if document is not None else load_evidence())["records"]
    except (OSError, ValueError) as exc:
        return f"live evidence unreadable: {type(exc).__name__}"
    record = records.get(identity)
    if not isinstance(record, dict):
        return f"no live-certification record for {identity}"
    if not record.get("passed"):
        return f"the live-certification record for {identity} did not pass"
    if record.get("plugin_version") != plugin_version:
        return (
            f"the live record covers plugin version {record.get('plugin_version')!r}, "
            f"not {plugin_version!r}; record it again"
        )
    if record.get("source_account_realm") != realm:
        return f"{state} needs a {realm} realm record; recorded {record.get('source_account_realm')!r}"
    checks = {c.get("name"): c.get("passed") for c in record.get("checks") or [] if isinstance(c, dict)}
    missing = [name for name in REQUIRED_CHECKS if checks.get(name) is not True]
    if missing:
        return f"the live record lacks passing checks: {', '.join(missing)}"
    try:
        recorded = datetime.fromisoformat(str(record.get("recorded_at")))
    except ValueError:
        return "the live record has no valid recorded_at"
    if recorded.tzinfo is None:
        recorded = assume_utc(recorded)
    age = (now or datetime.now(timezone.utc)) - recorded
    if age > MAX_EVIDENCE_AGE:
        return f"the live record is {age.days} days old (limit {MAX_EVIDENCE_AGE.days}); record it again"
    return None


__all__ = [
    "EVIDENCE_PATH",
    "MAX_EVIDENCE_AGE",
    "REQUIRED_CHECKS",
    "SCHEMA_VERSION",
    "evidence_problem",
    "load_evidence",
    "required_realm",
]
