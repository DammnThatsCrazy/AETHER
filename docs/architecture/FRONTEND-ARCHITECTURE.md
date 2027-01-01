---
title: Aether Frontend Architecture & Designer Handoff
slug: architecture/frontend
section: architecture
visibility: I
audience: [dev-senior, architect]
status: stable
since_version: "0.1.0"
source_files:
  - apps/aether-web/src/
  - apps/kyber-web/src/
  - packages/ui/core/src/
canonical_owner: frontend@aether
estimated_read_minutes: 35
toc_depth: 4
reviewed_source_commits:
  - commit: "7ba83380"
    reason: "Reviewed the Kyber component-test synchronization change; frontend architecture and runtime contracts are unaffected."
  - commit: "f4ba474e"
    reason: "Reviewed the Kyber empty-state test timing correction; data-bearing pages must await response-backed populated or empty state before asserting content."
  - commit: "436ebec1"
    reason: "Rebase re-stamp: re-reviewed the web-ecosystem P4 in-public auth entry (apps/aether-web + apps/kyber-web prefill and origin-scoped session changes) against the replayed diff; the auth-handoff note is carried in-band in this doc."
  - commit: "5d0a4989"
    reason: "Rebase re-stamp: re-reviewed the web-ecosystem P6 motion tokenization of shared button/skeleton/tokens.css under packages/ui/core; this doc makes no loading-skeleton, button-transition, or motion-token claim, so no body change was required."
  - commit: "01d51676"
    reason: "R0 re-stamp after review (enduser-lifecycle lane). Reviewed against the two newer source commits under source_files: (1) 9620539f — the PR #607 squash; its non-test delta is login/signup ?email/?name prefill (already documented at lines 50-54 as the marketing-threshold handoff) plus packages/ui/core motion tokenization (reviewed no-body-change at 5d0a4989), and the squash made the prior 0ebab813 stamp unreachable as an ancestor; (2) 01d51676 — the campaign-source triage touching the tenant Campaign Sources page under apps/aether-web, which this doc does not describe (its Kyber /campaign-intelligence/sources bullet remains accurate). No body change required."
  - commit: "95d53f4c"
    reason: "R1 re-stamp after review (enduser-lifecycle lane, contract spine). Reviewed the R1-s4 FE twin under apps/aether-web/src: new features/integrations/** (zod transport schemas for the four /v1 catalog read-model endpoints, useQuery hooks) plus the api.integrationCatalog group added to lib/api/endpoints.ts. This doc makes no exhaustive api-namespace or features/-directory enumeration, so the additions are additive and no body change was required."
  - commit: "3456414b"
    reason: "R2 WS-3 re-stamp after review (enduser-lifecycle lane, guided activation). Reviewed the additive intent-driven activation UI under apps/aether-web/src: features/activation/use-activation-intents.ts, pages/activation/activate-page.tsx, exported step components in pages/activation/activation-page.tsx, the /activate router alias in app/router.tsx, and the resolveLandingTarget() seam in app/tenant-landing.tsx (redirect behavior unchanged, still /activation). This doc does not enumerate tenant activation pages/routes (its only router reference is Kyber, line ~787), and no documented frontend architecture contract changed, so no body change was required."
  - commit: "5c5d85be"
    reason: "WS-4 review (enduser-lifecycle lane, contextual readiness). Reviewed the additive features/integrations readiness surface (useTenantIntegrationReadiness calling restClient directly + readiness-context advisor + tenant-readiness zod types) and its consumers on the Campaign 360 / Campaign Sources / Profile360 pages. Added the 'Contextual integration readiness CTAs' subsection under Connector Pages documenting the hook/advisor + §6 copy invariants. body change was required and made."
  - commit: "8b1ca3dc"
    reason: "R2 WS-6 re-stamp after review (enduser-lifecycle lane, Phase 8 acceptance tail). Reviewed the new Playwright lifecycle suites A–E + shared harness added under apps/aether-web/src/test/e2e/. This doc makes no claim about the tenant app's e2e/test inventory (its only test reference is Kyber unit tests at lines 842-844), and the suites are additive test surfaces, not runtime/IA changes — no body change required."
  - commit: "b0313c2c"
    reason: "Graph-first scope review: graph exploration requests now preserve the host-authoritative tenant/workspace/environment scope and include all coordinates in the cache key; the documented GraphContextProvider binding remains accurate."
  - commit: "8b94e6c6"
    reason: "Graph-first scope review: legacy semantic zoom now derives tenant authority from GraphContext and fails closed on a conflicting legacy tenant argument; backend traversal contracts remain tenant-only, so no workspace/environment claim was added."
  - commit: "a3af9833"
    reason: "Graph-first closure review: reviewed the governed Aether exploration controls, tenant/session-scoped readiness and client-sync caches, accessible graph object representation, context-preserving selection/history, and default-off snapshot/Noesis handoffs documented below."
  - commit: "402c5c48"
    reason: "Reviewed the Aether test-only timeout stabilization (static Cluster360 import and controlled signup field changes); no runtime architecture or data-truth behavior changed, so no body update was required."
  - commit: "95e6c54f"
    reason: "Reviewed the graph-first frontend closure: Aether route paths now map to registered exploration surface IDs, Noesis handoffs preserve graph query state, history traversal moves focus without reordering the trail, and the shared lens registry uses explicit browser-compatible ESM subpaths. The Data Exchange E2E profile now supplies the required server-owned graph scope."
  - commit: "453f71f9a"
    reason: "Reviewed the Access Kit webhook delivery-history type correction in the Aether settings UI. It reuses the API response type; the documented frontend structure and runtime behavior remain accurate."
  - {'commit': '101c57aa', 'reason': 'Default API and CDN hosts moved from the unowned aether.network to api.olympuslabsml.com and cdn.olympuslabsml.com, and the Access Kit package to @olympuslabs/aether-access-kit; any old host in this doc was updated in the same change, behavior otherwise unchanged.'}
  - {'commit': '2676ca17', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': '418c78d4', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': '0d252082', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': 'f74f8919', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
source_hashes:
  "apps/aether-web/src/": "sha256:aca1249d4918eebc693616aa9ed7db345ac516eafbd03837162a867d9241dfd1"
  "apps/kyber-web/src/": "sha256:e09dbf4706f0fc426a300553bff3e8cd44a1d0ed0772e3f6a395eb7d93d62e04"
  "packages/ui/core/src/": "sha256:6aa6beea384024de981cc3548d52b49f59e84257d326e3db389321313ba76bde"
---

# Aether Frontend Architecture & Designer Handoff

---

## ⚠️ Two Frontends — Critical Distinction

There are two separate frontend applications. **Do not mix them up.**

| App | Directory | Audience | Purpose |
|-----|-----------|----------|---------|
| **Aether** | `apps/aether-web/` | External paying tenants / customers / clients | Self-service: sign up, install SDK, manage API keys, view their own intelligence graph, entity profiles, campaigns, geographic intelligence |
| **Kyber** | `apps/kyber-web/` | Internal Aether team / operators only | Operator mission control: monitor real tenants, diagnose system health, approve agent actions, and review entity clusters |

The Aether app can be served under a path prefix. Vite's `base` comes from
`VITE_BASE_PATH` (default `/`); the router's `basename` and every hard-coded
in-app URL (the Auth0 callback and logout defaults, SSO callbacks, links
opened in a new tab) go through `appHref()` in `src/lib/app-path.ts`. On
staging the site build publishes the app under `aether.staging.olympuslabsml.com/app`
(`VITE_BASE_PATH=/app/`); per-PR previews and other environments serve it at
the root.

### What belongs where

**Aether (customer-facing) contains:**
- Auth flows (signup, login, SSO, billing) — login / verify-email / SSO
  consume trust-plane **session grants** (durable, revocable `sess_` tokens
  sent as `Authorization: Bearer`; see `features/auth/grant.ts` and
  `sessionLogin` in `features/auth/auth-context.tsx`) and fall back to the
  legacy `api_key` response shape only when the backend trust-plane flag is
  off; signup skips the API-key reveal step when a session is issued. A `429` from
  login, register or verify-email (the backend throttles those public endpoints)
  is shown as a wait message built from `retry_after_seconds`
  (`features/auth/rate-limit.ts`) rather than as a wrong password or code. Login
  mirrors the public website's portal (shared `AuthPortal*` primitives in
  `@aether/ui`, also used by Kyber's operator login; Kyber's session banners, including **Step-up required** with **Re-verify with Google**, are mounted once in its app shell so they show on every console page; Kyber's **Agent Lineage** page also lists the lineage fleet (latest reconcile per tenant, failures first) and the principal's investigation cases, where an operator opens a case and concludes each common-control hypothesis (confirming needs evidence references; a conclusion never changes the lineage attribution); Kyber's **Graph History** page (`/graph-history`) shows each tenant's last history parity run, gateway effective mode and promotion, replay checkpoints and readiness blockers, from `GET /v1/kyber/graph-history[/tenants/{id}]`, and can queue a parity run; Kyber's **System Sources** page (`/system-sources`) lists Olympus-owned sources in full and tenant sources aggregated by provider, from `GET /v1/admin/kyber/provider-connections/system-sources`; its **Source operations** card shows one scope on request: its sources now or on an earlier day, recovery work, corrections, rights clean-up and what rests on each source, from `GET /v1/admin/kyber/connectors/sources` and `/sources/operations`) and is email-first; the
  website's "Sign in" link `/app/signin` redirects to `/login`. Google and Apple
  (full-width) and Microsoft and Slack (compact) appear for each social
  connection listed in `VITE_AUTH0_SOCIAL_CONNECTIONS`
  (`google=aether-staging-google,…`) and open that Auth0 connection directly;
  Terraform lists only the providers it created: every provider when social
  connections are on, and in the pilot lane only those whose Auth0 credentials
  are provisioned (`TF_AUTH0_GOOGLE_*`, `TF_AUTH0_APPLE_*`). After
  the work email: a domain listed in `VITE_AUTH0_ENTERPRISE_CONNECTIONS`
  (`acme.com=acme-okta,…`) goes straight to that company SSO connection;
  every other address gets the same next step, so the screen never reveals
  whether an account exists: a password field (`/v1/auth/login`), **Email me a
  sign-in code** when `VITE_AUTH0_PASSWORDLESS_CONNECTION` names an Auth0
  passwordless email connection, and **Use another sign-in method** (Auth0
  Universal Login with `login_hint`), which is how invited teammates and the
  staging operator, who have no password here, sign in. Signing out also ends the Auth0
  session (returning to `VITE_AUTH0_LOGOUT_URI`, else the app's `/login`), so
  the next sign-in asks again instead of silently reusing it; if Auth0 cannot
  be reached the app still leaves for `/login`. `/callback` exchanges the Auth0 token through
  `/v1/auth/sso/callback`; a first-time sign-up then shows **Check your email** and finishes with the emailed 6-digit code (the same token sent again with `signup_code`), and a user with two-step verification gets the **Two-step verification** code step (authenticator or recovery code, `/v1/auth/mfa/verify`), which also follows the password step on `/login` (`SignInCodeStep` in `features/auth`). Settings → Personal → Profile has the opt-in **Two-step verification** card: set up with a QR code (`qrcode-generator`) or the key, confirm with a code, save recovery codes, turn off or replace codes with a current code. `/v1/auth/sso/callback` which links a verified email to its existing user or
  pending invitation, or provisions a new tenant when self sign-up is on. With
  Auth0 configured, `/signup` is the portal sign-up screen (same primitives as
  sign-in; it shows the chosen plan, the same social buttons, and a work email
  field). A social button opens Auth0's hosted sign-up on that connection, and
  **Continue with email** opens it with `login_hint` (both
  `screen_hint=signup`); nothing redirects until the person chooses. The pricing page's `?plan=alpha|beta|gamma|delta`
  (or a validated `?redirect`, else the marketing provider hand-off's
  `/settings/integrations?…`, else `/onboarding`, an alias of `/activation`) is kept in session storage
  across the round trip (`rememberPostAuthDestination` /
  `readPostAuthDestination`, validated and expiring after 30 minutes), and
  `/callback` lands on it. `/billing?plan=<id>` starts that plan's Stripe
  checkout once when billing is available and it is not the current plan,
  first replacing the URL with plain `/billing` so Back from Stripe or a
  reload does not start another checkout;
  the billing page lists only the self-serve plans (contract tiers go through
  Contact sales). Without Auth0 settings, `/signup` is the email form, which
  registers a new tenant on a plan. The
  Aether public marketing threshold (`apps/marketing-aether`) hands users
  into these pages with optional prefill query params — login accepts `?email`,
  signup accepts `?name` and `?email` — read once via a `useState` initializer
  (never an effect) so the first step arrives pre-filled; nothing is persisted
  and the auth semantics are unchanged
- **Marketing connect/manage handoff consumers** — the tenant-side half of the
  marketing shell's app-origin deep links (`apps/marketing-aether` emits
  `/settings/integrations?family=<canonical>&experience=<category>&intent=connect|manage`
  and `/activate?experience=…&intent=connect|manage`, round-tripped through
  `/login?redirect=…`). Shared consumers in `features/settings/settings-handoff.ts`
  and `features/auth/post-auth-redirect.ts` validate every param against the
  single-sourced catalog vocabularies and turn it into focus + a one-time draft
  prefill — never fabricated connection state and never auto-saved. Settings →
  Integrations scrolls to and ring-highlights (`data-handoff-focus`) the named
  provider row and, when `intent=connect` names a provider that is not yet
  engaged, shows a `You came to connect {display_name} — continue below`
  callout; `/activation` preselects matching goal chips as an unsaved draft
  (saved when the visitor continues past the Workspace step). Post-auth routing accepts only clean single-`/`
  internal paths: login's "Create one" forwards a genuine `?redirect` into
  `/signup`, and a successful signup lands on the validated redirect, else the
  handoff-derived `/settings/integrations?…` target, else the tenant root `/`
  (which resolves to onboarding or Home; login and `/callback` share this
  fallback).
- The intelligence **graph canvas** showing the tenant's users, organizations, and AI agents — layer/overlay toggles (H2H/H2A/A2H/A2A, risk, trust, campaign, economic, fraud), path finder with multi-hop traversal modes (Shortest / Strongest / K-Shortest), cluster panel, and cluster drill-down to Cluster360; summary strip (entity/relationship/cluster/risk-alert counts), truncation warning when entity set exceeds 200, replay mode with date picker, observation-class node styling (solid/dashed/dotted borders), Recommendation/Prediction outcome panel in Inspector, **PathInspector** panel (shown in right panel when a path is active — Overview/Hops/Evidence/Score tabs, save-to-investigation action) A cluster link is drawn dashed as a *shared group*: it shows under All and H2H, but is not human contact.
- **Cluster360** (`/clusters/:clusterId`) — 7-tab cluster surface: Overview (type, state, formation reason, confidence, risk score, properties), Members (paginated, now or at a chosen moment, with the source of each link), Timeline (merge/split/growth events), Economic (revenue, spend, LTV, value tier, top-member breakdown), Campaigns (attributed campaigns, top channel, conversion rate), Risk (aggregate score, fraud network link, alert count, evidence refs, high-risk members), Geography (country distribution bars, concentration score)
- **Pull from MCP** builds downloadable JSON plans for local exports, reviewed HTTPS GET resources and approved read tools. Discovery metadata can suggest row, identifier, time, metric and cursor paths. The local starter also generates 14 account and seven blockchain history plans, and shows commands for OpenAPI, GraphQL, stream, database, snapshot and payment sources. The browser builds the plan locally. Provider credentials, raw exports and the optional plan check stay in the local SDK. Identity choices happen separately during preview. For matched public readers, previews, investigation results and receipt views label display units from the reader guide separately from explicit evidence. Display hints never enter submitted records or cost calculations.
- **Investigate finances** reads tenant feed evidence on demand. The receipt timeline focuses visible reports, shows shared references and counts source concentration. Ten analyses (portfolio, liquidation distance, payment lifecycle, profitability, capital movement, control, replay, unusual activity, risk propagation or provider failure, and completeness) render their method, tables, receipt links and exclusions as returned. Replay frames relabel the series already on the canvas. A bridge crossing shows an arrow only when its legs report a direction. Twelve perspectives label matching visible series. A time slider filters the returned rows locally. The newest visible receipt per series determines the label and participants, even when its metrics are empty. Summaries cover the displayed result page. Next and previous pages use scoped history cursors and recheck current consent. Filter changes clear the cursor trail. A new cutoff reruns the server read. **Enrich from MCP** carries an actor selection into the import preview. Public preview refresh requires a pause before confirmation. The user explicitly selects each participant role and can copy receipt IDs after submission. Cost investigations list excluded fields and reasons by receipt. Changing graph scope remounts the advanced graph and clears its private state.
- **Explore → Pull from MCP** connects to a loopback-only SDK bridge. Its short-lived process token stays in component memory. The user previews mapped reports before a signed-in write to `/v1/observability/mcp/observations`. A private preview requires a subject from the current graph read and can assign each of seven roles once, with repeated actors permitted. A single private row can link to a prior receipt. Selecting a different subject clears assignments and the receipt. The local account history instructions generate commands for 14 venues without receiving provider credentials. Public previews stay unassigned. The graph refreshes after acceptance and shows projected series separately from receipt counts. The panel renders template rows only while the catalog is open. It links to a guide, coverage report and allowlisted SDK archive emitted by the web build.
- The **Economic** overlay colors existing graph nodes by category. Its legend counts the current graph page. The inspector labels financial activity as source reported and shows the provider, activity, rail and network when available. Mapped MCP feeds include tool and instrument context. Public samples show a timestamp and metric values. An on-demand read from a series or edge rechecks access before showing a report, its participants, freshness and any linked predecessor.
- **Semantic zoom** — graph canvas supports server-backed macro→cluster→entity zoom: macro level uses a `depth: 1` query scoped to cluster node types (the backend minimum depth is 1; depth-0 is rejected); clicking a cluster fetches depth-1 member expansion via `useGraphZoom(tenantId?)`. The helper derives tenant authority from `GraphContext` and fails closed if a legacy tenant argument conflicts; the current traversal API is tenant-only until a separate workspace/environment contract migration.
- **Entity Profile360** panels — what tenants drill into when they click a graph node
- **Geographic Intelligence** view — their users by location
- **Social Intelligence** panels — their users' social platform presence
- **Recommendation cards** — pending retargeting / campaign actions for the tenant to approve
- **Suggestion feed** — OODA-driven prioritised recommendations with helpful/not helpful/dismiss feedback
- Campaign management, attribution dashboards, Campaign 360 (`/campaigns/:id`) — per-campaign overview, population, clusters, conversions, and attribution with referral/source-class rollups; communication rates expose governed value state, sample sufficiency, Wilson uncertainty, and lineage, and the tenant UI withholds values that do not meet the registry minimum sample. Campaign 360 also hosts **Outcome 360** / **Value 360** intelligence-projection tabs (`features/projection-360/`): they render typed projection section states for the campaign focus (available/degraded/empty …), never recomputing projection content. With the `attribution_graph_v1` flag on, the attribution tab adds a conversion drill-down (`features/campaigns/attribution-drilldown.tsx`; selected conversion in `?conversion=`; pages with the server cursor, which resets when the model or window changes; amounts show with their currency or not at all) and the Graph page's campaign overlay (`/graph?overlay=campaign&campaign=…`) renders the `attribution_v1` view as a layered edge list (`attribution-graph-panel.tsx`); both read the shared attribution reader routes
- User profile identity confidence renders the server's value, and shows "not scored" when `overall_confidence` is null (no scored cluster). It never shows 0%.
- Profile360 and Journey Explorer source evidence — journey steps surface AI provider/product, mediation type, verification, confidence, classifier version, attribution eligibility, and attributed net revenue when backed by active credits; excluded crawler/scanner noise remains counted in journey quality metadata. Journey Explorer also renders exact-reference commerce operation links with source roles and relations, and explicitly states that the evidence does not imply settlement or add operation amounts to journey value.
- API key management, plan management, usage metering
- Agents (`/agent-access`) adds **Agent tools connected to Aether**: tools that called the workspace through MCP, CLI or the server SDK, with outcomes, what they read and each call's request and audit references, from `GET /v1/agent-interface/activity` (admin only; a non-admin sees why). Tool names are labelled as self-reported. Results page with **Load more**; the counts say they cover the loaded calls only, and a refreshed first page drops the pages loaded after it so two snapshots are never counted together.
- Settings → Connections & Data → **AI Agents** (`/settings/agents`) — connect any MCP harness (Claude, ChatGPT, OpenAI Responses, Codex CLI, Gemini CLI and custom Gemini agents, Copilot, Copilot Studio, Grok, Muse, Cursor, Devin). Harnesses, earned status (conformant / unverified), config shapes and transport availability come from the generated agent catalog (`@olympuslabs/aether-shared/agent-catalog`); the endpoint is built from the app's own API origin, and the page never shows or stores a key.
- Webhook endpoint management — create, signed-test, rotate the write-only
  signing secret, inspect bounded delivery history, and delete tenant-owned
  Access Kit interaction endpoints. New endpoints stay inactive until a test
  succeeds; rotation pauses delivery until re-verification. The Usage & Plan
  page shows the non-billable Access Kit interaction count without an included
  quota or price bar.
- **Notification center** — paginated inbox for notification-intelligence and agent alerts with severity filtering, read/acknowledge state, and quiet-hours/timezone preference persistence (quiet hours and the daily or weekly digest, with its day, are enforced by the delivery worker at dispatch time; clearing both quiet-hours fields saves `quiet_hours: null`). The profile timeline formats times in the viewer's display zone and says so (`pages/notifications/notification-center-page.tsx`). Agent choice alerts are shown in full, because each ends with what is not known, and link, in the same window, to Choice 360 or the case
- **Governed 360 frame slots** — `ExperienceFramePanel` reads one frame from `POST /v1/experience360/frames` through `restClient` and renders each slot's state, requirement, reason codes, limitations, evidence-reference count, policy disposition, freshness and quality exactly as the server sent them. Before rendering, `useExperienceFrame` checks the frame contract (`frame-contract.ts`): the frame must name the requested surface and subject, carry each requested (or, with none named, each catalog) slot exactly once and no other, give real zoned `generatedAt`/`asOf` instants with a requested `asOf` echoed, never call a slot fresh from a future source, never be `ready` with an unusable required slot, and never carry content in a suppressed or not-applicable slot or leave a policy-withheld slot unsuppressed. A frame that breaks it is an error state naming the violation codes, never shown. Unknown state words are shown verbatim, and slot `content` is never rendered (`features/experience-frame/`). It is mounted as the Campaign 360 "Frame" tab (surface `campaign360`, subject kind `campaign`). `ExperienceFrameGroup` shows several surfaces for one subject id, each with a subject kind its slot bindings serve, loading and failing on its own: Agent 360 page (`agent360`, `execution360` as `agent`), the Profile "360 frames" tab (`profile360`, `risk360`, `value360`, `social360` as `entity` with the profile id, `communications360` as `profile`), the Journey "360 frames" tab (`journey360` as `journey` with the compiled journey id), Episode detail (`episode360`, `execution360` as `episode`), Relationships (`social360`, `risk360` as `entity`) and Cluster 360 (`risk360`, `value360` as `cluster`). Pages keep their own visuals; the group is the shared server-owned slot account. There is no Kyber twin: the route is bound to the authenticated tenant.
- **Discovered patterns** (gated on the `pattern_discovery_enabled` capability) — Profile 360 overview and Agent 360 pages render the consent-gated pattern sections (`/v1/profile|agent|risk360/.../patterns`), with new / changed badges and mark-seen, the Risk overview shows the surfaced feed with a what's-new link, `/patterns` is the tenant page ("New since you last looked" and "All surfaced" views; pin / hide / rename, optional verdict, pattern graph, "Show on graph"), Explore highlights a pattern's members (`?pattern=`) and lists patterns touching the objects in view, and Campaign 360, Journey detail, Geo (country level) and Communications render the segment lenses (`features/pattern-discovery/`)
- **Agent communication** (WO-15) — the Agent 360 "Agent communication" panel (peers, contact assessments, a swarm graph with declared trees solid and inferred swarms dashed), message detail with an explicit, audited original / translation toggle (keyed by observation, so opened content never carries over to another message), and the run's agent messages inside run evidence (`features/agent-communication/`, reading `/v1/agent-communications/{agents/:id/contacts,runs/:id,observations/:id/detail}`)
- **Visibility 360** (WO-16, `/ai-visibility`, gated on the `ai_visibility_enabled` capability) — how answer engines see the tenant: discovery score, mention / recommendation / citation rates and share of voice per question set with changes since the last run, the domains engines cite, wrong claims traced to their pages, site and crawler findings, AI referrals, coding-agent harness results, gaps priced by impact and drafted fixes for review. "Estimate a run" prices a run against the monthly caps without sending anything; "Start run" appears only when `ai_visibility_probes_enabled` is on; the page then polls the run every 5 seconds, keeps the button disabled while it is in flight (the last overview stays on screen during a refresh, so the run keeps being followed), and refreshes the overview when it ends (completed, partial, failed or refused). Agent results show "docs check passed" for docs-only runs, which never certify. Fixes move draft → approved → shipped by hand; verified and regressed come from the next run (`features/ai-visibility/`, `/v1/ai-visibility/*`)
- **Execution explain** (Workstream E, `/executions/:actionId?run=`) — one action's runtime story from `GET /v1/executions/{id}/explain` (`features/executions/`): who asked and from which device, attempts in retry order with each value's grade (observed, declared, unavailable), the device a call ran on, the call it retried and any separate client account, a total that says "partial" instead of showing a number when an attempt or its cost may be missing, and the gaps. A missing `run` or a failed read shows a reason, never an empty page. Agent 360 links each recent execution that has a run.
- **Case Evidence** (WO-17, `/work-evidence`, gated on the `work_evidence_enabled` capability) — agent work on payment exceptions checked against the tenant's own records: the pilot scorecard and its gates, the case list, and per case the evidence packet (graded facts, missing evidence, contradictions, digest), each agent attempt's evaluator and scope verdicts, case-tool and annotation reviews, handling time and costs. An admin can annotate a verdict or authorize a signed summary; JSON and CSV exports download with the caller's credentials. Aether never runs, approves or pays. `?case=<id>` opens one case. Agent 360 adds a "Work evidence" panel and run evidence a "Work evidence for this run" section (`features/work-evidence/work-attempts-panel.tsx`, reading `/v1/work-evidence/{agents/:ref,runs/:id}/attempts`): each attempt links to its case with the reviewer's verdict and a tally; both render nothing while the capability is off.
- **Agent economics** (WO-17, `/agent-economics`, gated on the `agent_economics_enabled` capability) — whether agents earn what they spend, and which records show it. One set of records read four ways (I run agents, I sell to agents, I buy agent work, I run a wallet or platform), with a chart per period, an explanation behind every amount, the missing records that would settle the answer, a stress lab, a comparison of what was known on a past day, spending rules and what broke them, balances, orders, account roles and agent moves, counts of how work turns into payment, signals that a person can review and close with an outcome, a notice on results whose source went quiet, a tab that compares simpler methods and shows the least data the answers need, two worked examples, kept or signed results, a tab where two companies look at both sides of the orders they agreed on, and a tab that brings in what Aether already has or reads a CSV file, showing the result before anything is stored. The URL holds the sample, scope, date, tab and amount. Agent 360, run evidence and Case Evidence show the lines that name that agent, task or case. The Kyber agent telemetry page shows counts and codes for the open tenant.
- **Financial accounts** (`/settings/integrations/financial-accounts`, linked from Settings → Integrations) — connects an exchange, wallet or payment provider with a read-only key. The key is sent once and no response returns it. Each account shows its state, how far every source was read and the times that could not be read. Only an admin can connect, check, pause or disconnect (`pages/settings/integrations/financial-accounts.tsx`, `/v1/observability/financial-accounts`). An account whose recorded source rights were withdrawn says so and is no longer read.
- **Trading platforms** (WO-18, `/settings/integrations/trading-platforms`, gated on the `trading_observability_enabled` capability) — the coverage dashboard (7/30/90-day classification and attribution rates as returned by `/v1/observability/external-accounts/trading-observations/coverage`), platform search, and the Dune private-label setup (save, refresh now, hourly start/stop, revoke, and a per-query roll back enabled only while the hourly refresh is stopped). Profile "Trading & DeFi" (`?tab=trading` aliases `defi`) and the Agent 360 `#trading` card render reported trading activity through `TradingActivity` (`@aether/ui-core`), with each order's reported protection (broker-held stop, intended only, none), reduced sizing and gates a seven-gate checklist left out; the Profile tab adds an order reconciliation card (7/30/90-day or all-time window: filled against quantity, fees by asset, protective stop and named issues, from `GET /v1/profile/{id}/trading-reconciliation`), and the Agent 360 card counts unprotected orders and protection per mode; platform names show only with `trading_platform_labels_enabled`. Aether only observes trading here: nothing on these surfaces places, signs or moves anything (`features/trading/`, `pages/settings/integrations/trading-platforms.tsx`)
- **Continue-on-phone** — continuation creation, recent mobile activity, and resume surfaces backed by the `/v1/continuations` and `/v1/client-sync` planes (`features/continuation/`)

**Kyber (internal operator console) contains:**
- Mission dashboard — platform health and diagnostics, then the open tenant's activity, alerts, agent controllers and automation insights
- **Intelligence Operating System** (`/intelligence-os`) — graph-centric operator workspace that keeps relationship context, evidence, investigation memory, governed decisions, supervised actions, verification, and learning in one continuous surface
- Noesis — operator graph view of cross-tenant entity relationships; graph explorer at `/noesis/graph`, fleet graph at `/noesis/fleet`
- **Fleet Graph** (`/noesis/fleet`) — tenant portfolio comparison table showing per-tenant operational envelope (graph node count, fraud network count, SDK health score, status); privileged operator tenant-entry modal with access reason, purpose enum, and duration; active operator session banner with exit action; all actions immutably audited via `POST /v1/kyber/operator/tenant-entry`
- Live — the open tenant's latest stored events, asked for every 15 seconds
- Entities — the open tenant's humans, agents, organizations and systems
- Command center — controller management; behind `enableAgentCommandCenter`, one-person-ops live panels: worker/runtime health strip (queue depth, workers, stale, active/failed/stuck runs), run history with stuck highlighting, briefings feed with on-demand generation, compressed ops alerts, and a link to the emergency stop on `/kyber-commands` (`/v1/agent/health`, `/v1/agent/runs`, `/v1/agent/briefings`, `/v1/agent/ops/alerts`)
- **Operator continuation panel** — operator-side continuation creation and recent mobile activity for governed action handoff (`features/continuation/`)
- **Command receipts** — durable receipt visibility (`verified | executed_unverified | denied | failed | expired`) for governed mobile actions, surfaced on the commands page (`features/kyber-ops/command-receipts.tsx`)
- Diagnostics — circuit breakers, error tracking, dependency health
- Review / approval workflows — human-in-the-loop agent approvals; approval commits staged graph mutations when staged-mutation review is enabled (badge + submitting/error modal states)
- **OODA Suggestion Command Center** — the open tenant's suggestion feed with evidence drawer, policy panel, and outcome tracker
- **Suggestion review queue** — approve, reject, or suppress suggestions with reason capture
- **Pattern discovery** (`/intelligence/patterns`, gated on the `pattern_discovery_enabled` capability) — per-tenant surfaced feed with what's new since the operator last looked, evidence, competing explanations, the pattern graph, related and member patterns, and review history; operators curate (pin, hide, rename), run discovery, record an optional verdict with a reason, promote a confirmed pattern to attributed Risk360 signals, or deprecate it (`features/pattern-discovery/`, `/v1/kyber/patterns/*`)
- **ML Operations** — model fleet health, artifact status, and extraction defense monitoring
- **Measurement Overview** — spend, attributed revenue, ROAS, data quality, and connector health in the open tenant (`/measurement/overview`)
- **Attribution Studio** — per-conversion attribution runs, model selection, backfill controls; reads `?campaign_id=` URL param to pre-filter runs and surface a "Compare in Campaign 360 →" contextual link (`/measurement/attribution`)
- **Journey Explorer** — chronological journey timeline with attribution weight annotations and an explicit backend RPC verification action for stored Web3 transaction observations; it keeps execution verification separate from payment settlement (`/measurement/journeys`)
- **Conversion Explorer** — canonical conversion detail, revenue history, attribution drill-down (`/measurement/conversions`)
- **Campaign Intelligence** — spend records, and one chosen campaign's spend by day (`/measurement/campaigns`)
- **Campaign 360** — full per-campaign drill-down: overview metrics, population funnel (observed→resolved→engaged→converted→attributed), identity clusters, entities, journeys, conversions, attribution model comparison, graph anchor, quality/freshness diagnostics (`/measurement/campaigns/:campaignId`); launched via "Campaign 360 →" links in Campaign Intelligence rows and Profile360 attribution panel. Also hosts **Outcome 360** / **Value 360** intelligence-projection tabs (`features/projection-360/`) rendering typed projection section states for the campaign focus — never recomputing projection content
- **Campaign Registry** (v8.11.0+) — canonical campaign list with origin/platform/status filters, alias management, external references view (`/campaign-intelligence/registry`)
- **Campaign Sources** (v8.11.0+) — connected advertising platform sources with sync controls and connection health indicators. Adding an advertising platform is consolidated under Settings → Integrations → Advertising (the canonical connect path); this page hosts the `?connect=<family>` connect flow the advertising-row deep links open and lists sources for management and sync once connected. The flow collects the catalog credential schema (secrets + the single account id, manual selection — no discovery) and drives connect with backend-derived states only; it never claims live capability without evidence. For an existing degraded/failed/stale, disabled, or secret-missing row the same flow offers an in-place Reconnect form (`POST /v1/campaign-sources/{connector_id}/reconnect`) that swaps the stored credential set on the same row and resets health to the never-synced baseline — never offered on a healthy row and never presented as a healthy sync (`/campaign-intelligence/sources`)
- **Mapping Review** (v8.11.0+) — unresolved/ambiguous attribution evidence queue; resolve/ignore actions create durable aliases and trigger reprocessing (`/campaign-intelligence/mapping-review`)
- **Campaign Quality** (v8.11.0+) — measurement mapping rate gauges and quality metrics (`/campaign-intelligence/quality`)
- **Custom Campaign** (v8.11.0+) — creation form for custom (non-platform) campaigns (`/campaign-intelligence/new`)
- **Measurement Operations** — connector and source-classification health, classifier-version coverage, repair status, tenant drill-down, and confirm-gated restart/backfill/recompute/repair actions (`/kyber/measurement`)
- **Ingestion Ops** (`/ingestion-ops`, `enableIngestionOps` default OFF) — Kyber
  ingestion control plane (WS-E, `features/ingestion-ops/`, sidebar destination
  `kyber-reliability`): per-stage ingestion funnel telemetry (rollup + stage
  buckets), recent traces, the Observation Inspector (one observation's
  RAW→…→METRICS/FINDINGS trace by `event_id`), and SDK version-tier visibility.
  Reads `api.ingestionOps.*` → `GET /v1/kyber/ingest/observability*`,
  `GET /v1/health/pipeline`, and `GET /v1/config/sdk/versions`. While the
  backend `AETHER_INGESTION_OBSERVABILITY_ENABLED` is OFF the page renders
  honest "telemetry is OFF" / disabled states rather than empty error surfaces.
- Lab — backend-supported test and replay tools

**Shared (`packages/ui/core/` — npm package `@aether/ui`):**
- Design system components used by both Aether and Kyber
- **Olympus brand rendering boundary:** `packages/ui/brand` (`@olympus/brand`)
  owns framework-free identity, provider, entity, status, token, motion, and
  responsive metadata. `@aether/ui` owns the React renderers (`AetherLockup`,
  `KyberLockup`, `NavigationIcon`, `ProviderMark`, `EntityAvatar`, semantic
  indicators, and surfaces). Applications consume those renderers rather than
  embedding marks, provider assets, raw navigation glyphs, or per-route visual
  theme forks. A provider with a reviewed local mark (listed in
  `packages/ui/brand/src/providers/registry.ts`) renders it from `/providers/`;
  any other provider renders the named neutral fallback.
  See the [Aether consumer matrix](../product/brand-system/aether-consumer-matrix.md),
  [brand-system architecture](../product/brand-system/architecture.md), and
  [migration guide](../product/brand-system/migration.md).
- `TimeWindowSelector`, `FreshnessIndicator`, `EvidenceDrawer`, `UsageBar`, `Toast`, etc.
- **Graph-first exploration runtime** (`packages/ui/core/src/exploration/`):
  `GraphContextProvider` extends the existing exploration provider/store with
  one authoritative graph context for query, selection, presentation,
  snapshots, and diffs. Hosts must supply the full tenant/workspace/environment
  scope; changing any scope coordinate clears scoped selection and exploration
  history rather than leaking them into the new workspace.
  The Aether host maps router paths such as `/explore`, `/graph`, and the
  registered analytical deep links to exploration surface IDs before mounting
  the provider; an unknown path uses the graph surface as the safe default, so
  route names never become backend surface identifiers.
- **Authority-free graph deep links:** URL state is restricted to bounded,
  registry-valid exploration inputs. Tenant and surface remain host-owned, and
  workspace, environment, truth/evidence, rights, confidence, history, and
  approval state are never accepted from the URL.
- **Governed lens composition:** the frontend lens runtime joins the generated
  lens, intelligence-projection, and surface registries. A family with no
  canonical registry entry or compatible projection is reported as pending or
  not ready; the UI does not manufacture availability.
- **Aether host binding:** authenticated Aether sessions fetch `/v1/me` and
  mount `GraphContextProvider` only after the returned `graph_scope` matches the
  authenticated tenant and supplies a workspace, logical environment, and the
  supported `single_workspace_tenant_v1` authority model. Loading, transport
  failure, incomplete scope, and tenant mismatch render explicit unavailable
  states; no route or build-time environment value can become graph authority.
  Kyber remains on its existing host runtime and is not part of this migration.
- **Shared graph workspace chrome:** `GraphWorkspaceFrame`,
  `GraphContextBar`, `GraphTimeRail`, and `NoesisContextStrip` are controlled
  presentation components. They render supplied graph state without owning a
  router, authentication, fetching, or a second context store.
- **Graph-first interaction safeguards:** graph query transport serializes only
  the endpoint's supported tenant/surface coordinates while cache keys retain
  the full host-authoritative tenant/workspace/environment scope. Object,
  cluster, edge, snapshot, and diff selections use the same typed
  `GraphObjectRef`/history seam, preserving context on navigation. Production
  selections append canonical history entries, while previous/next traversal
  updates focus without mutating the trail order. Opening Noesis carries the
  encoded `GraphContext` query so focus, filters, and temporal state remain
  visible to the destination. The graph page also exposes a bounded
  keyboard-searchable object/relationship list for non-visual access.
- **Optional snapshot and Noesis governance controls:** immutable exploration
  snapshot/diff controls and Noesis trace/proposal handoff controls are
  default-OFF feature flags. Noesis routes governed recommendations to the
  existing Decision Intelligence review surface; approval controls remain
  permission-gated and no opaque response can dispatch an action directly.
- **Canonical value display** (`packages/ui/core/src/value/`): `ValueDisplay`, `USDValue`, `NativeValueBreakdown`, `ValuationWarning` + `formatUSD` / `formatNativeValue` / `formatAetherValue`. USD-first with native drilldown; absent/unpriced values render "Value unavailable", never `$0.00`. All financial values must render through these — enforced by `scripts/validate_frontend_value_display.py`. See [`FINANCIAL_VALUE_SEMANTICS.md`](../reference/source-of-truth/FINANCIAL_VALUE_SEMANTICS.md).
- **Canonical temporal validation** (`packages/ui/core/src/time/validation.ts`):
  shareable graph state delegates ISO-instant and IANA-zone validation to the
  shared time module. Exploration codecs do not introduce local `Date` or
  `Intl` policy outside that authority.
- Graph layer type contracts: `RelationshipLayer` (`H2H | H2A | A2H | A2A`), `RELATIONSHIP_LAYERS`, `LAYER_DESCRIPTIONS`, `EDGE_LAYER_MAP`, `classifyEdgeType`, `countEdgesByLayer` — shared between Aether and Kyber graph health features
- **Path intelligence types** (Phase 20): `PathClassification`, `PathNode`, `PathEdge`, `PathScoreBreakdown`, `RelationshipPath`, `PathExplanation`, `TraversalSnapshot`, `PathQuery`, `PathQueryResponse`, `NodeExpansionRequest`, `NodeExpansionResponse`, `DeepTraversalJob` — canonical TS contracts in `packages/shared/operational-intelligence.ts`, mirroring the Pydantic models exactly

### Runtime data-truth contract

Aether and Kyber are live API clients in every normal environment. Their
production entrypoints cannot import mocks, fixtures, test factories, or
`msw/browser`. Environment configuration is explicit and fail-closed:
`local`, `staging`, and `production` are the normal values, while `test` is
injected by automation. Invalid configuration renders only the startup error
surface.

Every data-bearing route distinguishes loading, successful-empty, populated,
and error/unavailable. Permission or capability-disabled is separate where
applicable. A request failure never becomes an empty array, a healthy status, a
zero metric, or example records. Missing evidence renders unavailable or
insufficient-sample.

Component tests follow the same boundary: they wait for a response-backed
populated or successful-empty value before asserting page content. Shell
headings can render during the loading state and are not proof that the data
request completed.

The `@aether/ui` query cache is module-global and its keys are not
tenant-scoped, so the Aether auth provider clears it on every API-key login,
session login and logout, after installing the new credential (mounted queries
refetch as soon as the cache is cleared, and the REST client reads the token
when it builds each request). Responses that were in flight before the switch are
dropped by the cache's generation counter, so one tenant's reads never render
for another. Code that writes the cache directly (the Journeys fan-out) passes
the generation it captured before its reads and stops issuing queued reads
once the identity changes.

Demo records are created only by the versioned backend seed engine. Normal
frontend/backend startup never seeds, and demo disclosure is driven by backend
tenant provenance. A scoped startup migration unregisters only legacy
`mockServiceWorker.js` registrations and removes only their caches.

---

## What Aether Is (Canonical Framing)

Aether is **intelligence graph infrastructure** for organizations operating in an increasingly autonomous world.

It is NOT a marketing platform, CDP, analytics dashboard, or spyware. It is operational intelligence — the connective infrastructure layer that transforms fragmented operational signals into governed, relationship-aware understanding.

Operators use Aether to:
- **Understand operational behavior** across every entity type interacting with their systems
- **Unify fragmented intelligence** from disconnected platforms, identifiers, and event streams
- **Resolve identities** across systems — the same human appearing in Shopify, Farcaster, Plaid, and Twitter is one entity
- **Map relationships** between humans, organizations, AI agents, and operational systems
- **Detect hidden patterns and operational risk** — fraud clusters, behavioral anomalies, attribution gaps
- **Coordinate decisions** in environments where autonomous systems are increasingly involved

The platform serves e-commerce companies, SaaS businesses, financial institutions, Web3 protocols, media platforms, and any organization that needs to understand the entities it operates alongside. **There is no Web2 vs. Web3 distinction in the product.** An entity is an entity. Intelligence is intelligence.

---

## Core Mental Model

**Everything starts with the graph.** A graph node is an entity — a human, an organization, an AI agent, or a system. Edges are relationships. Profiles are reachable from the Profiles destination and from selected graph nodes. The profile has tabs. Every data point on every tab traces back to a graph relationship.

The graph is the primary analysis workspace after activation. Incomplete tenants first enter workspace onboarding at `/activation`; completed tenants land on Home (`/home`), which links into Explore. Profile tabs are drilldowns. The system compounds in value over time: more events → richer relationships → stronger attribution → better intelligence.

The defining moment the product must create is when an operator realizes:
- A high-value customer is connected to a fraud cluster through 2 hops they couldn't see before
- The same person appearing in three disconnected systems is now a single resolved entity with a complete behavioral history
- An abandoned journey that looked like churn is actually recoverable — the entity is still active on another platform
- Cross-platform behavior finally becomes explainable: this customer converted through TikTok → Reddit → email → purchase

The UX must surface these moments. **The graph makes the invisible visible.**

---

## Navigation Model

The intelligence graph is the primary analysis surface. Entity profiles are available from the Profiles destination and as drilldowns from selected graph nodes.

```
/explore                         → primary Aether graph workspace
/explore?focus={entity_id}       → graph workspace centered on entity + 1-hop neighbors
/explore?entity={entity_id}      → network view scoped to an object (hops 1–4 or all)
/explore?view=trace              → journey-scoped trace: flow, globe and replay
/explore?view=advanced           → the full graph explorer (canvas, lenses, query builder, snapshots)
/explore?view=flight&session={ref} → the Flight Recorder for one imported agent session
/explore?view=ghosts[&option=…]        → Ghost Market: what agents could use and did not
/explore?view=weather[&kind=&name=&version=] → Agent Weather: what agents' tasks shared
/explore?view=worlds[&change=…|&recipe=…] → Parallel Worlds: past decisions with one rule changed
/explore?view=leaderboard[&from=&to=]  → Agent leaderboard: whose accepted work held
/explore?view=choices[&about=]           → Agent patterns: choices, instructions, corrections, shared causes, commitments
/choice360/{decision_ref}[?agent=&run=] → Choice 360 for one agent decision
/case-files[/{file_ref}]               → sealed case files of the workspace
/shared-case/{release_ref}             → one case file that another workspace shows to this person
/agent-city                      → one made-up company of the agent city, for its own visitor
/graph[?query]                   → legacy redirect to /explore, preserving query and hash
/profile/{entity_id}             → full-screen Profile360 for selected entity
/profile/{entity_id}/{tab}       → Profile360 at a specific tab
/geo                             → geographic intelligence view (global)
/geo/{level}/{geo_id}            → geographic drill-down through evidenced parent levels
/deployments                     → external agent deployments (flag-gated, observation-only)
/payment-rails                   → payment rail observability (flag-gated, observation-only)
/ai-efficiency                   → AI efficiency dashboard (flag-gated; proposals only)
```

Tenants landing at `/` are routed by `app/tenant-landing.tsx`: activation state
`complete` (or an operator implementation plan that is `live`,
`value_proven` or `expansion_ready`) goes to Home (`/home`); anything else goes
to workspace onboarding at `/activation`, but only after both the activation
and operator-plan reads have settled. Requested protected deep links render
directly. Outside production, `/?onboarding=restart` sends a tester through
onboarding from step 1 regardless of state (server state is not reset).

The authenticated shell (`components/app-shell.tsx`) is the Stone/Graphite
glass shell from the Claude Design handoff: a collapsible rail (240px expanded,
72px icon rail, overlay below 760px; the pin choice is remembered per browser)
grouped as Home and Graph; Profiles (`/users`), Agents (`/agent-access`),
Syndicates (`/syndicates`), Relationships (`/relationships`), Campaigns
(`/campaigns`), Communications (`/communications`), Journeys (`/journeys`),
Episodes (`/episodes`), Geography (`/geo`); Signals (`/signals`), Value
(`/value-review`), Risk (`/risk`); and Connectors (`/settings/integrations`) and
Settings (`/settings`). Connectors and the identity entries stay
capability-gated. Settings carries an amber dot only
when `/v1/tenant-integrations` reports an enabled connection whose sync status
failed. Pages not yet rebuilt to the new design render inside the shell's glass
frame (`ae-legacy`); the design tokens live in `styles/glass.css` and follow the
same `.light`/`.dark` switch as `@aether/ui` (Stone is the default theme).

Workspace onboarding (`pages/onboarding/onboarding-flow.tsx`, full screen at
`/activation`; `/onboarding` and `/activate` redirect there preserving query)
has four steps over existing endpoints only: **Workspace** (organization name,
activation intents as goals, tenant temporal-default timezone when that feature
is enabled), **Sources** (the server's recommended connect plan per experience
category, connected from a pop-over that follows `POST /v1/activation/connect-action`
next actions; a CSV goes through the imports pipeline and finishes in the
panel: it shows the suggested mapping — a saved template for those headers,
else the best starter among Contacts, Orders, Products and Events, switchable —
with per-column confidence, lets the visitor leave columns out, and accepts in
one step (`POST /v1/imports/{id}/accept`), which saves the mapping as a
template and, for an admin, approves and commits; every source is optional and
can be skipped), **SDKs and
keys** (optional: nothing is preselected, any or all SDKs can be selected, and
every selected key must be issued and confirmed stored; one key per SDK, labelled
`<SDK> · onboarding`. Browser and app SDKs never receive a secret key: Web and
React register a site with its origins, and iOS, Android and React Native
register one with their bundle ID / package name (`platform` + `app_ids`), both
through `POST /v1/sdk/sites`, then get a site-bound `pk_` publishable key from
`POST /v1/sdk/sites/{site_id}/keys`. Browser SDKs show per-site liveness from
`/v1/sdk/sites/{site_id}/live`; native SDKs have no loader, so they show live
once activation records `first_sdk_event` (an event other than the dashboard
test event). The Server SDK gets a secret `ak_` ingestion key through
activation `create-sdk-keys` while the state machine allows it, otherwise
through `/v1/me/api-keys` with explicit `read/write/ingest/analytics`
permissions. Raw keys are shown once, and a key
counts as ready only after the visitor confirms storing it (remembered per key
id in the browser). Activation proves first value from any ingestion path —
SDK or site-key events, connector syncs, imports — so skipping SDKs never blocks
completion), and **Graph** (stages from the launch checks of the one readiness chain, `GET /v1/activation/readiness`, 24-hour counts
from `/v1/analytics/dashboard/summary`; "Open home" is enabled only once first
value is ready, and completes activation first). The step a visitor resumes at
is derived from the activation record, with SDK selections told apart by
their key labels. Onboarding queries are keyed by the authenticated principal,
and graph stages the readiness checklist does not report show as not reported
rather than in progress. The previous guided page remains at
`/activation/guided`, and the operator implementation checklist at
`/onboarding/implementation`.

`/imports/agent-sessions` (development only) imports a content-free record of a
coding-agent session. The page shows every field of the file and what importing
it would do before it offers the import button, sends exactly the text that was
inspected, and lists or deletes only the signed-in person's own sessions. Where
`AGENT_SESSION_IMPORT_ENABLED` is off it says that import is turned off.
"Open" on a saved session leads to the Flight Recorder
(`features/flight-recorder`, `/explore?view=flight&session=`). It draws one lane
per agent over time, groups steps that are too close to show (at most 400 drawn
marks, with exact counts), draws gaps as gaps, and lists every step in a table.
It says that the run is reported and not verified, and marks what only the agent
said. When a decision has no next step it says why: the agent stopped, or a new
request came in. A person can read it as Aether knew it before each import. It checks the
session again every five minutes and when the window gets focus, so a deleted
session does not stay on screen.

Opening a decision there shows Choice 360 (`features/choice-360`) beside the
recorder, below it on a narrow screen. Escape or Close returns the keyboard to the
same step. The same component has its own page, `/choice360/:decisionRef`: with
`agent` (and `run`, when several runs used one decision ID) it shows a tracked
agent's decision, and without `agent` a decision from the person's own imported
session. It opens on a timeline with one lane per option, with the options table one
step away, and always lists all seven facts, including those not recorded. For an
imported session it can compare what Aether knew after an earlier import with what it
knows now. For a tracked agent's decision, "How people are shown" offers Groups only,
Work only and Full, up to the admin's ceiling. When the admin lowers the ceiling while
the page is open, the page returns to what is allowed and says so. When a check fails, what
the person did is taken off the page until it can be checked again. The admin sets the
ceiling and the smallest group that can be named under Settings, Security & Governance
(`pages/settings/people-rule-block.tsx`). Where `CHOICE360_ENABLED` is off, the page
says that the decision is not available and the setting is absent.

Ghost Market (`features/ghost-market`, `/explore?view=ghosts`) lists the options that
agents could see and did not use, each beside the one that was used and with its
recorded reason or `unknown`, and the tasks that nothing on record completed. In its
bars only what was used is solid; each kind of ghost is hollow with its own edge, and
the numbers stand beside them. The filters are in the address, so a view can be linked
to. Asking for one option answers observed, not observed or unknown. The person's own
imported sessions stand in a section of their own and are never added to the
workspace's numbers. It is reached from Choice 360 and from the agent city.

Agent Weather (`features/agent-weather`, `/explore?view=weather`) lists each provider,
model, rule or instructions version when it was first used, and what each agent depends on. One change
is drawn as a line that crosses the tasks that used it, each with its own mark for how it
ended, with a table of the same. Exposed tasks stand beside others at work in the same
time, and unknown ones are counted apart. Links keep the period of the address. The page says `exposed` and never names a
cause. Own imported sessions have a section of their own. It is reached from Choice 360
and from the agent city.

Parallel Worlds (`features/parallel-worlds`, `/explore?view=worlds`) replays past
decisions with one recorded rule changed; the change stands in the address. The drawing
stops at the fork: a solid line and mark for what was used, a dashed hollow one for what
would also have been open, a cross for what would have closed, and a table of the same. It
says that the choice between them is unknown. What could not be replayed is always
counted. An estimate stays locked, with both scores, until it beats the simple guess.
An account that may write can save the question and delete it. It is reached from Choice
360, from a rule in Ghost Market and from the agent city.

Agent patterns (`features/agent-patterns`, `/explore?view=choices`) answers one of six
questions at a time (`about`): how options were selected and replaced, what standing
instructions did, which work relied on a corrected version, what many tasks share,
how work agreed with somebody outside went, and how many people the agents worked for. A withheld rate says why it is withheld.

Agent work (`/agent-work`, `pages/agent-work`) finds the runs behind a payment, order,
task, person, agent or model. A payment on a run page leads there and back. Where an
answer leaves something open, "Who can fill the gaps" (`features/agent-work/gap-owners.tsx`)
names who can close it and how.

The propagation page draws every possible route next to the list of them, compares one
relationship before, during and after, and shows the tests that a claim of effect needs.
In Campaign 360 the attribution view shows one story as a graph, a table and an inspector
that share a saved address. Case Evidence also has "Results side by side": accepted and
failed cases by the tool, model or agent that worked on them.

The agent leaderboard (`features/agent-leaderboard`, `/explore?view=leaderboard`) draws
each ranked agent's share of accepted work that held as a mark within its range, with a
table of the same. Agents whose ranges overlap share a rank, and agents with too little
work are listed without one. What came back to people is counted by kind of work, never
by person, with the work that began too early to be counted named beside it. A tracked agent's decision page also has "What happened afterwards"
(`features/choice-360/afterwards.tsx`): the decisions back from a failure or a taking
back, the earliest one with another open option marked with a ring, and similar decisions
on request.

A person who may write can seal a tracked agent's decision from there. `/case-files`
(development only, `features/case-files`) lists the workspace's sealed files, and
`/case-files/:fileRef` shows one: whether its seal checks, what a seal does not show, and
the decision as it was explained. An admin can show it to one named person outside for up
to 90 days, see how often it was opened, end that or delete the file. That person opens
`/shared-case/:releaseRef`, signed in; for anybody else the page says there is nothing
to show.

`/agent-city` (development only, `features/agent-city`) shows a made-up company to its
own visitor, always labeled as made-up. One lane per agent covers two weeks. A slider
chooses the moment and Play moves the same slider, so both show the same thing; the
drawing and the table are worked out from that one value. Where the device asks for
less motion there is no Play button. Each story asks its question first, shows the
answer on request and links to its decision in Choice 360. To see another company a
person signs in as its visitor. Any other account is told that there is nothing here.

Home (`pages/home/home-page.tsx`) follows the Aether Home frame's section
order: a Lens / Time / Perspective / Scope bar (only Time is live; it sets the
economic window), a query bar that is disabled and says query interpretation is
not available, a "since you last visited" line (the last visit is kept per
workspace in the browser), six KPI tiles, the insight card, the campaign table,
a Relationships / Risk / Needs attention story row, three collapsible rollups
and four domain tiles. Revenue and blended ROAS come from
`GET /v1/economic/overview?window=` (ROAS only when spend is above zero); Orders,
New users, Average order and Repeat purchase are marked not reported, and no tile
shows a prior-period change because the route has none. The insight card shows
graph readiness stages, the event-type mix, current graph totals and an
activity timeline built from real timestamps; growth series and representative
journeys are empty-stated because no workspace-level read exists. Campaign rows
name the provider and show spend and ROAS only when a row carries them. The
Relationships card reads the capability-graph summary, the Risk card capability
risk findings. Each section shows an explicit empty or unavailable state rather
than illustrative data. The outcome ledger, decision intelligence feed,
playbooks and model routing panels are not on Home; they live in Value's "Loop
and decisions" section. A recommendation's investigation there also shows its
lineage (`GET /v1/intelligence/recommendations/{id}/lineage`, parsed with
`recommendationLineageSchema`) layer by layer, keeping each stage's claim.
Explore (Graph) opens on the Explore frame's network view, built from one graph
read (the same hook and request key GraphPage uses): a toolbar with search, an
object scope (`?entity=`), All / Human / Agent, hops (1–4 or all, active when
scoped) and per-type count chips; a grid of principal cards listing the agents,
wallets, applications and handles each owns or uses, with links between cards
labelled by relation (an amount appears only when the edge reports one); an
inspector with the selected object's direct connections; and a path strip from
the scope to the selection. `?view=trace` keeps the flow, globe (with arcs
between linked places) and replay, scoped to two hops around `?entity=`.
`?view=advanced` holds the full explorer: the shared context bar, time rail and
collapsed Noesis context strip around the server-backed graph canvas,
table/path modes and inspector. In the trace view, the left-to-right flow
(sources → people and devices → agents and wallets → organizations, top objects
per lane with the remainder counted) and the globe dot map draw only located
objects; objects without a location are counted as not reported, never placed.
Value, Activity, Authority, Risk and Time lenses and the replay scrubber enable
only when the read carries the fields they need (value, relationships,
delegation/approval links, risk scores, timestamps) and otherwise say what is
missing. The lens dock reports availability from the generated lens/projection
registries; it remains non-executing until the graph query seam accepts
canonical lens identifiers, so a visible lens never implies a filter was
applied. Selecting a real graph node synchronizes the shared GraphContext focus
and URL, and entity nodes can open the existing Profile360 route. The Noesis
strip links to the existing Noesis surface rather than synthesizing
recommendations.

The remaining nav pages follow the same design rules as Home: every figure comes
from an existing read, loading, empty and unavailable states are distinct, and
design elements without a backing read are omitted or empty-stated.

- **Profiles** (`/users`) lists real profiles from `GET /v1/entities` (search filters the tenant's list,
  since there is no entity search route; sort, List /
  Relationship Map / Activity via `?view=`); a row expands in place with its
  graph relationships, and `?profile=<id>` opens with that profile expanded.
  **Profile 360** (`/users/:id`) has an identity hero and Overview, Timeline,
  Journeys, Agents, Network and Identity tabs (`?tab=`; legacy `relationships`
  and `graph` map to Network), with every earlier signal tab kept in a "More"
  menu beside the tabs (same `?tab=` values). The Network edge table resolves
  the other end of both edge contracts (`from_/to_entity_id` and
  `source_/target_entity_id`) and never lists the profile itself. Profile
  fields are read through `pages/user-profile/profile-contract.ts`, tested
  against fixtures generated from the backend aggregator; a value the API does
  not report is shown as not reported, never 0, and a reward balance from a
  truncated history reads "Not established". Both render
  their own `GlassPage` (frameless routes).
- **Campaigns** (`/campaigns`, `/campaign-intelligence`) shows campaign cards,
  platform KPIs, and Active / Paused / Ended / All / Review / Attribution /
  Exploration views (`?view=`); review items carry Confirm and Ignore actions
  (`POST /v1/mapping-review/{id}/resolve|ignore`). **Campaign 360** (`/campaigns/:id`) keeps its
  `?tab=` sections and adds KPI-driven breakdowns from attribution
  `dimension_rollups` and a Sources tab. **Geography** (`/geo`) draws geo
  summary children on a dot map (lat/lon when present, else ISO2 or country
  name; unplaceable regions are listed) with entity-density, conversion and
  anomaly lenses. Historical views can show the latest observed-presence share
  against the preceding three equal parts of the selected period. Agent rows
  link to Agent 360. These routes are frameless.
- **Value** (`/value-review`) has Overview, Sources, Campaigns, Customers and
  Outcomes tabs over value-created events, the outcome ledger and campaign
  overviews. A page-wide window of the last 7/30/90 local calendar days,
  today included (`?window=`), bounds the value-created read (`start`/`end`)
  and the campaign overviews, and the daily chart buckets by calendar day.
  Compare previous (`?compare=1`) reads the prior window of equal length for
  the four headline tiles; the money baseline is drawn only when the previous
  period has priced events. Agents value is empty-stated until value is attributed to agents.
  Amounts are summed only within one currency (the one most events use);
  events in other currencies are counted, not added, and the page says so.
  Campaign and outcome-ledger reads that hit their limit are labelled partial.
  The Outcomes tab ends with a "Loop and decisions" section: the outcome ledger
  (value variant), the decision intelligence feed with playbooks, and model
  routing when that harness is enabled. Settings → Billing links here.
- **Agents** (`/agent-access`) opens with **visiting agents**
  (`GET /v1/analytics/visiting-agents`): the agents and crawlers detected in
  the tenant's traffic over the last 30 days, each with its proof (a user-agent
  claim reads "claimed", a signature or provider range "verified"), and the
  share of agents, crawlers and other traffic — never presented as verified
  people. Below it, "Your agents and their access" is a read-only directory: the list ends after
  the agent network and the selected-agent card, as in the design. Tenant-wide
  findings, inventory and authorizations open at
  `?view=all&tab=findings|inventory|authorizations`, and an open-agent view
  (Overview, Authority, Exposure, Lifecycle) opens per agent; the selected
  agent and view live in the URL. Timestamps render as relative time or
  formatted dates, never raw ISO strings.
- **Settings** groups the existing `/settings/*` sections into the design's
  Workspace, Connections & Data, Members & Access, Billing & Usage, Security &
  Governance and Personal groups; groups without their own route open at
  `/settings?section=<group>` and show data or link to the existing pages,
  marking unbuilt controls as not available yet. Members & Access has People
  and Invitations tabs (role change, remove, invite, revoke; a new invite
  token is shown once); People shows owners and admins each member's
  two-step status (`two_step_enabled`) and, on other members' rows, Reset
  two-step (when it is on) and Sign out everywhere, each behind an inline
  confirmation. Workspace edits the name and
  timezone; Security links each person to their own two-step verification
  and sessions; Sessions lists the signed-in person's own sessions with
  sign-out, for any role; Billing & Usage shows API limits, and a peak
  requests-per-minute the backend has not measured yet reads as not measured.

The design pages added after those (all frameless, each with distinct loading,
empty and unavailable states) are built only on reads that already exist:

- **Signals** (`/signals`, `?tab=inbox|types|rules|history|digest`) is the
  notification inbox on a timeline; Acknowledge archives the inbox row.
  "+ New rule" creates an alert rule; existing rules are read-only (the backend
  has no update or delete) and the digest shows
  the stored notification preference. Watchlist and snooze are not built.
- **Risk** (`/risk`, `?view=overview|register&severity=`) combines agent
  capability risk findings, investigation cases (status transitions persist;
  cases carry no severity, so they show as not rated) and the Data Quality
  overview. No posture score is computed.
- **Syndicates** (`/syndicates[/:syndicateId]`) lists rule-defined population
  groups (opened in place, created with "+ New syndicate") and discovered
  graph clusters (opened in Cluster 360), with an overlap view computed from
  member reads that keeps the search and tabs.
- **Relationships** (`/relationships[/:entityId]`) centres on a chosen entity
  and draws graph traverse results (1–3 hops), relationship types, formation
  history and a path explorer (graph path read, up to 6 hops).
- **Communications** (`/communications`,
  `/communications/:campaignId/:messageId`) indexes provider messages from
  communications campaigns (bounded fan-out, disclosed when capped or failed)
  and opens a message with the governed comms funnel, population, journeys and
  conversions, which the backend reports per campaign.
- **Journeys** (`/journeys[/:profileId]`) and **Episodes**
  (`/episodes[/:profileId/:episodeId]`) read the compiled per-profile journey;
  there is no tenant-wide journey list or aggregate-paths read yet, so the
  Journeys index reads the journeys of the first 24 listed profiles (six at a
  time, sharing the detail page's cache, and says when it is capped or a read
  failed) and shows them as a card grid. Recent / Active / Converting /
  Interrupted tabs (`?tab=`) and state chips (`?state=`) use only states the
  journey reports (open, converted) plus "active" for an open journey with a
  step in the last 24 hours; interruption is not reported yet, and the tab says
  so. Aggregate Paths is empty-stated. Episodes are
  derived on the page (a gap of 30 minutes starts a new one), which both pages
  state.

Activation joins its server-owned lifecycle state with the typed tenant
readiness snapshot to show the current stage, next permitted action, graph
evidence state, and blocked/external recovery paths. It derives no numeric
maturity score: `no_data`, `building`, and `ready` come from the named launch
checks. Intent selection, credentials, and provider connection state show
setup and sync progress; they do not prove that usable events reached Aether or
that the graph is ready. First value is enabled only when the backend confirms
evidence from real events, and completed activation hands off to Home. The tenant decision panel likewise
separates approval from execution: it records the authenticated decision,
creates a durable planned action, and tells the user that a configured target
is still required before dispatch.

Campaign360 gains a **Targeting Intelligence** tab and Cluster360 a
**Targeting Impact** tab (flag-gated; observation-only — "Aether does not
execute this campaign"); the suggestion feed renders targeting cards with an
implementation-package export action.

Card-linked (crypto-card) observability nests inside existing surfaces
rather than adding a route: `/payment-rails` renders a **Card-linked
Activity** section (`pages/payment-rails/card-linked-section.tsx` —
program/basis/source/network filters, basis badges that keep top-up and
spend visually distinct, a "never processes card payments" boundary
notice) and Campaign360 gains a **Card-linked Outcomes** tab
(`pages/campaigns/card-linked-outcomes-tab.tsx` — top-up users/volume
separated from spend users/volume, an attribution-basis badge
`direct`/`temporal`/`probabilistic`/`benchmark_only`/`insufficient_evidence`,
and a "correlation-based labels are never causal claims" caption). Both
render a not-enabled EmptyState when the backend flags are off.

Kyber additionally exposes `/agent-telemetry` (external agent telemetry fleet
diagnostics; gated by the `enableExternalAgentTelemetry` feature flag),
`/payment-rails` (payment rail fleet health; gated by `enablePaymentRails`),
and `/ai-efficiency` (AI efficiency fleet health; gated by `enableAiEfficiency`), and `/targeting` (targeting fleet health, leakage queue, recompute controls; gated by `enableTargetingIntelligence`).

The Kyber `/payment-rails` tables separate **configured** from **observed**
coverage. A tenant is configured for a provider only when every required
credential slot is active; configured tenants with no webhook, session,
reconciliation, or successful-poll evidence render as `never_observed` and
`unknown`, never as a healthy zero. When the cross-tenant credential inventory
is unavailable the contract reports `configured_tenants: null` and
`configuration_inventory_available: false`, and the UI shows "unknown", never
`0`.

Kyber's `/payment-rails` page also hosts a **Card-linked Payment Rails**
diagnostics section (`pages/payment-rails/card-linked-diagnostics-section.tsx`;
gated by `enableCardLinkedPaymentRails`): PaymentScan catalog freshness,
coverage by source/basis, basis-support-by-source, reconciliation state and
conflicts, privacy gates (region/consent suppressions, blocked-PII attempts),
basis-mislabeling warnings, and the card-linked release-gate check list.

- **Desktop (≥1280px):** Graph canvas + side panel (40% width) visible simultaneously
- **Tablet (768–1279px):** Panel overlays graph as a drawer
- **Mobile (<768px):** Entity list replaces graph canvas; profile is full-screen

---

## Four Entity Classes

All four are first-class. No entity class is privileged over another in the UI.

| Entity Class | Represents | Node Shape | Node Color | Size Encodes |
|---|---|---|---|---|
| **Human / Individual** | Any person — customer, employee, creator, trader | Circle | Operational tier (high-value = amber/gold, standard = blue, flagged = red) | Lifetime operational value (LTV) |
| **Organization** | E-commerce company, SaaS business, DAO, brand, marketplace, media entity, NGO, government body | Rectangle | Industry/domain sector palette | Revenue or transaction volume range |
| **AI Agent** | Any autonomous agent operating within a governed system | Diamond | Operator entity's tier color | Execution count or spending |
| **System / Device** | Infrastructure nodes — devices, applications, services, infrastructure | Hexagon (small) | Neutral gray | Event throughput |

### Organization Sub-Types (rectangle variants)

| Sub-Type | Indicator | Example Entities |
|---|---|---|
| E-Commerce Company | Cart icon | Shopify store, D2C brand, Amazon seller |
| SaaS Company | Gear icon | Software product, subscription service |
| Marketplace | Grid icon | Amazon, eBay, Airbnb, Etsy |
| Media Entity / Creator | Signal icon | YouTube channel, TikTok account, Substack |
| Governance Org | Shield icon | DAO, NGO, cooperative, government agency |
| Exchange | Chart icon | DEX, CEX, stock exchange, forex platform |
| Yield Platform | Stack icon | Staking protocol, savings account, robo-advisor |

Node size scales continuously within each class based on the relevant operational metric. Size encoding must be legible at the graph scale — use minimum and maximum node sizes rather than raw linear mapping.

---

## Graph View Modes

Four progressive views selectable from a persistent toolbar chip group.

| Mode | What It Shows | When to Use |
|---|---|---|
| **Relationship Map** | 1–2 hop network of all connected entities and relationship types | Default — shows who is connected to whom |
| **Attribution Web** | Full acquisition path: campaigns → channels → touchpoints → this entity | Diagnosing how an entity was acquired |
| **Journey Flow** | Time-animated overlay: which edges were active during each conversion stage | Diagnosing funnel drop-off or churn |
| **Geographic Intelligence** | Entities and relationships mapped across a geographic hierarchy (global → city) | Understanding geographic distribution and segment performance |

Geographic Intelligence is a **first-class operational surface**, not a filter on the existing graph. It has its own URL, its own view state, and its own panel content.

---

## Edge Encoding

Every edge in the graph encodes relationship metadata visually.

| Property | Encodes | Values |
|---|---|---|
| **Width** | Relationship volume or interaction count | Thin = rare; thick = high-frequency |
| **Color** | Relationship category | Financial = green; Social = blue; Attribution = red; Delegation = orange; Governance = purple; Operational = neutral gray |
| **Opacity** | Confidence score | 0.3 = inferred; 0.6 = probable; 1.0 = deterministic |
| **Arrow direction** | Directional flows | Transfer, delegation, referral, attribution |

Clicking an edge opens a **Relationship Detail Overlay**: relationship type label, confidence score, first seen date, last seen date, and total interaction count.

---

## Geographic Intelligence View

Geographic Intelligence answers: *where are our entities, what patterns emerge by geography, and how do relationships and operational outcomes differ across regions?*

### Drill-Down Hierarchy

```
Global → Continent → Subregion → Country → State/Region → Administrative subregion → Metro → City
```

Only evidenced levels appear. A city can be directly under its country or
administrative region. Missing links do not establish metro membership.

### Design targets for each level

- Entity count and tier distribution (heatmap choropleth)
- Demographic signals aggregated across entities (income distribution, age range, platform mix) — aggregated only, never individual PII
- Relationship density (avg edges per entity, cross-geography edge %)
- Attribution performance: ROAS, conversion rate, CPA for active campaigns
- Anomaly flags: unusual churn concentration, fraud cluster density, location anomaly spikes
- Segment comparison: how this geography compares to global tenant average on key metrics

### Key Interactions

| Interaction | Result |
|---|---|
| Click into a region | Zooms to next hierarchy level; panel updates |
| Select entities in region | Opens filtered graph showing those entities + relationships |
| Create segment from region | Saves geographic segment for campaign or export (role-gated) |
| Compare geographies | Side-by-side panel for up to 3 geographic segments on any metric |
| Toggle overlay metric | Switch choropleth between entity density, relationship density, attribution performance, anomaly distribution |
| Time window selector | Available at every level: 30d / 60d / 90d / Lifetime |

**Mobile:** Geographic Intelligence renders as a drill-down list on mobile (Country → State → City). The choropleth map requires tablet or desktop.

---

The Campaign 360 overview includes a [wallet activity report](../reference/api/WEB3_CAMPAIGN_REPORTING.md)
with network and app selection. The campaigns page preserves decimal cents
in the platform rollup and warns when the wallet query fails or the window
exceeds the reporting limit. Profile 360 shows linked networks, recorded
proofs and recent transaction status on its Web3 Wallets tab.

## Profile360 Tab Specifications

Tabs are entity-type-aware. The tab set is dynamically determined by the entity's `kind` field from the backend. Every tab has a 30d / 60d / 90d / Lifetime time window selector and a freshness indicator.

### Human / Individual Profile360

| Tab | Key Intelligence | Key Data Sources |
|---|---|---|
| **Identity** | Verified identifiers (email, phone, wallet), device cluster, session continuity, KYC level, consent state | IdentityCluster, KYC, consent_enforcement |
| **Financial** | Bank accounts (via Plaid), brokerage positions, credit signal, income range, P2P payment activity; onchain portfolio as sub-section only when wallets are linked | Plaid, brokerages, credit bureaus, PayPal/Venmo/CashApp, Moralis (conditional) |
| **Social** | All platform handles, follower counts, engagement rate, influence tier: Twitter, Instagram, TikTok, Reddit, YouTube, LinkedIn, Discord, GitHub, Farcaster, Lens, Spotify, Telegram | Social providers (all 12 platforms) |
| **Relationships** | Organizations this entity is a customer/subscriber/employee/member of; co-investor relationships; referral relationships | CustomerRelationship edges, graph traversal |
| **Geo & Temporal** | Location history by city (primary/secondary/rare), 24×7 activity heatmap, active streaks, connection type, anomaly flags | GeoIP, ASN enrichment, gold_location_history, gold_temporal_heatmap |
| **Journey** | Campaign attribution path, funnel position, ROAS per campaign, time-to-convert by stage, retarget score, pending recommendation cards | gold_attribution, gold_journey_economics |
| **Intelligence** | Operational risk score, trust score, behavioral signals with evidence, anomaly flags, ML model outputs | signal_translator, ML models, IntelligenceProfile |

### Organization Profile360 (e-commerce, SaaS, marketplace, standard business)

| Tab | Key Intelligence |
|---|---|
| **Overview** | Entity name, subtype classification (ecommerce / saas / marketplace / dao / etc.), sector, jurisdiction, employee range, revenue range |
| **Operations** | Dynamically rendered by subtype: e-commerce entities show GMV, AOV, conversion rate, cart abandonment, repeat purchase rate; SaaS entities show MRR, ARR, churn rate, NRR, NPS; both sections appear if entity operates across both models |
| **Customer Intelligence** | Customer count range, segment breakdown, avg LTV, 90-day retention rate, top customer entity graph refs (masked by role) |
| **Social Presence** | All company social accounts across every platform, follower reach, content engagement metrics |
| **Relationships** | Investors, partners, key customers, owned/authorized agents, employee and contractor relationships |
| **Intelligence** | Operational risk score, anomaly flags, fraud relationship signals, behavioral patterns |

### Onchain Entity Profile360 (DAO, DEX, protocol, staking platform)

Shown only when entity `kind` is `governance_org`, `exchange`, `yield_platform`, `dao`, `dex`, or `staking_platform` with verified onchain activity.

| Tab | Key Intelligence |
|---|---|
| **Protocol Overview** | TVL history across 30/60/90/lifetime windows, transaction volume, fee revenue |
| **Governance** | Proposals created/voted on, participation rate, major token holder relationships |
| **Security** | Audit records, exploit history (if any), contract upgrade proxy pattern |
| **Integrations** | Composing protocols, bridge routes, liquidity relationships |

### AI Agent Profile360

| Tab | Key Intelligence |
|---|---|
| **Operator** | Owner entity, deploying entity, delegation scope, authorization chain (visual chain diagram) |
| **Execution** | Run count, success rate, spending to date, error rate, last active timestamp |
| **Policy** | Authorized capabilities, spending limits per period, policy log |
| **Economic** | Revenue and costs attributed to agent actions; PAYS/CONSUMES graph edges |

The Aether Agent 360 route at `/agents/:agentId` also displays linked economic
operation evidence from the tenant-scoped `x402_flows` projection. It shows the
source-record roles and evidence relations for exact-matched intent,
authorization, execution and settlement records; it does not duplicate amounts
or replace source lifecycle status.

Agent 360 also presents tenant-scoped external deployment origins, recent
source-reported run timelines, and the separately observed public marketplace
catalog. The deployment panel exposes the explicit tenant-admin identity binding
status. Run evidence displays economic record matches, canonical delegation
resolution, event-time grant-scope evaluation, and execution occurrence as
separate facts. Source claims remain source-asserted; without a server-owned
execution receipt the UI marks occurrence source-reported and unverified. A
source outage is shown as unavailable rather than as missing coverage. Public
catalog records remain platform-scoped and are not loaded into the tenant graph
view.

The Agent 360 behavior panel renders the backend behavior read model from
`GET /v1/agent/agents/{agent_ref}/behavior` without recomputing it: usual
outcome, tool, authority-denial and failure-recovery rates with their sample
sizes and intervals, recent reconstructed decisions with the run they belong to
and any human override and its result, and what Aether cannot see. An ambiguous
or unreadable runtime binding is stated instead of showing an empty panel. A rate without enough evidence says so, an agent with no facts shows an
empty state, and a capped read is flagged.

---

## Component Architecture

```
<GraphCanvas>                        — primary surface (force-directed graph)
  <NodeRenderer entity={node}>       — shape/color/size by entity class and kind
  <EdgeRenderer edges={edges}>       — width=volume, color=relation type, opacity=confidence
  <MiniMap>                          — overview thumbnail when graph is large (>50 nodes)
  <ViewModeSelector>                 — Relationship Map | Attribution Web | Journey Flow | Geographic
  <GraphSearchBar>                   — search by entity name, ID, or identifier
  <GraphToolbar>                     — path mode toggle, traversal mode selector (Shortest/Strongest/K-Shortest),
                                       target-node selector, K-paths input (when k_shortest mode is active)

<ProfilePanel entity={selected}>     — right-side panel, 40% viewport width on desktop
  <EntityHeader>                     — name, kind badge, operational tier indicator, freshness dot
  <TabNav tabs={availableTabs}>      — tab set determined by entity kind
  <TabContent tab={active}>
    <DataSection title value freshness source />
    <TimeWindowSelector />           — 30d | 60d | 90d | Lifetime; switches all panels simultaneously
    <GraphEdgeList>                  — related entities with quick-navigate
    <EvidenceDrawer signal={}>       — expands signal detail with evidence_refs
  </TabContent>

<PathInspector path={RelationshipPath}>  — shown in right panel instead of ProfilePanel when a path is active
  <Tab: Overview>                    — classification badge (observed/causal/attributed/inferred/correlated/mixed),
                                       layer_sequence badges, path_confidence + evidence_coverage score bars,
                                       hop_count / source_id / target_id / computed_at metadata grid
  <Tab: Hops>                        — vertical breadcrumb: node kind badge → label → edge type/confidence/layer → next node
  <Tab: Evidence>                    — why_connected narrative, supporting_evidence list, contradictory_evidence list;
                                       "Load explanation" button triggers POST /v1/graph/paths/explain
  <Tab: Score>                       — PathScoreBreakdown: geometric_mean, min_edge, hop_penalty, causality_penalty, overall
  <SaveToInvestigation button>       — calls POST /v1/investigations/{case_id}/snapshot with path_id + snapshot_id

<GeographicView>                     — full-screen geographic surface
  <ChoroplethMap level={geo_level}>
  <GeoPanel geo={selected}>
    <MetricToggle>                   — entity density | relationship density | attribution | anomaly
    <SegmentBuilder>                 — create reusable geographic segment
    <ComparePanel geos={[...]} />    — side-by-side comparison, up to 3 geographies

<RoleGate role={analystRole}>        — masks PII fields based on analyst_role JWT claim
<FreshnessIndicator computed_at>     — live (green) / recent (amber) / stale (red + Refresh)
<RecommendationCard rec={}>          — Approve / Reject / Edit; never auto-executes
```

---

## Data Freshness States

Every panel header must show the `computed_at` timestamp and the freshness indicator. Stale data is always shown with a flag — never silently displayed as current.

| State | Threshold | Visual |
|---|---|---|
| **Live** | < 5 minutes since `computed_at` | Green dot in panel header |
| **Recent** | 5–15 minutes | Amber dot in panel header |
| **Stale** | > 15 minutes | Red dot + "Refresh" action button |

Clicking "Refresh" triggers a re-fetch of the specific panel's data only — it does not reload the full graph or other panels.

---

## Role-Based PII Behavior

The active role is displayed persistently in the application header. Masked fields render as masked strings (not hidden), so the analyst knows data exists but is access-controlled.

| Field | analyst_readonly | analyst_standard | analyst_compliance |
|---|---|---|---|
| Email | j\*\*\*@gmail.com | j\*\*\*@gmail.com | Full email |
| Phone | +1 \*\*\*-\*\*78 | +1 \*\*\*-\*\*78 | Full phone |
| Name | James T. | James T. | Full name |
| Date of birth | Age range (35–44) | Age range (35–44) | Exact date |
| SSN / Tax ID | Never displayed | Never displayed | Never displayed |
| Financial account | Last 4 digits only | Last 4 digits only | Last 4 digits only |
| Wallet address | 0x1234...abcd | 0x1234...abcd | Full address |
| Export profile | Disabled | Enabled | Enabled |
| Approve retarget | Disabled | Enabled | Enabled |
| Unmask PII | Disabled | Disabled | Enabled |

All unmask, export, approve, and flag actions are written to the consent audit log.

---

## Key Interaction Patterns

| Interaction | Behavior |
|---|---|
| Graph node click | Loads Profile360 panel on the right (40% viewport width on desktop) |
| Panel expand button | Transitions to full-screen Profile360 |
| Edge click | Relationship detail overlay: type label, confidence score, first/last seen date |
| Node right-click / long-press | Context menu: View Profile, View 2-hop neighbors, Add to watchlist, Flag for review |
| Time window chip | Switches ALL panels on the active tab simultaneously; never reloads the graph |
| Signal badge click | Expands evidence drawer showing source event_ids and last_detected timestamp |
| Recommendation card | Displays recommended action, reasoning array, confidence score, and Approve / Reject / Edit controls; Approve triggers human-authorized execution only |
| Stale indicator | Clicking "Refresh" triggers a re-fetch of the specific panel's data only |

**Intelligence never auto-executes.** Recommendations surface for analyst review. No retargeting, campaign execution, or data export happens without explicit human approval. The UI enforces this as a hard constraint, not a soft preference.

---

## Responsive Behavior

| Breakpoint | Layout |
|---|---|
| Desktop ≥1280px | Graph canvas full left, Profile360 panel right (40%); both visible simultaneously |
| Tablet 768–1279px | Graph canvas full width; Profile360 slides over as overlay drawer |
| Mobile <768px | Graph replaced by entity list view (sortable by tier, relationship count, freshness); Profile360 is full-screen; time window uses compact chip selector |

Graph rendering is tablet and desktop only. Mobile degrades gracefully to a relationship list showing the selected entity's 1-hop connections.

---

## API → UI Binding

Every Profile360 panel maps to a backend sub-resource endpoint. The frontend binds panel components to these routes:

| Panel | Endpoint | Window-aware |
|---|---|---|
| Sessions | `GET /v1/profile/{id}/sessions` | No |
| Devices | `GET /v1/profile/{id}/devices` | No |
| Financial (Web2) | `GET /v1/profile/{id}/web2` | No |
| Social intelligence | `GET /v1/profile/{id}/social-intelligence` | Yes |
| Tier | `GET /v1/profile/{id}/tier` | Yes |
| Asset composition | `GET /v1/profile/{id}/asset-composition` | Yes |
| PNL | `GET /v1/profile/{id}/pnl` | Yes |
| Trading profile | `GET /v1/profile/{id}/trading-profile` | Yes |
| Trading activity (WO-18) | `GET /v1/profile/{id}/trading-activity` | No |
| Trading reconciliation (WO-18) | `GET /v1/profile/{id}/trading-reconciliation` | No |
| Agent trading (WO-18) | `GET /v1/profile/{id}/agent/trading` | No |
| Location history | `GET /v1/profile/{id}/location-history` | Yes |
| Temporal heatmap | `GET /v1/profile/{id}/temporal-heatmap` | Yes |
| Journey economics | `GET /v1/profile/{id}/journey-economics` | Yes |
| Funnel | `GET /v1/profile/{id}/funnel` | Yes |
| Time-to-convert | `GET /v1/profile/{id}/time-to-convert` | Yes |
| Retarget recommendations | `GET /v1/profile/{id}/retarget-recommendations` | No |
| Relationships | `GET /v1/profile/{id}/relationships` | No |
| Graph | `GET /v1/entities/{id}/graph` | No |
| Protocol metrics | `GET /v1/profile/{id}/protocol-metrics` | Yes |
| Governance activity | `GET /v1/profile/{id}/governance-activity` | Yes |
| Intelligence | `GET /v1/profile/{id}/intelligence` | No |
| Geographic summary (shares of the distinct people in a place; location kinds named; Current / Seen in period; unevaluated metrics shown as such) | `GET /v1/geo/summary` | Yes |
| Path query | `POST /v1/graph/paths` | No |
| Node expansion | `POST /v1/graph/paths/expand` | No |
| Path explanation | `POST /v1/graph/paths/explain` | No |
| Create snapshot | `POST /v1/graph/snapshots` | No |
| Get snapshot | `GET /v1/graph/snapshots/{id}` | No |
| Compare snapshots | `POST /v1/graph/snapshots/{id}/compare` | No |
| Async deep traversal | `POST /v1/graph/paths/jobs` | No |
| Deep traversal job status | `GET /v1/graph/paths/jobs/{id}` | No |
| Link snapshot to investigation | `POST /v1/investigations/{case_id}/snapshot` | No |

All window-aware endpoints accept `?window=30d|60d|90d|lifetime`. The time window selector updates all window-aware panels on the active tab simultaneously.

### API error contract and correlation

Both REST clients (`apps/aether-web/src/lib/api/rest/client.ts`,
`apps/kyber-web/src/lib/api/rest/client.ts`) parse backend failures through
`parseProblemDetails` from `@aether/ui` (`packages/ui/core/src/problem-details.ts`),
which normalizes the canonical RFC-7807-compatible body and both legacy error
shapes into one structure. The canonical `ProblemDetails` **type** stays in
`@olympuslabs/aether-shared` (`packages/shared/problem-details.ts`) and is imported type-only;
the runtime parser lives in `@aether/ui` because that ESM library is bundled from
source by the app builds, whereas `@olympuslabs/aether-shared` compiles to CommonJS and only
its types are resolvable by the app rollup builds. `RestClientError` therefore
carries a stable machine `code`, a `retryable` flag, the full parsed `problem`,
and the server-echoed correlation ID. Clients send `X-Correlation-ID` on every request; the backend
honors it and echoes both `X-Correlation-ID` and `X-Request-ID` on responses,
so one ID traces a request across frontend logs, backend logs, jobs, and audit
records.

---

## Social Intelligence Panel Detail

The Social tab shows all 12 platforms in a unified grid layout. Platforms with no linked account are shown as grayed-out "Connect" placeholders — never hidden — so operators understand the complete coverage picture.

| Platform | Role Support | Key Metrics Shown |
|---|---|---|
| Twitter / X | Creator + Consumer | Followers, verified, engagement rate |
| YouTube | Creator + Consumer | Subscribers, total views, content count |
| Instagram | Creator + Consumer | Followers, verified, post count |
| TikTok | Creator + Consumer | Followers, total views, engagement rate |
| Reddit | Consumer (primarily) | Karma, subreddits moderated |
| LinkedIn | Professional | Connections, verified employment |
| Spotify | Creator + Consumer | Monthly listeners (creator), listening signals (consumer) |
| Telegram | Creator (channels) | Channel subscribers |
| Discord | Consumer (guilds) | Guild memberships |
| GitHub | Creator | Followers, public repos, stars |
| Farcaster | Creator + Consumer | Followers, FID |
| Lens | Creator + Consumer | Followers, profile ID |

Influence level (High / Medium / Low) is computed cross-platform: High = `total_followers_deduped > P80 AND engagement_rate > P75`. It is displayed prominently at the top of the Social tab with the deduped total follower count.

---

## Financial Panel Detail (Human Entities)

The Financial tab uses a two-tier layout:

**Tier 1 — Holdings (requires `financial_holdings` consent):**
- Bank accounts (via Plaid): institution name, account type, masked balance, last sync date
- Brokerage positions: broker name, asset class breakdown, total value (masked by role)
- Credit signal: score band (not exact score), derogatory count, last bureau refresh date
- Income range estimate: "$75k–$100k" (never exact)
- P2P payment summary: platforms connected, estimated monthly volume, primary use (personal/business/mixed)

**Tier 2 — Behavioral Signals (requires `financial_signals` consent):**
- Spend tier (Ultra High / High / Mid / Low)
- Savings behavior (Active saver / Balanced / Spending-first)
- Investment risk profile (Aggressive / Moderate / Conservative)
- Top spend categories (e.g., "Software & SaaS", "Travel", "Food & Beverage")
- Has recurring investment (boolean indicator)

If entity has linked wallets, an onchain portfolio sub-section renders below the Web2 financial data with asset composition and PNL data.

---

## Behavioral Signals Panel Detail

Signals are shown as cards in the Intelligence tab. Each card has:
- Signal name (e.g., "At-Risk of Churn")
- Sentiment badge: Positive (green) / Caution (amber) / Negative (red) / Informational (blue)
- Short description (one sentence)
- Confidence percentage
- Last detected timestamp
- Click → evidence drawer (expands to show source `evidence_refs` and triggering event IDs)

Signals are grouped by category: Universal → Social + Content → Financial + Operational → Onchain (conditional — only shown for entities with linked wallet activity).

---

## Recommendation Cards

Recommendation cards appear in the Journey tab when `status = 'pending_review'`. Each card shows:
- Recommended platform and action (e.g., "Retarget on Meta Ads")
- Recommended creative theme derived from behavioral signals
- Estimated bid (CPA target)
- Confidence score (0–1)
- Reasoning array: 2–4 bullet points explaining why this recommendation was generated
- Three action buttons: **Approve**, **Reject**, **Edit**

Approve triggers human-authorized execution via the backend executor. The card status updates to `executing` → `executed` or `failed`. This flow is irreversible — the UI must confirm before calling approve.

---

## Design Principles

1. **Graph-first navigation** — the canvas opens first; profile tabs are the drilldown panel, never the entry point
2. **Entity-agnostic rendering** — the graph and profile system work identically for a Shopify merchant, a DAO, a TikTok creator, and an enterprise SaaS company
3. **Four time windows everywhere** — every time-based chart has a `30d / 60d / 90d / Lifetime` selector; never missing
4. **Data freshness is always visible** — every panel shows a live/recent/stale indicator with `computed_at`; stale data triggers a visual flag, not silent display
5. **PII is role-gated by default** — the system masks by default; unmasking requires elevated role; masking state is obvious without being obtrusive
6. **Intelligence never auto-executes** — recommendations surface for analyst review; the UI enforces this as a hard constraint
7. **Every data point is explainable** — every signal, score, and relationship has a source reference (evidence_refs) that can be expanded

**Design voice:** Operators should feel informed, capable, and in control. They should feel operational awareness — relationships and patterns they couldn't see before are now visible. The interface reduces cognitive load. Nothing executes without their approval.

**What to avoid:** Decorative elements, unexplained data, information density without hierarchy, any framing that suggests the system operates on the user's behalf without consent.

---

## Kyber workspaces and navigation

Kyber's sidebar groups every page into four workspaces, in this order:
**Fleet** (every customer at once: Fleet health, Combined graph, Waiting on
you, Customers), **Tenant** (one customer: See it as they do, Fix it, Risk,
Agents), **Platform** (shared machinery: Providers and sources, Pipeline,
Models, Intelligence quality, Security and reliability) and **Business**
(go-to-market tools, collapsed by default). Each `KYBER_NAV_ITEMS` entry in
`apps/kyber-web/src/components/layout/sidebar.tsx` carries its `workspace` and
`section`; paths, capability requirements and frontend flags are unchanged.
Pages are named by what an operator is doing: Mission is **Fleet health** (the
home page), Kyber Graph **Combined graph**, Review **Waiting on you**,
Exceptions **Stuck data**, Commands **Fix it**, Tenant Mirror **See it as they
do**, Ingestion Ops **Data coming in**, Model Entitlements **What they can use**.

A persistent **tenant switcher** in the top bar
(`features/tenant-switcher`) picks the tenant the operator works in and opens
the Mirror on it (`/tenant-mirror?tenant=`); Fleet health links back to the
last tenant viewed. Selecting a tenant is navigation, never a grant: the
backend's purpose-bound access scope still decides what a tenant read returns.
The selection is remembered per browser (storage failures fall back to memory).

Investigations, Fraud Networks and Flow Trace share `ForTenant`
(`components/fraud/for-tenant.tsx`): it takes the tenant from the switcher or by
ID, and until the operator's active scope is on that tenant it asks for a
purpose and reason and sends no other request. `ToastProvider` is mounted in
`app/providers.tsx`, so every console page can report the outcome of an action.

The **Platform agent** page (`/platform-agent`, under Waiting on you) is where the
owner approves or declines each change the agent asks for, connects it and cuts
it off. It shows what Aether recorded beside the agent's own words, sends the
recorded digest with the decision, and offers a fresh Google sign-in when the
backend asks for one. A new key is held in memory and shown once. Waiting requests
are read apart from the history, oldest first; past 500 the page says it shows the
oldest and brings in newer ones as those are decided.

The Combined graph page (Kyber Graph) opens with **Find across tenants**: a
search over every tenant's entities (`/v1/kyber/graph/entities/search`), with
the notice that each search and each entity opened is recorded in History.
A cut scan reads as "only the first N entities were searched", never as no match.

### Kyber controls and permissions

`PermissionGate` (`features/permissions`) hides a control the signed-in operator
cannot use. It names what the route behind the control asks for: a `capability`
the server grants, an `actionClass`, or a `role` template for `/v1/admin/`
routes, which the server admits by role. `tests/security/test_kyber_action_gates.py`
fails when a page names a capability the server does not define. Hiding is a
convenience; the server decides every request.

`ActionError` (`features/auth`) shows the server's reason for a refusal and,
when a fresh step-up is what is missing, the button that signs in again.

`/review` lists the changes agents proposed for the opened tenant, each in full
and 50 batches to a page with those still waiting first,
and states after approval how many were written to the graph. The Mutations tab
of `/cis` lists that tenant's held changes. Its Health tab is
platform-wide; Drift and forensics read the open tenant.

### Where a Kyber page's request goes

The server admits a Kyber sign-in to `/v1/kyber/*` and, for the owner,
`/v1/admin/*`, never to a tenant's own routes. Pages still name the Aether route
that has the answer; `kyberPath` (`lib/api/rest/kyber-path.ts`) turns it into the
Kyber route that asks it, for every call through `restClient`:

- a platform-wide read goes to `/v1/kyber/platform/read/…`;
- any other read goes to `/v1/kyber/tenants/{open tenant}/read/…`, or `/ask/…`
  when the question needs a body;
- a change goes to its own route under `/v1/kyber/tenants/{open tenant}/`.

With no tenant open, `kyberPath` throws before anything is sent. A page about one
tenant sits in `TenantPage` (`app/router.tsx`), which offers to open the tenant
first; a page that is partly about one wraps that part in `ForTenant`. Cached
answers are cleared when the open tenant changes. A new tenant read must be added
to the server's list in `services/api/governance/kyber/relay/reads.py`; anything
not listed answers 404.

In both apps a page that crashes shows its error in `PageSuspense`
(`app/router.tsx`). The error clears when the path changes, or with Retry. A
healthy page is not remounted by a new path or query.

Kyber opens no sockets. `/live` asks for the latest stored events every 15
seconds, and Profile 360 has a Refresh button.

## Existing Component Inventory (Kyber)

These components exist and should be extended — not replaced.

| Component | Path | Notes |
|---|---|---|
| Graph canvas | `apps/kyber-web/src/components/graph/graph-canvas.tsx` | Cytoscape-backed; extend node/edge renderers for new entity types |
| Entity 360 page | `apps/kyber-web/src/pages/entities/entity-360.tsx` | Profile360 aggregation point |
| Profile360 view | `apps/kyber-web/src/components/profile360/profile360-view.tsx` | The only Profile360 view (21 tabs, including Social and Financial); rendered by the Entity 360 page |
| Entity list table | `apps/kyber-web/src/components/entities/entity-list-table.tsx` | Extend for new entity kinds; add kind badge column |
| Timeline components | `apps/kyber-web/src/components/timelines/` | Reuse for Journey tab events |
| API endpoints | `apps/kyber-web/src/lib/api/endpoints.ts` | Extend with all new Profile360 sub-resource routes |

Type contracts for all new sub-resources are in `packages/shared/`. The frontend imports from that package — do not duplicate types in `apps/kyber-web`.

---

## New Components Required

| Component | Purpose | Priority |
|---|---|---|
| `SocialIntelligencePanel` | 12-platform grid with influence level + deduped total | High |
| `FinancialPanel` | Two-tier layout (holdings + signals) with role gating | High |
| `GeoTemporalPanel` | Location history table + 24×7 heatmap | High |
| `BehavioralSignalCard` | Signal card with sentiment badge + evidence drawer | High |
| `RecommendationCard` | Pending action card with Approve/Reject/Edit | High |
| `GeographicView` | Full-screen choropleth + drill-down hierarchy | Medium |
| `OrganizationOpsPanel` | E-commerce / SaaS operations panel (subtype-routed) | Medium |
| `AgentProfile` | 4-tab agent profile (Operator, Execution, Policy, Economic) | Medium |
| `FreshnessIndicator` | Dot + timestamp + Refresh button | High (shared) |
| `RoleGate` | PII masking wrapper with role-based field rendering | High (shared) |
| `TimeWindowSelector` | 30d / 60d / 90d / Lifetime chip group | High (shared) |
| `EvidenceDrawer` | Expandable signal evidence panel | Medium |
| `DelegationChainDiagram` | Linear chain visualization for agent operator flow | Low |

## Agentic Commerce Components (Kyber, v8.9.0)

The commerce control plane was retired by ADR-012, so Kyber no longer has a
commerce approval queue: the Review page's Commerce Approvals tab,
`components/commerce/` (`ApprovalQueue`, `LifecycleTraceView`),
`features/approvals`, `lib/api/commerce.ts` and `lib/schemas/commerce.ts` were
deleted with their tests.

**Removed as unmounted:** the modular feature hooks (`settlement`, `policies`,
`facilitators`, `resources`, `entitlements`), their API adapters and schemas, and
the component suites `components/approvals/`, `components/entitlements/`,
`components/economics/` and the rest of `components/commerce/` (SpendTimeline,
RevenueCard, TreasuryPanel, RailBreakdown, FeeEliminationGauge) had no importer
reachable from the app entry and were deleted. They are recoverable from git
history, and the design intent for these surfaces stays in
`AGENTIC_COMMERCE_BUILD_SPEC.md`; rebuild any of them on the shared 360
primitives and mount it in a route when it is productized. Tracked as ledger row
`product-kyber-unmounted-code`. The last files no route reached went in 2027-01:
in Kyber the fraud decisions, campaign registry health and customer success
pages, the agent profile, the path inspector and the graph health hook; in the
Aether app the conflict detail, merge and split audit and SDK health panels.
`config/frontend_reachability.yaml` now allows no unreachable file in either app.

No Kyber commerce modules remain. Reusable synthetic records, when needed by unit/component tests, live only in
test-only paths and cannot be imported by a production entrypoint.

## Reward Enablement Components (A6, v8.10.0)

Attribution-verified reward eligibility UI. Aether never holds or distributes rewards; these pages surface eligibility decisions and action payloads for tenant systems to execute.

### Aether (tenant) pages — `apps/aether-web/src/pages/rewards/`

| Page | Route | Purpose |
|---|---|---|
| `campaign-builder-page.tsx` | `/rewards/campaigns/new` | 5-step wizard: basics → attribution model → rules → rail config → review |
| `decisions-page.tsx` | `/rewards/decisions` | Table of eligible/ineligible/blocked decisions with attribution + fraud summary |
| `approval-queue-page.tsx` | `/rewards/approvals` | Approve/reject pending manual-approval actions with attribution evidence |
| `rail-setup-page.tsx` | `/rewards/rails` | Rail configuration wizard with test-connection; supports recommend_only, manual_approval, manual_export, tenant_webhook, onchain_claim |

**No-custody copy rules enforced in UI**: "Verify eligibility" (not "send reward"), "Generate proof for tenant contract" (not "Aether pays"), "Tenant executes reward" (not "Aether distributes").

### Kyber (operator) pages — `apps/kyber-web/src/pages/rewards/`

| Page | Route | Purpose |
|---|---|---|
| `rewards-health-page.tsx` | `/rewards/health` | System-wide stats: active campaigns, eligible decisions (24h/7d), blocked fraud/consent, pending approvals, webhook delivery failures |
| `rewards-drilldown-page.tsx` | `/rewards/drilldown` | Per-tenant drilldown: campaigns, decisions, proofs, payloads, audit log |

**API hooks**: `useRewardsHealthStats()` → `GET /v1/admin/kyber/rewards/health`, tenant-scoped data via `useRewardsCampaigns()` / `useRewardDecisions()`.

---

## Notification Intelligence Components (Kyber, v8.8.0)

Operator-facing and end-user notification components in `apps/kyber-web/src/features/notifications/`:

| Component / Hook | Purpose |
|---|---|
| `OperatorNotificationPanel` | Operator review queue — SLA countdown, severity badge, expandable detail, action bar |
| `OperatorActionBar` | Approve / Suppress / Escalate / Annotate with inline annotation textarea; RBAC-gated |
| `NotificationLifecycleBadge` | Color-coded lifecycle state: detected→validated→queued→operator_review→approved→propagated→suppressed→expired |
| `AuditTrailTimeline` | Vertical timeline rendered from `audit_trail[]`; shows actor, state, timestamp, annotation |
| `ChannelSettingsPage` | Self-serve channel management — list, toggle active, test, remove |
| `ChannelConnectModal` | Tabbed wizard: Slack OAuth / Discord webhook / Telegram bot / HTTPS webhook |
| `ChannelTypeIcon` | SVG icons for Slack, Discord, Telegram, Webhook channel types |
| `ChannelSeverityFilter` | P0/P1/P2/P3/info multi-select checkbox group |
| `useIntelligenceNotifications` | Polls `/v1/notifications/intelligence?state=operator_review` (10 s); bridges to `NotificationContext` |
| `useNotificationChannels` | CRUD for channel management; includes `getSlackConnectUrl()` for OAuth initiation |

---

## Continuation Plane & Command Receipts (v0.1.0-alpha.0)

Cross-device handoff and governed-action visibility added by the mobile-productization program:

- **Aether** (`apps/aether-web/src/features/continuation/`): `continue-on-phone.tsx`
  (create continuation, copy handoff link, resume), `recent-activity.tsx` (recent
  mobile activity), `use-client-sync.ts` (client-sync consumption),
  `use-continuations.ts` — wired to `/v1/continuations` + `/v1/client-sync`.
- **Kyber** (`apps/kyber-web/src/features/continuation/`):
  `operator-continuation-panel.tsx` + `continuation-create-button.tsx` against
  `/v1/kyber/continuations`; command receipts
  (`features/kyber-ops/command-receipts.tsx`) read durable
  `verified | executed_unverified | denied | failed | expired` states from the
  kyber command plane.
- **Client-sync consumption** distinguishes fresh/offline/stale; no offline mutation.

---

## Model Runtime Components (v0.1.0-alpha.0)

Provider-neutral harness operator + tenant surfaces (ADR-008 D8/D9). All of it
is feature-gated: the Aether panel behind `enableModelHarness` (default OFF),
the Kyber pages behind the backend `MODEL_RUNTIME_ENABLED` gate (the routes
return 503 while OFF). Typed contracts carry no credential material.

- **Aether** (`apps/aether-web/src/features/model-selection/`):
  `ModelSelectionPanel` (tenant model-routing preference; `getModels` +
  `setTenantDefault` against `/v1/model-runtime/models` +
  `/v1/model-runtime/tenant-default`), `ModelRegistryView`, `EntitlementBadge`,
  `EvidenceReferences`, and the `useModelSelection` hook. `types.ts` is the
  server-shaped, credential-free contract (`ModelListResponse`,
  `TenantModelSelectionApi`).
- **Kyber** (`apps/kyber-web/src/features/model-runtime/`): `ModelRegistryPage`
  (`GET /v1/model-runtime/registry`), `ModelRuntimeHealthPage` (`/health`),
  `EntitlementsPage` (`/entitlements`), `UsagePage` (`/usage`), `TracesPage`
  (`/traces`) — read-only operator pages, each with an injectable typed client
  (`defaultModelRuntimeAdminApi`) so tests stub exactly the one method they
  drive.
- **Credential-free by contract**: entitlement rows, health reasons, and trace
  summaries are server-sanitized (secret-shaped markers blanked); the pages
  never render keys or tokens.
- **Authenticated transport**: the Aether model-selection client attaches the
  same cookie + `Authorization: Bearer` token as the shared `restClient` (so
  the backend can populate `request.state.tenant`); the Kyber model-runtime
  admin client routes every call through a credentialed fetch
  (`credentials: 'include'`) so the HttpOnly `__Host-kyber_session` cookie
  crosses origins and `require_operator` passes for signed-in operators.

Both apps register their model-runtime surfaces on the signed-in route tree —
all of it behind `enableModelHarness` (default OFF):

- **Kyber** (`apps/kyber-web/src/app/router.tsx`): the five operator pages are
  routed at `/model-runtime/registry`, `/model-runtime/health`,
  `/model-runtime/entitlements`, `/model-runtime/usage`,
  `/model-runtime/traces`, with discoverable sidebar entries
  (`apps/kyber-web/src/components/layout/sidebar.tsx`). While the feature flag
  is OFF the routes stay registered but inert — every page renders the
  backend's `model_runtime_disabled` 503 surface.
- **Aether** (`apps/aether-web/src/pages/home/home-page.tsx`): the
  `ModelSelectionPanel` is mounted on the authenticated tenant home page. While
  `enableModelHarness` is OFF the panel is absent (feature-flag gated); when ON
  it drives `getModels` + `setTenantDefault` against the tenant model-runtime
  surfaces.

The typed fetch clients stay self-contained in their feature modules, not
wired into `lib/api/endpoints.ts`.

---

## Kyber Manifest-Driven Provider UI (shipped, WS3)

A Kyber operator surface for the Universal Provider Runtime, shipped in the
follow-on program (PR-D), gated by `KYBER_PROVIDER_RUNTIME_UI_ENABLED`
(default OFF; the admin provider-connections routes are also served when the
health flag `KYBER_PROVIDER_RUNTIME_HEALTH_ENABLED` is on, since the S3
providers/certify/tenants routes are the UI's data). The UI is
**manifest-driven**: forms, fields, and validation render from the installed
plugin's `ProviderManifest` rather than connector-specific code, so a new
provider plugin gains operator UI without a frontend change.

Shipped scope:

- **Provider catalog** — installed plugins + legacy connectors, consumed from
  `GET /v1/admin/kyber/provider-connections/providers` via the
  `{providers, count}` envelope contract
  (`apps/kyber-web/src/features/provider-connections/use-provider-manifest.ts`).
  Entry validation is per-entry tolerant: a single malformed plugin manifest
  is skipped and surfaced as a failed-entry status, never taking down the
  whole catalog.
- **Connection lifecycle** — create / configure / credential / test / confirm /
  sync against the runtime tenant surface
  (`/v1/provider-connections/*`), with config fields validated against the
  manifest (`apps/kyber-web/src/pages/provider-connections/provider-connections-page.tsx`).
- **Migration views** — projection list/apply against the tenant-scoped
  migration routes (`GET /v1/provider-connections/migrations`,
  `GET`/`POST /v1/provider-connections/{connection_id}/migrations` — the
  apply route takes a `connection_id`, not a `connector_type`), gated by
  `AETHER_PROVIDER_MIGRATIONS_ENABLED` (see `BACKEND-API.md`).
- **Routing + nav** — the lazy route `/provider-connections` mounts
  `ProviderConnectionsPage`
  (`apps/kyber-web/src/app/router.tsx`); the sidebar entry is gated by
  `enableProviderRuntime`
  (`apps/kyber-web/src/components/layout/sidebar.tsx`). The frontend route is
  not a grant — the backend still gates `/v1/admin/kyber/provider-connections/*`.

The surface is additive and flag-gated; disabling the flags keeps the route
present but inert (the backend gates the admin data routes). Unit coverage
lives in `apps/kyber-web/src/test/unit/` (`provider-manifest-hooks.test.ts`,
`provider-manifest-schemas.test.ts`, `capability-state-surface.test.tsx`).

---

## URL Structure

```
/graph                               — graph canvas default
/graph?focus={entity_id}             — graph centered on entity
/graph?focus={id}&depth=2            — 2-hop neighborhood
/profile/{entity_id}                 — profile (entity type inferred from backend)
/profile/{entity_id}/identity        — identity tab
/profile/{entity_id}/financial       — financial tab
/profile/{entity_id}/social          — social tab
/profile/{entity_id}/relationships   — relationships tab
/profile/{entity_id}/geo             — geo & temporal tab
/profile/{entity_id}/journey         — journey tab
/profile/{entity_id}/intelligence    — intelligence tab
/profile/{entity_id}/operations      — organization operations tab
/geo                                 — geographic intelligence (global)
/geo/country/{country_code}          — country level
/geo/state/{state_id}               — state/region level
/geo/metro/{metro_id}               — metro/district level
/geo/city/{city_id}                 — city level

/fraud-networks                      — fraud network list
/fraud-networks/:networkId           — network detail (graph, members, evidence, case)
/fraud-networks/flow-trace           — flow-of-funds trace builder
/fraud-networks/flow-trace/:traceId  — trace detail with paths
```

---

## Kyber Fraud Workspace

The fraud workspace lives under `/fraud-networks` in Kyber and consists of:

| Page | Component | Description |
|------|-----------|-------------|
| `FraudNetworksPage` | `pages/fraud/fraud-networks-page.tsx` | List of fraud networks with status/risk filter and build modal |
| `FraudNetworkDetailPage` | `pages/fraud/fraud-network-detail-page.tsx` | Network detail: graph canvas, members table, evidence tray, case panel |
| `FlowTracePage` | `pages/fraud/flow-trace-page.tsx` | Trace builder + recent traces list + trace result with paths |

Supporting components:

| Component | File | Purpose |
|-----------|------|---------|
| `EntityNodeDrawer` | `components/fraud/entity-node-drawer.tsx` | Slide-out showing the member's kind, role and risk in this network, and action buttons |
| `EdgeDrawer` | `components/fraud/edge-drawer.tsx` | Slide-out showing transfer details and evidence for a graph edge |
| `FraudEvidenceTray` | `components/fraud/fraud-evidence-tray.tsx` | Expandable evidence list with type badges |
| `CaseAttachmentPanel` | `components/fraud/case-attachment-panel.tsx` | Open a case about this network or attach it to an existing case |
| `ForTenant` | `components/fraud/for-tenant.tsx` | Draws the networks, flow trace and investigations pages for the tenant chosen in the top bar, or asks for a choice |
| `FlowTracePaths` | `components/fraud/flow-trace-paths.tsx` | Path list with pattern tags, hop count, and risk score bar |

All components use `useQuery` / `useMutation` from `@aether/ui`, the `api.fraudNetworks` and `api.flowTrace` domain objects from `endpoints.ts`, and the hooks in `features/fraud/use-fraud.ts`.

---

## Delivery & Connector Pages (v9.1.0)

> **WS-1 rehome (end-user lifecycle):** the Aether tenant connector surfaces
> moved into the nested Settings shell — `ConnectorsPage` and
> `DeliveryHistoryPage` now live under
> `apps/aether-web/src/pages/settings/integrations/` (the connector manager
> renders at `/settings/integrations/connectors`, and the legacy `/integrations`
> route redirects to `/settings/integrations`). A compatibility barrel at
> `apps/aether-web/src/pages/connectors/` re-exports them so legacy importers
> keep resolving. The Settings shell itself splits the historical one-long-page
> `/settings` into a sub-nav over `/settings` (API Keys),
> `/settings/integrations`, `/settings/data-exchange`, `/settings/sdk-fleet`,
> `/settings/notifications`, `/settings/notification-preferences`, and
> `/settings/webhooks`.

### Aether (tenant) — Delivery History

**File:** `apps/aether-web/src/pages/settings/integrations/delivery-history.tsx`

`DeliveryHistoryPage` provides tenants with a paginated view of their outbound `DeliveryIntent` records and their associated per-provider jobs, attempt details, and provider receipts.

| Feature | Detail |
|---------|--------|
| Intents list | Paginated (10 per page), shows source type, channels, created timestamp, and state badge |
| State badges | PENDING / SCHEDULED / DELIVERED / FAILED mapped via `STATE_VARIANT` to success/warning/danger/default |
| Expandable jobs | Click an intent card to load `DeliveryJob` rows: provider, attempt count, external ID, created timestamp |
| Attempt detail | Expand a job row to see individual `DeliveryAttempt` records: outcome, HTTP status, latency, error message, started-at |
| Provider receipt | External ID rendered as a clickable link when `external_url` is present |
| Dead-letter message | When job state is `dead_letter`, shows "Contact support to replay" — tenants cannot self-replay |
| Empty states | Loading spinner, empty state (no records), and error state are all handled |
| API | `GET /v1/delivery/intents` → `GET /v1/delivery/jobs` → `GET /v1/delivery/jobs/{id}/attempts` + `/receipt` |

### Aether (tenant) — Connectors Page Health Labels

**File:** `apps/aether-web/src/pages/settings/integrations/connectors-page.tsx`

The `healthLabel(connector)` function maps `sync_status` + `secret_configured` to a human-readable label. **Critical invariant: never returns "Connected" when `secret_configured` is absent or false.**

| `sync_status` | `secret_configured` | Label returned |
|---------------|---------------------|----------------|
| `healthy` | `true` | Connected |
| `healthy` | falsy | Credentials Missing |
| `error` | any | Error |
| `rate_limited` | any | Rate Limited |
| `credentials_invalid` | any | Credentials Invalid |
| `credentials_missing` | any | Credentials Missing |
| `revoked` | any | Revoked |
| `permission_missing` | any | Permission Missing |
| `never_synced` | any | Never Synced |
| (other) | any | Unconfigured |

The `connectorCapabilityState` helper maps every state above onto the shared `CapabilityState` matrix, rendered via `CapabilityStateBadge` with honest tones.

### Contextual integration readiness CTAs (v0.1.0-alpha.0)

**Source:** `apps/aether-web/src/features/integrations/use-tenant-readiness.ts`,
`readiness-context.ts`, `types.ts` (additive over the R1 catalog/tenant read models)

The joined tenant-contextual readiness graph (`GET /v1/tenant/integration-readiness`)
is consumed through `useTenantIntegrationReadiness()`, a `useQuery` hook that
calls `restClient` directly rather than adding to the shared `api` endpoint map,
so the graph stays additive to the endpoint layer. `contextualReadiness(items,
dependentCategories)` reduces the wire items to two honest, page-level actions:

- `attention` — tenant integrations whose own record facts say they need
  attention (missing credential on a connected credential-bearing integration,
  failing/degraded sync, provider off-ramp); rendered with the §6 "Needs
  attention" vocabulary.
- `connect` — the first *dependent* experience category the page declares (e.g.
  a paid-search campaign depends on `advertising_campaigns`) for which the
  tenant has no engaged integration: "an integration is connected but a needed
  one is not". It is a suggestion, never a readiness claim.

Consumers (additive): the Campaign 360 header + Messages empty state
(`pages/campaigns/campaign-360-page.tsx`), the Campaign Sources empty state
(`pages/campaigns/campaign-sources-page.tsx`), and the Profile360 header
(`pages/user-profile/user-profile-page.tsx`). CTAs deep-link to
`/integrations?return=…`. A connected-but-not-capability-ready integration is
never announced as Ready, and an empty sources list with an already-engaged ad
platform reads "appears after sync" rather than "connect".

### Kyber (operator) — Delivery Operations

**File:** `apps/kyber-web/src/pages/delivery/delivery-ops.tsx`

`DeliveryOpsPage` is an operator cross-tenant delivery management surface with two tabs:

| Tab | Content |
|-----|---------|
| All Jobs | Filterable list (by tenant ID, provider/adapter type, job state); columns: job ID, tenant, provider, state badge, attempt count, created, external ID with link |
| Dead Letter | Jobs in `dead_letter` state with last error summary; "Replay" button opens a confirmation dialog before calling `POST /v1/delivery/jobs/{id}/replay` |

Pagination: 20 jobs per page with Previous/Next controls. Replay requires explicit operator confirmation via modal dialog — no action taken without approval.

The `api.delivery` namespace in `apps/aether-web/src/lib/api/endpoints.ts` and `apps/kyber-web/src/lib/api/endpoints.ts` exposes:
- `listIntents(params)` → `GET /v1/delivery/intents`
- `listJobs(params)` → `GET /v1/delivery/jobs`
- `getReceipt(jobId)` → `GET /v1/delivery/jobs/{id}/receipt`
- `listAttempts(jobId)` → `GET /v1/delivery/jobs/{id}/attempts`
- `listLinks(params)` → `GET /v1/delivery/links`

## Economic & Interoperability Intelligence Pages (v0.1.0-alpha.0)

Observation-only surfaces for the stablecoin, derivatives, and
interoperability domains. Feature-flagged-off backends return 404, which
both apps render as an honest "not enabled" empty state rather than an
error. A route a deployment does not mount at all is refused by the route
policy (403 `ROUTE_POLICY_UNKNOWN_ROUTE`); the shared REST client reports that
as a 404 `NOT_ENABLED` ("This feature is not enabled for this workspace.") so
every page shows its not-enabled state, never the raw code. The client's
envelope helper also accepts a bare record from routes that do not envelope
(the imports and automation reads) and lifts it into `{data, status, timestamp}`. Every page states its no-execution boundary in the header copy.

### Aether (tenant) — `apps/aether-web/src/pages/{stablecoins,derivatives,interop}/`

The Integrations & Connectors page groups sources by relationship (your applications, your members' accounts, your organization, imports); the group describes a source and never decides its use. `@aether/ui` `Input` and `Select` associate their visible label with the control (`htmlFor` + `useId`), so labels name their fields for assistive technology and tests.

| Route | Page |
|-------|------|
| `/stablecoins` | Assets, peg valuations with depeg badges, flow aggregates |
| `/stablecoins/:assetId` | Deployments + recent observations with finality status |
| `/derivatives` | Linked accounts, linked venue accounts (each backed by a connection and a data-rights grant), positions, P&L snapshots, reconciliation variances |
| `/derivatives/propagation` | Propagation runs over the tenant's linked members (saved runs, staleness, recompute) |
| `/derivatives/accounts/:accountId` | Orders, fills, positions for one read-only account |
| `/interoperability` | Cross-chain messages, paths, providers with honest `ImplementationStatus` |
| `/interoperability/messages/:messageId` | Lifecycle timeline, delivery attempts, asset legs |

Hooks live in `features/{stablecoins,derivatives,interop}/`; endpoint
groups in `lib/api/endpoints.ts` parse the raw `{items, count}` responses
(these backend routes do not use the APIResponse envelope). Shared
helpers (`components/domain-intelligence.tsx`) provide the
`NotEnabledOrError` state, stat tiles, and status badge variants.

### Kyber (operator) — `apps/kyber-web/src/pages/{stablecoins,derivatives,interop}/`

| Route | Page |
|-------|------|
| `/stablecoins/ops` | Registry status + seed action, finality checkpoints, reconciliation review |
| `/derivatives/ops` | Adapter fleet (honest `ImplementationStatus`), checkpoints, stream gaps, variances, conformance trigger |
| `/interoperability/ops` | Provider health, correlation health, security-policy drift, governed-scan trigger |

Gated client-side by the `kyberStablecoinOps` / `kyberDerivativesOps` /
`kyberInteropOps` feature flags (default OFF) via a shared `FlagGate`;
Zod schemas in `lib/schemas/economic-ops.ts` parse the raw admin payloads.

---

## Data Exchange Settings Section (v0.1.0-alpha.0, Aether)

The governed tenant import/export plane's Settings surface (M6). Backend routes
are flag-gated OFF by default; the section is **not** client-feature-flagged —
it is capability-gated by the backend and self-reports a not-enabled state,
consistent with the runtime data-truth contract.

**Route + placement.** `/settings/data-exchange` is a first-class
`SETTINGS_NAV` section in the nested settings shell (router.tsx lazy-loads
`SettingsPage` for it, as for the other `/settings/*` section routes). The
shell renders the section body through the `DataExchangeGate` from
`apps/aether-web/src/pages/settings/data-exchange-section.tsx` when the
resolver maps the URL to the `data-exchange` section — it is **not** mounted as
a persistent footer under every `/settings/*` tab. The gate is
capability-gated on the backend-published
`feature_flags.data_exchange_enabled`: while off it renders the not-enabled
EmptyState and never mounts the full `DataExchangeSection` (its data fetches
never fire on a disabled plane); when on it mounts the section.

**Feature module** (`apps/aether-web/src/features/data-exchange/`):
- `api.ts` — zod-typed tenant client against the frozen `/v1/data-exchange/*`
  contract: `GET /settings`, `/capabilities`, `/usage` read adapters; history
  lists for `/artifacts`, `/exports`, `/imports`, `/reports`; `POST /exports`
  and `POST /reports` creation; `GET /transfers/{artifact_id}/download-url`
  (signed object-store download). `dataExchangeSurfaceEnabled()` resolves each
  surface (imports/exports/reports/signed transfers) against the capability
  flags, failing closed when capabilities are absent. Wire transport parses the
  canonical `{ data, status, timestamp }` API envelope.
- `use-data-exchange.ts` — `useDataExchangeSettings/Capabilities/Usage/Artifacts/
  Exports/Imports/Reports`, `useDataExchangeDownloadUrl`,
  `useCreateDataExchangeExport`, `useCreateDataExchangeReport` via `@aether/ui`.
- `index.ts` — feature re-export barrel.

**Section behavior.** Reads capabilities first; while `data_exchange.enabled`
is false it renders the "Data Exchange is not enabled for this workspace"
EmptyState (never a hard error). When enabled it shows a capability-surface
badge strip (Import engine / Exports / Reports / Signed transfers), a New
export dialog (formats csv/json/ndjson/parquet with include-identifiers /
include-provenance toggles), a New report dialog (standard/compliance/
operations/full templates), and an artifact-history table (latest 25; kind,
artifact, format, status indicator, created, size) with a Download action for
terminal `available`/`committed` artifacts that resolves the signed download
URL.
Typed value tuples (`dataArtifactStatuses`, `dataExchangeDirections`,
`dataExchangeClassifications`) and the `ExportSpecContract` /
`ReportSpecContract` shapes come from `@olympuslabs/aether-shared`
(`packages/shared/data-exchange.ts`), the M0 parity twin of the backend
contracts.

### Evidence on 360 pages

Profile attribution uses explicitly eligible, deduplicated touches from
successive journey pages. The evidence inspector leaves absent actor and
conflict information unknown. Campaign overview uses its own credit breakdown.
The attribution graph needs a literal boolean opt-in. Agent continuity links
a review decision to the separate tenant-admin deployment binding workflow.
