import * as z from 'zod/v4';

import { requestAether } from './api.mjs';

// Workstream C domain reads: ad sources, campaigns and AI visibility. Each
// calls an existing tenant route and projects its response here, so the kit
// returns only what an agent needs. None of them triggers a sync or probe.

const MASK = '••••';

export function maskAccount(value) {
  if (value === null || value === undefined) return null;
  const text = String(value);
  if (text.length === 0) return null;
  return text.length <= 4 ? MASK : `${MASK}${text.slice(-4)}`;
}

const nullableString = (value) => (typeof value === 'string' ? value : null);
const nonNegative = (value) => (Number.isInteger(value) && value >= 0 ? value : 0);

// ── Ad sources ───────────────────────────────────────────────────────────

export const adSourcesInput = z.object({}).strict();

function projectAdSource(row) {
  return {
    family: String(row.platform ?? row.connector_type ?? ''),
    account: maskAccount(row.account_id),
    account_masked: true,
    state: nullableString(row.status),
    enabled: row.enabled === true,
    health_status: nullableString(row.health_status),
    last_sync_at: nullableString(row.last_sync_at),
    last_success_at: nullableString(row.last_success_at),
    next_sync_at: nullableString(row.next_sync_at),
    error_count: nonNegative(row.error_count),
  };
}

export function projectAdSources(data = {}) {
  const rows = Array.isArray(data.items) ? data.items : [];
  const items = rows.filter((row) => row && row.is_ad_platform === true).map(projectAdSource);
  const active = items.filter((item) => item.enabled).length;
  const families = [...new Set(items.map((item) => item.family))].sort();
  const sourceStatus = nullableString(data.source_status);
  return {
    items,
    counts: { total: items.length, active, disabled: items.length - active, ad_families: families.length },
    ad_families: families,
    source_status: sourceStatus,
    degraded: sourceStatus === 'missing',
  };
}

export async function getAdSources(_input, env = process.env) {
  const result = await requestAether('/v1/campaign-sources/overview', undefined, env);
  return { ...result, data: projectAdSources(result.data) };
}
