---
title: "ADR-013: Measurement Probes"
slug: decisions/adr-013-measurement-probes
section: reference
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
source_files:
  - services/api/intelligence/ai_visibility/probes.py
  - services/api/intelligence/ai_visibility/engines.py
  - services/api/intelligence/ai_visibility/site_health.py
  - services/api/intelligence/ai_visibility/fixes.py
  - services/api/intelligence/ai_visibility/harness.py
canonical_owner: platform@aether
---

# ADR-013: Measurement Probes

**Status**: Accepted. Narrow carve-out from
[ADR-012](ADR-012-observation-only-everywhere.md); ADR-012 stays in force for
everything this ADR does not name.

## Context

Tenants want to know how answer engines (ChatGPT, Claude, Gemini, Perplexity,
Google AI Overviews) describe and recommend them: who gets recommended for
their buyers' questions, which pages get cited, which claims are wrong, and
whether their site and docs can be read by AI crawlers and coding agents.

None of that can be observed passively. The only way to see an engine's answer
is to ask the engine a question. ADR-012 says Aether never "calls an API for an
agent" or "sends a message as, or for, a tenant". Asking an engine a buyer
question is an outbound call, so it needs an explicit rule rather than an
interpretation.

## Decision

A **measurement probe** is a separate class of outbound call. It is allowed
only when every condition below holds:

1. **Aether asks as Aether.** The call goes to a licensed API (an LLM
   provider's API or a licensed SERP data API) under Aether's or the tenant's
   own API account. It never logs in as a person, never drives a consumer chat
   app, never scrapes a chat product and never impersonates anyone.
2. **The question is a measurement, not an action.** The probe text is a
   buyer question from the tenant's question set. The answer is stored as
   evidence. Nothing in the answer is executed, followed or forwarded.
3. **It is entitled, capped and metered.** The tenant holds the
   `ai_visibility.enabled` entitlement; every run is priced before it starts
   (`POST /v1/ai-visibility/runs/estimate` is a dry run that sends nothing);
   per-run and per-month answer and spend caps refuse a run before any call,
   and a run reserves its estimate in the tenant's monthly ledger when it is
   admitted, so runs started together cannot overspend the cap;
   each answer is metered (`ai_visibility_probe_answer`,
   `ai_visibility_serp_lookup`). Pulls of Aether-funded sources (SerpAPI,
   DataForSEO) pass the same gate: entitlement, the probes switch, the caps
   and a ledger reservation before any paid call, then
   `ai_visibility_source_lookup` per call. A run whose question set changed
   after admission is refused rather than run with other questions.
4. **It is switched on per environment.** `FEATURE_AI_VISIBILITY_PROBES`
   gates live runs and `FEATURE_AI_VISIBILITY_SCHEDULER` gates scheduled ones.
5. **Question data is governed.** Questions mined from calls, tickets or
   forums need a consent receipt and are redacted before storage. The
   `ai_visibility` DSR plane erases them from question sets and deletes
   every stored answer that copied one.

Read-only fetches of **public** pages (the tenant's own site and docs,
`robots.txt`, `llms.txt`, sitemaps, third-party listing pages, package
registry metadata) are observation and stay under ADR-012. They pass through
the SSRF guard and never send credentials.

## What stays forbidden

- **Publishing or sending fixes.** Gaps produce drafted fixes (docs patches,
  pricing JSON-LD, comparison pages, outreach briefs). Aether never publishes
  a page, opens a pull request, posts to a community or emails anyone. A
  person moves a draft to `approved` and `shipped`; the next run records
  `verified` or `regressed`.
- **Running a coding agent against anything.** The agent harness certifies a
  recorded transcript; a docs probe only reports `docs_ready`. It does not
  install packages or execute code on a tenant's behalf.
- **Dialling an arbitrary host with a tenant's credential.** Sources only
  call their provider's own API hosts (PostHog Cloud only; Google service
  accounts only ever exchange tokens with Google's own token endpoint).
- **Writing back to sources.** Search Console, Bing Webmaster, GA4, PostHog,
  Ahrefs, Semrush, DataForSEO and SerpAPI are read with read-only scopes.

## Consequences

- Any new outbound call that is not a measurement probe as defined here, or a
  public read under ADR-012, needs its own ADR.
- Probe runs are stored as their own class (`ai_visibility_probe_runs`,
  `ai_visibility_answers`), never mixed with observed tenant activity.
- Fixture engines (`deterministic`) exist for CI and tenant-zero examples;
  their answers are never scored as live data unless a run explicitly allows
  fixtures.
