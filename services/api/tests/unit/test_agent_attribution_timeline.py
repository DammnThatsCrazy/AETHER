"""WO-13 shared agent timeline: proven links, candidates and gaps side by side."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

import pytest

from actions.agent_attribution.timeline import (
    NEAR_IN_TIME_GAP,
    UNBOUND_AGENT_GAP,
    build_agent_timeline,
    wallet_ref,
)

T = "tenant-a"
PERSON = "person-1"
WALLET = "0xAbCdEf0000000000000000000000000000000001"


def _node(obs_id: str, role: str, at: str, *, kind: str = "record", family: str = "x",
          actors: Optional[list[str]] = None) -> dict[str, Any]:
    return {"observation_id": obs_id, "source_role": role, "provider": family, "kind": kind,
            "provider_family": family, "occurred_at": at, "actor_refs": actors or []}


def _link(vid: str, a: str, b: str, status: str, cls: str, key: str) -> dict[str, Any]:
    return {"verdict_id": vid, "from": a, "to": b, "status": status, "evidence_class": cls,
            "key_kind": key, "supporting_keys": [key], "reason": f"matched_{key}"}


def _grant(ref: str, grantor: str, **window: Any) -> dict[str, Any]:
    return {"delegation_id": ref, "grantor_entity_id": grantor, "starts_at": "2026-11-01T00:00:00Z",
            "created_at": "2026-11-01T00:00:00Z", **window}


class FakeReads:
    def __init__(self) -> None:
        self.agents = [{"agent_entity_id": "agent-claude", "attribution_class": "verified"},
                       {"agent_entity_id": "agent-grok", "attribution_class": "verified"},
                       {"agent_entity_id": "agent-unbound", "attribution_class": "verified"}]
        self.refs: dict[str, Optional[set[tuple[str, str]]]] = {
            "agent-claude": {("claude", "claude-src-1")}, "agent-grok": {("grok", "grok-src-1")},
            "agent-unbound": set()}
        self.tasks = [
            {"task_ref": "t-claude", "agent_ref": "claude-src-1", "agent_platform": "claude",
             "issued_at": "2026-12-01T10:00:00+00:00", "declared_principal_ref": PERSON},
            {"task_ref": "t-grok", "agent_ref": "grok-src-1", "agent_platform": "grok",
             "issued_at": "2026-12-01T11:00:00+00:00"},
            # Reported under a ref no binding names: must not attach to any agent.
            {"task_ref": "t-stray", "agent_ref": "someone-else", "agent_platform": "deepseek",
             "issued_at": "2026-12-01T12:00:00+00:00"},
        ]
        self.wallets: Optional[set[str]] = {WALLET}
        self.chains: dict[str, Optional[dict[str, Any]]] = {
            "t-claude": {
                "observations": [
                    _node("aether_mcp:task:t-claude", "agent_runtime", "2026-12-01T10:00:00+00:00",
                          kind="task_registered", family="aether_mcp"),
                    _node("claude:report:1", "agent_runtime", "2026-12-01T10:01:00+00:00", family="claude"),
                    _node("hl:fill:1", "system_of_record", "2026-12-01T10:02:00+00:00", family="hyperliquid",
                          actors=[f"wallet:{WALLET}"]),
                    _node("pm:fill:9", "system_of_record", "2026-12-01T10:03:00+00:00", family="polymarket",
                          actors=["wallet:0x9999999999999999999999999999999999999999"]),
                ],
                "proven_links": [
                    _link("v1", "claude:report:1", "aether_mcp:task:t-claude", "linked",
                          "DETERMINISTIC_BINDING", "aether_correlation_token"),
                    _link("v2", "claude:report:1", "hl:fill:1", "linked",
                          "DETERMINISTIC_BINDING", "aether_correlation_token"),
                    _link("v3", "pm:fill:9", "aether_mcp:task:t-claude", "linked",
                          "DETERMINISTIC_BINDING", "aether_correlation_token"),
                ],
                "unproven_links": [
                    _link("v4", "hl:fill:1", "hl:fill:2", "candidate", "TEMPORALLY_CORRELATED", "time_window"),
                    _link("v5", "pm:fill:9", "shop:order:3", "candidate", "TENANT_DECLARED",
                          "declared_object_ref"),
                ],
                "gaps": ["no authority record is linked: what the agent was allowed to do is unknown"],
                "truncated": False,
            },
            "t-grok": {
                "observations": [
                    _node("aether_mcp:task:t-grok", "agent_runtime", "2026-12-01T11:00:00+00:00",
                          kind="task_registered", family="aether_mcp"),
                    _node("grok:report:1", "agent_runtime", "2026-12-01T11:05:00+00:00", family="grok"),
                ],
                "proven_links": [_link("v6", "grok:report:1", "aether_mcp:task:t-grok", "linked",
                                       "DETERMINISTIC_BINDING", "aether_correlation_token")],
                "unproven_links": [], "gaps": [], "truncated": False,
            },
        }
        self.calls: list[tuple[str, Any]] = []
        self.grants: Optional[list[dict[str, Any]]] = [_grant("g-person", PERSON)]
        self.proven_tasks: dict[str, Optional[set[str]]] = {}

    async def agents_for_principal(self, tenant_id, principal, limit):
        assert tenant_id == T and principal == PERSON
        return list(self.agents), False

    async def source_refs_for_agent(self, tenant_id, agent):
        return self.refs.get(agent)

    async def tasks_for_agent_refs(self, tenant_id, refs, limit, *, mine=None, others=()):
        self.calls.append(("tasks", frozenset(refs)))
        return [t for t in self.tasks if t["agent_ref"] in refs and t.get("delegation_id") not in others], False

    async def grants_for_agent(self, tenant_id, refs):
        return self.grants

    async def chains_for_tasks(self, tenant_id, task_refs):
        self.calls += [("chain", ref) for ref in task_refs]
        return {ref: self.chains.get(ref) for ref in task_refs}

    async def tasks_proving_records(self, tenant_id, observation_ids):
        return {each: self.proven_tasks.get(each, set()) for each in observation_ids}

    async def proven_wallets(self, tenant_id, principal):
        return self.wallets


def _run(reads: FakeReads, **kw: Any) -> dict[str, Any]:
    return asyncio.run(build_agent_timeline(T, reads, **kw)).to_dict()


def _row(result: dict[str, Any], row_id: str) -> dict[str, Any]:
    return next(r for r in result["rows"] if r["row_id"] == row_id)


def test_person_timeline_shows_proven_reported_and_nearby_side_by_side() -> None:
    result = _run(FakeReads(), principal_entity_id=PERSON)
    ids = [r["row_id"] for r in result["rows"]]
    assert "task:t-claude" in ids and "task:t-grok" in ids
    assert "task:t-stray" not in ids  # unbound source ref never attaches
    # A Claude report corroborated by an independent venue fill.
    assert _row(result, "obs:claude:report:1")["link"] == "reported_corroborated"
    assert _row(result, "obs:hl:fill:1")["link"] == "proven"
    assert _row(result, "obs:hl:fill:1")["kind"] == "effect"
    # Grok has no telemetry feed: its own report stays a claim.
    assert _row(result, "obs:grok:report:1")["link"] == "reported_unverified"
    # Time-only join: listed beside the task, never as caused by it.
    nearby = _row(result, "verdict:v4")
    assert nearby["link"] == "near_in_time_not_linked" and nearby["gap"] == NEAR_IN_TIME_GAP
    assert _row(result, "verdict:v5")["link"] == "candidate"
    assert result["counts"]["near_in_time_not_linked"] == 1
    assert any(g["kind"] == "chain_role_missing" for g in result["gaps"])


def test_wallet_control_requires_a_signature_proof_bound_to_the_person() -> None:
    result = _run(FakeReads(), principal_entity_id=PERSON)
    hl = _row(result, "obs:hl:fill:1")["wallets"]
    pm = _row(result, "obs:pm:fill:9")["wallets"]
    assert hl == [{"wallet": wallet_ref(WALLET), "relationship": "controlled_by_person",
                   "basis": "active wallet-signature proof bound to the person"}]
    assert pm[0]["relationship"] == "used_in_task"


def test_unreadable_wallet_proofs_never_imply_control() -> None:
    reads = FakeReads()
    reads.wallets = None
    result = _run(reads, principal_entity_id=PERSON)
    assert _row(result, "obs:hl:fill:1")["wallets"][0]["relationship"] == "used_in_task"
    assert any(g["kind"] == "wallet_proofs_unreadable" for g in result["gaps"])


def test_agent_without_exact_binding_is_a_gap() -> None:
    result = _run(FakeReads(), principal_entity_id=PERSON)
    gap = next(g for g in result["gaps"] if g.get("agent_entity_id") == "agent-unbound")
    assert gap == {"kind": "agent_unbound", "agent_entity_id": "agent-unbound", "reason": UNBOUND_AGENT_GAP}


def test_unreadable_binding_is_reported_not_skipped_silently() -> None:
    reads = FakeReads()
    reads.refs["agent-grok"] = None
    result = _run(reads, principal_entity_id=PERSON)
    assert not any(r["agent_entity_id"] == "agent-grok" for r in result["rows"])
    assert {"kind": "agent_binding_unreadable", "agent_entity_id": "agent-grok"} in result["gaps"]


def test_agent_view_is_the_same_rows_filtered_to_one_agent() -> None:
    person = _run(FakeReads(), principal_entity_id=PERSON)
    agent = _run(FakeReads(), principal_entity_id=PERSON, agent_entity_id="agent-claude")
    assert agent["rows"] == [r for r in person["rows"] if r["agent_entity_id"] == "agent-claude"]


def test_agent_view_without_principal_shows_no_wallet_control() -> None:
    result = _run(FakeReads(), agent_entity_id="agent-claude")
    assert all(w["relationship"] == "used_in_task"
               for r in result["rows"] for w in r.get("wallets") or [])


def test_agent_outside_principal_lineage_is_a_gap() -> None:
    result = _run(FakeReads(), principal_entity_id=PERSON, agent_entity_id="agent-other")
    assert result["rows"] == []
    assert result["gaps"] == [{"kind": "agent_not_in_principal_lineage", "agent_entity_id": "agent-other"}]


def test_missing_chain_is_a_gap_and_truncation_propagates() -> None:
    reads = FakeReads()
    reads.chains["t-grok"] = None
    reads.chains["t-claude"]["truncated"] = True
    result = _run(reads, principal_entity_id=PERSON)
    assert {"kind": "task_chain_unavailable", "task_ref": "t-grok"} in result["gaps"]
    assert result["truncated"] is True


def test_temporally_correlated_proven_link_is_ignored_as_proof() -> None:
    reads = FakeReads()
    reads.chains["t-grok"]["observations"].append(
        _node("shop:order:7", "system_of_record", "2026-12-01T11:06:00+00:00", family="shopify"))
    reads.chains["t-grok"]["proven_links"].append(
        _link("v7", "grok:report:1", "shop:order:7", "linked", "TEMPORALLY_CORRELATED", "time_window"))
    result = _run(reads, principal_entity_id=PERSON)
    assert _row(result, "obs:grok:report:1")["link"] == "reported_unverified"
    assert "obs:shop:order:7" not in [r["row_id"] for r in result["rows"]]


def test_a_rejected_verdict_is_not_a_candidate() -> None:
    # Different tasks' tokens: the engine decided the records are unrelated.
    reads = FakeReads()
    reads.chains["t-grok"]["unproven_links"].append(
        _link("v8", "grok:report:1", "aether_mcp:task:t-claude", "rejected", "UNKNOWN", None))
    result = _run(reads, principal_entity_id=PERSON)
    assert "verdict:v8" not in [r["row_id"] for r in result["rows"]]


def test_a_record_proven_in_the_chain_is_not_also_near_in_time() -> None:
    reads = FakeReads()
    reads.chains["t-claude"]["unproven_links"].append(
        _link("v9", "claude:report:1", "hl:fill:1", "candidate", "TEMPORALLY_CORRELATED", "time_window"))
    result = _run(reads, principal_entity_id=PERSON)
    ids = [r["row_id"] for r in result["rows"]]
    assert "verdict:v9" not in ids and "obs:hl:fill:1" in ids


def test_an_unlinked_record_near_several_chain_records_is_listed_once() -> None:
    reads = FakeReads()
    reads.chains["t-claude"]["unproven_links"].append(
        _link("v10", "pm:fill:9", "hl:fill:2", "candidate", "TEMPORALLY_CORRELATED", "time_window"))
    result = _run(reads, principal_entity_id=PERSON)
    nearby = [r for r in result["rows"] if r.get("observation_id") == "hl:fill:2"]
    assert [r["row_id"] for r in nearby] == ["verdict:v4"]


def test_an_object_reference_candidate_outranks_an_earlier_time_only_match() -> None:
    reads = FakeReads()
    # hl:fill:2 is near in time to hl:fill:1 (v4, listed first) and also
    # matches a declared object reference from claude:report:1.
    reads.chains["t-claude"]["unproven_links"].append(
        _link("v11", "claude:report:1", "hl:fill:2", "candidate", "TENANT_DECLARED",
              "declared_object_ref"))
    result = _run(reads, principal_entity_id=PERSON)
    rows = [r for r in result["rows"] if r.get("observation_id") == "hl:fill:2"]
    assert [(r["row_id"], r["kind"]) for r in rows] == [("verdict:v11", "candidate_record")]


# --- One agent, two people ----------------------------------------------------

A, B = "person-a", "person-b"


def _shared_task(ref: str, **extra: Any) -> dict[str, Any]:
    return {"task_ref": ref, "agent_ref": "src", "agent_platform": "claude",
            "issued_at": "2026-12-01T10:00:00+00:00", **extra}


A_TASKS = {f"t-a-{n}" for n in range(100)}
B_TASKS = {f"t-b-{n}" for n in range(100)}
LOOSE_TASKS = {f"t-loose-{n}" for n in range(3)}


class SharedAgentReads(FakeReads):
    def __init__(self, *, with_b: bool = True) -> None:
        super().__init__()
        self.agents = [{"agent_entity_id": "agent-shared", "attribution_class": "verified"}]
        self.refs = {"agent-shared": {("claude", "src")}}
        self.grants = [_grant("g-a", A), _grant("g-b", B)]
        self.tasks = [_shared_task(t, delegation_id="g-a") for t in sorted(A_TASKS)]
        self.tasks += [_shared_task(t) for t in sorted(LOOSE_TASKS)]
        if with_b:
            self.tasks += [_shared_task(t, delegation_id="g-b") for t in sorted(B_TASKS)]
        self.chains = {t["task_ref"]: {"observations": [], "proven_links": [], "unproven_links": [],
                                       "gaps": [], "truncated": False} for t in self.tasks}

    async def agents_for_principal(self, tenant_id, principal, limit):
        return list(self.agents), False


def _refs(result: dict[str, Any]) -> set[str]:
    return {r["task_ref"] for r in result["rows"] if r["kind"] == "task"}


def test_two_people_sharing_an_agent_each_see_only_their_own_tasks() -> None:
    a = _run(SharedAgentReads(), principal_entity_id=A, max_tasks=500)
    b = _run(SharedAgentReads(), principal_entity_id=B, max_tasks=500)
    assert _refs(a) == A_TASKS and _refs(b) == B_TASKS
    assert a["unassigned_tasks"] == b["unassigned_tasks"] == 3
    assert a["gaps"] == [{"kind": "tasks_not_tied_to_one_person", "agent_entity_id": "agent-shared", "count": 3}]


def test_another_persons_tasks_never_change_my_timeline() -> None:
    alone = _run(SharedAgentReads(with_b=False), principal_entity_id=A)
    assert _run(SharedAgentReads(), principal_entity_id=A) == alone


def test_withheld_tasks_are_never_read_or_named() -> None:
    reads = SharedAgentReads()
    # A record of my task is also a weak candidate for another person's task.
    reads.chains["t-a-0"] = {
        "observations": [_node("claude:report:1", "agent_runtime", "2026-12-01T10:01:00+00:00")],
        "proven_links": [], "gaps": [], "truncated": False,
        "unproven_links": [_link("v1", "claude:report:1", "aether_mcp:task:t-b-0", "candidate",
                                 "TEMPORALLY_CORRELATED", "time_window")]}
    result = _run(reads, principal_entity_id=A)
    assert {ref for name, ref in reads.calls if name == "chain"} == A_TASKS
    shown = json.dumps(result)
    assert not [ref for ref in B_TASKS | LOOSE_TASKS if f"{ref}\"" in shown]


def test_the_agent_timeline_still_shows_every_task() -> None:
    result = _run(SharedAgentReads(), agent_entity_id="agent-shared", max_tasks=500)
    assert _refs(result) == A_TASKS | B_TASKS | LOOSE_TASKS
    assert result["unassigned_tasks"] == 0


def test_an_agent_with_only_someone_elses_tasks_looks_unused() -> None:
    reads = SharedAgentReads()
    reads.tasks = [_shared_task("t-b-0", agent_platform="x", agent_ref="agent-shared", delegation_id="g-b")]
    reads.refs = {"agent-shared": set()}
    shown = _run(reads, principal_entity_id=A)
    reads.tasks = []
    assert shown == _run(reads, principal_entity_id=A)


def test_unreadable_grants_leave_the_timeline_incomplete() -> None:
    reads = SharedAgentReads()
    reads.grants = None
    result = _content(reads, principal_entity_id=A)
    assert _refs(result) == set() and result["state"] == "degraded"
    assert {"kind": "agent_grants_unreadable", "agent_entity_id": "agent-shared"} in result["gaps"]


def test_each_row_says_what_ties_it_to_the_person() -> None:
    def basis(grant: dict[str, Any], **task: Any) -> set[Any]:
        reads = SharedAgentReads()
        reads.grants, reads.tasks = [grant], [_shared_task("t-a-0", **task)]
        reads.chains["t-a-0"]["observations"] = [
            _node("claude:report:1", "agent_runtime", "2026-12-01T10:01:00+00:00")]
        rows = _run(reads, principal_entity_id=A)["rows"]
        assert len(rows) == 2
        return {r["principal_basis"] for r in rows}

    mine = _grant("g-a", A, made_by_grantor=True)
    assert basis(mine, delegation_id="g-a") == {"cited_grant_made_by_person"}
    # Anyone who can write grants can name any grantor, so this is weaker.
    assert basis(_grant("g-a", A, made_by_grantor=False), delegation_id="g-a") == {
        "cited_grant_recorded_by_another"}
    assert basis(mine) == {"only_person_with_a_grant"}
    # An agent's own timeline makes no claim about whose task it was.
    agent_rows = _run(SharedAgentReads(), agent_entity_id="agent-shared")["rows"]
    assert not any("principal_basis" in r for r in agent_rows)


def test_a_grant_from_my_own_agent_does_not_look_like_another_person() -> None:
    # A's orchestrator hands work to its helper; the grantor is an agent.
    reads = SharedAgentReads()
    reads.agents.append({"agent_entity_id": "agent-orch", "attribution_class": "verified"})
    reads.refs["agent-orch"] = {("claude", "orch-src")}
    reads.grants = [_grant("g-orch", "agent-orch")]
    reads.tasks = [_shared_task("t-1", delegation_id="g-orch")]
    result = _run(reads, principal_entity_id=A)
    assert _refs(result) == set() and result["unassigned_tasks"] == 1


def test_a_shared_orchestrators_hand_off_is_not_proof_for_either_person() -> None:
    # The orchestrator works for A and B, so its grant to the helper may be B's work.
    reads = SharedAgentReads()
    reads.agents.append({"agent_entity_id": "agent-orch", "attribution_class": "verified"})
    reads.refs["agent-orch"] = {("claude", "orch-src")}
    reads.grants = [_grant("g-orch", "agent-orch"), _grant("g-a", A)]
    reads.tasks = [_shared_task("t-1")]
    full = _run(reads, principal_entity_id=A)
    assert _refs(full) == set() and full["unassigned_tasks"] == 1
    # Filtering to one agent must not change whose task it is.
    filtered = _run(reads, principal_entity_id=A, agent_entity_id="agent-shared")
    assert _refs(filtered) == set() and filtered["unassigned_tasks"] == 1


def test_a_record_proven_for_someone_elses_task_is_not_shown_as_nearby() -> None:
    def run(owners: Optional[set[str]]) -> dict[str, Any]:
        reads = SharedAgentReads()
        reads.tasks = [_shared_task("t-a-0", delegation_id="g-a"), _shared_task("t-a-1", delegation_id="g-a"),
                       _shared_task("t-b-0", delegation_id="g-b")]
        reads.chains["t-a-0"] = {
            "observations": [_node("claude:report:1", "agent_runtime", "2026-12-01T10:01:00+00:00")],
            "proven_links": [], "gaps": [], "truncated": False,
            "unproven_links": [_link("v1", "claude:report:1", "shop:order:777", "candidate",
                                     "TEMPORALLY_CORRELATED", "time_window")]}
        reads.proven_tasks = {"shop:order:777": owners}
        return _run(reads, principal_entity_id=A)

    assert "777" in json.dumps(run(set())) and "777" in json.dumps(run({"t-a-1"}))
    hidden = run({"t-b-0"})
    assert "777" not in json.dumps(hidden) and hidden["truncated"] is False
    # Not knowing whose record it is leaves it out, and says the answer is partial.
    unknown = run(None)
    assert "777" not in json.dumps(unknown) and unknown["truncated"] is True


def test_a_shared_record_does_not_bring_in_the_other_persons_work() -> None:
    # Both people's tasks touched order 7, so one chain reaches both.
    reads = SharedAgentReads()
    reads.tasks = [_shared_task("t-a-0", delegation_id="g-a"), _shared_task("t-b-0", delegation_id="g-b")]
    at = "2026-12-01T10:01:00+00:00"
    token, ref = ("DETERMINISTIC_BINDING", "aether_correlation_token"), ("DETERMINISTIC_BINDING", "object_ref")
    reads.chains["t-a-0"] = {
        "observations": [_node("aether_mcp:task:t-a-0", "agent_runtime", at, kind="task_registered"),
                         _node("call:a", "tool_bridge", at), _node("shop:order:7", "system_of_record", at),
                         _node("call:b", "tool_bridge", at), _node("stripe:pay:b", "system_of_record", at),
                         _node("aether_mcp:task:t-b-0", "agent_runtime", at, kind="task_registered")],
        "proven_links": [_link("v1", "call:a", "aether_mcp:task:t-a-0", "linked", *token),
                         _link("v2", "call:a", "shop:order:7", "linked", *ref),
                         _link("v3", "call:b", "shop:order:7", "linked", *ref),
                         _link("v4", "call:b", "aether_mcp:task:t-b-0", "linked", *token),
                         _link("v5", "call:b", "stripe:pay:b", "linked", *ref)],
        "unproven_links": [_link("v6", "call:b", "shop:order:8", "candidate", "TENANT_DECLARED",
                                 "declared_object_ref")],
        "gaps": [], "truncated": False}
    shown = _run(reads, principal_entity_id=A)
    assert {r.get("observation_id") for r in shown["rows"]} == {None, "call:a", "shop:order:7"}
    # The agent's own page still shows the whole chain.
    agent = _run(reads, agent_entity_id="agent-shared")
    assert "stripe:pay:b" in {r.get("observation_id") for r in agent["rows"]}


def test_subject_is_required() -> None:
    with pytest.raises(ValueError):
        asyncio.run(build_agent_timeline(T, FakeReads()))


def test_wallet_ref_normalises_hex_case_only() -> None:
    assert wallet_ref("0xABC") == "wallet:0xabc"
    assert wallet_ref("wallet:So1anaBase58") == "wallet:So1anaBase58"


# ── production read adapter ────────────────────────────────────────────────

from types import SimpleNamespace  # noqa: E402

from actions.agent_attribution.reads import GovernedTimelineReads  # noqa: E402


class _Repo:
    def __init__(self, rows: list[dict[str, Any]], fail: bool = False) -> None:
        self.rows, self.fail, self.seen = rows, fail, []

    async def find_many(self, filters: dict[str, Any], limit: int) -> list[dict[str, Any]]:
        self.seen.append(filters)
        if self.fail:
            raise RuntimeError("down")
        return [r for r in self.rows if all(r.get(k) == v for k, v in filters.items())][:limit]


class _Links:
    def __init__(self, links: list[Any], fail: bool = False) -> None:
        self.links, self.fail = links, fail

    async def list_links(self, tenant_id: str, *, subject_id: str, active_only: bool) -> list[Any]:
        if self.fail:
            raise RuntimeError("down")
        return [link for link in self.links if link.subject_id == subject_id]


def _link_row(account: str, method: str, *, subject: str = PERSON, proof: Optional[str] = "ev-1") -> Any:
    return SimpleNamespace(tenant_id=T, subject_id=subject, account_ref=account,
                           method=SimpleNamespace(value=method), proof_evidence_id=proof,
                           status=SimpleNamespace(value="active"), chain_namespace=None)


def _proof_row(account: str, subject: str = PERSON, *, status: str = "active",
               namespace: str = "", bound: Optional[str] = None) -> dict:
    """A wallet_ownership_verified evidence row as the challenge flow writes it."""
    from identity.identity.hashing import encrypt_wallet_subject_binding, hash_wallet

    return {"tenant_id": T, "evidence_type": "wallet_ownership_verified", "status": status,
            "identity_namespace": namespace, "identifier_hash": hash_wallet(account),
            "subject_hint_ciphertext": encrypt_wallet_subject_binding(bound or subject, T)}


def test_adapter_binds_only_active_tenant_admin_refs() -> None:
    bindings = _Repo([
        {"tenant_id": T, "canonical_agent_entity_id": "a1", "status": "active",
         "binding_authority": "tenant_admin_explicit", "source_agent_ref": "src-1",
         "source_namespace": "Anthropic"},
        {"tenant_id": T, "canonical_agent_entity_id": "a1", "status": "active",
         "binding_authority": "tenant_admin_explicit", "source_agent_ref": "src-4"},
        {"tenant_id": T, "canonical_agent_entity_id": "a1", "status": "active",
         "binding_authority": "reviewer_continuity", "source_agent_ref": "src-2"},
        {"tenant_id": T, "canonical_agent_entity_id": "a1", "status": "revoked",
         "binding_authority": "tenant_admin_explicit", "source_agent_ref": "src-3"},
    ])
    reads = GovernedTimelineReads(bindings=bindings)
    assert asyncio.run(reads.source_refs_for_agent(T, "a1")) == {("anthropic", "src-1")}
    assert asyncio.run(GovernedTimelineReads(bindings=_Repo([], fail=True)).source_refs_for_agent(T, "a1")) is None


def test_adapter_says_which_tasks_prove_a_record() -> None:
    class Chains:
        def __init__(self, chain: Any) -> None:
            self.chain = chain

        async def chains_for_observations(self, tenant_id: str, observation_ids: list[str]) -> Any:
            return dict.fromkeys(observation_ids, self.chain)

    def read(chain: Any) -> Any:
        return asyncio.run(GovernedTimelineReads(correlation=Chains(chain)).tasks_proving_records(T, ["o-1"]))["o-1"]

    nodes = [_node("o-1", "system_of_record", "x"),
             _node("aether_mcp:task:t-9", "agent_runtime", "x", kind="task_registered")]
    assert read({"observations": nodes, "truncated": False}) == {"t-9"}
    assert read({"observations": nodes[:1], "truncated": False}) == set()
    assert read({"observations": nodes[:1], "truncated": True}) is None
    assert read(None) is None


class _Grants:
    def __init__(self, rows: list[dict[str, Any]], fail: bool = False) -> None:
        self.rows, self.fail = rows, fail

    async def history_for(self, grantee: str, tenant_id: str) -> list[dict[str, Any]]:
        if self.fail:
            raise RuntimeError("down")
        return [r for r in self.rows
                if r["grantee_entity_id"] == grantee and r["tenant_id"] == tenant_id]


def test_adapter_reads_every_grant_made_to_the_agent_or_says_it_could_not() -> None:
    def row(ref: str, grantee: str, tenant: str = T) -> dict[str, Any]:
        return {**_grant(ref, A), "grantee_entity_id": grantee, "tenant_id": tenant}

    def read(rows: list[dict[str, Any]], **kw: Any) -> Any:
        return asyncio.run(GovernedTimelineReads(grants=_Grants(rows, **kw)).grants_for_agent(T, {"a1", "src"}))

    rows = [row("g1", "a1"), row("g2", "src"), row("g3", "other"), row("g4", "a1", "tenant-b")]
    assert {g["delegation_id"] for g in read(rows)} == {"g1", "g2"}
    by_person = {**row("g5", "a1"), "asserted_by_entity_id": A}
    by_admin = {**row("g6", "a1"), "asserted_by_entity_id": "admin-1"}
    assert {g["delegation_id"]: g["made_by_grantor"] for g in read([by_person, by_admin, row("g1", "a1")])} == {
        "g5": True, "g6": False, "g1": False}
    # history_for reads every page, so a long history is complete and never "unreadable".
    for count in (199, 200, 201):
        assert len(read([row(f"g{n}", "a1") for n in range(count)])) == count
    assert read(rows, fail=True) is None


def test_adapter_wallet_control_needs_signature_method_and_evidence() -> None:
    links = _Links([
        _link_row("0xAAA", "wallet_proof"),
        _link_row("0xBBB", "credential"),
        _link_row("0xCCC", "wallet_proof", proof=None),
        _link_row("0xDDD", "wallet_proof", subject="someone-else"),
    ])
    reads = GovernedTimelineReads(links=links, identity=_Identity(),
                                  evidence=_Evidence({"ev-1": _proof_row("0xAAA")}))
    assert asyncio.run(reads.proven_wallets(T, PERSON)) == {"wallet:0xaaa"}
    failing = GovernedTimelineReads(links=_Links([], fail=True), identity=_Identity(), evidence=_Evidence({}))
    assert asyncio.run(failing.proven_wallets(T, PERSON)) is None


class _Identity:
    """Source identities plus anonymous-id aliases keyed by the scoped raw value."""

    def __init__(self, sources: Optional[list[dict]] = None,
                 aliases: Optional[dict[str, list[dict]]] = None, fail: bool = False) -> None:
        self.sources, self.fail = sources or [], fail
        self.aliases = {_anon_hash(k): v for k, v in (aliases or {}).items()}
        self._source_identities = self

    async def find_many(self, *, filters: dict, limit: int) -> list[dict]:
        if self.fail:
            raise RuntimeError("identity down")
        return [r for r in self.sources if all(r.get(k) == v for k, v in filters.items())][:limit]

    async def find_aliases_by_signal(self, tenant_id: str, alias_type: Any, alias_hash: str) -> list[dict]:
        return list(self.aliases.get(alias_hash, []))


class _Evidence:
    def __init__(self, rows: dict[str, dict]) -> None:
        self.rows = rows

    async def get_for_tenant(self, tenant_id: str, evidence_id: str) -> Optional[dict]:
        row = self.rows.get(evidence_id)
        return row if row and row.get("tenant_id") == tenant_id else None


def _anon_hash(scoped: str) -> str:
    from identity.identity.models import IdentitySignalType
    from identity.identity.resolver import _hash_signal

    return _hash_signal(IdentitySignalType.ANONYMOUS_ID, scoped, T)[0]


NS = "site:app-1"


def _anon_case(*, tier: str = "deterministic", owners: tuple[str, ...] = (PERSON,),
               proof_ns: str = NS, evidence_status: str = "active") -> GovernedTimelineReads:
    sources = [{"tenant_id": T, "canonical_entity_id": PERSON, "anonymous_id": "anon-x",
                "source_namespace": NS}]
    aliases = {f"{NS}:anon-x": [{"tenant_id": T, "canonical_entity_id": o, "confidence_tier": tier}
                                for o in owners]}
    evidence = _Evidence({"ev-anon": _proof_row("0xEEE", "anon-x", status=evidence_status,
                                                namespace=proof_ns)})
    links = _Links([_link_row("0xEEE", "wallet_proof", subject="anon-x", proof="ev-anon")])
    return GovernedTimelineReads(links=links, identity=_Identity(sources, aliases), evidence=evidence)


def test_adapter_wallet_proof_under_deterministically_bound_anonymous_id_is_control() -> None:
    assert asyncio.run(_anon_case().proven_wallets(T, PERSON)) == {"wallet:0xeee"}


def test_adapter_wallet_proof_under_probabilistic_anonymous_alias_is_not_control() -> None:
    assert asyncio.run(_anon_case(tier="probable").proven_wallets(T, PERSON)) == set()


def test_adapter_wallet_proof_under_shared_anonymous_id_is_not_control() -> None:
    assert asyncio.run(_anon_case(owners=(PERSON, "someone-else")).proven_wallets(T, PERSON)) == set()


def test_adapter_wallet_proof_from_another_namespace_is_not_control() -> None:
    # The same raw anonymous id signed in another app is a different subject.
    assert asyncio.run(_anon_case(proof_ns="site:app-2").proven_wallets(T, PERSON)) == set()
    assert asyncio.run(_anon_case(evidence_status="revoked").proven_wallets(T, PERSON)) == set()


@pytest.mark.parametrize("row", [
    _proof_row("0xAAA", status="revoked"),       # proof revoked, link row still active
    _proof_row("0xAAA", status="expired"),
    {**_proof_row("0xAAA"), "expires_at": "2000-01-01T00:00:00+00:00"},  # stored active, but expired
    {**_proof_row("0xAAA"), "expires_at": "not-a-date"},                 # malformed expiry fails closed
    _proof_row("0xFFF"),                         # proof is for another address
    _proof_row("0xAAA", bound="someone-else"),   # proof bound to another subject
    {"tenant_id": T, "evidence_type": "email_verified", "status": "active"},
])
def test_adapter_wallet_control_rechecks_the_proof_on_every_read(row: dict) -> None:
    # The correlation binding's own rule: an active link alone is not control.
    reads = GovernedTimelineReads(links=_Links([_link_row("0xAAA", "wallet_proof")]),
                                  identity=_Identity(), evidence=_Evidence({"ev-1": row}))
    assert asyncio.run(reads.proven_wallets(T, PERSON)) == set()


def test_adapter_too_many_source_identities_makes_wallet_control_unknown() -> None:
    from actions.agent_attribution.reads import ANONYMOUS_SUBJECT_SCAN_LIMIT

    sources = [{"tenant_id": T, "canonical_entity_id": PERSON, "anonymous_id": f"anon-{i}",
                "source_namespace": NS} for i in range(ANONYMOUS_SUBJECT_SCAN_LIMIT + 1)]
    reads = GovernedTimelineReads(links=_Links([_link_row("0xAAA", "wallet_proof")]),
                                  identity=_Identity(sources),
                                  evidence=_Evidence({"ev-1": _proof_row("0xAAA")}))
    assert asyncio.run(reads.proven_wallets(T, PERSON)) is None


def test_adapter_unreadable_identity_makes_wallet_control_unknown() -> None:
    reads = GovernedTimelineReads(links=_Links([_link_row("0xAAA", "wallet_proof")]),
                                  identity=_Identity(fail=True), evidence=_Evidence({}))
    assert asyncio.run(reads.proven_wallets(T, PERSON)) is None


def test_adapter_task_lookup_is_tenant_scoped_and_reports_truncation() -> None:
    from actions.agent_correlation.repository import CorrelationTaskRepository

    tasks = CorrelationTaskRepository()
    tasks._store = {f"r{i}": {"id": f"r{i}", "tenant_id": tenant, "agent_ref": "src-1", "task_ref": f"t{i}", "created_at": f"2026-12-0{i}"}
                    for i, tenant in enumerate([T, T, T, T, "other"], start=1)}
    reads = GovernedTimelineReads(tasks=tasks)
    rows, truncated = asyncio.run(reads.tasks_for_agent_refs(T, {"src-1"}, 3))
    assert truncated is True and [r["task_ref"] for r in rows] == ["t4", "t3", "t2"]
    assert asyncio.run(reads.tasks_for_agent_refs(T, {"src-1"}, 4))[1] is False


def test_adapter_unavailable_chain_is_none() -> None:
    class _Boom:
        async def chains_for_tasks(self, tenant_id: str, task_refs: list[str]) -> Any:
            raise RuntimeError("down")

    assert asyncio.run(GovernedTimelineReads(correlation=_Boom()).chains_for_tasks(T, ["t1"])) == {"t1": None}


def test_a_reused_source_ref_joins_only_under_its_bound_namespace() -> None:
    """Claude's agent-1 and Grok's agent-1 are different agents."""
    reads = FakeReads()
    reads.agents = [{"agent_entity_id": "agent-claude", "attribution_class": "verified"}]
    reads.refs = {"agent-claude": {("claude", "agent-1")}}
    reads.tasks = [
        {"task_ref": "t-claude", "agent_ref": "agent-1", "agent_platform": "claude",
         "issued_at": "2026-12-01T10:00:00+00:00"},
        {"task_ref": "t-grok", "agent_ref": "agent-1", "agent_platform": "grok",
         "issued_at": "2026-12-01T11:00:00+00:00"},
    ]
    result = _run(reads, principal_entity_id=PERSON)
    task_rows = {r["row_id"] for r in result["rows"] if r["kind"] == "task"}
    assert task_rows == {"task:t-claude"}


# --- shared section content (Profile 360 and Agent 360) --------------------


def _content(reads: FakeReads, **kw: Any) -> dict[str, Any]:
    from actions.agent_attribution.timeline import timeline_section_content

    return timeline_section_content(asyncio.run(build_agent_timeline(T, reads, **kw)))


def test_section_content_is_available_with_rows_and_honest_gaps() -> None:
    content = _content(FakeReads(), principal_entity_id=PERSON)
    assert content["state"] == "available"  # agent_unbound is an answer, not a failed read


def test_section_content_is_degraded_when_a_read_failed() -> None:
    reads = FakeReads()
    reads.wallets = None
    assert _content(reads, principal_entity_id=PERSON)["state"] == "degraded"
    reads = FakeReads()
    reads.chains["t-grok"] = None
    assert _content(reads, principal_entity_id=PERSON)["state"] == "degraded"


def test_section_content_is_empty_only_when_every_read_found_nothing() -> None:
    reads = FakeReads()
    reads.agents = []
    assert _content(reads, principal_entity_id=PERSON)["state"] == "empty"


def test_a_failed_timeline_read_is_unknown_not_empty() -> None:
    from actions.agent_attribution.reads import read_attribution_timeline

    class Broken(FakeReads):
        async def agents_for_principal(self, tenant_id, principal, limit):
            raise RuntimeError("lineage down")

    content = asyncio.run(read_attribution_timeline(T, principal_entity_id=PERSON, reads=Broken()))
    assert content == {"state": "unknown", "reason": "agent timeline could not be read: RuntimeError"}


# --- Agent 360 gates ---------------------------------------------------------


def _agent360_attribution(monkeypatch, *, telemetry: bool = True, authorized: bool = True,
                          canonical: Optional[str] = "agent-claude", time_range: Any = None):
    import dataclasses
    from types import SimpleNamespace

    from actions.agent.agent360_provider import Agent360Provider
    from config.settings import settings

    monkeypatch.setattr(settings, "external_agent_telemetry", dataclasses.replace(
        settings.external_agent_telemetry, enabled=telemetry, registry_enabled=telemetry))
    subject = SimpleNamespace(kind="agent", id="claude-src-1")
    auth = SimpleNamespace(capabilityKey="agent_behavior", policyState="allowed", tenantId=T,
                           targetProjectionId="agent360", sourceSubject=subject,
                           sourceSlotId="actor_attribution")
    request = SimpleNamespace(subject=subject, timeRange=time_range, asOf=None)
    context = SimpleNamespace(experience360ReadAuthorizations=[auth] if authorized else [], asOf=None)
    provider = Agent360Provider(source=object(), attribution_timeline_reads=FakeReads())
    return asyncio.run(provider._attribution_timeline(request, context, T, canonical))


def test_agent360_serves_the_shared_timeline_filtered_to_its_agent(monkeypatch) -> None:
    content = _agent360_attribution(monkeypatch)
    assert content["state"] == "available"
    assert content["agent_entity_id"] == "agent-claude"
    assert {row["agent_entity_id"] for row in content["rows"]} == {"agent-claude"}


@pytest.mark.parametrize("kwargs, state", [
    ({"telemetry": False}, "not_applicable"),
    ({"authorized": False}, "suppressed"),
    ({"canonical": None}, "unknown"),
    ({"time_range": object()}, "unknown"),
])
def test_agent360_timeline_gates(monkeypatch, kwargs, state) -> None:
    assert _agent360_attribution(monkeypatch, **kwargs)["state"] == state


# --- The timeline as its own 360 section --------------------------------------


def _subject(kind: str = "agent", id_: str = "claude-src-1"):
    from shared.intelligence_projections import ProjectionSubject

    return ProjectionSubject(kind=kind, id=id_)


def test_the_section_cites_only_proven_rows_and_claims_its_slot() -> None:
    from actions.agent_attribution.section import agent_timeline_section

    content = _content(FakeReads(), principal_entity_id=PERSON)
    section, claims = agent_timeline_section(content, _subject(), "actor_attribution")
    proven = {r.get("observation_id") or r.get("task_ref")
              for r in content["rows"] if r.get("link") == "proven"}
    assert proven
    assert section.id == "agent_timeline" and section.state == content["state"]
    assert {ref["id"] for ref in section.content["evidence"]} == {
        f"agent_correlation:{ref}" for ref in proven}
    (claim,) = claims
    assert claim.kind == "agent_attribution_timeline"
    assert claim.domainSlotIds == ["actor_attribution"]


@pytest.mark.parametrize("state", ["suppressed", "unknown", "not_applicable", "bogus"])
def test_a_section_that_is_not_served_cites_nothing(state) -> None:
    from actions.agent_attribution.section import agent_timeline_section

    section, claims = agent_timeline_section(
        {"state": state, "reason": "gated", "rows": [{"link": "proven", "task_ref": "t-1"}]},
        _subject(), "actor_attribution")
    assert section.state == (state if state != "bogus" else "unknown")
    assert section.content["evidence"] == [] and claims == []


class _BusySharedAgent(FakeReads):
    """An agent that did ``others`` newer tasks for somebody else and ``mine`` older ones for this person."""

    def __init__(self, mine: int, others: int) -> None:
        super().__init__()
        self.agents = self.agents[:1]
        [(platform, ref)] = self.refs[self.agents[0]["agent_entity_id"]]
        self.grants = [_grant("g-person", PERSON), _grant("g-other", "somebody-else")]
        self.tasks = [{"task_ref": f"{who}-{i:04d}", "agent_ref": ref, "agent_platform": platform,
                       "delegation_id": grant, "issued_at": f"2026-12-{day:02d}T{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}+00:00"}
                      for who, grant, day, n in (("mine", "g-person", 2, mine), ("other", "g-other", 3, others)) for i in range(n)]
        self.chains = {}

    async def tasks_for_agent_refs(self, tenant_id, refs, limit, *, mine=None, others=()):
        rows = sorted((t for t in self.tasks if t["agent_ref"] in refs and t["delegation_id"] not in others),
                      key=lambda t: t["issued_at"], reverse=True)
        return rows[:limit], len(rows) > limit


def _shown(result: dict[str, Any]) -> list[str]:
    return [r["task_ref"] for r in result["rows"] if r["kind"] == "task"]


def test_other_peoples_newer_work_does_not_push_a_persons_tasks_off_their_timeline() -> None:
    result = _run(_BusySharedAgent(mine=100, others=1500), principal_entity_id=PERSON)
    assert len(_shown(result)) == 100 and result["truncated"] is False
    assert "other-" not in json.dumps(result) and "1500" not in json.dumps(result)


def test_a_person_with_more_tasks_than_fit_sees_the_newest_and_is_told() -> None:
    result = _run(_BusySharedAgent(mine=205, others=0), principal_entity_id=PERSON)
    assert _shown(result) == [f"mine-{i:04d}" for i in range(5, 205)] and result["truncated"] is True


def test_more_tasks_than_can_be_searched_is_said(monkeypatch) -> None:
    from actions.agent_attribution import timeline

    monkeypatch.setattr(timeline, "MAX_TASKS_SEARCHED", 300)
    result = _run(_BusySharedAgent(mine=400, others=10), principal_entity_id=PERSON)
    assert len(_shown(result)) == timeline.MAX_TASKS and result["truncated"] is True
    result = _run(_BusySharedAgent(mine=10, others=400), principal_entity_id=PERSON)
    assert len(_shown(result)) == 10 and result["truncated"] is False
