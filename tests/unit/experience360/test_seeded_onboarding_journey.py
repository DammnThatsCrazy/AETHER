"""CI check: a new tenant goes from activation to first data on the staging flags.

``seeded_onboarding_journey.py`` walks the self-serve activation flow
(``AETHER_ACTIVATION_ENABLED`` is on in staging), sends the dashboard test event
exactly as the onboarding page does, then sends the first events with only the
newly created SDK key, and reads Profile 360 for the identified person. It runs
in a subprocess so the staging flags apply before settings import.

The ``MUST_PRESENT`` table is a ratchet: add a slot when it starts presenting;
never remove one to get a green run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PRESENTING = {"available", "degraded"}
MUST_PRESENT = {
    "entity_identity",
    "evidence_and_limitations",
    "evidence_trace",
    "identity_spine",
    "observed_state_and_activity",
    "session_history",
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_onboarding_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "seeded journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_step_succeeds_on_the_staging_flags(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]


def test_the_onboarding_test_event_is_accepted(journey):
    # The onboarding page's "Send test event": envelope stamped, the synthetic
    # visitor's consent recorded, a registered event type.
    assert journey["test_event"]["results"] == [{"status": "accepted"}]


def test_the_created_sdk_key_authenticates_and_its_events_are_accepted(journey):
    # Activation's key drives the server SDK option; its events count as the
    # tenant's first SDK event.
    assert journey["key_count"] == 1
    assert journey["sdks"]["server"]["accepted"] == 2
    assert journey["first_sdk_event"] is True


SDK_OPTIONS = {"web", "react", "react-native", "ios", "android", "server"}


def test_every_sdk_option_sends_accepted_events_with_its_own_key(journey):
    # Each install option the onboarding page offers: its own site and key,
    # the visitor's consent receipt, then identify + page/screen accepted. The
    # web loader also sends its install heartbeat (sdk_loaded, sdk_initialized).
    sdks = journey["sdks"]
    assert set(sdks) == SDK_OPTIONS
    assert {name: (r["accepted"], r["rejected"]) for name, r in sdks.items()} == {
        name: (4 if name == "web" else 2, []) for name in SDK_OPTIONS
    }


def test_the_web_page_view_reads_its_gateway_and_install_quality(journey):
    # Signals360 for the exact page view joins the gateway's validation to the
    # site's install heartbeat, so its quality record is available.
    slots = {slot["id"]: slot for slot in journey["signals360_event"]}
    for slot in ("quality", "normalization", "classification", "source_inventory"):
        assert slots[slot]["state"] == "available", slots[slot]


def test_connectors_plan_recommends_integrations_and_starts_a_connect_step(journey):
    connections = journey["connections"]
    assert connections["plan"]["categories"] >= 1 and connections["plan"]["integrations"] >= 1
    assert connections["connect"]["status"] == 200 and connections["connect"]["next_action"]


# Routes of apps/aether-web/src/app/router.tsx that own other connect flows.
_APP_ROUTES = {"/campaign-intelligence/sources", "/payment-rails"}


def test_onboarding_connect_paths_are_real_web_routes():
    router = (Path(__file__).resolve().parents[3] / "apps/aether-web/src/app/router.tsx").read_text()
    for route in _APP_ROUTES:
        assert f'path="{route}"' in router, route


def test_every_recommended_integration_walks_the_connect_machine_without_server_errors(journey):
    connections = journey["connections"]
    walks = connections["connect_walks"]
    assert connections["plan"]["goals"] >= 1
    assert len(walks) == connections["plan"]["integrations"] >= 1
    for family, walk in walks.items():
        assert all(code < 500 for code in walk["statuses"]), (family, walk)
        assert walk["stop"] in {"needs_credential", "connected", "cannot_act", "reported_failure", "done"}, (family, walk)
        # No dead ends: an integration activation cannot connect links to the page that does.
        if not walk["connectable"]:
            assert walk["connect_path"] in _APP_ROUTES, (family, walk)


def test_a_second_file_with_the_same_columns_reuses_the_saved_mapping(journey):
    reimport = journey["connections"]["reimport"]
    assert reimport["suggested_source"] == "saved"
    assert reimport["accept_status"] == 200
    assert reimport["committed"] == "committed"


def test_a_file_import_is_mapped_by_suggestion_accepted_in_one_step_and_committed(journey):
    imported = journey["connections"]["import"]
    # The analyzer's profile picks the contacts starter for a customer list;
    # columns no template claims stay unmapped instead of being guessed.
    assert imported["suggested"]["source"] == "starter"
    assert imported["suggested"]["template"] == "starter:contacts"
    assert "plan" in imported["suggested"]["unmapped"]
    # Accepting saves the mapping as a template and, for an admin, commits.
    assert imported["accept"] == {"status": 200, "state": "committing", "template_saved": True}
    assert imported["committed"]["status"] == "committed"
    assert imported["final_status"] == "committed"


def test_activation_reaches_first_value_and_completes(journey):
    assert journey["status_before"] != "complete"
    assert journey["first_value"] == {"state": "first_value_ready", "ready": True}
    assert journey["completed"] == "complete" and journey["status_after"] == "complete"


def test_the_identified_person_has_a_profile_that_presents(journey):
    assert journey["profile_id"]
    slots = {slot["id"]: slot["state"] for slot in journey["profile360"]}
    not_presenting = {s: slots.get(s) for s in MUST_PRESENT if slots.get(s) not in PRESENTING}
    assert not not_presenting, not_presenting


def test_a_forged_device_attestation_is_risk_evidence_on_that_event(journey):
    # The Android screen view carried a forged integrity token: ingestion keeps
    # only the server verdict, which becomes a RiskSignal on that exact event.
    slots = {slot["id"]: slot for slot in journey["signals360_attested_event"]}
    assert slots["risk_flags"]["state"] == "available", slots["risk_flags"]
