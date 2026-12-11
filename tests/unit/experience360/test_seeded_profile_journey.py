"""CI check: a seeded Web SDK visitor's data presents on Profile, Identity and Journey 360.

``seeded_profile_journey.py`` drives the core tenant data flow through public
routes with the staging release flag set: consent, identify/page/track through
``/v1/batch`` with the Web SDK envelope, identity resolved by the ingestion
worker (no explicit resolve call), then the canonical profile through
``POST /v1/profile/resolve`` and the compiled journey.
It runs in a subprocess so the staging flags apply before settings import.

The tables below are a ratchet. ``MUST_BE_AVAILABLE`` slots must reach
``available``; ``MUST_PRESENT`` slots must at least present content. Add a
slot when a change makes it present data; never remove one to get green.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
# Identity360's direct provider reports partially covered content as "partial".
PRESENTING = {"available", "degraded", "partial"}
CATALOG_DEFECTS = {
    "projection_section_authority_refs_invalid",
    "invalid_projection_section_binding",
    "section_binding_unresolved",
    "freshness_threshold_not_configured",
}

MUST_BE_AVAILABLE = {
    "profile360": {"evidence_and_limitations", "evidence_trace", "journey_participation"},
    "identity360": {
        "aliases",
        "confidence",
        "evidence_trace",
        "identifier_inventory",
        "match_evidence",
    },
    "journey360": set(),
}
MUST_PRESENT = {
    "profile360": {
        "entity_identity",
        "evidence_and_limitations",
        "evidence_trace",
        "identity_spine",
        "journey_participation",
        "known_unknown_resolution",
        "observed_state_and_activity",
        "session_history",
    },
    "identity360": {
        "aliases",
        "confidence",
        "devices_sessions",
        "evidence_trace",
        "identifier_inventory",
        "match_evidence",
        "namespace_map",
        "resolved_subject_identity",
    },
    "journey360": {
        "events_and_episode_context",
        "evidence_trace",
        "journey_summary",
        "stages",
        "touchpoints",
    },
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_profile_journey.py")],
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
        "seeded profile journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_step_succeeds_and_the_events_are_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    # Four page and commerce events plus the explicit journey_abandoned.
    assert journey["batch_accepted"] == 5, journey["batch_events"]


def test_the_public_identity_route_returns_the_resolved_canonical_profile(journey):
    assert journey["profile_id"], journey["diagnostics"]
    assert journey["diagnostics"]["resolution_matches_store"] is True
    # One profile id: the profile resolve route answers the canonical entity id.
    assert journey["diagnostics"]["profile_resolve_status"] == 200
    assert journey["diagnostics"]["profile_resolve_matches_canonical"] is True
    # Resolution happened once, from /v1/batch, not again through a public route.
    assert journey["diagnostics"]["human_entities"] == 1
    assert journey["journey_id"], journey["diagnostics"]


@pytest.mark.parametrize("surface", sorted(MUST_PRESENT))
def test_seeded_slots_present_data(journey, surface):
    slots = {slot["id"]: slot for slot in journey["frames"][surface]}
    not_presenting = {
        slot_id: (slots[slot_id]["state"], slots[slot_id]["reasonCodes"])
        for slot_id in MUST_PRESENT[surface]
        if slots[slot_id]["state"] not in PRESENTING
    }
    assert not not_presenting, f"{surface} slots stopped presenting: {not_presenting}"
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

    assert_proofs("profile", journey["frames"])


def test_an_operator_review_is_recorded_against_the_persisted_assessment(journey):
    """The proposed review is accepted only because the person has an assessment."""
    assert journey["diagnostics"]["intervention_decision"] == "proposed"
    # The behavioral scan's signal cites a model output, not a source event,
    # so no anomaly alert can be bound to it (anomaly_events stays unproven).
    assert journey["diagnostics"].get("anomaly_alert_signal") is None


def test_the_scans_signals_trace_back_to_the_persons_recorded_events(journey):
    """The behavioral scan records which analytics events each signal read.
    Signals360 finds every one of them for the person in this tenant, so the
    signal evidence trace is available rather than a placeholder."""
    slots = {slot["id"]: slot for slot in journey["frames"]["signals360"]}
    assert slots["evidence_trace"]["state"] == "available", slots["evidence_trace"]


def test_the_scans_signals_reflect_every_event_recorded_before_them(journey):
    """No analytics event was recorded for the person after the behavioral
    scan computed its signals, so Signals360 freshness reads them current."""
    slots = {slot["id"]: slot for slot in journey["frames"]["signals360"]}
    assert slots["freshness"]["state"] == "available", slots["freshness"]


def test_the_visits_network_place_is_recorded_for_the_person(journey):
    """The visit arrived from one public address the fixture geo table places
    in San Francisco. With network-egress places enabled and the person's
    location consent, that coarse place is recorded at ingestion even though
    the first event arrives before the person resolves, and Location360 reads
    it for the canonical person."""
    slots = {slot["id"]: slot for slot in journey["frames"]["location360"]}
    assert slots["place_summary"]["state"] == "available", slots["place_summary"]
    assert slots["geographic_observations"]["state"] == "available"
    # The related slots now receive the exact source observation; they no
    # longer report it missing.
    for slot_id in ("campaigns", "journeys", "value"):
        assert "location_source_observation_unavailable" not in slots[slot_id]["reasonCodes"]


def test_the_purchase_is_value_recorded_at_its_own_place(journey):
    """The person later buys from a second address (Oakland). That purchase's
    own SDK event is the place's source observation, so the canonical
    conversion it produced is value recorded there."""
    slots = {slot["id"]: slot for slot in journey["frames"]["location360"]}
    value = slots["value"]
    assert value["state"] == "available", value
    assert "slot_disclosed_limitations" in value["reasonCodes"]


def test_the_persons_reported_follows_are_a_risk_propagation_path(journey):
    """The tenant's reported X follows bind to the canonical person and two
    friends; Risk360 reads the bounded observed path beside the person's
    persisted assessment, without asserting that risk propagated."""
    ingest = journey["diagnostics"]["social_ingest"]
    assert (ingest["identity_bindings_kept"], ingest["follows_promoted"]) == (3, 2)
    slots = {slot["id"]: slot for slot in journey["frames"]["risk360"]}
    paths = slots["propagation_paths"]
    assert paths["state"] == "available", paths
    assert "slot_disclosed_limitations" in paths["reasonCodes"]


def test_resolution_makes_the_person_a_vertex_and_registration_is_marked(journey):
    """The tenant never registers the SDK-resolved person: identity
    resolution made them a graph vertex. The friends the tenant registered
    carry the separate tenant-registration marker."""
    person = journey["diagnostics"]["person_vertex"]
    friend = journey["diagnostics"]["friend_vertex"]
    assert person == {"identity_resolved": True, "tenant_registered": None, "registration_source": None}
    assert (friend["tenant_registered"], friend["registration_source"]) == (True, "tenant_api")
    assert friend["identity_resolved"] is None


def test_declared_stages_map_the_journey_steps(journey: dict) -> None:
    """The tenant declares browse, purchase and retention. The journey's page
    views enter browse and its purchase enters purchase; with the complete step
    inventory checked, retention is established as not reached."""
    assert journey["stage_definition_version"] == 1
    statuses = {stage["stageId"]: stage["status"] for stage in journey["declared_stages"]}
    assert statuses == {"browse": "reached", "purchase": "reached", "retention": "not_reached"}
    assert all(stage["matchedBy"] == "activity_type"
               for stage in journey["declared_stages"] if stage["status"] == "reached")
    stages = next(slot for slot in journey["frames"]["journey360"] if slot["id"] == "stages")
    assert stages["state"] == "available", stages
    assert "slot_partial_implementation" not in stages["reasonCodes"]
