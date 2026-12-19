---
title: Production Specification v1.1 — Workstream C Design (Access Kit discovery, diagnostics and domain reads)
slug: plans/production-spec-v1-1-workstream-c-design
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream C — Access Kit Discovery, Diagnostics and Domain Reads

Source: the MCP and CLI decision brief (access brief), the acceptance register
(T32–T34) and the program plan (`PRODUCTION_SPEC_V1_1_PROGRAM.md`, row C). One
pull request into `development`, branch `feat/spec-v1-1-workstream-c`, stacked
on Workstream B (#922) because both change the operation catalog.

## Intent

Someone who has never used Aether should be able to find the right read, check
whether the workspace has enough data for an investigation, and see ad-source,
campaign and AI-visibility evidence from either the CLI or an MCP host, without
knowing any internal route. Every new read uses one operation definition and
the same API response in both interfaces. Adding a read to discovery must never
widen what a delegated OAuth session can reach.

## Goals

1. **`aether access find QUERY` / `access_find`.** Ranks the operations the
   caller may use from local metadata and returns at most five, each with its
   required permission, CLI form, MCP name and input schema. No network call.
2. **`aether doctor [--strict]` / `access_diagnose`.** Runs the governed
   sources and coverage reads, checks both report the same tenant, and returns
   an outcome (`clean`, `attention`, `error`) with each read's request ID,
   generation time, state and counts, the finding codes and follow-up
   operation IDs. It never returns source identifiers or raw records. With
   `--strict` the CLI exits 0 (clean), 2 (attention) or 1 (error); without it,
   0 unless the outcome is `error`. JSON goes to stdout; errors to stderr with
   credentials redacted.
3. **`aether ads sources` / `ads_sources`.** `GET /v1/campaign-sources/overview`
   (`campaign:read`), projected to family, masked account, state, health, sync
   times and the read's degraded status. No connector ID, name or config.
4. **`aether campaigns list` / `campaigns_list`.** `GET /v1/campaigns`
   (cursor paged, status and channel filters). Revised after the final
   review: the route keeps checking only `read`, because members, viewers
   and standard keys never hold `campaign:read` and the web app and SDK list
   campaigns with them (`GET /v1/campaigns/{id}` checks only `read` too). The
   kit operation is `read` with `delegated: false`.
5. **`aether campaigns show ID` / `campaign360_get`.** A Campaign 360 frame
   limited to the three reviewed slots: `campaign_identity`,
   `source_classification`, `signal_sources`.
6. **`aether visibility overview` / `visibility_overview` and
   `aether visibility gaps --set ID` / `visibility_gaps`.**
   `GET /v1/ai-visibility/overview` and `/gaps` (`analytics`; mounted only with
   `FEATURE_AI_VISIBILITY`). The overview keeps first-party referrals, site
   checks and synthetic probe results in separate, labelled sections.
7. **Operation list paging.** `access_operations_list` takes `limit` (at most
   50) and an opaque `cursor`, so the catalog can grow past 50.

## Non-goals

- `work run` attempts (deferred by decision), attribution explain and graph
  (Workstream D), ads coverage and reconcile (advertising waves).
- Live host certification (T34's install, connect and revoke on real MCP
  clients). Local stdio and HTTP transport tests are the most this container
  can provide; T34 stays `Unverified`.
- Profiles, keyring-backed accounts, `--jsonl` paging and completions from the
  brief's CLI section.

## Constraints

- Observation-only (ADR-012). No new read may trigger a sync, probe, purchase
  or disclosure.
- Delegated OAuth carries only `read`. Operations needing `campaign:read` or
  `analytics` are hidden from delegated discovery and refused by name; their
  routes are also kept out of the delegated route allowlist. `campaigns.show`
  needs only `read` on the server but is hidden from delegated discovery,
  because opening Campaign 360 to delegated sessions is a separate decision.
- Access Kit middleware registers only the exact method and path of each new
  read.

## Approaches

- **Kit-only adapters over existing routes (chosen).** Each read reuses an
  existing route; the kit projects and validates the response. Smallest server
  change (one permission check, middleware registration).
- **New dedicated `/v1/access/*` routes.** Cleaner contracts but duplicates
  four owning APIs and their tenancy and degraded-state logic. Rejected.
- **Generic invoke only.** No named tools; fails the brief's discovery goal.
  Rejected.

## Rulings made in design

- Campaign 360 reads only the three reviewed slots; the other eight wait for
  their own review.
- The ads-source account is masked to its last four characters; shorter values
  are fully masked.
- `doctor` treats an empty source list as `attention` (T33's "empty source"
  case exits 2) and a coverage read with no gaps as clean.
