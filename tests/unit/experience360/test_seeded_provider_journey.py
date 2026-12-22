"""CI check: a provider-connected commerce tenant's journey runs end to end.

``seeded_provider_journey.py`` connects TikTok Shop (a commerce provider marked
available in the local environment; connection creation enforces per-environment
availability) through the public provider routes with the staging flag set plus
staging's credential-gated provider flags, delivers a signed order webhook,
sends the storefront's SDK order and product view, then reads Account 360 and
Commerce 360 over HTTP. It runs in a subprocess so flags apply before settings
import.

What this pins:
- the credential-gated provider runtime boots under staging's route policy;
- discovery and selection resolve the shop from the stored credential and
  selection provisions the shop's organization_system source grant;
- a signed webhook is verified, admitted by rights, written to raw Bronze,
  canonical Bronze and the outbox, published, and projected into
  ``silver_revenue_facts`` with its cross-provider ``commerce_order_ref``; the
  SDK order carries the same ``commerceOrderRef`` (it owns the activity);
- an SDK product view fills the catalog gap for a product no provider owns
  (``source_provider=sdk``);
- the slots below keep presenting. ``MUST_BE_AVAILABLE`` slots must stay
  ``available``; ``MUST_PRESENT_WITH_EVIDENCE`` must present with at least one
  evidence reference; ``MUST_PRESENT`` must be ``available`` or ``degraded``.
  Add a slot when a change makes it present data; never remove one to pass.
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
ORDER_REF = "tiktok:shop:seed-shop-7710:5770001"

MUST_BE_AVAILABLE = {"account360": {"evidence_trace", "evidence_and_limitations"}}
MUST_PRESENT_WITH_EVIDENCE = {
    "account360": {"account_summary"},
    "commerce360:product": {"availability_price", "product_offer_summary"},
    "commerce360:providerproduct": {"availability_price", "catalog_links", "product_offer_summary"},
}
MUST_PRESENT = {
    "account360": {
        "account_identity_and_state",
        "account_summary",
        "economic_context",
        "evidence_and_limitations",
        "evidence_trace",
        "value",
    },
    "commerce360:product": {"availability_price", "product_offer_summary"},
    "commerce360:providerproduct": {"availability_price", "catalog_links", "product_offer_summary"},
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


def test_account_selection_resolves_the_shop_and_provisions_a_grant(journey):
    assert [account["account_id"] for account in journey["accounts"]] == ["shop:seed-shop-7710"]
    assert journey["source_grant_id"]


def test_signed_order_webhook_reaches_bronze_outbox_and_silver_revenue(journey):
    webhook = journey["webhook"]
    assert webhook["accepted"] is True and webhook["verified"] is True
    assert webhook["record_count"] == 1 and webhook["event_count"] == 1
    # Two signed order webhooks (the redelivery is a duplicate) plus the one
    # synced provider product.
    assert journey["stores"]["bronze_provider_records"] == 3
    assert journey["stores"]["rights_decisions"] >= 1
    assert {"status": "published", "event_type": "commerce.order.paid"} in journey["outbox"]
    refs_by_surface = {}
    for row in journey["revenue"]:
        refs_by_surface.setdefault(row["surface"], set()).add(row["commerce_order_ref"])
    # The provider order is the authoritative Silver order record; the SDK
    # order carries the same reference and owns the canonical activity. The
    # second provider order has no SDK twin.
    assert ORDER_REF in refs_by_surface["provider"]
    assert refs_by_surface["web"] == {ORDER_REF}


def test_sdk_product_view_fills_the_catalog_gap(journey):
    assert journey["sdk_accepted"] == 6, journey["sdk_rejected"]
    assert journey["catalog_product"] == {"source_provider": "sdk", "title": "Seed Mug"}


def test_provider_product_sync_reaches_the_catalog_and_outranks_the_sdk(journey):
    sync = journey["product_sync"]
    assert sync["status"] == "completed" and sync["provider"] == "tiktok.shop.products_read"
    assert sync["cursor_after"] == "update_time:1763805000"
    # The SDK later viewed the same product under another name; the provider
    # revision keeps the catalog entry.
    assert journey["provider_product"] == {"source_provider": "tiktok", "title": "Seed Kettle"}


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


@pytest.mark.parametrize(
    "surface", ["account360", "commerce360", "commerce360:product", "commerce360:providerproduct"]
)
def test_seeded_frames_have_no_catalog_defects(journey, surface):
    defects = {
        slot["id"]: sorted(set(slot["reasonCodes"]) & CATALOG_DEFECTS)
        for slot in journey["frames"][surface]
        if set(slot["reasonCodes"]) & CATALOG_DEFECTS
    }
    assert not defects, f"{surface} catalog defects: {defects}"


def test_slot_acceptance_proofs_hold(journey):
    """WO-08: the slots this journey proves stay available (slot_acceptance.PROOFS)."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from slot_acceptance import assert_proofs

    assert_proofs("provider", journey["frames"])


def test_an_account_with_no_recorded_relationships_reads_empty(journey):
    """The organisation has no recorded relationships. A complete ledger read
    proves that, so both relationship slots read empty instead of degraded."""
    slots = {slot["id"]: slot for slot in journey["frames"]["account360"]}
    assert slots["relationships"]["state"] == "empty"
    assert slots["account_relationships"]["state"] == "empty"


def test_a_disputed_order_is_payment_risk_on_its_catalog_product(journey):
    """The processor's chargeback on the order is observed risk on the catalog
    product the purchase named: Commerce360 risk reads the exact product's
    Risk360 records: an exact, complete read is available, with freshness,
    history and causality disclosed. The provider-only product had no dispute."""
    assert journey["chargeback_accepted"] == 1
    product = _slots(journey, "commerce360:product")["risk"]
    assert product["state"] == "available", product
    assert product["evidenceRefs"] >= 1
    # Freshness, history and causality limits stay disclosed on the slot.
    assert "slot_disclosed_limitations" in product["reasonCodes"]
    assert any("causality remain unknown" in code for code in product["reasonCodes"])
    assert _slots(journey, "commerce360:providerproduct")["risk"]["state"] == "unknown"


def test_the_ticket_carries_its_policy_bound_sla_and_journey_link(journey):
    """The tenant adopted the provider's first-response policy for the ticket and
    the provider reported that timer start, stop and be met; the provider also
    linked the ticket to the buyer's compiled journey. Both read evidence-backed
    from the exact case's append-only context events."""
    slots = _slots(journey, "support360")
    assert slots["sla"]["state"] == "available", slots["sla"]
    assert slots["sla"]["evidenceRefs"] >= 3
    assert slots["journey_links"]["state"] == "available", slots["journey_links"]
    assert slots["journey_links"]["evidenceRefs"] >= 1


def test_the_ticket_shows_the_buyers_support_message(journey):
    """The ticket's provider reported the buyer's message with the exact case
    connection and source case id, from a requester identity the tenant bound
    to the buyer under their analytics consent. The case conversation reads
    complete and evidence-backed; bodies stay suppressed and source-history
    completeness stays disclosed."""
    slot = _slots(journey, "support360")["conversation_history"]
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] >= 1
    assert "slot_disclosed_limitations" in slot["reasonCodes"]


def test_the_ticket_lists_its_signed_roster_participant(journey):
    """The ticket message carried the provider's signed, complete roster for the
    ticket thread on the connection's selected account; the requester bound to
    the buyer reads as the case participant."""
    slot = _slots(journey, "support360")["participants"]
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] >= 1


def test_the_buyers_chargeback_reads_as_correlated_social_contagion(journey):
    """The tenant asserted that the buyer's reported chargeback travelled an
    observed FOLLOWS path (friend-of-friend -> friend -> buyer), citing the
    provider source observation. Social360 and Risk360 both render it from the
    exact record, evidence-backed and disclosed as correlation, not causation."""
    for surface in ("social360", "risk360"):
        slot = _slots(journey, surface)["social_contagion"]
        assert slot["state"] == "available", (surface, slot)
        assert slot["evidenceRefs"] >= 3, (surface, slot)
        assert any("correlated" in reason for reason in slot["reasonCodes"]), (surface, slot)


def test_the_follow_path_reads_as_propagation_eligible_from_its_origin(journey):
    """From the friend-of-friend, the observed FOLLOWS path is exact, complete,
    certified for propagation analysis and chronologically ordered, so the
    propagation slot is available; it carries no component values and never
    claims that anything propagated."""
    slot = _slots(journey, "social360:origin")["propagation"]
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] >= 2, slot


def test_the_synced_products_price_and_stock_are_its_offer_terms(journey):
    """TikTok Shop's product snapshot carries the kettle's one SKU price and
    stock onto its offer revision, so Commerce360 availability/price reads as
    available on the provider product. The SDK-seen product has no provider
    terms and stays degraded; the snapshot is not a live feed (disclosed)."""
    provider = _slots(journey, "commerce360:providerproduct")["availability_price"]
    assert provider["state"] == "available", provider
    assert provider["evidenceRefs"] >= 1
    assert "slot_disclosed_limitations" in provider["reasonCodes"]
    sdk_product = _slots(journey, "commerce360:product")["availability_price"]
    assert sdk_product["state"] == "degraded"
    assert "commerce_availability_price_authority_not_connected" in sdk_product["reasonCodes"]


def test_declared_purchase_intent_reads_available_on_the_provider_product(journey: dict) -> None:
    """IG_COMMERCE_LAYER is on in staging, so the signed-in tenant user's
    POST /v1/commerce/intents lands, and Commerce360 intent reads available on
    the synced kettle with the declaration as evidence."""
    assert {"step": "POST /v1/commerce/intents", "status": 200} in journey["steps"]
    intent = _slots(journey, "commerce360:providerproduct")["intent"]
    assert intent["state"] == "available", intent
    assert intent["evidenceRefs"] >= 1
    assert "slot_partial_implementation" not in intent["reasonCodes"]


def test_the_webhook_source_reads_a_recorded_reliability_evaluation(journey: dict) -> None:
    """The shop's webhook source delivered two orders and one duplicate. The
    bridge recorded each outcome against the rights-admitted source, and Risk360
    source_trust reads the source's evaluation with those outcomes as evidence."""
    source = journey["trusted_source"]
    outcomes = sorted(outcome for source_id, outcome, _ in journey["source_outcomes"]
                      if source_id == source)
    assert outcomes == ["accepted", "accepted", "duplicate"]
    slot = _slots(journey, "risk360:source")["source_trust"]
    assert slot["state"] == "available", slot
    # The three recorded outcomes, plus the assessment's own citation.
    assert slot["evidenceRefs"] >= 3
    assert "slot_partial_implementation" not in slot["reasonCodes"]
