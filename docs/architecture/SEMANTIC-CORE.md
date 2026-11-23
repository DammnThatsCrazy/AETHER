---
title: Semantic Core
slug: architecture/semantic-core
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
source_files:
  - packages/shared/contracts/semantic-core-registry.json
  - services/api/shared/semantic/
canonical_owner: platform@aether
estimated_read_minutes: 6
toc_depth: 2
source_hashes:
  "packages/shared/contracts/semantic-core-registry.json": "sha256:0215be8d103dc03eb544c603a4fcef698c7ad93f543f6c52ca2fabef6beb593b"
  "services/api/shared/semantic/": "sha256:032e7cc604bd518b7dd20f5c9be1039f4f7a72e9c5b67b98d718c947408c0a6a"
---

# Semantic Core

The semantic core (Semantic Spine 1, tranche U4) gives every fact Aether
records one shape and one vocabulary, whatever its source.

> An **actor** performed an **action** on an **object**, optionally with a
> **value**, at a **time**, in a **context**, with **provenance**.

It describes meaning only. It never grants rights (Rights Authority), resolves
identity (identity resolver) or writes the graph (`GraphMutationGateway`).
Later spines build on it: normalization runtime coverage (Spine 2), identity
and history (Spine 3), population and cohorts (Spine 4), then journeys,
computation, entitlements and surfaces.

## Where it lives

| Piece | Location |
|---|---|
| Canonical registry | `packages/shared/contracts/semantic-core-registry.json` |
| Generated Python | `services/api/shared/semantic/generated_registry.py` |
| Generated TypeScript | `packages/shared/semantic-core.ts` (exported from `packages/shared/index.ts`) |
| Generated table | `docs/_generated/semantic-core-table.md` |
| Fact models | `services/api/shared/semantic/fact.py` |
| Interpreters | `services/api/shared/semantic/normalize.py` |
| Tests | `services/api/tests/unit/test_semantic_core.py` |

Regenerate with `python scripts/generate_platform_contracts.py`; the generator
validates the registry before writing (unique ids, known actions and kinds,
SDK event types present in `event-registry.json`, provider event types shaped
`domain.resource.action`, value paths in pairs).

## Vocabularies

- **Entity kinds**: person, anonymous visitor, organization, agent, service,
  device, session, product, offer, cart, order, payment, invoice,
  subscription, campaign, message, page, screen, feature, form, search,
  journey, task, tool, wallet, transaction, entitlement, consent, support
  case, and `event` (the fallback object).
- **Actor kinds**: person, anonymous visitor, agent, service, system, unknown.
- **Actions**: viewed, added, removed, updated, created, started, completed,
  abandoned, failed, purchased, paid, refunded, cancelled, subscribed,
  renewed, signed up, logged in/out, identified, consented, searched,
  submitted, sent, delivered, opened, clicked, invoked, granted, revoked,
  transferred, and `observed` (the fallback action).
- **Fields**: canonical `block.name` ids (`actor.ref`, `object.ref`,
  `value.amount`, `time.occurred_at`, `time.observed_at`,
  `provenance.source_record_id`, ...) with a data type and sensitivity.

The full lists are in the generated table.

## The fact

`SemanticFact` (Python) and its TypeScript twin carry:

- `fact_id`: deterministic from tenant, source type, source record and source
  event type, so a replay yields the same id.
- `action` and `binding`: `registry` when a binding matched, `fallback`
  otherwise.
- `actor`: kind, reference and, for agents, `on_behalf_of` (the principal).
- `object`: a `SemanticEntityRef` (`kind`, `id`, optional `label`).
- `value`: decimal-string amount and ISO-4217 currency, when present.
- `time`: `occurred_at` (valid time) and `observed_at` (knowledge time).
- `context`: session, device, campaign, surface, page URL, country.
- `provenance`: source type, source record id, source event type, provider
  and account.
- `registry_version`: the contract version that interpreted it.

The wire shape is camelCase (`factId`, `occurredAt`, ...).

## Bindings

A binding maps a source event type to an action and an object kind, and names
the source paths for the object id and value, tried in order. Today they
cover the core SDK commerce, identity, page/screen, form, feature, journey,
message, agent and entitlement events, and every canonical provider
`commerce.*` event.

- An event type with no binding becomes an `observed` fact on an `event`
  object, so unmapped coverage is visible rather than silent.
- When a binding matches but no object id is present, the action is kept and
  the object is the source record (kind `event`).
- Provider products and customers are qualified
  `{provider}:{account}:{native_id}`, the same identity as the Commerce 360
  catalog.
- The SDK `commerceOrderRef` and the provider `commerce_order_ref` are tried
  first for orders, so an SDK order and the provider's order for the same
  purchase name the same object.

## Converged entity reference

Three legacy `EntityRef` models exist (operational intelligence, stablecoin,
targeting intelligence). They all carry `kind`/`id`/`label`.
`entity_ref_from` converts any of them, or a mapping, into a
`SemanticEntityRef` through `LEGACY_ENTITY_KIND_MAP`. Legacy kinds with no
semantic equivalent (chain, token, contract, plan, ...) are refused rather
than guessed. Consumers migrate in the cutover spine.

## Projection stamp

`stamp_projection` records what a derived projection was computed from:
projection id, projector version, registry version, computed time, input fact
count, a digest of the sorted input fact ids, and the input watermark (latest
`observed_at`). Stamps are independent of input order, so two runs over the
same facts compare equal and a stale projection is detectable.

## Not yet

- Facts are produced by pure functions; they are not persisted or emitted on
  the outbox yet (Spine 2).
- Import, webhook, MCP and CLI sources reuse the SDK or provider shapes today;
  dedicated interpreters come with Spine 2.
- No 360 surface reads facts or stamps yet.
