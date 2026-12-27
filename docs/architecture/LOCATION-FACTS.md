---
title: Location Facts (C3)
slug: architecture/location-facts
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
source_files:
  - services/api/graph/geo/location_policy.py
  - services/api/graph/geo/location_authority.py
  - services/api/graph/geo/location_producers.py
  - services/api/graph/geo/location_facts.py
  - services/api/graph/geo/location_summary.py
  - services/api/graph/geographic360/history.py
  - services/api/shared/geo/coarse_address.py
canonical_owner: backend@aether
estimated_read_minutes: 6
toc_depth: 2
---

# Location Facts (C3)

Location reaches Aether from four sources. Each goes through one authority,
`record_location_fact`, and lands in two places:
- the location store, a read model;
- the governed graph, as tenant-owned edges to shared place vertices.

The graph edges go through `GraphMutationGateway`, so graph history carries
every location change.

## Who may write, and how coarse

| Rule | How it is enforced |
|---|---|
| Nothing is written unless explicitly allowed | The tenant enables each source in its location policy (`/v1/geo/policy`; default none), and the subject must hold a granted `location` consent. That registry purpose always requires explicit opt-in. Consent may sit under the canonical entity id or an SDK user id that resolves to it. |
| The graph holds country / region / city only | `coarsen` removes coordinates, coarse cells and named places before any graph write, whatever the permissions. |
| Finer detail stays in the location store | Only with the tenant's `fine_detail_enabled` opt-in, and shown only to viewers with `location:fine_read`. Otherwise the stored copy is coarsened too. |
| Provider addresses are coarse at the source | `shared/geo/coarse_address.py` reads only country, region code and city. Street lines, postcodes and names are never copied. |
| Small groups are suppressed | `suppression_threshold`: role floor (egress 5, commerce 10, residence or declared 20), rising by about 0.1% of the tenant's subjects up to 25. A tenant may raise it but not lower it. |

## Sources

| Source | Role | Input |
|---|---|---|
| `network_egress` | `network_egress` | The coarse place ingestion's IP lookup already derived (`server_context`), consumed by the `location_fact_recorder` stream consumer. It means where the network exit was, not where the person was. Repeats of the same place are skipped for an hour per process. |
| `commerce_address` | `billing_address` / `shipping_address` | `customer_ref` and coarse `customer_locations` on provider order events, written by the Stripe normalizer from `billing_details.address` and by the Shopify normalizer from `billingAddress` / `shippingAddress`. The Shopify GraphQL pull asks for coarse address fields only when the connection config sets `protected_customer_data_approved: true`, because address fields need Shopify's higher Protected Customer Data tier. The customer resolves to its canonical entity through the source identity registry and Identity 360. |
| `declared_address` | `declared_address` | `POST /v1/geo/declared`, and the CSV import `location` primitive (country / region / city columns per entity). |
| `context_capsule` | per capsule semantics | `record_capsule_observation`, through the existing capsule rule set, re-keyed to canonical place ids. |

## Graph shape

- Places are platform-owned `Region` vertices with ids such as `geo:country:US`,
  `geo:admin_region:US-CA` and `geo:city:US-CA:san-francisco`. They are created
  once, shared by all tenants, and carry no personal data.
- Each fact is a tenant-owned `LOCATED_AT` (or `UNDER_JURISDICTION`) edge from the
  subject to the place, carrying role, precision and evidence.
- A new value for a single-valued role (residence, egress, billing, workplace,
  ...) supersedes the old one. The old store row is marked `superseded` and its
  edge is expired. Nothing is deleted. An edge another active fact still points
  at (a shipping address in the same city as the old billing address) is kept:
  edges are keyed by subject, place and type, not by role.
- A late-arriving observation older than the subject's current value for a
  single-valued role does not replace it: the older fact is stored, marked
  `superseded` by the newer one with `conflict_state: late_observation`, and
  writes no graph edges (`LocationRecordOutcome.superseded_by`).
- Multi-valued roles (shipping addresses, venues, trips) accumulate.
- A writer can retract a fact it made active (`retract_location_fact`; an import
  rollback or replay does this for the facts its commit created): the row is
  revoked and its edges expire, again except an edge another active fact still
  points at. A fact the retracted one superseded stays superseded.
- The network-egress producer skips an event only when its place is the
  subject's last stored place, seen within the hour; a move back to an earlier
  place (A, B, A) is written. An event an agent sent for the person (top-level
  `agent_id` or a validated agent deployment) is not written as the person's
  network place and raises no datacenter risk against them: it is the agent's
  infrastructure. The agent-execution producer applies the same rule per agent:
  each agent is its own subject in that memory, so agents interleaving in one
  tenant do not reset one another's last place.
- A repeat of the same place refreshes the store row and writes nothing to the
  graph, once its edges were written (`graph_projected_at` on the row). If an
  earlier attempt failed after the store write, the repeat finishes the
  (idempotent) graph writes instead of skipping them.

## Provenance on every fact

The authority stamps:
- `confidence`, by source: egress 0.5, capsule 0.6, commerce 0.8, declared 0.9;
- `observation_semantics`, from the role, never upgraded: a network exit is not
  presence;
- `resolver_version` and the tenant `policy_version`;
- `rights_ref`, the `location` consent receipt that allowed the write;
- `conflict_state`: `superseded_disagreement` when a newer value replaced a
  different one.

Freshness is computed on read (`freshness_state`): fresh within 30 days of
last seen for egress, presence and execution region, and 365 days otherwise.

## Store

`location_facts` rows are upserted in place by a deterministic `location_id`
(tenant, subject, role, place), never delete-then-insert. `first_recorded_at`
survives every refresh. A refresh replaces `source_observation_id` with the
newer event and appends it to `observation_ids` (the last 500, newest last),
so `facts_for_observation(tenant, event_id)` still finds the place an earlier
event was recorded into; it returns active and superseded rows, never revoked
ones. A repeat from the same place within the producer's one-hour dedup is
not re-projected, but its event is still appended to the stored row's
`observation_ids` (`link_observation`), so it too finds the place. For a
person, the link first re-asks the consent authority for `location` consent
(under the SDK id, then the canonical entity): withdrawal leaves the row
active, so a cached place is no licence. Without consent the event is not
linked and the cached place is forgotten, so the next event takes the full
check. That is one
conditional write of `observation_ids` alone, guarded on the tenant and the
active lifecycle at write time, so it never restores a row a DSR erasure
revoked meanwhile. A DSR erasure soft-revokes the rows, and the identity
plane revokes the subject's location edges with reason `dsr_erasure`.

## Reads

- **Geographic 360 `as_of`** composes on graph history.
  `GraphHistoryReplay.subject_state(τ)` reconstructs the subject's live location
  edges at τ. They render through the same row mapping, so caps and suppression
  apply as usual. An erased location renders `suppressed`, and an instant before
  any location reads "no location".
- **`/v1/geo/summary` and `/v1/geo/entities`** aggregate the store with
  suppression. A count is distinct subjects with a location association in the
  roles the response lists (`roles`, `roles_mixed`), never current presence
  (`current_presence_asserted: false`); one subject can be in several child
  places (`subjects_in_multiple_children`). `basis=current` (default) counts
  active associations last recorded in the window; `basis=observed_in_window`
  also counts superseded ones, for where subjects were during the window. A
  metro area is its own level (`metro_area` records), never a city, and each
  child carries its `geo_level`. Conversion and anomaly figures are `null`, with
  the reason in `unavailable_metrics`.

  The summary and entity pages use the same subject type and ID pair. They
  follow explicit region parents in the eligible tenant facts toward coarser
  levels only. Conflicting parents, cycles and missing links cannot establish
  new membership. An explicit country code can still establish the country.
  No coordinates, gazetteer or address lookup fill missing levels. A truncated
  erasure scan excludes superseded rows.

  The global view includes jurisdiction-only records. Counts by jurisdiction,
  agent execution region and network egress are separate. An infrastructure
  entry under a jurisdiction requires that jurisdiction and country on the
  same fact. These counts carry no legal or ownership determination.

  For complete current reads, `current_authority_coverage` groups fresh,
  unexpired facts with explicit jurisdiction policy references. Conflicting
  references for one jurisdiction withhold that group. Execution evidence
  must match a deployment rights reference and an active tenant registration
  for the same canonical agent. Counts group distinct agents by country,
  platform, environment and declared territory status. Small cells and
  small remainders are suppressed. The output omits policy references and
  deployment IDs. A registry failure yields null deployment coverage. History
  never borrows current registration status.

  For a bounded history window, `regional_baseline.observed_history` divides
  the UTC interval into four equal half-open parts by last recorded time.
  In each part the denominator is distinct subjects with observed presence
  in scope and the numerator is those in the child region. A subject may
  occur in multiple regions. The response includes the four shares, the
  first three shares' mean and population variance, and the latest share
  minus that mean. A small numerator, a small nonempty complement or an
  incomplete scan withholds the series. The transition counts instead use
  observation time and compare consecutive, unambiguous countries within
  the observed-presence role. They establish neither travel nor current
  whereabouts.
- **Cluster geography** (`/v1/clusters/{id}/geography`) counts members' location
  facts, not raw vertex properties, with the same suppression. Each member
  counts once, at the place Geographic 360 would show as its primary (role
  priority, then most recent), or its latest fact of a requested `role` or
  `perspective`, so a shipping address and a network place never put one
  member in two countries.
- **Location basis.** Every geography surface returns a `location_basis`
  (`graph.geo.location_basis`): which source it read (canonical facts, graph
  node properties, or the Gold location rollup), how it chose one place
  (primary, a single role, every association, or as stored), and which roles
  and perspectives it counted. Each role belongs to one perspective:
  residential, observed presence, network, commercial, organizational or
  agent execution. `/v1/geo/summary` reports distinct subjects per
  perspective and accepts a `perspective` filter.
- **Place and time.** A recorded network-egress place counts each observation
  in a UTC weekday/hour bin and, when the lookup named the place's IANA zone,
  in a place-local bin converted at the observation's own instant (daylight
  saving per event; never the device's zone). Geographic 360 activity density
  returns both (`points`, `localPoints`).
- **Agents.** An agent's own network place is never a person's location fact.
  It is compared with the deployment's declared `authorized_execution_countries`
  and only a place outside them becomes a Risk360 signal, on the agent.
