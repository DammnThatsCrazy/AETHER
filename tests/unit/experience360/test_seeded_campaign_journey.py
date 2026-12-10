"""CI check: a seeded campaign's data actually presents on Campaign/Value 360.

``seeded_campaign_journey.py`` creates a campaign through ``POST /v1/campaigns``,
sends a consented, campaign-attributed web session ending in ``order_completed``
and a generic ``conversion`` through ``POST /v1/batch`` (full Web SDK envelope),
waits for attribution to run automatically for each canonical conversion
(no ``POST /v1/attribution/runs``), and reads Campaign360 and Value 360 over HTTP with the
staging release flag set. It runs in a subprocess so the staging flags apply
before settings import.

The tables are a ratchet: add a slot when a change makes it present data; never
remove one to get a green run. Slots that depend on scheduled materialization
(Value 360 ``value_summary``, Campaign360 ``performance`` and ``journeys``) are
deliberately absent until the journey drives those jobs.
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

MUST_BE_AVAILABLE = {
    # cohorts_syndicates: the buyer cluster linked as the campaign's audience,
    # with the consented buyer's governed MEMBER_OF ledger membership.
    # anomalies: the exclusion-leakage finding derived from the provider
    # observation that reached the excluded cluster.
    "campaign360": {"anomalies", "attribution", "campaign_identity", "cohorts_syndicates",
                    "evidence_trace"},
    # confidence: the Markov runs' training coverage on their exact credits.
    "value360": {"campaign_and_attribution_context", "confidence"},
}
MUST_PRESENT = {
    "campaign360": {
        "anomalies",
        "attribution",
        "campaign_identity",
        "conversions",
        "evidence_trace",
        "signal_sources",
        "source_classification",
        "touchpoints",
    },
    "value360": {
        "attribution_credits",
        "campaign_and_attribution_context",
        "conversion_inventory",
        "economic_facts_and_state",
        "evidence_trace",
        "ltv",
        "payments_and_commerce_evidence",
    },
}
#: Slots whose own read is complete but finds nothing for this campaign: no
#: completed payment on a supported Web2/Web3 rail (the payment-rails producer
#: is off in staging). They read
#: ``empty`` rather than being capped by an unrelated source (AI execution cost
#: has no campaign scope).
#: ``measured_outcomes`` reads the durable outcome-truth store, which holds
#: outcomes only for paid, reconciled orders; this campaign's SDK conversions
#: carry no payment ledger, so the exact subject read finds no outcome rows.
MUST_BE_EMPTY = {"value360": {"measured_outcomes", "web2_value", "web3_value"}}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_campaign_journey.py")],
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
        "seeded campaign journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def _states(journey: dict, surface: str) -> dict[str, dict]:
    return {slot["id"]: slot for slot in journey["frames"][surface]}


def test_every_step_succeeds_and_the_session_converts_and_attributes(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["batch_accepted"] == 5, journey["batch_events"]
    # order_completed and the generic conversion are both canonical, and each
    # was attributed automatically (the default runs need no
    # POST /v1/attribution/runs; only the Markov runs below are requested).
    assert journey["conversions"] == 2
    assert journey["attribution_runs"] == ["complete", "complete"]
    # The provider reached the one excluded cluster: one leakage finding.
    assert journey["leakage_findings"] == 1


def test_markov_runs_report_their_training_version_and_coverage(journey):
    # The tenant trained its chain on its own journey history; each campaign
    # conversion's Markov run records that exact training version, and the
    # chain covers every attributed channel, so coverage (model confidence) is 1.
    assert journey["markov_training_state"] == "trained"
    assert journey["markov_path"]
    runs = journey["markov_runs"]
    assert len(runs) == 2
    versions = {run["model_version"] for run in runs}
    assert len(versions) == 1 and next(iter(versions)).startswith("markov-")
    assert all(run["model_type"] == "markov" and run["status"] == "complete" for run in runs)
    assert all(run["model_confidence"] == 1.0 for run in runs)
    assert _states(journey, "value360")["confidence"]["state"] == "available"


@pytest.mark.parametrize("surface", sorted(MUST_PRESENT))
def test_seeded_slots_present_data(journey, surface):
    slots = _states(journey, surface)
    not_presenting = {
        slot_id: (slots[slot_id]["state"], slots[slot_id]["reasonCodes"])
        for slot_id in MUST_PRESENT[surface]
        if slots[slot_id]["state"] not in PRESENTING
    }
    assert not not_presenting, f"{surface} slots stopped presenting: {not_presenting}"
    not_empty = {
        slot_id: slots[slot_id]["state"]
        for slot_id in MUST_BE_EMPTY.get(surface, ())
        if slots[slot_id]["state"] != "empty"
    }
    assert not not_empty, f"{surface} slots should read empty: {not_empty}"
    not_available = {
        slot_id: slots[slot_id]["state"]
        for slot_id in MUST_BE_AVAILABLE[surface]
        if slots[slot_id]["state"] != "available"
    }
    assert not not_available, f"{surface} slots no longer available: {not_available}"


@pytest.mark.parametrize("surface", sorted(MUST_PRESENT))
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

    assert_proofs("campaign", journey["frames"])


def test_value_observations_report_their_own_state(journey):
    """Each Value360 observation reads its own section: the campaign has no
    revenue adjustments (empty, not degraded by another observation) and no
    reconciliation observation yet (a build gap, never shown as data)."""
    slots = _states(journey, "value360")
    assert slots["revenue_events"]["state"] in {"empty", "available"}
    assert slots["reconciliation"]["state"] in {"unknown", "degraded"}
    assert slots["conversion_inventory"]["state"] == "available"
    assert slots["attribution_credits"]["state"] == "available"


def test_the_importer_attests_the_campaigns_complete_spend(journey):
    """The ad importer delivers November spend for both platforms and attests
    the ledger complete for the campaign's whole run (the spend coverage
    watermark). The campaign's stored lifetime (its registry start and end)
    bounds the open window, the active credits carry their run completion,
    so the performance slot reads available with its limits disclosed."""
    assert journey["spend_coverage"] == "attested"
    performance = {s["id"]: s for s in journey["frames"]["campaign360"]}["performance"]
    assert performance["state"] == "available", performance
    assert "slot_partial_implementation" not in performance["reasonCodes"]
    assert "slot_disclosed_limitations" in performance["reasonCodes"]
