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
  portfolio: 'Portfolio and concentration',
  liquidation: 'Liquidation distance',
  lifecycle: 'Payment lifecycle',
  profitability: 'Profitability by source',
  capital: 'Capital movement and attribution',
  control: 'Ownership and control',
  replay: 'Historical graph replay',
  anomalies: 'Unusual activity',
  propagation: 'Price shock or provider failure',
  completeness: 'Source completeness',
};
export type Recipe = keyof typeof recipes;

const actor = z.object({ id: z.string(), kind: z.string() });
const strings = z.array(z.string());
const evidence = z.object({
  id: z.string(), series_id: z.string(), provider: z.string(), category: z.string(), activity: z.string(),
  receipt_integrity: z.literal('verified').optional(), basis: z.string(), channel: z.string(), observed_at: z.string(), received_at: z.string(),
  public_sample: z.boolean(), approximate: z.boolean(), stage: z.string().nullable(),
  source: z.object({ server: z.string(), integration: z.string(), tool: z.string() }),
  dimensions: z.record(z.string(), z.string()), metrics: z.record(z.string(), z.string()), metric_units: z.record(z.string(), z.string()),
  participants: z.array(actor.extend({ role: z.string() })), freshness: z.string(), conflicting: z.boolean().optional(), corroborated: z.boolean().optional(),
  corrected: z.boolean().optional(), is_correction: z.boolean().optional(),
  delegation: z.array(z.object({ human: z.string(), agent: z.string(), status: z.string() })).optional(),
  authority: z.array(z.object({
    agent: z.string(), status: z.enum(['inside', 'outside', 'unknown']), grant: z.string().nullable(), reasons: strings, notes: strings,
  })).optional(),
});
const cell = z.union([z.string(), z.number(), z.boolean(), z.null(), strings]);
const analysisRow = z.object({ receipts: strings }).catchall(cell);
const analysis = z.object({
  kind: z.string(), method: z.string(), reports_considered: z.number(),
  sections: z.record(z.string(), z.array(analysisRow)),
  excluded: z.array(z.object({ receipt: z.string(), reasons: strings }).passthrough()),
  frames: z.array(z.object({ at: z.string(), active: strings, new: strings, visible: strings })).optional(),
});
export const intelligence = z.object({
  analysis: analysis.optional(),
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
    first:z.string(),second:z.string(),kind:z.enum(['prior_receipt','shared_reference','correction']),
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
export type Analysis = z.infer<typeof analysis>;
export type AnalysisRow = z.infer<typeof analysisRow>;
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
  time: 'Time', network: 'Networks and crossings', dependency: 'Dependencies', analysis: 'Analysis result',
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

const returned = new Set(['reversed', 'removed', 'refunded', 'charged_back', 'voided']);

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
      if (r.corrected) return mark('Replaced by a correction', '#94a3b8');
      if (r.conflicting) return mark('Conflicting', '#fb7185');
      if (r.freshness === 'stale') return mark('Stale', '#fbbf24');
      if (r.corroborated) return mark('Corroborated by another source', '#34d399');
      return mark(r.basis + ' · ' + r.freshness, r.freshness === 'unknown' ? '#94a3b8' : '#60a5fa');
    case 'flow': {
      const amount = metric(/^(amount|amount_atomic|net_flow|transfer|volume)/, '#34d399');
      if (!amount) {
        if (r.stage && returned.has(r.stage)) return mark(r.stage, '#fb7185');
        return;
      }
      const party = (role: string) => r.participants.find(p => p.role === role)?.id;
      const direction = party('payer') && party('payee') ? party('payer') + ' → ' + party('payee') : '';
      return mark([direction, r.stage || 'reported', amount.label].filter(Boolean).join(' · '),
        r.stage && returned.has(r.stage) ? '#fb7185' : r.stage === 'settled' ? '#34d399' : '#fbbf24');
    }
    case 'exposure': return mark(r.dimensions.instrument || r.dimensions.network || r.provider, '#c084fc');
    case 'network': {
      const bridge = r.activity === 'bridge_leg';
      return r.dimensions.network ? mark(r.dimensions.network + (bridge ? ' · bridge leg' : ''), bridge ? '#fbbf24' : '#22d3ee') : undefined;
    }
    case 'delegation':
      if (r.authority?.some(a => a.status === 'outside')) return mark('Outside a recorded limit', '#fb7185');
      if (r.authority?.length && r.authority.every(a => a.status === 'inside')) return mark('Within a recorded grant', '#34d399');
      return r.delegation?.length ? mark(r.delegation.map(d => d.status).join(', '), '#fbbf24') : undefined;
    case 'cost': return metric(/cost|commission|revenue|savings|fee|pnl/, '#34d399');
    case 'liquidity': return metric(/liquidity|tvl|open_interest|volume|bid|ask/, '#2dd4bf');
    case 'risk': return metric(/leverage|liquidation|volatility|severity|debt|risk|health_factor/, '#fb7185');
    case 'provenance': return mark(r.provider + ' · ' + r.channel);
    case 'time': return mark(r.observed_at, '#a3e635');
    case 'analysis': return undefined;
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

const show = (value: AnalysisRow[string] | undefined) =>
  value === null || value === undefined ? '' : Array.isArray(value) ? value.join(', ') : String(value);
const join = (...values: (AnalysisRow[string] | undefined)[]) => values.map(show).filter(Boolean).join(' ');

/** Label only what one analysis named. An actor is matched by its full kind and ID. */
export function analysisMap(result: Investigation, frame: number): EvidenceMap {
  const marks: EvidenceMap = new Map();
  const found = result.analysis;
  if (!found) return marks;
  const series = new Map(result.reports.map(r => [r.id, r.series_id]));
  const put = (id: string | undefined, label: string, color: string) => {
    if (id && label && !marks.has(id)) marks.set(id, { label, color });
  };
  const actor = (value: AnalysisRow[string] | undefined) => {
    const text = show(value);
    return text.slice(text.indexOf(':') + 1);
  };
  const rows = (name: string) => found.sections[name] ?? [];
  const receipts = (row: AnalysisRow, label: string, color: string) =>
    row.receipts.forEach(id => put(series.get(id), label, color));
  const current = found.frames?.[frame - 1];
  if (current) {
    current.new.forEach(id => put(id, 'New', '#34d399'));
    current.active.forEach(id => put(id, 'Active', '#22d3ee'));
    current.visible.forEach(id => put(id, 'Earlier activity', '#94a3b8'));
  }
  for (const row of rows('signals')) receipts(row, show(row.signal).replace(/_/g, ' '), '#fb7185');
  for (const row of rows('positions')) {
    receipts(row, row.move_to_liquidation_percent === null ? 'Liquidation price unknown'
      : show(row.move_to_liquidation_percent) + '% to liquidation', row.state === 'open' ? '#fbbf24' : '#fb7185');
  }
  for (const row of rows('lending')) receipts(row, 'Health ' + show(row.health_factor), '#fbbf24');
  for (const row of rows('holdings')) receipts(row, join(row.value ?? row.quantity, row.value ? row.value_unit : row.quantity_unit), '#c084fc');
  for (const row of rows('payments')) {
    const issues = Array.isArray(row.issues) ? row.issues : [];
    receipts(row, issues.length ? issues.join(', ').replace(/_/g, ' ') : show(row.latest_stage).replace(/_/g, ' '),
      issues.length ? '#fb7185' : '#34d399');
  }
  for (const row of rows('direct_exposure')) {
    put(actor(row.actor), join(row.value_change ?? 'Unpriced exposure', row.unit),
      show(row.value_change).startsWith('-') ? '#fb7185' : '#34d399');
  }
  for (const row of rows('affected')) {
    const share = show(row.share_percent);
    put(actor(row.actor), join('Relies on this provider', share && share + '%'),
      Array.isArray(row.alternatives) && row.alternatives.length ? '#fbbf24' : '#fb7185');
  }
  // Without a reported direction, name the networks and draw no arrow.
  for (const row of rows('crossings')) receipts(row, row.from_network
    ? join(row.from_network, '→', row.to_network ?? 'unknown', row.state)
    : join(Array.isArray(row.networks) ? row.networks.join(' and ') : '', '· direction not reported ·', row.state),
    row.state === 'complete' ? '#34d399' : '#fbbf24');
  for (const row of rows('paths')) put(actor(row.to), 'Step ' + show(row.hop) + ' · ' + show(row.dependence_percent) + '%', '#fbbf24');
  for (const row of rows('movements')) {
    put(actor(row.payer), join('Paid', row.amount, row.unit), '#fbbf24');
    put(actor(row.payee), join('Received', row.amount, row.unit), '#34d399');
  }
  for (const row of rows('shared')) {
    put(actor(row.through), 'Connects ' + show(row.agent_count) + ' agents', '#f97316');
    if (Array.isArray(row.agents)) row.agents.forEach(agent => put(actor(agent), 'Shares ' + show(row.link), '#fbbf24'));
  }
  for (const row of rows('recorded')) {
    put(actor(row.from), show(row.relationship), '#c084fc');
    put(actor(row.to), show(row.relationship), '#c084fc');
  }
  if (found.kind === 'completeness') {
    const sources = new Map(rows('sources').map(row => [
      [row.provider, row.integration, row.tool, row.activity].map(show).join('\n'), row]));
    for (const r of result.reports) {
      const row = sources.get([r.provider, r.source.integration, r.source.tool, r.activity].join('\n'));
      const issues = Array.isArray(row?.issues) ? row.issues : [];
      if (row) put(r.series_id, issues.join(', ').replace(/_/g, ' ') || 'Complete reports', issues.length ? '#fbbf24' : '#34d399');
    }
  }
  if (found.kind === 'profitability') {
    for (const row of rows('sources')) receipts(row, join('Net', row.net, row.unit), show(row.net).startsWith('-') ? '#fb7185' : '#34d399');
  }
  return marks;
}
