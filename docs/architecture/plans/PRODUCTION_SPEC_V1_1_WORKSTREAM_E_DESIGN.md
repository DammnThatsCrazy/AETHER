---
title: Production Specification v1.1 — Workstream E Design
slug: plans/production-spec-v1-1-workstream-e-design
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream E — Devices and runtime

Status: **proposed, awaiting owner approval.**
Sources: the runtime brief ("Agents across devices"), the device-graph
prototype and register cases T05–T18.

## Intent

One order should explain who authorized it, which installation started the
request, where each model call actually ran, which model actually answered,
and how Aether knows each of those. The brief's first code deliverable is a
read-only device inventory and a first `executions explain`, the same on
every surface, over seeded evidence. Physical-device qualification comes later
and is not claimed here.

## Goals

- A separate, consented, versioned channel for model-call reports from phone
  and browser apps. They are graded as client declarations and never become
  canonical server facts (T10–T12).
- Per-attempt facts: requested model versus served revision, compute site,
  executing and requesting installation, retry parent and routing reason.
  Unknown stays unknown (T14, T16).
- One `executions explain` reader for one action in one run, served by an
  API route, the Access Kit, MCP, the CLI, the web app and Aether Mobile.
  Every field carries an evidence grade; cost totals stay unknown when any
  attempt's cost is unknown (T08, T09, T14, T16).
- A `devices list` inventory of the caller's enrolled installations with age,
  role, last evidence and gaps, and coverage counted only against enrolled
  installations.
- Aether Mobile writes its registration receipt (closes the T05 item left by
  Workstream A) and scopes its read cache per tenant, principal and
  installation, purged on logout (T06).

## Non-goals

- Physical-device, airplane-mode, licensed on-device model and signing runs
  (T07, T13, T15 live evidence).
- Native Swift and Kotlin inference hooks (no toolchain here).
- Management writes on mobile: grants, approvals, revocation (T17, T18) — the
  brief schedules these for the management pilot.
- Running arbitrary downloaded agents inside Aether Mobile.

## Anti-goals

- A phone report that can raise itself to server-grade evidence.
- Merging identities by device, model, account resemblance or shared access.
- Counting an instance, clone or second model call as a new person or agent.
- A cost total, compute site or model revision that looks known when it is not.
- Prompts, outputs, advertising IDs, raw device identifiers or secrets in any
  read.

## Constraints

- Observation-only under ADR-012 (Path A).
- `ai_invocation_observed` stays server-credential-only; the canonical model
  keeps rejecting extra fields.
- Every case in the register stays `Unverified` until it has live evidence and
  a named reviewer.
- Temporal gate: no `datetime.now()`, `utcnow` or `.replace(tzinfo=` in new
  code.

## Approaches

1. **Extend Execution 360 in place.** Add the explain fields to the existing
   provider. Least new code, but the provider is 6,500 lines, has no per-field
   grades and is not shaped for CLI or MCP parity.
2. **A dedicated explain reader over existing sources (chosen).** A bounded
   reader composes Execution 360's sources, the model-call facts, client
   observations and the installation registry. One reader serves every
   surface, as Workstream D did for attribution.
3. **A new graph projection per attempt.** Matches the graph diagram, but the
   brief says to keep high-volume attempts in indexed facts and project only
   bounded summaries.

Approach 2 was chosen: it matches Workstream D's proven shape and keeps
attempts as facts.

## Left to the builder

Names of internal helpers, the fixture's synthetic identifiers, the exact web
and mobile layout, and the grade wording inside the documented five values.
