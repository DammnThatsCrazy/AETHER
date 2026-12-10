"""CI check: an observed ESP email campaign reaches Communications 360 and Campaign 360.

``seeded_comms_journey.py`` drives only public routes under staging flags:
SDK identify and campaign landing page, the ESP profile record and the tenant's
provider identity resolution, the recipient's email opt-in, then the observed
email lifecycle (sent, delivered, opened, clicked) through
``POST /v1/comms/webhook``. It runs in a subprocess so flags apply before
settings import.

What this pins:
- the generic comms webhook admits provider profile records (identity evidence
  only), so a recipient can gain the verified provider identity binding that
  staging's connector consent enforcement needs; all four lifecycle events are
  admitted, none dropped;
- Campaign 360 touchpoints join campaign touchpoints with Communication 360
  evidence, timeline and interactions (provider thread observations);
- the recipient binding and consent lineage the webhook resolved survive into
  Silver, so Communications 360 claims the current consent decision
  (``policy_state``) and the recipient's Profile 360 shows their messages;
- the tenant admin mints the webhook signing secret over the public route and a
  signed delivery carries the provider's participant roster: the recipient is
  bound by verified provider identity, the thread joins its canonical
  conversation, and the roster's explicit context links the recipient's
  current journey and the session episode their web visit formed
  (Communications 360 participants and journey links, Journey 360 and Episode
  360 communications);
- the recipient's inbound reply is observed In-Reply-To the campaign email
  (``response_events``);
- the slots ``slot_acceptance.PROOFS["comms"]`` lists read ``available``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_comms_journey.py")],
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
        "seeded comms journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_journey_step_succeeds(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["diagnostics"]["sdk_accepted"] == 2


def test_signed_roster_and_reply_are_admitted(journey):
    diagnostics = journey["diagnostics"]
    assert diagnostics["signed_roster_webhook"]["accepted"] is True
    assert diagnostics["signed_roster_webhook"]["communications"] == 1
    assert diagnostics["replies"]["accepted"] == 1
    assert diagnostics["journey_id_found"] is True
    assert diagnostics["episode_found"] is True


@pytest.mark.parametrize("key", [
    "communications360:conversation", "communications360:reply", "communications360:journey",
    "communications360:episode",
])
def test_signed_roster_binds_participants_and_the_recipients_journey(journey, key):
    slots = {slot["id"]: slot for slot in journey["frames"][key]}
    for slot_id in ("participants", "journey_links"):
        assert slots[slot_id]["state"] == "available", (key, slot_id)
        assert slots[slot_id]["evidenceRefs"] >= 1, (key, slot_id)


@pytest.mark.parametrize("key", ["communications360:conversation", "communications360:reply"])
def test_the_recipients_reply_is_a_response_event(journey, key):
    slots = {slot["id"]: slot for slot in journey["frames"][key]}
    assert slots["response_events"]["state"] == "available"
    assert slots["response_events"]["evidenceRefs"] >= 1


def test_the_delegated_agent_authorship_is_available(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["communications360:agent"]}
    assert slots["agent_authorship"]["state"] == "available"
    assert slots["agent_authorship"]["evidenceRefs"] >= 2


def test_the_journey_shows_its_communications(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["journey360"]}
    assert slots["communications"]["state"] == "available"
    assert slots["communications"]["evidenceRefs"] >= 1


def test_the_journey_shows_the_operators_recommended_action(journey):
    assert journey["diagnostics"]["action_intent_recorded"] is True
    slots = {slot["id"]: slot for slot in journey["frames"]["journey360"]}
    assert slots["recommended_actions"]["state"] == "available"
    assert slots["recommended_actions"]["evidenceRefs"] >= 2


def test_the_session_episode_shows_its_communications(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["episode360"]}
    assert slots["communications"]["state"] == "available"
    assert slots["communications"]["evidenceRefs"] >= 1


def test_every_lifecycle_event_is_admitted(journey):
    assert journey["diagnostics"]["comms_webhook"] == {
        "accepted": True, "communications": 4, "catalog": 0, "identities": 0, "skipped": 0,
    }


def test_campaign_touchpoints_join_communication_evidence(journey):
    assert journey["diagnostics"]["touchpoint_sections"] == [
        ["campaign360", "evidence", "available"],
        ["campaign360", "state", "available"],
        ["communication360", "evidence", "available"],
        ["communication360", "interactions", "available"],
        ["communication360", "timeline", "available"],
    ]


@pytest.mark.parametrize("key", ["communications360:campaign", "communications360:message"])
def test_message_inventory_and_trace_carry_evidence(journey, key):
    slots = {slot["id"]: slot for slot in journey["frames"][key]}
    assert slots["message_inventory"]["evidenceRefs"] >= 1
    assert slots["evidence_trace"]["evidenceRefs"] >= 1


@pytest.mark.parametrize(
    "key", ["communications360:campaign", "communications360:message", "communications360:recipient"],
)
def test_messages_keep_the_server_resolved_recipient_and_its_current_consent(journey, key):
    """The webhook's resolved recipient binding and consent receipt survive into
    Silver, so the current consent decision is claimed for every view of it."""
    slots = {slot["id"]: slot for slot in journey["frames"][key]}
    assert slots["policy_state"]["state"] == "available"
    assert slots["policy_state"]["evidenceRefs"] >= 1


def test_the_recipients_profile_shows_their_messages(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["profile360:recipient"]}
    # Every message joins as a consent-bound recipient message: available,
    # with the recipient-only history kept as a disclosed limitation.
    assert slots["communications"]["state"] == "available"
    assert "slot_disclosed_limitations" in slots["communications"]["reasonCodes"]
    assert slots["communications"]["evidenceRefs"] >= 1


def test_the_customer_account_shows_its_members_messages(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["account360"]}
    comms = slots["communications"]
    # The account's only member is the recipient; their consent-bound messages
    # join through the membership edge, with historical membership disclosed.
    assert comms["state"] == "available", comms["reasonCodes"]
    assert comms["evidenceRefs"] > 0
    assert "slot_disclosed_limitations" in comms["reasonCodes"]


def test_slot_acceptance_proofs_hold(journey):
    """WO-08: the slots this journey proves stay available (slot_acceptance.PROOFS)."""
    sys.path.insert(0, str(HERE))
    from slot_acceptance import assert_proofs

    assert_proofs("comms", journey["frames"])


def test_a_hard_bounce_is_communication_risk_on_the_bound_recipient(journey):
    """The ESP hard-bounced a later campaign email to the recipient's bound
    address: observed, unscored communication risk on the canonical person,
    which Communications360 risk_flags reads under current analytics consent."""
    assert journey["diagnostics"]["comms_bounce"]["communications"] == 1
    [risk] = [s for s in journey["frames"]["communications360:recipient"] if s["id"] == "risk_flags"]
    assert risk["state"] == "available", risk


def test_the_bounce_alert_is_an_evidence_backed_anomaly_event(journey):
    """The tenant's alerting materialized an anomaly_alert on the recipient
    citing the hard-bounce RiskSignal; Risk360 reads it as an available
    anomaly event bound to that signal's exact event reference."""
    assert journey["diagnostics"]["bounce_signal_found"] is True
    dimensions = journey["diagnostics"]["anomaly_alert"]["dimensions"]
    assert dimensions["source_event_source"] == "services/api/journeys/comms/silver_comms_facts"
    slot = next(s for s in journey["frames"]["risk360:recipient"] if s["id"] == "anomaly_events")
    assert slot["state"] == "available", slot
    assert slot["evidenceRefs"] >= 2, slot
