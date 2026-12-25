// =============================================================================
// Origin reporting: who started a piece of agent work, how it ran, which model
// answered, which requests it made, and what they changed.
//
// Each step is one record, linked to the step before it, sent to
// POST /v1/observability/agent/origins/records. Wrap the calls your agent makes
// in `run.call(...)` and the chain is reported for you, with Aether's own
// receipt attached when the answer carried one.
//
//   const origins = new OriginReporter({ endpoint, apiKey, namespace: 'shop-bot/prod-1' });
//   const run = origins.start({ issuer, producer: 'shop-bot', triggerKind: 'schedule' });
//   const { value, entry } = await run.call({ destination: 'shop', protocol: 'https' }, (requestId) => order(requestId));
//   run.effect(entry, { resourceNamespace: 'shop:orders', objectId: value.id, result: 'created' });
//   await origins.flush();
//
// Nothing here decides anything: a report that cannot be sent waits, and never
// fails or delays the work itself. No prompts, answers or arguments are taken.
// The Python twin is packages/sdk/python/aether_agentic/origin.py; both make the
// records in tests/fixtures/origin/reporter-v1.json.
// =============================================================================

import { createHash, randomUUID } from 'node:crypto';
import { existsSync, readFileSync, renameSync, writeFileSync } from 'node:fs';

const PATH = '/v1/observability/agent/origins/records';
/** An unsent record waits; past this many, the oldest is dropped and counted. */
const MAX_WAITING = 10_000;

export type TriggerKind = 'human' | 'schedule' | 'event' | 'agent';
export type EntryStatus = 'accepted' | 'rejected' | 'timed_out' | 'retried';
export type ParentRelation = 'initiated_by' | 'child_of' | 'invoked_in' | 'entered_from' | 'effect_of';

export interface OriginRecord {
  origin_schema_version: '1';
  kind: 'initiation' | 'run' | 'model_invocation' | 'application_entry' | 'effect';
  record_id: string;
  occurred_at: string;
  parent_refs: Array<{ relation: ParentRelation; ref: string }>;
  [field: string]: unknown;
}

export interface OriginReporterConfig {
  endpoint: string;
  apiKey: string;
  /**
   * Names this installation: application plus account, device or instance. Two
   * installations that count their own work from 1 then never share a record.
   */
  namespace: string;
  /** Keep unsent records in this file, so a restart does not lose them. */
  spoolFile?: string;
  timeoutMs?: number;
  fetch?: typeof fetch;
  now?: () => Date;
}

export interface StartOptions {
  issuer: string;
  producer: string;
  triggerKind: TriggerKind;
  runId?: string;
  rootTask?: string;
  taskToken?: string;
  agent?: string;
  role?: string;
  grantRef?: string;
  instanceId?: string;
  applicationId?: string;
  workspace?: string;
  surface?: string;
  session?: string;
  turn?: string;
  externalSubject?: string;
  accountMappingRef?: string;
}

/** What a run hands to an agent in another process, so its work stays linked. */
export interface RunContext {
  root_task: string;
  run_id: string;
  run_record_id: string;
}

export interface ChildOptions {
  runId?: string;
  agent?: string;
  role?: string;
  grantRef?: string;
  instanceId?: string;
  childRef?: string;
  childTask?: string;
  taskToken?: string;
}

export interface ModelCall {
  actionId: string;
  invocationId: string;
  requestedModel?: string;
  /** Only what the provider's own answer named. Leave it out when it named none. */
  servedModel?: string;
  revision?: string;
  runtime?: string;
  failover?: string[];
  retries?: number;
  provider?: string;
  wireProtocol?: string;
  endpoint?: string;
  providerResponseId?: string;
  finishReason?: string;
}

/** The destination of a request to Aether itself. A receipt confirms only the caller of that destination. */
export const AETHER_API = 'aether-api';

export interface CallTarget {
  destination: string;
  protocol: string;
  capability?: string;
  authenticatedCaller?: string;
  taskRef?: string;
  /** The model answer that asked for this request, as `model` returned it. */
  askedBy?: string;
  /** 1 for the first try. Every try is its own record. */
  attempt?: number;
  requestId?: string;
}

export interface EffectReport {
  resourceNamespace: string;
  objectId: string;
  result: string;
  revision?: string;
  operationId?: string;
  receiptId?: string;
}

export interface OriginHealth {
  sent: number;
  /** Records waiting to be sent. */
  waiting: number;
  /** Records Aether refused, or already held with other content. They are not sent again. */
  refused: number;
  /** Records lost because too many were waiting, or the file could not be read. */
  dropped: number;
}

/** The same step always has the same ID, so sending it twice is one step. */
export function originRecordId(namespace: string, runId: string, kind: string, ...local: Array<string | number>): string {
  const digest = createHash('sha256').update([namespace, runId, kind, ...local].join('\u001f'), 'utf8').digest('hex');
  return `${kind}.${digest.slice(0, 40)}`;
}

function present(fields: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(fields).filter(([, value]) => value !== undefined && value !== null));
}

interface Answer { requestId?: string; receipt?: string; status: EntryStatus }

/** Reads only what an answer says about itself: its request ID, its receipt and whether it was refused. */
function readAnswer(value: unknown): Answer {
  const answer = (value ?? {}) as Record<string, any>;
  const header = typeof answer.headers?.get === 'function'
    ? (name: string): string | undefined => answer.headers.get(name) ?? undefined
    : () => undefined;
  const interaction = answer.interaction ?? answer.structuredContent?.interaction ?? {};
  const refused = (typeof answer.status === 'number' && answer.status >= 400) || answer.isError === true;
  return {
    requestId: header('x-correlation-id') ?? header('x-request-id') ?? interaction.api_request_id ?? interaction.request_id,
    receipt: header('x-aether-origin-receipt') ?? interaction.origin_receipt,
    status: refused ? 'rejected' : 'accepted',
  };
}

export class OriginRun {
  constructor(
    private readonly reporter: OriginReporter,
    readonly context: RunContext,
    private readonly taskToken?: string,
  ) {}

  private add(kind: OriginRecord['kind'], local: Array<string | number>, relation: ParentRelation, refs: string[],
    fields: Record<string, unknown>): string {
    return this.reporter.add(kind, this.context.run_id, local, refs.map((ref) => ({ relation, ref })), { ...fields, task_token: this.taskToken });
  }

  /** Another agent, or another go, working for this run. */
  child(options: ChildOptions = {}): OriginRun {
    return this.reporter.join(this.context, { taskToken: this.taskToken, ...options });
  }

  /** One model answer. */
  model(call: ModelCall): string {
    return this.add('model_invocation', [call.invocationId], 'invoked_in', [this.context.run_record_id], {
      action_id: call.actionId, invocation_id: call.invocationId, requested_model: call.requestedModel,
      served_model: call.servedModel, revision: call.revision, runtime: call.runtime,
      failover: call.failover?.length ? call.failover : undefined, retries: call.retries, provider: call.provider,
      wire_protocol: call.wireProtocol, endpoint: call.endpoint, provider_response_id: call.providerResponseId,
      finish_reason: call.finishReason,
    });
  }

  /** One request that already happened. Prefer `call`, which reports it for you. */
  entry(target: CallTarget & { requestId: string; status: EntryStatus; receipt?: string }): string {
    const attempt = target.attempt ?? 1;
    const from = [this.context.run_record_id, ...(target.askedBy ? [target.askedBy] : [])];
    return this.add('application_entry', [target.requestId, attempt], 'entered_from', from, {
      destination: target.destination, protocol: target.protocol, request_id: target.requestId, status: target.status,
      authenticated_caller: target.authenticatedCaller, task_ref: target.taskRef, capability: target.capability,
      receipt: target.receipt, attempt,
    });
  }

  /**
   * Make one request and report it. `make` is given a request ID to send as
   * `X-Correlation-ID`. The answer is returned as it came, and an error is
   * thrown on as it came: `rejected` when it carries an answer's status,
   * `timed_out` when no answer arrived.
   */
  async call<T>(target: CallTarget, make: (requestId: string) => Promise<T> | T): Promise<{ value: T; entry: string }> {
    const requestId = target.requestId ?? randomUUID();
    let value: T;
    try {
      value = await make(requestId);
    } catch (error) {
      const failed = (error ?? {}) as { status?: unknown; requestId?: unknown };
      this.entry({
        ...target, status: typeof failed.status === 'number' ? 'rejected' : 'timed_out',
        requestId: typeof failed.requestId === 'string' ? failed.requestId : requestId,
      });
      throw error;
    }
    const answer = readAnswer(value);
    return {
      value,
      entry: this.entry({ ...target, status: answer.status, receipt: answer.receipt, requestId: answer.requestId ?? requestId }),
    };
  }

  /** What a request changed, as this application says it. Only the system that holds the object can confirm it. */
  effect(entry: string, effect: EffectReport): string {
    return this.add('effect', [effect.resourceNamespace, effect.objectId, effect.operationId ?? effect.result, effect.revision ?? ''],
      'effect_of', [entry], {
        resource_namespace: effect.resourceNamespace, object_id: effect.objectId, result: effect.result,
        revision: effect.revision, operation_id: effect.operationId, receipt_id: effect.receiptId,
      });
  }
}

export class OriginReporter {
  private waiting: OriginRecord[] = [];
  private flushing?: Promise<OriginHealth>;
  private counts = { sent: 0, refused: 0, dropped: 0 };

  constructor(private readonly config: OriginReporterConfig) {
    if (!config.namespace) throw new Error('OriginReporter needs a namespace naming this installation');
    this.load();
  }

  /** Work somebody or something started. */
  start(options: StartOptions): OriginRun {
    const runId = options.runId ?? randomUUID();
    const started = this.add('initiation', runId, [], [], {
      issuer: options.issuer, producer: options.producer, trigger_kind: options.triggerKind,
      application_id: options.applicationId, workspace: options.workspace, surface: options.surface,
      session: options.session, turn: options.turn, external_subject: options.externalSubject,
      account_mapping_ref: options.accountMappingRef, task_token: options.taskToken,
    });
    const rootTask = options.rootTask ?? runId;
    const recordId = this.add('run', runId, [], [{ relation: 'initiated_by', ref: started }], {
      root_task: rootTask, run_id: runId, agent: options.agent, role: options.role, grant_ref: options.grantRef,
      instance_id: options.instanceId, task_token: options.taskToken,
    });
    return new OriginRun(this, { root_task: rootTask, run_id: runId, run_record_id: recordId }, options.taskToken);
  }

  /** Go on for a run in another process, from the context it handed over. */
  join(parent: RunContext, options: ChildOptions = {}): OriginRun {
    const runId = options.runId ?? randomUUID();
    const recordId = this.add('run', runId, [], [{ relation: 'child_of', ref: parent.run_record_id }], {
      root_task: parent.root_task, run_id: runId, parent_task: parent.run_id, child_task: options.childTask,
      child_ref: options.childRef, agent: options.agent, role: options.role, grant_ref: options.grantRef,
      instance_id: options.instanceId, task_token: options.taskToken,
    });
    return new OriginRun(this, { root_task: parent.root_task, run_id: runId, run_record_id: recordId }, options.taskToken);
  }

  /** @internal */
  add(kind: OriginRecord['kind'], runId: string, local: Array<string | number>, parents: OriginRecord['parent_refs'],
    fields: Record<string, unknown>): string {
    const recordId = originRecordId(this.config.namespace, runId, kind, ...local);
    this.waiting.push({
      origin_schema_version: '1', kind, record_id: recordId,
      occurred_at: (this.config.now?.() ?? new Date()).toISOString(), parent_refs: parents, ...present(fields),
    });
    while (this.waiting.length > MAX_WAITING) {
      this.waiting.shift();
      this.counts.dropped += 1;
    }
    this.save();
    return recordId;
  }

  /** The records not sent yet, oldest first. */
  pending(): OriginRecord[] {
    return [...this.waiting];
  }

  health(): OriginHealth {
    return { ...this.counts, waiting: this.waiting.length };
  }

  /** Send what is waiting, oldest first. Stops, and keeps the rest, when Aether cannot be reached. */
  flush(): Promise<OriginHealth> {
    this.flushing ??= this.send().finally(() => { this.flushing = undefined; });
    return this.flushing;
  }

  private async send(): Promise<OriginHealth> {
    while (this.waiting.length > 0) {
      const record = this.waiting[0];
      const status = await this.post(record);
      const done = status >= 200 && status < 300;
      // No answer, a busy server or a key that is not accepted yet: the record is still good.
      if (!done && (status === 0 || status >= 500 || [401, 403, 404, 408, 429].includes(status))) break;
      this.counts[done ? 'sent' : 'refused'] += 1;
      // A full queue may have dropped it while it was on its way.
      if (this.waiting[0] === record) this.waiting.shift();
      this.save();
    }
    return this.health();
  }

  private async post(record: OriginRecord): Promise<number> {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), this.config.timeoutMs ?? 10_000);
    try {
      const answer = await (this.config.fetch ?? fetch)(`${this.config.endpoint.replace(/\/+$/, '')}${PATH}`, {
        method: 'POST', signal: abort.signal, body: JSON.stringify(record),
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.config.apiKey}` },
      });
      return answer.status;
    } catch {
      return 0;
    } finally {
      clearTimeout(timer);
    }
  }

  private load(): void {
    const file = this.config.spoolFile;
    if (!file || !existsSync(file)) return;
    for (const line of readFileSync(file, 'utf8').split('\n').filter(Boolean)) {
      try {
        this.waiting.push(JSON.parse(line) as OriginRecord);
      } catch {
        this.counts.dropped += 1;
      }
    }
  }

  private save(): void {
    const file = this.config.spoolFile;
    if (!file) return;
    try {
      writeFileSync(`${file}.tmp`, this.waiting.map((record) => `${JSON.stringify(record)}\n`).join(''), { mode: 0o600 });
      renameSync(`${file}.tmp`, file);
    } catch {
      // A full disk must not stop the work; the records are still in memory.
    }
  }
}
