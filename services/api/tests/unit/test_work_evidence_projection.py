"""WO-17: work evidence in Agent 360 / Execution 360 — exact joins, gated reads."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from intelligence.work_evidence import projection
from intelligence.work_evidence.store import AttemptRepository, VerdictRepository

T = "tenant_we_proj"


@pytest.fixture
async def repos(monkeypatch: pytest.MonkeyPatch):
    from repositories import repos as base

    async def no_pool():
        return None

    monkeypatch.setattr(base, "get_pool", no_pool)
    monkeypatch.setattr(projection, "_enabled", lambda: True)
    base.reset_in_memory_stores()
    attempts, verdicts = AttemptRepository(), VerdictRepository()
    rows = [("a1", "agent:recon", "case-1", "run-1", None, "2026-12-01T10:00:00Z"),
            ("a2", "agent:recon", "case-2", None, "run-1", "2026-12-02T10:00:00Z"),
            ("a3", "agent:other", "case-3", "run-9", None, "2026-12-03T10:00:00Z")]
    for aid, agent, case, task, trace, at in rows:
        await attempts.put(T, aid, {"attempt_id": aid, "agent_ref": agent, "case_id": case, "case_revision": 1,
                                    "task_ref": task, "trace_id": trace, "started_at": at, "state": "finished",
                                    "artifact": {"secret": "x"}, "artifact_digest": "sha256:abc", "actions": [{}]})
    await attempts.put("tenant_other", "a9", {"attempt_id": "a9", "agent_ref": "agent:recon", "case_id": "case-1",
                                              "started_at": "2026-12-04T10:00:00Z"})
    for vid, aid, case, verdict, source, at in (
            ("v1", "a1", "case-1", "returned", "aether_annotation", "2026-12-05T00:00:00Z"),
            ("v2", "a1", "case-1", "accepted", "case_tool", "2026-12-01T12:00:00Z"),
            ("v3", "a2", "case-2", "escalated", "case_tool", "2026-12-02T12:00:00Z")):
        await verdicts.put(T, vid, {"verdict_id": vid, "attempt_id": aid, "case_id": case, "verdict": verdict,
                                    "source": source, "at": at})
    yield attempts, verdicts
    base.reset_in_memory_stores()


async def test_agent_view_joins_exact_agent_ref_and_prefers_case_tool_verdicts(repos):
    attempts, verdicts = repos
    view = await projection.agent_view(T, "agent:recon", attempts=attempts, verdicts=verdicts)
    assert view["state"] == "available"
    assert [r["attemptId"] for r in view["attempts"]] == ["a2", "a1"]  # newest first, other tenant/agent excluded
    a1 = next(r for r in view["attempts"] if r["attemptId"] == "a1")
    assert a1["verdict"]["verdict"] == "accepted" and a1["verdict"]["source"] == "case_tool"
    assert view["tally"] == {"accepted": 1, "escalated": 1} and view["acceptedShare"] == 0.5
    assert "secret" not in str(view) and a1["artifactDigest"] == "sha256:abc"
    assert a1["caseEvidence"] == "/v1/work-evidence/cases/case-1/evidence"
    assert (await projection.agent_view(T, "agent:recon", historical=True))["state"] == "unknown"
    assert (await projection.agent_view(T, "agent:none", attempts=attempts, verdicts=verdicts))["state"] == "empty"


async def test_run_view_matches_task_ref_or_trace_id(repos):
    attempts, verdicts = repos
    view = await projection.run_view(T, "run-1", attempts=attempts, verdicts=verdicts)
    assert sorted(r["attemptId"] for r in view["attempts"]) == ["a1", "a2"]


async def test_disabled_and_failed_reads_say_so(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(projection, "_enabled", lambda: False)
    assert (await projection.agent_view(T, "agent:recon"))["state"] == "disabled"
    assert projection.not_authorized()["state"] == "disabled"
    monkeypatch.setattr(projection, "_enabled", lambda: True)

    class Broken:
        async def list(self, *a, **k):
            raise RuntimeError("down")

    assert (await projection.run_view(T, "r", attempts=Broken(), verdicts=Broken()))["state"] == "unavailable"
    assert projection.not_authorized()["state"] == "suppressed"


def test_attach_lifts_only_with_evidence_and_never_adds_a_suppressed_section():
    from shared.intelligence_projections.contracts import ProjectionSection

    sections = [ProjectionSection(id="interactions", state="empty", title="Interactions")]
    projection.attach(sections, {"state": "suppressed", "attempts": [], "evidenceRefs": []})
    assert sections[0].state == "empty" and sections[0].content["workEvidence"]["state"] == "suppressed"
    projection.attach(sections, {"state": "available", "attempts": [{}], "evidenceRefs": [{"id": "a1"}]})
    assert sections[0].state == "available"
    fresh: list = []
    projection.attach(fresh, {"state": "suppressed", "evidenceRefs": []})
    assert fresh == []


def test_authorization_needs_the_exact_server_decision():
    subject = SimpleNamespace(kind="agent", id="agent:recon")
    auth = SimpleNamespace(capabilityKey="work_evidence", policyState="allowed", tenantId=T,
                           targetProjectionId="agent360", sourceSubject=subject)
    ctx = SimpleNamespace(experience360ReadAuthorizations=[auth])
    assert projection.work_evidence_authorized(ctx, T, "agent360", subject)
    assert not projection.work_evidence_authorized(ctx, "tenant_other", "agent360", subject)
    assert not projection.work_evidence_authorized(ctx, T, "agent360", SimpleNamespace(kind="agent", id="x"))
    assert not projection.work_evidence_authorized(SimpleNamespace(), T, "agent360", subject)


async def test_policy_grants_work_evidence_only_with_analytics(monkeypatch: pytest.MonkeyPatch):
    from shared.intelligence_projections import policy as pol

    monkeypatch.setattr(pol, "tenant_actor", lambda request: SimpleNamespace(tenant_id=T))

    frame = SimpleNamespace(tenantId=T, surfaceId="agent360", subject=SimpleNamespace(kind="agent", id="a"))
    cls = next(c for c in vars(pol).values() if isinstance(c, type) and hasattr(c, "evaluate_work_evidence_read"))
    for perms, expected in (({"analytics"}, "allowed"), (set(), "denied")):
        ev = object.__new__(cls)
        ev._request = SimpleNamespace(state=SimpleNamespace(
            tenant=SimpleNamespace(tenant_id=T, has_permission=lambda p, perms=perms: p in perms)))
        assert (await ev.evaluate_work_evidence_read(frame)).state == expected
    ev = object.__new__(cls)
    ev._request = SimpleNamespace(state=SimpleNamespace(tenant=None))
    with pytest.raises(ValueError):
        await ev.evaluate_work_evidence_read(SimpleNamespace(tenantId=T, surfaceId="risk360",
                                                             subject=SimpleNamespace(kind="agent", id="a")))


async def test_agent_view_matches_every_exact_ref_for_the_agent_and_unknown_without_one(repos):
    attempts, verdicts = repos
    # Agent 360 passes the subject's source id and the canonical id identity bound.
    refs = projection.agent_refs("recon", "ent_recon")
    assert refs == ["recon", "agent:recon", "ent_recon", "agent:ent_recon"]
    view = await projection.agent_view(T, refs, attempts=attempts, verdicts=verdicts)
    assert [r["attemptId"] for r in view["attempts"]] == ["a2", "a1"]
    assert (await projection.agent_view(T, [], attempts=attempts, verdicts=verdicts))["state"] == "unknown"
    assert (await projection.agent_view(T, projection.agent_refs(None), attempts=attempts,
                                        verdicts=verdicts))["state"] == "unknown"


async def test_more_attempts_than_shown_keeps_the_newest_and_says_so(repos):
    attempts, verdicts = repos
    # Inserted oldest-last so store order differs from started_at order.
    for i in range(projection.MAX_ATTEMPTS + 5):
        day = 1 + (i % 28)
        await attempts.put(T, f"bulk{i:03d}", {"attempt_id": f"bulk{i:03d}", "agent_ref": "agent:bulk",
                                               "case_id": "case-b", "case_revision": 1,
                                               "started_at": f"2026-{11 - (i // 28) % 10:02d}-{day:02d}T10:00:00Z"})
    view = await projection.agent_view(T, "agent:bulk", attempts=attempts, verdicts=verdicts)
    shown = [r["startedAt"] for r in view["attempts"]]
    assert len(shown) == projection.MAX_ATTEMPTS and view["truncated"] is True and view["scanCapped"] is False
    every = sorted((row["started_at"] for row in await attempts.list(T, agent_ref="agent:bulk", limit=1000)),
                   reverse=True)
    assert shown == every[:projection.MAX_ATTEMPTS]
    exact = await projection.agent_view(T, "agent:recon", attempts=attempts, verdicts=verdicts)
    assert exact["truncated"] is False
