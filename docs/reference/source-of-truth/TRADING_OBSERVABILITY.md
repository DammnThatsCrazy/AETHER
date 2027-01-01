---
title: Trading Observability (WO-18)
slug: source-of-truth/trading-observability
section: reference
visibility: I
audience: [architect, dev-senior, ops]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
source_files: [services/api/connectors/external_account_observability/trading.py, services/api/connectors/external_account_observability/trading_service.py, services/api/connectors/external_account_observability/trading_graph.py, services/api/connectors/external_account_observability/trading_coverage.py, services/api/connectors/external_account_observability/trading_routes.py, services/api/connectors/dune_feeder/platform_labels.py, services/api/graph/web3/trading_platforms.py, services/api/identity/profile/trading.py, packages/shared/contracts/trading-platform-registry.json]
estimated_read_minutes: 8
---

# Trading Observability (WO-18)

Aether records reported trading done elsewhere, by people and by the agents
acting for them. It never trades, signs, protects orders, holds keys or moves
funds ([ADR-015](../../architecture/decisions/ADR-015-trading-observability.md)).
Amounts, prices and results are as reported and are not independently verified.

## Observations

`POST /v1/observability/external-accounts/trading-observations` takes one
observation; `.../trading-observations/batch` takes `{observations: [...]}`
with 1 to 100 items and answers each one. Both need `write`, and intake needs
`FEATURE_TRADING_OBSERVABILITY`, `AGENTIC_OBSERVABILITY_ENABLED` and
`AGENTIC_EXTERNAL_ACCOUNTS_ENABLED`.

| Field | Rule |
|---|---|
| `kind` | One of 15: `control`, `seat`, `review`, `follow_up`, `session`, `strategy`, `watch`, `intent`, `order`, `fill`, `rejection`, `position`, `liquidity`, `portfolio`, `performance`. Each maps onto an existing canonical agent event (`KIND_EVENT`). |
| `provider`, `provider_event_id` | The identity key is `tenant | provider | provider_event_id`. |
| `observed_at` | ISO 8601 with a time zone whose offset lies within -14:00..+14:00. |
| `market_family` | `web3`, `brokerage` or `prediction_market`. |
| `mode` | `backtest`, `practice`, `paper`, `live` or `unknown`. |
| `actor`, `principal`, `delegation_id` | The actor is required. A principal must differ from the actor, only an agent acts for a principal, and `delegation_id` is required exactly when there is a principal. |
| `route` | Up to 16 steps, each with a role (`wallet_app`, `aggregator`, `venue`, `pool`, `protocol`, `bridge`, `broker`, `launchpad`, `reporting_source`, `other`) and exactly one of `platform_id`, `hostname` or `contract_address` (with `chain_id`). |
| `details` | Kind-specific: a broker-held stop needs `stop_order_id`; a fill needs `order_id` or `transaction_hash`; wins plus losses never exceed trades; liquidity needs `pool_id` and `chain_id`; an outcome contract needs `market_id` and `outcome`; a review needs `policy_id` and at most 64 gates. Money is an exact decimal string, never a float, with at most 40 significant digits and a magnitude between 1E-40 and 1E+40, so window totals stay exact. |
| `execution_by_aether` | Always `false`. Execution and secret fields are refused anywhere in the body. |

Answers: `accepted` (201), `duplicate` (200, the same digest again),
`conflict` (409, the same identity with a different body), `consent_denied`
(403) and `invalid` (422). A review marked `approved` while a gate failed or
was stale is stored with `consistency.status: inconsistent`.

**Seven-gate checklist.** A review that names `checklist: "seven_gate"` must
report `authority`, `sell_simulation`, `liquidity`, `concentration`,
`creator_history`, `final_quote` and `freshness`; a gate left out counts as
`missing` and is listed in `consistency.checklist.missing_gates`. Timeouts,
errors, stale, unknown and missing gates never pass. A missing or unknown
creator history is the one exception: an approval may stand on it only with
explicit reduced sizing (`sizing: "reduced"`, optional `size_fraction` between
0 and 1, null meaning omitted; `full` with a fraction below 1 is invalid), recorded in
`reduced_sizing_for`. A gate that reports a pass with a `value` on the wrong
side of its own `threshold`, per its `comparison` (`at_most`, such as a
holder-concentration limit, or `at_least`, such as a liquidity floor), counts
as failing. The thresholds are whatever the report states. A gate that sets
`comparison` must give `value` and `threshold` as finite decimals; NaN,
infinity or free text makes the report `invalid` without affecting the rest
of a batch.

**Broker safeguards.** An `order` reports its protection: a broker-held stop
(`stop.kind: broker_held` with its `stop_order_id`), an intended stop only, or
none, returned as `consistency.protection`. An order that reports
`protection_required: true` while open, partly filled or filled without a
broker-held stop is `inconsistent`. Aether runs no gate and protects no order;
these compare only what the report says.

**Erasure fence.** A report is refused (`consent_denied`, reason
`subject_erased`) when an erasure submitted at or after its `observed_at`
covers any human actor or principal, so a provider retrying an old report
cannot write an erased subject back. A stored report whose projection is
still pending is not published by a retry once the fence covers it, even if
consent was renewed. Activity observed after the erasure is new data.

**Consent.** Each human actor or principal needs a `financial_activity`
receipt, and `web3` too when the market family is web3 or the route or
instrument names a chain. Agents need none. A revoked receipt refuses new
reports and suppresses stored ones on read. The purposes checked at intake are
stored on the row (`consent_purposes`) and reads recheck exactly those, so a
revoked web3 receipt also hides a brokerage or prediction-market report that
named a chain.

**Spine and graph.** An accepted report goes to Bronze and the outbox with
provider event id `trading:<observation_id>`. Graph edges are excluded from
the counted layers, keyed once per relationship and carry no amounts:
`ACTED_ON_PORTFOLIO`, `OWNS_REPORTED_PORTFOLIO`, `DELEGATES_TRADING_TO` (human
principal) or `DELEGATED_TO` (agent principal), `PORTFOLIO_ROUTED_VIA` (known
steps only), `PORTFOLIO_REFERENCES_INSTRUMENT` and `PORTFOLIO_USES_WALLET`. The
reported portfolio is a `TRADING_ACCOUNT` vertex with id
`trading_account:reported:<sha24(tenant|portfolio)>`. Platform, instrument and
wallet vertices are each tenant's own copy (`<tenant>:app:<id>`,
`<tenant>:instrument:...`, `<tenant>:wallet:...`; an outcome contract's
identity includes its outcome, so `yes` and `no` stay distinct), so two tenants reporting
the same platform both project. An edge whose relationship key the graph
already holds is not written again, so later reports about the same portfolio
and partial-write retries add no duplicate edges. An agent's report carries
`agentId` in its spine properties, so the Silver projection attributes it to
that agent's behavior history. If the spine or the graph
write fails after the report is stored, sending the same report again finishes
only the part still pending, after rechecking consent (a revoked receipt
returns `consent_denied` and leaves the report unpublished); a graph write
reported as `failed` or `partial` stays pending.

`observed_at` must be a real calendar date and time with an offset no wider
than 14 hours (real zones lie within -12:00..+14:00; PostgreSQL refuses a
displacement of 16 hours or more, and reads order and window by that cast).
Reads order by the instant it names, not its text, because reports carry their
own offsets. Providers are matched without case.

## Platform labels

Sources: `registry` (the 94 built-in references), `tenant_registry` (up to
10,000 rows a tenant uploads), `tenant_dune` (the tenant's own Dune queries)
and `olympus_dune` (operator queries, visible to a tenant only with a grant).

- A tenant Dune feed holds up to 10 queries. Saving one needs the signed-in
  user's `authorize_private_labels`; the grant is `tenant_byod_data` with
  rights `lake`, `graph` and `insights`. The Olympus grant is
  `olympus_provider` with `baseline`, `graph` and `insights`.
- A result is published only when its run completed, was not partial, has 1 to
  1,000 rows and no personal or trade columns. Every row must be a valid
  label: `aliases` and `hostnames` are text (comma or space separated) or a
  list, the label is text, and a chain is a name or numeric chain ID of at
  most 64 characters; a wrong-typed column refuses the result
  (`row_invalid:<code>`) and the run goes on to the feed's other queries. The
  tenant registry applies the same row rules (422). A refused pull keeps the
  previous snapshot. Only the feed's currently configured queries are
  visible: a query removed from the feed stops labelling at once and no
  longer counts toward the cap. A source whose active rows exceed 10,000 is
  withheld.
- The schedule refreshes hourly; the scheduler pages through every active feed
  and applies the hourly due check before its per-tick cap of 1,000, so
  recently refreshed feeds cannot starve the rest; a pull that returns the same labels as the
  current snapshot is `unchanged` and does not replace the previous one, so a
  rollback still restores the last distinct snapshot. A rollback needs the
  schedule stopped; revoking the grant stops label reads at once and stops
  the hourly schedule, and a refresh pulls nothing (`grant_inactive`) unless
  the grant holds. The scheduler runs label refreshes only while both
  `FEATURE_TRADING_OBSERVABILITY` and `FEATURE_TRADING_PLATFORM_LABELS` are
  on. Starting or stopping the schedule writes only the schedule fields, so a
  query change saved meanwhile is kept. The tenant registry cap counts only
  labels not already stored, so corrections still save at the cap. A grant's `expires_at` must be a timezone-aware instant and is
  compared as one. A refresh records only its run on the feed, so a schedule
  stop or query change made while it was pulling is kept. Each publish from a
  refresh is a compare-and-swap against the snapshot read before its pull: a
  rollback (or another publish) in the meantime wins and the refresh's result
  is reported `superseded`. Reads load the configured queries' snapshots by id,
  so snapshots of removed queries never hide a configured one.
- Classification is exact. A step resolves to one label (`known`), none
  (`unknown`) or several (`ambiguous`, with candidates). A label identifies a
  platform and creates no trade, integration or ownership claim.

Routes: `GET /v1/web3/trading-platforms?q=`, `POST
/v1/web3/classify/trading-platform` (`{step}` or `{route}`, a read), `PUT
/v1/web3/trading-platforms/registry`, `GET|PUT
/v1/integrations/connectors/dune/platform-feed` with `POST .../refresh`,
`.../schedule`, `.../rollback` and `.../revoke`, and the operator routes under
`/v1/admin/trading-platforms`. All need `FEATURE_TRADING_PLATFORM_LABELS`.

## Reads

These three reads follow the `onchain` fence and viewer rule
(`governance/policy/viewer_rules.py`): a raised fence, or a rule that does not
give the caller the full view, returns state `withheld` with a `denied_reason`
and no data. The trading profile's `activity` follows the same rule, masked when
the caller's view is `redacted`.

- `GET /v1/profile/{entity_id}/trading-activity`: up to 50 recent
  observations where the entity is actor, owner or principal (51 scanned per
  role, newest by reported `observed_at`, not by arrival, so a late historical
  report cannot displace newer activity). An instrument comes back as an object
  (`asset_class` plus `symbol`, `chain_id`, `address`, `market_id`,
  `outcome`). State `available`, `empty`, `suppressed` (consent no longer holds) or
  `unavailable` (the read failed or the flag is off), never conflated.
- `GET /v1/profile/{entity_id}/agent/trading`: the agent's decisions (`review`,
  `intent`, `rejection`, `strategy`, `follow_up`, `control`, `seat`),
  strategies, desk roles, principals, route platforms and counts by kind and
  mode, with the number of inconsistent reviews and orders and reported order
  protection per mode. Agent 360 composes it as `profile.trading`.
- `GET /v1/profile/{entity_id}/trading-reconciliation?portfolio_id=&from=&to=`:
  reported orders reconciled with their reported fills over an optional window
  (instants with a timezone, both exclusive) and portfolio. Per order, keyed by
  provider, portfolio, order id and mode with the newest report winning:
  quantity, filled quantity from the fills in the same mode naming it, fees by
  asset from those fills (summed exactly; an amount stored before intake bounded
  amounts makes the order's `filled_quantity` null with issue
  `amounts_indeterminate` and lists its mode in `fees_incomplete_modes`, never a
  silent zero), the protective stop
  and its order id (always a string), and named issues (`overfilled`,
  `status_says_filled_but_fills_short`, `fills_complete_but_status_open`,
  `fills_in_another_mode`, `protection_missing`). A fill naming the order in
  a mode with no order of its own is `fills_in_another_mode` and never counts
  toward the order. Fills naming no reported order are `orphan_fills`, shown
  even when the window has no reported orders; on-chain fills with only a transaction hash are
  counted per mode apart. Fees are totalled per mode and never across modes.
  Every row is consent-rechecked; up to 2,000 rows per role are scanned and up
  to 500 orders returned, those with issues first and then newest by reported
  instant whatever the timezone offset (`truncated`, state `degraded`). The Profile Trading
  & DeFi tab shows it with a 7/30/90-day or all-time window.
- `GET /v1/profile/{id}/trading-profile` adds `activity` when the flag is on.
- `GET .../trading-observations/coverage?days=1..90`: per provider, attempts,
  accepted, duplicates, conflicts, consent denials, invalid, missing actor
  evidence and unknown and ambiguous route steps, each with numerator,
  denominator and rate; newest report and data age; label feed states, label
  age and failed pulls (for the shared Olympus feed, only to a workspace
  whose grant lets it read that feed). Only stats inside the window count. Counters are
  updated by compare-and-swap, so concurrent intake for one provider and day
  loses no counts.
- Value 360 `reported_trading` (optional slot, Economic360 section of the same
  name) for `agent`, `entity` and `profile` subjects: counts by kind and by
  mode and up to 20 reported fills, positions, portfolio snapshots and
  performance reports, each with its mode. Modes are never summed and no
  return is computed; `verified` is always false. `suppressed`, `empty` and
  `unknown` follow the profile read; a truncated history is `degraded`.

## Erasure

A subject's erasure deletes every trading observation naming them as actor,
principal or owner (`agentic_observability_records`) and revokes the tenant's
graph edges at their `entity:human:<ref>` and `agent:<ref>` vertices
(`graph_edges`). Revoking consent instead suppresses the rows on later reads
and blocks new projection; edges already written stay until erasure.

The Access Kit names the six reads above (`trading.*`; the reconciliation is
`trading.reconciliation`, CLI `aether trading reconciliation`), keeps them off
delegated OAuth sessions, and names no trading write. The same holds for
frames: the frame policy denies any slot bound to the `reported_trading`
section (Value 360 `reported_trading`) to an `mcp_oauth` credential before
the provider runs (`not_available_to_delegated_sessions`).

Route labels are classified at intake but rechecked on read. A step labelled
from `tenant_dune` or `olympus_dune` whose grant is no longer active is
reclassified from the sources still readable (else `unknown`) and marked
`withheld: label_grant_inactive`, so a revoked grant stops showing the private
name, hostnames and contracts in activity and agent platform summaries.
