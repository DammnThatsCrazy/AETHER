import type { ConsentPurpose } from '../types';
import { generateId, now, storage } from '../utils';

interface Decision {
  anonymous_id: string;
  purposes: ConsentPurpose[];
  granted: boolean;
  sdk_decision_at: string;
  snapshot_id: string;
}

/** Ordered device choices. Never derive grants from a restored consent snapshot. */
export class ReceiptSync {
  private pending: Decision[];
  private active?: Promise<boolean>;

  constructor(
    private key: string,
    private install: { endpoint: string; apiKey: string; siteId?: string; headers?: Record<string, string> },
  ) {
    this.pending = this.saved();
  }

  private saved(): Decision[] {
    const saved = storage.get<Decision[]>(this.key);
    return Array.isArray(saved) ? saved.filter((item) =>
      item && typeof item.anonymous_id === 'string' && Array.isArray(item.purposes) &&
      typeof item.granted === 'boolean' && typeof item.sdk_decision_at === 'string' &&
      typeof item.snapshot_id === 'string'
    ) : [];
  }

  private reconcile(): void {
    // Another tab may have made a choice since this instance was initialized.
    for (const choice of this.saved()) {
      if (!this.pending.some((item) => item.snapshot_id === choice.snapshot_id)) this.pending.push(choice);
    }
  }

  get waiting(): boolean {
    this.reconcile();
    return this.pending.length > 0;
  }

  record(anonymousId: string, purposes: ConsentPurpose[], granted: boolean): void {
    if (!anonymousId || !purposes.length) return;
    this.reconcile();
    this.pending.push({
      anonymous_id: anonymousId, purposes: [...new Set(purposes)], granted,
      sdk_decision_at: now(), snapshot_id: generateId(),
    });
    storage.set(this.key, this.pending);
    void this.sync();
  }

  sync(): Promise<boolean> {
    if (!this.waiting) return Promise.resolve(true);
    if (!this.active) {
      this.active = this.drain().finally(() => { this.active = undefined; });
    }
    return this.active;
  }

  private async drain(): Promise<boolean> {
    const { endpoint, apiKey, siteId } = this.install;
    while (this.pending.length) {
      const { anonymous_id, purposes, granted, sdk_decision_at, snapshot_id } = this.pending[0];
      const abort = new AbortController();
      const timeout = setTimeout(() => abort.abort(), 10000);
      try {
        const response = await fetch(endpoint.replace(/\/$/, '') + '/v1/consent/records', {
          method: 'POST', redirect: 'error', keepalive: true, signal: abort.signal,
          headers: {
            Authorization: 'Bearer ' + apiKey, 'Content-Type': 'application/json',
            ...(siteId ? { 'X-Aether-Site': siteId } : {}),
            ...this.install.headers,
          },
          body: JSON.stringify({
            anonymous_id, purposes, granted, sdk_decision_at, snapshot_id,
            mode: 'opt_in', source: 'web_sdk',
          }),
        });
        if (!response.ok) return false;
        const ids = (await response.json())?.data?.authoritative_receipt_ids;
        if (!Array.isArray(ids) || !ids.length || !ids.every((id) => typeof id === 'string' && id)) {
          return false;
        }
        this.pending.shift();
        // A late response from an older instance cannot erase a newer withdrawal.
        const remaining = this.saved().filter((item) => item.snapshot_id !== snapshot_id);
        if (remaining.length) storage.set(this.key, remaining);
        else storage.remove(this.key);
      } catch {
        return false;
      } finally {
        clearTimeout(timeout);
      }
    }
    return true;
  }
}
