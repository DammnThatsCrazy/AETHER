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
- **Audit archive** — object-locked bucket (`STORAGE_AUDIT_ARCHIVE_BUCKET`),
  a write-once copy of the audit ledger kept 2555 days. It is not restored over:
  after a database restore, `python -m governance.security.audit_archive verify`
  shows which archived events the restored ledger lacks. Not applied in any
  environment yet.
- **Secret manager** — backed up by the provider; rotate, don't export.

## Restore drill

1. Restore PostgreSQL to a point in time; run `alembic upgrade head` if needed.
2. Validate tenant isolation + audit-ledger integrity post-restore.
3. Reconcile billing/usage windows; re-run data-quality checks.
4. Confirm retention + legal-hold metadata survived the restore.
5. **Re-apply erasures made after the restore point.** A restore brings back
   rows of subjects whose erasure was requested after the snapshot. Their
   erasure markers (`dsr_erasure_markers`), DSR rows and the revocation epoch
   live in the same database, so they are rolled back too. Every erasure
   request and tenant deletion is also written to the **erasure journal** in
   object storage (`erasure-journal/` in `STORAGE_OBJECT_BUCKET`;
   `services/api/governance/consent/erasure_journal.py`). Before reopening
   ingestion or exports, replay it from `services/api`:

   ```bash
   python -m governance.consent.erasure_journal --since <restore point, ISO 8601 UTC>
   ```

   Replay writes the markers and advances each tenant's revocation epoch
   again (refusing exports built before it), recreates any erasure request
   the restore lost and enqueues its erasure job. It lists tenants deleted
   after the restore point; re-run the account deletion for each. Replay is
   idempotent: if a run stops partway, run it again. It finishes any request
   it recreated but could not enqueue (`requests_resumed`).

   **Until it is applied:** Terraform now provisions the bucket
   (`aws_s3_bucket.object_store`, `<project>-<environment>-object-store`:
   private, encrypted, TLS only, versioned; non-current versions expire after
   30 days) and sets `STORAGE_OBJECT_BUCKET` on the API and worker tasks, with
   object access to that bucket only. It is in effect in an environment once
   `terraform apply` has run there. It is not object-locked: erasure has to
   be able to delete objects. Where it is not applied, erasures proceed without a journal entry
   (a warning and the `erasure_journal_unconfigured_total` metric record
   each one), `GET /v1/policy/posture` reports `erasure_journal:
   not_configured`, and this step falls back to the `DATA_SUBJECT_REQUEST`
   event stream and the `account_deletion.receipt` entries in the audit
   ledger.

## Retention coupling

Backups inherit erasure/retention semantics — a GDPR erasure must propagate to
backups per your retention policy. See [Data Retention Review](DATA-RETENTION-REVIEW.md)
and [Data Durability](DATA-DURABILITY.md). Test restores on a cadence.
