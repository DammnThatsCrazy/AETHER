---
title: Original audit blueprint, second gap pass (2026-12-25)
slug: audits/og-blueprint-gap-audit-2026-12-25
section: operations
visibility: I
audience: [dev-senior, architect]
status: stable
since_version: 0.1.0
---

# Original audit blueprint: second gap pass

The first remediation (DammnThatsCrazy/AETHER#940) tracked the 18 issues, the
geography priority list, the 360 catalog audit and the measurement contract.
This pass re-reads the whole original blueprint, including the sections that
had no ledger rows, and checks each item against the code on `development`
at `f6686ada`.

## Sections the first ledger never tracked

### Temporal roadmap (blueprint part 1, section 6)

| Phase | Item | Status on `development` | Evidence |
|---|---|---|---|
| 1 | Heatmap docs, values, timezone labels, timeline formatting | Done | `identity/profile/session_activity.py` (`basis: utc` and `subject_local`, `measure: session_event_volume`) |
| 2 | Enforce quiet hours, timezone-aware delivery, digests | Done | #936, `c2da45e3` |
| 3 | Separate geographic observations from engagement volume; peak hour; windows | Done | heatmap counts session event volume; each session keeps its own device zone |
| 4 | One shared subject timezone resolution (tenant-scoped evidence, source, confidence, effective dates) | **Done** (`og-remainder`) | `identity/profile/subject_timezone.py`: device zones by person-event volume plus the residence place's asserted zone; `known`, `conflicted` or `unknown`, with candidates, confidence, effective dates and freshness. `GET /v1/profile/{id}/timezone`; the heatmap and action checks read it. Operator notification quiet hours keep their own tenant zone (they are about the operator, not the person). |
| 5 | Local-hour patterns, weekday preferences, routines | **Done** (`og-remainder`) | `routine_profile` and `GET /v1/profile/{id}/routine`: routine slots active in three or more baseline weeks, and whether the last 14 days stayed in them. Agent-performed events are left out. |
| 6 | Agent schedules, principal context, delegation, authorized operating windows | **Done** (`og-remainder`) | Deployments declare `authorized_operating_window` (`actions/agent/operating_window.py`); an event outside it gives the agent an inferred agentic signal. Principal and delegation context: the actor block and `current_delegation`. |
| 7 | Require reliable temporal context before time-sensitive actions | **Done, except quiet hours** (`og-remainder`) | `shared/intelligence_projections/action_requirements.py`: `schedule_outreach` requires a known timezone, marketing consent and a current delegation. No per-person quiet-hours preference exists to check. |
| 8 | Predict engagement windows, behaviour change, contextual anomalies | Not done (P2) | |
| — | Shadow measurement before switching (unknown/conflicting zones, peak-hour changes, quiet-hour violations, risk changes) | Not done | Needs production data and the owner's go-ahead. |

Historical events keep their own zone: each session is converted with its own
device zone, so a move from London to California does not reinterpret old
activity. Done.

### Sub-fixes inside the 18 issues

| Issue | Sub-fix | Status |
|---|---|---|
| 07A | Clearing quiet hours must clear the stored value | Done (`notification_intelligence/routes.py` clears `quiet_hours`, `digest`, `quiet_hours_exemptions`; the settings page sends `null`) |
| 06 | Agent economics must not substitute payment-intent count for execution count | Done (`value/economic/routes.py`) |
| 06 | Every activity keeps performer, principal, initiator, authorizer, beneficiary, execution identity, delegation reference and automation classification | **Mostly done** (`og-remainder`): `shared/activity/actor.py` stamps every analytics event; the timeline shows and filters it; sessions count automated events. `assisted` is not derived yet, and `authorizer`/`delegationRef` are filled only from server-validated sources (none supplies them on SDK events today). |

### Geography sections beyond the priority list

| Item | Status |
|---|---|
| Agent geographic identity: execution region, network exit, authorized territory, recorded independently | **Done** (`geo-p1`, `og-remainder`): declared territory, and an `agent_execution_region` fact keyed by the canonical Agent the deployment is bound to, through the tenant-enabled `agent_execution` source, admitted on the deployment registration instead of a person's consent. |
| Risk interpretation table: an agent outside its authorized region is a policy violation; failover to an approved backup region is expected | **Done** (`geo-p1`): outside the declared territory the agent gets an inferred geographic signal; inside it (any declared backup country included), or undeclared, nothing is recorded. |
| Explicit geographic evidence for agents (residence, observed presence, network egress, delegated agent region, `location_conflict`) | **Not done** (part of P1 alignment). |
| Hierarchy: continent, subregion, county, and overlapping classes (cloud regions, economic regions, customer-defined) | Not done (P2) |
| Rollout measurement: conflicting roles, regional count changes by role, geographic risk signals involving automation | Not done; needs production data. |

### 360 audit sections beyond the priority table

| Item | Status |
|---|---|
| Ecosystem table (19 surfaces: ownership, delegation, ordering, identity merges, propagated risk, workflow retries, memory expiry, choice outcomes) needs targeted validation | **Partly** (`og-remainder`): the Agent, Execution (timing), Profile, Location and Risk rows are covered by `tests/unit/test_cross_surface_agent_reconciliation.py`. The other 14 rows (episode ordering, identity merges, journey dedup, communications authorship, value FX, social, campaign windows, signals, account, workflow, memory, commerce, support, choice) still have no scenario. |
| Phase 3: cross-surface reconciliation tests (the same activity read the same way on every surface) | **Partly** (`og-remainder`): the audit's London customer / Virginia agent case runs through location, risk, actor, heatmap, timezone and routine. |
| Phase 4: require current authorization before consequential actions | **Done** (`og-remainder`): `current_delegation` checks an active, started, unexpired, unrevoked grant from the named principal covering the action on this subject at evaluation time. |
| Phase 4: separate human activity from unattended automation | **Done** (`og-remainder`): heatmap, timezone evidence, routine and retention inactivity use only the person's own events. |

## Geography P1, done on `geo-p1`

- Geographic risk vs agents: agent territory signal (above).
- Shared location evidence: `location_basis` on every geography surface;
  cluster geography counts one place per member.
- Kinds of where: six perspectives, per-perspective counts and filters.
- Place and time: place-local activity bins, per event.

## Done on `og-remainder`

- One timezone resolution for a person, with evidence and unknown state.
- Agent operating windows, judged per event.
- Action prerequisites at evaluation time, including current delegation,
  human inactivity and an established routine.
- The actor block on every analytics event; agent work kept out of a
  person's patterns.
- Agent execution region facts.
- Routines, and the audit's worked case as a cross-surface test.
- Measurement contract B: `GET /v1/intelligence/recommendations/{id}/lineage`
  lays a recommendation's loop out in the blueprint's eight layers, each stage
  with its claim and parents, and flags loops that break the order (see
  DECISION-OUTCOME-INTELLIGENCE). The recommendation investigation in the
  web app shows it layer by layer, with each order break on its stage.

## Still open from the first ledger
- Geography P2: regional/economic/infrastructure/jurisdiction intelligence;
  movement patterns and regional baselines.
- Measurement contract A (partly).
- Measurement contract C: presets for outreach, retention, spend, drift and investigations are built (`og-remainder`); spend's "priced revenue, comparable periods, attribution coverage" are judged through the frame's slots, not a dedicated check.
- Per-person quiet hours for outreach.
- The 14 ecosystem rows above without a scenario.
- Historical variance replay (production data, owner's go-ahead).
