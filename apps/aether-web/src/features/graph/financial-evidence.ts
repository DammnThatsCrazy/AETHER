import { measurementUnit } from '@aether-app/features/graph/public-measurements';
import { z } from 'zod';
import type { GraphNode } from '@aether-app/components/graph/graph-canvas';

export const recipes = {
  footprint: 'Financial footprint',
  relationships: 'Human and agent relationships',
  wallet: 'Wallet intelligence',
  trace: 'Payment lineage',
  compare: 'Compare activity and costs',
  delegation: 'Delegation audit',
  market: 'Market conditions at execution',
  gaps: 'Evidence gaps',
  outcome: 'Outcome history',
  cost: 'Agent costs and returns',
  exposure: 'Cross-platform exposure',
  reconcile: 'Reconcile sources',
};
export type Recipe = keyof typeof recipes;

const actor = z.object({ id: z.string(), kind: z.string() });
const strings = z.array(z.string());
const evidence = z.object({
  id: z.string(), series_id: z.string(), provider: z.string(), category: z.string(), activity: z.string(),
  receipt_integrity: z.literal('verified').optional(), basis: z.string(), channel: z.string(), observed_at: z.string(), received_at: z.string(),
  public_sample: z.boolean(), approximate: z.boolean(), stage: z.string().nullable(),
  source: z.object({ server: z.string(), integration: z.string(), tool: z.string() }),
  dimensions: z.record(z.string()), metrics: z.record(z.string()), metric_units: z.record(z.string()),
  participants: z.array(actor.extend({ role: z.string() })), freshness: z.string(), conflicting: z.boolean().optional(),
  delegation: z.array(z.object({ human: z.string(), agent: z.string(), status: z.string() })).optional(),
});
export const intelligence = z.object({
  reports: z.array(evidence), gaps: strings.optional(), state: z.string(), truncated: z.boolean(),
  page_cursor: z.string().optional(), next_cursor: z.string().optional(),
  as_of: z.string().optional(), execution_by_aether: z.literal(false),
  groups: z.array(z.object({
    subject: actor, providers: strings, instruments: strings, count: z.number(),
    dependencies: z.array(z.tuple([z.string(),z.string()])),
    flows: z.object({excluded:strings, net:z.array(z.object({
      provider:z.string(),network:z.string().nullable(),instrument:z.string().nullable(),unit:z.string(),amount:z.string(),
    }))}).optional(),
    costs: z.object({
      omitted: strings,
      exclusions: z.array(z.object({ receipt: z.string(), metric: z.string(), reasons: strings })).optional(),
      components: z.array(z.object({ metric: z.string(), amount: z.string(), unit: z.string() })),
    }),
  })).optional(),
  lineage: z.array(z.object({
    first:z.string(),second:z.string(),kind:z.enum(['prior_receipt','shared_reference']),
    across_sources:z.boolean(),reversal:z.boolean(),basis:z.string(),
  })).optional(),
  matches: z.array(z.object({
    role_mismatches:strings.optional(),unit_mismatches:strings.optional(),
    first: z.string(), second: z.string(), state: z.string(), differences: strings, compared: strings,
  })).optional(),
  shared: z.object({ providers: strings, instruments: strings }).optional(),
  outcome: z.object({ reported_stage: z.string().nullable(), causality: z.string(), settlement_verified: z.literal(false) }).optional(),
});

export type Investigation = z.infer<typeof intelligence>;
export type Evidence = z.infer<typeof evidence>;

export function graphActors(nodes: GraphNode[]) {
  return nodes.flatMap(node => {
    const kind = node.kind.toLowerCase() === 'user' ? 'human' : node.kind.toLowerCase();
    return ['agent', 'human', 'wallet', 'organization'].includes(kind)
      ? [{ id: node.id, kind, label: node.label }] : [];
  });
}

export const perspectives = {
  quality: 'Evidence quality', flow: 'Capital flow', exposure: 'Exposure', delegation: 'Delegation',
  cost: 'Agent economics', liquidity: 'Liquidity', risk: 'Risk indicators', provenance: 'Provenance',
  time: 'Time', dependency: 'Dependencies',
};
export type Perspective = keyof typeof perspectives;
export type Marker = { label: string; color: string };
export type EvidenceMap = Map<string,Marker>;

// Preserve sub-millisecond ordering for fills that share a JavaScript timestamp.
export function compareEvents(a: Evidence, b: Evidence) {
  function compareTime(left: string, right: string) {
    const remainder = (value: string) => Number((value.match(/\.(\d+)/)?.[1] || '').padEnd(6, '0').slice(3, 6));
    return Date.parse(left) - Date.parse(right) || remainder(left) - remainder(right);
  }
  return compareTime(a.observed_at, b.observed_at) || compareTime(a.received_at, b.received_at);
}

export function marker(r: Evidence, view: Perspective): Marker | undefined {
  const mark = (label: string, color = '#22d3ee') => ({ label, color });
  const metric = (pattern: RegExp, color: string) => {
    const key = Object.keys(r.metrics).find(k => pattern.test(k));
    if (!key) return;
    // Quote currency does not describe base volume, open interest or risk scores.
    const unit = measurementUnit(r,key) || (/^(bid|ask|best_bid|best_ask|price)$/.test(key) ? r.dimensions.currency : undefined);
    return mark([key, r.approximate ? '≈' : '', r.metrics[key], unit].filter(Boolean).join(' '), color);
  };
  switch (view) {
    case 'quality':
      if (r.conflicting) return mark('Conflicting', '#fb7185');
      if (r.freshness === 'stale') return mark('Stale', '#fbbf24');
      return mark(r.basis + ' · ' + r.freshness, r.freshness === 'unknown' ? '#94a3b8' : '#60a5fa');
    case 'flow': {
      const amount = metric(/^(amount|amount_atomic|net_flow|transfer|volume)/, '#34d399');
      if (!amount) {
        if (r.stage === 'reversed' || r.stage === 'removed') return mark(r.stage, '#fb7185');
        return;
      }
      const party = (role: string) => r.participants.find(p => p.role === role)?.id;
      const direction = party('payer') && party('payee') ? party('payer') + ' → ' + party('payee') : '';
      return mark([direction, r.stage || 'reported', amount.label].filter(Boolean).join(' · '),
        r.stage === 'settled' ? '#34d399' : '#fbbf24');
    }
    case 'exposure': return mark(r.dimensions.instrument || r.dimensions.network || r.provider, '#c084fc');
    case 'delegation': return r.delegation?.length ? mark(r.delegation.map(d => d.status).join(', '), '#fbbf24') : undefined;
    case 'cost': return metric(/cost|commission|revenue|savings|fee|pnl/, '#34d399');
    case 'liquidity': return metric(/liquidity|tvl|open_interest|volume|bid|ask/, '#2dd4bf');
    case 'risk': return metric(/leverage|liquidation|volatility|severity|debt|risk|health_factor/, '#fb7185');
    case 'provenance': return mark(r.provider + ' · ' + r.channel);
    case 'time': return mark(r.observed_at, '#a3e635');
    case 'dependency': return mark(r.source.server + ' · ' + r.source.tool, '#f97316');
  }
}

// Show one latest visible report per series. Never create edges or join shared labels.
export function evidenceMap(rows: Evidence[], view: Perspective): EvidenceMap {
  const marks: EvidenceMap = new Map();
  const seenSeries = new Set<string>();
  for (const r of [...rows].sort((a,b) => compareEvents(b, a))) {
    // A later report can retire a measurement even if it has no metric for this view.
    if (seenSeries.has(r.series_id)) continue;
    seenSeries.add(r.series_id);
    const tag = marker(r, view);
    if (!tag) continue;
    marks.set(r.series_id, tag);
    for (const actor of r.participants) {
      if (!marks.has(actor.id)) marks.set(actor.id, { label: actor.role, color: '#60a5fa' });
    }
  }
  return marks;
}
