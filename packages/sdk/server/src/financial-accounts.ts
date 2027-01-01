/**
 * Let Aether read an account for you. The server holds the key and does the reading, so a Node service needs
 * no Python and no reader of its own. Reading is all it can do: a key that can trade or move money is refused.
 */
import type { FinancialActor } from './financial-feed';

export interface FinancialSourceState {
  /** `current`, `continues`, `gaps`, `busy`, `refused`, `unavailable`, `unreadable`, `rights_missing` or `consent_missing`. */
  state?: string;
  through: string | null;
  reports: number;
  /** Times that could not be read. They stay named here and are never filled in silently. */
  gaps?: {from: string; until: string}[];
}
export interface FinancialAccount {
  id: string; provider: string; label: string; subject: FinancialActor; status: 'active' | 'paused'; state: string;
  /** `read_only` was confirmed by the provider. `unknown` rests on the person who connected it. */
  access: 'read_only' | 'unknown' | 'no_key';
  history_days: number; created_at: string; checked_at: string | null; sources: Record<string, FinancialSourceState>;
}
export interface FinancialProvider {
  id: string; label: string; key_help: string; key_checked: boolean; needs_key: boolean;
  values: {name: string; label: string; secret: boolean; choices: string[]}[];
}
/** Your authenticated Aether request. It resolves to the JSON body and rejects on an error status. */
export type AetherRequest = (method: 'GET' | 'POST' | 'PATCH' | 'DELETE', path: string, body?: unknown) => Promise<unknown>;

const ROOT = '/v1/observability/financial-accounts';

function one(id: string): string {
  if (!/^[a-f0-9]{32}$/.test(id)) throw new Error('Expected a connection ID');
  return `${ROOT}/${id}`;
}

export async function listFinancialAccounts(request: AetherRequest) {
  return await request('GET', ROOT) as {
    connections: FinancialAccount[]; providers: FinancialProvider[]; schedule_enabled: boolean;
  };
}

/** Send `values` from your secret store. They are never returned. Needs an admin credential, like every change here. */
export async function connectFinancialAccount(request: AetherRequest, account: {
  provider: string; label: string; subject: FinancialActor; values: Record<string, string>; historyDays?: number;
  /** Required where the provider does not say what a key may do (`key_checked` is false). */
  readOnlyConfirmed?: boolean;
}) {
  return await request('POST', ROOT, {
    provider: account.provider, label: account.label, subject: account.subject, values: account.values,
    history_days: account.historyDays ?? 7, read_only_confirmed: account.readOnlyConfirmed ?? false,
  }) as FinancialAccount;
}

/** Read what is new now. While `state` is `continues`, a long history has more to read: call it again. */
export async function syncFinancialAccount(request: AetherRequest, id: string) {
  return await request('POST', `${one(id)}/sync`) as FinancialAccount;
}

/** Pause, resume, or replace the key. */
export async function changeFinancialAccount(request: AetherRequest, id: string, change: {
  status?: 'active' | 'paused'; values?: Record<string, string>; readOnlyConfirmed?: boolean;
}) {
  return await request('PATCH', one(id), {
    ...(change.status ? {status: change.status} : {}), ...(change.values ? {values: change.values} : {}),
    ...(change.readOnlyConfirmed ? {read_only_confirmed: true} : {}),
  }) as FinancialAccount;
}

/** Remove the stored key and stop reading. Reports already received stay. */
export async function disconnectFinancialAccount(request: AetherRequest, id: string) {
  await request('DELETE', one(id));
}
