import { z } from 'zod';

export const categories = ['wallet','payment','x402','perpetuals','exchange','blockchain','defi','market','other'] as const;
export const stages = ['requested','quoted','approved','denied','submitted','pending','partially_filled',
  'filled','confirmed','settled','failed','expired','cancelled','reversed','removed',
  'authorized','captured','voided','refunded','disputed','dispute_won','charged_back'] as const;
export const dimensions = ['network', 'instrument', 'rail', 'currency'] as const;

const name = /^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$/;
const code = /^[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}$/;
const sensitive = /private[_ -]?key|api[_ -]?key|secret|password|passwd|mnemonic|seed[_ -]?phrase|authorization|credential|card[_ -]?number|bank[_ -]?account|bearer|session[_ -]?token|(?:access|refresh|auth|payment)[_ -]?token|\b(?:token|pan|cvv|cvc|pin|ssn|iban)\b/i;
const pointer = (value: string) => value.length <= 512 && /^\/[a-zA-Z0-9_.~/ +-]+$/.test(value)
  && !/~(?![01])/.test(value) && !sensitive.test(value.replace(/~1/g,'/').replace(/~0/g,'~'));

export const discovery = z.object({
  name: z.string().regex(name),
  fields: z.array(z.string().regex(name)).max(100),
  required: z.array(z.string().regex(name)).max(100),
  output_examples: z.array(z.string().max(512)).max(80).default([]),
}).strict();

export function rowFields(paths: string[], rows: string, shape: string) {
  const prefix = rows + (shape === 'list' ? '/0/' : '/');
  return paths.filter(p => p.startsWith(prefix)).map(p => p.slice(prefix.length - 1)).filter(pointer);
}

export const blankMetric = { name: '', path: '', unit: '', unitPath: '' };
export const blankPlan = {
  reader: 'export', env: 'SOURCE', file: '', provider: '', integration: '', server: 'local-reader', tool: 'read_export',
  category: 'other', activity: '', scope: 'private', shape: 'list', rows: '', ids: '', timestamp: '',
  metrics: [blankMetric], network: '', instrument: '', rail: '', currency: '',
  stagePath: '', stageValue: '', stage: '', namespace: '', references: '',
  cursor: '', cursorArg: '', start: '', end: '', maxAge: '',
};

export type PlanDraft = typeof blankPlan;
export const example: PlanDraft = {
  ...blankPlan, file: 'sample-fills.json', provider: 'demo_venue', integration: 'demo-01',
  activity: 'fill', category: 'exchange', rows: '/result/fills', ids: '/execution', timestamp: '/at',
  metrics: [
    { name: 'trading_commission', path: '/commission/amount', unit: 'USD', unitPath: '/commission/asset' },
    { name: 'quantity', path: '/size', unit: 'ETH', unitPath: '' },
  ],
  instrument: 'ETH-USD', stagePath: '/status', stageValue: 'complete', stage: 'filled',
};

const paths = (value: string) => value.split(',').map(p => p.trim());
const validKeys = (keys: string[]) => keys.length <= 12 && keys.every(pointer) && new Set(keys).size === keys.length;

// Compile only explicit fields. Discovery may suggest paths but never supplies arguments or values.
export function buildPlan(d: PlanDraft) {
  const remote = d.reader === 'mcp' || d.reader === 'rest';
  if (d.reader === 'rest' && !/^[A-Z][A-Z0-9_]{0,47}$/.test(d.env))
    return { error: 'Use an uppercase environment prefix without credentials.' };
  const isPublic = d.scope === 'public';
  if (!remote && !/^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}\.json$/.test(d.file))
    return { error: 'Use a JSON file name without folders.' };
  if (![d.provider,d.integration,d.activity,d.server,d.tool].every(v => name.test(v) && !sensitive.test(v)))
    return { error: 'Use short source labels with letters, digits, periods, underscores or hyphens.' };
  const ids = paths(d.ids);
  if ((d.rows && !pointer(d.rows)) || !validKeys(ids) || !pointer(d.timestamp))
    return { error: 'Enter row, time and 1–12 distinct ID paths as JSON Pointers. Leave rows blank for the root.' };
  const dims = dimensions.filter(key => d[key]);
  if (!dims.every(key => code.test(d[key])))
    return { error: 'Use short dimension codes without spaces.' };
  if (d.maxAge && (!/^[1-9]\d{0,7}$/.test(d.maxAge) || Number(d.maxAge) > 31536000))
    return { error: 'Use a freshness window of 1–31536000 seconds.' };
  if (d.stagePath || d.stageValue || d.stage) {
    if (!pointer(d.stagePath) || !code.test(d.stageValue) || !d.stage)
      return { error: 'Provide all three status fields or clear them together.' };
  }
  const correlate = !isPublic && (d.namespace || d.references);
  if (correlate && (!name.test(d.namespace) || !validKeys(paths(d.references))))
    return { error: 'A shared event needs a namespace and 1–12 distinct reference paths.' };
  if (remote && (d.cursor || d.cursorArg) && (!pointer(d.cursor) || !name.test(d.cursorArg)))
    return { error: 'Set both the response cursor path and the input argument.' };
  if (remote && (d.start || d.end) && (![d.start, d.end].every(v => name.test(v)) ||
      new Set([d.start,d.end,d.cursorArg]).size !== 3))
    return { error: 'Set distinct start and end arguments, separate from the cursor.' };
  if (!d.metrics.every(m => /^[a-z][a-z0-9_]{0,39}$/.test(m.name) && !sensitive.test(m.name)
    && pointer(m.path) && code.test(m.unit) && (!m.unitPath || pointer(m.unitPath))))
    return { error: 'Give each metric a lowercase name, value path and unit. Omit sensitive fields.' };
  if (new Set(d.metrics.map(m => m.name)).size !== d.metrics.length)
    return { error: 'Choose distinct metric names.' };
  const dynamic = d.metrics.filter(m => m.unitPath);
  if (new Set(dynamic.map(m => m.unit)).size > 1)
    return { error: 'Use one verified unit code per plan. Split different dynamic units into separate feeds.' };
  const feed = {
    provider: d.provider, integration_id: d.integration, server_name: d.server, tool_name: d.tool,
    category: d.category, activity: d.activity, public_sample: isPublic,
    shape: d.shape, rows: d.rows, id_paths: ids, timestamp: d.timestamp,
    metrics: Object.fromEntries(d.metrics.map(m => [m.name, m.path])),
    metric_units: Object.fromEntries(d.metrics.filter(m => !m.unitPath).map(m => [m.name, m.unit])),
    ...(dynamic.length > 0 && {
      metric_unit_paths: Object.fromEntries(dynamic.map(m => [m.name, m.unitPath])),
      unit_aliases: Object.fromEntries(dynamic.map(m => [m.unit, m.unit])),
    }),
    dimensions: Object.fromEntries(dims.map(k => [k,d[k]])),
    ...(d.maxAge && { max_age_seconds: Number(d.maxAge) }),
    ...(d.stage && { stage_path: d.stagePath, stages: { [d.stageValue]: d.stage } }),
    ...(correlate && { correlation_namespace: d.namespace, correlation_paths: paths(d.references) }),
    ...(remote && d.cursor && { next_cursor: d.cursor, cursor_arg: d.cursorArg }),
  };
  const source = remote
    ? { reader: d.reader, ...(d.reader === 'rest' && {env:d.env}), feed, arguments: {}, ...(d.start && { window_args: [d.start, d.end] }) }
    : { reader: 'export', feed, file: d.file };
  return { json: JSON.stringify({ custom: source }, null, 2) };
}

// Suggest names only. Ambiguous attributes, units, parties and shared references need review.
export function suggestFields(tool: z.infer<typeof discovery>) {
  const paths = tool.output_examples.filter(pointer);
  const lists = new Set(paths.filter(path => path.includes('/0/')).map(path => path.split('/0/')[0]!));
  if (lists.size > 1 || paths.length === 0) return;
  const shape = lists.size ? 'list' : 'object';
  const rows = Array.from(lists)[0] ?? '';
  const fields = rowFields(paths,rows,shape);
  const unique = (candidates: string[], pattern: RegExp) => {
    const matches = candidates.filter(key => pattern.test(key));
    return matches.length === 1 ? matches[0]! : '';
  };
  const ids = unique(fields,/^\/(?:id|execution|execution_?id|event_?id|trade_?id|fill_?id|transfer_?id|hash|txid|signature)$/i);
  const timestamp = unique(fields,/^\/(?:ts|at|time|timestamp|block_?time|observed_?at|created_?at|trade_?time)$/i);
  const metrics = ['amount','price','quantity','size','fee','commission','volume','balance','funding_rate',
    'notional','realized_pnl','gas_cost','open_interest','market_cap','liquidity','tvl'].flatMap(name => {
      const path = unique(fields,new RegExp('^/'+name.replace(/_/g,'_?')+'$','i'));
      return path ? [{...blankMetric,name,path}] : [];
    });
  const cursor = unique(paths,/^\/(?:next|next_?cursor|pagination\/next)$/i);
  const cursorArg = unique(tool.fields,/^(cursor|after|page_token)$/i);
  const start = unique(tool.fields,/^(start|since|from|start_time)$/i);
  const end = unique(tool.fields,/^(end|until|to|end_time)$/i);
  if (!metrics.length && !ids && !timestamp) return;
  return {rows,shape,ids,timestamp,metrics:metrics.length ? metrics : [blankMetric],
    cursor:cursorArg ? cursor : '',cursorArg:cursor ? cursorArg : '',
    start:end ? start : '',end:start ? end : ''};
}
