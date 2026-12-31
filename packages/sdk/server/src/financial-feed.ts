/** Server-only financial mapping. Transport, OAuth and actor bindings stay with the caller. */
import { execFile } from 'node:child_process';
import { resolve } from 'node:path';
import { createHash } from 'node:crypto';

type Fields = Record<string, string>;
export type FinancialActor = {kind: 'human' | 'agent' | 'organization' | 'wallet'; id: string};
export type FinancialScope = {
  tenantId: string; subjects?: Record<string, FinancialActor>; priorIds?: Fields;
};
export interface FinancialFeed {
  provider: string; integration_id: string; server_name: string; tool_name: string;
  category: string; activity: string; rows: string; id_paths: string[]; timestamp: string;
  metrics: Fields; dimensions?: Fields; shape?: string; instrument_path?: string; instruments?: Fields;
  subject_path?: string; subject_alias?: string; role_paths?: Fields;
  stage_path?: string; stages?: Fields; prior_path?: string; max_age_seconds?: number;
  public_sample?: boolean; approximate?: boolean; next_cursor?: string; cursor_arg?: string;
  correlation_namespace?: string; correlation_paths?: string[]; metric_units?: Fields;
  basis?: string; fills_only?: boolean; metric_unit_paths?: Fields; unit_aliases?: Fields;
  /** Metrics a source may omit. A missing value stays missing and never becomes zero. */
  optional_metrics?: string[];
}
export interface FinancialReport {
  provider: string; integration_id: string; server_name: string; tool_name: string;
  category: string; activity: string; tenant_id: string; observed_at: string; record_id: string;
  public_sample: boolean; dimensions: Fields; metrics: Fields; metric_units?: Fields;
  channel: string; correlation_id?: string; stage?: string; subject?: FinancialActor;
  participants?: Record<string, FinancialActor>; prior_observation_id?: string;
  basis?: string; approximate?: boolean; max_age_seconds?: number;
  /** The same connector's earlier record that this report corrects. */
  supersedes_record_id?: string;
}

function check(condition: unknown, reason = 'Invalid financial mapping'): asserts condition {
  if (!condition) throw new Error(reason);
}
function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && !!value && !Array.isArray(value);
}
function own(obj: object, key: string) {
  return Object.prototype.hasOwnProperty.call(obj, key);
}
function read(value: unknown, path: string): unknown {
  if (path === '') return value;
  check(path.startsWith('/') && !/~(?![01])/.test(path));
  for (const part of path.slice(1).split('/')) {
    const key = part.replace(/~1/g, '/').replace(/~0/g, '~');
    if (Array.isArray(value)) {
      check(/^(0|[1-9][0-9]*)$/.test(key) && Number(key) < value.length);
      value = value[Number(key)];
    } else {
      check(object(value) && own(value, key), 'Missing mapped field');
      value = value[key];
    }
  }
  return value;
}
/** An omitted, null or empty source value is absent. */
function absentAt(row: unknown, path: string) {
  let value: unknown;
  try { value = read(row,path); } catch { return true; }
  return value == null || value === '';
}
function key(value: unknown) {
  check((typeof value === 'string' || Number.isSafeInteger(value)) && String(value).trim() && String(value).length <= 512);
  return String(value);
}
function digest(parts: string[]) {
  // Match Python's compact ensure_ascii JSON, including UTF-16 surrogate pairs.
  const ascii = JSON.stringify(parts).replace(/[\u007f-\uffff]/g, c => '\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
  return createHash('sha256').update(ascii).digest('hex');
}
function timestamp(value: unknown) {
  let milliseconds: number;
  let remainder = '';
  if (Number.isSafeInteger(value) || (typeof value === 'string' && /^\d{10}(\d{3})?$/.test(value))) {
    milliseconds = Number(value) * (Number(value) >= 1e12 ? 1 : 1000);
  } else {
    check(typeof value === 'string');
    const iso = value.replace(/ UTC$/, 'Z').replace(' ', 'T');
    const match = /^(\d{4}-\d\d-\d\d)T([01]\d|2[0-3]):\d\d:\d\d(?:\.(\d+))?(Z|[+-]\d\d:\d\d)$/.exec(iso);
    check(match && new Date(match[1]).toISOString().slice(0,10) === match[1], 'Use a zoned timestamp');
    milliseconds = Date.parse(iso);
    remainder = (match[3] ?? '').slice(3,6).padEnd(3,'0');
  }
  check(Number.isFinite(milliseconds));
  const formatted = new Date(milliseconds).toISOString();
  const fraction = formatted.slice(-4,-1) + (remainder || '000');
  return formatted.slice(0,-5) + (fraction === '000000' ? '' : '.'+fraction) + '+00:00';
}
function lookup<T>(allowed: Record<string,T> | undefined, raw: unknown): T {
  const id = key(raw);
  check(allowed && own(allowed,id),'Unmapped local reference');
  return allowed[id];
}
function decimal(value: unknown, approximate: boolean) {
  check(typeof value === 'string' || Number.isSafeInteger(value) ||
    (approximate && typeof value === 'number' && Number.isFinite(value)), 'Use decimal strings or safe integers');
  const text = String(value);
  check(text.length <= 96 && /^-?\d+(?:\.\d+)?(?:[eE][+-]?\d{1,3})?$/.test(text));
  return text;
}
const roles = ['requester','approver','operator','payer','payee','wallet','principal'];
const stages = ['requested','quoted','approved','denied','submitted','pending','partially_filled','filled',
  'confirmed','settled','failed','expired','cancelled','reversed','removed',
  'authorized','captured','voided','refunded','disputed','dispute_won','charged_back'];
const dimension = /^[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}$/;
function validate(feed: FinancialFeed, scope: FinancialScope) {
  check(typeof scope.tenantId === 'string' && scope.tenantId.trim());
  check([feed.provider,feed.integration_id,feed.server_name,feed.tool_name,feed.activity].every(
    value => typeof value === 'string' && /^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$/.test(value)));
  check(['wallet','payment','x402','perpetuals','exchange','blockchain','defi','market','other'].includes(feed.category));
  check(['list','object','values'].includes(feed.shape ?? 'list') && feed.id_paths.length >= 1 && feed.id_paths.length <= 12);
  check([feed.public_sample,feed.fills_only,feed.approximate].every(v => v === undefined || typeof v === 'boolean'));
  check(!feed.approximate || feed.public_sample);
  check(!feed.fills_only || (!feed.stage_path && feed.activity === 'fill' && !feed.public_sample));
  check(!feed.basis || ['source_reported','user_declared','inferred'].includes(feed.basis));
  check(feed.max_age_seconds === undefined || (Number.isSafeInteger(feed.max_age_seconds) &&
    feed.max_age_seconds >= 1 && feed.max_age_seconds <= 31536000));
  check(feed.subject_alias === undefined || (!!feed.subject_alias.trim() && feed.subject_path === undefined));
  check([feed.subject_path,feed.prior_path,feed.stage_path,feed.instrument_path,feed.next_cursor]
    .every(path=>path === undefined || path.startsWith('/')));
  check(!feed.cursor_arg || /^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$/.test(feed.cursor_arg));
  check(!feed.public_sample || !(feed.subject_path || feed.subject_alias || feed.prior_path ||
    Object.keys(feed.role_paths ?? {}).length || feed.correlation_namespace));
  check(!!feed.correlation_namespace === !!feed.correlation_paths?.length && (feed.correlation_paths?.length ?? 0) <= 12);
  check(!!feed.next_cursor === !!feed.cursor_arg);
  check(!!feed.stage_path === !!Object.keys(feed.stages ?? {}).length);
  check(!!feed.instrument_path === !!Object.keys(feed.instruments ?? {}).length);
  check(Object.keys(feed.role_paths ?? {}).every(role => roles.includes(role)));
  const names = Object.keys(feed.metrics);
  check(names.length <= 24 && (names.length || (feed.stage_path && Object.keys(feed.role_paths ?? {}).length)));
  check(names.every(n => /^[a-z][a-z0-9_]{0,39}$/.test(n) &&
    !/password|secret|private_key|api_key|seed_phrase|card_number|access_token|authorization|credential/.test(n)));
  check(feed.optional_metrics === undefined || (Array.isArray(feed.optional_metrics) &&
    new Set(feed.optional_metrics).size === feed.optional_metrics.length && feed.optional_metrics.every(n => names.includes(n))));
  check(Object.keys(feed.metric_units ?? {}).every(n => names.includes(n) && !own(feed.metric_unit_paths ?? {},n)));
  check(Object.keys(feed.metric_unit_paths ?? {}).every(n => names.includes(n)));
  check(!!Object.keys(feed.metric_unit_paths ?? {}).length === !!Object.keys(feed.unit_aliases ?? {}).length);
  check(Object.keys(feed.dimensions ?? {}).every(k => ['currency','rail','network','instrument'].includes(k)));
}

export function mapFinancialPage(feed: FinancialFeed, data: unknown, scope: FinancialScope,
  channel: 'import'|'mcp'|'sdk'|'webhook'|'rpc'|'rest' = 'sdk'): FinancialReport[] {
  validate(feed,scope);
  const input = read(data,feed.rows);
  const rows = feed.shape === 'object' ? [input] : feed.shape === 'values' && object(input) ? Object.values(input) : input;
  check(Array.isArray(rows) && rows.length <= 1000 && (feed.shape !== 'values' || object(input)));
  return rows.map(row => {
    check(object(row));
    const at = (path: string) => read(row,path);
    const actor = (raw: unknown) => {
      const {kind,id} = lookup(scope.subjects,raw);
      check(['human','agent','wallet','organization'].includes(kind) && typeof id === 'string' && id.trim());
      return {kind,id};
    };
    const dimensions = {...feed.dimensions};
    if (feed.instrument_path) dimensions.instrument = lookup(feed.instruments,at(feed.instrument_path));
    const absent = new Set((feed.optional_metrics ?? []).filter(name => absentAt(row,feed.metrics[name])));
    const present = Object.entries(feed.metrics).filter(([name]) => !absent.has(name));
    check(present.length || (feed.stage_path && Object.keys(feed.role_paths ?? {}).length),'no mapped metric is present');
    const units = Object.fromEntries(Object.entries(feed.metric_units ?? {}).filter(([name]) => !absent.has(name)));
    for (const [name,path] of Object.entries(feed.metric_unit_paths ?? {})) {
      if (absent.has(name)) continue;
      units[name] = lookup(feed.unit_aliases,at(path));
    }
    check([...Object.values(dimensions),...Object.values(units)].every(u => typeof u === 'string' && dimension.test(u)));
    const report: FinancialReport = {
      tenant_id: scope.tenantId, provider: feed.provider, integration_id: feed.integration_id,
      server_name: feed.server_name, tool_name: feed.tool_name, category: feed.category, activity: feed.activity,
      public_sample: feed.public_sample ?? false, channel, dimensions,
      record_id: digest(feed.id_paths.map(path => key(at(path)))), observed_at: timestamp(at(feed.timestamp)),
      metrics: Object.fromEntries(present.map(([name,path]) =>
        [name,decimal(at(path),!!feed.approximate)])),
    };
    if (Object.keys(units).length) report.metric_units = units;
    if (feed.correlation_paths?.length) report.correlation_id = digest([feed.correlation_namespace!,
      ...feed.correlation_paths.map(path => key(at(path)))]);
    if (feed.basis && feed.basis !== 'source_reported') report.basis = feed.basis;
    if (feed.approximate) report.approximate = true;
    if (feed.max_age_seconds) report.max_age_seconds = feed.max_age_seconds;
    if (feed.fills_only) report.stage = 'filled';
    if (feed.stage_path) {
      report.stage = lookup(feed.stages,at(feed.stage_path));
      check(stages.includes(report.stage));
    }
    if (feed.subject_alias) report.subject = actor(feed.subject_alias);
    if (feed.subject_path) report.subject = actor(at(feed.subject_path));
    if (Object.keys(feed.role_paths ?? {}).length) {
      report.participants = Object.fromEntries(Object.entries(feed.role_paths!).map(([role,path]) => [role,actor(at(path))]));
      check(!report.participants.wallet || report.participants.wallet.kind === 'wallet');
    }
    if (feed.prior_path) {
      report.prior_observation_id = lookup(scope.priorIds,at(feed.prior_path));
      check(/^[a-f0-9]{32}$/.test(report.prior_observation_id));
    }
    return report;
  });
}

export interface FinancialSession {
  listTools(params: {cursor?: string}): Promise<{tools: {name:string;annotations?:{
    readOnlyHint?:boolean;destructiveHint?:boolean}}[];nextCursor?:string}>;
  callTool(params: {name:string;arguments:Record<string,unknown>}): Promise<unknown>;
}

/** Buffer a bounded read before delivery, so a failed final page can't look complete. */
export async function pullFinancialMcp(session: FinancialSession, feed: FinancialFeed, scope: FinancialScope,
  args: Record<string,unknown> = {}): Promise<FinancialReport[]> {
  validate(feed,scope);
  let cursor: string | undefined;
  for (let i=0; i<20; i++) {
    const listing = await session.listTools(cursor ? {cursor} : {});
    const tool = listing.tools.find(t => t.name === feed.tool_name);
    if (tool) {
      check(tool.annotations?.readOnlyHint === true && !tool.annotations.destructiveHint,'Expected a read-only tool');
      break;
    }
    cursor = listing.nextCursor;
    check(cursor && i < 19,'Read tool unavailable');
  }
  const input = {...args}, seen = new Set<string>(), ids = new Set<string>();
  if (feed.cursor_arg && own(input,feed.cursor_arg)) seen.add(key(input[feed.cursor_arg]));
  const reports: FinancialReport[] = [];
  for (let page=0; page<10; page++) {
    const response = await session.callTool({name:feed.tool_name,arguments:{...input}});
    check(object(response) && !response.isError,'Read failed');
    let data = response.structuredContent;
    if (data == null) {
      const content = response.content;
      check(Array.isArray(content) && content.length === 1 && content[0].type === 'text' &&
        typeof content[0].text === 'string' && content[0].text.length <= 8388608);
      // A text response can lose precision before the mapper sees the metric.
      // On Node 22+ use the reviver source for non-integer decimal tokens.
      data = JSON.parse(content[0].text, (_key: string, value: unknown, context?: {source?:string}) => {
        if (typeof value !== 'number') return value;
        if (context?.source && /[.eE]/.test(context.source)) return context.source;
        check(Number.isSafeInteger(value),'Send decimal strings or safe integers');
        return value;
      });
    }
    for (const report of mapFinancialPage(feed,data,scope,'mcp')) {
      check(!ids.has(report.record_id),'Repeated financial record');
      ids.add(report.record_id);
      reports.push(report);
    }
    if (!feed.next_cursor || !feed.cursor_arg) return reports;
    const next = read(data,feed.next_cursor);
    if (next === null || next === '') return reports;
    check(!seen.has(key(next)),'Repeated cursor');
    seen.add(key(next));
    Object.defineProperty(input,feed.cursor_arg,{value:next,enumerable:true,configurable:true});
  }
  throw new Error('Narrow the financial read');
}

export async function submitFinancialReports(reports: FinancialReport[], tenantId: string,
  post: (path:string, report:FinancialReport) => Promise<unknown>) {
  for (const row of reports) {
    check(row.tenant_id === tenantId && (row.public_sample ?
      !(row.subject || row.participants || row.prior_observation_id || row.correlation_id) :
      !!row.subject || !!Object.keys(row.participants ?? {}).length), 'Review tenant and actor attribution');
  }
  const receipts: {id:string;queued:boolean}[] = [];
  for (const row of reports) {
    const receipt = await post('/v1/observability/mcp/observations',row);
    check(object(receipt) && receipt.tenant_id === tenantId && typeof receipt.observation_id === 'string'
      && /^[a-f0-9]{32}$/.test(receipt.observation_id) &&
      (receipt.graph_mutations_queued === 1 || receipt.graph_mutations_queued === 0), 'Invalid receipt');
    receipts.push({id:receipt.observation_id,queued:receipt.graph_mutations_queued === 1});
  }
  return receipts;
}

export interface FinancialWorkflow {
  /** Local, trusted SDK installation. No paths or flags come from upstream tools. */
  starterRoot: string; plan: string; python?: string;
  mode?: 'preview'|'check'|'send'|'health'|'pause'|'resume'|'accept-schema';
  checkpoint?: string; source?: string;
  history?: {start:string; stop:string; hours?:number; overlapSeconds?:number; lag?:number; recheck?:boolean;
    /** Send changed or removed records as linked revisions. */
    corrections?:boolean};
  signal?: AbortSignal;
}

/** Run one bounded local connector cycle with the same driver and durable state as Python. */
export function runFinancialWorkflow(config: FinancialWorkflow): Promise<{
  ok:boolean; results:unknown[]; status:unknown[];
}> {
  const mode = config.mode ?? 'preview';
  const args = ['-I',resolve(config.starterRoot,'examples/mcp/workflow.py')];
  const management = ['health','pause','resume','accept-schema'].includes(mode);
  check(!(management || mode === 'check') || !config.history);
  check(!config.checkpoint || management || config.history);
  args.push(mode === 'check' ? '--check-plan' : '--plan',resolve(config.plan));
  if (mode === 'send') args.push('--send');
  if (management) {
    check(config.checkpoint);
    args.push('--health',resolve(config.checkpoint));
    if (mode !== 'health') {
      check(config.source && /^[a-zA-Z0-9_-]{1,48}$/.test(config.source));
      args.push('--'+mode,config.source);
    }
  }
  if (config.history) {
    const {start,stop,hours=24,overlapSeconds=0,lag=0} = config.history;
    check(/^\d{4}-/.test(start) && (stop === 'now' || /^\d{4}-/.test(stop)));
    check([hours,overlapSeconds,lag].every(x=>Number.isSafeInteger(x) && x>=0));
    args.push('--backfill',start,stop,'--hours',String(hours),'--overlap-seconds',String(overlapSeconds),'--lag',String(lag));
    if (config.history.recheck) {
      check(config.checkpoint && stop !== "now");
      args.push("--recheck");
    }
    if (config.history.corrections) {
      check(config.checkpoint);
      args.push('--corrections');
    }
    if (config.checkpoint) args.push('--checkpoint',resolve(config.checkpoint));
  }
  const lines = (text:string) => text.trim() ? text.trim().split('\n').map(line=>JSON.parse(line)) : [];
  return new Promise((accept,reject) => {
    execFile(config.python ?? 'python',args,{signal:config.signal,maxBuffer:8388608,encoding:'utf8'},(error,stdout,stderr)=>{
      try {
        if (error && error.code !== 1) throw error;
        const results = management || mode === 'check' ? [JSON.parse(stdout)] : lines(stdout);
        const status = lines(stderr);
        if (error && !results.length && !status.length) throw error;
        accept({ok:!error,results,status});
      } catch {
        reject(new Error('Check the local SDK, connector arguments and read size'));
      }
    });
  });
}
