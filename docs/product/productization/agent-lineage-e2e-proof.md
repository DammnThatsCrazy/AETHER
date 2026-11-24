---
title: Agent Lineage End-to-End Proof Ledger
slug: operations/agent-lineage-e2e-proof-ledger
section: operations
visibility: I
audience: [architect, ops]
status: experimental
since_version: 0.1.0-alpha.0
---

# Agent Lineage End-to-End Proof Ledger

Rendered by `scripts/agent_lineage_e2e_proof.py` from `agent-lineage-e2e-proof.json`. Do not edit the numbers by hand; rerun the script.

This is a measurement on one machine, in one process, not a production readiness claim.
Machine: 4 CPUs, Python 3.13.18, Postgres 16 and LocalStack S3 in containers on the same host.

## Path

Signed SDK events → `POST /v1/batch` (API-key auth, ingestion decision, deployment registry and attestation checks) → Bronze + outbox in one transaction → the real outbox relay → the Silver projector → lineage reconcile → read model, fold checkpoint to S3, a restart that restores it → HTTP readers. The broker hop (SNS/SQS) is a direct hand-off; staging runs the larger tiers with the real broker (`--base-url`).

## Integrity

| Measure | 10,000 agents | 50,000 agents | 250,000 agents |
|---|---:|---:|---:|
| Events sent (initial pass) | 20,333 | 101,673 | 508,373 |
| Accepted | 20,333 | 101,673 | 508,373 |
| Rejected | 0 | 0 | 0 |
| Bronze rows after ingest | 20,333 | 101,673 | 508,373 |
| Outbox rows after ingest | 20,333 | 101,673 | 508,373 |
| Relayed to Silver | 20,333 | 101,673 | 508,373 |
| Dead-lettered | 0 | 0 | 0 |
| Silver rows after ingest | 20,333 | 101,673 | 508,373 |
| Lineage nodes (final) | 10,000 | 50,000 | 250,000 |
| Trail runs (final) | 10,200 | 50,200 | 250,200 |

## Throughput and recovery

| Measure | 10,000 agents | 50,000 agents | 250,000 agents |
|---|---:|---:|---:|
| API ingest, events/s | 581 | 587 | 537 |
| Relay to Silver, events/s | 338 | 351 | 162 |
| Full reconcile, s | 7.11 | 44.99 | 295.92 |
| Checkpoint written | yes | yes | yes |
| Restart mode | restored | restored | restored |
| Restart, s | 3.01 | 16.26 | 99.69 |
| Facts refolded on restart | 0 | 0 | 0 |
| Incremental reconcile, s | 5.49 | 39.39 | 192.56 |
| Peak RSS, MB (whole process) | 755.30 | 2,976.90 | 11,010.90 |

## Readers

Worst p95 over the routes in each group, in milliseconds. *Quiet* is readers alone; *under write* is readers while an incremental batch is ingested, relayed and reconciled in the same process and event loop, so it includes that contention (production runs reconcile in a separate worker).

| Measure | 10,000 agents | 50,000 agents | 250,000 agents |
|---|---:|---:|---:|
| Quiet: principal summary/agents/tree | 211.46 | 504.99 | 367.97 |
| Quiet: agent detail, trail, descendants | 444.23 | 1,619.77 | 588.54 |
| Under write: principal routes | 628.84 | 768.66 | 475.01 |
| Under write: agent routes | 1,082.10 | 1,654.53 | 767.82 |
| Reader errors (quiet) | 0 | 0 | 0 |
| Reader errors (under write) | 0 | 0 | 0 |

## Risk follows behaviour, not size

Both fleets run on attested deployments under delegation grants. The abusive grant allows one delegation level, the fleet issues denied high-risk actions, and its owner revokes the grant while it keeps acting. Out-of-scope agents are read before the revocation (a revoked link outranks out-of-scope).

| Measure | 10,000 agents | 50,000 agents | 250,000 agents |
|---|---:|---:|---:|
| Legitimate fleet: attributed agents | 7,000 | 35,000 | 175,000 |
| Legitimate fleet: denied actions | 0 | 0 | 0 |
| Legitimate fleet: high-risk actions | 0 | 0 | 0 |
| Legitimate fleet: out-of-scope agents | 0 | 0 | 0 |
| Legitimate fleet: activity after revocation | 0 | 0 | 0 |
| Abusive fleet: attributed agents | 3,000 | 15,000 | 75,000 |
| Abusive fleet: denied actions | 749 | 3,749 | 18,749 |
| Abusive fleet: high-risk actions | 749 | 3,749 | 18,749 |
| Abusive fleet: out-of-scope agents | 2,807 | 14,069 | 70,380 |
| Abusive fleet: activity after revocation | 200 | 200 | 200 |
| Risk from behaviour, not size | yes | yes | yes |
| Legitimate verified links | 7,000 | 35,000 | 175,000 |
| Abusive verified links | 3,000 | 15,000 | 75,000 |
