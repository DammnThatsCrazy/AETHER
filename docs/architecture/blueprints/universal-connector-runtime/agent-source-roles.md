---
title: Agent Source Roles and Cross-Role Correlation
slug: blueprints/universal-connector-runtime/agent-source-roles
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
source_files:
  - services/api/shared/integration_contracts/source_roles.py
  - services/api/shared/integration_contracts/correlation.py
  - services/api/shared/integration_contracts/correlation_token.py
  - services/api/shared/integration_contracts/streams.py
  - services/api/actions/agent_correlation/engine.py
  - services/api/actions/agent_correlation/service.py
  - services/api/actions/agent_correlation/mcp_server.py
  - services/api/actions/agent_correlation/routes.py
  - services/api/actions/agent_correlation/projection.py
  - services/api/actions/agent_correlation/mappers/__init__.py
  - services/api/actions/agent_correlation/bindings.py
  - services/api/actions/agent_correlation/certification/runner.py
  - services/api/actions/agent_correlation/certification/record.py
  - services/api/actions/agent_correlation/certification/recorders.py
  - services/api/actions/agent_correlation/certification/fixtures.py
  - scripts/certify_agent_correlation.py
canonical_owner: platform@aether
estimated_read_minutes: 12
toc_depth: 3
source_hashes:
  "scripts/certify_agent_correlation.py": "sha256:9d0bd1ef8e4e9100182487db07425f4acdb041bb55376b807d9f6dc4e3dcc5af"
  "services/api/actions/agent_correlation/bindings.py": "sha256:0f096382374681626761a80e8bc75f086468f8aba0105545936e1542a00cfc4b"
  "services/api/actions/agent_correlation/certification/fixtures.py": "sha256:17f25d536f73928ac18b8d1dfe6e3b7ca76f51e844c09eaf6d597caa5bd0df58"
  "services/api/actions/agent_correlation/certification/record.py": "sha256:24b8570f342f378362ae5fdd3c2502b13d1dbcd2253c42202eff474ce599a37b"
  "services/api/actions/agent_correlation/certification/recorders.py": "sha256:c275b92b8020e3c1e65392084affffd72ab970298e176c0aa6c58cd3981f66be"
  "services/api/actions/agent_correlation/certification/runner.py": "sha256:f6a73c32909978d0e554ac9888d3cdccca1c049c28d615e66ca90f8840620bd8"
  "services/api/actions/agent_correlation/engine.py": "sha256:0d7fd8989dbd480ca1007789227099e8c75fbeac6566865887378f382347fc63"
  "services/api/actions/agent_correlation/mappers/__init__.py": "sha256:59e5f0cf7cc580e896fc6a7e2f615a3b5b91ab9d73c2068dbaf05ccc2a47fa03"
  "services/api/actions/agent_correlation/mcp_server.py": "sha256:7874fd5ca9122b5edd60e8bf52009341e33be001d5fa091d7552eb777385e3c5"
  "services/api/actions/agent_correlation/projection.py": "sha256:533ba53fd6932921a34e84667f6c7461eec8099906893da7f1852698ddbeb4bc"
  "services/api/actions/agent_correlation/routes.py": "sha256:3398cc2a70217722f6aefcc5b69df2a4819e71ed77b7d5af273584b56aedc247"
  "services/api/actions/agent_correlation/service.py": "sha256:f543861f02c1b13cbaeac3b8c705fbf51535e093eeeb3af7ca84dec47aa11f67"
  "services/api/shared/integration_contracts/correlation.py": "sha256:2f2074fedca1438b4f18aa2bbc339dabf82ee91275a96db6f9eb0bd783c78513"
  "services/api/shared/integration_contracts/correlation_token.py": "sha256:bdc1861aad5f6d2afcb6f07ad0f9ab67e3f28bca7cfea49b11dda2aa0d0c9ae7"
  "services/api/shared/integration_contracts/source_roles.py": "sha256:002bcc66f8960fec8b92f7d63f8e665cd1a20b6679957bd9459be8d8d81d94ae"
  "services/api/shared/integration_contracts/streams.py": "sha256:cea0cdc53f61bbb90b57a627cd69f032d7cc8d1e2899b4099f04d2cf52ab36ac"
---

# Agent source roles and cross-role correlation

**State:** implemented end to end in the API, with unit and route tests:

- **Contracts:** source roles on stream descriptors, role-pair join rules, and
  the Aether correlation token.
- **Runtime:** vendor mappers for Shopify, Stripe, Ramp, Cloudflare, OpenAI
  Agents, Hyperliquid, Polymarket, and the Aether MCP channel, plus stored
  tasks, observations, join keys, and append-only verdicts.
- **Correlation:** an engine that correlates every new observation and a
  projector that writes only proven links to the graph.
- **Interfaces:** REST routes and an MCP endpoint, mounted by default
  (`AGENT_CORRELATION_ENABLED`).

Account bindings come from verified provider connections where they exist
(see [Verified bindings](#verified-bindings)). Certification against
provider sandboxes is built (see [Sandbox certification](#sandbox-certification)),
and `stripe/event` is `sandbox_certified` from two real Stripe sandbox events
read through the Stripe connector (API version `2026-03-25.dahlia`):

- an existing `payment_intent.created`;
- a `payment_intent.succeeded` from a $1.00 test-card payment on a sandbox
  payment link. The link's PaymentIntent metadata carried a certification
  token, and the payment joined the certification task by
  `aether_correlation_token` (`DETERMINISTIC_BINDING`); replay reproduces that
  link.

`shopify/product_graphql` and `shopify/inventory_level_graphql` are
`sandbox_certified` from a Shopify preview store created through the Shopify
connector. A draft product carried the certification token as a tag and joined
the task by `aether_correlation_token` (`DETERMINISTIC_BINDING`), and its
inventory level was read back after a quantity change. The run also found two
Admin API changes, now fixed in the token recorder: `inventorySetQuantities`
takes the compare value per quantity (`changeFromQuantity`), and it requires an
`@idempotent` key. Preview stores cannot read orders, so `order_graphql` was
then certified on the signed-in development store: a $1.00 custom-item draft
order, completed into order `#1001`, carried the token in its note and a custom
attribute and joined the task by `aether_correlation_token`. That run found
that `Order.staffMember` requires the `read_users` scope, which Shopify grants
only to finance embedded apps and Plus or Advanced stores. On other stores the
staff actor is absent, so a Shopify order's provider-reported actor is usually
only the app. `access_grant_graphql` is certified from the same store's
app installation. Its app is the one that created order `#1001`, but the
order predates the observed grant, so the standing-authority rule correctly
does not link them. A test over the two recorded records shows this, and
shows that the same order arriving after the grant links as a
`PROVIDER_ASSERTED` candidate. That recording also caught a scrubber
limit: it truncated lists at 50 entries, which would have dropped 15 of the
65 scopes and changed the observation. The limit is now 200, and the
record-time mapping check blocks any recording that truncation would alter.
Stripe also has the payment's `charge.succeeded` event recorded. The
webhook-format Shopify kinds stay `uncertified` until an Admin API token is
recorded. That recording showed that newer events name the owning
account in `context`, and the mapper now reads it. The other vendor kinds
report `uncertified` in `config/agent_correlation_certification.json` until
their sandboxes are recorded. Token issuance
needs `AGENT_CORRELATION_TOKEN_KEYS`.

## Why roles, not vendors

Agent platforms now reach business systems through connectors. Two published
examples, both read on 2026-11-14:

- **Shopify's connector for Grok.** The merchant installs it from Grok's
  connector settings and approves access in the Shopify admin. It reads by
  default and writes only after the merchant approves write access. It can
  change products, collections, inventory, percentage discounts, and theme
  copies that aren't live. Orders and customers are read-only, and it can't
  touch refunds, captures, or payments. It acts through the permissions of a
  staff account.
- **OpenAI Agent Builder with a Shopify MCP server.** A merchant builds their
  own agent and connects a Shopify MCP server from the Agent Builder
  marketplace. The published example looks up order status.

The same act is visible from two sides. The agent side knows that a bot
changed inventory because a person asked. The store side records that a staff
account changed inventory. A connector that reads only the store would credit
the staff member. A connector per vendor pair would need a new integration for
every combination of agent platform and business system.

Aether instead decomposes every vendor into **source roles**, declared per
stream, and joins observations by **role pair**. Adding a vendor adds one
provider module. It never adds join code.

## The five roles

| Role | What it proves | Example streams | Evidence ceiling on its own |
|---|---|---|---|
| `agent_runtime` | Who the agent is, its task, tool calls, delegation, the reason it gives | Grok Bot, OpenAI Agents, Claude, Cursor run records | `PROVIDER_ASSERTED` |
| `tool_bridge` | The call where an agent touched a system | A provider's AI connector or MCP server, the Aether MCP server | `DETERMINISTIC_BINDING`, but only through a returned object ID |
| `system_of_record` | The effect; owns its domain facts under the domain pack | Shopify orders and inventory, Stripe payments, Ramp transactions, GitHub pull requests | `PROVIDER_ASSERTED` for the actor it reports |
| `network_observer` | Request-level corroboration on infrastructure the tenant controls | Edge proxy and model gateway logs, signed agent requests | `CRYPTOGRAPHICALLY_ATTESTED`, but only for a verified signature |
| `authority_issuer` | What the agent was allowed to do | Connector write-access approvals, OAuth grants, spend limits, restricted keys | `VERIFIED_AUTHORITY` |

The evidence classes are `PRINCIPAL_EVIDENCE_CLASSES` from
`services/api/shared/agent_lineage/vocabulary.py`; no new vocabulary is
introduced. `cap_evidence(role, cls)` clamps a stream's self-reported evidence
to its role ceiling and never strengthens it.

A vendor plays the roles its streams declare. The runtime maps these today
(see [Runtime](#runtime)); live certification against each provider's sandbox
is still open:

| Vendor | Streams by role |
|---|---|
| Shopify | `system_of_record` (orders, inventory, products); `authority_issuer` (app and connector access grants) |
| Stripe | `system_of_record` (payments, refunds, disputes) |
| Ramp | `system_of_record` (card transactions, bills); `authority_issuer` (card limits, spend policies, approvals) |
| Hyperliquid | `system_of_record` (perpetual fills on a tenant wallet) |
| Polymarket | `system_of_record` (event-contract trades on a tenant proxy wallet) |
| Cloudflare | `network_observer` (AI gateway logs and agent traffic on tenant-owned zones) |
| OpenAI | `agent_runtime` (traces) and `tool_bridge` (function spans) from the tenant's tracing export |
| Grok and other platforms | `agent_runtime` and `tool_bridge` through the Aether MCP endpoint |
| Aether MCP | `tool_bridge` (first-party; issues correlation tokens) |

## Stream contract

`StreamDescriptor.source_role` is optional, so existing descriptors keep
validating. When declared, the descriptor rejects a `domain_pack` the role
cannot emit:

| Role | Allowed domain packs |
|---|---|
| `agent_runtime`, `tool_bridge`, `network_observer` | `agent_activity` |
| `authority_issuer` | `authority` |
| `system_of_record` | `commerce`, `payments`, `communications`, `advertising`, `crm`, `analytics`, `operations` |

`agent_activity` carries the task, tool, delegation, and outcome vocabulary of
`packages/shared/agent.ts` and `agent-lineage.ts`. `authority` carries grants,
scopes, limits, approvals, and revocations, mapped to `AUTHORITY_TYPES`. Both
are contract/policy packs in the sense of the
[runtime architecture](runtime-architecture.md#53-domain-packs-and-provider-expansion):
not schedulers, credential stores, or graph writers. A runtime record can
never establish a commerce fact, and authority is always declared on its own
stream so its trust is explicit. `provider_source_roles(streams)` derives a
provider's roles from its streams.

Agent-runtime vendors should map into `agent_activity` through the existing
adapter classes in `services/api/intelligence/agent_behavior/taxonomy.py`
(`mcp`, `model_gateway`, `custom_orchestrator`, …). The provider runtime and
the agent adapters meet at the canonical event; this blueprint adds no third
ingestion path.

## Join rules

`services/api/shared/integration_contracts/correlation.py` holds one table,
keyed by unordered role pair. Each pair lists the join keys that are
meaningful between those roles:

| Join key | Matches when | Evidence class |
|---|---|---|
| `aether_correlation_token` | Both sides carry a token that verifies for the tenant and names the same task | `DETERMINISTIC_BINDING` |
| `shared_object_ref` | Same provider family, realm, account, object type, and ID, within the time window | `DETERMINISTIC_BINDING` |
| `provider_signed_request` | Same request ID, with at least one side's signature verified | `CRYPTOGRAPHICALLY_ATTESTED` |
| `provider_actor_ref` | Same namespaced actor (OAuth client, staff account) within the window | `PROVIDER_ASSERTED` |
| `infrastructure_ref` | Same namespaced infrastructure reference within the window | `INFRASTRUCTURE_CORRELATED` |
| `time_window` | The two observations fall within the window (default 5 minutes, maximum 1 hour) | `TEMPORALLY_CORRELATED` |

`correlate(left, right)` returns a `CorrelationVerdict`:

- `linked` only when the strongest matching key's class is in
  `PRINCIPAL_PROOF_EVIDENCE_CLASSES`. Weaker matches are `candidate`: weak
  evidence can cluster but never proves a link.
- `rejected` for a cross-tenant pair (always, before any key is read), when no
  key matched, or when both sides carry valid tokens for **different** tasks.
  Conflicting tokens are positive evidence of two acts and override timing.
- `no_rule` for an unregistered pair, which never falls back to timing. Two
  `system_of_record` observations are also `no_rule`: an order and its payment
  belong to domain reconciliation (see
  [canonical contracts §5](canonical-contracts.md#5-source-authority-and-reconciliation)).

An object, actor, or infrastructure match also requires proximity in time,
with one exception: an actor match with an `authority_issuer` record. A grant
stands until it is revoked, so it matches a later act by the same actor
however much later, and it never matches an earlier act, because a grant
observed after the act does not show it was in effect.
Without that, an agent that once read an order would bind to every later
change of it. A unit test keeps vendor names out of the join code itself.

## Correlation token

The strongest join needs no platform partnership. When an agent registers a
task through the Aether MCP tool bridge, Aether issues a token
(`issue_correlation_token`). The agent writes it wherever the downstream system
accepts free text or metadata: payment metadata, an order note, a pull request
body. A system-of-record stream that later delivers the object carries the
token, and `extract_correlation_tokens` finds it in free text.

The design follows the exact-reference pattern the commerce slice already uses
for Stripe PaymentIntent metadata (`aether_order_ref`, see the
[commerce reference slice](commerce-reference-slice.md)):

- **No identity in the token.** It leaves Aether and third parties can read
  it, so the payload holds only an opaque `ctk_` task reference, a key ID, and
  issue and expiry times.
- **Tenant bound by MAC.** HMAC-SHA256 over a domain separator, the tenant ID,
  and the payload. A token verifies only for the tenant of the connection that
  observed it, so a copy in another tenant's data never links.
- **Fail closed.** Parse errors, unknown keys, bad signatures, expiry, and
  future issue times return no task reference. Comparison is constant-time.
- **Bounded.** At most 256 characters, a 30-day maximum TTL, rotation by key
  ID, and at most eight candidates extracted from one text.
- **No environment reads.** Callers pass key material from credential custody.

## Worked example

A merchant asks a Grok bot to lower inventory for a product through Shopify's
connector.

| Observations available | Verdict |
|---|---|
| Shopify inventory change (staff account) only | No join; the effect is attributed to the staff account, with agent involvement unknown |
| + Grok run record 20 seconds earlier | `candidate`, `TEMPORALLY_CORRELATED`; never shown as proof |
| + tool-bridge record whose result names the same inventory level | `linked`, `DETERMINISTIC_BINDING` |
| + the same correlation token on the bot's task and the store note | `linked` by token, even hours apart |
| + write-access grant naming the connector's client | `candidate` `PROVIDER_ASSERTED` link to the authority; `VERIFIED_AUTHORITY` needs the issuer's own record |

## Runtime

`services/api/actions/agent_correlation/` holds the runtime. Every route is
tenant-scoped through the authenticated tenant context and observation-only.

| Route (`/v1/observability/agent/correlation`) | Purpose |
|---|---|
| `POST /tasks` | Register an agent task; returns the token and where to stamp it per system. An optional `delegation_id` (text, at most 256 characters, also enforced for `aether_register_task`) names the recorded grant the task runs under |
| `POST /tasks/hand-off` | Pass a registered task on to an agent in another client. Returns a signed `handoff_token` that names that client, works once and for an hour, and only in its own tenant. The other client gives it to `POST /tasks` (or `aether_register_task`), and its own task then records `handed_off_from`. No person, grant or identity is passed on, and nothing else links two tasks: not a login, machine, provider or endpoint |
| `POST /observations/{provider}/{kind}` | Map one vendor record and correlate it; returns each link decision |
| `PUT /account-bindings/{family}` | Declare the tenant's account for a provider family (scopes agent-side object IDs) |
| `GET /tasks/{task_ref}/chain`, `GET /observations/{id}/chain` | The evidence-graded chain: observations in time order, proven links, unproven links, and gaps |
| `GET /timeline` | The WO-13 person (or agent) timeline built over these chains: proven links, candidates and gaps side by side. A person sees only tasks tied to them by a recorded grant; tasks tied to nobody are counted (`unassigned_tasks`), and an agent sees all its own |
| `POST /findings`, `GET /findings`, `GET /findings/{finding_id}` | WO-13 suspicious-activity findings for a person: evidence and open competing hypotheses labelled `unusual` or `unexplained`, never a verdict. Agent communication observations (WO-15) are read and returned only to a caller holding `agent_behavior`; for anyone else that source is `not_authorized` and stored ones are removed from the response |
| `POST /findings/{finding_id}/review` | A named admin reviewer records a conclusion; `malicious` and `benign` need evidence, and observations never change |
| `GET /catalog` | Mapped providers, kinds, and roles; whether token issuance is available |
| `POST /mcp` | MCP endpoint (JSON-RPC 2.0, streamable HTTP with JSON responses) |

The MCP endpoint offers five tools to any agent platform that accepts a custom
MCP server: `aether_register_task`, `aether_hand_off_task`,
`aether_report_tool_call`, `aether_report_outcome`, and `aether_get_task_chain`. Grok bots report this
way, because Grok exposes no public telemetry API.

| Provider / kind | Role | Record read | Join keys produced |
|---|---|---|---|
| `shopify` / `order`, `inventory_level`, `product` | `system_of_record` | Admin webhook payloads | Exact object refs; `shopify_app:` and `shopify_staff:` actors; tokens in the order note, note attributes, or tags |
| `shopify` / `order_graphql`, `inventory_level_graphql`, `product_graphql` | `system_of_record` | Admin GraphQL nodes (the provider runtime's GraphQL readers and the Shopify connector) | Translated to webhook field names and mapped by the kinds above, so one object revision yields one observation whichever path delivered it |
| `shopify` / `access_grant_graphql` | `authority_issuer` | The app installation's granted access scopes (`currentAppInstallation`), placed at the time the connection read them | `shopify_app:` actor; the scope set is part of the observation ID, so a changed grant is a new revision |
| `shopify` / `access_grant` | `authority_issuer` | The connection's capture of an app or connector approval | App and staff actors |
| `stripe` / `event` | `system_of_record` | PaymentIntent, Charge, Refund, Dispute events | Exact object refs (realm from `livemode`); tokens in metadata or description |
| `ramp` / `transaction` | `system_of_record` | Card transaction | Exact object ref; `ramp_card:` and `ramp_user:` actors; token in memo |
| `ramp` / `limit` | `authority_issuer` | Limit or spend program | Card and holder actors; token in display name |
| `hyperliquid` / `fill` | `system_of_record` | One `userFillsByTime` fill plus the requested wallet as `user` (`network` `testnet` is the test realm) | Exact `order` (oid) and `transaction` (hash) refs scoped to the wallet; `wallet:` actor (which wallet traded, never who holds its keys); token in `cloid` |
| `polymarket` / `trade` | `system_of_record` | One Data API trade | Exact `transaction` ref scoped to the proxy wallet; `wallet:` actor |
| `cloudflare` / `ai_gateway_log` | `network_observer` | AI Gateway log | Token in metadata; gateway log ref |
| `cloudflare` / `http_request` | `network_observer` | Tenant-exported request row (`RayID`, `EdgeStartTimestamp`, signature nonce and check) | Signed request; Ray ID |
| `openai` / `export` | `agent_runtime`, `tool_bridge` | Agents tracing export batch | Trace token inherited by its function spans; object IDs in function input and output |
| `aether_mcp` / `task_registered`, `tool_call_reported`, `outcome_reported` | `agent_runtime`, `tool_bridge` | Aether MCP tool calls | Token; object IDs in input and output; signature nonce |

Agent-side records name a venue fill by its 0x transaction hash, as a
`transaction` ref inside the tenant's default wallet binding for that venue;
with no binding for the venue the hash is dropped. Venue fills cannot carry
an Aether correlation token (a Hyperliquid `cloid` is 16 bytes), so a proven
venue link needs a verified wallet scope. A wallet is verified (live realm)
when an active `wallet_proof` venue account link cites
`wallet_ownership_verified` evidence that is still active and unexpired (a
past or malformed `expires_at` fails), belongs to the
tenant, hashes to the link's address and namespace, and is bound to the link's
subject; the binding's verification ref is `venue_account_link:<link_id>`, and
the evidence is re-checked on every read. A match on a verified wallet is
`shared_object_ref` (`DETERMINISTIC_BINDING`). A wallet that rests on the
tenant's declaration makes the match `declared_object_ref`
(`TENANT_DECLARED`). Once a venue has a verified wallet, records naming
another wallet of that venue are rejected, as for any verified family; an
unreadable link or evidence store verifies nothing. The `hyperliquid/fill` and
`polymarket/trade` kinds are `uncertified` in the certification report until
venue fixtures are recorded.

A stored record's ID keeps apart what the provider's own number does not. A
Hyperliquid fill's ID holds the wallet, because both sides of a trade carry one
`tid`, and a sandbox record's ID holds its realm. A fill stored before that change
keeps its old ID, so the same fill sent again is stored a second time. A record of a
provider whose account the workspace has not named is answered with the family and the
step that makes it joinable (`unscoped`, `remedy`).

When a record arrives, the engine:

1. Stores it. A repeated delivery is a no-op.
2. Indexes its join keys: verified task refs, object refs, signed request IDs,
   actors, infrastructure refs, and its time bucket. This happens *before* the
   candidate lookup, so two matching records ingested at the same moment
   cannot both look before either is indexed: whichever looks second finds the
   first. Verdict IDs are symmetric in the pair and recorded with an atomic
   create-if-absent, so when both sides find each other they converge on one
   verdict.
3. Finds candidates that share a key or fall in an adjacent bucket, capped at
   500.
4. Runs the join rules.
5. Appends linked, candidate, and conflicting verdicts.
6. Projects linked verdicts that are new or whose recorded projection is not
   complete. Each verdict row keeps a projection checkpoint
   (`graph_projection_status`, `graph_projection_attempts`); only `persisted`
   or `not_applicable` counts as complete.

Each observation row also records `correlation_completed_at` once indexing
and correlation finish. A repeated delivery of an observation without it (the
first delivery failed after the save) resumes indexing and correlation, both
idempotent, before the row counts as complete.

With `FEATURE_TENANT_SURFACES` on, each new observation row also stores a
`tenant_surface` (WO-15). It is assigned from the account the mapper scoped
the observation to (its first object ref of the same provider family, so a
Stripe Connect event naming account B is B's), with that account's realm as
the environment. An observation naming no account of its own falls back to the
account bound for its family. A family with no account at all, such as Aether
MCP task registrations, is `unknown`. The assignment is fixed when the row is first saved. The chain
nodes, and the timeline and finding rows built from them, carry it as
`tenant_surface_id` and `tenant_surface_status`.

A repeated delivery stores nothing new, but it does retry the graph
projection of every linked verdict for that observation whose checkpoint is
incomplete, so a transient graph outage does not lose a proven link.

Neither needs a second delivery. A repair pass in the `maintenance` role
(`actions/agent_correlation/repair.py`) finishes observations that were saved but not
joined, and links not yet written to the graph. A link that keeps failing is set aside
as `dead_letter`, which the `AgentCorrelationLinkSetAside` alert reports.

The chain view lists, for each role, a gap message when no observation of that
role is linked. An answer never implies coverage it does not have.

Each chain observation also carries its provider-reported `actor_refs` (for
example `wallet:<address>`). They say who the provider reports as acting, not
who controls the account; the WO-13 person timeline
(`actions/agent_attribution/timeline.py`) shows a wallet as controlled by a
person only with an active wallet-signature link bound to that person, and
it applies the same proof check as a verified wallet binding below
(`verified_wallet_proof`): an active link row alone is not control once its
evidence is revoked or expired.

## Verified bindings

A binding scopes provider object IDs to an account.
`actions/agent_correlation/bindings.py` resolves bindings from the provider
runtime's own records, using the same rule `object_refs` applies. An account
counts as verified only when all of these hold:

- The account and its connection belong to the tenant and share the provider
  identity.
- The connection was verified and is not revoked, disabled, failed, or waiting
  for reauthorization.
- The account is one the connection selected.
- Its external ID and realm are recorded.

Verified bindings are keyed by provider family, realm and account ID, so the
same account ID verified in both the live and the test realm keeps both
bindings, and each record resolves against its own realm.

A verified binding carries the account record as its `verification_ref`, and
every object ref scoped by it carries `account_verification_ref`.

| Situation | Effect |
|---|---|
| Object match where either side's scope is verified | `shared_object_ref`, `DETERMINISTIC_BINDING`, `linked` |
| Object match where neither scope is verified | `declared_object_ref`, `TENANT_DECLARED`, `candidate` |
| Family has verified accounts; a request or declaration names another account | Rejected (`422`) |
| The account is verified only in the other realm | Rejected |
| Family has one verified account | It becomes the default for agent-side object IDs |

`GET /account-bindings` shows each family's effective binding and whether a
verified connection backs it. Today the provider runtime holds connections for
the commerce providers, Shopify among them. Stripe, Ramp, and Cloudflare
bindings are tenant-declared, so their object matches grade `TENANT_DECLARED`.
Token matches are unaffected: the token's MAC binds it to the tenant.

## Sandbox certification

A mapper kind is certified only by payloads the provider itself returned from a
sandbox account:

1. `python scripts/certify_agent_correlation.py record --provider <name>` runs
   the provider's recorder. Each recorder creates test activity and reads back
   the provider's own records:
   - **Stripe:** the account must report `livemode: false` first. The recorder
     creates a $1.00 PaymentIntent and a refund carrying a certification token,
     then reads their events.
   - **Shopify:** a draft product with the token as a tag, its inventory level,
     and an existing order if there is one. The product is deleted afterwards.
   - **Ramp:** read-only transactions and limits.
   - **Cloudflare:** read-only AI Gateway logs.
   - **OpenAI Agents:** one traced agent turn, when `openai-agents` is
     installed.
2. Each payload is mapped, then scrubbed to the fields mappers read. Free text
   is reduced to tokens and provider object IDs, so fixtures hold no customer
   data. If the scrubbed payload would map differently, the recording fails.
   The link decisions the payload made live against the certification task are
   stored with it, along with a certification-only key so they replay.
3. `python scripts/certify_agent_correlation.py replay` re-maps every fixture
   and writes `config/agent_correlation_certification.json`.

| Status | Meaning |
|---|---|
| `sandbox_certified` | Recorded fixtures exist and all replay |
| `failed` | A recorded fixture no longer maps the same way |
| `uncertified` | No recording yet |
| `not_recordable` | No provider read API returns this record (Cloudflare request rows come from tenant exports) |
| `first_party` | Aether's own MCP surface |

A test fails when a committed fixture stops replaying or the committed report
is stale. `GET /catalog` shows each kind's status. Credentials are read from
the environment variables listed in the script, or injected by a credential
proxy. Missing credentials skip a provider; they never certify it.

## Delivery sequence

| Step | Outcome | Exit evidence |
|---|---|---|
| 1. Contracts (done) | Roles on streams, role/pack rules, join rules, token | Unit tests for role validation, every verdict path, token tamper/expiry/tenant cases, and the no-vendor-names guard |
| 2. Persistence (done) | Append-only verdicts keyed by tenant, observation pair, policy version, and outcome | Repeated deliveries and repeated decisions write nothing new |
| 3. Aether MCP bridge (done) | Agents register tasks and receive tokens; keys from `AGENT_CORRELATION_TOKEN_KEYS` | An end-to-end test registers a task over MCP, stamps the token into Stripe metadata, and links it |
| 4. Projection (done) | `linked` verdicts become `CORRELATED_ACROSS_SOURCES` edges through the graph mutation gateway | Projected edges pass the graph write validator; candidates never project |
| 5. Vendors per role (done for six) | Shopify, Stripe, Ramp, Cloudflare, OpenAI Agents, Aether MCP | No change to `correlation.py`, lineage, graph mutation, Profile 360, or Value 360 |
| 6. Sandbox certification (harness built; Stripe recorded) | Record, scrub, and replay provider sandbox payloads; report per kind | `stripe/event` and `shopify/{product,inventory_level,order,access_grant}_graphql` certified from real sandbox records, with token round trips; Shopify, Ramp, Cloudflare, and OpenAI become `sandbox_certified` once their sandboxes are recorded |
| 7. Verified bindings (done) | Bindings from verified provider connections; declared scopes graded `TENANT_DECLARED` | Tests cover verified, declared, spoofed, realm-mismatched, revoked, and cross-tenant cases |

Step 5 is the modularity test. A vendor that needs a change outside its own
module means the abstraction is leaking.

## Constraints carried from the runtime

- The provider runtime must not be enabled in any shared environment until the
  open race between rights admission or revocation and Bronze persistence is
  closed (see the #733 change record).
- Correlation reads only observations that passed raw-rights admission for the
  same tenant. A verdict is evidence, not a data-use grant.
- Nothing here changes identity resolution. A joined actor reference does not
  resolve a person; the identity service still owns that decision.
