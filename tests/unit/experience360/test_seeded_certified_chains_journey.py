"""CI check for the seeded WO-13 certified chains (decision 6), through public routes.

One person, two agents, three chains:

* Claude → wallet → Hyperliquid and Claude → wallet → Polymarket: the person
  signs a wallet challenge and links the wallet to both venues, so each venue
  fill joins the Claude tool call naming its transaction as a deterministic
  binding, and the person's timeline shows the wallet as controlled by them;
* shopping agent → Shopify / Stripe: the order and the payment carry the task's
  correlation token.

Records of one agent never become proven links of the other, a rejected verdict
is never shown as a candidate, and the agent-only view never claims control of
the wallet.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CLAUDE, SHOPPER = "cc-claude-trader", "cc-shopping-agent"
PERSON = "cc-person-1"
PROOF_CLASSES = {"DETERMINISTIC_BINDING", "CRYPTOGRAPHICALLY_ATTESTED"}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_certified_chains_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(f"certified chains journey produced no result\nexit={completed.returncode}\n"
                f"stdout tail:\n{completed.stdout[-3000:]}\nstderr tail:\n{completed.stderr[-3000:]}")


def _links(journey: dict, provider: str) -> dict[str, dict]:
    (observation,) = journey["observations"][provider]["observations"]
    return {link["other_observation_id"]: link for link in observation["links"]}


def _effects(timeline: dict) -> dict[str, dict]:
    return {row["provider_family"]: row for row in timeline["rows"]
            if row["kind"] == "effect" and row["link"] == "proven"}


def test_every_step_is_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["agent_batch"] == 13  # 1 identify, 3 + 3 agent events, 6 failed calls


def test_the_wallet_proof_links_the_wallet_to_both_venues(journey):
    assert journey["wallet_proof"]["status"] == "verified"
    for venue in ("hyperliquid", "polymarket"):
        link = journey["links"][venue]
        assert (link["method"], link["status"], link["account_ref"]) == ("wallet_proof", "active", journey["wallet"])
        assert {"provider_family": venue, "source_account_realm": "live", "verified": True,
                "binding_source": "wallet_proof"} in journey["bindings"]


@pytest.mark.parametrize("provider,call", [("hyperliquid", "cc-call-hl-1"), ("polymarket", "cc-call-pm-1")])
def test_each_venue_fill_joins_the_claude_call_naming_its_transaction(journey, provider, call):
    link = _links(journey, provider)[f"aether_mcp:tool_call:anthropic_claude:{call}"]
    assert (link["key_kind"], link["evidence_class"], link["status"]) == (
        "shared_object_ref", "DETERMINISTIC_BINDING", "linked")


@pytest.mark.parametrize("provider", ["shopify", "stripe"])
def test_the_order_and_payment_join_the_shopping_task_by_token(journey, provider):
    links = _links(journey, provider)
    task = links[f"aether_mcp:task:{journey['tasks']['shopper']}"]
    assert (task["key_kind"], task["evidence_class"], task["status"]) == (
        "aether_correlation_token", "DETERMINISTIC_BINDING", "linked")
    # The other agent's records carry another token: rejected, never linked.
    assert all(link["status"] != "linked" for other, link in links.items() if "anthropic_claude" in other)


def test_each_chain_holds_only_its_own_proven_records(journey):
    claude = journey["chains"]["claude"]
    shopper = journey["chains"]["shopper"]
    assert {"hyperliquid", "polymarket"} <= {o["provider"] for o in claude["observations"]}
    assert not {"shopify", "stripe"} & {o["provider"] for o in claude["observations"]}
    assert {"shopify", "stripe"} <= {o["provider"] for o in shopper["observations"]}
    assert not {"hyperliquid", "polymarket"} & {o["provider"] for o in shopper["observations"]}
    for chain in (claude, shopper):
        assert chain["proven_links"] and all(l["evidence_class"] in PROOF_CLASSES for l in chain["proven_links"])


def test_the_person_timeline_shows_all_three_chains_centred_on_the_person(journey):
    timeline = journey["timeline"]["person"]
    effects = _effects(timeline)
    assert {"hyperliquid", "polymarket", "shopify", "stripe"} <= set(effects)
    for venue in ("hyperliquid", "polymarket"):
        assert effects[venue]["agent_entity_id"] == CLAUDE
        assert effects[venue]["wallets"] == [{
            "wallet": f"wallet:{journey['wallet']}", "relationship": "controlled_by_person",
            "basis": "active wallet-signature proof bound to the person"}]
    for provider in ("shopify", "stripe"):
        assert effects[provider]["agent_entity_id"] == SHOPPER
    tasks = {row["agent_entity_id"] for row in timeline["rows"] if row["kind"] == "task"}
    assert tasks == {CLAUDE, SHOPPER}
    # The tenant's server recorded these grants for the person, and it shows.
    assert {row["principal_basis"] for row in timeline["rows"]} == {"cited_grant_recorded_by_another"}
    assert timeline["unassigned_tasks"] == 0


def test_rejected_verdicts_and_duplicates_never_appear_as_rows(journey):
    for timeline in journey["timeline"].values():
        assert not [r for r in timeline["rows"] if r["link"] == "rejected"]
        nearby = [(r["task_ref"], r["observation_id"]) for r in timeline["rows"] if r["kind"] == "nearby_record"]
        assert len(nearby) == len(set(nearby))
        proven = {(r["task_ref"], r.get("observation_id")) for r in timeline["rows"] if r["link"] == "proven"}
        assert not proven & set(nearby)


def test_each_agent_view_is_its_own_rows_without_wallet_control(journey):
    claude = journey["timeline"][CLAUDE]
    shopper = journey["timeline"][SHOPPER]
    assert set(_effects(claude)) == {"hyperliquid", "polymarket"}
    assert set(_effects(shopper)) == {"shopify", "stripe"}
    for row in claude["rows"] + shopper["rows"]:
        for usage in row.get("wallets") or []:
            assert usage["relationship"] != "controlled_by_person"


def _slot(journey, frame: str, slot_id: str) -> dict:
    return next(s for s in journey["frames"][frame] if s["id"] == slot_id)


def test_the_person_and_agent_frames_are_served(journey):
    assert journey["profile_id"]
    assert set(journey["frames"]) == {f"profile360:{PERSON}",
                                      f"agent360:{CLAUDE}", f"agent360:{SHOPPER}"}


def test_the_person_frame_carries_the_timeline_of_every_agent(journey):
    slot = _slot(journey, f"profile360:{PERSON}", "agent_delegations")
    assert slot["state"] == "available"
    assert "profile360.agent_timeline" in slot["sections"]
    assert "agent_attribution_timeline" in slot["claimKinds"]
    (timeline,) = slot["agentTimeline"]
    assert timeline["agents"] == sorted([CLAUDE, SHOPPER])
    # Every proven row is cited, and only proven rows are.
    assert timeline["proven"] == timeline["evidence"] > 0


@pytest.mark.parametrize("agent", [CLAUDE, SHOPPER])
def test_each_agent_frame_carries_only_its_own_timeline(journey, agent):
    slot = _slot(journey, f"agent360:{agent}", "actor_attribution")
    assert slot["state"] in {"available", "degraded"}
    assert "agent360.agent_timeline" in slot["sections"]
    assert "agent_attribution_timeline" in slot["claimKinds"]
    (timeline,) = slot["agentTimeline"]
    assert timeline["agents"] == [agent]
    assert timeline["proven"] == timeline["evidence"] > 0


def test_asking_for_the_timeline_alone_returns_the_same_timeline(journey):
    full = _slot(journey, f"agent360:{CLAUDE}", "actor_attribution")
    (narrow,) = journey["narrow_frame"]
    assert narrow["id"] == "actor_attribution"
    assert narrow["agentTimeline"] == full["agentTimeline"]
    assert not [s for s in narrow["sections"] if "behavior" in s]


@pytest.mark.parametrize("agent", [CLAUDE, SHOPPER])
def test_each_agent_frame_reads_behavior_under_its_bound_runtime_ref(journey, agent):
    # Behavior facts are reported under the runtime ref; the canonical agent
    # reads them only through the tenant admin's exact binding (decision 1).
    slot = _slot(journey, f"agent360:{agent}", "agent_behavior")
    assert slot["state"] in {"available", "degraded"}
    assert "slot_evidence_missing" not in slot["reasonCodes"]
    assert {"agent360.behavior", "agent360.behavior_journey"} <= set(slot["sections"])


def test_the_runtime_risk_signal_reaches_the_canonical_agent_risk_summary(journey):
    slot = _slot(journey, f"agent360:{CLAUDE}", "risk_summary")
    assert "risk360.evidence" in slot["sections"]
    assert "risk_assessment" in slot["claimKinds"]
    # The agent has no observed capability installations; that unknown sibling
    # read no longer caps its risk, which is composed from its own read.
    assert slot["state"] == "available"
    assert "capability_access_profile_scope_unknown" not in slot["reasonCodes"]


def test_an_agent_without_risk_signals_asserts_no_findings(journey):
    slot = _slot(journey, f"agent360:{SHOPPER}", "risk_summary")
    assert "risk360.evidence" not in slot["sections"]
    assert "risk_assessment" not in slot["claimKinds"]
    # No assessment is never "no findings": the slot stays not available.
    assert slot["state"] != "available"


def test_the_finding_shows_evidence_and_hypotheses_without_a_verdict(journey):
    finding = journey["finding"]
    assert finding["state"] == "open" and finding["verdict"] is None
    # Agent communication (WO-15) is on with the staging flags, but no analysis
    # has run for this tenant: the finding says so rather than omit it.
    assert finding["source_completeness"] == {"lineage": "available", "risk_signals": "available",
                                              "timeline": "available", "agent_communication": "not_analysed"}
    labels = {(o["kind"], o["label"]) for o in finding["observations"]}
    # Claude's crosswalked low tool success is unusual; records near in time but
    # not linked are unexplained. Neither is called malicious.
    assert ("risk_signal", "unusual") in labels
    assert ("near_in_time_not_linked", "unexplained") in labels
    assert {label for _, label in labels} <= {"unusual", "unexplained"}
    for observation in finding["observations"]:
        assert observation["evidence_refs"]
        if observation["kind"] == "risk_signal":
            assert observation["agents"] == [CLAUDE]
    ids = {o["observation_id"] for o in finding["observations"]}
    assert finding["competing_hypotheses"]
    assert all(h["state"] == "open" and set(h["supporting_observations"]) <= ids
               for h in finding["competing_hypotheses"])
    assert {a["agent_entity_id"] for a in finding["actions"]} == {CLAUDE, SHOPPER}


def test_only_an_evidenced_named_review_concludes_and_observations_never_change(journey):
    assert journey["finding_review_without_evidence"] == 422
    reviewed = journey["finding_reviewed"]
    assert reviewed["review"]["conclusion"] == "needs_more_evidence"
    assert reviewed["review"]["reviewer"] and reviewed["review"]["observations_changed"] is False
    assert reviewed["observations"] == journey["finding"]["observations"] and reviewed["verdict"] is None
    assert [f["finding_id"] for f in journey["finding_listed"]["items"]] == [journey["finding"]["finding_id"]]


def test_a_brought_model_reads_the_graph_through_the_access_kit_and_never_writes(journey):
    kit = journey["access_kit"]
    assert kit["timeline"] == 200 and kit["timeline_rows"] > 0 and kit["findings"] == 200
    assert kit["open_finding"] == 403 and "ACCESS_KIT_CAPABILITY_UNAVAILABLE" in kit["open_finding_code"]
    assert kit["review"] == 403


def test_a_wallet_proved_under_the_identify_bound_anonymous_id_is_the_persons(journey):
    # The SDK identify bound cc-anon-1 to the person deterministically, so a
    # proof signed under it is control for the identity-resolved person; a
    # proof under an anonymous id that never resolved to them is not.
    result = journey["anonymous_wallet_proof"]
    assert result["proven_for_resolved_person"] is not None
    assert result["bound"] in result["proven_for_resolved_person"]
    assert result["stranger"] not in result["proven_for_resolved_person"]
