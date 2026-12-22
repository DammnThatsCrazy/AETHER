"""CI check: a Shopify merchant's campaign order reaches the commerce-group 360 slots.

``seeded_commerce_slots_journey.py`` connects Shopify orders (``rest_webhook``)
through the public provider routes, delivers a Shopify-signed order webhook
replayed from a recorded test-store fixture, sends the storefront's SDK session
(identify, campaign landing, ``order_completed`` with the same
``commerceOrderRef`` and canonical campaign context), registers the merchant's
storefront agent as a member of its organization, then reads Commerce 360,
Value 360, Campaign 360 and Account 360 over HTTP. It runs in a subprocess so
flags apply before settings import.

What this pins:
- the Shopify order reaches the commerce order/payment ledger with exact money
  (``42.50`` USD, never a float);
- the SDK order's canonical commerce activity carries the order reference, the
  buyer's SDK user id and the dispatcher-validated canonical campaign id;
- a canonical profile reads its commerce through the SDK user ids identity
  resolution currently resolves to it;
- the merchant's agent runtime reads the purchase's canonical conversion over
  the public Value 360 frame, then reports (server credential, its own agent
  session) the model call its workflow run made, naming that purchase outcome
  by exact id; Workflow 360 ``outcomes`` joins it;
- the slots ``slot_acceptance.PROOFS["commerce_slots"]`` lists read
  ``available`` with evidence.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ORDER_REF = "shopify:shop:seed-commerce.myshopify.com:7128875728966"
CATALOG_DEFECTS = {
    "projection_section_authority_refs_invalid",
    "invalid_projection_section_binding",
    "section_binding_unresolved",
    "freshness_threshold_not_configured",
}
MUST_HAVE_EVIDENCE = {
    "commerce360:profile": {"purchase", "value", "evidence_trace"},
    "commerce360:campaign": {"purchase", "value", "evidence_trace", "campaign_links"},
    "campaign360": {"journeys", "evidence_trace"},
    "account360": {"account_summary"},
    "workflow360": {"outcomes"},
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_commerce_slots_journey.py")],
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
        "seeded commerce journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def _slots(journey: dict, key: str) -> dict[str, dict]:
    return {slot["id"]: slot for slot in journey["frames"][key]}


def test_every_journey_step_succeeds(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["accounts"] == ["shop:seed-commerce.myshopify.com"]
    webhook = journey["webhook"]
    assert webhook["accepted"] is True and webhook["verified"] is True
    assert journey["batch_accepted"] == 3, journey["batch_events"]


def test_sdk_order_activity_carries_order_ref_and_validated_campaign(journey):
    commerce = [
        row for row in journey["diagnostics"]["activities"]
        if row["silver_table"] == "silver_revenue_facts"
    ]
    # The order, the shop's later refund and the reported chargeback: one
    # commerce activity each, all naming the same order and campaign. The
    # second buyer's order carries no campaign context.
    assert [row for row in commerce if row["profile_id"] == "seed-commerce-buyer-1"] == [{
        "activity_family": "commerce", "profile_id": "seed-commerce-buyer-1",
        "campaign_id": journey["campaign_id"], "commerce_order_ref": ORDER_REF,
        "silver_table": "silver_revenue_facts",
    }] * 3
    second = [row for row in commerce if row["profile_id"] == "seed-commerce-buyer-2"]
    assert len(second) == 1 and second[0]["campaign_id"] is None
    assert second[0]["commerce_order_ref"] not in {None, ORDER_REF}


def test_storefront_agent_membership_is_in_the_mutation_ledger(journey):
    assert {
        "aggregate_type": "edge",
        "aggregate_id": "MEMBER_OF:seed-commerce-agent-1:seed-commerce-org-1",
        "kind": "edge", "edge_type": "MEMBER_OF",
    } in [{k: v for k, v in row.items() if k != "ledger_offset"}
          for row in journey["diagnostics"]["member_ledger"]]


def test_campaign_order_facts_keep_exact_money(journey):
    purchase = journey["commerce_contents"]["purchase"]["sections"][0]["content"]
    facts = purchase["purchaseFacts"]
    # The Shopify order plus the two Stripe payments (card PaymentIntent and
    # crypto onramp) that name it by its exact commerce order reference.
    assert [(f["kind"], f["commerceOrderRef"], f["amount"], f["currency"], f["provider"]) for f in facts] == [
        ("order", ORDER_REF, "42.50", "USD", "shopify"),
        ("payment", ORDER_REF, "42.50", "USD", "stripe"),
        ("payment", ORDER_REF, "42.50", "USD", "stripe"),
    ]
    links = journey["commerce_contents"]["campaign_links"]["sections"][0]["content"]["links"]
    # The order, refund and chargeback activities, each campaign-scoped.
    assert [link["commerceOrderRef"] for link in links] == [ORDER_REF] * 3


@pytest.mark.parametrize("key", sorted(MUST_HAVE_EVIDENCE))
def test_proven_slots_carry_evidence(journey, key):
    slots = _slots(journey, key)
    no_evidence = sorted(
        slot_id for slot_id in MUST_HAVE_EVIDENCE[key] if slots[slot_id]["evidenceRefs"] < 1
    )
    assert not no_evidence, f"{key} proven slots without evidence: {no_evidence}"


@pytest.mark.parametrize("key", ["account360", "campaign360", "commerce360:campaign",
                                 "commerce360:profile", "value360:profile"])
def test_seeded_frames_have_no_catalog_defects(journey, key):
    defects = {
        slot["id"]: sorted(set(slot["reasonCodes"]) & CATALOG_DEFECTS)
        for slot in journey["frames"][key]
        if set(slot["reasonCodes"]) & CATALOG_DEFECTS
    }
    assert not defects, f"{key} catalog defects: {defects}"


def test_slot_acceptance_proofs_hold(journey):
    """WO-08: the slots this journey proves stay available (slot_acceptance.PROOFS)."""
    sys.path.insert(0, str(HERE))
    from slot_acceptance import assert_proofs

    assert_proofs("commerce_slots", journey["frames"])


def test_the_agent_run_names_the_paid_purchase_outcome(journey):
    diagnostics = journey["diagnostics"]
    assert len(diagnostics["purchase_conversion_ids"]) == 1
    assert diagnostics["invocation_accepted"] == 1
    slots = _slots(journey, "workflow360")
    assert slots["outcomes"]["state"] == "available"
    assert slots["runs"]["state"] == "available"


def test_the_reported_refund_adjusts_the_exact_purchase(journey):
    slots = _slots(journey, "value360:profile")
    assert slots["revenue_events"]["state"] == "available"


def test_the_reported_chargeback_is_assessed_payment_risk_on_the_buyer(journey):
    assert journey["diagnostics"]["refund_accepted"] == 2
    slots = _slots(journey, "value360:profile")
    assert slots["financial_risk"]["state"] == "available"


def test_the_organizations_risk_reads_from_its_owners_assessment(journey):
    """The organization has no direct risk assessment; its human owner (an exact
    MEMBER_OF member) has an evidenced Risk360 assessment, so account risk reads
    available. The storefront agent member has no assessment, which stays a
    disclosed coverage gap rather than a failed read."""
    slot = _slots(journey, "account360")["risk"]
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] >= 1
    assert "account_member_risk_not_assessed" in slot["reasonCodes"]


def test_the_organizations_stripe_subscription_is_its_contract(journey):
    """Stripe reports the organization's subscription through the tenant's signed
    payment webhook; the tenant tagged it with the exact account id, so it is
    the account's contract record."""
    slot = _slots(journey, "account360")["contracts"]
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] == 1


def test_the_organizations_value_is_its_members_own_value(journey):
    """The organization's only human member is the buyer. The buyer's own
    Value360 value summary (the paid order less its refund, in USD) is read
    under the buyer's policy, so account value reads available as the members'
    sum. The storefront agent is not a human member and adds nothing."""
    slot = _slots(journey, "account360")["value"]
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] >= 2
    assert "projection_provider_degraded" not in slot["reasonCodes"]


def test_the_second_buyers_purchase_reconciles_to_the_commerce_ledger(journey):
    """The second buyer's purchase conversion carries the Shopify order ref and
    the Stripe payment ID; the ledger holds that order with exactly one
    completed payment of the same amount and currency, so the row matches and
    the subject is reconciled."""
    slot = _slots(journey, "value360:buyer2")["reconciliation"]
    assert slot["state"] == "available", slot
    claims = journey["diagnostics"]["reconciliation_claims"]["value360:buyer2"]
    assert "purchase_conversion_reconciled_to_commerce_ledger" in claims


def test_an_order_paid_twice_is_never_reconciled(journey):
    """The first buyer's order has a card payment and an onramp payment, both
    completed, so its conversion row is not matched and the subject stays
    unreconciled with the reason named."""
    slot = _slots(journey, "value360:profile")["reconciliation"]
    assert slot["state"] != "available", slot
    assert "purchase_conversion_additional_completed_payment" in slot["reasonCodes"]
    claims = journey["diagnostics"]["reconciliation_claims"]["value360:profile"]
    assert "purchase_conversion_reconciled_to_commerce_ledger" not in claims
