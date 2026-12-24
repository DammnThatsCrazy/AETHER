/**
 * Adapters from the Profile360 API envelopes to what the profile page shows.
 *
 * Each reads the envelope the backend aggregator actually returns (see
 * `src/test/fixtures/profile360-envelopes.json`, regenerated from the
 * aggregator by `tests/profile360/test_profile_contract_fixtures.py`).
 * A value the API does not report is `null` (shown as not reported), never 0.
 */

type Rec = Record<string, unknown>;

const rec = (v: unknown): Rec => (v && typeof v === 'object' && !Array.isArray(v) ? v as Rec : {});
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const num = (v: unknown): number | null => {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v);
  return null;
};
const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null);

export interface ProfileActivity {
  /** false when the session rollups could not be read: every count is unknown. */
  readonly available: boolean;
  /** false when the read hit its bound: counts are lower bounds. */
  readonly complete: boolean;
  readonly sessions7d: number | null;
  readonly sessions30d: number | null;
  readonly activeDays30d: number | null;
  readonly events30d: number | null;
  readonly avgSessionMs: number | null;
  readonly firstSeenAt: string | null;
  readonly lastSeenAt: string | null;
}

/** `GET /v1/profile/{id}/summary` → `snapshot.activity` (from session rollups). */
export function profileActivity(summary: unknown): ProfileActivity {
  const a = rec(rec(rec(summary).snapshot).activity);
  return {
    available: a.available === true,
    complete: a.complete === true,
    sessions7d: num(a.sessions_7d),
    sessions30d: num(a.sessions_30d),
    activeDays30d: num(a.active_days_30d),
    events30d: num(a.events_30d),
    avgSessionMs: num(a.avg_session_duration_ms),
    firstSeenAt: text(a.first_seen_at),
    lastSeenAt: text(a.last_seen_at),
  };
}

export interface ProfileRewards {
  readonly rewardCount: number | null;
  /** Granted value per unit (currency or points), never summed across units. */
  readonly granted: ReadonlyArray<readonly [unit: string, amount: string]>;
  /** Granted less claimed, expired and revoked, per unit; null when not established. */
  readonly balance: ReadonlyArray<readonly [unit: string, amount: string]> | null;
  /** False when the server read only the latest events: totals are from that sample. */
  readonly complete: boolean;
  readonly campaigns: number | null;
}

const perUnit = (v: unknown) => Object.entries(rec(v)).filter(([, x]) => typeof x === 'string' || typeof x === 'number')
  .map(([unit, x]) => [unit, String(x)] as const);

/** `GET /v1/profile/{id}/rewards` → lifecycle summary. */
export function profileRewards(rewards: unknown): ProfileRewards {
  const r = rec(rewards);
  const s = rec(r.summary);
  const items = list(r.items).map(rec);
  const campaigns = new Set(items.map(i => text(rec(i.metadata).campaign_id)).filter(Boolean));
  return {
    rewardCount: num(s.reward_count),
    granted: perUnit(s.granted),
    // A balance from a truncated read can be wrong (a grant outside the
    // sample with its claim inside reads negative), so it is never shown.
    balance: s.complete === true && s.available_balance != null ? perUnit(s.available_balance) : null,
    complete: s.complete === true,
    campaigns: items.length > 0 ? campaigns.size : null,
  };
}

export interface ProfilePlatform { readonly name: string; readonly eventCount: number | null }

/** `GET /v1/profile/{id}/platforms` → `items` (event counts per platform). */
export function profilePlatforms(platforms: unknown): ProfilePlatform[] {
  return list(rec(platforms).items).map(rec).map(i => ({
    name: text(i.displayLabel) ?? text(i.id) ?? 'unknown',
    eventCount: num(i.interactionCount),
  }));
}

export interface ProfileFinancials {
  /** USD totals; null when any amount has no USD rate (see unpricedCount). */
  readonly inflowUsd: number | null;
  readonly outflowUsd: number | null;
  readonly netUsd: number | null;
  readonly settledUsd: number | null;
  readonly unpricedCount: number;
}

/** `GET /v1/profile/{id}/financials` → `summary` USD rollups. */
export function profileFinancials(financials: unknown): ProfileFinancials {
  const s = rec(rec(financials).summary);
  return {
    inflowUsd: num(s.inflow_usd),
    outflowUsd: num(s.outflow_usd),
    netUsd: num(s.net_usd),
    settledUsd: num(s.settled_usd),
    unpricedCount: num(s.unpriced_count) ?? 0,
  };
}

export interface ProfileJourneyChain {
  readonly id: string;
  readonly journeyCount: number | null;
  readonly startedAt: string | null;
  readonly lastSeenAt: string | null;
  /** The chain envelope reports no completion: always null, never 0%. */
  readonly completionRate: number | null;
}

/** `GET /v1/profile/{id}/journeys` → journey chains. */
export function profileJourneyChains(journeys: unknown): ProfileJourneyChain[] {
  return list(rec(journeys).items).map(rec).map(i => ({
    id: text(i.id) ?? 'journey',
    journeyCount: num(i.journeyCount),
    startedAt: text(rec(i.timestamps).spansStartedAt),
    lastSeenAt: text(rec(i.timestamps).spansLastSeenAt),
    completionRate: num(i.completion_rate),
  }));
}

/** `GET /v1/profile/{id}/wallets` item → its address (the API's `address`). */
export function walletAddress(wallet: unknown): string | null {
  const w = rec(wallet);
  return text(w.address) ?? text(w.wallet_address) ?? text(w.displayLabel);
}
