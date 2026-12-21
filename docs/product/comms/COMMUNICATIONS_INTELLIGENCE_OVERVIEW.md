---
title: Communications Intelligence Overview
slug: comms/communications-intelligence-overview
section: architecture
visibility: I
audience: [dev-senior, architect, buyer]
status: experimental
since_version: 0.1.0
source_files: [services/api/journeys/comms/contracts.py, services/api/journeys/comms/projector.py, services/api/journeys/comms/state.py, services/api/ingestion/silver/dispatcher.py]
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR dispatcher diff: CommerceFlowProjector handles cart and checkout events and does not alter communications projection or the surfaces summarized here."
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Comms dispatch behavior is unchanged; this document needs no other change.'}
  - {'commit': '40402de1', 'reason': 'Reviewed 40402de1..journey lifecycle projector (WO-08 dropoffs): the dispatcher gains JourneyLifecycleProjector for journey lifecycle events only; communications projection and the surfaces summarized here are unchanged.'}
  - {'commit': 'ec845504', 'reason': 'Reviewed ec845504..refund adjustments (WO-08 revenue_events): the dispatcher now calls the reported refund/chargeback revenue-adjustment writer after a RevenueProjector result for order_refunded and chargeback_observed; communications projection is unchanged.'}
  - {'commit': '1e1db6a97', 'reason': 'Reviewed b1b72ff3e..1e1db6a97 (Workstream E): the dispatcher gains AIClientObservationProjector for client model-call reports only; communications projection and the surfaces summarized here are unchanged.'}
source_hashes:
  "services/api/ingestion/silver/dispatcher.py": "sha256:98330ab34ff7a5aa042de8feea222be5547ec305b8480b4921b797ba63cb6534"
  "services/api/journeys/comms/contracts.py": "sha256:9629e0f07c08f85d43c8b7bd24faf4c2c835a1974ca60d98efad27aa6ff5d961"
  "services/api/journeys/comms/projector.py": "sha256:4294210c04d41bb7c352f9d569f00225ffd58e4169004a1b62e3d8f38f941055"
  "services/api/journeys/comms/state.py": "sha256:a25ee352c7f49dbdd6f19e89701500bf174cc9b7273e497dd1131203db9a704b"
---

# Communications Intelligence Overview

Aether understands email and other communication channels as part of its
holistic intelligence graph. It **observes, normalizes, resolves, connects,
measures, attributes, explains, and surfaces** communications executed
through external providers — it never composes, schedules, or sends them
(ADR-C1, `docs/product/comms/ADR_COMMUNICATIONS_INTELLIGENCE.md`).

## Pipeline

```
External provider (Klaviyo, generic signed webhook, inbound-parse replies)
  → connector normalization        services/api/connectors/integrations/connectors/klaviyo.py
  → canonical communication event  services/api/journeys/comms/contracts.py (registry family: comms)
  → durable Bronze write + bus     services/api/journeys/comms/ingest.py → SDK_EVENTS_VALIDATED
  → connector identity/consent     tenant-scoped server-owned evidence bridge
  → multi-projector Silver fan-out services/api/ingestion/silver/dispatcher.py (ADR-C3)
      1. CommsProjector            → silver_comms_facts (authoritative)
      2. IdentityEvidenceProjector → identity evidence
      3. TouchpointProjector       → silver_campaign_touchpoint_facts
  → campaign resolution            services/api/journeys/campaign/resolver.py (existing registry)
  → canonical activity (exactly 1) services/api/journeys/measurement/silver_adapters.py::adapt_comms
  → unified journey                services/api/journeys/measurement/engine/journey_compiler.py
  → attribution eligibility        services/api/journeys/comms/attribution_policy.py (ADR-C8)
  → aggregated graph relationship  services/api/journeys/comms/graph_projection.py (ADR-C6)
  → communication state            services/api/journeys/comms/state.py (rebuildable reducer)
  → Profile360 / Campaign 360 / Noesis / Kyber health
```

## Channels and events

Email-first, channel-agnostic by design. The canonical taxonomy lives in
`packages/shared/contracts/event-registry.json` (family `comms`):

- Email lifecycle: `email_queued/processed/sent/delivered/deferred/bounced/
  dropped/opened/clicked/replied/spam_complaint/suppressed`,
  `unsubscribe_observed`
- Channel-neutral: `message_sent/received/replied_observed`,
  `notification_delivered/opened/clicked`

The same architecture extends to SMS, push, support messaging, and
human/agent communications by adding events to the registry and mapping
tables in `services/api/journeys/comms/contracts.py` — no new pipeline is required.

## Measurement quality

- **Reported vs human-qualified engagement** — every open/click is
  classified deterministically (`services/api/journeys/comms/classification.py`):
  scanner user-agents, privacy proxies, datacenter IPs, scanner-window
  clicks, and repeated-link patterns mark `suspected_machine_activity`.
  Machine engagement never earns journey steps, touchpoints, or attribution
  credit; it remains visible as a quality metric.
- **Replies** — inbound replies correlate via In-Reply-To / References /
  provider thread / reply-token (`services/api/journeys/comms/replies.py`); DSN,
  out-of-office, and loop responses are excluded from engagement.
  Communication360 exposes only explicit `In-Reply-To` target associations from
  bounded exact tenant/provider/account/thread reads with a unique evidence-backed
  target no later than the reply. Invalid or incomplete reads remain unknown;
  association does not establish causality, identity, authority or complete history.
- **Attribution** — delivery is context-only; reported opens are excluded by
  default; human-qualified clicks are eligible; replies are tenant-configurable;
  transactional mail never earns acquisition credit.

## Privacy

Raw addresses are normalized, HMAC-hashed tenant-scoped, and redacted for
display (`services/api/journeys/comms/mailbox.py`). Bodies and attachments are never
stored by default; subjects are used transiently for automated-response
detection only. Shared/role mailboxes (`sales@`, `support@`, …) resolve to
organizations, never to individual humans.

For connector ingress, sender and recipient entity IDs and consent evidence
come from server-owned identity bindings and the consent authority. Provider
payload fields cannot assert canonical entity IDs, consent state, or consent
receipts. Without an exact identity binding, the entity association remains
unknown; without a matching authoritative consent receipt, consent remains
unknown and downstream analytics apply the existing fail-closed policy.
Connector ingress is recognised only by the server-only `connector_ingress`
marker its payload carries into the Silver envelope; a context field such as
`sourceConnectorId` is client-controlled and is not enough.

## Surfaces

- **Profile360**: `GET /v1/profile/{id}/communications` (filterable, cursor
  paginated) and `GET /v1/profile/{id}/communication-state`; Communications
  tab in the tenant frontend.
- **Campaign 360**: `GET /v1/campaigns/{id}/messages`, `/messages/{ext_id}`,
  `/links`, `/comms-funnel` (provider-reported vs human-qualified modes),
  `/comms-population` (recipient stages + flag filters); Messages tab with
  message-detail drawer and Recipients section in the tenant frontend.
- **Initiatives**: `POST/GET /v1/comms/initiatives`, member management,
  `GET /v1/comms/initiatives/{id}/rollup` — cross-channel macro rollup over
  canonical campaigns (ADR-C9; no second registry).
- **Kyber**: `GET /v1/comms/admin/health` fleet view; Communications
  pipeline health card on the Measurement Operations page.
- **Noesis**: `communications_insight` intent — evidence-backed, read-only.

## Rollout

Feature flags (`config/settings.py::CommsConfig`):
`AETHER_COMMS_{INGESTION,CAMPAIGN_PROJECTION,JOURNEYS,GRAPH,PROFILE360,CAMPAIGN360,NOESIS}_ENABLED`.
See `docs/product/comms/COMMS_RELEASE_READINESS.md` for the rollout and rollback plan,
and `tests/integration/test_comms_golden_scenario.py` for the permanent
golden release fixture.
