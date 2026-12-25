"""The Profile360 envelopes the web app is tested against are the aggregator's own.

The web profile page reads ``apps/aether-web/src/test/fixtures/
profile360-envelopes.json`` through its adapters (``profile-contract.ts``).
This test rebuilds those envelopes from the aggregator and fails when the
committed file no longer matches, so a backend shape change cannot silently
blank a field in the UI. Regenerate after a reviewed shape change with:

    UPDATE_PROFILE_FIXTURES=1 python -m pytest tests/profile360/test_profile_contract_fixtures.py
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from tests.profile360.test_aggregator import _make_aggregator

FIXTURE = (Path(__file__).resolve().parents[4]
           / "apps" / "aether-web" / "src" / "test" / "fixtures" / "profile360-envelopes.json")
_VOLATILE = {"computed_at", "generated_at", "served_at", "as_of", "priced_at"}


def _stable(value):
    if isinstance(value, dict):
        return {k: ("<instant>" if k in _VOLATILE and v else _stable(v)) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return value


def _envelopes() -> dict:
    agg = _make_aggregator()

    async def run():
        return {
            "summary": await agg.summary(entity_id="user-1", tenant_id="t-a"),
            "rewards": await agg.rewards("user-1", "t-a"),
            "platforms": await agg.platforms("user-1", "t-a"),
            "journeys": await agg.journeys("user-1", "t-a"),
            "financials": await agg.financials("user-1", "t-a"),
            "wallets": await agg.wallets("user-1", "t-a"),
        }

    return _stable(json.loads(json.dumps(asyncio.run(run()), default=str)))


def test_web_fixtures_match_the_aggregator():
    current = _envelopes()
    if os.environ.get("UPDATE_PROFILE_FIXTURES") == "1":
        FIXTURE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    committed = json.loads(FIXTURE.read_text())
    assert committed == current, (
        "Profile360 envelopes changed; review the web adapters in "
        "apps/aether-web/src/pages/user-profile/profile-contract.ts, then regenerate "
        "with UPDATE_PROFILE_FIXTURES=1"
    )
