"""Workstream E parity: the T14 explain fixture is the API's real output.

``tests/fixtures/runtime/explain-v1.json`` is read by the API (here), the
Access Kit (``packages/access-kit/test/runtime-reads.test.mjs``) and the web
app (``apps/aether-web/src/features/executions/explain-parity.test.ts``). If
the reader's shape changes, this test fails until the fixture is regenerated,
and the other two then check their side against the new shape.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.test_execution_explain import _t14

FIXTURE = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "runtime" / "explain-v1.json"


@pytest.mark.asyncio
async def test_t14_fixture_matches_the_reader():
    assert json.loads(json.dumps(await _t14())) == json.loads(FIXTURE.read_text())


def test_fixture_carries_no_tenant_or_device_name():
    text = FIXTURE.read_text()
    assert "tenant" not in text
    assert "Ana" not in text
