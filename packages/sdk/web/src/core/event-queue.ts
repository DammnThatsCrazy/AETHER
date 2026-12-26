// =============================================================================
// Aether SDK — EVENT QUEUE (BATCH, FLUSH, RETRY, OFFLINE PERSISTENCE)
// Updated for multi-VM Web3 event types
// =============================================================================

import type { AetherEvent, RetryConfig, ConsentState, BatchHealth } from '../types';
import { ReceiptSync } from '../consent/receipt-sync';
import { storage } from '../utils';
import { EVENT_CONSENT_PURPOSE, MULTI_PURPOSE_EVENTS, isCanonicalEventType } from './generated-consent-map';

export type { BatchHealth } from '../types';

const QUEUE_STORAGE_KEY = 'event_queue';

/**
 * Persisted queues are namespaced by install identity (endpoint, key, site), so
 * an instance initialized for a different install never restores, and then
 * sends under its own credentials, another install's backlog. That happens
 * when the React provider restarts the SDK for a new key or site while events
 * are held after a 401/403. FNV-1a is enough here: the hash only partitions
 * storage, and keeps the raw key out of the storage key name.
 */
function installStorageKey(endpoint: string, apiKey: string, siteId?: string): string {
  const identity = `${endpoint}|${apiKey}|${siteId ?? ''}`;
  let hash = 0x811c9dc5;
  for (let i = 0; i < identity.length; i++) {
    hash ^= identity.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return `${QUEUE_STORAGE_KEY}:${hash.toString(16).padStart(8, '0')}`;
}
const MAX_STORED_EVENTS = 1000;
const SDK_VERSION = '0.1.0-alpha.0'; // synchronized by scripts/bump-sdk-version.sh and scripts/validate_sdk_release_alignment.py

export type DroppedEventReason =
  | 'consent_denied'
  | 'schema_invalid'
  | 'queue_full'
  | 'offline_expired'
  | 'retry_exhausted'
  | 'manifest_blocked'
  | 'unsupported_sdk_version'
  | 'payload_too_large'
  | 'auth_failed'
  | 'shutdown_unflushed';

interface DroppedEventCounts {
  consent_denied: number;
  schema_invalid: number;
  queue_full: number;
  offline_expired: number;
  retry_exhausted: number;
  manifest_blocked: number;
  unsupported_sdk_version: number;
  payload_too_large: number;
  auth_failed: number;
  shutdown_unflushed: number;
}

/**
 * A non-retryable ingestion failure (a non-429 4xx): the batch is malformed or
 * rejected and will never succeed on retry, so it is dropped (with onError)
 * instead of being returned to the queue head where it would block every later
 * event behind it forever.
 */
class TerminalIngestError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = 'TerminalIngestError';
  }
}

/**
 * Raised when a 2xx response body carries no parseable delivery counters
 * (missing/non-JSON body, or JSON without `accepted`/`duplicate(s)`/`rejected`
 * keys). A 2xx only confirms the request was *received* — not that every
 * event in the batch landed — so this is deliberately NOT treated as success.
 *
 * It is just as deliberately NOT a `TerminalIngestError`: this is an
 * unconfirmed outcome, not a rejection, so `flush()`'s catch routes it through
 * the same retryable path as a transient 5xx/network failure (return the
 * batch to the queue head) rather than dropping it.
 *
 * That retry is safe because every web-emitted event's `id` is minted once,
 * at event-creation time (see `enqueueEvent` in ../index.ts), and is never
 * regenerated across requeues/retries — the same event object (and thus the
 * same id) is what gets resent. The backend dedups on that id, so replaying
 * an already-delivered batch is absorbed as a `duplicate`, never a
 * double-write. This mirrors the server SDK's identical fix
 * (packages/sdk/server/src/transport.ts `parseIngestCounters` +
 * packages/sdk/server/src/index.ts flush(), which requeues on `result.ok &&
 * !result.counters` instead of crediting it).
 */
/**
 * The API refused the credential (401/403): a revoked, rotated or
 * misconfigured key. Unlike a malformed batch, the events themselves are
 * fine and will succeed once the key is fixed, so they are held, not dropped:
 * `flush()` returns the batch to the queue head and pauses sending on a slow
 * backoff until a send succeeds again.
 */
class AuthRejectedError extends Error {
  constructor(public readonly status: number, statusText: string) {
    super(`Aether API rejected the credential: ${status} ${statusText}. Events are held and sending is paused until the key is accepted.`);
    this.name = 'AuthRejectedError';
  }
}

class AmbiguousDeliveryError extends Error {
  constructor() {
    super('Aether API: 2xx response with no parseable delivery counters — delivery unconfirmed, not credited');
    this.name = 'AmbiguousDeliveryError';
  }
}

interface QueueConfig {
  endpoint: string;
  apiKey: string;
  /**
   * Site this install is bound to. Sent as `X-Aether-Site` on every batch —
   * including the unload path — because the backend refuses a publishable
   * credential that declares no site. Present whenever the config came from
   * the snippet (see types.ts AetherConfig.siteId).
   */
  siteId?: string;
  batchSize: number;
  flushInterval: number;
  maxQueueSize: number;
  retry: Required<RetryConfig>;
  headers: Record<string, string>;
  onError?: (error: Error, events: AetherEvent[]) => void;
  /** Called after each batch send attempt with round-trip latency and success. */
  onAttempt?: (latencyMs: number, success: boolean) => void;
  /**
   * Called after each processed batch with per-batch health counters
   * (accepted / duplicate / rejected / dropped_by_consent / queue_depth).
   */
  onBatchResult?: (health: BatchHealth) => void;
}

/** First and longest pause after the API rejects the credential (401/403). */
const AUTH_PAUSE_INITIAL_MS = 60_000;
const AUTH_PAUSE_MAX_MS = 15 * 60_000;

/**
 * Event types never evicted when the queue is full: consent records and
 * identity hydration carry state later events depend on, and losing one
 * silently mis-attributes everything after it.
 */
const PROTECTED_EVENT_TYPES: ReadonlySet<string> = new Set(['consent', 'identify']);

const DEFAULT_RETRY: Required<RetryConfig> = {
  maxRetries: 3,
  baseDelay: 1000,
  maxDelay: 30000,
  backoffMultiplier: 2,
};

/** Counters parsed directly from the /v1/batch response body. */
interface IngestCounters {
  accepted: number;
  duplicate: number;
  rejected: number;
}

/**
 * Sensitive property keys scrubbed locally before an event leaves the client.
 * The event->consent-purpose map is registry-derived and imported from
 * ./generated-consent-map (generated by scripts/generate_contracts.py from
 * packages/shared/contracts/event-registry.json) — never hand-maintained here.
 */
const SENSITIVE_KEYS = new Set([
  'privatekey', 'private_key', 'seedphrase', 'seed_phrase', 'mnemonic',
  'secret', 'secretkey', 'secret_key', 'password', 'pin',
  'cardnumber', 'card_number', 'pan', 'cvv', 'cvc', 'cvv2',
  'paymenttoken', 'payment_token', 'authcode', 'auth_code',
]);


/**
 * Depth cap for the recursive scrubber. Real analytics payloads are shallow; a
 * cap keeps a pathologically deep (or adversarial) object from exhausting the
 * call stack. Cycles are handled separately by the ancestor-path guard.
 */
const MAX_SCRUB_DEPTH = 32;

/**
 * Recursively redact sensitive values at EVERY depth. A sensitive key buried in
 * `properties.wallet.recovery.mnemonic` or inside an array element is redacted
 * just like a top-level `mnemonic` — top-level-only scrubbing leaked nested
 * secrets. The scrub is non-mutating (returns fresh objects/arrays); the
 * ancestor `path` set replaces cycle back-references with a `[CYCLE]` marker and
 * `depth` truncates pathological nesting, so the scrubbed tree is always finite,
 * acyclic, and JSON-serializable (a surviving cycle would make the batch send's
 * `JSON.stringify` throw and silently drop every event in it).
 */
function scrubValue(value: unknown, depth: number, path: WeakSet<object>): unknown {
  if (value === null || typeof value !== 'object') return value;
  if (depth >= MAX_SCRUB_DEPTH) return '[TRUNCATED]';
  if (path.has(value as object)) return '[CYCLE]'; // back-reference to an ancestor
  path.add(value as object);
  try {
    if (Array.isArray(value)) {
      return value.map((item) => scrubValue(item, depth + 1, path));
    }
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      out[k] = SENSITIVE_KEYS.has(k.toLowerCase())
        ? '[REDACTED]'
        : scrubValue(v, depth + 1, path);
    }
    return out;
  } finally {
    path.delete(value as object);
  }
}

function scrubSensitiveFields(props: Record<string, unknown>): Record<string, unknown> {
  return scrubValue(props, 0, new WeakSet<object>()) as Record<string, unknown>;
}

export class EventQueue {
  private queue: AetherEvent[] = [];
  /** localStorage key for this install's persisted queue (see installStorageKey). */
  readonly storageKey: string;
  private config: QueueConfig;
  private flushTimer: ReturnType<typeof setInterval> | null = null;
  private isFlushing = false;
  private isDestroyed = false;
  private consent: ConsentState | null = null;
  readonly receipts: ReceiptSync;
  refreshConsent?: () => void;
  private inFlight: AetherEvent[] = [];
  private droppedCounts: DroppedEventCounts = {
    consent_denied: 0,
    schema_invalid: 0,
    queue_full: 0,
    offline_expired: 0,
    retry_exhausted: 0,
    manifest_blocked: 0,
    unsupported_sdk_version: 0,
    payload_too_large: 0,
    auth_failed: 0,
    shutdown_unflushed: 0,
  };
  private lastFlushStatus: 'pending' | 'flushing' | 'success' | 'failed' | 'no_events' = 'no_events';
  /** Epoch ms until which sending is paused after a 401/403; 0 = not paused. */
  private authPausedUntil = 0;
  /** Current auth pause length; doubles per consecutive rejection up to the cap. */
  private authPauseMs = AUTH_PAUSE_INITIAL_MS;
  /** onError fires once per auth incident, not once per retry. */
  private authErrorReported = false;

  constructor(config: Omit<Partial<QueueConfig>, 'retry'> & Pick<QueueConfig, 'endpoint' | 'apiKey'> & { retry?: RetryConfig }) {
    this.config = {
      batchSize: config.batchSize ?? 10,
      flushInterval: config.flushInterval ?? 5000,
      maxQueueSize: config.maxQueueSize ?? 100,
      retry: { ...DEFAULT_RETRY, ...config.retry },
      headers: config.headers ?? {},
      endpoint: config.endpoint,
      apiKey: config.apiKey,
      siteId: config.siteId,
      onError: config.onError,
      onAttempt: config.onAttempt,
      onBatchResult: config.onBatchResult,
    };
    this.storageKey = installStorageKey(config.endpoint, config.apiKey, config.siteId);
    this.receipts = new ReceiptSync(this.storageKey + ':decisions', this.config);
    if (this.receipts.waiting) void this.receipts.sync();
    this.restoreQueue();
    this.startFlushTimer();
    this.setupLifecycleHandlers();
  }

  setConsent(consent: ConsentState): void {
    const previous = this.consent;
    this.consent = consent;
    if (previous && Object.keys(previous).some((key) =>
      previous[key as keyof ConsentState] === true && consent[key as keyof ConsentState] === false
    )) {
      // A later grant must not resurrect unsent events after a withdrawal.
      const allowed = this.filterByConsent(this.queue);
      this.droppedCounts.consent_denied += this.queue.length - allowed.length;
      this.queue = allowed;
      // Mutate the actual send buffer so backoff and requeue cannot revive
      // invalidated events if consent is granted again while a request runs.
      const retained = this.filterByConsent(this.inFlight);
      this.droppedCounts.consent_denied += this.inFlight.length - retained.length;
      this.inFlight.splice(0, this.inFlight.length, ...retained);
      this.persistQueue();
    }
  }

  enqueue(event: AetherEvent): void {
    if (this.isDestroyed) return;
    const safe: AetherEvent = event.properties
      ? ({ ...event, properties: scrubSensitiveFields(event.properties) } as AetherEvent)
      : event;
    this.queue.push(safe);
    this.enforceCap();
    if (this.queue.length >= this.config.batchSize) this.flush();
  }

  /**
   * Hold the queue to `maxQueueSize` by evicting the oldest evictable events
   * (consent and identify are protected). Each eviction is a real drop and is
   * counted as `queue_full`. If every queued event is protected, the oldest is
   * evicted anyway so the bound always holds.
   */
  private enforceCap(): void {
    while (this.queue.length > this.config.maxQueueSize) {
      let index = this.queue.findIndex((e) => !PROTECTED_EVENT_TYPES.has(e.type as string));
      if (index === -1) index = 0;
      this.queue.splice(index, 1);
      this.droppedCounts.queue_full++;
    }
  }

  /** True while sending is paused after the API rejected the credential. */
  isAuthPaused(): boolean {
    return this.authPausedUntil > Date.now();
  }

  /**
   * Public API: get diagnostics including dropped-event counts by reason.
   */
  getDiagnostics(): {
    droppedEvents: DroppedEventCounts;
    queueDepth: number;
    lastFlushStatus: 'pending' | 'flushing' | 'success' | 'failed' | 'no_events';
    authPaused: boolean;
  } {
    return {
      droppedEvents: { ...this.droppedCounts },
      queueDepth: this.queue.length,
      lastFlushStatus: this.lastFlushStatus,
      authPaused: this.isAuthPaused(),
    };
  }

  /**
   * Public API: get current queue depth.
   */
  getQueueDepth(): number {
    return this.queue.length;
  }

  /**
   * Public API: get last flush status.
   */
  getLastFlushStatus(): 'pending' | 'flushing' | 'success' | 'failed' | 'no_events' {
    return this.lastFlushStatus;
  }

  /**
   * Public API: flush the queue immediately.
   */
  async flush(): Promise<void> {
    if (this.isDestroyed) return;
    this.refreshConsent?.();
    // Hold events behind the authoritative decision, including restored batches.
    if (this.receipts.waiting && (!(await this.receipts.sync()) || this.receipts.waiting)) {
      if (this.isDestroyed) return;
      this.lastFlushStatus = 'pending';
      this.persistQueue();
      return;
    }
    this.refreshConsent?.();
    if (this.isFlushing || this.queue.length === 0 || this.isDestroyed) {
      if (this.queue.length === 0) this.lastFlushStatus = 'no_events';
      return;
    }
    // Paused after a 401/403: hold everything until the backoff elapses. The
    // flush timer calls back in, so sending resumes on its own.
    if (this.isAuthPaused()) {
      this.lastFlushStatus = 'pending';
      return;
    }
    this.lastFlushStatus = 'flushing';
    this.isFlushing = true;
    const batch = this.queue.splice(0, this.config.batchSize);
    const allowedEvents = this.filterByConsent(batch);
    const droppedByConsent = batch.length - allowedEvents.length;

    // Consent filtering is intentional — surfaced as its own counter
    if (droppedByConsent > 0) {
      this.droppedCounts.consent_denied += droppedByConsent;
    }

    // Consent filtering is intentional, not an ingestion failure — it is surfaced
    // as its own `dropped_by_consent` health counter, never as a send failure.
    if (allowedEvents.length === 0) {
      this.config.onBatchResult?.({
        accepted: 0,
        duplicate: 0,
        rejected: 0,
        dropped_by_consent: droppedByConsent,
        queue_depth: this.queue.length,
      });
      this.persistQueue();
      this.lastFlushStatus = 'no_events';
      this.isFlushing = false;
      return;
    }

    this.inFlight = allowedEvents;
    const start = Date.now();
    try {
      const counters = await this.sendBatch(allowedEvents);
      this.config.onAttempt?.(Date.now() - start, counters !== null);
      this.config.onBatchResult?.({
        accepted: counters?.accepted ?? 0,
        duplicate: counters?.duplicate ?? 0,
        rejected: counters?.rejected ?? 0,
        dropped_by_consent: batch.length - allowedEvents.length,
        queue_depth: this.queue.length,
      });
      this.persistQueue();
      this.lastFlushStatus = counters ? 'success' : 'no_events';
      if (counters) this.clearAuthPause();
    } catch (error) {
      this.config.onAttempt?.(Date.now() - start, false);
      if (error instanceof AuthRejectedError) {
        // Hold, don't drop: the events are valid; the key is not (yet).
        this.queue.unshift(...allowedEvents);
        this.enforceCap();
        this.persistQueue();
        this.authPausedUntil = Date.now() + this.authPauseMs;
        this.authPauseMs = Math.min(this.authPauseMs * 2, AUTH_PAUSE_MAX_MS);
        if (!this.authErrorReported) {
          this.authErrorReported = true;
          this.config.onError?.(error, allowedEvents);
        }
        this.lastFlushStatus = 'pending';
      } else if (error instanceof TerminalIngestError) {
        this.persistQueue();
        this.config.onError?.(error, allowedEvents);
        this.lastFlushStatus = 'failed';
      } else {
        // Transient failure (network, exhausted 5xx/429, ambiguous 2xx): the
        // batch goes back to the head. Events enqueued while it was in flight
        // may push the queue past its bound, so the cap applies here too.
        this.queue.unshift(...allowedEvents);
        this.enforceCap();
        this.persistQueue();
        this.config.onError?.(error as Error, allowedEvents);
        this.lastFlushStatus = 'pending';
      }
    } finally {
      this.inFlight = [];
      this.isFlushing = false;
      if (this.queue.length >= this.config.batchSize && !this.isAuthPaused() && !this.receipts.waiting) this.flush();
    }
  }

  private clearAuthPause(): void {
    this.authPausedUntil = 0;
    this.authPauseMs = AUTH_PAUSE_INITIAL_MS;
    this.authErrorReported = false;
  }

  get size(): number {
    return this.queue.length;
  }

  destroy(): void {
    this.isDestroyed = true;
    if (this.flushTimer) { clearInterval(this.flushTimer); this.flushTimer = null; }
    if (this.queue.length > 0) {
      // Persist BEFORE the beacon: sendBeacon is fire-and-forget and cannot
      // confirm delivery, so a failed keepalive send must remain recoverable
      // via restoreQueue() on the next load rather than being lost. Events
      // carry a stable id, so a re-send after a beacon that actually succeeded
      // is deduped at the backend (at-least-once beats at-most-once here).
      this.persistQueue();
      if (!this.isAuthPaused()) this.sendBeacon(this.queue);
    }
    this.queue = [];
  }

  // ===========================================================================
  // PRIVATE
  // ===========================================================================

  private filterByConsent(events: AetherEvent[]): AetherEvent[] {
    const consent = this.consent as unknown as Record<string, boolean> | null;

    return events.filter((event) => {
      if ((event.type as string) === 'consent') return true;
      if (!isCanonicalEventType(event.type)) return !consent;
      const multiple = MULTI_PURPOSE_EVENTS[event.type];
      const captured = event.context?.consent as unknown as Record<string, boolean> | undefined;
      if (multiple) {
        return multiple.every((purpose) =>
          consent?.[purpose] === true && (captured == null || captured[purpose] === true)
        );
      }
      const purpose = EVENT_CONSENT_PURPOSE[event.type];
      return captured?.[purpose] !== false && (!consent || consent[purpose] === true);
    });
  }

  private async sendBatch(events: AetherEvent[], retryCount = 0): Promise<IngestCounters | null> {
    // Consent may have changed during backoff. Update the in-flight array
    // so a later failure cannot requeue events dropped on this attempt.
    if (retryCount > 0) {
      if (this.receipts.waiting && !(await this.receipts.sync())) {
        throw new Error('Consent receipt pending');
      }
      this.refreshConsent?.();
      const allowed = this.filterByConsent(events);
      this.droppedCounts.consent_denied += events.length - allowed.length;
      events.splice(0, events.length, ...allowed);
      // The prior HTTP attempt failed and there is no new server acknowledgement.
      if (!events.length) return null;
    }
    const payload = JSON.stringify({
      batch: events,
      sentAt: new Date().toISOString(),
      context: { library: { name: '@aether/sdk', version: SDK_VERSION } },
    });

    const response = await fetch(`${this.config.endpoint}/v1/batch`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${this.config.apiKey}`,
        'X-Aether-SDK': 'web',
        ...(this.config.siteId ? { 'X-Aether-Site': this.config.siteId } : {}),
        ...this.config.headers,
      },
      body: payload,
      keepalive: true,
    });

    if (!response.ok) {
      if (response.status >= 500 && retryCount < this.config.retry.maxRetries) {
        const delay = Math.min(
          this.config.retry.baseDelay * Math.pow(this.config.retry.backoffMultiplier, retryCount),
          this.config.retry.maxDelay
        );
        await this.sleep(delay);
        return this.sendBatch(events, retryCount + 1);
      }

      if (response.status === 429) {
        if (retryCount >= this.config.retry.maxRetries) {
          throw new Error('Rate limited: max retries exceeded');
        }
        const retryAfter = parseInt(response.headers.get('Retry-After') || '5', 10);
        await this.sleep(retryAfter * 1000);
        return this.sendBatch(events, retryCount + 1);
      }

      if (response.status === 401 || response.status === 403) {
        // A credential problem, not a bad batch: hold the events (see flush()).
        throw new AuthRejectedError(response.status, response.statusText);
      }

      if (response.status >= 400 && response.status < 500) {
        // Any other non-429 4xx is a terminal rejection (malformed/poison batch): retrying
        // it forever would block the queue head. Mark it terminal so flush drops it.
        throw new TerminalIngestError(
          response.status,
          `Aether API error: ${response.status} ${response.statusText}`,
        );
      }

      throw new Error(`Aether API error: ${response.status} ${response.statusText}`);
    }

    const counters = await this.parseIngestCounters(response);
    if (!counters) {
      // 2xx but no parseable delivery counters: unconfirmed, not accepted.
      // Throwing (instead of resolving) routes this through flush()'s catch
      // as a retryable outcome rather than the credited-success path.
      throw new AmbiguousDeliveryError();
    }
    return counters;
  }

  /**
   * Parse per-batch acceptance counters from the /v1/batch response body.
   * The backend BatchResponse uses `accepted` / `duplicates` / `rejected`
   * (packages/shared/ingestion-contract.ts). Returns `undefined` when the
   * body is absent, non-JSON, or carries none of those keys — an ambiguous
   * 2xx. Callers MUST NOT treat `undefined` as success: a 2xx only confirms
   * the request was received, not that every event landed, and crediting the
   * whole batch on an ambiguous body would silently hide real drops. See
   * `AmbiguousDeliveryError` for how the caller (`sendBatch`) handles this.
   */
  private async parseIngestCounters(response: Response): Promise<IngestCounters | undefined> {
    try {
      const body = (await response.json()) as Record<string, unknown>;
      const num = (v: unknown): number | undefined =>
        typeof v === 'number' && Number.isFinite(v) ? v : undefined;
      const accepted = num(body['accepted']);
      const duplicate = num(body['duplicate']) ?? num(body['duplicates']);
      const rejected = num(body['rejected']);
      if (accepted !== undefined || duplicate !== undefined || rejected !== undefined) {
        return {
          accepted: accepted ?? 0,
          duplicate: duplicate ?? 0,
          rejected: rejected ?? 0,
        };
      }
    } catch {
      // Body missing / non-JSON — ambiguous; fall through to `undefined`.
    }
    return undefined;
  }

  private sendBeacon(events: AetherEvent[]): boolean {
    this.refreshConsent?.();
    if (this.receipts.waiting) return false;
    // Use fetch with keepalive:true instead of sendBeacon.
    // sendBeacon does not support Authorization headers, which would force
    // the API key into the URL query string — visible in proxy logs and referrer
    // headers. fetch+keepalive is supported in all modern browsers and behaves
    // identically for page-unload scenarios.
    const allowed = this.filterByConsent(events);
    if (allowed.length === 0) return true;
    const payload = JSON.stringify({
      batch: allowed,
      sentAt: new Date().toISOString(),
      context: { library: { name: '@aether/sdk', version: SDK_VERSION } },
    });
    try {
      fetch(`${this.config.endpoint}/v1/batch`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${this.config.apiKey}`,
          'X-Aether-SDK': 'web',
          ...(this.config.siteId ? { 'X-Aether-Site': this.config.siteId } : {}),
          ...this.config.headers,
        },
        body: payload,
        keepalive: true,
      }).catch(() => {
        // Unload flush is best-effort; silently drop if fetch fails.
        // The queue was already cleared by the caller — retries happen
        // via the persistent queue on next page load.
      });
      return true;
    } catch {
      return false;
    }
  }

  private startFlushTimer(): void {
    this.flushTimer = setInterval(() => {
      if (this.queue.length > 0 || this.receipts.waiting) this.flush();
    }, this.config.flushInterval);
  }

  private setupLifecycleHandlers(): void {
    if (typeof window === 'undefined') return;
    window.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden' && this.queue.length > 0) {
        // Persist first: the keepalive beacon is fire-and-forget, so if it fails
        // (network down, or the queue exceeds the browser's ~64KB keepalive cap)
        // the events survive for restoreQueue() on the next page load.
        this.persistQueue();
        // While the credential is rejected a beacon would only be refused too;
        // keep the queue (already persisted) for when the key works again.
        if (this.isAuthPaused()) return;
        const sent = this.sendBeacon(this.queue);
        if (sent) this.queue = [];
        // If beacon rejected, leave queue intact — periodic flush will retry
      }
    });
    window.addEventListener('pagehide', () => {
      if (this.queue.length > 0) {
        this.persistQueue();
        if (this.isAuthPaused()) return;
        const sent = this.sendBeacon(this.queue);
        if (sent) this.queue = [];
      }
    });
    window.addEventListener('online', () => {
      if (this.queue.length > 0 || this.receipts.waiting) this.flush();
    });
  }

  private persistQueue(): void {
    storage.set(this.storageKey, this.queue.slice(0, MAX_STORED_EVENTS));
  }

  private restoreQueue(): void {
    const stored = storage.get<AetherEvent[]>(this.storageKey);
    if (stored && Array.isArray(stored)) {
      this.queue = [...stored, ...this.queue];
      storage.remove(this.storageKey);
      this.enforceCap();
    }
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }
}
