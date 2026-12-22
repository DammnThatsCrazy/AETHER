---
title: Runbook — Graph Results Disagree With Campaign Totals
slug: runbooks/campaign-360-graph-disagrees
section: operations
visibility: I
audience: [ops, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 6
toc_depth: 2
source_files: [services/api/journeys/campaign/exploration.py, services/api/journeys/campaign/routes.py]
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR campaign routes diff: the additive population-link write endpoint does not change graph or overview reads diagnosed by this runbook."
  - {'commit': '41e8356b', 'reason': 'Reviewed 41e8356b (additive advertising-connect endpoints — overview/ad-options/connect/test/account/disable/enable — appended to the /v1/campaign-sources router in services/api/journeys/campaign/routes.py, orchestrated by new services/api/journeys/campaign/ad_source_links.py). These additions do not touch the Campaign 360 graph/overview path this runbook diagnoses (exploration.py unchanged; sources endpoints never persist probe/sync facts on test), so no body change was required.'}
  - {'commit': '29fe907c', 'reason': 'Reviewed 29fe907 and 336b6e0: structural anchor edges now carry layer null and no weight and are omitted when relationship_layers is requested; campaign list pagination is keyset and filter-bound. Graph truncation limits and node-count diagnosis here are unchanged; no body change.'}
source_hashes:
  "services/api/journeys/campaign/exploration.py": "sha256:d8ae32bc49a56eef5238ef21a34c2d4c1a89bdfd6d5b1f036f7a6b436135bf91"
  "services/api/journeys/campaign/routes.py": "sha256:1f953e002cfaf44181303ca88a298d76f2e508a705fda61de594c57b6611cb6d"
---

# Runbook — Graph Results Disagree With Campaign Totals

## Alert condition

The Campaign 360 Graph tab shows fewer entities (nodes) than the Overview tab's
population counts indicate, OR the graph shows nodes/edges that are not reflected
in the population or cluster lists.

## What it means

This discrepancy is usually expected behavior due to graph truncation or query
budget limits. It becomes a real issue when the graph consistently shows
zero campaign-linked entities despite the overview showing non-zero population
counts.

---

> **Attribution view.** A graph requested with `"view": "attribution_v1"`
> (the graph page's campaign overlay with the attribution flag on) is a
> different read: it walks out from one conversion's credited touchpoints and
> agent proof, not the campaign population, so its node count is not
> comparable to the Overview population. Its credit rows match the explain
> route exactly; edges marked `counted: false` (credits and time-window
> correlations) never enter a total. A `walk_ceiling` gap means the
> neighbourhood exceeded 5000 edges and the view is partial. A
> `touchpoint_unresolved` gap means a credited touchpoint has no ledger row
> (check `silver_campaign_touchpoint_facts` for that `touchpoint_id`), so its
> person and session could not be walked. `state:
> "unavailable"` with `graph_read_failed` means the graph store failed during
> the walk; retry, and escalate if it persists — it is not an empty graph.

## Case 1: Graph shows fewer nodes than expected (expected behavior)

The graph enforces hard limits: `max_nodes ≤ 500`, `max_edges ≤ 1500`,
`depth ≤ 3`. When these are hit, the response returns `truncated: true` with
a `truncation_reason`.

**Diagnosis:**
```bash
curl -X POST "$API_BASE/v1/campaigns/$CAMPAIGN_ID/graph" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"depth": 2, "max_nodes": 500, "max_edges": 1500}' \
  | jq '{truncated: .truncated, reason: .truncation_reason, nodes: .node_count, edges: .edge_count}'
```

**Resolution:** This is expected. Use the `continuation_token` from the response
to paginate the graph, or reduce the depth and increase the node budget per page.
No operator action required unless the tenant reports confusion.

---

## Case 2: Graph shows zero nodes (unexpected)

The campaign anchor node should always appear even for campaigns with zero
entities.

**Diagnosis steps:**

1. **Verify the campaign anchor node is present**:
   ```bash
   curl -X POST "$API_BASE/v1/campaigns/$CAMPAIGN_ID/graph" \
     -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"depth": 1, "max_nodes": 10}' \
     | jq ".nodes[] | select(.id == \"$CAMPAIGN_ID\")"
   ```
   If this returns nothing, the graph anchor is not being seeded. This is a bug.

2. **Check the graph store** for the campaign vertex:
   The campaign vertex is created when a campaign is created via `POST /v1/campaigns`.
   If the campaign was created before graph vertex materialization was enabled,
   the vertex may not exist.

3. **Check the explorer's `get_graph_anchor` log**:
   Look for `WARNING: campaign vertex not found in graph store` in the service logs.

**Resolution:**
Re-materialize the campaign vertex by triggering a graph refresh:
```bash
curl -X POST "$API_BASE/v1/campaigns/$CAMPAIGN_ID/graph" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"depth": 1}'
```
If the campaign vertex is still missing after this call, escalate to the platform engineering team
to manually insert the campaign vertex into the graph store.

---

## Case 3: Graph shows entities not in population list

Entities in the graph but not in the population list usually means:
- The entity had a touchpoint that was later deleted (ghost node)
- The graph was persisted before a touchpoint correction was applied
- The population list is filtered by a time window but the graph is not

**Diagnosis:**
1. Query the population with no time filter and compare with the graph node set.
2. Check if any touchpoints for the campaign were deleted or corrected recently.

**Resolution:**
- If touchpoints were corrected: trigger a graph refresh for the campaign.
- If it's a time window mismatch: this is expected; inform the operator.
- If ghost nodes persist after a graph refresh: escalate to platform engineering.

---

## Case 4: Graph revenue disagrees with overview revenue

The graph does not display revenue figures — it shows entity relationships only.
If a tenant reports that the "graph shows different revenue," they are comparing
the Population tab (which shows `attributed_revenue` per entity) with the Overview
tab (which aggregates across all entities). These will naturally differ if:

- A time window is set on the Population tab but not on the Overview tab
- The Population tab is showing a subset population tier (e.g., `attributed` only)

**Resolution:** Explain to the tenant that the Overview tab always shows campaign-level
totals regardless of tab filters. The Population tab respects the active time
window and population tier.

---

## Escalation path

| Condition | Escalate to |
|-----------|------------|
| Campaign anchor node missing after graph refresh | Platform engineering |
| Graph query times out at depth ≤ 2 with < 100 nodes | Database infrastructure (query plan regression) |
| `truncated: true` even at `max_nodes=500, max_edges=1500` | Expected; document for tenant |
| Ghost nodes persist after refresh | Platform engineering with node IDs |
