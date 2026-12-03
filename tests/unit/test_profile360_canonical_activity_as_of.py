"""Profile 360 canonical activity: how an as-of anchor bounds the fact read."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest

pytest.importorskip("fastapi", reason="Backend deps not installed")

from identity.profile.profile360_provider import canonical_activity_dimension  # noqa: E402


class _Store:
    def __init__(self) -> None:
        self.until: object = "unset"

    async def activity_summary(self, tenant_id, actor_ids, *, until=None):  # noqa: ANN001
        self.until = until
        return {"total": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "as_of",
    ["2026-11-01T12:00:00", "2026-11-01T12:00:00Z", "2026-11-01T14:00:00+02:00"],
)
async def test_as_of_bounds_the_read_at_the_same_utc_instant(as_of):
    store = _Store()
    result = await canonical_activity_dimension("t1", ["u1"], as_of, store=store)

    assert result["state"] == "observed"
    # An anchor with no offset is read as UTC; every form names the same instant.
    assert store.until == datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
    assert store.until.tzinfo is not None


@pytest.mark.asyncio
async def test_unparseable_as_of_is_unknown_and_reads_nothing():
    store = _Store()
    result = await canonical_activity_dimension("t1", ["u1"], "not-a-time", store=store)

    assert result == {
        "id": "canonical_activity", "authority": "semantic_facts",
        "state": "unknown", "reason": "invalid_as_of",
    }
    assert store.until == "unset"
