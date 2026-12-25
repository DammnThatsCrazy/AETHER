---
title: Flow of Funds Trace
slug: flow-of-funds-trace
section: concepts
visibility: I
audience: [security, dev-senior, ops]
status: stable
since_version: "0.1.0"
source_files:
  - services/api/value/flow_trace/
  - services/api/repositories/repos.py
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR repository diff: AgentConfigRepository gains a bounded tenant filter and AgentExecutionRepository gains workflow and approval references plus create-only insertion. Flow-trace repositories and traversal behavior are unchanged."
  - commit: "54eaac5d"
    reason: "Reviewed the staging first-admin bootstrap change; flow-trace behavior and contracts are unaffected."
  - commit: "f63d631"
    reason: "Reviewed f63d631 (DSR completeness): repositories/repos.py only gains the additive BaseRepository.delete_for_tenant_where DSR-erasure primitive used by the consent.erasure job; no repository this doc describes changed behavior, so no body change was required."
  - commit: "482948261"
    reason: "Reviewed 482948261 (Codex findings on fleet hypotheses, bounded lineage reads and journey handoff): repositories/repos.py only gains the additive BaseRepository.insert_if_absent and replace_if_matches conditional-write primitives, deployment_routes.py reads lineage through a shared bounded reader that reports truncation, middleware.py lets site-bound publishable keys reach the two journey-handoff POSTs, and route_registry.yaml classifies the /sdk/journey-handoff prefix; nothing this doc describes changed behavior, so no body change was required."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - commit: "2db88c7cc"
    reason: "Reviewed 2db88c7cc (Workstream B origin coverage): repositories/repos.py only gains the additive BaseRepository.find_page_desc newest-first keyset read (JSONB-mode tables; explicit-column tables raise NotImplementedError); no repository this doc describes changed behavior, so no body change was required."
source_hashes:
  "services/api/repositories/repos.py": "sha256:2c0f8800a99a09cb15a69df2d5f3a69943899cfadaff76fc3938163af99847c1"
  "services/api/value/flow_trace/": "sha256:a86d72cc2a725c60dfd9a000169e93ed24ce5e4ed4cc6d520d37208ba6940fde"
---

# Flow of Funds Trace

The Flow of Funds Trace service executes a BFS traversal over the transfer graph to map how money enters, moves through, and exits a set of entities. It identifies sources, sinks, aggregation points, cycle nodes, and assigns pattern tags to each discovered path.

---

## Concept

Given an anchor entity, the traversal engine (`FlowTraceEngine`):

1. Expands the frontier hop by hop, fetching each frontier entity's transfers
   from `TransferRepository` on demand (`from_entity_id` / `to_entity_id`
   filtered by `tenant_id`, up to 200 transfers per direction per entity)
2. Runs up to `max_hops` hops in the requested direction (`downstream` follows
   outbound transfers, `upstream` inbound, `both` reads both sides of every
   entity it reaches)
3. Identifies each transfer by its own ID, so two transfers between the same
   pair are both kept and one seen from both ends counts once
4. Adds amounts as exact decimals, one total per asset. Assets are never added
   together
5. Identifies sources, sinks and aggregation points from those totals
6. Builds each path from the transfers actually followed, detects cycles, tags
   the paths and scores each path and the overall trace

An amount that cannot be read, or is negative, is `unknown` and never zero.
Transfers carry the time Aether recorded them, so a path shows how transfers
connect and does not claim the order of payment.

---

## Traversal Algorithm

First the entities, each read once per side:

```
hops = {anchor: 0}; frontier = [anchor]
while frontier:
  entity = frontier.popleft()
  if hops[entity] >= max_hops: continue
  for side in requested sides:
    for transfer in transfers_of(entity, side):      # at most 200, else partial
      seen[transfer.id] = transfer
      if other_end(transfer) not in hops: add it one hop further out
```

Totals come from `seen`, so neither the reading order nor the path limit
changes them. Then the paths, from the same transfers:

- A path ends where no further transfer was found, at `max_hops`, or on the
  transfer that returns to an entity already on the path (a cycle). A cycle
  does not hide the other paths.
- `path_nodes` runs in the direction the money moved. `path_edges` holds the
  transfer IDs in the same order, and `amounts` each transfer's own asset and
  amount.
- `both` follows money in and money out apart, so no path joins two payers of
  the same entity.
- At most 500 paths are kept.

### Totals named USD

`total_received_usd`, `total_sent_usd` and a path's `total_amount_usd` hold
only USD. A path's total is empty unless every step is a known USD amount. An
entity's total is empty while a USD amount, or the asset of a transfer, is
unknown. A transfer is in USD when its asset ID is
`USD`, or names an asset the tenant registered with type `fiat`, no chain and
the symbol `USD`. A token named USD does not count. Aether does not convert
currencies here. `min_amount_usd` leaves out
only readable USD amounts below it, because no other amount can be compared
with it.

### Partial traces

`partial` is true, with `partial_reasons`, when the trace does not cover
everything: `hop_limit`, `transfers_per_entity_limit`, `path_limit`, `amount_unreadable`,
`asset_not_stated` or `transfer_incomplete`. A trace stored before this was
recorded has `partial: null`.

---

## Pattern Tags

The canonical `PatternTag` vocabulary (14 values): `layering`, `smurfing`,
`structuring`, `round_trip`, `aggregation`, `dispersion`, `mule_chain`,
`cross_chain`, `rapid_movement`, `dormant_activation`, `high_velocity`,
`split_deposit`, `merge_withdrawal`, `delegation_relay`.

Tags currently assigned by the traversal engine:

| Tag | Assigned when |
|---|---|
| `round_trip` | This path closes a cycle |
| `mule_chain` | The path reaches an identified sink |
| `dispersion` | The path passes an identified source that sent more than $10,000 in USD |
| `layering` | An entity on the path passed on the same asset within 5% of what it received |

The remaining vocabulary values are reserved for detector- and backend-side
classification and appear on paths via the shared `FlowTracePath.pattern_tags`
field.

---

## Sink and Source Identification

Identification is **flow-amount based**, not degree based:

- **Source** (injection point): sent and did not receive, or sent more than
  2× what it received in every asset it moved
- **Sink** (final recipient): received and did not send, or received more than
  2× what it sent in every asset it moved
- **Aggregation point** (converging flow): some asset flowed both in and out
  with a received/sent ratio between 0.5 and 2.0 (pass-through consolidators)

An entity that received one asset and sent another is neither source nor sink,
because the two cannot be compared.

The anchor entity is excluded from source/sink identification. So is an entity
reached at the hop limit: its own transfers were not read, so the money may have
moved on.

## Risk360 handoff

A persisted cycle path is cut to the closed cycle it ends in (the trace keeps
the whole anchor-to-cycle path, so X→A→B→A is assessed as A→B→A and the
feeder X is not on it), then read back edge by edge against the canonical
transfers that the path names (a path stored without names needs exactly one transfer per edge). Each
entity on the cycle and the cycle path itself get a derived `transaction`
RiskSignal citing those transfers. The score is the measured return ratio
(amount returned over amount sent, capped at 1) when every transfer moves the
same asset, else none. Risk360 `financial_contagion` reads the path, consent
for every path entity and these assessments; a round trip is a pattern, never
proof of layering or wash activity.

---

## API Example

```bash
# Trace downstream from an entity (fraud:evaluate permission)
curl -X POST /v1/flow-trace/trace \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "t1",
    "anchor_entity_id": "e-suspect-001",
    "direction": "downstream",
    "max_hops": 5,
    "min_amount_usd": 100
  }'

# Response — the persisted trace record (returned directly, not wrapped)
{
  "id": "ft-xyz789",
  "tenant_id": "t1",
  "anchor_entity_id": "e-suspect-001",
  "direction": "downstream",
  "status": "complete",
  "path_count": 4,
  "node_count": 9,
  "cycle_detected": true,
  "cycle_nodes": ["e-mule-7"],
  "source_nodes": ["e-suspect-001"],
  "sink_nodes": ["e-cash-out-3"],
  "aggregation_points": ["e-consolidator-2"],
  "pattern_tags": ["round_trip", "mule_chain"],
  "partial": false,
  "partial_reasons": [],
  "risk_score": 78.3,
  "created_at": "2026-06-21T..."
}
```

Paths, sources, sinks, and cycles are fetched via the `/v1/flow-trace/{id}/*`
sub-resources — see `docs/reference/api/FLOW-TRACE.md`.

---

## Scoring

Pure functions in `services/api/value/flow_trace/scoring.py`; all scores in [0, 100].

### Path Score (`score_path`)

| Component | Weight | Normalization |
|---|---|---|
| Path depth (hops) | 25% | `min(hop_count / 10, 1)` |
| Total amount in USD | 25% | `min(log1p(amount) / log1p(1_000_000), 1)`; when unknown it is left out and the rest is weighed against 75% |
| Cycle in path | 20% | binary |
| Passes through sink | 15% | binary |
| Passes through source | 10% | binary |
| Pattern breadth | 5% | `min(pattern_count / 5, 1)` |

### Trace Score (`score_trace`)

| Component | Weight | Normalization |
|---|---|---|
| Max path risk | 35% | direct |
| Average path risk | 25% | direct |
| Cycle detected | 20% | binary |
| Structural complexity | 15% | `min((sources + sinks + aggregation) / 20, 1)` |
| Path count | 5% | `min(total_path_count / 50, 1)` |

---

## Limits

| Parameter | Default | Max |
|---|---|---|
| `max_hops` | 6 | request accepts 1–20; effective value capped at `FLOW_TRACE_MAX_HOPS` (default 10) |
| `min_amount_usd` | unset | — |
| Transfers fetched per node per direction | 200 | 200 (more: `partial`) |
| Paths kept per trace | 500 | 500 (more: `partial`) |
| Paths returned per `GET /{id}/paths` | 100 | 1000 |
| Traces returned per `GET /v1/flow-trace` | 50 | 200 |

---

## Feature Flag

```
FEATURE_FLOW_TRACE=true   # Enable /v1/flow-trace/* endpoints
FLOW_TRACE_MAX_HOPS=10    # Override platform max
```

---

## Tenant Isolation

Every transfer lookup is filtered by `tenant_id`. Traces from one tenant cannot traverse into another tenant's transfer graph. All trace artifacts (FlowTrace, FlowTracePath records) are tagged with `tenant_id` at creation and all subsequent reads enforce the same filter.

## Graph Projection

Trace writes are projected into the universal graph through the
`GraphMutationGateway` (FLOW_TRACE `node_versioned`, plus
`PART_OF_FLOW_TRACE` / `HAS_SINK` / `HAS_SOURCE` / `ATTACHED_TO_CASE`
`edge_created` intents). Projection failures are logged and never fail the API
call.
