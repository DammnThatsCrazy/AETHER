---
title: Frontend Data Truth Inventory
slug: audits/frontend-data-truth-inventory
section: architecture
visibility: I
audience: [dev-senior, architect, ops]
status: stable
since_version: "0.1.0"
source_files:
  - apps/aether-web/
  - apps/kyber-web/
  - apps/demo/
  - scripts/validate_frontend_data_truth.py
  - scripts/docs_extract/extract_frontend_data_truth_inventory.py
reviewed_source_commits:
  - commit: "95e6c54f"
    reason: "Reviewed the Aether frontend route/history context fixes, explicit shared ESM imports, and Data Exchange E2E graph-scope fixture. Runtime data-truth counts and the test-only fixture classification remain unchanged, so no body update was required."
  - commit: "453f71f9a"
    reason: "Reviewed the Access Kit webhook delivery-history type correction. It uses the API response type directly; tenant-owned webhook state, delivery history, and one-time secret behavior are unchanged."
  - {'commit': '101c57aa', 'reason': 'Default API and CDN hosts moved from the unowned aether.network to api.olympuslabsml.com and cdn.olympuslabsml.com, and the Access Kit package to @olympuslabs/aether-access-kit; any old host in this doc was updated in the same change, behavior otherwise unchanged.'}
  - {'commit': '2676ca17', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': '418c78d4', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': '0d252082', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': 'f74f8919', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
source_hashes:
  "apps/aether-web/": "sha256:46141d50403f13ef2a40b661c9ea7adff22ea818e631b90f8135eeaf562e757b"
  "apps/demo/": "sha256:3ac6a6e98824000241d9e03ba38cfb251190a6e86a8c1abfddfd0b384b091902"
  "apps/kyber-web/": "sha256:a644d91ed8566b9b3dc0ec09d71a61ceefada6ceaa0d8af1f663aeeec81b1536"
  "scripts/docs_extract/extract_frontend_data_truth_inventory.py": "sha256:e51b21de00c3d6a4b38993c3aa40c3988477edf2c9987b5bf3b987d11b27dd47"
  "scripts/validate_frontend_data_truth.py": "sha256:25de73c82ac07cdc52b7a9be8d7f8ef69ff50ca7ba735c1e8d51652dcf92636c"
---

# Frontend Data Truth Inventory

This audit records every original search finding across Aether, Kyber, and the
Demo App. The complete line-level inventory and terminal disposition is the
generated
`docs/_generated/frontend-data-truth-inventory.json` artifact; this document
states the classification and release interpretation.

## Final disposition

- Historical findings classified in PR1: 714.
- Pending historical findings: 0.
- Runtime Aether mock or fixture imports: 0.
- Runtime Kyber mock or fixture imports: 0.
- Runtime Demo App mock or fixture imports: 0.
- Browser MSW startup paths and public workers: 0.
- Remaining fixtures are test-only and live under the validator's narrow test
  path allowlist.

The Kyber Journey Explorer's Web3 verification action calls the tenant-scoped
backend RPC verifier and renders its returned status. It does not infer chain
execution from local UI state or infer payment settlement from an execution
receipt.

The Aether Journey Explorer's economic-operation panel calls the tenant-scoped
Journey evidence endpoint. It displays only explicit source-linked operation
references and reports an empty state when the journey contains no shared
commerce reference; it does not synthesize a match or copy operation value.

The customer webhook settings surface reads tenant-owned endpoint state and
bounded delivery history from the backend. Creation and secret rotation reveal
the generated signing secret once; active state follows a successful signed
test. The Usage & Plan view reads usage from the billing authority and labels
Access Kit interactions as non-billable rather than synthesizing a local count.

Agent 360's external-agent panels read tenant deployment/run evidence and a
separately source-labelled public marketplace catalog from backend routes. The
deployment view exposes explicit identity-binding status, and lists the
deployment's authorized execution countries from the backend record, or "Not
declared: execution place is not judged" when there are none. It lists the
authorized operating hours the same way ("Not declared: execution time is not
judged"). The decision intelligence investigation renders a
recommendation's lineage from the backend as sent: each stage keeps its
observed, resolved, inferred, authorized or measured claim, an empty layer is
shown as empty, a partial read is labelled partial, and a failed read is
"Lineage unavailable", never an empty chain. Run evidence presents
economic matches, canonical delegation resolution, event-time grant evaluation,
and occurrence as separate states; source assertions are labelled, and an
external action remains unverified without a server-owned receipt. The catalog
display does not treat public listings as tenant graph nodes, and run coverage
is withheld when the evidence source is unavailable.

The Agent 360 behavior panel reads the backend-owned behavior read model and
renders its per-section `available` / `partial` / `unavailable` state; it does
not derive rates, preferences or decisions in the client.

The Agent 360 agent communication panel (`features/agent-communication/`)
reads `/v1/agent-communications/agents/{id}/contacts`, `/runs/{id}` and
`/observations/{id}/detail`, and shows the server's state word (`disabled`,
`unknown`, `missing`, `degraded`, `available`). Unresolved peers and off-roster
contacts are badged as the server reported them. The client computes no peer
counts or swarm membership. Message bodies are never fetched on load. The
original and a translation open only on an explicit click through the audited
render route, and a translation is labelled as an interpretation. The message
detail is keyed by observation id, so opened content is dropped when another
message is selected.

The Agent 360 work evidence panel and the run's work evidence section
(`features/work-evidence/work-attempts-panel.tsx`) read
`/v1/work-evidence/agents/{ref}/attempts` and `/runs/{id}/attempts` and show the
server's state, verdicts, tally and accepted share as returned. The client
computes no rates and treats an unreviewed attempt as unreviewed, not rejected.
Nothing is read while `work_evidence_enabled` is off.

The Agent economics page and its panels (`features/agent-economics/`) read
`/v1/work-evidence/economics/*`. The server classifies every amount and decides
each answer. The client adds whole periods of one unit for the agent panel and
draws the rest as returned. `unknown` keeps its own label and is never shown as
zero or as a pass. Samples carry a notice on every tab. The Add records
tab shows the server's dry run first, with every skipped source and unreadable row,
and stores only on a second click. A review is started and closed only on today's own
records. The out-of-date notice, the methods and the least-data counts are drawn as
returned. The Shared orders tab draws both sides and each match or difference as the
server returns them, always from today's own records, never a sample. The Kyber agent telemetry
page reads `/diagnostics` for the open tenant, which holds counts and codes only.
Nothing is read while `agent_economics_enabled` is off.

The trading panels (`features/trading/trading-panels.tsx`) and the Trading
platforms page read `/v1/profile/{id}/trading-activity`,
`/v1/profile/{id}/agent/trading`, `/v1/profile/{id}/trading-reconciliation`
and the trading coverage endpoint, and show the server's observations,
consistency results (order protection, checklist gates, reduced sizing),
reconciled orders and issues, states (`empty`, `suppressed`, `unavailable`)
and rates as returned. An indeterminate filled quantity is shown as
"Indeterminate" and incomplete fee totals are named, never filled in. The client computes no classification or attribution
rate, sums no fills or fees,
and shows platform names only when `trading_platform_labels_enabled` is on.
Nothing is read while `trading_observability_enabled` is off.

The agent sessions import page (`pages/imports/agent-sessions-page.tsx`) reads
`/v1/agent-sessions` and shows the server's inspection result, summary, gaps
and stored sessions as returned; it computes no summary of its own and says
import is turned off when the server does not mount the routes.

The Flight Recorder (`features/flight-recorder/`, `/explore?view=flight`) reads
`/v1/agent-sessions/{session_ref}/run`. Lanes, results, decisions and gaps are the
server's. The client only places steps in time, folds a finished call into its
start, and groups steps that are too close to draw, with an exact count of the
steps and of the calls that failed or were not permitted. Where the
computer's clock was behind, it spreads the steps evenly in file order and says that
distances there are not real.

Choice 360 (`features/choice-360/`, `/choice360/:decisionRef`) reads
`/v1/choice360/decisions/{decision_ref}`. Options, results, the reason's verdict, the
evidence count and the gaps are the server's; the client puts them in words and finds
which of them differ between two moments. Its timeline shows order, not time, and says so.
How far the person is shown, the group's name and why an activity list is missing are
the server's too. The setting's rule in Settings reads and writes `/v1/choice360/people`.

Case files (`features/case-files/`) read `/v1/choice360/case-files` and
`/v1/choice360/shared/{release_ref}`. Whether the seal checks, who the person is and how
often a file was opened are the server's; the client only puts them in words. A file whose
seal could not be checked says so and is not called unchanged.

Ghost Market (`features/ghost-market/`, `/explore?view=ghosts`) reads
`/v1/choice360/ghosts` and `/v1/choice360/ghosts/sessions`. Which option was used, dropped
or blocked, the reason, the counts and whether an option was observed are the server's.
The client puts them in words, sizes the bars from the counts and says when not everything
was read. It never adds a person's own sessions to the workspace's numbers.

Agent Weather (`features/agent-weather/`, `/explore?view=weather`) reads
`/v1/choice360/weather` and `/v1/choice360/weather/sessions`. Which tasks used a version,
how each ended and what is unknown are the server's. The client places the tasks on a
time line, turns the counts into shares of their own group and says that a difference is
no proof of a reason.

Parallel Worlds (`features/parallel-worlds/`, `/explore?view=worlds`) reads
`/v1/choice360/worlds`, its `/choices` and its `/recipes`. Which decisions would have been
different, what could not be replayed, the estimate and whether it may be shown are the
server's. The client draws the counts and never names what an agent would have chosen.

The agent leaderboard (`features/agent-leaderboard/`, `/explore?view=leaderboard`) reads
`/v1/choice360/leaderboard` and `/v1/choice360/leaderboard/sessions`. Whether work held,
the adjusted shares, their ranges and the ranks are the server's; the client draws them
and shows every count beside them. "What happened afterwards" on a decision
(`features/choice-360/afterwards.tsx`) reads `/v1/choice360/rewind`, and
`/v1/choice360/echoes` when asked. The marked decision is the server's, and the client
says that nobody knows whether another option would have worked.

Agent patterns (`features/agent-patterns/`, `/explore?view=choices`) reads
`/v1/choice360/patterns/{about}`. Every count, rate and reason for withholding one is the
server's. The client puts them in words and says why a rate is withheld. `used` finds a
provider, model or rule on the server, and each row lists its 20 newest tasks. Work that began before
the period (`began_earlier`) is stated apart and is in none of the counts.

Agent work (`pages/agent-work/`, `/agent-work`) reads `/v1/agent/agents/work`. The server
finds the runs by exact reference, and the page shows its state (`found`, `ambiguous`,
`not_found`) and every gap. Who can close a gap (`owners`) is the server's answer as well. A plan
without agent work and a role without the right are told apart, by the server's code.

The propagation page's comparison of one relationship, the attribution view of Campaign 360,
the disputes on a fund trace, the cluster members at a chosen moment and "Results side by
side" in Case Evidence draw what their routes return. A total, rate or claim of effect that
the server withholds stays withheld, with its reason.

The agent city page (`features/agent-city/`, `/agent-city`) reads `/v1/agent-city`:
seeded, made-up facts, labeled so by the server (`synthetic: true`) and on the page. The
client counts the tasks that had started by the chosen moment and how each stood then.
Without a city company it shows no data and names no company.

The execution explain page (`features/executions/`) reads
`/v1/executions/{id}/explain?run=` and shows each value with the grade the
server sent. The client sums nothing: the total is the server's `cost_total`,
or the server's `total_state` and known part when that is `null`. A client's
account of a call is shown on its own line, never in place of the server's value.

Governed 360 frames (`ExperienceFrameGroup`) on Agent 360, Profile, Journey,
Episode, Relationships and Cluster 360 show each slot's state, reasons and
evidence count exactly as `POST /v1/experience360/frames` returns them; a
surface that fails shows its own error without hiding the others, and slot
content is never formatted in the client. A frame that breaks the frame
contract (wrong subject, unrequested or missing slots, invalid or mismatched
instants, a fresh slot from a future source, `ready` with an unusable required
slot, content in a withheld slot) is shown as an error with its violation
codes, never rendered.

The user profile's identity confidence is the server's `overall_confidence`;
when it is null (no scored identity cluster) the page shows "not scored", never
0%.

Campaign 360 renders priced principal and unpriced native amounts independently.
A missing quote leaves the USD total unavailable if no action was priced.
The campaigns page keeps the decimal string for the priced total, including
values above the JavaScript safe integer limit. It displays an explicit warning
when the wallet rollup is unavailable.
The wallet tab labels observed or pending transactions separately from
failed transactions and shows ownership proof only at its recorded time.

The profile page reads the summary, rewards, platforms, journeys, financials
and wallets envelopes through `pages/user-profile/profile-contract.ts`, whose
tests use fixtures regenerated from the backend aggregator, so a field the API
does not send cannot read as empty data. Activity counts come from
`snapshot.activity` and show "—" when the session rollups are unavailable (a
bounded read's counts carry "+"); rewards show granted and available value per
unit, never summed across units, and no tier or points the API does not
report; when the server read only the latest reward events, the available
balance reads "Not established" with a note that totals cover those events; financial totals are the USD summary, or say that some amounts have no
USD rate; a journey chain or a journey still under way shows no completion
rather than 0%.

The Agents page's connected-tools section renders `GET /v1/agent-interface/activity`
as returned: counts come from audit ledger rows and cover only the loaded pages
(the page says older calls are not counted yet, and **Load more** fetches the
next page by `next_cursor`; a refreshed first page drops the pages loaded
after it, so totals never mix two snapshots), and tool names are shown as what each tool
reported about itself.

Kyber's Agent Lineage page renders the lineage fleet and investigation cases as returned: a failed reconcile shows its error, a hypothesis shows the engine's state beside any reviewer conclusion, and a conclusion is labelled with its reviewer, never shown as verified attribution.

Kyber's Review page (`/review`) renders the opened tenant's agent review batches
as returned, with every proposed change. After an approval it reports the
server's per-change commit results, or that nothing was written and why.

Kyber's pages about one tenant read that tenant's own stored records through
`/v1/kyber/tenants/{id}/read/`, and ask for the tenant to be opened before asking for
any. A part that cannot be read says so beside the parts that can. A score the server
does not send is shown as missing, never as zero.

Kyber's Graph History page (`/graph-history`) renders `GET /v1/kyber/graph-history`
and the tenant read as returned: pass / fail, readiness and blocking reasons are
the server's, a missing run shows "No run" (never a pass), and a checkpoint
read failure is named in the table rather than shown as no checkpoints.

Kyber's Platform agent page (`/platform-agent`) renders `GET /v1/kyber/agent/actions`
and `/keys` as returned. The agent's own words are labelled as its words, and an
unknown or unconfirmed outcome is shown as that, never as done. What waits for the owner is its
own read (`?status=pending`), so a long history cannot hide it, and a full page says so.

Settings → AI Agents reads no tenant data. Its harness list, earned status and
config shapes are the generated agent catalog, built from the live MCP server.
It never shows or stores a key.

The pages rebuilt from the Claude Design handoff (Home, onboarding, Profiles,
Profile 360, Graph, Campaigns, Campaign 360, Geography, Value, Agents,
Settings, Signals, Risk, Syndicates, Relationships, Communications, Journeys
and Episodes) ship none of the design's illustrative people, counts or live
counters. Every figure comes from an existing tenant read, and a design element
with no backing read is omitted or shown as not reported. The only static data
they add is base geography for the Graph globe and the Geography dot map
(continent outlines, a land bitmask, country centroids); it places tenant
locations and carries no tenant or operational values. The Geography page's
counts come from `/v1/geo/summary` and `/v1/geo/entities` over governed location
facts. A place below the minimum group size is suppressed. Historical
comparisons display only the server's four-part observed-presence series.
Missing or suppressed regions receive no comparison. The entity list uses
the returned subject type to route agents separately from people.

The Campaign 360 attribution drill-down and the graph page's attribution
overlay (both requiring boolean `true` for `attribution_graph_v1`) render the shared
attribution reader's responses as sent: credit weights and amounts are the
server's decimal strings, a withheld or failed read shows its reason rather
than zero, a list amount without a normalized currency shows as "—", and a
task principal is labelled declared, not proof. They add no
static data.

The Economic overlay derives category counts from the visible tenant graph.
Provider names and colors are display metadata. The inspector distinguishes
reported activity from verified ownership or settlement. For MCP series,
a displayed public sample carries its reported time and an approximation
label when the feed allows floating-point inputs. Reports are inspected on demand with separate observed and received times.
The inspector distinguishes a dated graph match from approval of an action.
Timeline positions reflect receipt order. Flow links require explicit
references in the visible evidence. Exposure bars show report counts.
Analysis tables show server-returned rows, their method and excluded receipts. The browser computes no totals. A price scenario is labelled as a what-if and a statistical signal is not called fraud.
Account and chain commands run on the operator's machine. Discovery can
suggest fields, while attribution and unit choices require review.

The source template catalog contains example field requirements. Live
previews come from reviewed local readers. Financial investigations
use authenticated receipt queries. The page controls retain cursors and refetch each page with current permissions. An empty scan can still lead to older imports. Series and enrichment links preserve
the reported, declared or inferred basis. Temporary graph labels reflect
the selected evidence window. Filtering the replay locally leaves the
page summaries unchanged. Labels preserve sub-millisecond event
ordering. A reversal without a new amount replaces the prior settlement label. A missing metric on the latest visible receipt leaves that perspective blank. Base volume and risk indicators never inherit quote currency.
A public measurement guide checks the declared source, stream version,
channel, activity and dimensions before offering unit hints. These hints
do not verify provenance. Explicit units take precedence. Private
reports and custom mappings receive no reader-guide labels.
The custom mapping form exports a plan from user-selected field names.
Discovery suggestions describe declared paths. The synthetic fills preset
supplies a mapping for the starter sample. Neither verifies a live provider.
Each additional participant requires an explicit role choice. A private
single-row preview accepts a prior receipt subject to server checks. Account
history commands run locally and require provider-specific grants. The graph
reports excluded cost fields separately from counted components.

The generated artifact distinguishes:

- remediated runtime behavior;
- reviewed non-operational UI copy or static product metadata; and
- retained test-only fixture support.

## Classification policy

- Runtime synthetic operational data is removed from production entrypoints or
  represented only by explicit backend seed records.
- Test fixtures remain isolated under `test`, `tests`, `test-support`,
  `__tests__`, or test/story filenames and cannot be transitively imported by a
  production entrypoint.
- Static product catalogs may remain only when they describe supported
  capabilities. Tenant-specific connection, health, usage, billing, evidence,
  and operational status always come from the backend.
- A failed request is unavailable, never a successful empty response.
- The Demo App is a real API client for backend seed status and provenance. It
  contains no canonical operational dataset.

## Enforcement

`python scripts/validate_frontend_data_truth.py` is the authoritative source
and bundle gate. The inventory generator preserves historical evidence; it
does not make runtime source clean. CI runs both the validator and the
production bundle scan.
