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
  "packages/shared/contracts/semantic-core-registry.json": "sha256:6fea1b824cf194af2a88f10ffa01a5aa5a5343ca797f4c5ee5bc724cf38f4848"
  "services/api/shared/semantic/": "sha256:73bebcda2d5273cc6f9277cefd6c7354e1deb5f47cf64cc7624292efcab110df"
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
| Fact store | `services/api/shared/semantic/store.py` (`semantic_facts`) |
| Bronze backfill | `services/api/shared/semantic/backfill.py`, CLI `scripts/backfill_semantic_facts.py` |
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
- `action` and `binding`: `registry` when a curated binding matched,
  `derived` when a binding derived by the registry's rules matched, `fallback`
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

- Every active SDK event type in `event-registry.json` has a binding (WO-03).
  The ones without a curated binding get a **derived** binding, expanded by the
  generator from the registry's `derivation` rules: the action is the last
  verb token of the event name that has an equivalent action (a trailing
  `observed` does not hide an earlier verb, so `agent_message_sent_observed`
  is `sent`); verbs without an equivalent keep `observed`. The object kind is
  the first noun token (`payment_initiated` is a `payment`), else an `agent`
  token, else the family default, else `event`; object ids are read from
  `properties.{noun}_id`, `properties.{noun}Id`, `properties.{kind}_id` and
  `properties.id`. Derived facts are labelled `binding: derived`, and a curated
  binding always wins. The rules are closed-vocabulary and validated by the
  generator; 40 SDK event types are curated and 409 derived.
- An event type outside the registry (and a non-canonical provider event type)
  becomes an `observed` fact on an `event` object, so unmapped coverage is
  visible rather than silent.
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

- Facts are persisted in `semantic_facts` by `SemanticFactStore`
  (`upsert_many` is idempotent on fact id, `count_by_actor` counts by actor and
  action over an optional window and object, and `erase_subject` serves DSR).
  The stream projector records the fact of every SDK event it receives (also
  when no Silver projector handles the type) and of every provider delivery
  (whose Silver projections stay deferred), on a best-effort basis that never
  fails projection; a Bronze backfill replays SDK history. Facts are not emitted on the
  outbox yet. Population qualification is the first reader (`semantic_fact`
  predicates).
- Import, webhook, MCP and CLI sources reuse the SDK or provider shapes today;
  dedicated interpreters come with Spine 2.
- No 360 surface reads facts or stamps yet.
