"""WO-01: rights decisions beside governed projection reads, in shadow."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tenancy.rights_authority import projection_shadow as S


class _Resolver:
    def __init__(self, deny=(), fail=()):
        self.deny, self.fail, self.requests = set(deny), set(fail), []

    async def governing_grant(self, tenant_id, source_id):
        return SimpleNamespace(data_rights_grant_id=f"grant-{source_id}")

    async def resolve_request(self, request):
        self.requests.append(request)
        if request.source_id in self.fail:
            raise RuntimeError("down")
        allowed = request.source_id not in self.deny
        return SimpleNamespace(decision_id=f"rdec-{len(self.requests)}", allowed=allowed,
                               reason_codes=[] if allowed else ["tenant_insights_denied"],
                               source_grant_refs=[f"grant-{request.source_id}"])


class _Repo:
    def __init__(self):
        self.rows = {}

    async def find_by_id(self, key):
        return self.rows.get(key)

    async def insert(self, key, row):
        self.rows[key] = dict(row)

    async def update(self, key, row):
        self.rows[key] = dict(row)

    async def find_many(self, filters=None, limit=100):
        return [r for r in self.rows.values() if r["tenant_id"] == (filters or {}).get("tenant_id")]


def _sources(*ids):
    async def load(_tenant):
        return list(ids)
    return load


@pytest.fixture(autouse=True)
def _shadow(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "shadow")
    S.reset_cache()
    yield
    S.reset_cache()


async def _evaluate(resolver, repo, *sources, subject="p-1", clock=lambda: 0.0):
    return await S.evaluate_projection_read(
        tenant_id="t1", surface_id="profile360", subject_kind="entity", subject_id=subject,
        actor="user-1", resolver=resolver, source_ids=_sources(*sources), repo=repo, clock=clock)


async def test_off_records_nothing(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "off")
    resolver = _Resolver()
    out = await _evaluate(resolver, _Repo(), "src-a")
    assert out == {"mode": "off", "decisions": [], "would_restrict": []}
    assert resolver.requests == []
    assert S.schedule_projection_read_shadow(tenant_id="t1") is None


async def test_each_active_source_is_decided_as_a_tenant_insights_render():
    resolver, repo = _Resolver(deny={"src-b"}), _Repo()
    out = await _evaluate(resolver, repo, "src-a", "src-b")
    assert out["mode"] == "shadow" and out["would_restrict"] == ["src-b"]
    request = resolver.requests[0]
    assert request.requested_use == "render_insights" and request.destination == "tenant_internal"
    assert request.artifact_class == S.ARTIFACT_CLASS
    assert request.artifact_ref == "projection:profile360:entity:p-1"
    assert request.subject_ref == "entity:p-1" and request.actor == "user-1"
    summary = await S.projection_shadow_summary("t1", repo=repo)
    assert summary["evaluations"] == 2 and summary["would_restrict"] == 1
    assert summary["restricted_reason_codes"] == ["tenant_insights_denied"]
    # The aggregate holds no subject reference.
    assert all("p-1" not in str(row) for row in repo.rows.values())


async def test_a_decision_is_reused_within_the_window_and_refreshed_after():
    resolver, repo = _Resolver(), _Repo()
    await _evaluate(resolver, repo, "src-a", clock=lambda: 0.0)
    again = await _evaluate(resolver, repo, "src-a", clock=lambda: 10.0)
    assert len(resolver.requests) == 1 and again["decisions"][0]["reused"] is True
    await _evaluate(resolver, repo, "src-a", clock=lambda: S.DECISION_TTL_SECONDS + 1)
    assert len(resolver.requests) == 2
    # A different subject is its own decision (consent can differ per subject).
    await _evaluate(resolver, repo, "src-a", subject="p-2", clock=lambda: S.DECISION_TTL_SECONDS + 2)
    assert len(resolver.requests) == 3


async def test_failures_never_raise():
    resolver = _Resolver(fail={"src-a"})
    out = await _evaluate(resolver, _Repo(), "src-a", "src-b")
    assert out["decisions"][0]["allowed"] is None
    assert out["decisions"][0]["reason_codes"] == ["resolver_unavailable:RuntimeError"]

    async def broken(_tenant):
        raise RuntimeError("store down")

    out = await S.evaluate_projection_read(
        tenant_id="t1", surface_id="profile360", subject_kind="entity", subject_id="p-1",
        actor="u", resolver=_Resolver(), source_ids=broken, repo=_Repo())
    assert out["error"] == "sources_unavailable:RuntimeError"


async def test_warn_runs_as_shadow_and_enforce_is_its_own_mode(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "warn")
    assert S.rollout_mode() == "shadow"
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    assert S.rollout_mode() == "enforce"


def _frame(tenant="t1"):
    request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(user_id="user-9")))
    frame_request = SimpleNamespace(tenantId=tenant, surfaceId="profile360",
                                    subject=SimpleNamespace(kind="entity", id="p-1"))
    return request, frame_request


async def test_enforce_refuses_a_read_when_any_source_is_denied(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    request, frame_request = _frame()
    with pytest.raises(S.RightsRestricted) as err:
        await S.enforce_frame_read(request, frame_request, resolver=_Resolver(deny={"src-b"}),
                                   source_ids=_sources("src-a", "src-b"), repo=_Repo())
    assert err.value.detail() == {"code": "rights_restricted", "use": "projection_read",
                                  "restricted_sources": ["src-b"],
                                  "reason_codes": ["tenant_insights_denied"]}


async def test_enforce_fails_closed_when_a_decision_is_unavailable(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    request, frame_request = _frame()
    with pytest.raises(S.RightsRestricted) as err:
        await S.enforce_frame_read(request, frame_request, resolver=_Resolver(fail={"src-a"}),
                                   source_ids=_sources("src-a"), repo=_Repo())
    assert err.value.restricted == ["src-a"]

    async def broken(_tenant):
        raise RuntimeError("store down")

    with pytest.raises(S.RightsRestricted):
        await S.enforce_frame_read(request, frame_request, resolver=_Resolver(),
                                   source_ids=broken, repo=_Repo())


async def test_enforce_allows_when_every_source_is_allowed_or_there_are_none(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    request, frame_request = _frame()
    await S.enforce_frame_read(request, frame_request, resolver=_Resolver(),
                               source_ids=_sources("src-a"), repo=_Repo())
    await S.enforce_frame_read(request, frame_request, resolver=_Resolver(),
                               source_ids=_sources(), repo=_Repo())


async def test_enforce_is_a_no_op_outside_enforce_and_shadow_is_not_scheduled_in_enforce(monkeypatch):
    request, frame_request = _frame()
    resolver = _Resolver(deny={"src-a"})
    await S.enforce_frame_read(request, frame_request, resolver=resolver,
                               source_ids=_sources("src-a"), repo=_Repo())  # shadow (fixture)
    assert resolver.requests == []
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    scheduled = []
    monkeypatch.setattr(S, "schedule_projection_read_shadow", lambda **kw: scheduled.append(kw))
    assert S.shadow_frame_read(request, frame_request) is None and scheduled == []


async def test_enforce_export_stops_a_restricted_export(monkeypatch):
    monkeypatch.setenv(S.EXPORT.env_var, "enforce")
    with pytest.raises(S.RightsRestricted) as err:
        await S.enforce_export(tenant_id="t1", export_type="audit_log", job_id="j1", actor=None,
                               source_ids=_sources("src-a", "src-b"),
                               resolver=_Resolver(deny={"src-b"}), repo=_Repo())
    assert err.value.use == "export" and err.value.restricted == ["src-b"]
    await S.enforce_export(tenant_id="t1", export_type="audit_log", job_id="j1", actor=None,
                           source_ids=_sources("src-a"), resolver=_Resolver(), repo=_Repo())
    monkeypatch.setenv(S.EXPORT.env_var, "shadow")
    await S.enforce_export(tenant_id="t1", export_type="audit_log", job_id="j1", actor=None,
                           source_ids=_sources("src-b"), resolver=_Resolver(deny={"src-b"}), repo=_Repo())


async def test_the_frame_route_schedules_the_shadow_without_changing_the_response(monkeypatch):
    scheduled = []
    monkeypatch.setattr(S, "schedule_projection_read_shadow", lambda **kw: scheduled.append(kw))
    request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(user_id="user-9")))
    frame_request = SimpleNamespace(tenantId="t1", surfaceId="agent360",
                                    subject=SimpleNamespace(kind="agent", id="a-1"))
    S.shadow_frame_read(request, frame_request)
    assert scheduled == [{"tenant_id": "t1", "surface_id": "agent360", "subject_kind": "agent",
                          "subject_id": "a-1", "actor": "user-9"}]


async def test_scheduled_shadow_runs_off_the_request(monkeypatch):
    calls = []

    async def fake(**kwargs):
        calls.append(kwargs)
        return {}

    monkeypatch.setattr(S, "evaluate_projection_read", fake)
    task = S.schedule_projection_read_shadow(tenant_id="t1")
    assert task is not None
    await asyncio.wait_for(task, 1)
    assert calls == [{"tenant_id": "t1"}]


async def test_export_decides_each_held_source_with_its_own_gate(monkeypatch):
    monkeypatch.setenv(S.EXPORT.env_var, "shadow")
    resolver, repo = _Resolver(deny={"src-b"}), _Repo()
    out = await S.shadow_export(tenant_id="t1", export_type="audit_log", artifact_id="art-1",
                                actor=None, source_ids=_sources("src-a", "src-b"),
                                resolver=resolver, repo=repo)
    assert out["would_restrict"] == ["src-b"]
    request = resolver.requests[0]
    assert request.requested_use == "export" and request.destination == "tenant_export"
    assert request.artifact_ref == "export:art-1" and request.subject_ref is None
    summary = await S.projection_shadow_summary("t1", repo=repo)
    assert summary["by_use"] == {"export": {"evaluations": 2, "would_restrict": 1}}
    assert {r["surface_id"] for r in summary["sources"]} == {"export:audit_log"}


async def test_the_export_gate_is_independent_of_the_projection_gate(monkeypatch):
    monkeypatch.setenv(S.EXPORT.env_var, "off")  # projection gate is shadow (fixture)
    resolver = _Resolver()
    out = await S.shadow_export(tenant_id="t1", export_type="x", artifact_id="a", actor=None,
                                source_ids=_sources("src-a"), resolver=resolver, repo=_Repo())
    assert out["mode"] == "off" and resolver.requests == []


async def test_the_export_job_writes_no_artifact_when_enforce_restricts_it(monkeypatch):
    from ingestion.export import service as export_service

    monkeypatch.setenv(S.EXPORT.env_var, "enforce")
    puts = []

    class _Artifacts:
        async def put(self, *args, **kwargs):
            puts.append(kwargs)
            return {"id": "art-1"}

    async def exporter(tenant_id, params):
        return SimpleNamespace(rows=[{"a": 1}], columns=["a"], per_source={"src-b": 1})

    async def deny_all(**kwargs):
        raise S.RightsRestricted("export", ["src-b"], ["tenant_export_denied"])

    monkeypatch.setitem(export_service.EXPORTERS, "rights.test", exporter)
    monkeypatch.setattr(export_service, "get_artifact_repository", lambda: _Artifacts())
    monkeypatch.setattr(S, "enforce_export", deny_all)

    async def heartbeat():
        return None

    ctx = SimpleNamespace(tenant_id="t1", job_id="j1", correlation_id="c1", heartbeat=heartbeat)
    outcome = await export_service.generate_export_artifact({"export_type": "rights.test"}, ctx)
    assert outcome.status == "failed" and outcome.error == "rights_restricted"
    assert outcome.result["restricted_sources"] == ["src-b"] and puts == []


async def test_enforce_decides_every_source_beyond_the_shadow_cap(monkeypatch):
    # Codex P1 on #909: a denied source past the first 50 must still restrict.
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    request, frame_request = _frame()
    sources = [f"src-{i:03d}" for i in range(S.MAX_SOURCES + 10)]
    resolver = _Resolver(deny={sources[-1]})
    with pytest.raises(S.RightsRestricted) as err:
        await S.enforce_frame_read(request, frame_request, resolver=resolver,
                                   source_ids=_sources(*sources), repo=_Repo())
    assert err.value.restricted == [sources[-1]]
    assert len(resolver.requests) == len(sources)


async def test_enforce_refuses_a_source_set_too_large_to_decide(monkeypatch):
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    monkeypatch.setattr(S, "MAX_ENFORCED_SOURCES", 5)
    request, frame_request = _frame()
    resolver = _Resolver()
    with pytest.raises(S.RightsRestricted) as err:
        await S.enforce_frame_read(request, frame_request, resolver=resolver,
                                   source_ids=_sources(*(f"s{i}" for i in range(6))), repo=_Repo())
    assert err.value.reason_codes == ["source_set_exceeds_evaluation_limit:6"]
    assert resolver.requests == []


async def test_shadow_reports_when_it_evaluated_only_part_of_the_sources():
    sources = [f"src-{i:03d}" for i in range(S.MAX_SOURCES + 3)]
    out = await S.evaluate_projection_read(
        tenant_id="t1", surface_id="profile360", subject_kind="entity", subject_id="p-1",
        actor="u", resolver=_Resolver(), source_ids=_sources(*sources), repo=_Repo())
    assert out["truncated"] is True and out["sources_total"] == len(sources)
    assert len(out["decisions"]) == S.MAX_SOURCES


async def test_sources_with_revoked_grants_are_still_decided(monkeypatch):
    """A revoked grant does not remove its source's retained data, so the source
    must still be enumerated, and the resolver denies it (fail closed)."""
    from connectors.integrations.data_rights import service as rights_service
    from tenancy.rights_authority.resolver import EffectiveRightsResolver

    grants = [SimpleNamespace(source_id="src-live", status="active"),
              SimpleNamespace(source_id="src-revoked", status=SimpleNamespace(value="revoked")),
              SimpleNamespace(source_id=None, status="active")]

    async def list_grants(tenant_id=None, **_):
        return grants
    monkeypatch.setattr(rights_service.data_rights_service, "list_grants", list_grants)
    assert await S._active_source_ids("t1") == ["src-live", "src-revoked"]

    async def no_effective_grant(_tenant, _source):
        return None  # get_effective_grant: no active authority
    monkeypatch.setenv(S.ROLLOUT_ENV_VAR, "enforce")
    request, frame_request = _frame()
    with pytest.raises(S.RightsRestricted) as err:
        await S.enforce_frame_read(request, frame_request,
                                   resolver=EffectiveRightsResolver(grant_loader=no_effective_grant),
                                   repo=_Repo())
    assert "src-revoked" in err.value.restricted
    assert "no_grant" in err.value.reason_codes
