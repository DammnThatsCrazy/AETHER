"""CI check: a provider-connected commerce tenant's journey runs end to end.

``seeded_provider_journey.py`` connects Shopify through the public provider
routes with the staging flag set plus staging's credential-gated provider
flags, delivers a signed order webhook, then reads Account 360 and Commerce 360
over HTTP. It runs in a subprocess so flags apply before settings import.

What this pins:
- the credential-gated provider runtime boots under staging's route policy
  (every provider/connector route is classified);
- account selection provisions the shop's organization_system source grant;
- a signed webhook is verified, admitted by rights, written to raw Bronze,
  canonical Bronze and the outbox, published, and recorded in the order
  payment ledger under its cross-provider ``commerce_order_ref``;
- the slots below keep presenting. ``MUST_BE_AVAILABLE`` slots must stay
  ``available``; ``MUST_PRESENT_WITH_EVIDENCE`` must present with at least one
  evidence reference; ``MUST_PRESENT`` must be ``available`` or ``degraded``.
  Add a slot when a change makes it present data; never remove one to pass.

Commerce 360 is not ratcheted for presence yet: its purchase and value slots
join provider orders to profiles through ``canonical_activity.commerce_order_ref``,
which no SDK or Silver path currently populates (see the journey report).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PRESENTING = {"available", "degraded"}
CATALOG_DEFECTS = {
    "projection_section_authority_refs_invalid",
    "invalid_projection_section_binding",
    "section_binding_unresolved",
    "freshness_threshold_not_configured",
}
ORDER_REF = "shopify:shop:seed-shop.myshopify.com:9000100001"

MUST_BE_AVAILABLE = {"account360": {"evidence_trace", "evidence_and_limitations"}}
MUST_PRESENT_WITH_EVIDENCE = {"account360": {"account_summary"}}
MUST_PRESENT = {
    "account360": {
        "account_identity_and_state",
        "account_relationships",
        "account_summary",
        "economic_context",
        "evidence_and_limitations",
        "evidence_trace",
        "relationships",
        "value",
    },
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_provider_journey.py")],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "seeded provider journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def _slots(journey: dict, surface: str) -> dict[str, dict]:
    return {slot["id"]: slot for slot in journey["frames"][surface]}


def test_every_journey_step_succeeds(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]


def test_account_selection_uses_the_live_shop_identity_and_provisions_a_grant(journey):
    assert journey["accounts"][0]["external_id"] == "71000000001"
    assert journey["source_grant_id"]


def test_signed_order_webhook_reaches_bronze_outbox_and_the_payment_ledger(journey):
    webhook = journey["webhook"]
    assert webhook["accepted"] is True and webhook["verified"] is True
    assert webhook["record_count"] == 1 and webhook["event_count"] == 1
    assert journey["stores"]["bronze_provider_records"] == 1
    assert journey["stores"]["rights_decisions"] >= 1
    assert journey["stores"]["bronze_sdk_events"] == 1
    assert journey["outbox"] == [{"status": "published", "event_type": "commerce.order.created"}]
    assert ORDER_REF in journey["ledger_refs"]


@pytest.mark.parametrize("surface", sorted(MUST_PRESENT))
def test_seeded_slots_present_data(journey, surface):
    slots = _slots(journey, surface)
    not_presenting = {
        slot_id: (slots[slot_id]["state"], slots[slot_id]["reasonCodes"])
        for slot_id in MUST_PRESENT[surface]
        if slots[slot_id]["state"] not in PRESENTING
    }
    assert not not_presenting, f"{surface} slots stopped presenting: {not_presenting}"
    not_available = {
        slot_id: slots[slot_id]["state"]
        for slot_id in MUST_BE_AVAILABLE.get(surface, set())
        if slots[slot_id]["state"] != "available"
    }
    assert not not_available, f"{surface} slots no longer available: {not_available}"
    no_evidence = sorted(
        slot_id for slot_id in MUST_PRESENT_WITH_EVIDENCE.get(surface, set())
        if slots[slot_id]["evidenceRefs"] < 1
    )
    assert not no_evidence, f"{surface} slots lost their evidence: {no_evidence}"


@pytest.mark.parametrize("surface", ["account360", "commerce360"])
def test_seeded_frames_have_no_catalog_defects(journey, surface):
    defects = {
        slot["id"]: sorted(set(slot["reasonCodes"]) & CATALOG_DEFECTS)
        for slot in journey["frames"][surface]
        if set(slot["reasonCodes"]) & CATALOG_DEFECTS
    }
    assert not defects, f"{surface} catalog defects: {defects}"
