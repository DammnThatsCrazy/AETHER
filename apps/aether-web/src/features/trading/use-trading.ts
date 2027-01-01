import { useState } from 'react';
import { useCapabilities, useQuery } from '@aether/ui';
import { z } from 'zod';
import { restClient } from '@aether-app/lib/api/rest/client';

/** Trading observability (WO-18, ADR-015). Shapes follow
 *  services/api/identity/profile/trading.py, trading_coverage.py and
 *  connectors/dune_feeder/platform_labels.py; types mirror
 *  packages/shared/trading-profile.ts. Aether observes reported trading; it
 *  never trades, signs or moves funds. */

const party = z.object({ kind: z.string(), id: z.string() });

const routeStep = z.object({
  order: z.number().optional(),
  role: z.string(),
  status: z.string(),
  key_type: z.string().optional(),
  key: z.string().optional(),
  platform: z.object({ platform_id: z.string(), display_name: z.string() }).passthrough().nullable().optional(),
  sources: z.array(z.string()).optional(),
}).passthrough();

// The backend sends the reported instrument as an object (see the intake
// model's Instrument): an asset class plus whichever identifiers were given.
const instrument = z.object({
  asset_class: z.string(),
  symbol: z.string().nullable().optional(),
  chain_id: z.string().nullable().optional(),
  address: z.string().nullable().optional(),
  market_id: z.string().nullable().optional(),
  outcome: z.string().nullable().optional(),
}).passthrough();
export type TradingInstrument = z.infer<typeof instrument>;

/** A short label for a reported instrument: symbol, else market and outcome, else address. */
export function instrumentLabel(value: TradingInstrument | null | undefined): string | null {
  if (!value) return null;
  if (value.symbol) return value.symbol;
  if (value.market_id) return value.outcome ? `${value.market_id} · ${value.outcome}` : value.market_id;
  if (value.address) return value.address.length > 14 ? `${value.address.slice(0, 6)}…${value.address.slice(-4)}` : value.address;
  return null;
}

const observation = z.object({
  observation_id: z.string(),
  kind: z.string(),
  observed_at: z.string(),
  provider: z.string(),
  market_family: z.string(),
  mode: z.string(),
  roles: z.array(z.string()),
  actor: party,
  owner: party.optional(),
  principal: party.nullable().optional(),
  delegation_id: z.string().nullable().optional(),
  strategy_id: z.string().nullable().optional(),
  instrument: instrument.nullable().optional(),
  route: z.array(routeStep),
  details: z.record(z.string(), z.unknown()).optional(),
  consistency: z.object({
    status: z.string(),
    reasons: z.array(z.string()).optional(),
    protection: z.string().optional(),
    checklist: z.object({
      name: z.string(),
      missing_gates: z.array(z.string()).optional(),
      reduced_sizing_for: z.array(z.string()).optional(),
    }).passthrough().optional(),
  }).passthrough().nullable().optional(),
}).passthrough();
export type TradingObservationRow = z.infer<typeof observation>;

const readState = z.enum(['available', 'empty', 'suppressed', 'unavailable']);

export const activitySchema = z.object({
  state: readState,
  reason: z.string().nullable().optional(),
  items: z.array(observation),
  shown: z.number().optional(),
  suppressed: z.number().optional(),
  truncated: z.boolean().optional(),
}).passthrough();
export type TradingActivityView = z.infer<typeof activitySchema>;

export const agentTradingSchema = z.object({
  state: readState,
  reason: z.string().nullable().optional(),
  decisions: z.array(observation),
  strategies: z.array(z.string()),
  desk_roles: z.array(z.string()),
  principals: z.array(party),
  platforms: z.array(z.object({ platform_id: z.string(), display_name: z.string(), roles: z.array(z.string()) }).passthrough()),
  summary: z.object({
    by_kind: z.record(z.string(), z.number()), by_mode: z.record(z.string(), z.number()), inconsistent_reviews: z.number(),
    inconsistent_orders: z.number().optional(),
    order_protection_by_mode: z.record(z.string(), z.record(z.string(), z.number())).optional(),
  }).passthrough(),
  suppressed: z.number().optional(),
  truncated: z.boolean().optional(),
}).passthrough();
export type AgentTradingView = z.infer<typeof agentTradingSchema>;

const rate = z.object({ numerator: z.number(), denominator: z.number(), rate: z.number().nullable() });
export type CoverageRateView = z.infer<typeof rate>;

const sourceCoverage = z.object({
  provider: z.string(),
  attempts: z.number(),
  accepted: z.number(),
  duplicates: rate, conflicts: rate, consent_denied: rate, invalid: rate,
  missing_actor_evidence: rate, unknown_route_steps: rate, ambiguous_route_steps: rate,
  newest_observed_at: z.string().nullable(),
  data_age_seconds: z.number().nullable(),
}).passthrough();
export type SourceCoverageView = z.infer<typeof sourceCoverage>;

const feedCoverage = z.object({
  state: z.string().nullable(),
  rows: z.number().nullable().optional(),
  published_at: z.string().nullable().optional(),
  label_age_seconds: z.number().nullable().optional(),
  last_refresh_at: z.string().nullable().optional(),
  failed_pulls: rate,
}).passthrough();

export const coverageSchema = z.object({
  window_days: z.number(),
  sources: z.array(sourceCoverage),
  label_feeds: z.object({
    tenant_dune: feedCoverage.optional(),
    olympus_dune: feedCoverage.optional(),
    tenant_registry: z.record(z.string(), z.unknown()).nullable().optional(),
  }).passthrough(),
  note: z.string().optional(),
}).passthrough();
export type TradingCoverageView = z.infer<typeof coverageSchema>;

const label = z.object({
  platform_id: z.string(),
  display_name: z.string(),
  category: z.string().optional(),
  group: z.string().optional(),
  source: z.string(),
  aliases: z.array(z.string()).optional(),
  hostnames: z.array(z.string()).optional(),
}).passthrough();
export type PlatformLabelRow = z.infer<typeof label>;

const sourceState = z.object({
  state: z.string(),
  rows: z.number().nullable().optional(),
  published_at: z.string().nullable().optional(),
}).passthrough();

export const platformSearchSchema = z.object({
  items: z.array(label),
  sources: z.record(z.string(), sourceState),
  note: z.string().optional(),
}).passthrough();
export type PlatformSearchView = z.infer<typeof platformSearchSchema>;

export const feedSchema = z.object({
  feed: z.record(z.string(), z.unknown()).nullable().optional(),
  grant: z.record(z.string(), z.unknown()).nullable().optional(),
  sources: z.record(z.string(), sourceState).optional(),
}).passthrough();
export type DuneFeedView = z.infer<typeof feedSchema>;

/** Profile reads answer ``{data: …}``; coverage, search and the feed answer the bare record. */
const enveloped = <T extends z.ZodTypeAny>(schema: T) =>
  z.object({ data: schema }).transform((value) => (value as { data: z.output<T> }).data) as unknown as z.ZodType<z.output<T>>;

function useFlag(name: string): boolean {
  try {
    const { capabilities } = useCapabilities();
    return Boolean(capabilities?.feature_flags?.[name]);
  } catch {
    return false;
  }
}

const reconciledOrder = z.object({
  provider: z.string(),
  portfolio_id: z.string(),
  order_id: z.string(),
  mode: z.string(),
  instrument: instrument.nullable().optional(),
  side: z.string().nullable().optional(),
  status: z.string().nullable().optional(),
  quantity: z.string().nullable().optional(),
  filled_quantity: z.string().nullable(),
  fills: z.number(),
  fees: z.record(z.string(), z.string()),
  protection: z.object({ kind: z.string(), stop_order_id: z.string().nullable().optional(), required: z.boolean() }),
  last_reported_at: z.string(),
  issues: z.array(z.string()),
}).passthrough();

const reconciliationSchema = z.object({
  state: z.enum(['available', 'degraded', 'empty', 'suppressed', 'unavailable']),
  reason: z.string().nullable().optional(),
  window: z.object({
    from_exclusive: z.string().nullable(), to_exclusive: z.string().nullable(), portfolio_id: z.string().nullable(),
  }).passthrough(),
  orders: z.array(reconciledOrder),
  issues: z.record(z.string(), z.number()).optional(),
  orphan_fills: z.number().optional(),
  fills_without_order_id_by_mode: z.record(z.string(), z.number()).optional(),
  fees_by_mode: z.record(z.string(), z.record(z.string(), z.string())).optional(),
  fees_incomplete_modes: z.array(z.string()).optional(),
  suppressed: z.number().optional(),
  truncated: z.boolean().optional(),
}).passthrough();
export type TradingReconciliationView = z.infer<typeof reconciliationSchema>;

export function useTradingEnabled(): boolean {
  return useFlag('trading_observability_enabled');
}

export function useTradingLabelsEnabled(): boolean {
  return useFlag('trading_platform_labels_enabled');
}

const enc = encodeURIComponent;

export function useTradingActivity(entityId: string) {
  const enabled = useTradingEnabled() && Boolean(entityId);
  return useQuery({
    key: `trading-activity:${entityId}`,
    fetcher: () => restClient.get(`/v1/profile/${enc(entityId)}/trading-activity`, enveloped(activitySchema)),
    enabled,
    staleTime: 30_000,
  });
}

/** Orders reconciled with fills, fees and protection; days bounds the window (from now). */
export function useTradingReconciliation(entityId: string, days: number | null = 30) {
  const enabled = useTradingEnabled() && Boolean(entityId);
  return useQuery({
    key: `trading-reconciliation:${entityId}:${days ?? 'all'}`,
    fetcher: () => {
      const from = days ? `?from=${enc(new Date(Date.now() - days * 86_400_000).toISOString())}` : '';
      return restClient.get(`/v1/profile/${enc(entityId)}/trading-reconciliation${from}`, enveloped(reconciliationSchema));
    },
    enabled,
    staleTime: 30_000,
  });
}

export function useAgentTrading(agentId: string) {
  const enabled = useTradingEnabled() && Boolean(agentId);
  return useQuery({
    key: `trading-agent:${agentId}`,
    fetcher: () => restClient.get(`/v1/profile/${enc(agentId)}/agent/trading`, enveloped(agentTradingSchema)),
    enabled,
    staleTime: 30_000,
  });
}

export function useTradingCoverage(days = 30) {
  const enabled = useTradingEnabled();
  return useQuery({
    key: `trading-coverage:${days}`,
    fetcher: () => restClient.get(
      `/v1/observability/external-accounts/trading-observations/coverage?days=${days}`, coverageSchema),
    enabled,
    staleTime: 60_000,
  });
}

export function useTradingPlatforms(q: string) {
  const enabled = useTradingLabelsEnabled();
  return useQuery({
    key: `trading-platforms:${q}`,
    fetcher: () => restClient.get(`/v1/web3/trading-platforms?q=${enc(q)}&limit=50`, platformSearchSchema),
    enabled,
    staleTime: 60_000,
  });
}

export function useDuneFeed() {
  const enabled = useTradingLabelsEnabled();
  return useQuery({
    key: 'trading-dune-feed',
    fetcher: () => restClient.get('/v1/integrations/connectors/dune/platform-feed', feedSchema),
    enabled,
    staleTime: 30_000,
  });
}

function useAction<A extends unknown[], T>(run: (...args: A) => Promise<T>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const call = async (...args: A): Promise<T | null> => {
    setBusy(true);
    setError(null);
    try {
      return await run(...args);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { call, busy, error };
}

const anyBody = z.record(z.string(), z.unknown());

/** Saves the tenant's private Dune label queries (labels only; no trades or people).
 *  ``authorize`` records the signed-in user's approval to import private labels. */
export function useSaveDuneFeed() {
  return useAction((queryIds: string[], authorize: boolean, hourly: boolean) =>
    restClient.put('/v1/integrations/connectors/dune/platform-feed', anyBody,
      { query_ids: queryIds, authorize_private_labels: authorize, hourly }));
}

export function useDuneFeedAction() {
  return useAction((action: 'refresh' | 'revoke') =>
    restClient.post(`/v1/integrations/connectors/dune/platform-feed/${action}`, anyBody, {}));
}

export function useDuneFeedSchedule() {
  return useAction((active: boolean) =>
    restClient.post('/v1/integrations/connectors/dune/platform-feed/schedule', anyBody, { active }));
}

/** Restores a query's previous snapshot; the schedule must be stopped first. */
export function useDuneFeedRollback() {
  return useAction((queryId: string) =>
    restClient.post('/v1/integrations/connectors/dune/platform-feed/rollback', anyBody, { query_id: queryId }));
}
