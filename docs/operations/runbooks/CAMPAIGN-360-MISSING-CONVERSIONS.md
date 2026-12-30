---
title: Runbook — Missing Conversions (Campaign 360)
slug: runbooks/campaign-360-missing-conversions
section: operations
visibility: I
audience: [ops, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 5
toc_depth: 2
source_files: [services/api/journeys/campaign/exploration.py, services/api/journeys/measurement/repositories/conversion_repo.py]
reviewed_source_commits:
  - {'commit': '29fe907c', 'reason': 'Reviewed 29fe907 (graph anchor structural edges, no fabricated relationship layer): conversion ingestion, attribution runs and FX handling diagnosed here are unchanged; no body change.'}
source_hashes:
  "services/api/journeys/campaign/exploration.py": "sha256:d4002144cf1d138e10ca0f7e1b9118b89373e02e8d33f5ced3046ea6cc710136"
  "services/api/journeys/measurement/repositories/conversion_repo.py": "sha256:62f9113cc39a48067e76a7b4fb7f47f1181b212c1162921c54164e1690296f3b"
---

# Runbook — Missing Conversions (Campaign 360)

## Alert condition

The Campaign 360 Overview shows `converted_count: 0` or a value lower than
expected, despite the tenant reporting that purchases occurred. The Conversions
tab returns no rows.

## What it means

Conversions exist in the system but are not being linked to this campaign.
The most common cause is a missing or misconfigured campaign attribution
join — the `canonical_conversions` table records are not associated with the
campaign's active attribution run.

Account360 and Agent360 also read conversions by explicit account or agent ID.
Those subject-scoped reads do not establish a campaign association, so their
presence alone does not explain a missing Campaign360 conversion count.

If the conversion is visible but agent proof is missing, compare the winning
record's provider and object type with the bound account. A payment ID alone
cannot establish the provider. For a commerce-ledger order, check
`provenance.order_provider` and `external_conversion_id`. The merchant's
cross-system order reference is unsuitable for this lookup. An unsupported
reference leaves the credit visible with an `unknown_reference_type` gap.

## Diagnosis steps

1. **Verify conversions exist at all** (unfiltered):
   ```bash
   curl "$API_BASE/v1/conversions?limit=10" | jq ".items | length"
   ```
   If 0, the conversion pipeline itself has a problem (not Campaign 360).

2. **Check with `include_unattributed=true`**:
   ```bash
   curl "$API_BASE/v1/campaigns/$CAMPAIGN_ID/conversions?include_unattributed=true&limit=50" \
     | jq ".items | length"
   ```
   If this returns rows but the default does not, the conversions exist but
   have no active attribution credits linking them to the campaign.

3. **Check the active attribution run**:
   ```bash
   curl "$API_BASE/v1/campaigns/$CAMPAIGN_ID/overview" \
     | jq '{run_id: .attribution_run_id, run_freshness: .data_quality.attribution_run_freshness}'
   ```
   A null `attribution_run_id` means the request has no run pin. Check
   `measurement_context.attribution_run_ids` for the selected runs. A pin
   without a matching active credit produces `no_matching_run`. If `credit_state` is
   `unavailable`, the credit read failed and the counts are `null`, not zero.
   Credits are counted only inside the overview's `time_start`/`time_end`
   window, so widen the window before concluding a conversion is missing.

   To see exactly which conversions the campaign holds credit for, and why one
   was split, use the attribution reader:
   ```bash
   curl "$API_BASE/v1/campaigns/$CAMPAIGN_ID/attribution/conversions?limit=200" | jq '.data.conversions'
   curl "$API_BASE/v1/campaigns/$CAMPAIGN_ID/attribution/conversions/$CONVERSION_ID" | jq '.data | {credits, gaps}'
   ```
   A `404` with `not_attributed_to_campaign` means the conversion has no credit
   for this campaign on its active run.

4. **Check attribution run status**:
   ```bash
   curl "$API_BASE/v1/attribution/runs?campaign_id=$CAMPAIGN_ID&limit=5" \
     | jq "[.items[] | {id: .attribution_run_id, status: .status, is_active: .is_active}]"
   ```
   Look for a run in `failed` status.

## Remediation

| Root cause | Fix |
|------------|-----|
| No attribution run completed | Runs are queued automatically (`attribution.conversion_run` job) when a canonical conversion is written; check that job's status (failed jobs retry) and `ATTRIBUTION_AUTO_ON_CONVERSION_ENABLED`, or trigger one manually with `POST /v1/attribution/runs` |
| Run failed | Check run logs; fix the failure; re-trigger |
| Conversions use wrong tenant/campaign ID | Verify the SDK `campaign_id` field in the conversion events |
| Run completed with `input_touchpoint_ids: []` for a known visitor | Attribution reads touchpoints keyed on the conversion's canonical profile plus every SDK user id that currently resolves to it alone. If the visitor's SDK user id is unresolved or ambiguous (held by two entities), or the crosswalk read was truncated, those touchpoints are not used; resolve the identity, then re-run attribution |
| Attribution run completed but `is_active=false` | Re-activate: `PATCH /v1/attribution/runs/{id}` with `{"is_active": true}` |
| Time window mismatch | Check that conversion `occurred_at` timestamps fall within the campaign's active period |
| Conversions counted but revenue is 0 / lower than expected | Foreign-currency conversions with no known FX rate are stored **unconverted** (`exchange_rate` NULL, `provenance.fx_conversion.priced = false`, native amount kept) and are excluded from USD revenue; the campaign summary reports them in `unconverted_credit_count` with `data_quality: partial`. Add a rate source for that currency; never backfill `1.0`. |
| Duplicate / "wrong" value for one order | One canonical row per `(tenant_id, deduplication_key)`; the owner is the record with the greatest `(authority_rank, occurred_at, source_event_id)` (commerce webhook 90 > checkout 80 > …), independent of arrival order. The winner's non-null `profile_id` replaces the row's owner. Losing records stay in `evidence_ids`. |
| A paid order's purchase disappeared from revenue | The order ledger no longer confirms it (for example an order revision left it in `amount_conflict` against the completed payment), so the producer set the row to `conversion_status = 'unconfirmed'` (attribution-ineligible), deactivated its attribution runs, and set its outcome-truth rows to `superseded`. Resolve the ledger conflict (record the corrected order or payment); the next materialization restores `confirmed` and eligibility and queues attribution again. |
| A campaign's purchase outcome shows `superseded` | The order's own activity now names more than one campaign (or none that is canonical), so no single campaign-scoped outcome is justified; the buyer's purchase outcome is unaffected. |
| An erased person's conversion stays `privacy_tombstoned` after a provider replay | Expected: the tombstone is terminal, so replays never restore status, eligibility or identity. |

## Escalation

If conversions are confirmed in the system and an attribution run is `complete`
and `is_active=true`, but `converted_count` is still 0, escalate to the
measurement engineering team with:
- Campaign ID
- Attribution run ID
- A sample conversion ID
- The output of `GET /v1/campaigns/{id}/overview`

For a conversion with missing normalized revenue, compare the ledger rate
with the priced FX evidence at eight decimal places. Check the quote against
the native currency and the base against the reporting currency. Preserve
the native amount while correcting mismatched or missing pricing evidence.
