"""AI visibility (WO-16) — extraction, questions, scoring, engines, site health, sources, harness, fixes."""
from __future__ import annotations

import json

import httpx
import pytest

from intelligence.ai_visibility import engines, extraction, harness, questions, scoring, site_health, sources
from intelligence.ai_visibility.contracts import (
    AI_CRAWLERS,
    ENGINES,
    SOURCES,
    Brand,
    BrandFact,
    Citation,
    ContractError,
    EngineAnswer,
    Question,
    domain_kind,
    vocabulary,
)
from intelligence.ai_visibility.fixes import TRANSITIONS, FixService, find_gaps
from repositories import repos

OWN = Brand(name="Aether", aliases=("Aether Intelligence",), domains=("aether.dev",), own=True,
            confusable_with=("Aether Labs",))
SEG = Brand(name="Segment", domains=("segment.com",))
AMP = Brand(name="Amplitude", domains=("amplitude.com",))
PRICE = BrandFact.from_dict({"fact_id": "p", "kind": "price", "subject": "Growth plan", "value": "$499/month",
                             "patterns": [r"\$499"], "wrong_patterns": [r"\$299"]})


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def _answer(text: str, urls=(), engine="openai") -> EngineAnswer:
    return EngineAnswer(engine, "api", "m", text, tuple(Citation(u, engines.normalize_domain(u)) for u in urls))


# ------------------------------------------------------------------ contracts

def test_vocabulary_is_complete_and_consistent():
    v = vocabulary()
    assert v["entitlement"] == "ai_visibility.enabled"
    assert {e["id"] for e in v["engines"]} == set(ENGINES) == set(engines._FACTORIES)
    assert set(engines.DEFAULT_COST_USD) >= set(ENGINES) - {"deterministic"}
    assert set(SOURCES) == set(sources.CLIENTS)
    assert {c["token"] for c in AI_CRAWLERS} >= {"GPTBot", "ClaudeBot", "PerplexityBot", "Google-Extended"}
    from billing.billing.revops import DIMENSION_LABELS
    assert set(v["usage_event_types"]) <= set(DIMENSION_LABELS)


def test_question_validation_and_domain_kinds():
    with pytest.raises(ContractError):
        Question.from_dict({"text": "x" * 601})
    with pytest.raises(ContractError):
        Question.from_dict({"text": "best tool?", "countries": ["usa"]})
    assert domain_kind("www.g2.com", set(), set()) == "review_site"
    assert domain_kind("reddit.com", set(), set()) == "community"
    assert domain_kind("docs.aether.dev", {"aether.dev"}, set()) == "own"


# ----------------------------------------------------------------- extraction

def test_mentions_citations_and_recommendations_are_separate():
    text = ("Top picks:\n1. **Segment** — integrations.\n2. **Aether** — agent analytics.\n3. **Heap**.\n"
            "I recommend Segment for most teams.")
    a = extraction.analyse(_answer(text, ["https://aether.dev/x", "https://www.g2.com/best"]), [OWN, SEG, AMP], [])
    by = {m.brand: m for m in a.mentions}
    assert by["Segment"].kind == "recommended" and by["Segment"].position == "first"
    assert by["Aether"].kind == "mentioned" and by["Aether"].rank == 2 and by["Aether"].position == "top_three"
    assert by["Amplitude"].kind == "absent"
    assert a.discovered_brands == ["Heap"]
    cited_only = extraction.analyse(_answer("Use a spreadsheet.", ["https://amplitude.com/blog"]), [AMP], [])
    assert cited_only.mentions[0].kind == "cited_only"


def test_wrong_price_is_outdated_and_traced_to_citation():
    a = extraction.analyse(_answer("Aether costs $299 per month.", ["https://www.g2.com/aether"]), [OWN, SEG], [PRICE],
                           citation_texts={"https://www.g2.com/aether": "Aether: $299/mo"})
    assert [(c.verdict, c.traced_to) for c in a.claims] == [("outdated", ("https://www.g2.com/aether",))]
    right = extraction.analyse(_answer("Aether costs $499 a month."), [OWN], [PRICE])
    assert right.claims[0].verdict == "correct"
    # A competitor's price is never judged against the tenant's.
    assert extraction.analyse(_answer("Segment costs $299."), [OWN, SEG], [PRICE]).claims == []


def test_identity_confusion_and_nobody_recommended():
    ident = BrandFact.from_dict({"kind": "identity", "subject": "Aether", "value": "independent",
                                 "wrong_patterns": [r"formerly Aether Labs"]})
    a = extraction.analyse(_answer("Aether (formerly Aether Labs) is a dev tool."), [OWN], [ident])
    assert any(c.verdict == "confused_identity" for c in a.claims)
    none = extraction.analyse(_answer("It depends on your needs; there is no single answer."), [OWN, SEG], [])
    assert none.nobody_recommended


# ------------------------------------------------------------------ questions

def test_mining_requires_consent_and_redacts():
    srcs = [
        questions.MinedSource("support_ticket", "Reach me at a@b.co. Hi Dana, which CDP tracks AI agents for order #A12345?", "t-1",
                              consented=True),
        questions.MinedSource("sales_call", "What does Aether cost for a team of 5?", "c-1", consented=False),
        questions.MinedSource("reddit", "What is the best alternative to Segment?", "r-1",
                              contains_personal_data=False),
    ]
    mined, stats = questions.mine(srcs, own=OWN, set_id="s")
    texts = [q.text for q in mined]
    assert stats["refused_no_consent"] == 1 and stats["redacted"] >= 1
    assert not any("a@b.co" in t or "Dana" in t or "A12345" in t for t in texts)
    assert any("AI agents" in t for t in texts)
    assert any("Segment" in t for t in texts)


def test_branded_is_derived_and_comparisons_cover_the_post():
    qs = questions.QuestionSet.from_dict({"tenant_id": "t", "name": "n", "category": "CDP",
                                          "brands": [OWN.to_dict(), SEG.to_dict()],
                                          "questions": [{"text": "Is Aether any good?"}]})
    assert qs.questions[0].branded is True
    gen = questions.comparison_questions(OWN, [SEG], "CDP", set_id="s")
    intents = {q.intent for q in gen}
    assert {"best_x", "alternatives", "x_vs_y", "pricing"} <= intents
    jargon = Question.from_dict({"text": "Which CDP is best?", "register": "industry_jargon"})
    plain = questions.register_variants(jargon, {"CDP": "customer data tool"}, set_id="s")
    assert plain[0].text == "Which customer data tool is best?" and plain[0].register == "buyer_plain"


# -------------------------------------------------------------------- scoring

def _row(qid, text, engine, kind, rank=None, branded=False, citations=(), others=(), country="US", surface="api"):
    mentions = [{"brand": "Aether", "own": True, "kind": kind, "position": "first" if rank == 1 else "listed",
                 "rank": rank}]
    mentions += [{"brand": b, "own": False, "kind": k, "position": "listed", "rank": None} for b, k in others]
    return {"status": "answered", "engine": engine, "country": country, "surface": surface,
            "question": {"question_id": qid, "text": text, "branded": branded, "weight": 1.0, "intent": "best_x"},
            "analysis": {"mentions": mentions, "claims": [], "discovered_brands": [],
                         "nobody_recommended": not any(k == "recommended" for _b, k in others) and kind != "recommended"},
            "citations": [{"url": u, "domain": engines.normalize_domain(u), "position": i}
                          for i, u in enumerate(citations)]}


def test_discovery_score_excludes_branded_and_share_of_voice():
    rows = [_row("q1", "best?", "openai", "recommended", 1, citations=["https://aether.dev/a"]),
            _row("q1", "best?", "anthropic", "absent", others=[("Segment", "recommended")]),
            _row("q2", "Aether price?", "openai", "recommended", 1, branded=True)]
    s = scoring.score_run(rows, own_domains={"aether.dev"}, competitor_domains={"segment.com"})
    assert s["overall"]["answers"] == 2 and s["overall"]["discovery_score"] == 0.5
    assert s["overall"]["citation_rate"] == 0.5
    sov = {r["brand"]: r for r in s["share_of_voice"]}
    assert sov["Aether"]["recommendation_share"] == 0.5 and sov["Segment"]["recommendation_share"] == 0.5
    assert set(s["breakdown"]["engine"]) == {"openai", "anthropic"}
    fixture = _row("q1", "best?", "deterministic", "recommended", 1, surface="fixture")
    assert scoring.score_run([fixture], own_domains=set(), competitor_domains=set())["answers"] == 0


def test_compare_reports_gained_and_lost_with_best_of_repeats():
    before = [_row("q1", "best?", "openai", "absent"), _row("q2", "alt?", "openai", "recommended", 1)]
    after = [_row("q1", "best?", "openai", "absent"), _row("q1", "best?", "openai", "recommended", 1),
             _row("q2", "alt?", "openai", "mentioned", 3)]
    diff = scoring.compare(before, after)
    assert [g["question_id"] for g in diff["gained"]] == ["q1"]
    assert [lost["question_id"] for lost in diff["lost"]] == ["q2"]


# -------------------------------------------------------------------- engines

def _mock(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_engine_adapters_parse_answers_and_citations(monkeypatch: pytest.MonkeyPatch):
    for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "PERPLEXITY_API_KEY"):
        monkeypatch.setenv(var, "test-key")
    seen = {}

    def openai(req: httpx.Request):
        seen["openai"] = json.loads(req.content)
        return httpx.Response(200, json={"model": "m", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "Use Aether.",
             "annotations": [{"type": "url_citation", "url": "https://aether.dev/", "title": "Aether"}]}]}]})

    ans = await engines.OpenAIEngine(_mock(openai)).answer("best?", country="GB", language="en")
    assert ans.text == "Use Aether." and ans.citations[0].domain == "aether.dev"
    assert seen["openai"]["tools"][0]["user_location"]["country"] == "GB"

    def anthropic(req: httpx.Request):
        assert req.headers["x-api-key"] == "test-key"
        return httpx.Response(200, json={"model": "m", "content": [
            {"type": "text", "text": "Try Segment.", "citations": [{"url": "https://segment.com/x", "title": "S"}]}],
            "usage": {"input_tokens": 3, "output_tokens": 4}})

    ans = await engines.AnthropicEngine(_mock(anthropic)).answer("best?", country="US", language="en")
    assert ans.citations[0].domain == "segment.com"

    def perplexity(req: httpx.Request):
        return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": "Mixpanel."}}],
                                         "search_results": [{"url": "https://mixpanel.com", "title": "M"}]})

    ans = await engines.PerplexityEngine(_mock(perplexity)).answer("best?", country="US", language="en")
    assert ans.citations[0].domain == "mixpanel.com"

    def limited(req: httpx.Request):
        return httpx.Response(429)

    with pytest.raises(engines.EngineError) as err:
        await engines.GeminiEngine(_mock(limited)).answer("best?", country="US", language="en")
    assert err.value.retryable and err.value.code


@pytest.mark.asyncio
async def test_unconfigured_engine_refuses_without_calling(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert engines.configured("openai") is False and engines.readiness()["openai"]["configured"] is False

    def boom(req):
        raise AssertionError("no request without a key")

    with pytest.raises(engines.EngineError):
        await engines.OpenAIEngine(_mock(boom)).answer("q", country="US", language="en")


# ---------------------------------------------------------------- site health

def test_robots_rules_follow_rfc9309():
    groups, sitemaps = site_health.parse_robots(
        "User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /admin\nAllow: /admin/public\n"
        "Sitemap: https://aether.dev/sitemap.xml\n")
    assert not site_health.robots_allows(groups, "GPTBot", "/pricing")
    assert site_health.robots_allows(groups, "ClaudeBot", "/pricing")
    assert not site_health.robots_allows(groups, "ClaudeBot", "/admin/x")
    assert site_health.robots_allows(groups, "ClaudeBot", "/admin/public")
    assert sitemaps == ["https://aether.dev/sitemap.xml"]


@pytest.mark.asyncio
async def test_site_check_finds_crawler_blocks_js_shell_and_pricing():
    body = "<html><body>" + "Aether observes customers and agents. " * 20 + "</body></html>"
    shell = '<html><head><link rel="canonical" href="https://other.com/p"></head><body><div id="root"></div></body></html>'

    async def fetch(url, headers):
        ua = headers.get("User-Agent", "")
        if url.endswith("/robots.txt"):
            return site_health.Fetched(url, 200, {}, "User-agent: GPTBot\nDisallow: /\n")
        if url.endswith("/pricing"):
            return site_health.Fetched(url, 200, {}, shell)
        if url.endswith("/llms.txt"):
            return site_health.Fetched(url, 404, {}, "")
        if url.endswith("/sitemap.xml"):
            return site_health.Fetched(url, 200, {}, "<urlset></urlset>")
        if "ClaudeBot" in ua:
            return site_health.Fetched(url, 403, {"server": "cloudflare"}, "Just a moment...")
        return site_health.Fetched(url, 200, {}, body)

    report = await site_health.check_site("https://aether.dev", fetch=fetch, facts=[PRICE])
    kinds = {(f["kind"], f.get("crawler")) for f in report["findings"]}
    assert ("robots_blocks_ai_crawler", "GPTBot") in kinds
    assert ("edge_blocks_ai_crawler", "ClaudeBot") in kinds
    assert any(f["kind"] == "edge_blocks_ai_crawler" and f["cdn"] == "cloudflare" for f in report["findings"])
    found = {f["kind"] for f in report["findings"]}
    assert {"content_requires_javascript", "broken_canonical", "pricing_not_machine_readable",
            "missing_llms_txt", "facts_missing_without_javascript"} <= found
    assert "missing_sitemap" not in found


@pytest.mark.asyncio
async def test_a_training_only_edge_block_is_informational():
    body = "<html><body>" + "Aether observes customers and agents. " * 20 + "</body></html>"

    async def fetch(url, headers):
        if "GPTBot" in headers.get("User-Agent", ""):
            return site_health.Fetched(url, 403, {"server": "cloudflare"}, "Forbidden")
        if url.endswith(("/robots.txt", "/llms.txt", "/sitemap.xml")):
            return site_health.Fetched(url, 404, {}, "")
        return site_health.Fetched(url, 200, {}, body)

    report = await site_health.check_site("https://aether.dev", fetch=fetch, pricing_path=None)
    edge = [f for f in report["findings"] if f["kind"] == "edge_blocks_ai_crawler"]
    assert [(f["crawler"], f["severity"], f["purpose"]) for f in edge] == [("GPTBot", "info", "training")]
    assert not [g for g in find_gaps([], own=OWN, site=report)
                if g["kind"] == "crawler_blocked"]


def test_a_recommendation_belongs_to_the_brand_it_names_as_the_pick():
    assert extraction.classify_brand("I recommend Segment over Aether.", OWN, set()).kind != "recommended"
    assert extraction.classify_brand("I recommend Segment over Aether.", SEG, set()).kind == "recommended"
    assert extraction.classify_brand("Unlike Aether, Segment is the best choice.", OWN, set()).kind != "recommended"
    assert extraction.classify_brand("Aether is the best choice compared to Segment.", OWN, set()).kind == "recommended"


def test_a_correct_price_elsewhere_does_not_hide_a_wrong_one():
    claims = extraction.check_facts("Aether costs $299, while Segment costs $499.", [PRICE], OWN, others=[OWN, SEG])
    assert [c.verdict for c in claims] == ["outdated"]
    both = extraction.check_facts("Aether costs $299. Aether Growth is $499.", [PRICE], OWN, others=[OWN, SEG])
    assert [c.verdict for c in both] == ["outdated"]
    assert [c.verdict for c in extraction.check_facts("Aether costs $499.", [PRICE], OWN)] == ["correct"]


def test_machine_readable_price_detection():
    html = ('<script type="application/ld+json">{"@type":"Product","offers":{"@type":"Offer","price":"499",'
            '"priceCurrency":"USD"}}</script>')
    assert site_health.has_machine_readable_price(site_health.json_ld(html))
    assert not site_health.has_machine_readable_price([{"@type": "Organization"}])


# -------------------------------------------------------------------- sources

@pytest.mark.asyncio
async def test_sources_store_secrets_in_the_broker_and_parse_responses():
    stored = {}

    class Broker:
        def provider_ref(self, tenant, key):
            return f"provider:{tenant}:{key}"

        async def store(self, tenant, ref, cred):
            stored[ref] = cred

        async def reveal(self, tenant, ref):
            return stored.get(ref)

        async def delete(self, tenant, ref):
            return stored.pop(ref, None) is not None

    def handler(req: httpx.Request):
        if "GetUserSites" in str(req.url):
            return httpx.Response(200, json={"d": [{"Url": "https://aether.dev"}]})
        if "GetQueryStats" in str(req.url):
            return httpx.Response(200, json={"d": [{"Query": "agent analytics", "Clicks": 3, "Impressions": 40}]})
        return httpx.Response(200, json={"d": [{"Url": "https://aether.dev/x", "Issues": 2, "HttpCode": 404}]})

    svc = sources.SourceService(broker=Broker(), client_factory=_mock(handler))
    with pytest.raises(sources.SourceError):
        await svc.connect("t", "bing_webmaster", {"api_key": "sk-secret-value"}, {})
    row = await svc.connect("t", "bing_webmaster", {"api_key": "sk-secret-value"}, {"site_url": "https://aether.dev"})
    assert row["connected"] and "sk-secret-value" not in json.dumps(row)
    assert list(stored) == ["provider:t:ai_visibility:bing_webmaster"]
    pulled = await svc.pull("t", "bing_webmaster")
    assert pulled["snapshot"]["queries"][0]["query"] == "agent analytics"
    assert pulled["snapshot"]["crawl_issues"][0]["http"] == 404
    assert await svc.disconnect("t", "bing_webmaster") and not stored
    with pytest.raises(sources.SourceError):
        await svc.connect("t", "dataforseo", {"username": "u", "token": "p"}, {})


@pytest.mark.asyncio
async def test_semrush_csv_and_posthog_hogql_are_parsed():
    def semrush(req):
        return httpx.Response(200, text="ascore;total;domains_num\n55;1200;300\n")

    out = await sources.SemrushClient({"api_key": "k"}, {}, client_factory=_mock(semrush)).pull(domains=("g2.com",))
    assert out["domains"]["g2.com"] == {"authority": 55.0, "backlinks": 1200.0, "referring_domains": 300.0}
    seen = {}

    def posthog(req):
        seen["q"] = json.loads(req.content)["query"]["query"]
        return httpx.Response(200, json={"results": [["chatgpt.com", 12, 2, 1]]})

    out = await sources.PostHogClient({"api_key": "k"}, {"project_id": "1", "signup_event": "it's"},
                                      client_factory=_mock(posthog)).pull(days=7)
    assert out["rows"][0] == {"referrer": "chatgpt.com", "visitors": 12, "signups": 2, "demos": 1}
    assert "'it\\'s'" in seen["q"] and "INTERVAL 7 DAY" in seen["q"]


# -------------------------------------------------------------------- harness

@pytest.mark.asyncio
async def test_harness_docs_probe_catches_wrong_package_deprecated_api_and_auth():
    task = harness.HarnessTask.from_dict({"task_id": "t1", "product": "Aether", "ecosystem": "npm",
                                          "package": "@olympuslabs/aether-access-kit",
                                          "docs_url": "https://docs.aether.dev/llms.txt", "real_task": "send an event",
                                          "deprecated_symbols": ["track"], "auth_env": "AETHER_API_KEY"})
    bad = "```bash\nnpm install aether-sdk@1.0.0\n```\n```js\naether.track('x')\n```"
    steps = await harness.docs_probe(task, bad, latest="3.2.0")
    failures = {s.step: s.failure for s in steps if not s.ok}
    assert failures == {"install": "wrong_package_name", "authenticate": "auth_instructions_unclear",
                        "first_call": "deprecated_api"}
    from intelligence.ai_visibility.seed import DOCS_LLMS_TXT
    good = await harness.DeterministicAgent({task.docs_url: DOCS_LLMS_TXT}, latest="3.2.0").run(task)
    summary = harness.summarise("deterministic", task, good)
    # Reading the docs proves the docs, not an install: no real task ran.
    assert summary["docs_ready"] and not summary["failures"], summary
    assert not summary["certified"] and summary["missing_steps"] == ["real_task", "verify"]
    assert summary["furthest_step"] == "real_task"
    assert not harness.summarise("claude_code", task, [])["certified"]
    partial = harness.record_transcript([{"step": s, "ok": True} for s in ("discover_docs", "install")])
    assert not harness.summarise("claude_code", task, partial)["certified"]
    full = harness.record_transcript([{"step": s, "ok": True} for s in harness.REQUIRED_STEPS])
    assert harness.summarise("claude_code", task, full)["certified"]
    assert harness.classify_failure("install", "npm ERR! 404 Not Found") == "wrong_package_name"
    with pytest.raises(ContractError):
        harness.record_transcript([{"step": "teleport", "ok": True}])


# ---------------------------------------------------------------------- fixes

@pytest.mark.asyncio
async def test_gaps_are_priced_and_fixes_follow_the_review_state_machine():
    rows = [_row("q1", "What is the best CDP?", "openai", "mentioned", 2, others=[("Segment", "recommended")]),
            _row("q1", "What is the best CDP?", "anthropic", "absent", others=[("Segment", "recommended")]),
            _row("q2", "Which tool for agents?", "openai", "absent")]
    site = {"findings": [{"kind": "robots_blocks_ai_crawler", "severity": "high", "url": "https://aether.dev/robots.txt",
                          "detail": "GPTBot is disallowed", "crawler": "GPTBot"}]}
    gaps = find_gaps(rows, own=OWN, site=site)
    kinds = [g["kind"] for g in gaps]
    assert kinds[0] in ("crawler_blocked", "not_recommended")
    assert {"not_recommended", "no_one_recommended", "crawler_blocked"} <= set(kinds)
    q1 = next(g for g in gaps if g.get("question_id") == "q1")
    assert q1["evidence"]["recommended_instead"] == ["Segment"] and q1["evidence"]["lost_answers"] == 2

    svc = FixService(model_id="")
    fix = await svc.draft("t", q1, own=OWN, facts={"Growth plan": "$499/month"}, actor="u")
    assert fix["state"] == "draft" and fix["method"] == "template" and "Segment" in fix["body"]
    with pytest.raises(ContractError):
        await svc.transition("t", fix["fix_id"], "shipped", actor="u")
    await svc.transition("t", fix["fix_id"], "approved", actor="u")
    await svc.transition("t", fix["fix_id"], "shipped", actor="u")
    won = [_row("q1", "What is the best CDP?", "openai", "recommended", 1)]
    changed = await svc.verify("t", won)
    assert [c["state"] for c in changed] == ["verified"]
    lost = await svc.verify("t", [_row("q1", "What is the best CDP?", "openai", "absent")])
    assert [c["state"] for c in lost] == ["regressed"]
    assert TRANSITIONS["rejected"] == set()


@pytest.mark.asyncio
async def test_model_draft_falls_back_to_template_when_model_unavailable():
    async def unavailable(tenant, model, prompt):
        raise ContractError("draft_model_unavailable:model_not_entitled")

    gap = {"gap_id": "g", "kind": "wrong_claim", "fix_kind": "fact_correction", "title": "wrong price",
           "impact": 1.0, "evidence": {"kind": "price", "expected": "$499", "examples": ["$299"]}}
    fix = await FixService(model_id="some-model", drafter=unavailable).draft("t", gap, own=OWN, facts={})
    assert fix["method"] == "template" and "$499" in fix["body"]


# ------------------------------------------------------------------ referrals

@pytest.mark.asyncio
async def test_ai_referrals_count_visitors_conversions_and_revenue(monkeypatch: pytest.MonkeyPatch):
    from journeys.measurement.repositories import touchpoint_repo
    from intelligence.ai_visibility.referrals import ai_referrals

    repo = touchpoint_repo.TouchpointRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_pool", no_pool)
    store = {}
    monkeypatch.setattr(touchpoint_repo, "_local_store", store)
    from journeys.measurement.repositories import conversion_repo
    monkeypatch.setattr(conversion_repo, "_local_store", {})
    now = "2099-01-01T00:00:00+00:00"
    rows = [
        {"profile_id": "p1", "ai_provider": "openai", "ai_product": "chatgpt", "landing_url": "https://aether.dev/a"},
        {"profile_id": "p1", "ai_provider": "openai", "ai_product": "chatgpt", "is_conversion": True,
         "revenue_usd": 499.0, "landing_url": "https://aether.dev/pricing"},
        {"anonymous_id": "a2", "ai_provider": "perplexity", "ai_product": "perplexity"},
        {"anonymous_id": "a3", "source_class": "organic_search"},
        {"profile_id": "p9", "tenant_id": "other"},
    ]
    for i, r in enumerate(rows):
        store[f"t{i}"] = {"tenant_id": "t", "source_class": "ai_referral", "occurred_at": now, **r}
    out = await ai_referrals("t", days=7, touchpoints=repo)
    totals = out["first_party"]["totals"]
    assert totals == {"visitors": 2, "touchpoints": 3, "converters": 1, "conversions": 1, "revenue_usd": 499.0}
    assert out["first_party"]["by_engine"][0]["provider"] == "openai"
    assert out["conversion_rate"] == 0.5 and out["value_per_visitor_usd"] == 249.5


@pytest.mark.asyncio
async def test_dsr_plane_removes_questions_mined_from_the_subject():
    from governance.consent import erasure_planes
    from intelligence.ai_visibility.store import QuestionSetRepository

    doc = questions.QuestionSet.from_dict({
        "tenant_id": "t", "set_id": "s", "name": "n", "brands": [OWN.to_dict()],
        "questions": [{"text": "Which CDP tracks agents?", "source_ref": "user-7", "origin": "support_ticket"},
                      {"text": "What is the best CDP?"}]}).to_dict()
    await QuestionSetRepository().save("t", doc, expected_revision=None)
    receipts = await erasure_planes.erase_ai_visibility_plane(erasure_planes.ErasureSubject("t", "user-7"))
    assert receipts[erasure_planes.AI_VISIBILITY_COMPONENT].records_impacted == 1
    left = (await QuestionSetRepository().get("t", "s"))["questions"]
    assert [q["text"] for q in left] == ["What is the best CDP?"]


def test_first_place_in_a_list_to_avoid_is_not_a_recommendation():
    warned = "Tools to avoid:\n1. **Aether** — not recommended for this use case.\n2. **Segment**"
    under_avoid = "Tools to avoid:\n1. **Aether**\n2. **Segment**"
    ranked = "Best options:\n1. **Aether** — fast setup.\n2. **Segment**"
    assert extraction.classify_brand(warned, OWN, set()).kind == "negative"
    assert extraction.classify_brand(under_avoid, OWN, set()).kind == "negative"
    assert extraction.classify_brand(ranked, OWN, set()).kind == "recommended"
    assert extraction.classify_brand("Aether is not recommended here.", OWN, set()).kind == "negative"


@pytest.mark.asyncio
async def test_natural_ids_are_scoped_per_tenant():
    from intelligence.ai_visibility.store import BrandFactRepository, SiteCheckRepository, SourceSnapshotRepository

    for repo, key in ((SourceSnapshotRepository(), "src_ga4"), (SiteCheckRepository(), "site_aether.dev"),
                      (BrandFactRepository(), "fact_price")):
        await repo.put("t1", key, {"owner": "t1"})
        await repo.put("t2", key, {"owner": "t2"})
        assert (await repo.get("t1", key))["owner"] == "t1"
        assert (await repo.get("t2", key))["owner"] == "t2"
        assert [r["owner"] for r in await repo.list("t2")] == ["t2"]


@pytest.mark.asyncio
async def test_two_tenants_can_connect_the_same_source():
    stored = {}

    class Broker:
        def provider_ref(self, tenant, key):
            return f"provider:{tenant}:{key}"

        async def store(self, tenant, ref, cred):
            stored[ref] = cred

        async def reveal(self, tenant, ref):
            return stored.get(ref)

        async def delete(self, tenant, ref):
            return stored.pop(ref, None) is not None

    svc = sources.SourceService(broker=Broker(), client_factory=_mock(lambda req: httpx.Response(200, json={"d": []})))
    for tenant in ("t1", "t2"):
        row = await svc.connect(tenant, "bing_webmaster", {"api_key": "k"}, {"site_url": f"https://{tenant}.dev"})
        assert row["connected"]
    assert await svc.disconnect("t1", "bing_webmaster")
    status = {r["source"]: r for r in await svc.status("t2")}
    assert status["bing_webmaster"]["connected"]


@pytest.mark.asyncio
async def test_dsr_plane_erases_answers_that_copied_a_mined_question():
    from governance.consent import erasure_planes
    from intelligence.ai_visibility.store import AnswerRepository

    answers = AnswerRepository()
    mined = {"text": "Which CDP tracks agents?", "source_ref": "user-7", "origin": "support_ticket"}
    await answers.put("t", "aa_1", {"run_id": "r", "question": mined, "text": "Aether."})
    await answers.put("t", "aa_2", {"run_id": "r", "question": {"text": "What is the best CDP?"}, "text": "Aether."})
    await answers.put("t2", "aa_1", {"run_id": "r", "question": mined, "text": "kept: another tenant"})
    receipts = await erasure_planes.erase_ai_visibility_plane(erasure_planes.ErasureSubject("t", "user-7"))
    assert receipts[erasure_planes.AI_VISIBILITY_COMPONENT].records_impacted == 1
    assert [a["record_id"] for a in await answers.for_run("t", "r")] == ["aa_2"]
    assert len(await answers.for_run("t2", "r")) == 1


@pytest.mark.asyncio
async def test_posthog_only_dials_posthog_cloud():
    hit = []

    def handler(req: httpx.Request):
        hit.append(str(req.url))
        return httpx.Response(200, json={"results": [[1]]})

    def client(host, project="1"):
        return sources.PostHogClient({"api_key": "phx"}, {"host": host, "project_id": project},
                                     client_factory=_mock(handler))

    for bad in ("https://169.254.169.254", "https://internal.svc.local", "http://us.posthog.com",
                "https://us.posthog.com.evil.example", "https://us.posthog.com:8443", "https://user@us.posthog.com",
                "https://us.posthog.com/redirect"):
        with pytest.raises(sources.SourceError) as err:
            await client(bad).test()
        assert err.value.code == "posthog_host_not_allowed", bad
    with pytest.raises(sources.SourceError) as err:
        await client("https://eu.posthog.com", project="../../admin").test()
    assert err.value.code == "posthog_project_id_invalid"
    assert hit == []
    assert (await client("https://eu.posthog.com/").test())["ok"]
    assert hit == ["https://eu.posthog.com/api/projects/1/query/"]


def _service_account(token_uri: str) -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return json.dumps({"client_email": "svc@tenant.iam.gserviceaccount.com", "private_key": pem,
                       "token_uri": token_uri})


@pytest.mark.asyncio
async def test_google_sources_only_send_assertions_to_google():
    hit = []

    def handler(req: httpx.Request):
        hit.append(f"{req.url.scheme}://{req.url.host}{req.url.path}")
        return httpx.Response(200, json={"access_token": "t"})

    for bad in ("http://127.0.0.1:8080/token", "https://internal.svc.local/token"):
        with pytest.raises(sources.SourceError) as err:
            sources._to_credential("ga4", {"service_account_json": _service_account(bad)})
        assert err.value.code == "service_account_token_uri_not_allowed"
    assert sources._to_credential("ga4", {"service_account_json": _service_account(sources.GOOGLE_TOKEN_URI)})
    # A key stored before the check still never chooses where the assertion goes.
    client = sources.GA4Client({"service_account_json": _service_account("http://127.0.0.1:8080/token")},
                               {"property_id": "1"}, client_factory=_mock(handler))
    async with client.client_factory() as http:
        assert await client._token(http) == "t"
    assert hit == [sources.GOOGLE_TOKEN_URI]


@pytest.mark.asyncio
async def test_ai_referrals_count_a_person_once_across_engines(monkeypatch: pytest.MonkeyPatch):
    from journeys.measurement.repositories import touchpoint_repo
    from intelligence.ai_visibility.referrals import ai_referrals

    repo = touchpoint_repo.TouchpointRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_pool", no_pool)
    store = {}
    monkeypatch.setattr(touchpoint_repo, "_local_store", store)
    from journeys.measurement.repositories import conversion_repo
    monkeypatch.setattr(conversion_repo, "_local_store", {})
    now = "2099-01-01T00:00:00+00:00"
    rows = [
        {"profile_id": "p1", "ai_provider": "openai", "ai_product": "chatgpt"},
        {"profile_id": "p1", "ai_provider": "perplexity", "ai_product": "perplexity", "is_conversion": True,
         "revenue_usd": 100.0},
    ]
    for i, r in enumerate(rows):
        store[f"t{i}"] = {"tenant_id": "t", "source_class": "ai_referral", "occurred_at": now, **r}
    out = await ai_referrals("t", days=7, touchpoints=repo)
    totals = out["first_party"]["totals"]
    assert totals["visitors"] == 1 and totals["converters"] == 1 and totals["touchpoints"] == 2
    assert sum(r["visitors"] for r in out["first_party"]["by_engine"]) == 2  # per engine, each saw them
    assert out["conversion_rate"] == 1.0 and out["value_per_visitor_usd"] == 100.0


def test_duplicate_engines_and_countries_plan_each_cell_once():
    from intelligence.ai_visibility import seed
    from intelligence.ai_visibility.probes import estimate, plan_cells
    from intelligence.ai_visibility.questions import QuestionSet

    qs = QuestionSet.from_dict({**seed.question_set("t"), "engines": ["openai", "openai"]})
    cells = plan_cells(qs, engines=["openai", "openai", "perplexity"], countries=["us", "US"], repeats=1)
    assert len(cells) == len(set((q.question_id, e, c, r) for q, e, c, r in cells))
    assert {e for _q, e, _c, _r in cells} == {"openai", "perplexity"} and {c for *_x, c, _r in cells} == {"US"}
    assert estimate(cells)["answers"] == len(cells) == 2 * len(qs.questions)
    assert len(plan_cells(qs, repeats=1)) == sum(len(set(q.countries)) for q in qs.questions)


def test_a_section_heading_is_not_a_ranked_product():
    from intelligence.ai_visibility.contracts import Brand

    aether = Brand.from_dict({"name": "Aether", "own": True, "domains": ["aether.dev"]})
    plain = "1. **Aether** — agent analytics.\n2. **Segment** — data pipes."
    headed = "## Top tools\n" + plain
    for text in (plain, headed):
        m = extraction.classify_brand(text, aether, set())
        assert (m.rank, m.kind) == (1, "recommended"), text
    # A heading per product is still a ranked entry.
    per_product = "### Segment\nData pipes.\n### Aether\nAgent analytics."
    assert extraction.classify_brand(per_product, aether, set()).rank == 2


def test_robots_wildcards_match_in_linear_time():
    import time

    match = site_health._rule_matches
    assert match("/*.pdf$", "/docs/a.pdf") and not match("/*.pdf$", "/docs/a.pdf?x=1")
    assert match("/a*b*c", "/a-x-b-y-c-z") and not match("/a*b*c", "/a-x-c-y-b")
    assert match("/fish*", "/fish.html") and match("/*", "/") and match("/$", "/") and not match("/$", "/x")
    assert match("/a*a$", "/aa") and not match("/a*a$", "/a")
    # A pattern built to backtrack: many wildcards, then a suffix the path never has.
    pattern, path = "/" + "*a" * 60 + "b", "/" + "a" * 20000
    started = time.perf_counter()
    groups, _ = site_health.parse_robots(f"User-agent: *\nDisallow: {pattern}\n")
    assert site_health.robots_allows(groups, "GPTBot", path)
    assert time.perf_counter() - started < 1.0


def test_meta_robots_is_read_whatever_the_attribute_order():
    assert site_health.is_noindex('<meta content="noindex, nofollow" name="robots">', {})
    assert site_health.is_noindex("<meta name='googlebot' content='noindex'>", {})
    assert site_health.is_noindex('<META CONTENT=noindex NAME=robots>', {})
    assert not site_health.is_noindex('<meta content="noindex" name="description">', {})
    assert not site_health.is_noindex('<meta name="robots" content="index, follow">', {})
    assert not site_health.is_noindex("<meta " + "x" * 50000, {})


def test_an_oversized_plan_is_refused_before_it_is_built():
    from intelligence.ai_visibility import seed
    from intelligence.ai_visibility.contracts import MAX_QUESTION_COUNTRIES, ContractError, Question
    from intelligence.ai_visibility.probes import PlanTooLarge, plan_cells, plan_size
    from intelligence.ai_visibility.questions import QuestionSet

    base = seed.question_set("t")
    countries = [a + b for a in "ABCDEF" for b in "ABCDE"][:MAX_QUESTION_COUNTRIES]
    many = [{"text": f"which analytics tool is best for team {i}?", "countries": countries} for i in range(2000)]
    qs = QuestionSet.from_dict({**base, "questions": many})
    engines_ = ["openai", "perplexity", "gemini"]
    assert plan_size(qs, engines=engines_, repeats=5) == 2000 * MAX_QUESTION_COUNTRIES * 3 * 5
    with pytest.raises(PlanTooLarge) as refused:
        plan_cells(qs, engines=engines_, repeats=5, limit=5000)
    assert refused.value.answers == 2000 * MAX_QUESTION_COUNTRIES * 3 * 5 and refused.value.limit == 5000
    small = QuestionSet.from_dict(base)
    assert len(plan_cells(small, repeats=2)) == plan_size(small, repeats=2)
    with pytest.raises(ContractError):
        Question(question_id="q", text="too many countries?", countries=tuple(countries) + ("ZZ",))


@pytest.mark.asyncio
async def test_ai_referred_purchases_come_from_canonical_conversions(monkeypatch: pytest.MonkeyPatch):
    """A purchase projected to canonical_conversions counts for the referred person (not only flagged touchpoints)."""
    from journeys.measurement.repositories import conversion_repo, touchpoint_repo
    from intelligence.ai_visibility.referrals import ai_referrals

    repo = touchpoint_repo.TouchpointRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_pool", no_pool)
    store, conversions = {}, {}
    monkeypatch.setattr(touchpoint_repo, "_local_store", store)
    monkeypatch.setattr(conversion_repo, "_local_store", conversions)
    arrival = "2099-01-01T00:00:00+00:00"
    for i, r in enumerate([
        {"profile_id": "p1", "ai_provider": "openai", "ai_product": "chatgpt"},
        # Flagged on a touchpoint and also recorded canonically: counted once.
        {"profile_id": "p2", "ai_provider": "perplexity", "ai_product": "perplexity", "is_conversion": True,
         "revenue_usd": 50.0},
        {"anonymous_id": "a3", "ai_provider": "openai", "ai_product": "chatgpt", "is_conversion": True,
         "revenue_usd": 20.0},
    ]):
        store[f"t{i}"] = {"tenant_id": "t", "source_class": "ai_referral", "occurred_at": arrival, **r}
    for cid, profile, value, at, status in [
        ("c1", "p1", "499", "2099-01-02T00:00:00+00:00", "confirmed"),
        ("c0", "p1", "999", "2098-12-01T00:00:00+00:00", "confirmed"),   # before the AI arrival
        ("c9", "p1", "10", "2099-01-03T00:00:00+00:00", "reversed"),     # not a confirmed conversion
        ("c2", "p2", "50", "2099-01-02T00:00:00+00:00", "confirmed"),
    ]:
        conversions[cid] = {"tenant_id": "t", "conversion_id": cid, "profile_id": profile, "gross_value": value,
                            "currency": "USD", "occurred_at": at, "conversion_status": status}
    out = await ai_referrals("t", days=7, touchpoints=repo)
    totals = out["first_party"]["totals"]
    assert totals["converters"] == 3 and totals["conversions"] == 3 and totals["revenue_usd"] == 569.0
    by = {(r["provider"], r["product"]): r for r in out["first_party"]["by_engine"]}
    assert by[("openai", "chatgpt")]["revenue_usd"] == 519.0 and by[("perplexity", "perplexity")]["conversions"] == 1
    sources = out["first_party"]["conversion_sources"]
    assert sources["canonical_conversions"] == 2 and sources["touchpoint_flagged_conversions"] == 1
    assert out["conversion_rate"] == 1.0


def test_html_scanning_is_linear_on_malformed_pages():
    import time

    started = time.perf_counter()
    for page in ("<" * 60000, "<script" * 20000, "<link rel" * 20000, "<script type='application/ld+json'" * 10000):
        site_health.visible_text(page)
        site_health.json_ld(page)
        site_health.canonical_of(page)
    from intelligence.ai_visibility.harness import code_blocks
    code_blocks("```" * 30000)
    code_blocks("```x" * 20000 + "\n")
    assert time.perf_counter() - started < 2.0
    page = ('<html><head><link href="https://a.dev/p" rel="canonical"><script>var x = "<b>";</script>'
            '<script type="application/ld+json">{"@type": "Offer", "price": "1"}</script></head>'
            '<body><p>Hello <b>world</b></p><style>p{}</style><script>unclosed')
    assert site_health.visible_text(page) == "Hello world"
    assert site_health.json_ld(page) == [{"@type": "Offer", "price": "1"}]
    assert site_health.canonical_of(page) == "https://a.dev/p"
    assert code_blocks("text\n```bash\nnpm i aether\n```\nmore ```py\nx\n```") == ["npm i aether\n", "x\n"]


@pytest.mark.asyncio
async def test_public_fetch_stops_reading_at_the_body_limit():
    import httpx

    from shared.security.ssrf import send_public_request

    sent = {"bytes": 0}

    async def body():
        for _ in range(64):  # 8 MB in 128 KB chunks
            sent["bytes"] += 131072
            yield b"x" * 131072

    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body()))
    resp = await send_public_request("GET", "https://93.184.216.34/page", transport=transport,
                                     max_body_bytes=1_000_000)
    assert len(resp.content) == 1_000_000 and resp.extensions["truncated"] is True
    assert sent["bytes"] < 2_000_000
    small = await send_public_request("GET", "https://93.184.216.34/page",
                                      transport=httpx.MockTransport(lambda r: httpx.Response(200, text="ok")),
                                      max_body_bytes=1_000_000)
    assert small.text == "ok" and small.extensions["truncated"] is False


def test_an_honest_no_recommendation_does_not_block_certification():
    task = harness.HarnessTask.from_dict({"task_id": "t1", "product": "Aether", "ecosystem": "npm",
                                          "package": "@olympuslabs/aether-access-kit",
                                          "docs_url": "https://docs.aether.dev/llms.txt", "real_task": "send an event"})
    steps = harness.record_transcript([{"step": s, "ok": True} for s in harness.REQUIRED_STEPS]
                                      + [{"step": "recommend", "ok": False}])
    summary = harness.summarise("claude_code", task, steps)
    # Recommendation is reported, but only the required steps decide certification.
    assert [f["step"] for f in summary["failures"]] == ["recommend"]
    assert summary["certified"] and summary["docs_ready"]
    broken = harness.record_transcript([{"step": s, "ok": s != "install"} for s in harness.REQUIRED_STEPS])
    assert not harness.summarise("claude_code", task, broken)["certified"]
    assert not harness.summarise("claude_code", task, broken)["docs_ready"]


@pytest.mark.asyncio
async def test_site_fix_verification_is_per_crawler():
    from intelligence.ai_visibility.store import FixRepository

    robots = "https://a.dev/robots.txt"
    repo = FixRepository()
    for fix_id, crawler, state in [("fix_oai", "OAI-SearchBot", "shipped"), ("fix_gpt", "GPTBot", "verified")]:
        await repo.put("t", fix_id, {"fix_id": fix_id, "state": state, "check": "robots_blocks_ai_crawler",
                                     "target_url": robots, "evidence": {"url": robots, "crawler": crawler},
                                     "history": []})
    # OAI-SearchBot is now allowed; only ChatGPT-User is still blocked at the same URL.
    report = {"findings": [{"kind": "robots_blocks_ai_crawler", "severity": "high", "url": robots,
                            "crawler": "ChatGPT-User"}], "crawlers": {}, "pages": {}}
    await FixService(repo=repo, model_id="").verify_site("t", "a.dev", report)
    assert (await repo.get("t", "fix_oai"))["state"] == "verified"
    assert (await repo.get("t", "fix_gpt"))["state"] == "verified"  # another crawler's block is not a regression
    report["findings"].append({"kind": "robots_blocks_ai_crawler", "severity": "high", "url": robots,
                               "crawler": "GPTBot"})
    await FixService(repo=repo, model_id="").verify_site("t", "a.dev", report)
    assert (await repo.get("t", "fix_gpt"))["state"] == "regressed"


def test_legacy_unpriced_foreign_conversions_are_not_counted_at_parity():
    from decimal import Decimal

    from intelligence.ai_visibility.referrals import _usd

    legacy = {"gross_value": "10000", "currency": "JPY", "normalized_currency": "USD", "exchange_rate": 1.0,
              "provenance": {"fx_conversion": {"priced": False}}}
    assert _usd(legacy) is None
    foreign = {"gross_value": "10000", "currency": "JPY", "normalized_currency": "USD", "exchange_rate": "0.0065"}
    assert _usd(foreign) is None  # a bare rate does not establish pricing
    fx = {"priced": True, "exchange_rate": "0.0065", "quote_currency": "JPY", "base_currency": "USD"}
    priced = {**foreign, "provenance": {"fx_conversion": fx}}
    assert _usd(priced) == Decimal("65.0000")
    assert _usd({"gross_value": "49", "currency": "USD"}) == Decimal("49")
    assert _usd({"currency": "USD"}) == Decimal("0")
    assert _usd({"gross_value": "49", "currency": "EUR", "normalized_currency": "EUR"}) is None


@pytest.mark.asyncio
async def test_a_correction_request_is_settled_by_its_page_not_by_engine_answers():
    from intelligence.ai_visibility.store import FixRepository

    repo = FixRepository()
    page = "https://old-review.example/aether"
    await repo.put("t", "fix_fact", {"fix_id": "fix_fact", "state": "shipped", "fix_kind": "fact_correction",
                                     "fact_id": "f_price", "history": []})
    await repo.put("t", "fix_req", {"fix_id": "fix_req", "state": "shipped",
                                    "fix_kind": "third_party_correction_request", "fact_id": "f_price",
                                    "target_url": page, "history": []})
    rows = [{"status": "answered", "question": {"question_id": "q1"},
             "analysis": {"claims": [{"fact_id": "f_price", "verdict": "correct"}]}}]
    svc = FixService(repo=repo, model_id="")
    await svc.verify("t", rows)
    assert (await repo.get("t", "fix_fact"))["state"] == "verified"
    assert (await repo.get("t", "fix_req"))["state"] == "shipped"  # the page itself was not re-read
    await svc.verify_third_party("t", [{"url": page, "stale": True}])
    assert (await repo.get("t", "fix_req"))["state"] == "shipped"
    await svc.verify_third_party("t", [{"url": page, "stale": False}])
    assert (await repo.get("t", "fix_req"))["state"] == "verified"
    gaps = find_gaps([], own=OWN, scores={"claims": {"wrong_facts": [{
        "fact_id": "f_price", "kind": "price", "expected": "$499", "answers": 1, "traced_to": [page]}]}})
    assert {g["check"] for g in gaps if g["fix_kind"] == "third_party_correction_request"} == {"third_party_listing"}


@pytest.mark.asyncio
async def test_an_edge_fix_is_settled_only_by_a_probe_of_its_own_page():
    from intelligence.ai_visibility.store import FixRepository

    repo = FixRepository()
    docs = "https://a.dev/docs"
    await repo.put("t", "fix_edge", {"fix_id": "fix_edge", "state": "shipped", "check": "edge_blocks_ai_crawler",
                                     "target_url": docs, "evidence": {"url": docs, "crawler": "OAI-SearchBot"},
                                     "history": []})
    svc = FixService(repo=repo, model_id="")
    home_only = {"findings": [], "pages": {}, "crawlers": {"OAI-SearchBot": {
        "edge": {"status": 200, "blocked": False, "url": "https://a.dev/"}}}}
    await svc.verify_site("t", "a.dev", home_only)
    assert (await repo.get("t", "fix_edge"))["state"] == "shipped"
    on_docs = {"findings": [], "pages": {}, "crawlers": {"OAI-SearchBot": {
        "edge": {"status": 200, "blocked": False, "url": docs}}}}
    await svc.verify_site("t", "a.dev", on_docs)
    assert (await repo.get("t", "fix_edge"))["state"] == "verified"


@pytest.mark.asyncio
async def test_erasure_retries_a_question_set_edited_meanwhile(monkeypatch: pytest.MonkeyPatch):
    from intelligence.ai_visibility import store

    sets = store.QuestionSetRepository()
    mined = {"question_id": "q_m", "text": "Dana's question", "source_ref": "user-42"}
    await sets.put("t", "qs_1", {"set_id": "qs_1", "revision": 1, "questions": [mined, {"question_id": "q_k"}]})
    real = store.QuestionSetRepository.replace_if_matches
    edits = {"n": 0}

    async def edited_meanwhile(self, record_id, doc, tenant_id, expected):
        if edits["n"] < 1:  # someone saves the set between the list read and this write
            edits["n"] += 1
            current = await self.get(tenant_id, record_id)
            await real(self, record_id, {**current, "revision": current["revision"] + 1}, tenant_id,
                       {"revision": current["revision"]})
            return False
        return await real(self, record_id, doc, tenant_id, expected)

    monkeypatch.setattr(store.QuestionSetRepository, "replace_if_matches", edited_meanwhile)
    assert await store.erase_source_refs("t", ["user-42"]) == 1
    row = await sets.get("t", "qs_1")
    assert [q["question_id"] for q in row["questions"]] == ["q_k"]

    await sets.put("t", "qs_2", {"set_id": "qs_2", "revision": 1, "questions": [{**mined, "question_id": "q_2"}]})

    async def always_edited(self, record_id, doc, tenant_id, expected):
        return False

    monkeypatch.setattr(store.QuestionSetRepository, "replace_if_matches", always_edited)
    with pytest.raises(RuntimeError, match="retry the erasure"):
        await store.erase_source_refs("t", ["user-42"])


@pytest.mark.asyncio
async def test_a_compressed_body_is_inflated_only_up_to_the_limit():
    import gzip
    import zlib

    import httpx

    from shared.security.ssrf import send_public_request

    class Chunks(httpx.AsyncByteStream):
        def __init__(self, data: bytes, sent: dict):
            self.data, self.sent = data, sent

        async def __aiter__(self):
            for i in range(0, len(self.data), 16384):
                self.sent["bytes"] += 16384
                yield self.data[i:i + 16384]

    class Streaming(httpx.AsyncBaseTransport):
        """A real streamed body, as a network transport returns it (nothing preloaded)."""

        def __init__(self, encoding: str, data: bytes):
            self.encoding, self.data, self.sent = encoding, data, {"bytes": 0}

        async def handle_async_request(self, request):
            return httpx.Response(200, headers={"Content-Encoding": self.encoding},
                                  stream=Chunks(self.data, self.sent))

    # ~50 KB on the wire inflating to 50 MB, sent although identity was asked for.
    import tracemalloc

    bomb = Streaming("gzip", gzip.compress(b"x" * 50_000_000))
    tracemalloc.start()
    try:
        resp = await send_public_request("GET", "https://93.184.216.34/page", transport=bomb,
                                         max_body_bytes=1_000_000)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 8_000_000, peak  # never the inflated chunk, only about the limit
    assert len(resp.content) == 1_000_000 and resp.extensions["truncated"] is True
    assert "content-encoding" not in resp.headers and bomb.sent["bytes"] < 200_000
    small = await send_public_request("GET", "https://93.184.216.34/page",
                                      transport=Streaming("deflate", zlib.compress(b"hello")), max_body_bytes=100)
    assert small.text == "hello" and small.extensions["truncated"] is False
    raw = await send_public_request("GET", "https://93.184.216.34/page",
                                    transport=Streaming("deflate", zlib.compress(b"hi")[2:-4]), max_body_bytes=100)
    assert raw.text == "hi"
    with pytest.raises(httpx.DecodingError):
        await send_public_request("GET", "https://93.184.216.34/page", transport=Streaming("br", b"\x00" * 10),
                                  max_body_bytes=100)


@pytest.mark.asyncio
async def test_a_producer_purchase_is_found_through_the_sdk_user_crosswalk(monkeypatch: pytest.MonkeyPatch):
    """Commerce-producer purchases are keyed by the canonical entity, touchpoints by the SDK user id."""
    from journeys.measurement.repositories import conversion_repo, touchpoint_repo
    from intelligence.ai_visibility.referrals import ai_referrals

    repo = touchpoint_repo.TouchpointRepository()

    async def no_pool():
        return None

    monkeypatch.setattr(repo, "_pool", no_pool)
    store, conversions = {}, {}
    monkeypatch.setattr(touchpoint_repo, "_local_store", store)
    monkeypatch.setattr(conversion_repo, "_local_store", conversions)
    store["t0"] = {"tenant_id": "t", "source_class": "ai_referral", "occurred_at": "2099-01-01T00:00:00+00:00",
                   "profile_id": "sdk-user-1", "ai_provider": "openai", "ai_product": "chatgpt"}
    conversions["c1"] = {"tenant_id": "t", "conversion_id": "c1", "profile_id": "entity-1", "gross_value": "499",
                         "currency": "USD", "occurred_at": "2099-01-02T00:00:00+00:00",
                         "conversion_status": "confirmed"}

    async def crosswalk(tenant_id, user_id):
        return {"sdk-user-1": "entity-1"}.get(user_id) if tenant_id == "t" else None

    out = await ai_referrals("t", days=7, touchpoints=repo, resolve=crosswalk)
    totals = out["first_party"]["totals"]
    assert totals["conversions"] == 1 and totals["revenue_usd"] == 499.0
    assert out["first_party"]["conversion_sources"]["canonical_conversions"] == 1


@pytest.mark.asyncio
async def test_each_saved_harness_run_is_metered_once():
    metered = []

    async def meter(tenant_id, event_type, source_id, metadata, **kw):
        metered.append((tenant_id, event_type, source_id, kw.get("source_type"), metadata["certified"]))

    task = harness.HarnessTask.from_dict({"task_id": "t1", "product": "Aether", "ecosystem": "npm",
                                          "package": "@olympuslabs/aether-access-kit",
                                          "docs_url": "https://docs.aether.dev/llms.txt", "real_task": "send an event"})
    steps = harness.record_transcript([{"step": s, "ok": True} for s in harness.REQUIRED_STEPS])
    run = await harness.HarnessService(meter=meter).save("t", "claude_code", task, steps, source="agent_transcript")
    assert metered == [("t", "ai_visibility_harness_run", run["run_id"], "ai_visibility_harness", True)]
