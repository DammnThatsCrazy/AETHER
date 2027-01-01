# Aether Access Kit

The Access Kit package provides a Node CLI, local MCP stdio bridge, and hosted
stateless MCP HTTP service for bounded customer operations:

- Inspect financial evidence in a tenant using the 22 `financial.*`
  operations. For example, run
  `aether access invoke financial.footprint --input-json '{"subject":{"kind":"agent","id":"agent-17"}}' --json`.
  For all financial reads except trace and outcome, pass `next_cursor` as
  `cursor` with unchanged arguments. Continue through empty pages until
  there is no next cursor. Each page checks consent again. Summaries are
  page-specific and cannot be added across scans.
  See the [integration guide](../../docs/product/public/developers/mcp-feeds.md)
  for MCP tool names, read limits, receipt traces and present-day consent checks.
- Read the observed third-party agent access inventory owned by Agent Access
  Intelligence.
- Read stable, bounded tenant entity pages, one entity, or a one-hop graph
  neighborhood through the identity and graph authorities.
- Discover the adapter's closed read-operation list and invoke a named read
  through the owning API. This list does not report tenant authorization.
- Read the evidence-qualified Agent360 behavior read model for one agent, or
  one reconstructed agent decision, through the agent behavior routes. These
  two operations declare `required_server_permission: agent:manage`.
- Investigate the human → delegation → agent → action graph read-only: a
  person's (or one agent's) attribution timeline, one task's correlation chain,
  and suspicious-activity findings, through the agent correlation routes.
- Read agent ↔ agent communication metadata (WO-15): observed messages, one
  message's detail, an agent's contacts, a run's sequence, the latest structural
  analysis and its interpretations. Never a message body.
- Explain why a campaign got credit for a conversion: the credited
  conversions, one conversion's credits, money, agent proof and gaps, the
  layered attribution graph, and spend/ROAS coverage, through the same reader
  the Campaign 360 page uses.
- Read a minimal tenant account context through the existing `/v1/me` route.
- Read the non-billable Access Kit interaction count through the existing
  billing usage authority.
- Create and read back a bounded, durable continuation for one entity through
  the existing continuation authority, when that API feature is enabled.
- List and revoke durable human sessions through existing tenant account routes.
- Sign in through Auth0 Device Authorization and keep the resulting revocable
  Aether session in the native OS credential store.
- Send one custom application observation through canonical `POST /v1/batch`.
- Serve the supported tenant reads over stateless remote Streamable HTTP MCP.

The observed inventory is not an Aether callable-capability registry. Listing a
record neither grants nor invokes a capability. The Access Kit does not own
authentication, tenant selection, consent, policy, billing, graph access, or
action execution.

## Requirements and setup

Node.js 20 or later is required. In a workspace checkout, install the
repository dependencies and invoke the package scripts or workspace binaries.
After an approved npm release, install the customer CLI with
`npm install --global @olympuslabs/aether-access-kit`; `aether` is the installed command.
Before that release, use the workspace checkout or the reviewed Aether AWS
container image described below. Release validation is available through the
manual `Publish Access Kit CLI and MCP` workflow; it defaults to a pack
dry-run. Before enabling a public release, configure the npm-production
environment with at least one required reviewer and an NPM_TOKEN. The
workflow fails closed if that reviewer rule is absent. The package stays
internal until the staging proof passes: a real publish also requires the
`ACCESS_KIT_PUBLIC_RELEASE_APPROVED` repository variable to be `true`. The
package is not yet published.

The CLI and MCP offer reads and observation submission only; they offer no
operation that acts on the world (sending messages, pausing campaigns). The
API refuses any call they label as theirs that is not one of their named
capabilities.
CLI login requires a persistent native credential store: macOS Keychain,
Windows Credential Manager, or Linux Secret Service. Linux kernel keyutils is
not used as a fallback because it does not persist across restarts.
The native `@napi-rs/keyring` dependency is pinned exactly, and the workspace
lockfile includes its optional platform packages. Its availability still
depends on the host OS credential service; unit tests inject a fake store and
do not prove native Keychain, Credential Manager, or Secret Service access.

Set `AETHER_API_URL` to an API origin if using a non-default environment. It
defaults to `https://api.olympuslabsml.com`; the client requires HTTPS except for
loopback development origins.

Supply only the credential required by the command being used:

| Command | Environment |
|---|---|
| `aether agents capabilities ...` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, with `read` permission |
| `aether entities ...`, `aether access invoke ...` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, with `read` permission |
| `aether agents behavior show`, `aether agents decisions show` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, with `agent:manage` permission |
| `aether continuations create` | A tenant API key or saved/revocable session with `write` permission and an enabled continuation API |
| `aether continuations show` | The same credential class with `read` permission and an enabled continuation API |
| `aether access operations list/show`, `aether access find` | No credential; these describe adapter support only |
| `aether doctor` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, with `read` permission |
| `aether ads sources` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, with `campaign:read` permission |
| `aether campaigns list` | The same credential class with `read` permission; not offered to delegated MCP OAuth |
| `aether campaigns show` | The same credential class with `read` permission; not offered to delegated MCP OAuth |
| `aether visibility overview/gaps` | The same credential class with `analytics` permission and AI visibility enabled for the workspace |
| `aether account context`, `aether auth context` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, with `read` permission |
| `aether usage summary` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or a saved OS credential-store session, through `/v1/billing/usage/summary` |
| `aether auth login` | `AETHER_AUTH0_DOMAIN`, `AETHER_AUTH0_CLIENT_ID`, `AETHER_AUTH0_AUDIENCE` |
| `aether auth logout` | Session stored by `aether auth login` |
| `aether auth sessions list` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or saved OS credential-store session, through the existing tenant session route |
| `aether auth sessions revoke SESSION_ID` | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN`, or saved OS credential-store session, through the existing tenant session route |
| `aether ingest ...` | `AETHER_PUBLISHABLE_KEY` and its bound `AETHER_SITE_ID` |
| MCP inventory, entity, account, and continuation read tools | `AETHER_API_KEY` or `AETHER_SESSION_TOKEN` with `read` permission; otherwise a saved session from the OS credential store |
| MCP `continuations_create` | API key or revocable session with `write` permission; the continuation API feature must be enabled |
| MCP `observe` tool | `AETHER_PUBLISHABLE_KEY` and its bound `AETHER_SITE_ID` |
| Hosted MCP tenant read tools | Per-request `Authorization: Bearer ak_...` or `Bearer sess_...`; a delegated Auth0 MCP OAuth token is accepted only after the opt-in identity and host configuration is applied. A host that cannot set `Authorization` (Copilot Studio's API-key-in-a-header option) may send the raw key as `X-API-Key: ak_...`; only an API key is read there, and an `Authorization` header always takes precedence |
| Hosted MCP `observe` tool | Per-request `X-Aether-Observe-Key: pk_...` plus `X-Aether-Site-ID`, alongside the read bearer |

Set at most one explicit tenant read credential: `AETHER_API_KEY` or
`AETHER_SESSION_TOKEN`; an explicit credential takes precedence over a saved
session. Session tokens are sent using the API's existing `X-Session-Token`
header. When neither environment credential is set, the CLI and local MCP
process best-effort read the human session from the OS credential store.
Explicit environment credentials are never written there. MCP still starts if
the keyring is absent so a host configured only for publishable-key `observe`
can use it; tenant read tools then require an explicit credential or successful
keyring session load. `observe` uses only its site-bound publishable key and
never uses the stored human session. Non-interactive CLI commands with an
explicit API key or human session skip OS credential-store lookup, which
supports headless CloudShell, CI, and ECS jobs; interactive `auth login` still
requires the native credential service.
The publishable key must be a `pk_` credential. The caller supplies the
site-bound ID separately. Aether resolves tenant scope from the key and checks
the required `X-Aether-Site` header against the key's binding. Do not set or
send a tenant ID override. The Access Kit uses a publishable key only for
`POST /v1/batch`, never for reads.

## Programmatic Access Kit client

The package also exports a small Node ESM/TypeScript client. Its named reads
use the same closed operation declaration and REST projections as the CLI and
MCP. Its continuation create/get methods call the existing continuation API.
The caller supplies one tenant credential from its secret manager; the client
does not accept tenant IDs or make graph/provider writes.

```js
import { createAccessClient } from '@olympuslabs/aether-access-kit';

const access = createAccessClient({
  apiUrl: process.env.AETHER_API_URL,
  apiKey: process.env.AETHER_API_KEY,
});
const page = await access.entities.list({ limit: 25, offset: 0 });
const next = page.data.next_offset;
const neighborhood = await access.entities.neighborhood('entity_123', { limit: 25 });
const saved = await access.continuations.create({
  title: 'Review this entity',
  entityId: 'entity_123',
  idempotencyKey: 'review-entity-123-v1',
});
const readback = await access.continuations.get(saved.data.continuation_id);
```

`page` and `neighborhood` include `data`, `request_id`, optional
`api_request_id`, and the API-derived `interaction`. `operations.list()`
describes adapter support; `operations.invoke(id, input)` calls the owning API,
which decides permission and tenant scope per request. The public client sends
`access_sdk` as its accounting surface. Continuation create requires `write`
and an enabled server feature; the entity ID is an opaque reference at create
time and is reauthorized when later resolved. The idempotency key is scoped to
the authenticated principal and same request content. Observation intake
continues to use the Web, Server, and mobile SDKs or the explicit CLI/MCP
site-bound path.

For hosted MCP, the bearer authenticates the MCP request and permits its
tenant-scoped read surface; it does not grant observation-write authority or
select the ingestion tenant. The separate `pk_` key and bound site ID are sent
to `/v1/batch`, where the existing intake authority independently validates the
site binding and resolves the tenant. Treat both credentials as sensitive and
inject them from the remote host's secret manager.

## Agent access inventory

```sh
aether agents capabilities overview
aether agents capabilities list --provider example --limit 25 --json
aether agents capabilities show cap_0123456789abcdef01234567 --json
aether agents behavior show agent_123 --json
aether agents decisions show agent_123 decision_456 --json
aether entities list --entity-type organization --limit 25 --json
aether entities list --limit 25 --offset 25 --json
aether entities show entity_123 --json
aether entities neighborhood entity_123 --limit 25 --json
aether continuations create --title 'Review this entity' --entity-id entity_123 --idempotency-key review-entity-123-v1 --json
aether continuations show cont_0123456789abcdef0123456789abcdef --json
aether access operations list --json
aether access operations show entities.neighborhood --json
aether access invoke entities.neighborhood --input-json '{"entity_id":"entity_123","limit":25}' --json
aether profile360 search --email person@example.com --json
aether profile360 get entity_123 --json
aether profile360 slots entity_123 --slots risk_summary,value_summary --json
aether profile360 evidence entity_123 --json
aether experience360 frame get --surface profile360 --subject-kind entity --subject-id entity_123 --slots identity_spine,risk_summary --json
aether account context --json
aether usage summary --json
aether auth context --json
aether auth login
aether auth logout
aether auth sessions list --limit 20 --json
aether auth sessions revoke SESSION_ID --json
```

## Governed 360 frame read (`experience360.frame.get`)

One bounded read maps to the existing authenticated `POST /v1/experience360/frames`
route (a read; POST carries the structured body). Input is `surface`, `subject`
(`kind`, `id`), optional `requested_slots` (1-32 unique slot IDs of that surface),
optional RFC 3339 `as_of`, and optional `include_evidence`. The adapter accepts
only `profile360`, the one surface audited for design-partner use. The surface, its
subject kinds, and its slot IDs are checked against a pinned snapshot of the 360
catalog (`src/experience360-catalog.mjs`, guarded by a drift test) before any
request; unknown fields, tenant/actor/policy/lens/paging/query fields, and
oversized values are rejected locally. Tenant and actor come only from the
credential, and the server authorizes every call.

```sh
aether experience360 frame get --surface profile360 --subject-kind entity --subject-id entity_123 --json
aether access invoke experience360.frame.get --input-json '{"surface":"profile360","subject":{"kind":"entity","id":"entity_123"}}' --json
```

```js
const frame = await access.experience360.frame({
  surface: 'profile360',
  subject: { kind: 'entity', id: 'entity_123' },
  requested_slots: ['identity_spine', 'risk_summary'],
});
```

MCP hosts call it through `access_invoke_read` with `operation_id`
`experience360.frame.get`; there is no separate tool. `data` is the server's
frame, unmodified: slot states (for example `available`, `degraded`, `unknown`,
`suppressed`), evidence references, limitations, policy dispositions, and
degradation are never promoted or rewritten, and a frame that breaks the frame
contract is rejected as a contract error naming its violation codes: it must
match the requested surface and subject, carry each requested (or each catalog)
slot exactly once and no other, give real zoned instants with a requested
`as_of` echoed, never call a slot fresh from a future source, never be `ready`
with an unusable required slot, and never carry content in a suppressed or
not-applicable slot. The web app enforces the same rules against the same
shared cases (`tests/fixtures/experience360/frame-contract-cases.json`). Audit and
usage references appear in `interaction.references` only when the API returns
them in response headers. The call is made once and is never retried.
Failures keep the HTTP status and add a non-sensitive `category`
(`unauthenticated`, `forbidden`, `not_found`, `conflict`, `invalid_request`,
`rate_limited`, `server_error`) and, for HTTP 429, `retry_after_seconds` when
the server sends a valid `Retry-After`. A frame existing for a surface does not
mean every slot is backed; check each slot's `state`.

The list API is capped at 100 rows per call. Filters and pagination are passed
to the existing tenant-scoped REST routes. Results describe observed external
agent access; they are not grants, Aether tools, or execution permissions.
The client drops rows with malformed capability IDs, bounds every projected
string, and accepts only safe non-negative observation counts. Overview counts
and grouping maps are validated; maps expose at most 50 bounded keys with
non-negative integer values, and the `sampled` flag is set when local
projection truncates a map.

## Profile360 reads

Four named reads cover the usual path: find an entity, open its profile, drill
into a few slots, and cite the evidence.

```sh
aether profile360 search --email person@example.com --json     # -> entity_id
aether profile360 get entity_123 --json                         # full frame
aether profile360 slots entity_123 --slots risk_summary,value_summary --json
aether profile360 evidence entity_123 --json                    # evidence only
```

```js
const { data: found } = await access.profile360.search({ email: 'person@example.com' });
const profile = await access.profile360.get(found.entity_id);
const risk = await access.profile360.slots(found.entity_id, ['risk_summary']);
const trace = await access.profile360.evidence(found.entity_id);
```

MCP hosts get `profile360_search`, `profile360_get`, `profile360_slot_get` and
`profile360_evidence_get`, including over the hosted server with delegated OAuth
(they need only `read`). Search sends the identifier in the request body
(`POST /v1/profile/resolve`), never in the URL. Every slot carries a server
freshness verdict (`fresh`, `stale` or `unknown`) next to its state; a `stale`
or `unknown` slot is still returned and must not be treated as current. The
evidence view copies each slot's evidence, provenance, freshness and reason
codes from the server and leaves out slot content.

## Records

Two named reads return a whole Record in one governed call: everything known
about one entity (or agent), or what connects two entities. The server composes
them from existing 360 frames; each slot keeps the state and evidence it
reported, and entity activity is split direct / delegated / downstream.

```sh
aether records entity entity_123 --json                     # Entity Record
aether records entity agent_7 --subject-kind agent --json    # Agent Record
aether records relationship entity_123 entity_456 --json     # directed pair
```

```js
const record = await access.records.entity('entity_123');
const pair = await access.records.relationship('entity_123', 'entity_456');
```

MCP hosts get `record_entity_get` and `record_relationship_get`, including over
the hosted server with delegated OAuth (they need only `read`). The routes are
`GET /v1/profile/{entity_id}/record` and
`GET /v1/relationships/{source}/{target}/record`; both are listed in
`GET /v1/experience360/catalog` under `records`.

## Governed reads

Five named reads answer operational questions about the tenant's own data, each
with its own state and limitations:

```sh
aether governed sources --json                    # SDK apps and provider connections
aether governed connection conn_123 --json        # one connection + health, no secrets
aether governed coverage --json                   # missing slots per 360 surface
aether governed lineage orchestrator/child --json # ancestors and sub-agents
aether governed graph-changes user:t:1 --limit 50 --json
```

MCP hosts get `governed_sources`, `governed_connection`, `governed_coverage`,
`governed_lineage` and `governed_graph_changes` (delegated OAuth included); the
Node client has `access.governed.{sources,connection,coverage,lineage,graphChanges}`.

## Finding a read and checking readiness

```sh
aether access find task chain --json   # up to 5 ranked reads, with CLI, MCP tool and input schema
aether doctor --strict --json          # exit 0 clean, 2 attention, 1 error
```

`access find` (MCP `access_find`) ranks only the reads this caller is offered,
locally, without calling the API; a 2–200 character query is required.
`access_operations_list` pages at most 50 operations per call: pass its
`next_cursor` back as `cursor`. The cursor is bound to the caller's offered
list, so it fails if the catalog or caller class changed.

`doctor` (MCP `access_diagnose`) runs `governed.sources` and
`governed.coverage` once and reduces them to `clean`, `attention` or `error`,
with counts, findings (`sources_not_healthy:N`, `coverage_surfaces:N`,
`readiness_blocked:N`, `limitations:N`, `tenant_mismatch`,
`read_failed:<operation>`) and the read to call next. A failed read or two
reads reporting different tenants is `error`. The report carries no source IDs
or tenant ID. Without `--strict` it exits 0 unless the outcome is `error`.

## Ad source, campaign and AI visibility reads

```sh
aether ads sources --json                                      # campaign:read
aether campaigns list --status active --limit 50 --json        # read
aether campaigns show cmp_123 --slots campaign_identity --json # read
aether visibility overview --set-id qs_123 --days 28 --json    # analytics
aether visibility gaps --set-id qs_123 --json                  # analytics
```

- `ads sources` returns ad sources only, with the account masked to its last
  four characters (`••••1234`; four or fewer characters are fully masked).
  Source names, connector IDs, configuration and secret state are never
  returned; `degraded: true` means the overview could not be read.
- `campaigns list` pages with `next_cursor`/`has_more` and returns a fixed set
  of campaign fields (never the tenant or free-form properties).
- `campaigns show` reads the Campaign 360 frame for `campaign_identity`,
  `source_classification` and `signal_sources` only. Each slot carries only its
  own context; conversions, journeys and attribution are not offered.
- `visibility overview` groups synthetic probe results (`question_sets`,
  `claims`, `sources_cited`, `agents`: AI engine answers, not real users) apart
  from `first_party_referrals` and `site_checks`, and labels each in `basis`.
  Both visibility reads use stored results and never start a probe run; a 404
  means AI visibility is not enabled for the workspace (or, for `gaps`, the
  question set does not exist).

MCP hosts get `ads_sources`, `campaigns_list`, `campaigns_show`,
`visibility_overview` and `visibility_gaps` with an API key or session. A
delegated MCP OAuth session carries only `read` and is offered none of them:
they are absent from `access_operations_list`, `access_find` and the tool list,
and `access_invoke_read` refuses them by name.

## Agent attribution reads

A model you bring (any MCP host or the CLI) can investigate what a person's
agents did, read-only, through four named reads over the existing agent
correlation routes. Each needs only `read`, and the server authorizes every call:

```sh
aether attribution timeline --person cc-person-1 --json  # every agent of the person
aether attribution timeline --agent cc-claude-trader --json
aether attribution chain task_123 --json                 # one task's evidence-graded chain
aether attribution findings --person cc-person-1 --json  # suspicious-activity findings
aether attribution finding asaf_0123456789abcdef --json
```

MCP hosts get `attribution_timeline`, `attribution_task_chain`,
`attribution_findings_list` and `attribution_finding_get` (delegated OAuth
included); the Node client has `access.attribution.{timeline,taskChain,findings,finding}`.
A finding shows evidence and open competing hypotheses labelled `unusual` or
`unexplained`, never a verdict. Nothing here writes: opening or reviewing a
finding, registering a task, reporting an observation and the agents' own
correlation MCP endpoint are not offered, and the API refuses a CLI- or
MCP-marked call to them (`ACCESS_KIT_CAPABILITY_UNAVAILABLE`).

## Origin attribution reads

Explain where one request came from, or how well origins are covered:

```sh
aether origins explain req_0123456789 --json   # request ID, entry record ID or receipt ID
aether origins coverage --from 2026-12-01T00:00:00Z --to 2026-12-08T00:00:00Z --json
```

MCP hosts get `origin_explain` and `origin_coverage` (delegated OAuth included);
the Node client has `access.origins.{explain,coverage}`. Every field in a chain
carries its own state (`confirmed`, `reported`, `candidate`, `conflicting`,
`unknown`, `withheld`); report it as such, and never present a reported or
candidate field as confirmed. Every allowed call returns an
`X-Aether-Origin-Receipt` header, passed on as `interaction.origin_receipt` in
CLI JSON, MCP and Node results, that your application can attach to the origin
record it posts. Recording origins is not offered through the kit.

## Trading observability reads

Read what people and agents reported about trading they did elsewhere. Aether
observes; it never trades, signs or moves funds:

```sh
aether trading activity ENTITY_ID --json
aether trading agent AGENT_ID --json
aether trading reconciliation ENTITY_ID --portfolio pf-main --from 2026-12-01T00:00:00Z --json
aether trading coverage --days 30 --json
aether trading platforms --q jupiter --json
aether trading classify --route-json '[{"role":"wallet_app","hostname":"phantom.app"},{"role":"aggregator","platform_id":"jupiter"}]' --json
```

MCP hosts get `trading_activity`, `trading_agent`, `trading_reconciliation`,
`trading_coverage`, `trading_platforms` and `trading_classify`; Node callers
reach the same operations through `invokeAccessOperation`. All six need `read`
and are not
offered to delegated OAuth sessions, because reported trading is
consent-gated financial activity. `activity` returns `suppressed` when consent
no longer holds and `unavailable` when the read failed; neither means no
trading. `reconciliation` matches each reported order to the fills naming it
over an optional window (`--from`, `--to`: instants with a timezone, both
exclusive) and portfolio, with fees by asset, the protective stop and named
issues; modes are never summed and amounts are as reported. `coverage` gives
every rate with its numerator and denominator.
`classify` names each step by exactly one of `platform_id`, `hostname`, or
`chain_id` with `contract_address`, and returns `known`, `unknown` or
`ambiguous`; a label identifies a platform and is never a trade or ownership
claim. Submitting observations, the tenant registry and the Dune label feed
are not offered through the kit; send observations to the REST intake with a
write key.

## Runtime reads

Explain one action in one run, or list your own devices:

```sh
aether executions explain exec_0123 --run run_0456 --json
aether devices list --start 2026-12-01T00:00:00Z --end 2026-12-08T00:00:00Z --json   # default: last seven days
```

MCP hosts get `execution_explain` and `devices_list` (delegated OAuth included);
the Node client has `access.executions.explain(id, { run })` and
`access.devices.list(input)`. Every explain field is graded `observed` (server
fact), `declared` (a client report or configuration) or `unavailable`; report it
as such. `cost_total` is `null` unless every attempt has an observed cost in one
currency: read `total_state` and `known_cost_by_currency` instead of adding up
attempts yourself. Devices never include device names or push tokens. Both
results drop tenant identifiers, and an explanation adds a `deep_link` to its page
in the web app. When a client report disagrees with the server's record of the
same call, the attempt keeps the server's values and lists the client's own under
`client_reported`. See
[EXECUTION_EXPLAIN_API](../../docs/reference/api/EXECUTION_EXPLAIN_API.md).

## On-chain campaign reads

Read a campaign's verified on-chain results, and what its wallets did next:

```sh
aether campaigns web3 CAMPAIGN_ID --start 2026-10-01 --end 2026-10-31 --json
aether campaigns web3-finance CAMPAIGN_ID --start 2026-10-01 --end 2026-10-31 --followup-days 30 --json
```

MCP hosts get `campaigns_web3` and `campaigns_web3_finance`. Both need
`campaign:read`, the second also needs `read`, and neither is offered to
delegated OAuth sessions. `web3` counts only actions the workspace approved and
a chain confirmed. `web3-finance` joins those wallets to the financial reports
Aether holds. It shows a sequence in time, never proof that the campaign caused
the activity. Wallets whose people did not consent to financial activity are
counted in `wallets.verified` and nothing else about them is shown. See
[WEB3_CAMPAIGN_REPORTING](../../docs/reference/api/WEB3_CAMPAIGN_REPORTING.md).

## Campaign attribution reads

Ask why a campaign was credited, with the same numbers the Campaign 360 page
shows:

```sh
aether attribution conversions CAMPAIGN_ID --start 2026-10-01 --end 2026-10-31 --json
aether attribution explain CAMPAIGN_ID CONVERSION_ID --json
aether attribution graph CAMPAIGN_ID --conversion CONVERSION_ID --layers H2A,A2A --json
aether attribution graph CAMPAIGN_ID --conversion CONVERSION_ID --focus TOUCHPOINT_ID --json
aether attribution coverage CAMPAIGN_ID --model linear --json
```

MCP hosts get `attribution_conversions`, `attribution_explain_conversion`,
`attribution_campaign_graph` and `attribution_coverage`; Node callers reach the
same operations through `invokeAccessOperation`. All four need
`campaign:read` and are not offered to delegated OAuth sessions. `explain`
lists every credit on the conversion's active run, marks this campaign's
rows, and reports agent proof as `proven`, `not_proven` or `unavailable`; a
task principal is `declared`, never proof. `coverage` withholds ROAS (`null`
with a reason) when spend coverage is incomplete or models disagree, never
zero. Responses drop tenant IDs and add a `deep_link` into the Campaign 360
drill-down (carrying the requested `attribution_model`, `start` and `end`, so
the page opens on the same read) or the graph overlay. List and graph cursors are bound to the
filters they were minted with: reuse one with other filters and it is refused
(`ATTRIBUTION_CURSOR_DENIED`); if the data changed, start again
(`ATTRIBUTION_CURSOR_STALE`). `--focus` explains one event, one link (`e_…`) or
`campaign:ID`: its links in order, every shortest path from the conversion, every
other possible source, and where the view stops and why. `--roles`, `--channels`,
`--payment-states` and `--min-confidence` choose which links are shown; links that
do not say what was asked for are counted in the `filter_not_stated` gap. Neither
changes the snapshot, the credits or the money, and the `deep_link` opens the page
on the same question. Nothing here starts an attribution run.

## Agent communication reads

A model you bring can read what your agents said to each other as metadata:
who talked to whom, over which channel and transport, how each payload decoded,
the language, a run's message order and the structural analysis. Each read is an
existing `GET` under `/v1/agent-communications`, and the server checks
`agent_behavior` on every call:

```sh
aether communications list --run run-123 --channel tool_call --json
aether communications get obs-1 --json        # one stored metadata record
aether communications message obs-1 --json    # the Communication 360 detail
aether communications contacts agent-root --json
aether communications run run-123 --json      # messages and tool calls in order
aether communications analysis --json         # trees, swarms, clusters, dark channels
aether communications interpretations --review-state unreviewed --json
```

MCP hosts get `agent_communications_list`, `agent_communication_get`,
`agent_communication_message`, `agent_communication_contacts`,
`agent_communication_run`, `agent_communication_analysis` and
`agent_communication_interpretations` (delegated OAuth included). The Node
client has `access.communications.{list,get,message,contacts,run,analysis,interpretations}`.
Everything is observed metadata: it never says what a message meant, who
authorized it or who wrote it, and an inferred swarm or cluster is a labelled
interpretation with a confidence. No body is returned. The payload, render and
translate routes are not offered, and neither are ingest, running an analysis,
reviewing an interpretation or applying retention. The API refuses a CLI- or
MCP-marked call to them (`ACCESS_KIT_CAPABILITY_UNAVAILABLE`).

## Agent behavior reads

`agents behavior show AGENT_REF` (operation `agents.behavior`, MCP
`agents_behavior`) calls `GET /v1/agent/agents/{agent_ref}/behavior`.
`agents decisions show AGENT_REF DECISION_ID` (operation `agents.decision`, MCP
`agents_decision`) calls
`GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}`. Both are reads,
owned by `agent_behavior`, and the API requires `agent:manage`; operation
metadata reports that as `required_server_permission` (every other operation
declares `read`). Agent refs and decision IDs are 1 through 256 characters and
inputs are strict.

The read models are backend-owned. Every section states `available`,
`partial`, or `unavailable` with its evidence and reason, and the client
passes them through unaltered after checking the envelope (matching agent ref;
a decision must belong to the requested agent). Inferred behavior is never a
verified fact and a source-reported agent ref is not an identity resolution.
The MCP tools are not advertised to delegated read-only OAuth tokens, which
cannot carry `agent:manage`.

`agents choices show ABOUT` (operation `agents.choices`, MCP `agents_choices`,
Node `access.agents.choices(about)`) calls `GET /v1/choice360/patterns/{about}`
and is offered only where the server has Choice 360 on. `ABOUT` is `selection`,
`instructions`, `corrections`, `dependencies`, `commitments` or `assignments`
(how many people the agents worked for, counted and never named). `--option`
narrows `selection`, `--agent` that and `assignments`, `--after` takes the `next`
of an `assignments` page together with the `from` and `to` of its `window`, `--used` searches `dependencies` by the words of a
name and version, and each is refused elsewhere. The answer covers the
tenant's own tracked agents, is reported by them and not verified, and names no
person. A rate without its denominator is `null`, with the reason in `withheld`.

`agents work find BY REF` (operation `agents.work`, MCP `agents_work`, Node
`access.agents.work(by, ref)`) calls `GET /v1/agent/agents/work` and lists the
agent runs behind one exact reference. `BY` is `run`, `task`, `action`, `event`,
`object` (an order, a post, an incident), `payment`, `agent`, `model` or
`person`; `--model-version` narrows a `model`. The same run has the same facts
whichever way it was found. Several runs for one payment are `ambiguous`, and a
fact that names no run is listed in `gaps`. People are `withheld` unless the
caller may read them. Pass `--before` with `next_before` for older runs.

## Tenant entity reads

`entities list`, `entities show`, and `entities neighborhood` call the
read-protected identity and graph APIs. Tenant scope comes from the credential;
there is no tenant override. List calls default to 25 and cap at 50. Pass
`--offset 0` for the first stable page and follow `next_offset` until it is
null. The route orders explicit-offset pages by durable entity ID. `show` and
`neighborhood` require an entity in the authenticated tenant; neighborhood
traversal is one hop with at most 50 neighbors and 100 returned edges.

Entity responses contain only `entity_id`, `entity_type`, `display_name`,
`parent_entity_id`, `created_at`, and `updated_at`. The client omits
`tenant_id`, duplicate repository IDs, arbitrary `metadata`, and unrecognized
fields. String lengths are bounded before they are returned. This is a named
entity read, not graph search, traversal, identity resolution, or a governed
write. Successful JSON responses include request IDs; with `--json`, CLI
errors are emitted as an `error` object with the API status/code and request
IDs when supplied by the API.

## Account context

`aether account context` calls existing tenant-scoped, read-protected
`GET /v1/me`. Its fixed projection contains account name, plan ID/display name
and limits, billing subscription status/period end, API key count, and the
caller admin flag. It omits tenant and graph IDs, contact email, Stripe
customer IDs, and all unrecognized fields. This read reports account context;
it does not assess ingestion, graph, or product readiness.

`aether auth context` aliases the same account projection. Session list and
single-session revoke call the existing tenant-scoped `GET /v1/me/sessions`
and `DELETE /v1/me/sessions/{session_id}` routes. The list projection returns
only session ID, status, credential class, and expiry timestamps; it drops
principal IDs, token hashes, metadata, and unknown fields. Revocation passes
the supplied session ID to the API and preserves the server response and
request IDs. The adapter does not create, choose, or locally revoke a session.

### Usage accounting and receipts

`aether usage summary` calls `/v1/billing/usage/summary` and projects only the
current billing period and `access_interaction` count. Authenticated CLI and
MCP reads for account context, sessions, entities, and the observed capability
catalog are recorded by the API's existing audit ledger and usage metering
service. The API returns durable audit and usage event IDs in response headers;
CLI/MCP results preserve those IDs in `interaction.references`.
`X-Aether-Access-Surface` is a non-authoritative attribution label (`cli`,
`mcp_stdio`, or `mcp_http`); it never grants access or changes tenant scope.

The Access Kit dimension is explicitly non-billable until Aether configures
and approves a price. The Console's Usage & Plan page shows it as “Access Kit
interactions (non-billable)”; the CLI and MCP summary expose no other usage
dimensions, tenant IDs, or event IDs. Calling the usage summary itself is not
metered, so reading the counter does not increase it.

### Customer Access Kit webhooks

From **Settings → Webhooks**, add an HTTPS endpoint and select the Access Kit
interaction events it should receive: `access.interaction.completed`,
`access.interaction.blocked`, or `access.interaction.failed`.

The endpoint is inactive until its signed test delivery succeeds. Aether
generates the signing secret and displays it once at creation or rotation;
store it in your receiver's secret manager. Rotating a secret disables the
endpoint until it passes another test. Each delivery uses the durable
notification outbox with retries and dead-letter handling; delivery history is
available in the Console.

Event bodies contain the event ID/type/time, surface label, capability ID,
outcome, HTTP status, API request ID, audit event ID, and usage event ID when
available. They omit request/query bodies, entity IDs, and response content.
Destinations are checked for public HTTPS and revalidated with DNS-pinned
delivery; redirects and private/metadata destinations are blocked. Webhook
configuration and delivery history remain tenant-scoped.

### CLI Auth0 sign-in

`aether auth login` uses Auth0 Device Authorization through a dedicated public
Native application provisioned by the existing Terraform Auth0 module:

```sh
export AETHER_AUTH0_DOMAIN=your-tenant.us.auth0.com
export AETHER_AUTH0_CLIENT_ID="$(terraform -chdir=infra/aws/terraform output -raw aether_cli_auth0_client_id)"
export AETHER_AUTH0_AUDIENCE=https://api.olympuslabsml.com
```

The CLI opens Auth0's verification URL and prints the short user code. It does
not start a loopback listener, collect an Auth0 password, request offline
access, save Auth0 access/refresh tokens, or accept a tenant ID. Auth0's device
grant returns an access token, which the CLI exchanges at
`POST /v1/auth/sso/callback` with `session_required: true`. Aether selects the
server-authorized tenant membership. If the API does not advertise human-session
support or returns a legacy `api_key`, the CLI stops without saving or
displaying that key. The API guard refuses session-required exchanges before
identity or tenant provisioning when human sessions are disabled.

Some sign-ins need one more code, which the CLI asks for on the terminal
(prompts go to stderr, so `--json` output stays clean):

- **First-time sign-up.** When the API answers `signup_verification_required`,
  it has emailed a 6-digit code. The CLI asks for it and repeats the same
  exchange with `signup_code`.
- **Two-step verification.** When the API answers `mfa_required`, the CLI asks
  for an authenticator code or one unused recovery code and sends it with the
  `mfa_challenge` to `POST /v1/auth/mfa/verify`, which returns the session.

A refused code (HTTP 400) can be retried up to three times; any other error, or
a third refusal, ends the sign-in. The API's own throttles still apply. Codes
are never printed or stored, and nothing is saved until a session is issued.
Without an interactive terminal, a sign-in that needs a code stops with an
explanation instead of a session.

Only the Aether session token and session ID are stored by the native OS
credential store. On Linux the CLI explicitly requires Secret Service. If the
store is unavailable, login stops before contacting Auth0. If the session is
issued but cannot be saved, the CLI attempts to revoke it through
`DELETE /v1/me/sessions/{session_id}` using the in-memory session token, then
fails without printing that token. `aether auth logout` revokes the saved
session through that same tenant-scoped route before removing the local OS
credential entry. Server revocation and expiry remain authoritative.

Terraform must be applied to create the Auth0 Native client and publish the
public output. The Auth0 tenant must have the applicable login connection
configured, and the Aether API must run with human sessions enabled. External
provider sign-in still depends on provider credentials/configuration for that
Auth0 environment. Those live Auth0 and API checks are deployment gates; local
tests use mocked endpoints. No tenant chooser exists: membership and invitation
resolution stay server-owned. Existing human sessions can still be provided as
`AETHER_SESSION_TOKEN` through a host secret-injection mechanism.

## CLI ingestion

```sh
aether ingest onboarding_step_completed \
  --event-id evt_01JEXAMPLE \
  --session-id sess_customer_setup \
  --anonymous-id anon_customer_setup \
  --sequence 0 \
  --properties-json '{"step":"profile"}'
```

The CLI sends one canonical `track` event to `POST /v1/batch`. The positional
name becomes `properties.event`. The event ID is caller supplied so a caller
can repeat a request after a network failure with the same idempotency key;
session ID, anonymous ID, and sequence are also caller supplied to preserve
identity and ordering semantics across events. The client stamps the library
version, `surface: "cli"`, and canonical envelope version. It does not add a
user ID or consent grant.

The client body limit is 64 KiB. Never send passwords, tokens, payment data,
or other sensitive content in event properties. The server remains authoritative
for event validity, consent/privacy decisions, durable writes, deduplication,
and the per-event `accepted`, `duplicate`, or `rejected` outcome. The CLI
returns those outcomes and reason codes without converting rejections to
success. It does not automatically retry.

## MCP stdio bridge

Start `aether-mcp` using the MCP host's environment or secure secret-injection
mechanism. The bridge supports `agent_access_capabilities_list`,
`agent_access_capabilities_overview`, `entities_list`, `entities_get`,
`account_context`, `usage_summary`, and `observe`. Inventory, entity, account,
and usage read tools use exactly one read credential (`AETHER_API_KEY` or
`AETHER_SESSION_TOKEN`), either explicitly supplied or loaded from the saved
OS credential-store session;
`observe` requires the publishable key and its bound site ID.
Each call makes a fresh REST request. The local stdio bridge can reuse the
saved CLI human session.

`observe` accepts `event_name`, `event_id`, `session_id`, `anonymous_id`,
non-negative `sequence`, and optional `properties`. It sends the same one-event
`track` batch as the CLI with `surface: "mcp"`. Its structured result preserves
the API batch counts, per-event statuses/reasons, batch ID, receive time,
request ID, and any server-returned `usageEventId`, `usageEvidenceId`,
`auditEventId`, and actual `consentReceiptIds`. Those correlation references
are optional because the owning authority may not return them. A rejected
observation remains a server rejection.

`usage_summary` returns the current-period non-billable Access Kit interaction
count through `/v1/billing/usage/summary`. It is available on local stdio and
hosted MCP and does not expose unrelated billing dimensions. Neighborhood
results project only IDs, types, labels, and relationship types; the
`limit_reached` and `edges_truncated` flags state when a result hit a bound.

Entity tool errors set MCP `isError` and include a JSON `error` object with the
API status/code and request IDs when available.

Each supported CLI JSON result and MCP structured result carries the same
`interaction` object from the shared REST client. It includes `version`,
`operation` (`query`, `observe`, or `auth`), `status_class`, `request_id`, optional
`api_request_id`, `http_status`, and recognized server-returned `references`.
401/403 map to `denied`; 423/429 to `blocked`; 206/207 and server responses
with rejected observations to `degraded`; transport/contract failures to
`failed`; other valid responses to `successful`. Original server response data
is preserved, including per-event decisions and any returned batch, receipt,
rights-decision, task, result, approval, usage, or audit reference. The client
does not synthesize missing references or reinterpret server decisions.

There is no combined `doctor` command. `/v1/health` and `/v1/ready` are
infrastructure probes, `/v1/tenant/readiness` is an independent launch-readiness
view, and `/v1/me/usage` is a separate usage view that can report
`insufficient_evidence`. Combining them in the CLI would create an unsupported
diagnostic/readiness authority. Account context must not be presented as a
readiness signal.

The package uses the official `@modelcontextprotocol/server` SDK pinned to
`2.3.1`. The SDK owns stdio framing and remote protocol dispatch.

## Hosted Streamable HTTP MCP

Build the standalone Access Kit image from the repository root:

```sh
docker build -f packages/access-kit/Dockerfile -t aether-access-kit .
docker run --rm -p 8080:8080 \
  -e AETHER_API_URL=https://api.olympuslabsml.com \
  -e AETHER_MCP_ALLOWED_HOSTS=mcp.example.com \
  -e AETHER_MCP_ALLOWED_ORIGINS=https://console.example.com \
  aether-access-kit
```

The container listens on port `8080` and serves MCP at
`/v1/access/mcp` by default. Set `AETHER_MCP_PATH` to change the exact path;
the default avoids the `/mcp*` route reserved for the internal Terraform MCP
operator. Put the container behind TLS termination at the AWS edge. The service
does not need or accept a shared tenant API key in its environment. Configure
`AETHER_MCP_ALLOWED_HOSTS` as a comma-separated list of exact hostnames without
ports or wildcards. `AETHER_MCP_ALLOWED_ORIGINS` is an optional comma-separated
list of exact HTTPS origins (HTTP is accepted for loopback development only).
Server-to-server MCP clients may omit `Origin`; browser requests must match the
origin allowlist. No wildcard CORS is enabled.

Every POST to the MCP path, including protocol discovery and `tools/list`,
requires an `Authorization: Bearer` containing an existing Aether secret API
key (`ak_` plus 24 alphanumeric characters), revocable human session
(`sess_` plus 48 lowercase hexadecimal characters), or an opt-in Auth0 token
issued for the exact hosted MCP resource with `access_kit:read`. When no
`Authorization` header is present, the raw secret API key alone may be sent as
`X-API-Key` (for hosts such as Copilot Studio that set an API key by header
name); session and OAuth tokens are never read from it. The handler validates the
credential against the existing tenant-scoped `GET /v1/me` API for each HTTP
request, then passes the same request-scoped credential to each tool's existing
API route. Aether revalidates authorization and tenant scope on every API call.
OAuth validation also checks the signing key, issuer, audience, expiry, scope,
and durable active Aether membership. An OAuth token is accepted only on named
read routes; it cannot invoke `observe`, revoke a session, or select a tenant.
The hosted MCP service signs each downstream OAuth read using an ECS-injected
`AETHER_MCP_SERVICE_ASSERTION_KEY`. The backend requires that short-lived
assertion before validating an MCP-audience token. Setting an Access Kit
surface header on public REST cannot make that token usable there. API keys
and Aether sessions continue through their existing paths.
The tools are bounded to the declared read operations, entity pages and
neighborhood, account context, observed third-party agent inventory, and (for
API key and session callers with `agent:manage`) agent behavior reads.
No caller-supplied tenant ID is accepted.

`observe` appears in the remote tool list only when that MCP request also
provides both `X-Aether-Observe-Key` and `X-Aether-Site-ID`. The first must be
the `pk_` publishable key for that site; the pair is request-scoped and is
forwarded only to the existing `POST /v1/batch` route. Aether checks the key's
site binding and resolves the tenant. If both headers are absent, `observe` is
omitted; a partial or malformed pair is rejected. The MCP service stores and
logs neither credential. The caller's secret API key or session remains
required for every MCP protocol request, including an `observe` call.

The transport is modern-only for MCP protocol revision `2026-07-28` and uses
the SDK's required `MCP-Protocol-Version`, `Mcp-Method`, and `Mcp-Name`
validation. It is stateless and does not create an MCP session. It supports the
JSON request/response tools in this package, not long-lived SSE streams.
When OAuth is enabled, the service publishes RFC 9728 protected-resource
metadata at `/.well-known/oauth-protected-resource/v1/access/mcp` (and the
root well-known path) and advertises the configured Auth0 authorization server.
Unauthorized responses include a bearer challenge with the metadata URL and
read scope. A validated OAuth token missing `access_kit:read` receives an
`insufficient_scope` challenge; unrelated permission denials do not claim a
missing scope. Auth0 remains the authorization server; the Access Kit does not
issue tokens. Public client registration, Client ID Metadata Document support
by the configured Auth0 tenant, user consent, and actual host sign-in remain
deployment and interoperability gates. Open Auth0 dynamic client registration
is deliberately disabled. Without OAuth configuration, a host supplies an
Aether API key or session on every request.

Container health probes are independent of customer credentials:

| Route | Contract |
|---|---|
| `GET /healthz` | Liveness: `200 {"status":"ok"}` while the process responds |
| `GET /readyz` | `200 {"status":"ready","path":"/v1/access/mcp"}` when API origin, MCP path, and allowed-host configuration are valid; otherwise `503` |

Readiness checks configuration, not live Aether API connectivity or a
customer tenant. The remote handler verifies Aether reachability and the
caller's current access on each MCP request.

The same image includes the standalone CLI. In an Aether-authorized CloudShell
or ECS task, inject the credential through a secret-backed environment
variable and run a CLI command directly; no interactive login or OS keyring
service is required for explicit environment credentials:

```sh
docker run --rm \
  -e AETHER_API_URL=https://api.olympuslabsml.com \
  -e AETHER_API_KEY \
  aether-access-kit node ./bin/aether.js entities list --json
```

Use `AETHER_SESSION_TOKEN` instead of `AETHER_API_KEY` when using a revocable
human session. With a workspace checkout, install the locked package
dependencies and run `node packages/access-kit/bin/aether.js ...`. Let the
cloud secret manager inject the value; do not paste it into shell history,
print it, write it to a file, or pass it as a literal command argument. The
CLI does not log the credential. After public npm release, a customer-owned
CloudShell, ECS task, Lambda container, CI job, or other Node 20+ cloud runner
can install the CLI without ECR access:

```sh
npm install --global @olympuslabs/aether-access-kit
aether entities list --json
```

Configure `AETHER_API_KEY` or `AETHER_SESSION_TOKEN` using that platform's
secret-injection mechanism. This package release is not complete until the
Publish Access Kit CLI and MCP workflow publishes the reviewed version after
its npm-production reviewer gate. For ECS, use the task definition's Secrets Manager/Parameter Store
secret mapping instead of a plaintext environment value in the task
definition.

In a cloud runner with Docker and read access to the published ECR image, pin
the same reviewed digest the MCP service uses and override its default HTTP
server command to run the CLI:

```sh
AWS_ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "$ECR_REGISTRY"
ACCESS_KIT_IMAGE="${ECR_REGISTRY}/aether-access-mcp@${ACCESS_MCP_IMAGE_DIGEST}"
docker run --rm \
  -e AETHER_API_URL=https://api.olympuslabsml.com \
  -e AETHER_API_KEY \
  "$ACCESS_KIT_IMAGE" node ./bin/aether.js entities list --json
```

Set `AWS_REGION`, `ACCESS_MCP_IMAGE_DIGEST`, and the Aether key through the
runner's environment/secret manager. The image runs as the non-root `node`
user. The MCP ECS service itself has no caller credential; do not add one to
its task definition.

### V1 live acceptance

After a deployment is available, run the acceptance runner against an explicitly
selected API and, optionally, hosted MCP endpoint. It makes tenant-scoped
read-only usage and one-row entity-list calls, checks returned audit and usage
references, verifies the count advances, and checks that hosted MCP exposes and
runs `entities_list` and `usage_summary`:

```sh
export AETHER_API_URL=https://api.example.com
export AETHER_API_KEY # inject through the host's secret manager
export AETHER_MCP_URL=https://mcp.example.com/v1/access/mcp # optional
npm run acceptance:v1 --workspace @olympuslabs/aether-access-kit
```

The runner requires `AETHER_API_URL` explicitly and performs no deployment,
staging lifecycle, webhook creation, graph write, or action. Omitting
`AETHER_MCP_URL` skips only the remote MCP checks; local stdio and API tests
remain covered by the package test suite. Treat production live evidence
separately from local tests and run this only against an environment where the
supplied read credential is authorized.

## V1 scope and remaining productization

V1 is a usable, bounded access adapter across the API, CLI, local stdio MCP,
and stateless hosted Streamable HTTP MCP. It supports tenant account context,
observed capability inventory, tenant-scoped entity reads, human-session
management, Auth0 Device Authorization, site-bound canonical observation
ingestion, non-billable Access Kit interaction accounting, and signed outbound
interaction webhooks. Audit and usage receipts come from the existing API
authorities; each surface is an adapter and cannot grant itself tenant access
or write directly to the graph.

The post-773 slice adds a closed read-operation declaration, explicit read
invocation, entity pagination, a bounded one-hop graph read, and opt-in
delegated OAuth resource support. It does not implement saved named profiles,
tenant switching, token refresh, a general graph query language, arbitrary
external tool execution, graph mutation, action dispatch, exports, or
long-running task/result handles. OAuth client onboarding and actual host
conformance, mobile SDK device parity, and desktop bridge integration remain
separate work and proof gates.

The package is configured for public npm distribution but has not been
published. Its release workflow validates and preserves the exact main-branch
tarball; public publication requires the npm-production environment to have at
least one required reviewer and an NPM_TOKEN, followed by an authorized
release run. The AWS image is published to Aether's private ECR and is
available only to principals granted pull access in that account. It serves
the hosted MCP runtime and Aether-owned AWS runners, not cross-account
distribution. Customer-owned AWS and other cloud jobs can install the npm
package after release and inject a tenant API key or revocable session from
their secret manager. The live acceptance runner is included in the package,
but it must be run against an explicitly selected, deployed API and (for the
remote MCP checks) a deployed hosted MCP endpoint. Local package and backend
checks do not claim production readiness or substitute for that environment
evidence.
