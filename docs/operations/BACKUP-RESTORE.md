---
title: Backup & Restore
slug: operations/backup-restore
section: operations
visibility: I
audience: [ops, architect]
status: beta
since_version: "0.1.0"
canonical_owner: platform@aether
estimated_read_minutes: 3
---

# Backup & Restore

Provider-agnostic backup/restore guidance for the durable stores. Local dev is
in-memory (no backup needed); staging/production back the managed services.

## What to back up

- **PostgreSQL** (primary durable store: billing, usage, contracts, configs,
  audit, retention) — automated daily snapshots + PITR where available.
- **Graph endpoint** (Neptune) — provider snapshots.
- **Object storage** (audit exports, artifacts) — versioned bucket.
- **Secret manager** — backed up by the provider; rotate, don't export.

## Restore drill

1. Restore PostgreSQL to a point in time; run `alembic upgrade head` if needed.
2. Validate tenant isolation + audit-ledger integrity post-restore.
3. Reconcile billing/usage windows; re-run data-quality checks.
4. Confirm retention + legal-hold metadata survived the restore.
5. **Re-apply erasures made after the restore point.** A restore brings back
   rows of subjects whose erasure was requested after the snapshot. Their
   erasure markers (`dsr_erasure_markers`) and the revocation epoch live in
   the same database, so they are rolled back too. Before reopening ingestion
   or exports, resubmit every erasure request made after the restore point,
   taking them from the `DATA_SUBJECT_REQUEST` event stream or from audit
   exports in object storage. Each resubmission writes its markers and
   advances the tenant's revocation epoch again, which refuses exports built
   before it. Account deletions completed after the restore point must be
   re-run the same way; their receipts (`account_deletion.receipt` in the
   audit ledger) list the tenants.

   **Open gap:** no erasure log is kept outside the primary database, so this
   step depends on the event stream's retention and on manual work. It is
   tracked as PC-06 in the governance reconciliation.

## Retention coupling

Backups inherit erasure/retention semantics — a GDPR erasure must propagate to
backups per your retention policy. See [Data Retention Review](DATA-RETENTION-REVIEW.md)
and [Data Durability](DATA-DURABILITY.md). Test restores on a cadence.
