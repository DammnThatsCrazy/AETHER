---
title: Generic Signed Communications Webhook
slug: comms/comms-generic-webhook
section: operations
visibility: P
audience: [dev-senior, dev-junior]
status: experimental
since_version: 0.1.0
source_files: [services/api/journeys/comms/routes.py, services/api/journeys/comms/ingest.py, services/api/journeys/communication360/participant_writer.py, services/api/journeys/communication360/contracts.py, services/api/journeys/communication360/repository.py, services/api/connectors/integrations/connectors/routes.py, services/api/connectors/integrations/providers/payment_rails/webhook_endpoints.py, services/api/connectors/integrations/providers/payment_rails/signature_verify.py, services/api/journeys/comms/repository.py, services/api/journeys/communication360/observations.py]
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR Communication360 repository diff: bounded participant and exact-reference reads do not change webhook signature validation, endpoint ownership, or ingestion procedure."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Updated the accepted event types and the consent-gated recipient binding path.'}
source_hashes:
  "services/api/connectors/integrations/connectors/routes.py": "sha256:d537cd13e0607f0d8e9c9db85797bdfcf42cb450815883dee6a44c8cca987a5e"
  "services/api/connectors/integrations/providers/payment_rails/signature_verify.py": "sha256:45848e154923bd4fa5709d52a1a6d858cdfbdfb36ece7446b61df7163eb5f7e4"
  "services/api/connectors/integrations/providers/payment_rails/webhook_endpoints.py": "sha256:050445ded102390adceb94fe01203eecd04b3602874f32f1e6e87cbc3f21e10a"
  "services/api/journeys/comms/ingest.py": "sha256:f3b3dcfe965ea1f73a5e9bc080b2a1e67be6686c372e2a89ffbc700d976b62ee"
  "services/api/journeys/comms/repository.py": "sha256:d004eebae56513405edd97c485121aca171786de9e85a5fce808cdabc997a2cf"
  "services/api/journeys/comms/routes.py": "sha256:b5160cc85ce05b12c324eed5e036130db2fd5417b41ced81e1ad89f21dd640d6"
  "services/api/journeys/communication360/contracts.py": "sha256:f6f10414aec7e8659fbc6952b183cb0312b2eab43346e3373d940b20cd3bbf1a"
  "services/api/journeys/communication360/observations.py": "sha256:2c63d1ef76c12645634dc1a254830b282f786ec8ee93e16532afaa1edfbd3a81"
  "services/api/journeys/communication360/participant_writer.py": "sha256:26ebbb76e6c1dd928b4f047371e248e73f58892c6439954ed4c19a91dac6c142"
  "services/api/journeys/communication360/repository.py": "sha256:acd4fe9dd547ff1092511e4571910085494ba818c03d7d8efa2fe1576867b989"
---

# Generic Signed Communications Webhook

The fastest provider-neutral way to feed communications into Aether: any
system that can POST JSON can integrate — no dedicated connector required.

## Provider-native webhooks (server-controlled endpoints)

Branded comms providers (Klaviyo today; SendGrid, Postmark, Customer.io,
Mailchimp next) do **not** use the generic signed endpoint above. They receive
their own native webhook calls at a server-controlled, durable endpoint id:

```
POST /v1/integrations/webhooks/comms/{connector}/{endpoint_id}
```

Tenant ownership is resolved **server-side** from the durable `whe_` endpoint
registry — never from an `X-Aether-Tenant-ID` header (ADR-C11). The endpoint id
is high-entropy, non-sequential, revocable, and bound to exactly one
(tenant, connector, environment); the id alone is not authentication — the
provider signature is still verified.

Signature verification uses the connector's native scheme when its adapter
declares one, else Aether's generic timestamped HMAC (`X-Aether-Signature` +
`X-Aether-Timestamp`, ±300s replay window):

| Connector | Scheme | Verification |
|---|---|---|
| SendGrid | `sendgrid_ecdsa` | `X-Twilio-Email-Event-Webhook-Signature` is a base64 DER **ECDSA** signature over SHA-256(`timestamp` + raw body); the stored credential is the account's **public key** (the private key stays with Twilio) |
| Customer.io | `customerio_hmac_v0` | `X-CIO-Signature` is hex `HMAC-SHA256(secret, "v0:{X-CIO-Timestamp}:" + raw_body)` — the `v0:` prefix and colons are part of the signed string |
| Mailchimp | `endpoint_secret` | No cryptographic signature — auth is the `secret` query parameter in the webhook URL, which Aether covers with the durable endpoint id |
| Postmark | `endpoint_secret` | No cryptographic signature — auth is URL/Basic-Auth server credentials, covered by the durable endpoint id |

Timestamped native schemes (SendGrid, Customer.io) enforce the ±300s replay
tolerance; the no-signature providers rely on the durable endpoint id plus the
end-to-end idempotency dedupe for replay safety. Denied webhooks are
quarantined metadata-only (never the raw body) and audited.

Tenant administrators mint and manage endpoints for each comms connector:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/integrations/connectors/{connector}/webhook-endpoints` | Mint a durable endpoint |
| `GET` | `/v1/integrations/connectors/{connector}/webhook-endpoints` | List endpoints |
| `POST` | `/v1/integrations/connectors/{connector}/webhook-endpoints/rotate` | Revoke + mint |
| `POST` | `/v1/integrations/connectors/{connector}/webhook-endpoints/{endpoint_id}/revoke` | Revoke |

The legacy header-based connector webhook route
(`POST /v1/integrations/webhooks/{connector}` with `X-Aether-Tenant-ID`) is
**permanently denied for comms connectors**; it remains only for non-comms
connectors. Shopify deliveries on that route never use the tenant header: the
tenant comes from the shop domain (`X-Shopify-Shop-Domain`, else the body
`domain`; the two must agree when both are present), which must match exactly
one enabled Shopify binding whose own secret then verifies the HMAC over the
raw body. Every denial on the legacy route returns the same generic
`400`. Configure your comms provider to POST to the minted
`/comms/{connector}/{endpoint_id}` URL instead.

## Endpoint

```
POST /v1/comms/webhook
Authorization: Bearer <tenant API key with write permission>
X-Aether-Timestamp: <unix seconds>          (required when a signing secret is configured)
X-Aether-Signature: sha256=<hmac hex>       (required when a signing secret is configured)
```

Signature: `HMAC_SHA256(secret, "<timestamp>." + raw_body)` hex digest, with
a ±300s timestamp tolerance (replay protection). Invalid signatures are
rejected and counted (`comms_webhook_signature_failures_total`).

### Configuring the signing secret

A tenant admin mints the secret with `POST /v1/comms/webhook-secret` (admin
permission). The response carries the secret once; it is never shown, logged
or returned again. It is stored in the credential authority (provider
`comms_webhook`, slot `webhook_signing_secret`, domain `webhooks`), encrypted
and versioned. Calling the route again rotates it: the previous secret keeps
verifying for the authority's overlap window, so the sender can switch without
dropped deliveries.

Once a secret exists, every delivery to this endpoint must be signed. If the
credential authority cannot be read, the request is refused with `503` rather
than accepted unsigned. Only a signed delivery may carry a
`participant_roster`.

## Body

```json
{
  "provider": "my-esp",
  "events": [
    {
      "event_type": "email_clicked",
      "external_id": "esp-event-123",
      "occurred_at": "2026-07-01T12:00:00Z",
      "properties": {
        "provider_account_id": "acct-1",
        "provider_event_id": "esp-event-123",
        "recipient_email": "person@example.com",
        "external_campaign_id": "camp-9",
        "external_message_id": "msg-5",
        "link_id": "https://example.com/promo",
        "message_category": "marketing",
        "user_agent": "Mozilla/5.0 …"
      }
    }
  ]
}
```

- `event_type` must be a canonical communication event
  (`email_queued|processed|sent|delivered|deferred|bounced|dropped|opened|
  clicked|replied|spam_complaint|suppressed`, `unsubscribe_observed`,
  `message_sent/received/replied_observed`, `notification_*`), or one of the
  provider-namespaced records connectors also ingest, in the request's own
  `provider` namespace: `<provider>.profile` (identity evidence only, recorded
  in the provider identity bridge and never a communication) and
  `<provider>.campaign` / `<provider>.flow` (catalog records). Any other type,
  including another provider's namespace, is rejected with a 400.
- Under connector communication consent enforcement (on in staging) a
  communication is admitted only when its recipient resolves through an
  explicitly resolved provider identity (`provider_profile_id` or
  `provider_recipient_id`) to a canonical profile that holds a consent receipt
  for the event's purpose; otherwise it is dropped and counted as `skipped`.
  A recipient's first binding comes from a `<provider>.profile` record and
  the tenant's `POST /v1/comms/identities/{identity_id}/resolve`.
- `recipient_email` transits in memory only: it is hashed to a tenant-scoped
  alias before any storage (ADR-C10). Prefer sending `recipient_alias_id`
  (a hash you obtained from Aether) when possible.
- An event may include a typed `participant_roster` assertion containing an
  opaque `conversation_id`, `provider_account_id`, explicit completeness
  state/evidence, and participant `bindings`. Each binding carries a provider
  recipient/profile ID, role, validity interval, and metadata-only evidence;
  optional principal identities and provider delegation references remain
  source claims. A complete roster must include an expected binding count,
  completeness evidence, and a validity start for every binding.
- Participant rosters are accepted only when a tenant webhook secret is
  configured and the request HMAC verifies. The server creates the authoring
  actor context; caller JSON cannot supply it. Every provider identity must
  resolve through the exact tenant/provider/account identity mapping before
  role facts are written. HMAC authenticates the submitting source; it does
  not independently verify participant identity or role. Provider conversation
  IDs are not canonical Conversation IDs. An optional explicit `membership`
  names `conversation_id`, `external_thread_id` and evidence; the writer
  atomically persists canonical Conversation membership and role bindings,
  rejecting conflicting reassignment. Optional `context_links` records exact
  campaign, source, profile, journey and episode references with evidence.
  Bounded latest-roster and membership reads can expose participant evidence,
  but do not establish full message coverage, historical membership or freshness.
- For connector-originated events, canonical sender/recipient identities and
  consent receipts are resolved by server-side authorities. Provider payload
  fields cannot set canonical entity IDs or consent state. Missing identity
  bindings remain unresolved; missing or non-matching consent evidence remains
  unknown and is handled by the applicable fail-closed policy. The resolved
  recipient binding and consent lineage reach Silver through a server-only
  connector-ingress marker on the webhook's own payload; an SDK event's context
  cannot vouch for them.
- Up to 500 events per request.
- Idempotency: `provider + external_id` dedupes replays end to end.

## Reply ingestion

```
POST /v1/comms/replies
{"provider": "inbound_parse", "replies": [{
  "from": "person@example.com",
  "subject": "Re: your offer",          // used only for auto-response detection
  "message_id": "<abc@mail>",
  "in_reply_to": "<msg-5@esp>",
  "references": ["<msg-5@esp>"],
  "provider_thread_id": "th-1",
  "provider_account_id": "account-1",
  "received_at": "2026-07-01T12:34:00Z",
  "raw_evidence_ref": "s3://…"           // reference only — bodies are never accepted
}]}
```

Correlation priority: `In-Reply-To` → `References` → provider thread →
external message id → reply-to token (`replies+<token>@…`). Automated
responses (DSN, out-of-office, mail loops) are detected and excluded from
engagement while remaining recorded as facts.

Communication360 target evidence is narrower than this correlation hierarchy:
only explicit `In-Reply-To` references with exact provider account and thread
scope resolve to a unique evidence-backed Silver target no later than the reply.
Consistent lifecycle observations of one message count as one target, anchored
to its earliest observation. Conflicting direction or sender, or a repeated
origin state (sent, received, replied), remain ambiguous, and more than 100 facts
for one message ID is an incomplete read.
The reply's own message ID remains separate from its target. Missing scope,
invalid, ambiguous or incomplete reads remain unknown; association does not prove
causal response, sender identity, actor authority or complete provider history.

Qualifying Silver facts also produce a durable provider-thread observation in the
same database transaction. Communication360 groups observed messages by exact
provider/account/thread and can report explicit durable reply associations
without creating synthetic acts. Source-linked inventory requires bounded exact
canonical-reference and Silver rejoins. These observations do not create
canonical Conversation membership, identity or delegation authority.

## Signed click tokens

```
POST /v1/comms/click-tokens            → issue tokens to embed as ?ae=<token>
POST /v1/comms/click-tokens/tag-links  → one copy of a message body per recipient,
                                         every link already tagged
POST /v1/comms/click-tokens/verify     → verify + correlation evidence
```

A link shared by hand is the same for everyone, so a click on it can never be
tied to a person. A campaign send has to give every recipient their own copy of
each link. `tag-links` does that in one call: render the message once, post it
with the recipient list and the tenant's own hosts (`allowed_hosts`), and send
each returned copy to its recipient. Only `http(s)` links to those hosts are
tagged — a token is recipient-correlated and must never reach a third-party
site. Links with ESP merge tags, `mailto:`, `tel:` and anchors are left alone.
`link_id` is deterministic per URL, so every recipient's copy of a link shares
one id. Recipient emails are hashed to tenant-scoped aliases and never echoed;
each tagged copy returns its `recipient_alias_id` and `external_message_id` so
the sender can report delivery without the address. Suppressed recipients
(unsubscribe, complaint, provider suppression) come back with
`status: "suppressed"` and no copy — no token is minted for them — and the
ledger check fails closed.

**Sending.** Aether never sends the message (ADR-C1). The reference sender in
`packages/sdk/examples/campaign-sender-python` calls `tag-links` in batches of
500, delivers each copy through the tenant's own SMTP server, keeps a local
send-once ledger keyed by `--send-id`, and reports `email_sent` /
`email_dropped` back through `POST /v1/comms/webhook` (signed when the tenant
has a webhook secret) using the returned alias.

Tokens are HMAC-signed, key-versioned (`COMMS_CLICK_TOKEN_KEYS`,
`COMMS_CLICK_TOKEN_ACTIVE_VERSION`), expiring, tenant-bound, and contain no
raw PII. The web SDK forwards `ae` as `context.trafficSource.clickToken`; the
iOS and Android SDKs (and React Native through them) capture it from deep and
universal links as `acquisitionEvidence.clickToken`. Every SDK strips it from
transmitted URLs.

**Persistence boundary.** At ingestion (`build_normalized_payload`) the token
is verified against the authenticated tenant and replaced by `verified_click`,
a seal bound to that one event. The reusable link token never reaches Bronze
or the outbox, a stored seal cannot be replayed onto another event, and any raw
token that still reaches persistence is scrubbed.

**Recipient decision.** The Silver dispatcher and the identity worker open the
seal and apply one shared rule:

| Outcome | When | Touchpoint | Identity |
|---|---|---|---|
| `resolved` | consented, first device, alias maps to one tenant-owned entity | `profile_id` set to the recipient when empty; `signed_click`, 0.9 | visitor linked to the recipient's email alias |
| `unresolved` | consented, first device, alias not yet known (including a visitor who is already a known entity) | lineage only | visitor linked to the alias (an entity is created if the visitor is new); merges when the person later signs up with that email |
| `forwarded` | another device presented this token first, or the visitor and the recipient are both known and are different entities | identity untouched; `forwarded_link`, 0.4 | nothing linked |
| `consent_required` | no identity-stitching consent on the event | lineage only | nothing linked |
| `binding_unavailable` | first-device binding store unreachable (fails closed) | lineage only | nothing linked |
| `absent` | token has no recipient | lineage only | nothing linked |

The first-device binding lives in the shared cache for the token's lifetime and
stores only hashes. One recipient opening the same link on a second device is
recorded as `forwarded` (confidence lowered, nothing reassigned) — the safe
side of the trade-off. Campaign, message, link and sequence lineage are stamped
on every outcome. Campaign evidence priority is: signed token → provider click
id → utm_id → external campaign id → utm_campaign composite → referrer → manual
review.
