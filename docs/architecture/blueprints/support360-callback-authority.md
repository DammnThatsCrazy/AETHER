---
title: Support360 Callback Schedule and Execution Authority
slug: concepts/support360-callback-authority
section: concepts
visibility: I
audience: [architect, dev-senior]
status: stable
since_version: "0.1.0"
source_files:
  - packages/shared/contracts/intelligence-projection-registry.json
  - services/api/alembic/versions/20261023_support_callback_authority.py
  - services/api/journeys/support360/callbacks.py
  - services/api/journeys/support360/cases.py
  - services/api/journeys/support360/provider.py
  - services/api/journeys/support360/routes.py
  - services/api/tests/unit/test_support360_provider.py
  - services/api/tests/unit/test_support_callback_authority.py
reviewed_source_commits:
  - commit: "d1173be9"
    reason: "Reviewed the slot cap lift: exact, complete Location360 related joins, Support360 participants and conversation history, Commerce360 product risk and directly evidenced Account360 risk now read available with their limit kept as a disclosed limitation; truncated, incomplete or invalid reads stay degraded. Callback schedule and event semantics are unchanged."
  - commit: "3906b500a"
    reason: "Reviewed the current Support360 registry, callback authority, provider, routes, and focused tests. The callback slot contract remains as documented; later provider joins for other Support360 slots do not change callback schedule or event semantics."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - {'commit': '01beec62', 'reason': 'Reviewed 01beec62: Outcome360 accepts entity subjects matching only same-id human (user) outcome rows, and Profile360 value_summary / economic_value_context bind it for entity subjects; this document needs no other change.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Support360 callback authority and its slot reasons are unchanged; this document needs no other change.'}
  - {'commit': '3999e7b2', 'reason': 'Support case ingestion now assesses an observed operational Risk360 signal for escalated or reopened cases; callback authority, schedule and lifecycle semantics are unchanged, so this document needs no other change.'}
source_hashes:
  "packages/shared/contracts/intelligence-projection-registry.json": "sha256:5a383a68f69d44d2e9b6169d0e961d9add0517540c355ab868d758b4ec5639fd"
  "services/api/alembic/versions/20261023_support_callback_authority.py": "sha256:33278fd0ba6103d8a3f37c87db66c8209d953555669d72647047674425a1bede"
  "services/api/journeys/support360/callbacks.py": "sha256:839b7619b305ae54cf0b8f384adeab91ab7ffd28d1d1976e4d40fadd068b173b"
  "services/api/journeys/support360/cases.py": "sha256:6d1c04042fcb96e8f9649763243d59aceac9981a91847f79e82881927d48abf4"
  "services/api/journeys/support360/provider.py": "sha256:c807a4f6c7c6b4d06657261286c8e1c61a959316f28e1b606045626b4f9334c2"
  "services/api/journeys/support360/routes.py": "sha256:6bcb20f4673743ca13b34dc1b1545a12124df38abcca0fdd8318073efd97874e"
  "services/api/tests/unit/test_support360_provider.py": "sha256:a6eb255e5c1589e070660e3ff16e22cd7c14dca6e198e2ceee607929e2a52e97"
  "services/api/tests/unit/test_support_callback_authority.py": "sha256:9d715ff5ebc3530d53c5d9673d969ec498132b720dceb265fcd9ad3ee588502e"
canonical_owner: support@aether
estimated_read_minutes: 8
toc_depth: 3
---

# Support360 callback schedule and execution authority

This slice adds the canonical callback schedule and observed execution-event
authority used by the Support360 `callbacks` slot. The callback authority is
not a caller for the customer, an agent execution ledger, or a business outcome
authority. It records source-asserted schedule and lifecycle events linked to
one exact canonical support case.

The product callback slot selects only `support_callbacks`. Frame policy gates
this isolated section before callback reads, and lifecycle events are checked
against the exact tenant, case, and provider connection before secondary reads.
This isolation does not strengthen the upstream authorship or completeness of
recorded callback events.

Ticket and conversation frame subjects may reach this same isolated callback
section only through an authenticated persisted `support_case_subjects` mapping.
The reader rechecks its tenant, provider, account, connection, source subject,
and canonical case before reading callbacks. This adds case-context access, not
conversation membership or independent callback execution verification.

## Ownership and write path

`services/api/journeys/support360/callbacks.py` owns typed callback inputs, the
tenant-scoped `SupportCallbackRepository`, and the
`SupportCallbackIngestionService`. `POST /v1/support/cases/callbacks/ingest`
requires tenant write permission and a verified provider connection. A callback
must refer to an existing canonical SupportCase created through that same
tenant, connection, and provider. A source callback identifier is scoped to its
provider connection; AETHER generates the canonical callback UUID.

Schedule, reschedule, attempt, completion, failure, and cancellation are
allow-listed event types. Every accepted update appends a
`support_callback_events` row with source event ID, source occurrence time,
receipt time, optional scheduled effective time, application status, and
evidence references. The current callback row is a projection of those events.
The repository accepts idempotent replay of unchanged source events, rejects
changed reuse, disallows invalid lifecycle transitions, and retains stale
source events without regressing current state. The database rejects event-row
updates; the parent case's retention and legal-hold behavior governs eventual
record deletion.

The callback event also names the exact latest canonical case event known at
ingestion. Database foreign keys bind both callback and case event rows to the
same tenant, case, and provider connection. Stored evidence references identify
the canonical callback, canonical case, linked case event, callback provider
event, and provider connection. No raw provider payload or message content is
stored.

The ingress verifies tenant write permission and the provider connection's
verified state, then binds the event to the exact case owned by that connection.
It does not validate a provider webhook signature or independently authenticate
the upstream event. The record therefore proves that the tenant-authorized
ingress accepted a source assertion under a verified connection; provider
origin and the identity of the human or agent writer remain unverified.

## Read and projection behavior

The Support360 provider reads callbacks by exact tenant and canonical case ID,
or resolves a canonical callback ID within tenant scope before joining its
exact canonical case. It rechecks provider, connection, case, callback, event,
and case-event evidence before emitting callback data. Missing or inconsistent
authority/provenance yields `unknown` without callback values.

Callback lists are capped at 100 callbacks and 50 events per callback. A direct
callback subject is capped at 50 events. Truncation is reported as partial read
completeness and a degraded slot. A complete current-store read does not prove
that the provider delivered all source history, so `sourceHistoryComplete`
remains false. The freshness state remains unknown because this slice has no
callback-specific freshness service level or source watermark.

The claim is limited to an observation: tenant-authorized ingress accepted a
source-asserted callback schedule or execution event under the verified
provider connection for the exact canonical support case. It does not establish
that a call was placed by AETHER, that a human or agent performed it, that the
callback reached the customer, or that a business outcome followed.

## Projection binding

The existing `support360.callbacks` product slot is bound to the implemented
Support360 provider and callback authorities:

```json
{
  "id": "callbacks",
  "requirement": "required",
  "description": "Canonical callback schedule and execution records joined to the exact tenant, support case, provider connection, and retained callback events.",
  "canonicalAuthorityRefs": [
    "support_callbacks",
    "support_callback_events",
    "support_cases",
    "support_case_events",
    "provider_connections",
    "evidence"
  ],
  "projectionBindings": [
    {
      "projectionId": "support360",
      "role": "primary",
      "subjectKinds": ["support_case", "callback"],
      "sectionIds": ["state", "timeline", "evidence"]
    }
  ],
  "disclosedLimitations": [
    "callback_schedule_and_execution_authority_is_tenant_case_connection_scoped_but_upstream_provider_origin_and_actor_attribution_are_unverified; source_history_completeness_and_freshness_remain_unknown"
  ]
}
```

The callback slot carries no build gap: its limits are disclosed on every read
(`slot_disclosed_limitations`) and do not cap it. Callback claims name the
subject being read: on a support case frame the claim subject is the case (the
callback stays identified by the claim id and its evidence). A callback-kind
subject on a case frame previously failed the whole Support360 frame. The seeded
provider journey ingests a TikTok Shop ticket through its verified connection
(created, assigned, callback scheduled and completed, resolved) and proves the
case summary, agents, callbacks, resolution and evidence trace slots.

This binding covers only the callback slot. It does not complete Support360's
other required slots or establish agent assignment, agent execution, SLA,
communications, risk/contagion, or value observability joins.
