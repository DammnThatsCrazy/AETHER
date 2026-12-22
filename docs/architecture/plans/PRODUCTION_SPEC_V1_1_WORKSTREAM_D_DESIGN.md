---
title: Production Specification v1.1 — Workstream D Design (attribution graph and one shared conversion reader)
slug: plans/production-spec-v1-1-workstream-d-design
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream D — Attribution Graph and One Shared Conversion Reader

Sources: the attribution graph decision brief, the acceptance register
(T25–T31, T35) and the program plan (`PRODUCTION_SPEC_V1_1_PROGRAM.md`, row D).
The change ships as one pull request into `development` from branch
`feat/spec-v1-1-workstream-d`. The owner chose a single PR that covers the
web app as well as the API, MCP and CLI.

## Intent

Open one conversion and get the same answer on every surface:
- which visits earned credit, and how much;
- which person handed work to which agent, and what the agents did;
- which independent record confirms the outcome;
- what is missing, and why.

Campaign 360's Influence tab, the campaign graph, the Entity Graph's campaign
overlay and the Access Kit (MCP and CLI) all call one reader. Credit IDs,
amounts, gaps, timestamps and rights therefore agree by construction (T35).

## Goals

1. **One reader.** `journeys/campaign/attribution_reader.py` exposes three
   reads, each scoped to a tenant and a campaign the caller may read:
   - **`explain_conversion`**: one conversion's active run (ID, model and
     version), every active credit including other campaigns' and channels'
     credits, the canonical conversion's money (gross, net, refund,
     chargeback, currency, monetary state), the touches that earned credit, the
     agent proof chain and the gaps.
   - **`campaign_graph`**: a bounded, filtered subgraph in the four layers
     with a continuation cursor.
   - **`coverage`**: spend coverage and the reasons ROAS is withheld,
     unattributed or unresolved conversions, missing proofs and stale or
     absent runs.
2. **Exact agent proof.** A conversion's `payment_id` / `order_id` joins an
   agent observation only through the tenant's declared account binding (one
   per provider family). A Stripe ID's prefix gives the object type (the
   mappers' own table), and a Shopify `order_id` is an `order`. The
   object key covers provider family, realm, account, object type and ID, so
   it is the same key the correlation engine indexes. From the matched
   observation the reader follows linked verdicts with the existing
   `CorrelationService` chain. Each case where the join can't be made is a
   named gap instead of a guess:
   - no binding;
   - a test-realm binding;
   - a reference whose provider or type is unknown;
   - no match;
   - unproven candidates only.

   A declared principal is shown as declared, never as proof.
3. **Four-layer paths.** From the agent and action-record vertices the proof
   chain names, the reader walks real graph edges (BFS) up to the requested
   depth. Each edge is classified with `classify_edge_type`, then filtered by
   layer and time range. Edges classified as structural or excluded, including
   `CORRELATED_ACROSS_SOURCES`, are shown as evidence links but never counted
   in the four layer counts. Device and model vertices are excluded from
   actor counts.
4. **Opt-in graph view.** `POST /v1/campaigns/{id}/graph` gains
   `view: "attribution_v1"` with the brief's request shape (`conversion_id`,
   `model`, `time_range`, `relationship_layers`, `depth`, `max_nodes`,
   `max_edges`, `continuation_token`). Without `view`, the response is
   byte-for-byte today's. The ceilings stay at depth 3, 500 nodes, 1,500 edges
   and 10 seconds.
5. **Credit and money rules.**
   - Only model credits carry money. Amounts are decimal strings with a
     currency; refund, chargeback and unpriced states are preserved.
   - If the requested model has no matching active run, the read returns
     `state: "unavailable"` with reason `no_run_for_model`.
   - Reading never starts a run.
   - Gross and net ROAS need complete campaign spend coverage for the window,
     positive spend and compatible priced revenue. Otherwise the ratio is
     null and the reason is given; observed spend stays visible.
6. **Stable cursor.** The continuation cursor is an opaque position bound to:
   - the tenant;
   - a rights fingerprint (caller permissions plus the campaign);
   - the filters;
   - a snapshot digest (active run IDs plus credit IDs plus a proof-chain
     digest).

   The server recomputes each digest on every page. A cursor is rejected with
   `ATTRIBUTION_CURSOR_STALE` when the data changed and with
   `ATTRIBUTION_CURSOR_DENIED` when rights or filters changed (T29, T30).
7. **Unavailable is not zero (T31).** Every block of every read carries
   `state` set to `available`, `empty` or `unavailable`, plus a reason. A failed
   repository read is `unavailable`, never 0 or `[]`.
8. **Overview and Influence scope fix.**
   - `get_overview` passes the time range to `campaign_credit_summary`.
   - The web overview and Influence tab both use the page's model and time
     range.
   - The page shows "Unavailable" when the credit read failed, even if legacy
     fields hold zero.
9. **Web app**, behind the frontend flag `attribution_graph_v1` (default off):
   - **Influence tab:** a conversion list from the campaign's active credits
     in scope. Opening a conversion shows `explain_conversion`: the credit
     split, money, touches, the proof chain and gaps.
   - **Open in graph:** deep-links to the Entity Graph with the campaign
     overlay set to that conversion's `attribution_v1` subgraph, so the canvas
     renders the same nodes and edges. Selecting an edge shows its evidence,
     timestamp and source.
   - With the flag off, both views look exactly as today, apart from the
     scope fix, which is a correctness repair and ships unflagged.
10. **Access Kit.** New operations, each also a CLI command and an MCP tool,
    with strict schemas:
    - `attribution.explain_conversion`
    - `attribution.campaign_graph`
    - `attribution.coverage`

    Each is `campaign:read` and is not offered to delegated OAuth. The four new
    route capabilities stay off the delegated allowlist. Raw click IDs,
    payment references and secrets never appear in output: references are
    tenant-scoped digests.
11. **Parity test (T35).** One seeded fixture reads the same conversion
    through:
    - the reader;
    - the HTTP graph route;
    - the Access Kit operation (HTTP and stdio MCP tool);
    - the web app's data mapping.

    It asserts identical credit IDs, amounts, gap reasons, timestamps and
    rights.

## Non-goals

- Live provider sync, the advertising waves, the tenant-export pilot and
  provider certification. These follow D and need commercial access. Every
  register case stays `Unverified`.
- Persistent graph writes (`ATTRIBUTED_TO_CAMPAIGN` edges) and a provider
  object index table. Reads join at read time. The brief says to add an index
  only if lookups prove slow, and to add writes only after reconciliation.
- Search demand and probe series beside credits (the rest of T25). D enforces
  T25's rule that only an observed, eligible touch earns credit, by
  construction: queries, citations and probes are never credit inputs.
  Separate demand and probe series stay with the visibility work.
- Reverse lookup by task or agent. This follows once the conversion path has
  been piloted.

## Anti-goals: failures even if the code works

- A credit, amount or gap differs between two surfaces for the same
  conversion and snapshot.
- A join made on name, shared page, campaign ID alone or time proximity.
- A declared principal or a correlation token alone treated as proof of
  authority.
- A failed read rendered as zero, or a ratio shown over a spend gap.
- Two runs or two models mixed in one answer.
- Reading triggers reattribution, a sync or any write.
- Data from another tenant, or a hidden edge, counted in totals.

## Constraints

- Observation-only (ADR-012).
- Delegated OAuth carries only `read`.
- The temporal gate bans `datetime.now()`. Use the repo's clock helpers.
- Generated docs are regenerated, never hand-edited.
- Source-linked docs are reviewed before their hashes are refreshed.

## Approaches

- **Two PRs (reader first, then web).** Smaller reviews, but the web app
  would keep disagreeing until the second PR landed. Rejected by the owner.
- **Extend Campaign 360's projection to carry the graph.** It reuses the
  frame contract, but the graph's cursor and size limits don't fit
  per-slot frames. Rejected.
- **One reader module behind every surface, in one PR (chosen).** Parity
  holds by construction. There is one review; the final whole-branch review
  is the single gate.

## Rulings made in design

- **Snapshot.** The snapshot is the digest of the active run IDs, the credit
  IDs and the linked-verdict IDs, not a point-in-time database read. This is
  enough to detect change between pages and to compare surfaces, and needs no
  new storage. If wrong, a time-travel snapshot needs storage later.
- **Model selection.** Each conversion has one active run, so `model` is a
  filter on that run, not a choice between runs. If wrong, comparing models
  side by side needs stored per-model runs (the brief's "never combine runs"
  still holds).
- **Proof chain depth.** It reuses the correlation service's chain limits,
  and the graph walk adds at most `depth` hops from the chain's actor
  vertices.
- **Cursor binding instead of signing.** There is no shared cursor-signing
  key. The cursor carries digests that the server recomputes, as the Access
  Kit's operation cursor does. Tampering with the position can only page
  within data the caller may already read. If wrong, a signing key can be
  added later without changing the format.
- **Frontend flag.** The web app's flags are deployment-wide
  (`VITE_FEATURE_FLAGS`), not per-tenant. The new views use one such flag,
  default off. If wrong, a per-tenant gate needs a flag service.
- **The flag gates only the new web views.** The scope fix is a correctness
  repair, so it ships unflagged.
