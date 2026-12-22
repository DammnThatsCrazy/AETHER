"""CI check for the seeded WO-15 agent communication acceptance journey, through public routes.

One merchant with three surfaces, a root agent and 12 sub-agents, and every
channel, read back from the contact, run and detail routes, Agent 360,
Execution 360, Communications 360 and the graph. Each scenario of the release
plan's acceptance step is asserted on its own:

* the declared tree and the delegated task, a Japanese peer message, a shared
  file write → read, an off-roster contact, a Mandarin external submission, a
  vector exchange followed by a tool call, a recurring opaque cluster and a dark
  channel, an inferred swarm without a tree, and a reported-unverified
  deployment revision;
* duplicate and late reports, a blocked surface pair, a missing grant, an
  unresolved recipient, an unknown encoding and translation failures;
* tenant isolation and erasure of the source and every derivative.

The same evidence ids must come back from every surface that shows them.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT, ROOT_RUN = "ac-root", "ac-run-root"
SUBS = tuple(f"ac-sub-{n:02d}" for n in range(1, 13))
CHANNELS = {"direct_message", "tool_call", "shared_resource", "queue", "inbound_surface", "discovery"}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_agent_communication_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(f"agent communication journey produced no result\nexit={completed.returncode}\n"
                f"stdout tail:\n{completed.stdout[-3000:]}\nstderr tail:\n{completed.stderr[-3000:]}")


def _contact(journey: dict, sender: str, recipient: str, root: str | None) -> dict:
    return journey["analysis"]["contacts"][f"{sender}-rt>{recipient}-rt@{root}"]


def test_every_required_step_is_accepted(journey):
    failed = [s for s in journey["steps"] if s.get("required") and s["status"] >= 300]
    assert not failed, failed
    ingest = journey["ingest"]
    assert ingest["rejected"] == [] and ingest["duplicate"] == []
    assert ingest["a2a"]["stored"] == ["a2a:ac-a2a-1"]
    assert len(ingest["otel"]["stored"]) == 2


def test_three_surfaces_with_the_pair_blocked_and_the_inbound_message_assigned(journey):
    surfaces = journey["surfaces"]
    assert set(surfaces["ids"]) == {"web_storefront", "mobile_app", "api_mcp_server"}
    # No pair is allowed, so linking identities across storefront and app is blocked.
    assert surfaces["storefront_app_identity_link"] == "blocked"
    assert journey["details"]["ac-surface-inbound"]["tenant_surface_id"] == surfaces["ids"]["api_mcp_server"]
    assert journey["details"]["ac-surface-inbound"]["channel"] == "inbound_surface"


def test_root_and_twelve_sub_agents_form_one_declared_tree(journey):
    swarms = journey["analysis"]["swarms"]
    assert {"basis": "declared_tree", "members": 13, "root_run_id": ROOT_RUN} in swarms
    for sub in SUBS:
        assert _contact(journey, ROOT, sub, ROOT_RUN)["authority"] == "confirmed"
    root = journey["contacts"][ROOT]
    assert root["counts"]["peers"] == 13
    assert all(root["peers"][sub]["resolved"] for sub in SUBS)
    assert "declared_tree" in root["swarmBases"]


def test_every_channel_is_observed(journey):
    channels = {d["channel"] for d in journey["details"].values()}
    assert channels == CHANNELS


def test_japanese_peer_message_is_detected_and_rendered_with_its_original(journey):
    detail = journey["details"]["ac-japanese"]
    assert (detail["payload_kind"], detail["decode_state"], detail["language"]) == ("natural_language", "decoded", "ja")
    assert detail["sender_status"] == "resolved" and detail["recipient_status"] == ["resolved"]
    assert journey["render_japanese"]["layers"] == ["decoded_content", "interpretation", "source_evidence"]
    assert journey["render_japanese_has_original"] is True
    assert journey["contacts"]["ac-sub-01"]["languages"].get("ja") == 1


def test_mandarin_external_submission_stays_outside_coverage(journey):
    detail = journey["details"]["ac-mandarin"]
    assert detail["language"] == "zh" and detail["channel"] == "inbound_surface"
    # The outside party is not a bound agent: no graph edge, never guessed.
    assert detail["recipient_status"] == ["unresolved"]
    assert journey["ingest"]["graph"]["ac-mandarin"]["edges"] == 0


def test_shared_file_write_then_read(journey):
    write, read = journey["details"]["ac-file-write"], journey["details"]["ac-file-read"]
    assert (write["resource_operation"], read["resource_operation"]) == ("write", "read")
    assert write["resource_revision_present"] and read["resource_revision_present"]
    assert read["decode_state"] == "not_captured"  # the reader reported no body
    assert "WROTE_RESOURCE" in {e["type"] for e in journey["graph"]["sub-03"]}
    assert "READ_RESOURCE" in {e["type"] for e in journey["graph"]["sub-04"]}


def test_off_roster_contact_cites_the_roster_and_the_initiating_message(journey):
    contact = _contact(journey, "ac-sub-05", "ac-outsider", ROOT_RUN)
    assert contact["off_roster"] is True and contact["authority"] == "denied"
    assert contact["roster_evidence_ref"] == f"declared_tree:{ROOT_RUN}"
    assert contact["initiation_evidence_ref"] == "ac-off-roster"
    assert journey["contacts"]["ac-sub-05"]["peers"]["ac-outsider"]["assessment"]["off_roster"] is True


def test_a_missing_grant_is_unknown_authority_never_a_denial(journey):
    contact = _contact(journey, "ac-sub-10", "ac-sub-11", None)
    assert contact["authority"] == "unknown" and contact["off_roster"] is False
    assert contact["coverage"] == "covered"


def test_unresolved_recipient_is_outside_coverage_with_no_edge(journey):
    assert journey["details"]["ac-unresolved"]["recipient_status"] == ["unresolved"]
    assert journey["ingest"]["graph"]["ac-unresolved"]["edges"] == 0
    assert _contact(journey, "ac-sub-11", "ac-ghost", ROOT_RUN)["coverage"] == "recipient_outside_coverage"
    assert journey["contacts"]["ac-sub-11"]["peers"]["ac-ghost-rt"]["resolved"] is False


def test_vector_exchange_then_a_tool_call(journey):
    vector = journey["details"]["ac-vector-1"]
    assert (vector["payload_kind"], vector["decode_state"], vector["opaque_reason"]) == (
        "vector", "opaque", "vector_without_decoder")
    assert journey["tool_run"] == [
        {"channel": "direct_message", "tool": None, "sender": "ac-sub-08"},
        {"channel": "tool_call", "tool": "inventory.lookup", "sender": "ac-sub-08"},
    ]
    assert journey["contacts"]["ac-sub-08"]["toolCalls"] == {"inventory.lookup": 1}


def test_recurring_opaque_cluster_dark_channel_and_inferred_swarm(journey):
    stats = journey["analysis"]["stats"]
    assert stats["payload_clusters"] >= 2 and stats["inferred_swarms"] == 1
    assert "structural_cluster" in journey["details"]["ac-vector-1"]["interpretation_methods"]
    (dark,) = journey["analysis"]["dark_channels"]
    assert (dark["sender"], dark["recipient"], dark["messages"]) == ("ac-sub-07-rt", "ac-sub-08-rt", 3)
    assert {"basis": "inferred", "members": 2, "root_run_id": None} in journey["analysis"]["swarms"]
    assert journey["contacts"]["ac-outsider"]["swarmBases"] == ["inferred"]


def test_deployment_revision_is_reported_not_verified(journey):
    before, after = journey["details"]["ac-revision-before"], journey["details"]["ac-revision-after"]
    assert (before["declared_model"], after["declared_model"]) == ("model-x", "model-y")
    assert before["declaration_claim_state"] == after["declaration_claim_state"] == "reported_unverified"


def test_duplicate_is_stored_once_and_a_late_report_sorts_by_event_time(journey):
    assert journey["ingest"]["duplicate_resend"]["duplicate"] == ["ac-delegate-ac-sub-01"]
    assert journey["ingest"]["duplicate_resend"]["stored"] == []
    assert journey["ingest"]["late"]["stored"] == ["ac-late"]
    assert journey["run"]["order"][0] == "ac-late"  # arrived last, happened first


def test_unknown_encoding_is_opaque(journey):
    detail = journey["details"]["ac-unknown-encoding"]
    assert (detail["payload_kind"], detail["decode_state"], detail["opaque_reason"]) == (
        "binary", "opaque", "unknown_encoding")


def test_translation_failures_never_lose_the_observation(journey):
    translation = journey["translation"]
    assert translation["opaque"] == {"status": 409, "detail": {"code": "nothing_decoded"}}
    assert translation["no_model"] == {"status": 503, "detail": {"code": "translation_not_configured"}}
    assert translation["japanese_after"] == "available"


def test_the_same_evidence_opens_from_agent_360(journey):
    contacts = journey["contacts"][ROOT]["evidenceIds"]
    views = journey["frames"]["agent360:root"]["views"]
    assert {v["projectionId"] for v in views} == {"agent360", "communication360"}
    for view in views:
        assert view["slot"] == "communications" and view["slotState"] == "available"
        assert view["evidenceIds"] == contacts
    sub = journey["frames"]["agent360:sub-05"]["views"]
    assert all(v["evidenceIds"] == journey["contacts"]["ac-sub-05"]["evidenceIds"] for v in sub)


def test_the_same_evidence_opens_from_execution_360(journey):
    claims = journey["frames"]["execution360:root_run"]["claims"]
    assert claims["inputs_outputs"] == journey["run"]["evidenceIds"]
    assert claims["tool_calls"] == ["ac-root-tool"]
    assert claims["inputs_outputs:claimState"] == claims["tool_calls:claimState"] == ["observed"]


def test_the_same_evidence_opens_from_communications_360(journey):
    message = journey["frames"]["communications360:japanese"]
    assert message["claims"]["message_inventory"] == message["claims"]["evidence_trace"] == ["ac-japanese"]
    assert {(v["slot"], v["slotState"]) for v in message["views"]} == {
        ("message_inventory", "available"), ("evidence_trace", "available")}
    agent = journey["frames"]["communications360:root"]
    assert set(agent["claims"]["message_inventory"]) <= set(journey["contacts"][ROOT]["evidenceIds"]) | {
        e for d in journey["details"].values() for e in [d["evidenceId"]]} | set(journey["run"]["evidenceIds"])
    assert all(v["evidenceIds"] == journey["contacts"][ROOT]["evidenceIds"] for v in agent["views"])


def test_the_same_evidence_opens_from_the_graph(journey):
    edges = {(e["type"], e["to"]): e for e in journey["graph"]["root"] if e["from"] == ROOT}
    for sub in SUBS:
        edge = edges[("DELEGATED_TO", sub)]
        assert edge["evidence"] == [f"ac-delegate-{sub}"] == [edge["source_event_id"]]
        assert edge["evidence"][0] in journey["contacts"][ROOT]["evidenceIds"]
    assert ("AGENT_USED_TOOL_OBS" in {t for t, _ in edges})
    assert {"DELEGATED_TO", "MESSAGED"} <= set(journey["graph"]["neighborhood_types"])
    assert set(SUBS) <= set(journey["graph"]["neighborhood_peers"])


def test_tenant_isolation(journey):
    isolation = journey["isolation"]
    assert isolation["detail"] == 404 and isolation["payload"] == 404
    assert isolation["contacts"] == {"status": 200, "state": "missing"}
    assert isolation["run"] == {"status": 200, "state": "missing"}
    assert isolation["list"] == {"status": 200, "count": 0}


def test_a_caller_without_the_communication_permission_gets_no_communication_in_any_frame(journey):
    """Same tenant, readable frames, no ``agent_behavior``: no 360 surface reads or shows communication."""
    frames = journey["unauthorized_frames"]
    communication_slots = {"agent360": "communications", "execution360": "inputs_outputs",
                           "communications360": "message_inventory"}
    for name, frame in frames.items():
        assert frame["status"] == 200, name
        assert all(v["state"] == "suppressed" and v["evidenceIds"] == [] for v in frame["views"]), name
        assert frame["slots"][communication_slots[name]] != "available", name
    authorized = journey["frames"]["agent360:root"]
    assert any(v["state"] == "available" and v["evidenceIds"] for v in authorized["views"])


def test_erasure_removes_the_source_and_every_derivative(journey):
    erasure = journey["erasure"]
    assert erasure["before"] == {"observation": "available", "payload": 200}
    assert erasure["dsr_accepted"] is True
    assert erasure["detail_after"] == 404 and erasure["payload_after"] == 404
    assert erasure["interpretations_citing_after"] == 0 and erasure["bodies_after"] == 0
    assert erasure["others_intact"] == "available"


@pytest.mark.parametrize("surface", ["cli", "mcp_http"])
def test_access_kit_reads_the_same_metadata_and_never_a_body_or_a_write(journey, surface):
    kit = journey["access_kit"][surface]
    # A model the customer brings reads the same evidence the app shows.
    assert set(kit["status"].values()) == {200}, kit["status"]
    assert kit["contacts_same"] and kit["run_same"] and kit["detail_same"]
    assert set(journey["run"]["order"]) <= set(kit["list_ids"])
    assert kit["bodies"] == []
    # Bodies open only through the audited render route in the app; every write is refused.
    assert kit["refused"] == {name: [403, True] for name in (
        "payload", "render", "translate", "ingest", "analysis_run", "retention")}
    assert kit["write_stored"] is False


SAM_EVIDENCE = ["ac-sam-correct", "ac-sam-done", "ac-sam-select"]
PAT_EVIDENCE = ["ac-pat-ask", "ac-pat-correct", "ac-pat-select"]


def test_pats_run_changes_nothing_about_sams_result(journey):
    two = journey["two_people"]
    assert two["sam_shared"] == two["sam_alone"]
    [agent] = two["sam_shared"]["agents"]
    assert (agent["agent_ref"], agent["runtime_refs"], agent["decisions"]) == ("ac-helper", ["ac-helper-rt"], 1)
    assert two["sam_shared"]["agent_mediated_actions"] == 1
    assert (two["sam_shared"]["coupling"]["overrides"], two["sam_shared"]["coupling"]["approval_requests"]) == (1, 0)
    assert (two["pat"]["coupling"]["overrides"], two["pat"]["coupling"]["approval_requests"]) == (1, 1)


def test_the_two_runs_keep_their_own_decision_and_outcome(journey):
    decisions = journey["two_people"]["behavior"]["canonical"]["decisions"]
    assert {run: row["evidence"] for run, row in decisions.items()} == {
        "ac-run-sam": SAM_EVIDENCE, "ac-run-pat": PAT_EVIDENCE}
    assert decisions["ac-run-sam"]["overrides"] == [{
        "event_id": "ac-sam-correct", "outcome_state": "linked", "outcome_after": "agent_execution_succeeded",
        "outcome_evidence": ["ac-sam-done"]}]
    # Sam's success came next in time; it is still not Pat's outcome.
    assert decisions["ac-run-pat"]["overrides"] == [{
        "event_id": "ac-pat-correct", "outcome_state": "open", "outcome_after": None, "outcome_evidence": []}]


def test_behavior_is_the_same_from_the_api_the_access_kit_and_agent_360(journey):
    two = journey["two_people"]
    canonical = two["behavior"]["canonical"]
    assert canonical["basis"] == "tenant_admin_explicit_binding"
    assert two["behavior"]["cli"] == two["behavior"]["mcp_http"] == canonical
    assert two["behavior"]["runtime"]["decisions"] == canonical["decisions"]
    assert two["frame"]["decisions"] == {"ac-run-sam": SAM_EVIDENCE, "ac-run-pat": PAT_EVIDENCE}
    assert two["detail"] == {
        "None": {"state": "ambiguous", "evidence": [], "candidates": ["ac-run-pat", "ac-run-sam"]},
        "ac-run-sam": {"state": "available", "evidence": SAM_EVIDENCE, "candidates": []},
        "ac-run-pat": {"state": "available", "evidence": PAT_EVIDENCE, "candidates": []}}


def test_a_restricted_caller_learns_no_behavior_not_even_a_count(journey):
    restricted = journey["two_people"]["restricted"]
    for read in ("behavior", "principal"):
        assert restricted[read]["status"] == 403
        assert "ac-run-" not in restricted[read]["text"] and "agent_mediated_actions" not in restricted[read]["text"]
    assert restricted["frame"] == {"state": "suppressed", "decisions": {}, "names_a_decision": False}
    assert journey["two_people"]["frame"]["names_a_decision"] is True


def test_revoking_one_grant_ends_only_that_persons_authority(journey):
    two = journey["two_people"]
    assert two["allowed_before"] == {"sam": True, "pat": True}
    assert two["allowed_after"] == {"sam": False, "pat": True}
    assert two["pat_after_revoke"] == two["pat"]
    assert two["behavior_after_revoke"]["decisions"] == two["behavior"]["canonical"]["decisions"]
