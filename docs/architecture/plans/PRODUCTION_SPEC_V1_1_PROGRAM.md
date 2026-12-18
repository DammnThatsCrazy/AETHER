---
title: Production Specification v1.1 — Delivery Program
slug: plans/production-spec-v1-1-program
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Production Specification v1.1 — Delivery Program

The v1.1 production specification, its acceptance register and the companion
attribution, advertising, runtime and Access Kit briefs were all reviewed
against `development` at `64bcbc170`. This program turns them into separately
reviewable pull requests. Nothing here certifies a host, provider, device or
release: every acceptance case stays unverified until it has live evidence and
a named reviewer, as the register requires.

Aether remains observation-only under ADR-012 (Path A). Path B (direct
execution) is out of scope until a superseding decision exists.

## Workstreams

Each workstream is one draft pull request into `development`, built in order.

| ID | Workstream | Source | Register tests | Outside dependency |
| --- | --- | --- | --- | --- |
| A | Defects the briefs identified | attribution, advertising, access, runtime briefs | T19, T20, T30, T32, T05 (partial) | None |
| B | Origin attribution: name registry, per-field evidence states, `origins explain` / `origins coverage` | spec pages 21–29, Harnesses sheet | T51–T68 | Live harness hosts for qualification |
| C | Access Kit: `access find`, `doctor --strict`, ads, campaign and visibility reads | access brief, field guide | T32–T34 | None |
| D | Attribution graph: one shared conversion reader for Campaign 360, graph and MCP | attribution brief, Operations sheet | T25–T31, T35 | A tenant export for the pilot |
| E | Devices and runtime: observation intake, `executions explain`, mobile inventory | runtime brief, device-graph prototype | T05–T18 | Physical devices, model licences |

Advertising source waves 1–3 and partner pilots follow D and depend on
commercial access; they are not scheduled here.

## Workstream A — defect repairs

Intent: make existing numbers and reads trustworthy before new surfaces are
built on them. Each item ships with a regression test that fails before the fix.

1. **Spend writer metrics.** `write_metrics` calls `metrics.increment(tags=…)`;
   the collector accepts `labels=`. The exception fires after rows persist, so a
   successful write is reported as a failure. Use `labels`.
2. **Spend idempotency grain.** The default key covers tenant, platform,
   account, campaign and day only, so two ads on one day collapse. Append ad
   group, ad set, ad, placement, keyword and source timezone to the key *only
   when present*, so campaign-day keys are byte-identical to today and no stored
   row changes. Persist those dimensions on the row. (Builder's call: no key
   migration is needed because existing rows are all campaign-day grain.)
3. **No implicit source currency.** `SpendRepository.upsert` already converts
   the billing currency to the USD reporting currency with recorded FX
   provenance (or marks the row unpriced), so the reporting side is correct. The
   defect is upstream: adapters default the *billing* currency to `USD` when the
   provider did not report one. A row without a provider-reported currency is
   rejected with an error instead of being written as USD.
4. **Google Ads.** Remove the `campaign.status = 'ENABLED'` filter so paused and
   removed campaigns keep their historical spend; read `customer.currency_code`
   and `customer.time_zone`; convert `cost_micros` with exact `Decimal`.
5. **Meta Ads.** The adapter pins Graph API v19.0, which Meta has retired.
   Make the version configurable (`api_version`), default to v26.0, and request
   `account_currency`.
6. **Cursor commits only on success.** All seven ad adapters (Google, Meta,
   TikTok, LinkedIn, Microsoft, Reddit, X) return an advanced `last_sync_date`
   even when the sync errored. A shared base helper returns the incoming cursor
   unchanged whenever any error occurred.
7. **Campaign list pagination.** The route fetches `limit + 500` rows and then
   filters in memory, silently dropping results. Push filters into the
   repository, order by `(created_at, id)`, read one extra row, and bind the
   continuation cursor to tenant and filters.
8. **Campaign graph layer.** The explorer labels every campaign-to-entity edge
   `H2H` with weight `1.0`. Stop asserting an interaction layer it has no
   evidence for. The bounded multi-hop graph is workstream D.
9. **Vendor-only client names.** A client name that only mentions a vendor
   (`openai`, `anthropic`) records the provider with an unknown product instead
   of ChatGPT or Claude. Workstream B replaces the matcher with a versioned
   registry.
10. **Web click IDs.** The traffic-source tracker omits `gbraid` and `wbraid`,
    which the URL utilities already recognize. Add them. Snap `ScCid` waits for
    verified samples.
11. **Mobile installation selection.** Aether and Kyber mobile fall back to the
    first installation in the list. Select the installation whose ID matches the
    locally stored registration receipt and verify tenant, principal, app,
    environment and platform. Neither app writes a receipt yet (enrollment is
    workstream E), so without a receipt the selector accepts only an
    unambiguous match: exactly one active installation of the app's kind,
    bundle and environment. Two or more, a revoked one, or none returns no
    installation (builder's call: keeps a single-phone user working while
    removing the wrong-phone case).
12. **Access Kit delegated discovery.** The seven communication tools require
    `agent_behavior`, which delegated OAuth never carries, yet they are
    advertised to it. Register them only for API key and session callers and
    label their required permission.

Deferred: the 2,000-row agent activity scan (B); overview and Influence filter
scope and placement namespacing (D).

### Approaches considered

- **One PR per defect** — smallest reviews, but twelve rounds of docs and
  generated-artifact churn. Rejected.
- **Fold fixes into the workstreams that use them** — couples urgent
  correctness repairs to larger feature reviews. Rejected.
- **One defect PR first (chosen)** — repairs land together, each independently
  tested, before any new surface depends on them.
