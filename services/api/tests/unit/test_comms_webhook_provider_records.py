"""WO-08: the generic comms webhook accepts provider profile and catalog records.

``<provider>.profile`` records are identity evidence only (ingest records them in
the provider identity bridge, never as communications); ``.campaign`` /
``.flow`` are catalog records. They are accepted only in the webhook's own
provider namespace; any other non-communication type is still rejected.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from journeys.comms.routes import CommsWebhookBody, generic_comms_webhook  # noqa: E402
from shared.common.common import BadRequestError  # noqa: E402


class _Tenant:
    tenant_id = "tenant-a"
    webhook_secret = None

    @staticmethod
    def require_permission(_permission):
        return None


class _Request:
    def __init__(self):
        self.state = SimpleNamespace(tenant=_Tenant())
        self.headers: dict[str, str] = {}

    async def body(self):
        return b"{}"


def _body(provider: str, event_type: str) -> CommsWebhookBody:
    return CommsWebhookBody(provider=provider, events=[{
        "event_type": event_type, "external_id": "rec-1",
        "occurred_at": "2026-11-25T08:00:00+00:00",
        "properties": {"provider_account_id": "acct-1", "provider_profile_id": "p-1"},
    }])


@pytest.mark.asyncio
@pytest.mark.parametrize("suffix", [".profile", ".campaign", ".flow"])
async def test_provider_records_in_the_webhook_namespace_reach_ingest(suffix):
    ingest = AsyncMock(return_value={"communications": 0, "catalog": 0, "identities": 1, "skipped": 0})
    with patch("journeys.comms.ingest.ingest_normalized_events", new=ingest):
        await generic_comms_webhook(_Request(), _body("klaviyo", f"klaviyo{suffix}"))
    normalized = ingest.await_args.args[1][0]
    assert normalized["event_type"] == f"klaviyo{suffix}"
    assert normalized["properties"]["provider"] == "klaviyo"


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type", ["sendgrid.profile", "klaviyo.order", "page_viewed"])
async def test_other_namespaces_and_types_are_rejected(event_type):
    ingest = AsyncMock()
    with patch("journeys.comms.ingest.ingest_normalized_events", new=ingest):
        with pytest.raises(BadRequestError):
            await generic_comms_webhook(_Request(), _body("klaviyo", event_type))
    ingest.assert_not_awaited()
