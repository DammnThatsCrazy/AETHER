---
title: Data Storage and Projection
slug: productization/economic-interoperability-intelligence/data-storage-and-projection
section: operations
visibility: I
audience: [architect, ops, buyer]
status: stable
since_version: 0.1.0
source_files: [services/api/repositories/typed_repo.py, services/api/ingestion/silver/dispatcher.py, docs/archive/legacy-architecture/data-lake-architecture/schemas/gold_stablecoin_flows.py, docs/archive/legacy-architecture/data-lake-architecture/schemas/gold_derivatives_exposure.py, docs/archive/legacy-architecture/data-lake-architecture/schemas/gold_interop_paths.py]
canonical_owner: platform@aether
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR dispatcher diff: the new CommerceFlowProjector is a separate observation-only cart/checkout projector and does not change stablecoin, derivatives, or interop Silver/Gold ownership."
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Storage and projection ownership are unchanged; this document needs no other change.'}
  - {'commit': '40402de1', 'reason': 'Reviewed 40402de1..journey lifecycle projector (WO-08 dropoffs): JourneyLifecycleProjector is registered after AccountActivityProjector, before the economic projectors; stablecoin, derivatives and interop Silver/Gold ownership and their relative order are unchanged.'}
  - {'commit': 'ec845504', 'reason': 'Reviewed ec845504..refund adjustments (WO-08 revenue_events): the dispatcher now calls the reported refund/chargeback revenue-adjustment writer after a RevenueProjector result for order_refunded and chargeback_observed; stablecoin, derivatives and interop ownership and order are unchanged.'}
  - {'commit': '1e1db6a97', 'reason': 'Reviewed b1b72ff3e..1e1db6a97 (Workstream E): AIClientObservationProjector is registered right after AIInvocationProjector, before Web3/x402 and the economic projectors; stablecoin, derivatives and interop Silver/Gold ownership and their relative order are unchanged.'}
source_hashes:
  "docs/archive/legacy-architecture/data-lake-architecture/schemas/gold_derivatives_exposure.py": "sha256:3f3951246bed211847eabf45fd2dc2e6bac882f9fad2c6375a595c7d2149f0db"
  "docs/archive/legacy-architecture/data-lake-architecture/schemas/gold_interop_paths.py": "sha256:ff433ea1c35069666694aee0f0a2a6cef369cf97b0f77ad5c9eb578f6913caea"
  "docs/archive/legacy-architecture/data-lake-architecture/schemas/gold_stablecoin_flows.py": "sha256:33c4eb1dab69dd4a98201761df37c8de1a6a3006f190937920751135308fc2fa"
  "services/api/ingestion/silver/dispatcher.py": "sha256:5199e9b530f90db3ddaee5ddcd3c56a63a0f76ddf3a8ebae2a18adf4b818e7e9"
  "services/api/repositories/typed_repo.py": "sha256:e0b3a54bd3bd453f2184065f5c449db7ffbb37a4598d7626fc49e7e15a0821aa"
---

# Data Storage and Projection

## Bronze/operational — typed repositories

`repositories/typed_repo.py::TypedTableRepository`: explicit column
specs, Decimal-preserving round trips, asyncpg with
`ON CONFLICT (tenant_id, idempotency_key) DO NOTHING` in staging/prod,
shared in-memory stores locally. Chosen over JSONB `BaseRepository`
because the PR1 DDL already enforces NUMERIC(38,18) and CHECK
constraints that JSONB would forfeit (ADR-005). Data-subject erasure
uses `delete_for_tenant_where`, a single tenant-scoped delete (see
`docs/reference/privacy/dsr-erasure-coverage.md`).

Interop message updates use the same timestamp conversion as inserts.
Price observations and valuation snapshots retain the original ISO-8601
strings in their text columns. This allows a destination receipt to update
the stored message before the campaign worker prices the source principal.

## Silver

Three projectors (`stablecoin`, `derivatives`, `interop`) subclass
`BaseProjector` with registry-derived `handles`, registered in the
dispatcher after `X402FlowProjector` and before `SilverGraphProjector`;
`SilverFactWriter` provides idempotent writes and drops unknown columns. It
also converts each value to its column's introspected Postgres type:

- ISO-8601 strings become aware UTC datetimes for `timestamptz` columns.
- Lists and dicts become JSON text for `json`/`jsonb` columns.
- Values for `numeric` columns become `Decimal(str(v))`.

A value that can't be converted fails the write, and the error names the
table and column. `TypedTableRepository` inserts apply the same timestamp rule
by column name: an ISO-8601 string for a `*_at` column is bound as an aware
datetime.

The card-linked payment rail slice adds `CardLinkedProjector`
(`card_linked_flow_facts`), registered after the economic projectors in
`_ALL_PROJECTORS` — it observes card-context SDK events after every
canonical economic projector has run and is never the canonical-activity
owner for an event. (The Social Silver plane's six observation-only
social projectors are registered after it; they too are never
canonical-activity owners.)

The Commerce360 buildout also registers `CommerceFlowProjector` for
source-reported cart and checkout events with an explicit product or offer ID.
It stores bounded flow facts for later tenant-owned catalog verification; a
cart or checkout observation is not a purchase or payment conclusion.

`_ALL_PROJECTORS` is not the whole of what the dispatcher does per
result. After each successful projection it also fires **out-of-band,
fire-and-forget hooks** via `asyncio.create_task`: `SilverGraphProjector.
maybe_emit` (graph mutations) and `CapabilityCatalogService.maybe_record`
(the agent-access capability inventory). These are deliberately **not**
projectors — they are absent from `_ALL_PROJECTORS` and from the
projector-ownership registry, never own canonical activity, and swallow
their own errors so they can neither block nor fail a Silver write. The
trade-off is explicit: a dropped task is a missed derived-read-model
update, never a lost fact. Silver remains the system of record, and a
derived read-model is rebuildable from it.

## Gold

ClickHouse `ReplacingMergeTree` DDL modules:
`gold_stablecoin_flows`, `gold_derivatives_exposure`,
`gold_interop_paths` — `Decimal(38,18)` columns and
`model_training_eligible = 0` on every row. Materialization goes through
`GoldRepository.materialize` from flows/pnl/correlation code. ClickHouse
execution is deferred (no instance in CI) — DDL is validated by
inspection tests only.
