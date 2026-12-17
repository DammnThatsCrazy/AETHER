---
title: WO-16 — AI Visibility (Answer Engine Optimisation)
slug: plans/ai-visibility-phases
section: architecture
visibility: I
audience: [architect, dev-senior, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# WO-16 — AI Visibility (Answer Engine Optimisation)

Buyers now ask answer engines (ChatGPT, Claude, Gemini, Perplexity, Google AI
Overviews) which product to choose, and coding agents install SDKs by reading
docs. WO-16 measures how those engines describe and recommend a tenant, shows
why (the pages they cite and the claims they repeat), and drafts the fixes that
would change it. It then checks whether shipped fixes worked.

It is offered two ways:

- **as a tenant product**, under the `ai_visibility.enabled` entitlement, with
  metered probe runs;
- **with Aether as tenant zero**: Aether's own question set, competitors and
  facts ship in `intelligence/ai_visibility/seed.py` and install with
  `POST /v1/ai-visibility/question-sets/tenant-zero`.

## Decisions (2026-12-17)

| # | Decision |
|---|---|
| 1 | Customer: tenant product, and Aether as tenant zero |
| 2 | Doctrine: probe runs are their own governed class, [ADR-013](../decisions/ADR-013-measurement-probes.md), a narrow carve-out from ADR-012 |
| 3 | Scope: contracts and every slice land together on PR 919 |
| 4 | Sources: everything Aether already has (touchpoints, visiting agents, metering, the credential broker, the AX harness) plus Search Console, Bing Webmaster, GA4, PostHog, Ahrefs, Semrush, DataForSEO and SerpAPI, all read-only |
| 5 | Consumer apps: engine APIs and licensed SERP data only. No scraping of chat apps, no logged-in sessions |
| 6 | Surface: a new Visibility 360 page (`/ai-visibility`) |
| 7 | Fixes: drafts for review. Aether never publishes, opens pull requests, posts or emails |
| 8 | Coding agents: extend AX harness certification, offered to tenants too |
| 9 | Flags: on in staging, off in production |
| 10 | Billing: entitled and metered, with per-tenant monthly answer and spend caps and a dry-run estimate |
| 11 | Question data: consent-gated and redacted before storage |

## How it fits what Aether already is

| Aether surface | What WO-16 adds or reuses |
|---|---|
| Touchpoints and attribution (`journeys/measurement`) | `TouchpointRepository.ai_referrals` reads first-party `ai_referral` visits, converters and revenue by engine and landing page. This gives a value per AI visitor, which prices each gap |
| Visiting agents (agentic observability) | AI crawler and agent visits feed the referrals section and the crawler checks |
| Metering and entitlements (`billing/revops`) | Four usage types: `ai_visibility_probe_answer`, `ai_visibility_serp_lookup`, `ai_visibility_source_lookup` (pulls of Aether-funded sources), `ai_visibility_harness_run`. Model-drafted fixes are metered by the existing model runtime |
| Credential broker (provider runtime) | Source secrets are stored under `provider:{tenant}:ai_visibility:{source}` and never returned |
| Model runtime (agent communication translation) | Fix drafts use the existing entitled, budgeted, metered runtime call, and fall back to templates when it is unavailable |
| AX harness and agent entry point | The coding-agent harness certifies that an agent can find, install and run the SDK from the docs |
| DSR erasure planes | New `ai_visibility` plane; legal holds respected. A probe re-reads its set after writing an answer for a mined question and drops the answer if the question was erased meanwhile; a run that finishes after such an erasure scrubs its own summary and fixes again |
| SSRF guard | Every public fetch (site, robots, llms.txt, listings, registries) goes through `send_public_request`, streamed and cut at 2 MB (`max_body_bytes`); gzip and deflate bodies are inflated incrementally up to that limit and other content encodings are refused, so a compression bomb cannot expand in memory. HTML is scanned with patterns that stop at the next `<`, so malformed pages cannot make parsing quadratic |
| Pattern discovery / findings | Gaps are ranked findings with evidence, the same shape tenants already review |

## The checklist, mapped

Status: **built** (in code and tested in CI), **staging** (needs live
credentials or runs, after approval), **later** (a named later phase).

### Questions

| Item | Component | Status |
|---|---|---|
| Real buyer questions from sales calls, tickets, Reddit, forums, People Also Ask, Search Console | `questions.mine` with `MinedSource` (consent receipt required, redaction), People Also Ask captured from the AI Overviews SERP call, Search Console queries through `sources.py` | built |
| Best X / vs / alternatives / pricing questions | `comparison_questions` | built |
| Buyer-plain and industry-jargon variants | `register_variants` and the glossary | built |
| Branded prompts kept out of the discovery score | `branded` flag; `scoring.visibility` counts unbranded answers only | built |

### Running the engines

| Item | Component | Status |
|---|---|---|
| Many engines | `engines.py` adapters: OpenAI, Anthropic, Gemini, Perplexity, Google AI Overviews (DataForSEO SERP data), and a deterministic fixture engine | built; live keys in staging |
| Many countries | Per-question countries; a run override re-plans every question | built |
| Repeats | `repeats` per set or run | built |
| API vs consumer app | API answers are labelled `surface: api`; AI Overviews come from licensed SERP data (`surface: consumer_licensed`). Consumer chat apps are not scraped (decision 5). A licensed consumer-answer panel is a later phase | built / later |
| Cost control | Dry-run estimate, run cap, monthly answer and spend caps, refusals stored as `refused` runs | built |
| Schedules | `scheduler.py` sweeps due sets (`FEATURE_AI_VISIBILITY_SCHEDULER`) | built; staging |

### Scoring

| Item | Component | Status |
|---|---|---|
| Mentions, citations and recommendations tracked separately | `extraction.py` kinds (`recommended`, `mentioned`, `compared`, `negative`, `cited_only`, `absent`) | built |
| Position and rank | `position` and `rank` per mention; average rank | built |
| Share of voice | `share_of_voice` (recommendation and mention share) | built |
| Competitors you do not track | `discovered_competitors` | built |
| Questions where nobody is recommended | `nobody_recommended` | built |
| What changed since the last run | `compare` (gained, lost, moved) | built |
| Breakdown by engine, country, persona, intent, register, surface | `breakdown` | built |

### Sources and claims

| Item | Component | Status |
|---|---|---|
| Cited URLs and dominant domains, and why engines trust them | `citations.source_landscape` (trust reasons, authority from Ahrefs, Semrush or DataForSEO) | built |
| Listicles to get into | `listicle_targets`, with a `listicle_outreach_email` draft | built |
| Reddit and YouTube | `community_sources` | built |
| G2, Capterra, GitHub freshness | `third_party_freshness` (`POST .../third-party/check`) | built |
| Identity confusion | Identity facts with `confusable_with`; verdict `confused_identity` | built |
| Wrong claims traced to their source | `check_facts` plus `trace_wrong_claims` | built |

### Site

| Item | Component | Status |
|---|---|---|
| robots.txt and Cloudflare/edge blocks for AI crawlers | `site_health.check_site` (RFC 9309 parsing; edge probes as GPTBot, ClaudeBot, PerplexityBot and others) | built |
| Content visible without JavaScript | No-JS text and key-fact presence | built |
| AI bot logs | Visiting agents and touchpoints (first party). Raw server-log ingestion is a later phase | built / later |
| Canonical, noindex, dead and redirected URLs; sitemap; llms.txt | `check_site` findings | built |
| Machine-readable pricing | JSON-LD `Offer`/`price` check; `structured_data` fix | built |

### Fixes and outcomes

| Item | Component | Status |
|---|---|---|
| Content fixes | `fixes.py` drafts: buyer question page, comparison page, fact correction, third-party correction request, listicle outreach email, docs patch, crawler access change, render without JavaScript, structured data, benchmark publication, changelog update | built |
| Prioritised fix loop | `find_gaps` prices each gap by intent value, reach and value per AI visitor; draft → approved → shipped → verified or regressed | built |
| AI referrals, signups and demos | `referrals.ai_referrals` (first party, GA4, PostHog) | built; tenant sources in staging |

### Coding agents

| Item | Component | Status |
|---|---|---|
| Coding agents install the SDK from the docs | `harness.py`: docs probe (install commands vs registry versions), transcript certification (only a full run through `real_task` and `verify` certifies; docs-only runs report `docs_ready`), failure classes | built |
| Live agent runs on a tenant's docs | Recorded transcripts from the tenant's own runs; Aether does not run agents (ADR-013) | built |
| Formal provider-plugin certification for agents | Later phase, with the AX certification programme | later |

### Tools

| Tool | Where | Status |
|---|---|---|
| LLM APIs | `engines.py` | built; keys in staging |
| DataForSEO, SerpAPI | AI Overviews engine (DataForSEO) and `sources.py` (both) | built; keys in staging |
| Ahrefs, Semrush | `sources.py` (authority) | built; tenant keys |
| GA4, PostHog | `sources.py` and `referrals.py` | built; tenant keys |
| Search Console, Bing Webmaster | `sources.py` | built; tenant keys |
| Prompt and answer storage | `store.py` (9 tables in `storage_policies.yaml`, DSR plane) | built |

## Surfaces

- **API**: `/v1/ai-visibility/*` (see the routes module docstring and
  `docs/reference/BACKEND-API.md`).
- **Web**: Visibility 360 at `/ai-visibility`, behind the
  `ai_visibility_enabled` capability. Live runs show only when
  `ai_visibility_probes_enabled` is true.
- **Flags**: `FEATURE_AI_VISIBILITY`, `FEATURE_AI_VISIBILITY_PROBES`,
  `FEATURE_AI_VISIBILITY_SCHEDULER`, `FEATURE_AI_VISIBILITY_HARNESS`. All on
  in staging, all off in production.
- **Caps**: `AI_VISIBILITY_MONTHLY_ANSWER_CAP` (5000),
  `AI_VISIBILITY_MONTHLY_SPEND_CAP_USD` (250), `AI_VISIBILITY_RUN_ANSWER_CAP`
  (2000).

## Phases

| Phase | Scope | Gate |
|---|---|---|
| 1 — Built on PR 919 | Everything marked built above | Focused tests, the tenant-zero journey, the verification disposition |
| 2 — Staging, tenant zero | Engine and SERP keys stored through the credential form; install the tenant-zero set with live engines; one estimated, approved run; fixes drafted and reviewed | The user approves starting staging runs; the run stays inside the caps |
| 3 — Design partner | A tenant connects Search Console and GA4 or PostHog; scheduled weekly runs | Gaps and referrals agree with the tenant's own analytics |
| 4 — Later | Licensed consumer-answer panel; AI bot server-log ingestion; formal agent certification; multi-set merged scores | Each needs its own decision; the panel needs a licence |

## Acceptance

- `tests/unit/test_ai_visibility_journey.py`: tenant zero end to end through
  the routes (two runs, wrong price traced and fixed, the fix verified), caps
  refuse before any call, viewers cannot start runs, live runs are metered and
  stop at the cap.
- `tests/unit/test_ai_visibility_core.py`: extraction, mining and consent,
  scoring, engine adapters, site checks, sources, harness, gaps and fixes,
  referrals and the DSR plane.
- `apps/aether-web/src/test/component/ai-visibility-page.test.tsx`: the page
  sections, empty and error states, estimate before run, fix transitions.
