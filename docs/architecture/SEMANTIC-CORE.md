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
  "packages/shared/contracts/semantic-core-registry.json": "sha256:e10453969edff982d2b8626ae3bd21e9864ca62247ade5e48b2c4bb6280e0243"
  "services/api/shared/semantic/": "sha256:358b4a179d61973a412fe4de2ba305da9bd4bee0ed0d0bbcc3181162aa67f788"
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
  and account, and, when the evidence names them, the connection, the canonical
  event, the source revision and the rights source. Facts stored before these
  four were added do not carry them.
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
  generator; 40 SDK event types are curated and 410 derived.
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

## Source interpreters

Every source type has an interpreter in `shared/semantic/normalize.py`, all
through the registry bindings:

| Source | Interpreter | Facts |
|---|---|---|
| `sdk` | `fact_from_sdk_event` | Every SDK event the stream projector receives |
| `provider` / `webhook` | `fact_from_provider_event` | Every provider delivery. One whose `context.acquisition_mode` is `webhook` is a `webhook` fact; it keeps the provider fact id, so the same record seen by webhook and again by a poll is one fact |
| `import` | `fact_from_import_record` | Every committed import row with a meaning (bindings `import:action`, `import:entity`, `import:resource`, `import:identifier`) |
| `mcp` / `cli` | `fact_from_access_interaction` | Every audited Access Kit call over MCP or the CLI |

- **Imports.** An `action` row is behaviour: its action comes from
  `action_type` through the same `derivation` rules as SDK event names (the
  generator emits them as `SEMANTIC_DERIVATION`, and a test pins the runtime
  rules to every generated derived binding). The actor is the row's
  `entity_ref`, the object its `resource_ref` (kind from the action type's
  noun), and the time its `occurred_at`. An action type with no mapped verb is
  `observed` and marked `registry`, not `derived`. `entity` and `resource` rows
  are `created` declarations whose kind comes from the declared type (customer
  / user / contact are `person`, company / account are `organization`); a type
  that names no known kind is not interpreted rather than given one.
  `identifier` rows are `identified` on the person. `location`, `metric`,
  `evidence`, `governance_fact`, `relationship` and `unmapped_record` rows are
  not facts (locations are governed location facts; the others are graph or
  evidence records). Record ids are `{import_id}:{file_id}:{row}:{primitive}`,
  so a replay upserts the same facts, and an import rollback deletes them.
- **MCP / CLI.** `invoked` on a `tool` object named by the capability id;
  `failed` when the call was blocked or failed. The actor is the authenticated
  principal from the audit row (a user is a `person`, an API key or service a
  `service`); the client name the tool reports about itself is context
  (`client_reported`), never identity. The middleware records the fact off the
  request path after the audit row is written; a write failure never changes
  the call.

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

## When sources disagree

`services/api/shared/semantic/source_authority.py` compares the values different
sources state about one object, and `authority_store.py` reads the facts and the
rules (`source_authority_rules`, `observation_equivalence_keys`).

- A webhook and a poll of one account are one source; the last statement counts.
- Sources that read the same upstream count once. Two chain explorers do not
  confirm each other.
- Without a rule that decides, a contradiction is `disputed` and has no value.
- Agreement is `corroborated` at most. Only a source that checked the fact
  itself makes it `verified`, and no fact records such a check yet, so stored
  facts are never `verified` today.
- Rules and facts are taken as they were at `as_of`. A rule has an environment;
  a fact does not.
- Facts carry one comparable property, the value. An equivalence key says which
  statements are about one occurrence, for example two within ten minutes.
- Rules and keys have a start and an end and are closed, never edited. Operators
  keep both under `/v1/admin/kyber/connectors/source-authority/`.
- Profile 360 shows, for a person's ten newest objects, how many values are
  reported, corroborated or disputed.

Nothing is changed by an answer: every statement stays stored and is listed.

## Not yet

- Facts are persisted in `semantic_facts` by `SemanticFactStore`
  (`upsert_many` is idempotent on fact id, `count_by_actor` counts by actor and
  action over an optional window and object, and `erase_subject` serves DSR).
  The stream projector records the fact of every SDK event it receives (also
  when no Silver projector handles the type) and of every provider delivery
  (whose Silver projections stay deferred), on a best-effort basis that never
  fails projection; a Bronze backfill replays SDK history, and the
  semantic reconciler (`SEMANTIC_RECONCILER_ENABLED`, off by default) finds and
  stores facts that are missing for recent evidence. Import commits and
  MCP / CLI interactions record theirs as described above. Facts are not
  emitted on the outbox yet.
- Readers: population qualification (`semantic_fact` predicates) and Profile
  360, whose `state` section carries a `canonical_activity` dimension
  (authority `semantic_facts`): the subject's facts, performed by it or on its
  behalf, counted by action, source type and object kind, with first / last
  time and up to five fact ids, bounded by `asOf` on an as-of read. It is
  `unknown` with a reason when there are none and `degraded` when the store
  cannot be read. No other 360 surface reads facts or stamps yet.
