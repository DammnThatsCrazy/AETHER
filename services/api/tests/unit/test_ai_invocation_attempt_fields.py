"""Workstream E, T14/T16: each model call records where it ran and what answered.

The requested alias stays separate from the served model and version; the
compute site, the executing and requesting installations, the retry parent
and the routing reason round-trip into the fact. Anything not reported stays
unknown: nothing defaults to ``cloud`` or to the alias.
"""

from __future__ import annotations

import dataclasses
import os
import uuid

import pytest
from pydantic import ValidationError

os.environ.setdefault("AETHER_ENV", "local")

from config.settings import settings  # noqa: E402
from ingestion.silver.projectors.ai_invocation_projector import write_execution_fact  # noqa: E402
from value.economic.ai_models import AIInvocationClientObserved, AIInvocationObserved  # noqa: E402

pytestmark = pytest.mark.asyncio(loop_scope="function")

ATTEMPT = {
    "requested_model": "guide-default", "compute_site": "cloud",
    "executing_installation_id": None, "request_installation_id": "inst-phone",
    "retry_of_invocation_id": "inv-local-1", "routing_reason": "local_timeout",
}


@pytest.fixture(autouse=True)
def _facts_on(monkeypatch):
    monkeypatch.setattr(settings, "ai_economics",
                        dataclasses.replace(settings.ai_economics, execution_facts_enabled=True))


def _payload(**extra) -> dict:
    return {
        "invocation_id": f"inv-{uuid.uuid4().hex[:10]}", "tenant_id": f"t-{uuid.uuid4().hex[:6]}",
        "observed_at": "2026-10-01T10:00:05Z", "task_type": "checkout_guide", "provider": "cloud-ai",
        "model": "guide-large", "model_version": "2026-09-30", "status": "succeeded", "currency": "USD",
        "billed_cost": "0.012",
        "provenance": {"source": "gateway", "raw_event_hash": uuid.uuid4().hex, "schema_version": "ai.execution.v1"},
        **extra,
    }


async def test_attempt_fields_round_trip_into_the_fact():
    disposition, fact = await write_execution_fact(AIInvocationObserved.model_validate(_payload(**ATTEMPT)))
    assert disposition == "written"
    stored = fact.model_dump(mode="json")
    for key, value in ATTEMPT.items():
        assert stored[key] == value
    # The served model is the reported model and version, never the alias.
    assert (stored["model"], stored["model_version"]) == ("guide-large", "2026-09-30")


async def test_unreported_attempt_fields_stay_unknown():
    _, fact = await write_execution_fact(AIInvocationObserved.model_validate(_payload()))
    stored = fact.model_dump(mode="json")
    assert all(stored[key] is None for key in ATTEMPT)


@pytest.mark.parametrize("site", ["phone", "local", "", "CLOUD"])
async def test_compute_site_is_one_of_four_values(site):
    with pytest.raises(ValidationError):
        AIInvocationObserved.model_validate(_payload(compute_site=site))
    with pytest.raises(ValidationError):
        AIInvocationClientObserved.model_validate({
            "schema_version": "ai.client.v1", "invocation_id": "i", "tenant_id": "t", "installation_id": "x",
            "observed_at": "2026-10-01T10:00:00Z", "status": "timeout", "compute_site": site})


async def test_client_reports_name_the_served_version_like_server_facts():
    client = AIInvocationClientObserved.model_validate({
        "schema_version": "ai.client.v1", "invocation_id": "i", "tenant_id": "t", "installation_id": "x",
        "observed_at": "2026-10-01T10:00:00Z", "status": "succeeded", "model": "small-local",
        "model_version": "q4-2026-08"})
    assert client.model_version == "q4-2026-08"
