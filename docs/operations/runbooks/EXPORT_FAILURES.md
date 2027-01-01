---
title: Runbook — Export Failures
slug: runbooks/export-failures
section: operations
visibility: I
audience: [ops, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 6
toc_depth: 2
source_files: [services/api/ingestion/export/service.py, services/api/ingestion/export/routes.py, services/api/repositories/artifacts.py, services/api/governance/security/export_governance.py]
source_hashes:
  "services/api/governance/security/export_governance.py": "sha256:51fd9d785bdc2169eca5004ca48ded372fa4ddc6c2b4deb2fc4a772bae96ca8e"
  "services/api/ingestion/export/routes.py": "sha256:3995128e8e6b11be2b364d0929c95ceda969211417749af61f4ee6514398d52b"
  "services/api/ingestion/export/service.py": "sha256:de72a2071f7f209c8b9f6375c07fd194c0b7b6ec81ea4007e8882d2b5e906a75"
  "services/api/repositories/artifacts.py": "sha256:5dc3ac07e04abfbcaae88bcec626252c8f90e66ebc8ebd060d5c21824d04fa89"
---

# Runbook — Export Failures

Operate the durable export service when an export job is stuck, an artifact
won't download, or a tenant reports a missing/expired export. Every artifact
export runs as a durable job on the jobs platform — an export is never "ready"
until its bytes are persisted **and** their checksum re-verified. Inline row
responses (the legacy audit mode) still work on their original routes, but every
`/download` comes from a verified artifact.

## Lifecycle recap

`POST /v1/exports` → governance check (`authorize_create`) → durable
`export.generate` job → exporter produces rows → serialize (CSV formula-injection
safe) → `build_manifest` (sha256 + size + params-with-secrets-redacted, plus
the revocation epoch, the exporter's declared `purpose` and the `data_use`) →
`ArtifactRepository.put` (Postgres BYTEA, 32 MB cap, 7-day TTL) →
**`repo.verify` re-checksums the stored bytes; a mismatch FAILS the job** →
`export.ready` event + inbox notification. Download re-authorizes
(`authorize_download`) every time and refuses expired/deleted artifacts.

Registered export domains (`GET /v1/exports/types`): `audit_log` (reference),
`targeting_package`, `governance_evidence_pack`. Every exporter declares a
purpose when it registers (`register_exporter(..., purpose=...)`); one without a
purpose is refused at import. All exporters are read-only and
tenant-scoped.

Supported serialization formats on the canonical engine are `json`, `csv`,
`ndjson`, and `parquet` (`parquet` joined in M4 of the Data Exchange Plane; as a
typed columnar binary it has no spreadsheet formula-evaluator surface, so the
CSV formula-injection escaping does not apply to it).

## Triage

1. **Find the job.** `request_export` returns `{job_id, status_url}`. Inspect via
   `GET /v1/jobs/{id}` and `/{id}/events` — the export flow's whole timeline
   (queued → running → succeeded/failed, plus `export.ready`) lives there.
2. **Find the artifact.** `GET /v1/exports` lists the tenant's artifacts;
   `GET /v1/exports/{id}` returns metadata (sha256, size, expires_at, deleted_at,
   manifest). No content is served from these routes — only `/download` does.

## Symptoms → actions

### Export job stuck in `running` or landed `failed`
Read `GET /v1/jobs/{id}/events`. The handler heartbeats after the exporter runs;
a dead worker's lease is swept and the job requeues (at-least-once). A terminal
`failed` job carries the reason:
- `no exporter registered for '<type>'` — the `export_type` is not one of the
  registered exporters. Check `GET /v1/exports/types`; exporters self-register by
  decorator when `services/api/ingestion/export/service.py` is imported at startup.
- `artifact exceeds 33554432 byte cap` — the serialized export is over the 32 MB
  `MAX_ARTIFACT_BYTES` limit. Narrow the export (time window, `sources`, a single
  `export_id`) and re-request; do not raise the cap without a storage review.
  `agent_lineage` exports are built to stay under it: each part holds at most
  50,000 rows. When the manifest's `rows_remaining` is 1, request the next part
  with `after` set to the last row's `agent_entity_id`.
- `artifact checksum verification failed after write` — the stored bytes did not
  re-hash to the manifest sha256. This is the fail-closed guard doing its job:
  the job stays `failed` and no download is offered. Do NOT hand-serve the row;
  re-request the export, and if it recurs escalate — the artifact store is
  suspect.
- `revoked_during_generation: ...` — the tenant raised a fence or an erasure
  was requested while the export ran. Nothing was written. Re-request: the new
  job runs under the new fences and after the erasure.
- `revocation_epoch_unreadable: ...` — the job could not tell whether a
  revocation happened, so it refused to start. Check the
  `governance_revocation_epochs` store, then re-request.

### `POST /v1/exports` returns 403
`authorize_create` denied it. Causes: the caller lacks `export`/`admin`
permission, or the export governance policy blocked it (e.g. a cross-tenant
`target_tenant`). The route pins `target_tenant = tenant.tenant_id`, so a tenant
can only ever export its own data — a 403 here means a genuine permission gap,
not isolation being bypassed.

### `POST /v1/exports` returns 503 "export freshness cannot be checked"
The revocation epoch store is unreadable, so no job was queued. Check the
`governance_revocation_epochs` store, then request again. The epoch is part of the
key that replays the same request within the hour, so after a revocation the same
request builds a new artifact.

### Download returns 403 or 404
`GET /v1/exports/{id}/download` re-runs `authorize_download` on every call
(permissions can change after generation) and writes the download audit record.
- **403 `audit export has expired`** — the artifact is past `expires_at`. Expired
  content is physically gone (see below); re-request a fresh export.
- **404 `export artifact (deleted)` / `(expired)`** — the row is a tombstone (id,
  sha256, manifest retained; `content` NULLed). Expected after a `DELETE` or the
  expiry sweep. Re-request.
- **404 `export artifact`** — no artifact with that id for this tenant. Confirm
  the id and that the generating job actually succeeded.

### Download returns 409 "Generate it again"
The artifact was built before the tenant raised a fence or before an erasure
request, so it may hold data that can no longer leave. This is expected and must
not be worked around. Re-request the export: the revocation epoch is part of
the request's idempotency key, so the same parameters within the same hour start
a new job instead of returning the refused one. The job drops its cached fences
after noting its epoch, so it reads the raised boundary. A **503 "export freshness cannot be
checked"** means the revocation epoch store is unreadable; the download stays
refused until it is readable again.

### Tenant reports an artifact "disappeared"
Artifacts have a 7-day TTL. The `export.expire_sweep` job (and the supervised
`run_export_expiry_sweep_loop`) NULLs the content of expired rows and stamps
`deleted_at`, keeping the tombstone for audit. This is by design, not data loss —
the manifest + checksum remain as proof the export existed. Re-request to
regenerate.

### Checksum mismatch reported by a downstream consumer
Every download sets `X-Checksum-SHA256`. A consumer whose local hash differs
should re-download (transport corruption) before escalating; the stored bytes are
verified at write time and again by `repo.verify`, so a persistent mismatch means
the transport, not the artifact.

### `export rights shadow` log lines

With `RIGHTS_EXPORT_ROLLOUT=shadow` the export job records a rights decision
per source after the artifact is verified (WO-01). It never raises and never
changes or fails the export; `would restrict` lines and
`sources_unavailable` / `resolver_unavailable` reason codes are evidence for the
enforcement review (`GET /v1/rights/projection-shadow`), not export failures.

### `rights_restricted` (enforce)

With `RIGHTS_EXPORT_ROLLOUT=enforce` the decision is taken before the artifact
is written. A source denied the `export` use, or one whose decision is
unavailable, fails the job with error `rights_restricted`; the job result names
`restricted_sources` and `reason_codes`, and no artifact exists. This is the
rights authority working, not an export fault: fix the source's grant (or wait
for the resolver to recover), then request the export again. Do not switch the
gate back to `shadow` to push an export through. The job is retried like any other
failure before it ends as failed, so it may show `retrying` first.

The same answer as `403` on a download means the artifact was made while the grant
still allowed it. If every export of a workspace is refused with
`no_grant` or an export reason, check that its grants were created with
`tenant_export_allowed`. Connecting an organization system and importing a file
record it, because the tenant owns that data. These still refuse:

- Grants created before that (they are never rewritten). Revoke the grant and
  create a new one with `tenant_export_allowed`.
- A person's own venue account (`personal_account`): it is that person's data,
  not the tenant's, so the grant cannot carry the right.
- A venue account the tenant pushes: the right is recorded, but the grant rests
  on consent and names no person, so the consent check answers `consent_denied`.

## Escalation

If `verify` fails on generation twice, or the expiry sweep is not reclaiming
storage, capture the `export.generate` job's `job_events` and the artifact
metadata (id, sha256, size, expires_at) and escalate to `platform@aether`. Do not
disable the checksum-verify guard or hand-serve unverified bytes.
