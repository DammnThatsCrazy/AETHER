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
| 4 | One shared subject timezone resolution (tenant-scoped evidence, source, confidence, effective dates) | **Partly** | Profile uses the dominant device-reported zone with a confidence; places have their own zone authority (`graph/geo/temporal_timezone.py`). There is no single resolver that notifications, scheduling and behaviour all read, and no effective dates for a subject's zone. |
| 5 | Local-hour patterns, weekday preferences, routines | **Partly** | Local hour and weekday peaks exist. Routines, and change against an established baseline, do not. |
| 6 | Agent schedules, principal context, delegation, authorized operating windows | **Not done** | No operating-window model exists for agents. |
| 7 | Require reliable temporal context before time-sensitive actions | **Partly** | The general eligibility check exists (`c4d1e820`), but no action preset requires recipient timezone, consent and quiet hours. |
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
| 06 | Every activity keeps performer, principal, initiator, authorizer, beneficiary, execution identity, delegation reference and automation classification | **Partly**: economics split by actor; no shared actor block across behavioural surfaces, and no automation classification (human, automated, assisted, unknown). |

### Geography sections beyond the priority list

| Item | Status |
|---|---|
| Agent geographic identity: execution region, network exit, authorized territory, recorded independently | **Partly** (`geo-p1`): deployments declare `authorized_execution_countries`. An agent's network place is still not stored as an `agent_execution_region` fact (the location authority's consent gate is per person). |
| Risk interpretation table: an agent outside its authorized region is a policy violation; failover to an approved backup region is expected | **Done** (`geo-p1`): outside the declared territory the agent gets an inferred geographic signal; inside it (any declared backup country included), or undeclared, nothing is recorded. |
| Explicit geographic evidence for agents (residence, observed presence, network egress, delegated agent region, `location_conflict`) | **Not done** (part of P1 alignment). |
| Hierarchy: continent, subregion, county, and overlapping classes (cloud regions, economic regions, customer-defined) | Not done (P2) |
| Rollout measurement: conflicting roles, regional count changes by role, geographic risk signals involving automation | Not done; needs production data. |

### 360 audit sections beyond the priority table

| Item | Status |
|---|---|
| Ecosystem table (19 surfaces: ownership, delegation, ordering, identity merges, propagated risk, workflow retries, memory expiry, choice outcomes) needs targeted validation | **Not done**: none of the 19 proposed regression scenarios was written. |
| Phase 3: cross-surface reconciliation tests (the same activity read the same way on every surface) | **Not done** |
| Phase 4: require current authorization before consequential actions | **Not done**: eligibility checks slot states but not whether the acting agent's delegation is current. |
| Phase 4: separate human activity from unattended automation | **Partly** (see issue 06) |

## Geography P1, done on `geo-p1`

- Geographic risk vs agents: agent territory signal (above).
- Shared location evidence: `location_basis` on every geography surface;
  cluster geography counts one place per member.
- Kinds of where: six perspectives, per-perspective counts and filters.
- Place and time: place-local activity bins, per event.

## Still open from the first ledger
- Geography P2: regional/economic/infrastructure/jurisdiction intelligence;
  movement patterns and regional baselines.
- Measurement contract A (partly), B (observed vs inferred layers), C presets.
- Historical variance replay (production data, owner's go-ahead).
