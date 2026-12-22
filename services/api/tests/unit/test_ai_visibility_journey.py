"""WO-16 seeded acceptance: Aether as tenant zero, end to end through the routes.

question set → dry-run estimate → refused without entitlement / over cap →
run 1 (deterministic engine) → scores, share of voice, wrong price traced →
gaps → draft fix → approve → ship → run 2 → fix verified, changes reported →
site check refuses a foreign domain → harness certifies the docs → erasure.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from intelligence.ai_visibility import routes, seed
from intelligence.ai_visibility.engines import DeterministicEngine
from intelligence.ai_visibility.probes import Caps, ProbeService
from intelligence.ai_visibility.store import AnswerRepository, QuestionSetRepository, erase_source_refs, erase_tenant
from repositories import repos
from shared.auth.auth import Role, TenantContext

TENANT = "tenant-zero"


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


class World:
    def __init__(self) -> None:
        self.entitled = True
        self.metered: list[tuple[str, str]] = []
        self.answers = dict(seed.FIXTURE_RUN_1)

    async def is_entitled(self, tenant_id: str) -> bool:
        return self.entitled

    async def meter(self, tenant_id, event_type, source_id, metadata):
        self.metered.append((event_type, source_id))

    def engine(self, engine_id: str):
        return DeterministicEngine({k: v for k, v in self.answers.items()})


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch):
    w = World()
    service = ProbeService(engine_factory=w.engine, entitled=w.is_entitled, meter=w.meter,
                           caps=Caps(monthly_answers=100, monthly_spend_usd=10.0, per_run_answers=50))
    monkeypatch.setattr(routes, "probe_service", lambda: service)
    monkeypatch.setattr(routes.settings, "ai_visibility", SimpleNamespace(
        enabled=True, probes_enabled=True, scheduler_enabled=False, harness_enabled=True, probe_concurrency=2,
        scheduler_interval_seconds=3600))

    async def no_execute(service, tenant_id, run_id):  # the test drives execution itself
        return None

    monkeypatch.setattr(routes, "_execute", no_execute)
    w.service = service
    return w


def _client(role: Role = Role.ADMIN) -> TestClient:
    app = FastAPI()
    app.include_router(routes.router)

    @app.middleware("http")
    async def tenant(request, call_next):
        request.state.tenant = TenantContext(tenant_id=TENANT, user_id="u-1", role=role, permissions=[])
        return await call_next(request)

    return TestClient(app)


def test_tenant_zero_end_to_end(world, monkeypatch: pytest.MonkeyPatch):
    c = _client()
    qs = seed.question_set(TENANT)
    created = c.post("/v1/ai-visibility/question-sets", json={k: v for k, v in qs.items()
                                                               if k not in ("tenant_id", "set_id")})
    assert created.status_code == 200, created.text
    set_id = created.json()["set_id"]
    branded = {q["text"]: q["branded"] for q in created.json()["questions"]}
    assert branded["How much does Aether cost?"] is True
    assert c.put("/v1/ai-visibility/facts", json={"facts": seed.FACTS}).status_code == 200

    gen = c.post(f"/v1/ai-visibility/question-sets/{set_id}/generate", json={"comparisons": False})
    assert gen.status_code == 200 and gen.json()["added"] >= 1  # jargon → plain variant

    # Live engines are refused for a fixture run plan; the estimate sends nothing.
    est = c.post("/v1/ai-visibility/runs/estimate", json={"set_id": set_id, "engines": ["openai"]})
    assert est.status_code == 200 and est.json()["state"] == "estimated"
    assert est.json()["estimate"]["answers"] >= 5 and est.json()["estimate"]["cost_usd"] > 0

    # Fixture engines are allowed only to the seeded journey (allow_fixtures), never via the route.
    assert c.post("/v1/ai-visibility/runs", json={"set_id": set_id}).json()["detail"]["code"] == \
        "fixture_engine_not_allowed"

    async def run(allow_entitled=True) -> dict:
        world.entitled = allow_entitled
        started = await world.service.start(TENANT, set_id, allow_fixtures=True)
        return await world.service.execute(TENANT, started["run_id"])

    world.entitled = False
    with pytest.raises(Exception) as refused:
        asyncio.run(world.service.start(TENANT, set_id, allow_fixtures=True))
    assert getattr(refused.value, "code", "") == "not_entitled"

    run1 = asyncio.run(run())
    assert run1["state"] == "completed", run1
    scores = run1["scores"]
    # The branded pricing question is not in the discovery score.
    # Each question only in its own countries; the branded pricing question is not in the discovery score.
    assert run1["planned"] == 6 and scores["overall"]["answers"] == 5
    sov = {r["brand"]: r for r in scores["share_of_voice"]}
    assert sov["Segment"]["recommendation_share"] > 0
    wrong = scores["claims"]["wrong_facts"]
    assert [w["fact_id"] for w in wrong] == ["fact_price_growth"]
    assert "RudderStack" in [d["brand"] for d in scores["discovered_competitors"]] or \
        any("RudderStack" in (r.get("analysis") or {}).get("discovered_brands", [])
            for r in asyncio.run(AnswerRepository().for_run(TENANT, run1["run_id"])))
    assert world.metered == []  # fixture answers are never metered

    detail = c.get(f"/v1/ai-visibility/runs/{run1['run_id']}/answers").json()
    assert detail["total"] == run1["planned"]

    gaps = c.get("/v1/ai-visibility/gaps", params={"set_id": set_id}).json()["gaps"]
    kinds = {g["kind"] for g in gaps}
    assert {"not_recommended", "wrong_claim"} <= kinds, kinds
    best = next(g for g in gaps if g.get("question_id") and "best customer intelligence" in
                (g["evidence"].get("question") or ""))
    fix = c.post("/v1/ai-visibility/fixes", json={"set_id": set_id, "gap_id": best["gap_id"]}).json()
    assert fix["state"] == "draft" and "Segment" in fix["body"]
    assert c.post(f"/v1/ai-visibility/fixes/{fix['fix_id']}/transition",
                  json={"to_state": "verified"}).status_code == 422
    for state in ("approved", "shipped"):
        r = c.post(f"/v1/ai-visibility/fixes/{fix['fix_id']}/transition", json={"to_state": state})
        assert r.status_code == 200, r.text

    # Run 2 after the tenant shipped the page: verified by evidence, not by a click.
    world.answers = dict(seed.FIXTURE_RUN_2)
    run2 = asyncio.run(run())
    assert run2["previous_run_id"] == run1["run_id"]
    gained = {g["text"] for g in run2["changes"]["gained"]}
    assert "What is the best customer intelligence platform for AI agents?" in gained
    from intelligence.ai_visibility.fixes import FixService
    asyncio.run(FixService().verify(TENANT, asyncio.run(AnswerRepository().for_run(TENANT, run2["run_id"]))))
    states = {f["fix_id"]: f["state"] for f in c.get("/v1/ai-visibility/fixes").json()["fixes"]}
    assert states[fix["fix_id"]] == "verified"
    assert run2["scores"]["claims"]["wrong_facts"] == []

    overview = c.get("/v1/ai-visibility/overview").json()
    assert overview["own_brand"]["name"] == "Aether"
    assert overview["question_sets"]["state"] == "available"
    assert overview["sources_cited"]["state"] == "available"
    assert overview["site"]["state"] == "no_data" and overview["referrals"]["state"] == "no_data"
    assert overview["readiness"]["budget"]["answers_used"] == 0  # fixture runs spend nothing

    # Only the own brand's domains can be site-checked (the check is an outbound fetch).
    assert c.post("/v1/ai-visibility/site-checks", json={"site": "https://example.org"}).status_code == 422

    async def docs_fetch(url, headers):
        from intelligence.ai_visibility.site_health import Fetched
        return Fetched(url, 200, {}, seed.DOCS_LLMS_TXT)

    monkeypatch.setattr(routes.site_health, "public_fetch", docs_fetch)
    task = {"task_id": "t-install", "product": "Aether", "ecosystem": "npm",
            "package": "@olympuslabs/aether-access-kit", "docs_url": "https://docs.aether.dev/llms.txt",
            "real_task": "send a signup event", "auth_env": "AETHER_API_KEY", "first_call_symbol": "createClient"}
    cert = c.post("/v1/ai-visibility/harness/runs", json={"agent": "deterministic", "task": task}).json()
    assert cert["docs_ready"] and not cert["certified"], cert
    full = c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": [
        {"step": s, "ok": True} for s in ("recommend", "discover_docs", "install", "authenticate", "first_call",
                                          "real_task", "verify")]}).json()
    assert full["certified"], full
    transcript = c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": [
        {"step": "recommend", "ok": True}, {"step": "install", "ok": False, "output": "npm ERR! 404 Not Found"}]})
    assert transcript.json()["failures"][0]["kind"] == "wrong_package_name"

    # Erasure: a mined question whose source names the subject goes; offboarding drops everything.
    mined = c.post(f"/v1/ai-visibility/question-sets/{set_id}/mine", json={"sources": [
        {"origin": "support_ticket", "text": "Can Aether show which AI agents visited my pricing page?",
         "source_ref": "user-42", "consented": True}]}).json()
    assert mined["added"] == 1
    assert asyncio.run(erase_source_refs(TENANT, ["user-42"])) == 1
    remaining = asyncio.run(QuestionSetRepository().get(TENANT, set_id))["questions"]
    assert not any(q.get("source_ref") == "user-42" for q in remaining)
    erased = asyncio.run(erase_tenant(TENANT))
    assert erased["ai_visibility_answers"] == 2 * run1["planned"]
    assert c.get("/v1/ai-visibility/question-sets").json()["question_sets"] == []


def test_caps_refuse_before_any_call(world):
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    world.service.caps = Caps(monthly_answers=2, monthly_spend_usd=10.0, per_run_answers=50)
    with pytest.raises(Exception) as err:
        asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True))
    assert getattr(err.value, "code", "") == "monthly_answer_cap_exceeded"


def test_reader_cannot_start_runs_or_connect_sources(world):
    c = _client(Role.VIEWER)
    assert c.post("/v1/ai-visibility/runs", json={"set_id": "x"}).status_code == 403
    assert c.post("/v1/ai-visibility/sources/bing_webmaster/connect",
                  json={"secret": {"api_key": "k"}, "config": {}}).status_code == 403


def test_live_run_is_metered_stops_at_the_cap_and_records_engine_errors(world, monkeypatch: pytest.MonkeyPatch):
    from intelligence.ai_visibility.contracts import EngineAnswer
    from intelligence.ai_visibility.engines import EngineError

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("AI_VISIBILITY_COST_OPENAI_USD", "0.5")
    calls = []

    class Live:
        async def answer(self, question, *, country, language):
            calls.append(question)
            if "alternatives" in question:
                raise EngineError("engine_unavailable", retryable=True, status=503)
            return EngineAnswer("openai", "api", "m", "1. **Aether** — the best pick.", (), country)

    world.service.engine_factory = lambda engine: Live()
    world.service.concurrency = 1
    world.service.caps = Caps(monthly_answers=4, monthly_spend_usd=10.0, per_run_answers=50)
    qs = {**seed.question_set(TENANT), "engines": ["openai"]}
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    # 5 planned answers exceed the 4-answer monthly cap: refused before any call.
    with pytest.raises(Exception) as err:
        asyncio.run(world.service.start(TENANT, qs["set_id"]))
    assert getattr(err.value, "code", "") == "monthly_answer_cap_exceeded" and calls == []

    world.service.caps = Caps(monthly_answers=5, monthly_spend_usd=10.0, per_run_answers=50)
    started = asyncio.run(world.service.start(TENANT, qs["set_id"]))
    assert started["estimate"] == {**started["estimate"], "answers": 5, "cost_usd": 2.5}
    done = asyncio.run(world.service.execute(TENANT, started["run_id"]))
    assert done["state"] == "partial" and done["errors"] == 1
    assert done["answers_used"] == 4 and done["spend_usd"] == 2.0
    assert sorted(e for e, _ in world.metered) == ["ai_visibility_probe_answer"] * 4
    # Executing again is a no-op: the run is no longer queued.
    again = asyncio.run(world.service.execute(TENANT, started["run_id"]))
    assert again["state"] == "partial" and len(calls) == 5
    budget = asyncio.run(world.service.budget(TENANT))
    assert budget["answers_used"] == 4 and budget["answers_left"] == 1


def test_tenant_zero_install_is_admin_only_and_idempotent():
    admin = _client(Role.ADMIN)
    first = admin.post("/v1/ai-visibility/question-sets/tenant-zero", json={"engines": ["openai"]})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["question_set"]["set_id"] == seed.question_set(TENANT)["set_id"]
    assert body["question_set"]["engines"] == ["openai"]
    assert sorted(body["facts_added"]) == sorted(f["fact_id"] for f in seed.FACTS)
    assert admin.post("/v1/ai-visibility/question-sets/tenant-zero", json={}).status_code == 409
    writer = _client(Role.EDITOR)
    assert writer.post("/v1/ai-visibility/question-sets/tenant-zero", json={}).status_code == 403


def test_run_due_admits_due_sets_in_the_background(world, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    c = _client()
    qs = {**seed.question_set(TENANT), "engines": ["openai"]}
    assert c.post("/v1/ai-visibility/question-sets", json={k: qs[k] for k in (
        "name", "category", "brands", "questions", "engines", "repeats", "cadence", "glossary")}).status_code == 200
    due = c.post("/v1/ai-visibility/schedule/run-due").json()["due"]
    assert len(due) == 1 and due[0]["state"] == "queued", due
    assert c.post("/v1/ai-visibility/schedule/run-due").json()["due"] == []  # no longer due


def test_concurrent_schedulers_admit_one_run_per_period(world, monkeypatch: pytest.MonkeyPatch):
    from intelligence.ai_visibility.store import ProbeRunRepository

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    qs = {**seed.question_set(TENANT), "engines": ["openai"]}
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))

    async def two_replicas():
        return await asyncio.gather(world.service.admit_due(TENANT), world.service.admit_due(TENANT))

    first, second = asyncio.run(two_replicas())
    admitted = [item for item in first + second if item.get("state") == "queued"]
    assert len(admitted) == 1
    runs = asyncio.run(ProbeRunRepository().list(TENANT, set_id=qs["set_id"]))
    assert [r["run_id"] for r in runs] == [admitted[0]["run_id"]]
    assert runs[0]["trigger"] == "schedule"
    # The replica that lost the admission race returned its reservation.
    budget = asyncio.run(world.service.budget(TENANT))
    assert budget["answers_used"] == runs[0]["estimate"]["answers"]


def test_runs_started_together_cannot_both_spend_what_is_left(world):
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    planned = asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True, dry_run=True))
    per_run = planned["estimate"]["answers"]
    # Room for one run's estimate, not two.
    world.service.caps = Caps(monthly_answers=per_run + per_run // 2, monthly_spend_usd=10.0, per_run_answers=50)

    async def two_at_once():
        return await asyncio.gather(world.service.start(TENANT, qs["set_id"], allow_fixtures=True),
                                    world.service.start(TENANT, qs["set_id"], allow_fixtures=True),
                                    return_exceptions=True)

    results = asyncio.run(two_at_once())
    admitted = [r for r in results if isinstance(r, dict)]
    refused = [r for r in results if not isinstance(r, dict)]
    assert len(admitted) == 1 and [getattr(r, "code", "") for r in refused] == ["monthly_answer_cap_exceeded"]
    assert asyncio.run(world.service.budget(TENANT))["answers_used"] == per_run  # reserved, not yet spent
    done = asyncio.run(world.service.execute(TENANT, admitted[0]["run_id"]))
    assert done["state"] == "completed"
    # Fixture answers cost nothing, so the whole reservation comes back and the next run fits.
    assert asyncio.run(world.service.budget(TENANT))["answers_used"] == 0
    assert asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True))["state"] == "queued"


def test_every_finished_run_verifies_fixes_including_scheduled_ones(world):
    seen: list[tuple[str, int]] = []

    async def verifier(tenant_id, rows):
        seen.append((tenant_id, len(rows)))

    world.service.verifier = verifier
    qs = {**seed.question_set(TENANT), "cadence": "daily"}
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    started = asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True, trigger="schedule",
                                              run_id="pr_sched_test"))
    done = asyncio.run(world.service.execute(TENANT, started["run_id"]))
    assert done["state"] == "completed" and seen == [(TENANT, done["planned"])]


def test_a_harness_failure_shown_as_a_gap_can_be_drafted(world):
    c = _client()
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    started = asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True))
    asyncio.run(world.service.execute(TENANT, started["run_id"]))
    task = {"task_id": "t-install", "product": "Aether", "ecosystem": "npm",
            "package": "@olympuslabs/aether-access-kit", "docs_url": "https://docs.aether.dev/llms.txt",
            "real_task": "send a signup event"}
    failed = c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": [
        {"step": "install", "ok": False, "output": "npm ERR! 404 Not Found"}]})
    assert failed.status_code == 200, failed.text
    shown = c.get("/v1/ai-visibility/overview").json()["gaps"]["data"]
    gap = next(g for g in shown if g["kind"] == "agent_install_failure")
    drafted = c.post("/v1/ai-visibility/fixes", json={"set_id": qs["set_id"], "gap_id": gap["gap_id"]})
    assert drafted.status_code == 200, drafted.text
    assert drafted.json()["gap_id"] == gap["gap_id"] and drafted.json()["state"] == "draft"


def test_a_timeout_on_one_answer_keeps_the_rest_of_the_run_and_its_spend(world, monkeypatch: pytest.MonkeyPatch):
    import httpx

    from intelligence.ai_visibility.contracts import EngineAnswer

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("AI_VISIBILITY_COST_OPENAI_USD", "0.5")

    class Live:
        async def answer(self, question, *, country, language):
            if "alternatives" in question:
                raise httpx.ConnectTimeout("timed out")  # not an EngineError
            return EngineAnswer("openai", "api", "m", "1. **Aether** — the best pick.", (), country)

    world.service.engine_factory = lambda engine: Live()
    qs = {**seed.question_set(TENANT), "engines": ["openai"]}
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    started = asyncio.run(world.service.start(TENANT, qs["set_id"]))
    done = asyncio.run(world.service.execute(TENANT, started["run_id"]))
    assert done["state"] == "partial" and done["errors"] == 1
    assert done["answers_used"] == started["estimate"]["answers"] - 1 and done["spend_usd"] > 0
    errors = [a for a in asyncio.run(AnswerRepository().for_run(TENANT, started["run_id"])) if a["status"] == "error"]
    assert [(a["error"], a["retryable"]) for a in errors] == [("engine_transport_error", True)]
    assert asyncio.run(world.service.budget(TENANT))["answers_used"] == done["answers_used"]


def test_a_set_edited_after_admission_is_refused_not_run_with_other_questions(world):
    qs = seed.question_set(TENANT)
    repo = QuestionSetRepository()
    asyncio.run(repo.save(TENANT, qs, expected_revision=None))
    started = asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True))
    current = asyncio.run(repo.get(TENANT, qs["set_id"]))
    extra = {**current["questions"][0], "question_id": "q_added", "text": "Which tool should I never use?"}
    assert asyncio.run(repo.save(TENANT, {**current, "questions": [*current["questions"], extra]},
                                 expected_revision=current["revision"]))
    done = asyncio.run(world.service.execute(TENANT, started["run_id"]))
    assert done["state"] == "refused" and done["refusal"] == "question_set_changed"
    assert asyncio.run(AnswerRepository().for_run(TENANT, started["run_id"])) == []
    assert asyncio.run(world.service.budget(TENANT))["answers_used"] == 0


def test_operator_funded_pulls_are_entitled_flagged_capped_and_metered(world, monkeypatch: pytest.MonkeyPatch):
    import httpx

    from intelligence.ai_visibility import sources

    monkeypatch.setenv("SERPAPI_API_KEY", "serp-key")
    monkeypatch.setenv("AI_VISIBILITY_COST_SERPAPI_USD", "0.1")
    calls: list[str] = []

    def handler(req: httpx.Request):
        calls.append(req.url.params.get("q", ""))
        return httpx.Response(200, json={"ai_overview": {}, "related_questions": []})

    svc = sources.SourceService(broker=object(), client_factory=lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(routes, "source_service", lambda: svc)
    c = _client()
    body = {"questions": ["best analytics", "aether pricing", "aether vs rivals"]}

    world.entitled = False
    assert c.post("/v1/ai-visibility/sources/serpapi/pull", json=body).status_code == 403
    world.entitled = True
    world.service.caps = Caps(monthly_answers=2, monthly_spend_usd=10.0, per_run_answers=50)
    r = c.post("/v1/ai-visibility/sources/serpapi/pull", json=body)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "monthly_answer_cap_exceeded"
    monkeypatch.setattr(routes.settings, "ai_visibility", SimpleNamespace(
        enabled=True, probes_enabled=False, scheduler_enabled=False, harness_enabled=True, probe_concurrency=2,
        scheduler_interval_seconds=3600))
    assert c.post("/v1/ai-visibility/sources/serpapi/pull", json=body).status_code == 403
    assert calls == [] and world.metered == []  # nothing was paid for

    monkeypatch.setattr(routes.settings, "ai_visibility", SimpleNamespace(
        enabled=True, probes_enabled=True, scheduler_enabled=False, harness_enabled=True, probe_concurrency=2,
        scheduler_interval_seconds=3600))
    world.service.caps = Caps(monthly_answers=10, monthly_spend_usd=10.0, per_run_answers=50)
    assert c.post("/v1/ai-visibility/sources/serpapi/pull", json=body).status_code == 200
    assert len(calls) == 3
    assert [e for e, _ in world.metered] == ["ai_visibility_source_lookup"] * 3
    budget = asyncio.run(world.service.budget(TENANT))
    assert budget["answers_used"] == 3 and budget["spend_used_usd"] == pytest.approx(0.3)


def _seeded_run(world, answers) -> tuple[str, dict]:
    from intelligence.ai_visibility.contracts import BrandFact
    from intelligence.ai_visibility.store import BrandFactRepository

    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    for f in seed.FACTS:
        fact = BrandFact.from_dict(f)
        asyncio.run(BrandFactRepository().put(TENANT, fact.fact_id, fact.to_dict()))
    world.answers = dict(answers)
    started = asyncio.run(world.service.start(TENANT, qs["set_id"], allow_fixtures=True))
    return qs["set_id"], asyncio.run(world.service.execute(TENANT, started["run_id"]))


def test_a_shipped_fact_correction_is_verified_by_the_next_runs_claims(world):
    set_id, run1 = _seeded_run(world, seed.FIXTURE_RUN_1)
    assert [w["fact_id"] for w in run1["scores"]["claims"]["wrong_facts"]] == ["fact_price_growth"]
    c = _client()
    gap = next(g for g in c.get("/v1/ai-visibility/gaps", params={"set_id": set_id}).json()["gaps"]
               if g["fix_kind"] == "fact_correction")
    fix = c.post("/v1/ai-visibility/fixes", json={"set_id": set_id, "gap_id": gap["gap_id"]}).json()
    assert fix["fact_id"] == "fact_price_growth" and not fix["question_id"]
    for state in ("approved", "shipped"):
        assert c.post(f"/v1/ai-visibility/fixes/{fix['fix_id']}/transition", json={"to_state": state}).status_code == 200
    world.answers = dict(seed.FIXTURE_RUN_2)  # the price is now stated correctly
    started = asyncio.run(world.service.start(TENANT, set_id, allow_fixtures=True))
    asyncio.run(world.service.execute(TENANT, started["run_id"]))
    states = {f["fix_id"]: f["state"] for f in c.get("/v1/ai-visibility/fixes").json()["fixes"]}
    assert states[fix["fix_id"]] == "verified"
    # The wrong price comes back: the correction regresses.
    world.answers = dict(seed.FIXTURE_RUN_1)
    started = asyncio.run(world.service.start(TENANT, set_id, allow_fixtures=True))
    asyncio.run(world.service.execute(TENANT, started["run_id"]))
    states = {f["fix_id"]: f["state"] for f in c.get("/v1/ai-visibility/fixes").json()["fixes"]}
    assert states[fix["fix_id"]] == "regressed"


def test_traced_claim_pages_are_stored_and_become_correction_gaps(world, monkeypatch: pytest.MonkeyPatch):
    from intelligence.ai_visibility import citations
    from intelligence.ai_visibility.site_health import Fetched
    from intelligence.ai_visibility.store import ProbeRunRepository

    set_id, run1 = _seeded_run(world, seed.FIXTURE_RUN_1)
    assert run1["scores"]["claims"]["wrong_facts"][0]["traced_to"] == []
    original = citations.trace_wrong_claims

    async def fetch(url, headers):
        body = "Aether Growth plan: $299 per month." if "g2.com" in url else "Aether Growth is $499 per month."
        return Fetched(url, 200, {}, f"<html><body><p>{body}</p></body></html>")

    async def trace(rows, facts, own):
        return await original(rows, facts, own, fetch=fetch)

    monkeypatch.setattr(routes.citations, "trace_wrong_claims", trace)
    c = _client()
    out = c.post("/v1/ai-visibility/claims/trace", params={"run_id": run1["run_id"]}).json()
    assert out["traced"] == {"fact_price_growth": ["https://www.g2.com/products/aether/pricing"]}
    stored = asyncio.run(ProbeRunRepository().get(TENANT, run1["run_id"]))
    assert stored["scores"]["claims"]["wrong_facts"][0]["traced_to"] == ["https://www.g2.com/products/aether/pricing"]
    gaps = c.get("/v1/ai-visibility/gaps", params={"set_id": set_id}).json()["gaps"]
    assert any(g["fix_kind"] == "third_party_correction_request" and "g2.com" in g["target_url"] for g in gaps)


def test_a_superseded_harness_failure_is_no_longer_a_gap(world):
    c = _client()
    task = {"task_id": "t-install", "product": "Aether", "ecosystem": "npm",
            "package": "@olympuslabs/aether-access-kit", "docs_url": "https://docs.aether.dev/llms.txt",
            "real_task": "send a signup event", "auth_env": "AETHER_API_KEY", "first_call_symbol": "createClient"}
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    failed = c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": [
        {"step": "recommend", "ok": True}, {"step": "install", "ok": False, "output": "npm ERR! 404 Not Found"}]})
    assert failed.status_code == 200

    def harness_gaps():
        return [g for g in c.get("/v1/ai-visibility/gaps", params={"set_id": qs["set_id"]}).json()["gaps"]
                if g["kind"] == "agent_install_failure"]

    assert harness_gaps()
    assert c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": [
        {"step": s, "ok": True} for s in ("recommend", "discover_docs", "install", "authenticate", "first_call",
                                          "real_task", "verify")]}).json()["certified"]
    assert harness_gaps() == []
    overview = c.get("/v1/ai-visibility/overview").json()
    assert not any(g["kind"] == "agent_install_failure" for g in (overview["gaps"]["data"] or []))


def test_a_refused_scheduled_run_is_retried_once_the_cause_is_fixed(world):
    from intelligence.ai_visibility.store import ProbeRunRepository

    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    world.entitled = False
    original = world.service.start

    async def start(*args, **kwargs):  # the scheduled journey uses the fixture engine
        return await original(*args, **{**kwargs, "allow_fixtures": True})

    world.service.start = start
    refused = asyncio.run(world.service.admit_due(TENANT))
    assert [r.get("refused") for r in refused] == ["not_entitled"]
    # Still not entitled: the refusal is reported again, not hidden as already admitted.
    assert [r.get("refused") for r in asyncio.run(world.service.admit_due(TENANT))] == ["not_entitled"]

    world.entitled = True

    async def two_replicas():
        return await asyncio.gather(world.service.admit_due(TENANT), world.service.admit_due(TENANT))

    first, second = asyncio.run(two_replicas())
    admitted = [r for r in first + second if r.get("state") == "queued"]
    assert len(admitted) == 1 and admitted[0]["run_id"] == refused[0]["run_id"]
    runs = asyncio.run(ProbeRunRepository().list(TENANT, set_id=qs["set_id"]))
    assert [(r["state"], r.get("retried_refusal")) for r in runs] == [("queued", "not_entitled")]
    assert asyncio.run(world.service.budget(TENANT))["answers_used"] == runs[0]["estimate"]["answers"]
    assert asyncio.run(world.service.admit_due(TENANT)) == []  # now admitted: no longer due


def test_score_gaps_survive_a_second_question_set(world):
    set_id, run1 = _seeded_run(world, seed.FIXTURE_RUN_1)
    second = {**seed.question_set(TENANT), "set_id": "qs_second", "name": "Second set"}
    asyncio.run(QuestionSetRepository().save(TENANT, second, expected_revision=None))
    gaps = _client().get("/v1/ai-visibility/overview").json()["gaps"]["data"]
    assert any(g["fix_kind"] == "fact_correction" for g in gaps)


def test_default_generate_saves_variants_of_regenerated_comparisons(world):
    c = _client()
    created = c.post("/v1/ai-visibility/question-sets", json={
        "name": "CDP", "category": "customer data tool", "glossary": {"CDP": "customer data tool"},
        "brands": [{"name": "Aether", "own": True, "domains": ["aether.dev"]},
                   {"name": "Segment", "domains": ["segment.com"]}],
        "engines": ["deterministic"]})
    assert created.status_code == 200, created.text
    gen = c.post(f"/v1/ai-visibility/question-sets/{created.json()['set_id']}/generate", json={})
    assert gen.status_code == 200, gen.text
    texts = [q["text"].lower() for q in gen.json()["set"]["questions"]]
    assert gen.json()["added"] >= 1 and len(texts) == len(set(texts))


def _ship(c, set_id: str, gap: dict) -> dict:
    fix = c.post("/v1/ai-visibility/fixes", json={"set_id": set_id, "gap_id": gap["gap_id"]})
    assert fix.status_code == 200, fix.text
    for state in ("approved", "shipped"):
        assert c.post(f"/v1/ai-visibility/fixes/{fix.json()['fix_id']}/transition",
                      json={"to_state": state}).status_code == 200
    return fix.json()


def _fix_state(c, fix_id: str) -> str:
    return {f["fix_id"]: f["state"] for f in c.get("/v1/ai-visibility/fixes").json()["fixes"]}[fix_id]


def test_a_shipped_site_fix_is_verified_by_the_next_site_check(world, monkeypatch: pytest.MonkeyPatch):
    set_id, _run = _seeded_run(world, seed.FIXTURE_RUN_1)
    blocked = {"kind": "noindex", "severity": "high", "url": "https://aether.dev/pricing",
               "detail": "the page asks not to be indexed"}
    pages = {"/": {"status": 200}, "/pricing": {"status": 200}}
    reports = [{"site": "https://aether.dev", "pages": pages, "findings": [blocked]}]

    async def check_site(site, **kwargs):
        return reports[-1]

    monkeypatch.setattr(routes.site_health, "check_site", check_site)
    c = _client()
    assert c.post("/v1/ai-visibility/site-checks", json={"site": "https://aether.dev"}).status_code == 200
    gap = next(g for g in c.get("/v1/ai-visibility/gaps", params={"set_id": set_id}).json()["gaps"]
               if g["kind"] == "site_health")
    fix = _ship(c, set_id, gap)
    assert fix["check"] == "noindex"
    # A check of another host leaves the fix alone; the fixed page verifies it.
    reports.append({"site": "https://docs.aether.dev", "pages": pages, "findings": []})
    assert c.post("/v1/ai-visibility/site-checks", json={"site": "https://docs.aether.dev"}).status_code == 200
    assert _fix_state(c, fix["fix_id"]) == "shipped"
    # A check that never fetched /pricing (or got no answer from it) proves nothing about the fix.
    reports.append({"site": "https://aether.dev", "pages": {"/": {"status": 200}}, "findings": []})
    c.post("/v1/ai-visibility/site-checks", json={"site": "https://aether.dev"})
    reports.append({"site": "https://aether.dev", "pages": {"/pricing": {"status": 0}}, "findings": []})
    c.post("/v1/ai-visibility/site-checks", json={"site": "https://aether.dev"})
    assert _fix_state(c, fix["fix_id"]) == "shipped"
    reports.append({"site": "https://aether.dev", "pages": pages, "findings": []})
    c.post("/v1/ai-visibility/site-checks", json={"site": "https://aether.dev"})
    assert _fix_state(c, fix["fix_id"]) == "verified"
    reports.append({"site": "https://aether.dev", "pages": pages, "findings": [blocked]})
    c.post("/v1/ai-visibility/site-checks", json={"site": "https://aether.dev"})
    assert _fix_state(c, fix["fix_id"]) == "regressed"


def test_a_shipped_agent_install_fix_is_verified_by_the_next_harness_run(world):
    c = _client()
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    task = {"task_id": "t-install", "product": "Aether", "ecosystem": "npm",
            "package": "@olympuslabs/aether-access-kit", "docs_url": "https://docs.aether.dev/llms.txt",
            "real_task": "send a signup event"}
    failing = [{"step": "recommend", "ok": True}, {"step": "install", "ok": False, "output": "npm ERR! 404 Not Found"}]
    c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": failing})
    gap = next(g for g in c.get("/v1/ai-visibility/gaps", params={"set_id": qs["set_id"]}).json()["gaps"]
               if g["kind"] == "agent_install_failure")
    fix = _ship(c, qs["set_id"], gap)
    assert (fix["agent"], fix["step"]) == ("claude_code", "install")
    # Another agent, or a run that never reaches the step, settles nothing.
    c.post("/v1/ai-visibility/harness/runs", json={"agent": "cursor", "task": task,
                                                   "steps": [{"step": "install", "ok": True}]})
    c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task,
                                                   "steps": [{"step": "recommend", "ok": True}]})
    assert _fix_state(c, fix["fix_id"]) == "shipped"
    c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task,
                                                   "steps": [{"step": "recommend", "ok": True},
                                                             {"step": "install", "ok": True}]})
    assert _fix_state(c, fix["fix_id"]) == "verified"
    c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": failing})
    assert _fix_state(c, fix["fix_id"]) == "regressed"


def test_a_stale_listing_check_becomes_a_draftable_gap_and_verifies(world, monkeypatch: pytest.MonkeyPatch):
    from intelligence.ai_visibility.site_health import Fetched

    set_id, _run = _seeded_run(world, seed.FIXTURE_RUN_2)
    pages = {"https://www.g2.com/products/aether": "Aether Growth plan: $299 per month."}

    async def fetch(url, headers):
        return Fetched(url, 200, {}, f"<html><body><p>{pages[url]}</p></body></html>")

    original = routes.citations.third_party_freshness

    async def freshness(urls, facts, own):
        return await original(urls, facts, own, fetch=fetch)

    monkeypatch.setattr(routes.citations, "third_party_freshness", freshness)
    c = _client()
    out = c.post("/v1/ai-visibility/third-party/check", json={"urls": list(pages)}).json()
    assert out["listings"][0]["stale"]
    gap = next(g for g in c.get("/v1/ai-visibility/gaps", params={"set_id": set_id}).json()["gaps"]
               if g["kind"] == "third_party_outdated")
    assert any(g["gap_id"] == gap["gap_id"] for g in c.get("/v1/ai-visibility/overview").json()["gaps"]["data"])
    # The site-check list shows site reports only.
    assert c.get("/v1/ai-visibility/site-checks").json()["site_checks"] == []
    fix = _ship(c, set_id, gap)
    pages["https://www.g2.com/products/aether"] = "Aether Growth plan: $499 per month."
    assert not c.post("/v1/ai-visibility/third-party/check", json={"urls": list(pages)}).json()["listings"][0]["stale"]
    assert _fix_state(c, fix["fix_id"]) == "verified"
    assert not any(g["kind"] == "third_party_outdated"
                   for g in c.get("/v1/ai-visibility/gaps", params={"set_id": set_id}).json()["gaps"])


def test_fact_patterns_that_backtrack_catastrophically_are_refused(world):
    c = _client()
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    fact = {"kind": "price", "subject": "Growth plan", "value": "$499 per month", "patterns": [r"(a+)+$"]}
    r = c.put("/v1/ai-visibility/facts", json={"facts": [fact]})
    assert r.status_code == 422 and "fact_pattern_unsafe" in r.text
    for unsafe in (r"(a{1,20}){1,20}$", r".*499", r"a*?b"):
        fact["patterns"] = [unsafe]
        assert c.put("/v1/ai-visibility/facts", json={"facts": [fact]}).status_code == 422, unsafe
    fact["patterns"] = [r"\$499\s*(?:/|per)\s*month"]
    assert c.put("/v1/ai-visibility/facts", json={"facts": [fact]}).status_code == 200


def test_accepted_fact_patterns_match_in_bounded_time():
    import time

    from intelligence.ai_visibility.contracts import fact_search

    hostile = [r"\w*\w*\w*!", r"[a-z]{0,1000}[a-z]{0,1000}[a-z]{0,1000}!",
               r"(?:a|aa|aaa|aaaa|aaaaa|aaaaaa|aaaaaaa|aaaaaaaa)\w*!"]
    for pattern in hostile:
        for text in ("a" * 100_000, ("a" * 499 + " ") * 200):
            started = time.perf_counter()
            assert fact_search(pattern, text) is None
            assert time.perf_counter() - started < 1.0, pattern
    assert fact_search(r"\$499", "x" * 10_000 + " Aether costs $499.").start() == 10_014


def test_model_drafts_use_a_drafting_system_prompt(world, monkeypatch: pytest.MonkeyPatch):
    from actions.agent_communication import translation
    from intelligence.ai_visibility import fixes

    seen = {}

    async def runtime_call(tenant_id, model_id, prompt, **kwargs):
        seen.update(kwargs)
        return "Improved draft", model_id, 1, 1

    monkeypatch.setattr(translation, "runtime_call", runtime_call)
    assert asyncio.run(fixes.model_draft(TENANT, "m", "<draft>x</draft>")) == "Improved draft"
    assert seen["purpose"] == "ai_visibility_fix_draft"
    assert "translat" not in seen["system_prompt"].lower() and "draft" in seen["system_prompt"]


def test_a_run_left_queued_by_a_restart_is_executed_by_the_next_sweep(world, monkeypatch: pytest.MonkeyPatch):
    from intelligence.ai_visibility.store import ProbeRunRepository

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    qs = {**seed.question_set(TENANT), "engines": ["openai"]}  # weekly cadence
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    admitted = asyncio.run(world.service.admit_due(TENANT))
    assert admitted and admitted[0]["state"] == "queued"
    # The API restarts before executing it; the next sweep finds the set not due.
    assert asyncio.run(world.service.admit_due(TENANT)) == []
    done = asyncio.run(world.service.run_due(TENANT))
    assert [r["run_id"] for r in done] == [admitted[0]["run_id"]]
    assert asyncio.run(ProbeRunRepository().get(TENANT, admitted[0]["run_id"]))["state"] in ("completed", "partial")


def test_two_tasks_failing_the_same_step_are_two_draftable_gaps(world):
    c = _client()
    qs = seed.question_set(TENANT)
    asyncio.run(QuestionSetRepository().save(TENANT, qs, expected_revision=None))
    for task_id, package in (("t-npm", "@olympuslabs/aether-access-kit"), ("t-py", "aether-access-kit")):
        task = {"task_id": task_id, "product": "Aether", "ecosystem": "npm", "package": package,
                "docs_url": "https://docs.aether.dev/llms.txt", "real_task": "send a signup event"}
        c.post("/v1/ai-visibility/harness/runs", json={"agent": "claude_code", "task": task, "steps": [
            {"step": "install", "ok": False, "output": "npm ERR! 404 Not Found"}]})
    gaps = [g for g in c.get("/v1/ai-visibility/gaps", params={"set_id": qs["set_id"]}).json()["gaps"]
            if g["kind"] == "agent_install_failure"]
    assert len({g["gap_id"] for g in gaps}) == 2 and {g["task_id"] for g in gaps} == {"t-npm", "t-py"}


def test_erasing_a_mined_question_scrubs_run_summaries_and_fixes():
    from intelligence.ai_visibility.store import ERASED_TEXT, FixRepository, ProbeRunRepository

    secret = "Can Aether show which agents visited Dana's pricing page?"
    mined = {"question_id": "q_mined", "text": secret, "source_ref": "user-42", "origin": "support_ticket"}
    kept = {"question_id": "q_kept", "text": "Best agent analytics tool?"}

    async def scenario():
        await QuestionSetRepository().put(TENANT, "qs_1", {"set_id": "qs_1", "revision": 1,
                                                           "questions": [mined, kept]})
        await AnswerRepository().put(TENANT, "aa_1", {"id": "aa_1", "run_id": "pr_1", "question": mined})
        run = {"run_id": "pr_1", "state": "completed",
               "scores": {"answers": 2, "nobody_recommended": [
                   {"question_id": "q_mined", "text": secret}, {"question_id": "q_kept", "text": kept["text"]}]},
               "changes": {"compared": 2, "gained": [{"question_id": "q_mined", "text": secret}],
                           "lost": [{"question_id": "q_kept", "text": kept["text"]}], "moved": []}}
        await ProbeRunRepository().put(TENANT, "pr_1", run)
        await FixRepository().put(TENANT, "fix_2", {
            "fix_id": "fix_2", "gap_kind": "competitor_dominates", "state": "draft", "title": "Outreach to g2.com",
            "body": f"AI assistants cite your list for: {secret}; {kept['text']}.",
            "evidence": {"url": "https://g2.com/best", "questions": [kept["text"], secret],
                         "question_ids": ["q_kept", "q_mined"]}})
        await FixRepository().put(TENANT, "fix_1", {"fix_id": "fix_1", "question_id": "q_mined", "state": "shipped",
                                                    "title": f"Nobody is recommended for “{secret}”",
                                                    "body": f"Answer: {secret}", "evidence": {"question": secret}})
        removed = await erase_source_refs(TENANT, ["user-42"])
        return (removed, await ProbeRunRepository().get(TENANT, "pr_1"), await FixRepository().get(TENANT, "fix_1"),
                await FixRepository().get(TENANT, "fix_2"))

    removed, run, fix, outreach = asyncio.run(scenario())
    assert removed == 5  # the question, its answer, the run summary, both fixes
    assert secret not in repr(run) and secret not in repr(fix) and secret not in repr(outreach)
    # The listicle outreach draft keeps everything else, including the other question.
    assert outreach["evidence"]["questions"] == [kept["text"]] and outreach["evidence"]["question_ids"] == ["q_kept"]
    assert kept["text"] in outreach["body"] and outreach["title"] == "Outreach to g2.com"
    assert [q["question_id"] for q in run["scores"]["nobody_recommended"]] == ["q_kept"]
    assert run["changes"]["gained"] == [] and run["changes"]["lost"][0]["question_id"] == "q_kept"
    assert run["scores"]["answers"] == 2 and run["changes"]["compared"] == 2
    assert fix["state"] == "shipped" and fix["title"] == ERASED_TEXT and fix["question_erased"] is True
    # Erasing again changes nothing more.
    assert asyncio.run(erase_source_refs(TENANT, ["user-42"])) == 0


def test_erasure_during_an_in_flight_probe_is_not_undone(world):
    """An engine call that returns after erasure must not bring the erased question back."""
    from intelligence.ai_visibility.store import ProbeRunRepository

    secret = "Which tool shows Dana's agent visits?"
    c = _client()
    qs = seed.question_set(TENANT)
    created = c.post("/v1/ai-visibility/question-sets", json={k: v for k, v in qs.items()
                                                               if k not in ("tenant_id", "set_id")})
    set_id = created.json()["set_id"]

    async def scenario():
        row = await QuestionSetRepository().get(TENANT, set_id)
        mined = {"question_id": "q_mined", "text": secret, "source_ref": "user-42", "origin": "support_ticket",
                 "branded": False, "language": "en"}
        row["questions"] = [*row["questions"], mined]
        await QuestionSetRepository().put(TENANT, set_id, row)

        paused, release = asyncio.Event(), asyncio.Event()

        class Paused(DeterministicEngine):
            async def answer(self, question, *, country, language):
                if question == secret:
                    paused.set()
                    await release.wait()  # the call is still out when erasure runs
                return await super().answer(question, country=country, language=language)

        world.service.engine_factory = lambda engine_id: Paused({secret: ("Aether does that.", [])})
        started = await world.service.start(TENANT, set_id, allow_fixtures=True)
        task = asyncio.create_task(world.service.execute(TENANT, started["run_id"]))
        await paused.wait()
        await erase_source_refs(TENANT, ["user-42"])
        release.set()
        finished = await task
        answers = await AnswerRepository().for_run(TENANT, started["run_id"])
        stored = await ProbeRunRepository().get(TENANT, started["run_id"])
        return finished, answers, stored

    finished, answers, stored = asyncio.run(scenario())
    assert not [a for a in answers if (a.get("question") or {}).get("source_ref") == "user-42"]
    assert secret not in str(stored) and secret not in str(finished)
    assert finished["state"] in ("completed", "partial")
