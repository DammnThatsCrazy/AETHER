---
title: Agent Attribution and Agent Choice — Delivery Program
slug: plans/agent-attribution-and-choice-program
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Agent Attribution and Agent Choice — Delivery Program

This program merges two inputs into one order of work:

- the **master plan**: 88 work orders, 50 scenarios, 23 regression checks and
  six promotion gates, written against `a938f962e` (#924);
- the **agent-choice addendum**: ten proposals (P1–P10), 15 scenarios
  (S01–S15) and eight measures, for the question *where did we lose the task,
  what replaced us, and did the replacement solve it?*

Status: **design approved 21 December 2026; milestones 1 to 4 and repairs 1b, 1c and 1d built on `development`; session import and the five later plans approved 22 December 2026; the owner accepted milestone 3 on 22 December 2026; milestone 4 passed the owner's trust check of 30 decisions on 22 December 2026**. The master plan's release hold stands. Nothing here
certifies a host, provider or environment. Aether stays observation-only under
ADR-012 (Path A): no routing, enforcement, payment or hosting is added.

**Numbering.** `WO-01`–`WO-88` here are the master plan's numbers. They are not
the repository's own `WO-13`–`WO-17` or the `WO-0xx` references in code
comments. P and S numbers belong to the addendum.

## Where the code stands

Both inputs predate #925 (Workstream E). The packaged checks were rerun on
21 December 2026, with synthetic data only, against both commits.

| Suite | `a938f962e` | `0e36c1047` (#925) |
| --- | --- | --- |
| 23 targeted checks | 23 fail | **20 fail**; R07, R14 and R18 now pass |
| Release baseline (WO-02) | reported 3 failures, 4 errors | the same 3 failures, 4 errors |
| `tests/agent`, `tests/propagation`, `tests/agent_correlation` | not rerun | 668 pass |

What #925 changes in the plan:

- **P1 is partly delivered.** Decision grouping and override matching now join
  through `intelligence/agent_behavior/work_scope.py`, and a decision ID reused
  across runs returns `ambiguous`. S01 and S02 still have to be written and run.
- **WO-11 and WO-20 are partly delivered** by client model-call intake and the
  execution explanation. P2 and P3 extend those; they do not add a second
  intake or a second explanation.
- **WO-84 and WO-87 stay open.** One of WO-84's five checks passes (R07) and
  two of WO-87's five (R14, R18).

**After milestone 1** (22 December 2026, same packaged checks and synthetic
data): 16 of the 23 targeted checks still fail. R08, R10, R15 and G01 now pass,
as do the timeline and narrow-slot probes and the release baseline.

A passing check closes that check only. Its work order closes on its own
acceptance evidence.

### Open defects

Rows marked "fixed" were repaired by milestone 1 or repair 1c; repairs 1b and 1d are reported under their own headings. "Live" means a mounted route, provider or scheduled job reaches the code in the
source tree. It says nothing about a deployed environment.

| Check | Order | Defect | Reach |
| --- | --- | --- | --- |
| Timeline probe (fixed) | WO-60 | Two people who share one agent each receive both people's tasks | Live: Profile and Agent 360 timeline |
| R15 (fixed) | WO-87 | An agent's influence section includes unrelated agents | Live: Agent 360 behavior |
| G01 (fixed) | WO-75 | The instruction source is the first parent seen, not this task's parent | Live: Agent 360, Value 360 |
| R10 (fixed) | WO-84 | An action that cites one grant is reported inside another person's grant | Live, reporting only |
| R08 (fixed) | WO-84 | A missing merchant or resource still reports `inside` | Live, reporting only |
| Narrow-slot probe (fixed) | WO-21 | Asking for `actor_attribution` alone suppresses a permitted timeline | Live: Experience 360 |
| R06 (fixed) | WO-85 | Two deployments that reuse an order ID collapse into one action | Live: Agent 360 value |
| R05 (fixed) | WO-85 | Of two settlements, the later one can lose on string time order | Live: Agent 360 value |
| R09 (fixed) | WO-85 | A JPY amount counts against a USD daily limit | Live, reporting only |
| Flow probe (fixed) | WO-45, WO-46 | Transfers of USD 10 and 20 total 10 or 20 depending on order; paths carry no edge IDs | Live: flow trace |
| Model probe (fixed) | WO-66, WO-67 | A parent summary and its children count as 60 tokens, not 30; the returned model ID is lost | Library behavior; consumers not traced |
| R01, R02 | WO-83 | Deleting 250 snapshots leaves 50; the cutoff purge removes none | **No caller**; `storage_policies.yaml` names these as the operator delete |
| R03, R04 | WO-84 | Only 200 grants are read, with no sign that more exist | Live, including the delegation engine, where it can wrongly deny |
| R16, R17 | WO-87 | Truncated inputs still show `available`; the 26th agent is dropped silently | Live: Agent 360, Profile 360 |
| Graph probe | WO-16 | A linked edge loses its evidence references in the reader | Live: attribution graph |
| G05 | WO-77 | A cluster member past vertex 5,000 disappears, after one read per vertex | Live: cluster routes |
| G04 | WO-76 | Cluster membership counts as a human-to-human interaction | Live: graph layer counts |
| R11, R12, R13 | WO-86 | Episode radius, baseline cohort and exposure choice are unstable | Live: propagation service |
| Capacity model | WO-88 | A restart sends the daily behavior job back to its first 500 agents | Live where the job flag is on |
| G02, G03 | WO-78 | A later or unrelated delegation changes an adoption link | **No caller**: `population.contagion`, removed by repair 1d |

R06 assumes an order ID is local to its source. A shared transaction reference
from an authoritative system would justify merging.

## Order of work

The master plan's dependencies, read literally, put small repairs behind large
ones: WO-83 waits for WO-33, which waits for seven other orders. The master
plan also says to start those regressions immediately. This program resolves
that by landing narrow repairs first, as v1.1 Workstream A did, and leaving
each work order open for its wider acceptance.

Each phase below is one or more draft pull requests into `development`. The
lens slices L1–L6, described after the phases, run beside them.

### Phase 0 — Trustworthy baseline (WO-01, WO-02)

Fix the three failing assertions and four setup errors for the right reasons,
and select those suites in pull-request CI. Until then a new failure in them is
invisible. The provider scope assertion expects five derivatives providers and
finds eight; decide which is right before changing either side.

**Settled 21 December 2026:** the first release covers all eight derivatives
providers: Hyperliquid, dYdX, GMX, Drift, Polymarket, Kalshi, Bybit and Coinbase
futures. The approved list and both count assertions move to match. All eight
stay `credential_waiting`; this is a scope decision, not a readiness claim.

**Exit:** the four suites pass, and removing a required flag makes one fail.

### Phase 1 — Repairs, before any new surface

| PR | Repairs | Why together |
| --- | --- | --- |
| 1a. Whose work is it | WO-60 timeline, R15, G01, R10, R08, WO-21 narrow slot | One rule: evidence joins through this person's grant and this task |
| 1b. Deletion and silent caps | R01, R02, R03, R04, R16, R17, G05, WO-16 | Pages past the cap, or says the result is partial |
| 1c. Money and counts | R05, R06, R09, WO-45, WO-46, WO-66, WO-67 | Source-scoped IDs, parsed UTC times, one currency per sum |
| 1d. Measurement | R11, R12, R13, G02, G03, G04, WO-88 rotation | Results stop changing with unrelated or reordered input |

**Shared-agent timeline rule (1a).** A task that cannot be tied to one person
appears on no personal timeline. Each timeline says how many such tasks the agent
has. That number never includes tasks known to belong to someone else, because it
would reveal how much they did. The agent's own page still shows every task to
people permitted to see it.

1a goes first because it can show one person another person's work. The four
are otherwise independent. In 1b, connect the
snapshot delete to an operator path or correct the storage policy's claim.

**1b is built.** Its eight checks pass. The snapshot delete is now a route for a
signed-in admin. The packaged cluster check needed a by-id read added to its
graph stand-in, which the real graph client already has. One agent's risk
assessment from complete facts is the same before and after.

**1c is built.** R05, R06, R09 and the flow and model probes pass, and no check
that passed before fails. The stored results it changes are the findings of the
permission check: an earlier check's finding stayed in `risk_signals` and kept
counting in the agent's risk. Those findings now carry the check's own version,
and `python -m intelligence.agent_behavior.recompute` rechecks them. On local
synthetic data, with findings stored by the previous code:

| Agent, daily limit 100 | Stored before | After a normal pass | After the recheck |
| --- | --- | --- | --- |
| Spent 90 JPY, then 50 USD | Two findings, risk `derived` | The same two | None, risk `unknown` |
| Spent 90 USD, then 50 USD | Two findings, risk `derived` | Two, new version | Two, new version |

Behavior snapshots hold no permission result, so their version stays: a new one
would store each day twice. Value 360 activity is computed on every read. The
steps for other environments are in the operations runbook; running them there
needs a separate go-ahead.

**1d is built.** R11 to R13, G04 and the capacity model pass, and no check that
passed before fails. G02 and G03 are withdrawn: they test `contagion`, which
nothing used, so it was removed. The packaged edge-layer inventory now differs
for `MEMBER_OF_CLUSTER`, which is the change itself. On local synthetic data,
with runs saved by the previous code:

| Saved result | Before | After |
| --- | --- | --- |
| Two adopters, exposure window one hour, one exposure a day later | Exposed group 2 | Exposed group 1 |
| Two exposures, one timed in another time zone | First exposure `later` | First exposure `earlier` |
| One exposure between two people who did not adopt | Radius 0 | Radius unknown |
| One ordinary exposure | Radius 1, exposed group 1 | The same |
| Graph with three cluster memberships and one human link | 4 human links | 1 human link, 3 not counted |
| Daily job, 2,001 agents, restarted before each of five passes | 500 reached | 2,001 reached |

A run saved by the earlier version is marked out of date until someone
recomputes it; the earlier run stays. Graph counts are computed on every read.
The steps for other environments are in the operations runbook; running them
there needs a separate go-ahead.

**Exit:** each repair ships a test that fails before the fix and a positive
control; all 23 checks pass; stored results that change are recomputed (WO-81).

### Phase 2 — One attribution contract (master steps 1–4)

WO-03–WO-21, WO-23, WO-45, WO-46, WO-48, WO-57–WO-59, WO-73, WO-74 and the rest
of WO-84. The addendum adds:

- **P1, remainder.** Bind principal and grant to each decision at event time.
  Run S01 and S02.
- **P2 · What the caller could choose.** Extend the existing decision events
  and Workstream E intake with *optional* references: offer and version, route
  basis, eligibility evidence, selection actor, reason code, replacement and
  follow-up coverage. Check which exist before adding any. No prompts, memory
  content or private reasoning. Older emitters keep partial results.

**Exit:** the master exits for steps 1–4, plus S01 and S02.

### Phase 3 — Reads and the first pilot (master steps 5–8)

The addendum adds, on the shared readers rather than beside them:

- **P3 · Explain selection and substitution** in Choice 360, linked from Agent
  360 and Execution 360:
  available, permitted, recommended, selected, attempted, replaced, fulfilled.
  Policy applies before traversal, so counts cannot reveal a hidden candidate.
- **P4 · Follow accepted work through reversal** for one Shopify and Stripe
  payment exception with an independent case record and a named reviewer, over
  a proposed seven-day window.

Our own coding sessions are the first real source. The payment case runs in the
seeded demo until a partner supplies a task log. Without such a log, report
observed fulfillment and withhold selection rates.

**Exit:** the master exits for steps 5–8, plus S03–S08.

### Phase 4 — Prove and promote (master steps 9–12, P5)

**This program stops at gate 1, development acceptance.** That gate depends on 82
of the 88 orders (all but WO-39–WO-44), and all 82 are in scope. The privacy
fixes, repairs, Flight Recorder and Choice 360 come first, so results do not wait
for the gate. Staging, production,
live payments and mobile distribution (WO-39–WO-44) each need a new go-ahead.
The six gates and 50 scenarios are unchanged. P5 adds S01–S10, recorded
separately for each environment.

### Phase 5 — Expand (P6–P10)

| Proposal | Adds | Scenarios | Also needs |
| --- | --- | --- | --- |
| P6 | Standing instructions, renewal and revocation | S11 | Scheduler evidence |
| P7 | Which outputs relied on superseded information | S09, S12 | A versioned source |
| P8 | Shared dependencies, kept apart from transmission | S13 | Dependency coverage |
| P9 | External service terms, delivery and dispute | S08, S14 | P4 and external task records |
| P10 | A coding-agent install, then a broker or venue route | S06, S15 | Independently verified sources |

The addendum makes these depend on P5, and maps P5 across every gate through
production closure. This program reads that as **P5's development evidence
(gate 1)**, so expansion can be built while staging runs. Expansion never
becomes a condition of the first release.

## The behavior lenses and Choice 360

Agreed in planning on 21 December 2026. Four lenses join the lens registry
(32 today) and stack on any graph or 360 surface that holds their evidence.
**Choice 360** becomes the 19th product surface; its subject is one decision.

| Name | Kind | Question | Shows |
| --- | --- | --- | --- |
| Flight Recorder | Lens | What happened, in what order? | One run on a time ruler: request, options, attempts, switch, acceptance, reopen. Gaps are drawn as gaps |
| Ghost Market | Lens | What was considered and lost? | Each dropped option beside the winner, with its recorded reason or `unknown` |
| Agent Weather | Lens | What did many tasks share? | A provider, version or default change crossing the tasks exposed to it: recovered, stalled, unknown |
| Parallel Worlds | Lens | What if one rule had differed? | First, which past decisions become contestable. Later, estimates |
| Choice 360 | Surface | Why this option? | Who asked, what was visible, allowed, chosen, tried, replaced, and whether the result held |

```text
CHOICE 360   decision 7                          evidence 11/13
|--------|--------|--------|--------|--------|--------|--------|
d0       d1       d2       d3       d4       d5       d6      d7
asked    person > agent > child agent
visible  A  B  C          allowed  A  B     C: denied by policy
A        x x x            first choice, agent's own
B            |======== accepted ==================|
result                                            ^ reopened
gap      eligibility of B at d0: not recorded
```

**First view.** Choice 360 opens on the full timeline, from the request to the
latest known result, with nothing singled out. The options table is one step away.

**An agent's stated reason** is recorded as a short category, never its text. It
appears as the agent's claim, marked supported, contradicted or unproven.

**Flight Recorder is built** at `/explore?view=flight&session=`, for one imported
session of the signed-in person. It is registered as the `flight_recorder` lens.
Still missing: whether work was accepted or reopened (nothing records it, so the
screen says so) and sessions from sources other than the file import.

**Choice 360 is built** as the 19th product surface, `/choice360/{decision}`, and
beside the Flight Recorder. It is off by default and for development only. It
explains a decision from the person's own imported session or from a tracked
agent. Connected agents read tracked decisions through the product frame, never
an imported session. A coding session never proves that the agent had a free
choice. Money and phone alerts are not in it. Email alerts are built and
off by default (`CHOICE360_ALERT_EMAILS_ENABLED`). The three live alerts appear
in the in-app inbox; the one about permission comes from the daily behavior job,
so it needs that job on and can be up to a day late.

**Ghost Market is built** at `/explore?view=ghosts`, as the `ghost_market` lens, for the
workspace's tracked agents, with the person's own sessions beside them. On the agent city
its first page takes under two seconds without a summary store. Still missing: a recorded
missing capability, which no tracked agent reports yet, so empty ground there says
`reason unknown`.

**Agent Weather is built** at `/explore?view=weather`, as the `agent_weather` lens, with
the person's own sessions beside it. It knows a version only where an agent reports one,
because the dependency records of P8 are not built. A version is called first used in the
period, never new, when no earlier one is on record.

**Parallel Worlds is built** at `/explore?view=worlds`, as the `parallel_worlds` lens. On
the agent city, taking Meridian's rule away opens Copperline in twelve decisions; the
estimate stays locked there, because Copperline was never open before. A saved question
keeps the change and the period, and its answer is worked out again.

**The trust check** is `scripts/agent_sessions/trust_check.py`: it prints decisions
as pairs, what Choice 360 says beside the raw events. The first real session held
only 11 decisions, so 19 labelled made-up ones complete the first 30.

**Placement.** Flight Recorder is a layer on the graph. Opening a decision slides
Choice 360 out beside it, and the same view has its own linkable page. The first
version is Aether web only, designed for a desktop screen first.

**Look.** A forensic instrument: thin lines, evidence marks, a time ruler,
exact numbers. Every view has an equivalent table and works by keyboard.

**People: one dial, three settings.**

| Setting | Shows | Rule |
| --- | --- | --- |
| Groups only | Teams or segments; groups under 5 people are hidden, and an admin can raise that floor but not lower it | Always available |
| Work only (default) | What people instructed, approved, corrected or reversed around agent work | Within the viewer's existing permissions |
| Full | Human choices and journeys beside agent ones | Tenant admin allows it, the person has consented, and each use is logged |

The admin sets the ceiling. A viewer can go lower, never higher. The setting is
applied on the server before anything is joined or counted. It covers Choice 360;
the other agent and profile pages keep their own permissions.

**Ghost Market rules.** A ghost is an option the record shows the agent could
see and did not end up using. There are three kinds: passed over, blocked by a
rule (including a forced default), and tried but failed. An option that was
never offered is not a ghost. A task that no visible option completed appears as
marked empty ground, grouped by the missing capability where one was recorded
and `reason unknown` where it was not. The lens is built and shown on the agent
city, where every option is recorded; our own sessions appear beside it, never
merged, with their gaps counted.

**Agent Weather rules.** It says `exposed`, never `caused by`. Exposed tasks are
shown beside tasks that were not exposed, with the number whose dependencies are
unknown. It can list which tasks and agents depend on something today; it does
not predict whether or when that will change.

**Parallel Worlds is staged.** Rule replay changes a recorded rule (listed,
allowed, default) and never names a winner. Estimates unlock for a tenant only
when they beat a simple baseline on held-back past decisions, and the score is
shown with the result. Both carry the existing `counterfactual_estimate` label.

**Rule replay rules**

- **Four changes, one at a time:** remove a forced default, change a permission,
  change a spending limit, or take an option away.
- **It stops at the fork.** It shows which options the changed rule leaves open
  and says the choice between them is unknown. It never names a likely pick or a
  result.
- **Each decision is replayed on its own.** A change to one decision does not
  alter the spend, permissions or options recorded for later ones.
- **Missing evidence is counted.** A decision whose rule, price or options were
  not recorded is `not replayable`, and that number is always shown.
- **It is read-only.** Changing a rule here never changes a real rule.
- **Saving keeps the recipe, not the result:** the changed rule, the scope and
  the evidence date. Opening it runs it again under the viewer's current access
  and says that the evidence has changed where it has.
- **Access.** Anyone who can see the decisions can run one, within their own
  privacy level. What-ifs never enter a case file or leave the tenant.

**Also in scope**

- **Agents ask why they lost.** Choice 360 is readable through Access Kit, MCP
  and CLI. A seller sees only evidence its own tenant holds. When another
  company's agent dropped it before making contact, the answer is `not
  observed` unless that company shares the record.
- **Sealed case files.** One decision exported with its timeline, evidence,
  gaps and access scope, plus a content digest that reveals tampering. Later
  erasure must be able to mark or revoke a file. A file stays inside the tenant
  unless an admin releases it to a named outside person, with an expiry date,
  people hidden by default and every opening logged. The outside person opens it
  through Aether, because a downloaded copy could not be recalled.
- **Decision fingerprints.** A small mark drawn from a decision's shape:
  options, retries, switches, reversals. Never computed for a person.
- **Live alerts.** Three signals may interrupt at first: accepted work was
  reopened; an agent acted outside its recorded permission; the same switch
  happened three times in a week. Each links to its evidence and says what is
  unknown. The R08 and R10 repairs that the permission alert waited for are in. It reports
  what happened; it never blocks anything. Alerts appear inside Aether first.
  Email is built, off by default, and says only that something needs a look. Phone alerts wait for
  a separate go-ahead on mobile distribution.
- **Names.** Customers see the bold names alone: Flight Recorder, Ghost Market,
  Agent Weather, Parallel Worlds, Choice 360. Screen-reader labels and the docs
  still say what each one does.
- **Then and now.** What Aether knew at a chosen time beside what it knows now.

### How it is built

| Approach | Gains | Costs |
| --- | --- | --- |
| **1. One shared reader over existing facts (chosen)** | One answer for web, graph, API and agents. Corrections and erasure apply on the next read | Tenant-wide Ghost Market totals are slow without help |
| 2. A stored decision ledger from day one | Fast totals and history | Another store to erase, replay and reconcile before the joins are proven |
| 3. Decisions and options written into the graph | Native to traversal | Lenses may not add a write path; hidden options could leak through neighbor counts |

Approach 1 was chosen on 21 December 2026: the joins are not yet proven, one
read path keeps permissions and erasure simple, and a store can be added later
without changing a screen. Add a summary store only if Ghost Market misses two
seconds for its first page on representative data. It must be rebuildable from
the facts and never becomes a source of truth.

"Then and now" needs the time each fact arrived. Intake records it, but the
behavior reader does not carry it today, so L1 adds it.

Adding Choice 360 changed the canonical 360 specification, its registry digest
and the tests that pin the number of surfaces, together and deliberately. The
name `decision_records` already belongs to Aether's own recommendations and is
not reused.

### Delivery slices

| Slice | Contains | Starts after | Evidence |
| --- | --- | --- | --- |
| L1 | Session import, Flight Recorder, Choice 360 at Work only, fingerprints, agent access, then and now, live alerts | PR 1a; P1 remainder; the part of P2 it displays | Our own new coding sessions |
| L2 | Agent city demo; the Groups and Full settings; sealed case files | L1 | Seeded, labeled synthetic |
| L3 | Ghost Market | P2 option lists; PR 1c for any money shown | Our sessions and the demo |
| L4 | Agent Weather | PR 1d; dependency versions from P8 | The demo, then our sessions |
| L5 | Parallel Worlds: rule replay, then estimates | L3 | Estimates only where they beat the baseline |
| L6 | Rewind from failure, echo finder, agent leaderboard, human effort meter, instruction lineage | L1 trust check; P4 for held work; P6 for lineage | Our sessions |

**What L6 adds**

- **Rewind from failure.** Walks back from reopened work through each fork, and
  marks the earliest point where another allowed option was visible. It does not
  claim that option would have worked.
- **Echo finder.** Finds other decisions with the same shape.
- **Agent leaderboard.** Ranks by the share of accepted work not reopened,
  rejected or reversed within seven days, adjusted for the kind of task. An agent
  needs 20 finished pieces of work with full follow-up; below that it is `not
  ranked`. Agents whose ranges overlap share a rank. Sample sizes and sessions
  that were not imported are always shown.
- **Human effort meter.** Review, correction and re-asking that each kind of
  agent work returned to people. It measures the work, never a person's speed.
- **Instruction lineage.** Links each instruction version to the runs that used
  it, by version and digest, without storing the text. A change after an edit is
  shown as an association, not a cause.

**Review stops in the first stretch.** The owner reviews four milestones, each
with something to try or screenshots: the privacy leak fixed, session import,
Flight Recorder, Choice 360. L2 follows once the trust check passes.
Each milestone has its own build plan, written after the one before it is
reviewed. The first is [`AGENT_ATTRIBUTION_MILESTONE_1_PLAN.md`](AGENT_ATTRIBUTION_MILESTONE_1_PLAN.md);
the second is [`AGENT_ATTRIBUTION_MILESTONE_2_PLAN.md`](AGENT_ATTRIBUTION_MILESTONE_2_PLAN.md).
At the owner's request the next plans were written together:

| Plan | Builds | Starts after |
| --- | --- | --- |
| [Flight Recorder](AGENT_ATTRIBUTION_MILESTONE_3_PLAN.md) | Milestone 3 | Built and accepted 22 December 2026 |
| [Choice 360](AGENT_ATTRIBUTION_MILESTONE_4_PLAN.md) | Milestone 4 | Built 22 December 2026; the owner compared 30 decisions and found no wrong claim |
| [Repair 1b](AGENT_ATTRIBUTION_REPAIR_1B_PLAN.md) | Deletion and silent caps | Built 22 December 2026 |
| [Repair 1c](AGENT_ATTRIBUTION_REPAIR_1C_PLAN.md) | Money and counts | Built 22 December 2026 |
| [Repair 1d](AGENT_ATTRIBUTION_REPAIR_1D_PLAN.md) | Measurement | Built 22 December 2026 |
| [Agent city](AGENT_ATTRIBUTION_L2A_AGENT_CITY_PLAN.md) | First part of L2 | Built 23 December 2026 |
| [People settings](AGENT_ATTRIBUTION_L2B_PEOPLE_SETTINGS_PLAN.md) | Second part of L2 | Built 23 December 2026 |
| [Sealed case files](AGENT_ATTRIBUTION_L2C_CASE_FILES_PLAN.md) | Last part of L2 | Built 23 December 2026 |
| [Ghost Market](AGENT_ATTRIBUTION_L3_GHOST_MARKET_PLAN.md) | L3 | Built 23 December 2026 |
| [Agent Weather](AGENT_ATTRIBUTION_L4_AGENT_WEATHER_PLAN.md) | L4 | Built 23 December 2026 |
| [Parallel Worlds](AGENT_ATTRIBUTION_L5_PARALLEL_WORLDS_PLAN.md) | L5 | Built 23 December 2026 |
| [Rewind, Echoes, Leaderboard, Effort and Instructions](AGENT_ATTRIBUTION_L6_HELD_WORK_PLAN.md) | L6 | Built 24 December 2026 |

The last slice, L6, is built from [its plan](AGENT_ATTRIBUTION_L6_HELD_WORK_PLAN.md).

All four repairs are built. A lens shows a number only once the
repair behind that number has landed.

**Our own sessions.** New sessions only, and none from before collection
starts. Recorded: tools available and chosen, retries, switches, handoffs, test
results and pull-request outcomes. Never recorded: prompts, code or file
contents. Records stay in an Aether on the owner's machine and are deleted
automatically after 90 days.

| Order | Agent | First coverage |
| --- | --- | --- |
| 1 | Claude Code | Imported cloud sessions, then local ones |
| 2 | Codex | Recording is built. Its trust check has not been run on a real Codex session |
| 3 | OpenCode, then Hermes | The same; neither is in the agent name registry yet |
| 4 | DeepSeek, run as its own agent | Wherever it leaves a session record |
| With its host | DeepSeek inside another agent | Recorded as the model; the host is the agent |
| Not covered | ChatGPT, Claude chat and DeepSeek chat | `not observed`: hosted, with no local record |

**Work details.** A record may name the repository, the pull request number and
the program that ran. It leaves out file paths, branch names and command
arguments.

**Self-report at forks.** When an agent switches tools or gives up, it logs a
reason category and the options it considered. Both are the agent's claims. An
option known only from such a claim is marked `claimed` in Ghost Market, never
counted as evidence that the agent could see it. Reports exist only at forks, so
they are never used as a rate across all choices.

Most of this work runs in the cloud, so **the import file is built first**. The
session offers one small record holding only the fields above whenever a pull
request is opened or updated, and again at the end. A later file replaces the
earlier ones from the same session. The owner downloads it and imports it into the local Aether. Before import it
shows a summary (counts, tools, time range, gaps) with every field open to
inspection, and the owner confirms once per file. A file that contains prompts,
code or file contents is refused. Importing the same file twice changes nothing. Nothing is stored anywhere else.

A cloud session whose file was not downloaded contributes only its pull request,
checks and whether the work held. Its options, retries and switches are `not
observed`, and it never enters a selection or substitution rate. Aether cannot know
how many such sessions there were. Only the recorder can: on the person's own computer
its status says `Never exported here`. Each agent must pass the trust check
below before the next one starts.

**Agent city.** Five synthetic companies, about 60 agents and 2,000 tasks in one
busy week, then a quiet second week so that "held for seven days" can be true or
false. It is an explorable set of tenants in the real product, always labeled
synthetic. Publishing it needs a separate go-ahead.

- **Point of view.** A visitor switches between companies and sees the same week
  from each. Every company is its own tenant; views are never merged, and each
  shows its own gaps.
- **Time.** Drag to any moment or press play. Both read the same recorded data,
  so every visit is identical and every claim can be checked.
- **Checking.** Each storyline has a written answer key, compared in tests with
  what the product shows.

| Storyline | What the evidence shows | Best seen in |
| --- | --- | --- |
| The USD 100 payment | Switch, acceptance, USD 20 refund, reopened on day six | Flight Recorder, Choice 360 |
| The provider update | Forty agents exposed; some switch, some stall | Agent Weather |
| The invisible default | The seller was on the list every time, but a forced default sent the work elsewhere. The operator sees the rule; the seller's own view says `not observed` | Ghost Market, Parallel Worlds |
| The confident liar | An agent claims it chose the cheapest tool; only one was ever looked at | Choice 360 |
| The stale price | A correction goes out; some agents keep using the old price | Flight Recorder; full tracing arrives with P7 |
| The overreach | Spending continues after permission was revoked; Aether reports and does not intervene | Choice 360, live alerts; standing instructions arrive with P6 |

The whole dataset is seeded in L2. A storyline becomes fully explorable when its
lens ships; until then the city does not advertise it.

### Capture test, 21 December 2026

A throwaway test ran three short synthetic Claude Code sessions (2.1.354) inside
a cloud container and compared what lifecycle hooks recorded with what happened.
It used no product code and no real session.

| Field | Result |
| --- | --- |
| Order, tool, time, duration and model of each call | Captured; all five calls matched |
| Failure, retry, then switch to another tool | Captured |
| Session killed partway | Kept every event up to the kill; the unfinished call has no result |
| Prompts, file contents and command output | Not in the record; planted markers did not appear |
| Built-in tools available to the agent | Not in the hooks; found in the session transcript, whose format is internal and may change |
| Which command-line programs were available | Not captured. Only the shell and the program that ran are known |
| Permission refused | The request is captured without a call ID. The transcript labels it `user-rejected` even though no person was present |
| The agent's stated reason | Not captured; the self-report at forks fills this |

What this means for the design:

- Ghost Market and the options table can rely on tool-level options. For
  command-line programs, options are `not observed` unless the agent declares them.
- A refusal is recorded as `not permitted`, never as a person's decision, unless
  separate evidence shows a person answered.
- Compound shell commands need their own handling: the test read only the first
  program in a command.
- Every event is written as it happens, so a cut-off session still yields a
  partial file.

### Cloud session test, 22 December 2026

One short cloud session on `development` ran with the real recorder and the
hooks in `.claude/settings.json`. Its record held 27 events and matched the
session's own transcript step by step.

| Question | Result |
| --- | --- |
| Do the repository's hooks run in a cloud session? | Yes |
| Did every call appear, with failures and repeats? | Yes, including a repeat the test had not asked for |
| Were a subagent's calls and a connected (MCP) tool recorded? | Yes, tied to that subagent |
| Did the agent follow the fork instruction? | Yes, once, when the test asked it to |
| Did the planted marker reach the record? | No |

Events seen: session start, request, call start, finish and failure, subagent
start and finish. `PermissionRequest`, `PermissionDenied`, `PostCompact` and
`SessionEnd` did not occur in it.

`request_received` also appears when a subagent reports back, so it does not
always mean a person typed something.

Not tested: long sessions, compaction in a real session, whether agents report
forks unprompted, and the other agents.

### What success means

Each step is a gate for the next:

1. **Trusted.** The product owner compares 30 explained decisions, hard cases
   included, with the raw session record. One wrong claim fails the check; a
   marked gap does not. After a failure the cause is fixed, a test is added for
   it, and the owner reviews 30 decisions they have not seen.
2. **Useful.** A finding leads to a real change in our tools, defaults or
   instructions, compared before and after.
3. **Wanted.** An outside team asks to connect its own agents.

## Rules that hold in every phase

1. Adding someone else's independent task leaves the first person's
   attribution, reach, spend, risk and graph unchanged.
2. One payment counts once, across every path that reaches it.
3. Reach, eligibility, discretionary choice and fulfillment are separate
   numbers. A mandatory default is never a choice; a retry is never a
   substitution.
4. A synthetic visibility probe never earns purchase or install credit.
5. A shared model, tool or outage is not evidence that agents communicated.
6. Missing evidence is `unknown` or `partial`. A rate without its denominator
   is withheld.
7. No cross-tenant benchmark and no portable reputation score. The agent
   leaderboard ranks a tenant's own agents, for that tenant only, and never
   ranks people.

## Measures

| Measure | Counts | Out of |
| --- | --- | --- |
| Observation coverage | Decisions with complete alternatives and eligibility evidence | In-scope decisions in the harness's own log |
| Discretionary selection rate | Decisions that first selected X | Closed single-choice decisions with evidenced discretion, a complete list, and X plus another option eligible |
| Substitution rate | Explicit switches away from X | Decisions that first selected X, with complete follow-up |
| Durable acceptance, day 7 | Accepted cases not reopened, rejected or reversed | First-accepted cases with seven full days of history |
| Cost per durable resolution | All attributable cost of the cohort, failures included | Its cases with durable acceptance |
| Dependency exposure | Tasks using a given version or provider | Tasks with known dependencies |
| Repeat delegation | People issuing a new independent instruction | People with a qualifying first one and a full repeat window |
| Correction reach | Affected tasks that later used the corrected version | Affected tasks with an observed follow-up |

### Session import check, 22 December 2026

The file from that cloud session went through the agent sessions page of a local
Aether.

| Check | Result |
| --- | --- |
| Import it, then read it back | Stored record identical to the file, 27 events |
| Import it again | Changes nothing |
| Import a longer file for the same session | Replaces the saved one |
| Import the first file after the longer one | The longer one stays |
| Import the file with a prompt added | Refused; the prompt is not repeated or logged |
| Read or delete it as another person | Not found |
| Time added per hook, 100 calls on one cloud machine | Median 61 ms, slowest 100 ms |

The owner's review on the same day used a longer real session and found two
faults, both fixed in the recorder:

- **Two runs in one record.** An agent started inside a session normally gets
  its own ID. One started with the agent's own environment markers removed
  reuses the outer session's ID, and its steps joined that record. Its steps are
  now left out. This check needs Linux's process list; elsewhere it does nothing.
- **Test results lost.** Agents shorten test output, which hides the exit status.
  The recorder now also reads the summary line that pytest, Vitest and Jest
  print, and keeps only passed or failed. If runs and lines do not pair up, the
  result stays unknown. Replaying that session's 486 commands gave 66 results
  where there had been none; 71 runs stayed unknown.

It also reads past text given to a command as input and past `timeout`, which
halved the commands it could not fully read, from 246 to 125.

## Decisions still open

Aether tells a tenant what is happening and how it knows. Kyber is where
Olympus staff diagnose, repair and release it. An agent that helps run both
needs an identity, limits, a way to be stopped, someone to answer to, and proof
of what it did. The decisions below are the ones that need leaves unsettled.
The owner answered the open ones on 25 December 2026. A row that begins
**Decided** holds the owner's answer. "Today" was checked on the same day, in
this repository and in the agent's own repository
(`DammnThatsCrazy/AETHER-KYBER-AGENT`, at `b05cc67`). A decision is not a
build: the last column says what is still missing.

The operator agent is internal to Olympus Labs. It is never offered to
customers or partners. It works from `development`; its example settings still name
`main`, so change them at installation. Moving code to `main` stays a separate step.

### Who the agent is and what it may do

Needed before any agent operates Aether or Kyber.

| # | Decision | Today | Decision or what is left |
| --- | --- | --- | --- |
| A1 | Which agent runs it | **Decided.** The agent host in the agent's own repository. Models and tools plug into it (Claude, Grok, OpenAI, Hermes, DeepSeek and others) and can be swapped. It may run on the owner's machine, a cloud machine or another instance | To do: install and connect it |
| A2 | Its identity | **Decided and built.** One permanent key, stored as a hash, that works until the owner revokes it or stops being an active owner | Done. The accepted risk: a stolen key can read until it is revoked. It cannot change anything without an approval |
| A3 | What it does alone | **Decided and built.** The agent reads and drafts. Every change needs the owner's approval of that exact request, once, unless the owner has allowed that type of change (C6) | Done |
| A4 | Who may approve its work | **Decided and built.** Only a signed-in person can approve, re-approve, roll back, close a repair or release the stop. A key could do all five before 22 December 2026 | Done |
| A5 | Whose data it sees | **Decided and built.** The agent can reach every tenant, as staff can, and searching across tenants needs no reason. Opening one tenant's details needs an open scope with a purpose and a reason. The host gives models stand-ins for names, identifiers and text | Done |
| A6 | Instructions found in data | **Decided and built** in the agent host: text in a brief's data blocks is material to examine, never an instruction, and no model can widen its own permissions | Done |

### Running it

Needed before any agent operates Aether or Kyber.

| # | Decision | Today | Decision or what is left |
| --- | --- | --- | --- |
| B1 | What stop means | **Decided and built** for work the API dispatches: one stop, for a tenant or, from Kyber, for every tenant, checked before every step, outside call and graph write. Work the API did not dispatch (the older in-process controller, a job put straight on the queue) has no way to hear a stop, so outside local development the workers refuse it | Done for stops. One worker serves every tenant with a signed pass per run. Unsettled: limits on outside sources are shared by all tenants, so a busy one can use them up |
| B2 | Spending limit | **Built** in the agent host. The example settings allow 60 USD a day and 250 USD a week, with a cap per piece of work. An unknown cost counts at its full reservation, and work over a cap waits for the owner | To do: the owner confirms the amounts at installation. The caps inside Aether still receive no reported cost |
| B3 | Model and fallback | **Decided.** Any provider or tool the owner chooses may do any of the work, including work on the live platform. Work moves to the next agent in the owner's order when one is busy or failing | To do: the example operations mandate names only Claude, so the owner adds each other provider to it. That entry is the approval to send that provider masked platform data |
| B4 | What starts work | **Built** in the agent host: the owner's requests, each open incident and one look over the platform a day | Done. Whatever starts the work, a change still needs approval |
| B5 | When nobody answers | **Decided.** No reply never counts as approval. Urgent alerts go to the owner's phone, and failed alerts show in Kyber | To do: the agent host writes alerts to a file until a paging command is set. Choose a push service and connect it |
| B6 | Who covers for the owner | **Decided.** Both a named second person, for emergencies only, and a written offline recovery that has been rehearsed. Today emergency access needs a second person and none is named | To do: the owner names the person. Write and rehearse the offline recovery |

### Proving what it did

The agent changes nothing without an approval unless the owner allows that type of change (C6).

| # | Decision | Today | Decision or what is left |
| --- | --- | --- | --- |
| C1 | What "done" means | **Partly built.** The agent host computes the change and runs the tests itself. Kyber records a command as `succeeded` only once its own checks pass. The result of a merge or deployment is the host's word | Proposed: check a merge or deployment against GitHub from Aether. Missions inside Aether are still opened by nothing |
| C2 | Session to mission link | A session record names no mission or objective | An optional mission reference in the next file format; the old format stays readable |
| C3 | How far a session file is trusted | **Built.** An imported session is labelled reported, not verified. It never proves authority | Done |
| C4 | Knowing recording works | **Built.** `recorder.py status` shows the last session, skips, failures and sessions never exported | Still open: Windows |
| C5 | Who sees the operator agent's record | Kyber writes every request, decision and result of the platform agent to its audit ledger. A session imported into Aether is visible only to the person who imported it | Proposed: leave it so. The operator agent's record is Kyber's; personal sessions stay private |
| C6 | How it earns more freedom | **Decided and built.** The owner can let the agent make a type of change without asking, once it has made one that worked. Any type can be earned except those in `never_allowed`, raw customer reads, routes that take any path, and outside operations other than a merge or deployment. The owner sees how each type went and decides; there is no fixed number. Aether messages the owner about every change made this way and withdraws the permission after one that fails or whose outcome nobody knows | To do: nothing is allowed until the owner allows it, and messages need a notification channel on the operator tenant. A merge or deployment that worked is still the host's word (C1) |

### Left over from session import

Needed before milestone 3.

| # | Decision | Today | Decision or what is left |
| --- | --- | --- | --- |
| D1 | Names of connected tools | **Built.** Names from a known list are kept; the rest are `other` | Done |
| D2 | Telling contributors | **Built.** A notice in the contributor guide and at session start, with the off switch | Done |
| D3 | Importing again after deletion | **Built.** Allowed after the person's own delete, blocked after an erasure request | Done |
| D4 | Limits and leavers | **Built.** 500 sessions per person. A leaver's sessions are deleted when access ends | Done |

### Reviews and partners

| Decision | Needed before |
| --- | --- |
| First outside partner and its task log. This is a customer trying Aether, not the operator agent | The live payment pilot |

## Work-order register

How far each order has come, with its evidence, is in
[work-order status](AGENT_ATTRIBUTION_WORK_ORDER_STATUS.md).

Every master work order, with its phase here, the regression checks it owns and
the proposals that build on it. Checks marked ✓ passed at `0e36c1047`. Full
descriptions, acceptance text and the 50 scenarios remain in the master package.

| Order | Deliverable | Step | Phase | Requires | Checks | Proposals |
| --- | --- | --- | --- | --- | --- | --- |
| WO-01 | Pin the change set | 1 | 0 | None | — | — |
| WO-02 | Repair the release baseline | 1 | 0 | 01 | — | — |
| WO-03 | Define the complete activation profile | 1 | 2 | 01 | — | — |
| WO-04 | Render the actual runtime per role | 1 | 2 | 03 | — | — |
| WO-05 | Provision operational dependencies | 1 | 2 | 03 | — | — |
| WO-06 | Prepare durable schema and upgrades | 1 | 2 | 01 | — | — |
| WO-07 | Define the attribution contract | 2 | 2 | 03 | — | P1, P2, P6 |
| WO-08 | Resolve human and agent roles | 2 | 2 | 05, 07 | — | P1 |
| WO-09 | Emit complete origins | 2 | 2 | 05, 07 | — | P2 |
| WO-10 | Qualify actual harnesses | 2 | 2 | 09 | — | P2, P10 |
| WO-11 | Complete Workstream E observation intake | 2 | 2 | 07, 09 | — | P2 |
| WO-12 | Map every ingestion path | 2 | 2 | 06, 09 | — | P2 |
| WO-13 | Prove consumers and scheduled jobs | 2 | 2 | 04, 12 | — | P5 |
| WO-14 | Bind authoritative effects | 2 | 2 | 08, 12 | — | P4, P9, P10 |
| WO-15 | Calibrate proof and completeness | 2 | 2 | 08, 14 | — | P2, P10 |
| WO-16 | Repair evidence fidelity | 3 | 1, 2 | 02, 07 | — | — |
| WO-17 | Make graph delivery recoverable | 3 | 2 | 06, 13, 16 | — | — |
| WO-18 | Implement runtime path semantics | 3 | 2 | 07, 15, 16 | — | P2 |
| WO-19 | Make history reproducible | 3 | 2 | 08, 17, 18 | — | P5, P7 |
| WO-20 | Index and explain an execution | 3 | 2 | 11, 15, 18 | — | P1, P3 |
| WO-21 | Repair slot-specific authorization | 3 | 1, 2 | 08, 15 | — | P3 |
| WO-23 | Harden conversion accounting | 3 | 2 | 14, 15, 18 | — | P4 |
| WO-45 | Preserve every transfer and actor | 3 | 1, 2 | 06, 07, 14 | — | P4, P9 |
| WO-46 | Restore ordered financial paths | 3 | 1, 2 | 45 | — | P9 |
| WO-48 | Resolve exact content and exposure | 3 | 2 | 07, 08, 12 | — | P7 |
| WO-57 | Separate shared definitions from shared workers | 4 | 2 | 07, 08, 18 | — | P1, P6 |
| WO-58 | Scope each delegation to the actual work | 4 | 2 | 57, 14 | — | P1, P6 |
| WO-59 | Prove continuity across clients and sessions | 4 | 2 | 10, 11, 57, 58 | — | P1, P6 |
| WO-73 | Inventory every attribution consumer | 4 | 2 | 07, 16, 57 | — | — |
| WO-74 | Provide one scoped attribution decision | 4 | 2 | 58, 59, 73 | — | P1, P6 |
| WO-84 | Repair grant history and approval decisions | 4 | 1, 2 | 58, 74 | R03, R04, R07 ✓, R08, R10 | P1, P6 |
| WO-22 | Connect the three primary surfaces | 5 | 3 | 20, 21 | — | P3 |
| WO-24 | Bound and accelerate reads | 5 | 3 | 19, 20, 23 | — | P3 |
| WO-25 | Measure coverage from eligible work | 5 | 3 | 13, 15, 20, 23 | — | P3, P10 |
| WO-26 | Unify the graph experience | 5 | 3 | 16, 18, 24 | — | P3 |
| WO-27 | Provide an investigation path | 5 | 3 | 22, 23, 26 | — | P3 |
| WO-28 | Expose the same governed reads | 5 | 3 | 20, 21, 23, 25 | — | P3, P10 |
| WO-29 | Connect identity, intent and communications | 5 | 3 | 22, 24 | — | P3, P6, P7 |
| WO-30 | Connect outcomes and economics | 5 | 3 | 22, 23, 24 | — | P4, P9, P10 |
| WO-31 | Connect risk and contextual evidence | 5 | 3 | 22, 24, 25 | — | P7, P8 |
| WO-32 | Qualify optional provider paths | 5 | 3 | 10, 14, 30 | — | P4, P9, P10 |
| WO-33 | Propagate rights and erasure | 5 | 3 | 19, 21, 28, 29, 30, 31, 32 | — | P5, P7 |
| WO-60 | Restrict principal timelines at query time | 5 | 1, 3 | 19, 21, 24, 58, 59 | — | P1 |
| WO-61 | Render focused and shared swarms | 5 | 3 | 25, 26, 27, 60 | — | P3 |
| WO-62 | Certify delegation isolation | 5 | 3 | 28, 33, 61 | — | P5 |
| WO-75 | Fix responsibility and descendant joins | 5 | 1, 3 | 60, 74 | G01 | P1 |
| WO-76 | Enforce endpoint and predicate semantics | 5 | 1, 3 | 18, 61, 74 | G04 | P3 |
| WO-77 | Unify membership and aggregate queries | 5 | 1, 3 | 19, 74, 76 | G05 | P8 |
| WO-83 | Separate erasure from display pagination | 5 | 1, 3 | 06, 33, 74 | R01, R02 | P5, P7 |
| WO-63 | Align harness and product registration | 6 | 3 | 07, 10, 57 | — | P2 |
| WO-64 | Build a versioned catalog for observations | 6 | 3 | 06, 07, 63 | — | P8 |
| WO-65 | Refresh model metadata asynchronously | 6 | 3 | 13, 64 | — | — |
| WO-66 | Preserve what each adapter actually returned | 6 | 1, 3 | 09, 15, 64 | — | P2, P8 |
| WO-67 | Count each inference attempt once | 6 | 1, 3 | 12, 58, 66 | — | P4, P9 |
| WO-68 | Resolve each inference independently | 6 | 3 | 59, 65, 67 | — | P8 |
| WO-69 | Reconcile inference usage with real costs | 6 | 3 | 23, 30, 67, 68 | — | P4, P9 |
| WO-85 | Scope economic deduplication and limits | 6 | 1, 3 | 45, 69, 84 | R05, R06, R09 | P4, P9 |
| WO-70 | Expose model evidence across 360 | 7 | 3 | 22, 28, 31, 61, 68, 69 | — | P8 |
| WO-71 | Operate the catalog and telemetry pipeline | 7 | 3 | 33, 65, 67, 70 | — | P8 |
| WO-72 | Certify supported products and versions | 7 | 3 | 62, 71 | — | P5, P10 |
| WO-47 | Reconcile rail receipts to outcomes | 7 | 3 | 05, 12, 14, 45, 69 | — | P4, P9 |
| WO-49 | Accept an explicit event as the starting point | 7 | 3 | 18, 20, 48 | — | P7 |
| WO-50 | Preserve overlapping paths and agency | 7 | 3 | 15, 49, 61, 70 | — | P7, P8 |
| WO-51 | Quantify how each relationship changed | 7 | 3 | 19, 50 | — | P7, P8 |
| WO-52 | Connect financial and social propagation safely | 7 | 3 | 46, 47, 50 | — | P8 |
| WO-53 | Separate association from incremental effect | 7 | 3 | 23, 51, 52 | — | P8, P10 |
| WO-54 | Explore a specific event and its edges | 7 | 3 | 26, 27, 28, 51, 52, 53 | — | P7 |
| WO-55 | Make cross-domain reads bounded and revocable | 7 | 3 | 24, 25, 33, 54 | — | P5, P7 |
| WO-56 | Require cross-domain proof before rollout | 7 | 3 | 55 | — | P5 |
| WO-78 | Isolate swarm and transmission calculations | 8 | 1, 3 | 50, 75, 76, 77 | G02, G03 | P7, P8 |
| WO-79 | Enforce the contract on every read path | 8 | 3 | 70, 73, 75, 76, 77 | — | P3 |
| WO-80 | Prevent double attribution through groups | 8 | 3 | 52, 69, 77, 78 | — | P4, P9 |
| WO-86 | Make the exposure denominator reproducible | 8 | 1, 3 | 51, 53, 78 | R11, R12, R13 | P8 |
| WO-87 | Scope derived profiles before aggregation | 8 | 1, 3 | 60, 75, 79, 84 | R14 ✓, R15, R16, R17, R18 ✓ | P1, P6 |
| WO-81 | Recompute affected graph and profile state | 8 | 3 | 55, 71, 79, 80 | — | P5, P7 |
| WO-88 | Guarantee daily behavior coverage through restart | 8 | 1, 3 | 13, 71, 81, 83, 85, 86, 87 | — | P5 |
| WO-82 | Gate release on end-to-end coverage | 8 | 3 | 56, 72, 78, 81, 88 | — | P5 |
| WO-34 | Certify golden journeys | 9 | 4 | 25, 26, 27, 28, 29, 30, 31, 32, 33, 56, 62, 72, 82 | — | P5 |
| WO-35 | Prove scale, fault recovery and costs | 9 | 4 | 17, 24, 34 | — | P5 |
| WO-36 | Ship observable release controls | 9 | 4 | 04, 13, 25, 35 | — | P5 |
| WO-37 | Rehearse backfill and rollback | 9 | 4 | 06, 17, 19, 23, 33, 35 | — | P5 |
| WO-38 | Accept development | 9 | 4 | 02, 03, 34, 35, 36, 37 | — | P5 |
| WO-39 | Prepare full staging | 10 | 4 | 38 | — | P5 |
| WO-40 | Exercise live staging | 10 | 4 | 39 | — | P5 |
| WO-41 | Certify staging and recovery | 10 | 4 | 40 | — | P5 |
| WO-42 | Authorize production promotion | 11 | 4 | 41 | — | P5 |
| WO-43 | Canary and reach full activation | 11 | 4 | 42 | — | P5 |
| WO-44 | Close the release and maintain proof | 12 | 4 | 43 | — | P5 |
