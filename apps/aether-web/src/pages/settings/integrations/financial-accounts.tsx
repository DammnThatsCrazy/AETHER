/**
 * Financial accounts that Aether reads for this workspace.
 *
 * Reading is all it can do. A key that can trade or move money is refused, the
 * key is sent once, and nothing on this page can ever show it again.
 */
import { useState } from 'react';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState, queryCache, useQuery,
} from '@aether/ui';
import { Instant } from '@aether-app/components/instant';
import { useMeProfile } from '@aether-app/features/account';
import { api, type FinancialAccount } from '@aether-app/lib/api/endpoints';

const KEY = 'settings:financial-accounts';
const field = 'w-full rounded-md border border-border-default bg-surface-raised px-2 py-1.5 text-sm';
const KINDS = { human: 'Person', agent: 'Agent', wallet: 'Wallet', organization: 'Organization' };

const STATES: Readonly<Record<string, [string, 'success' | 'warning' | 'danger' | 'default']>> = {
  new: ['Not checked yet', 'default'],
  current: ['Up to date', 'success'],
  continues: ['Reading history', 'default'],
  gaps: ['Some times could not be read', 'warning'],
  busy: ['Provider is busy, will try again', 'warning'],
  refused: ['Provider refused the request', 'danger'],
  unavailable: ['Provider did not answer', 'warning'],
  unreadable: ['Provider sent an unexpected answer', 'danger'],
  rights_missing: ['Permission to use this source was withdrawn', 'danger'],
  consent_missing: ['Consent for financial activity is missing', 'danger'],
  subject_missing: ['Owner no longer exists', 'danger'],
  key_missing: ['Key is missing, add it again', 'danger'],
  not_accepted: ['A record was not accepted', 'danger'],
  failed: ['Check failed', 'danger'],
};
const ACCESS: Readonly<Record<string, string>> = {
  read_only: 'Key can only read, confirmed by the provider',
  unknown: 'Key was confirmed as read-only by the person who connected it',
  no_key: 'Public address, no key',
};

function StateBadge({ state }: { readonly state: string }) {
  const [label, variant] = STATES[state] ?? [state.replace(/_/g, ' '), 'default'];
  return <Badge size="sm" variant={variant}>{label}</Badge>;
}

function Connection({ account, provider, admin, busy, run }: {
  readonly account: FinancialAccount; readonly provider: string; readonly admin: boolean; readonly busy: boolean;
  readonly run: (change: () => Promise<unknown>) => Promise<boolean>;
}) {
  const [asking, setAsking] = useState(false);
  const paused = account.status === 'paused';
  const sources = Object.entries(account.sources);
  const gaps = sources.flatMap(([name, source]) => (source.gaps ?? []).map(gap => ({ name, ...gap })));
  return (
    <Card data-testid="financial-account">
      <CardHeader>
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-medium text-text-primary">{account.label}</h2>
            <p className="mt-0.5 text-xs text-text-secondary">
              {provider} · {KINDS[account.subject.kind as keyof typeof KINDS] ?? account.subject.kind} {account.subject.id}
            </p>
          </div>
          {paused ? <Badge size="sm">Paused</Badge> : <StateBadge state={account.state} />}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-xs text-text-secondary">
          {ACCESS[account.access] ?? account.access}{account.checked_at && <> · Last checked <Instant at={account.checked_at} /></>}
        </p>
        {sources.length > 0 && (
          <details className="text-sm">
            <summary className="cursor-pointer">
              {sources.reduce((sum, [, source]) => sum + source.reports, 0)} reports from {sources.length} {sources.length === 1 ? 'source' : 'sources'}
            </summary>
            <ul className="mt-2 space-y-1">
              {sources.map(([name, source]) => (
                <li key={name} className="flex flex-wrap items-center justify-between gap-2">
                  <span>{name.replace(/-/g, ' ')} · {source.reports} reports{source.through && <> · read up to <Instant at={source.through} /></>}</span>
                  {source.state && <StateBadge state={source.state} />}
                </li>
              ))}
            </ul>
          </details>
        )}
        {gaps.length > 0 && (
          <ul className="text-xs text-text-secondary" aria-label="Times that could not be read">
            {gaps.map(gap => <li key={`${gap.name}-${gap.from}`}>{gap.name.replace(/-/g, ' ')}: <Instant at={gap.from} /> to <Instant at={gap.until} /></li>)}
          </ul>
        )}
        {admin && (
          <div className="flex flex-wrap items-center gap-2">
            {!paused && <Button size="sm" disabled={busy}
              onClick={() => { void run(() => api.graphIntelligence.syncFinancialAccount(account.id)); }}>Check now</Button>}
            <Button size="sm" variant="ghost" disabled={busy}
              onClick={() => { void run(() => api.graphIntelligence.changeFinancialAccount(account.id, { status: paused ? 'active' : 'paused' })); }}>
              {paused ? 'Resume' : 'Pause'}
            </Button>
            {asking ? <>
              <span className="text-xs">Remove the key and stop reading? Reports already received stay.</span>
              <Button size="sm" variant="danger" disabled={busy}
                onClick={() => { void run(() => api.graphIntelligence.disconnectFinancialAccount(account.id)); }}>Disconnect</Button>
              <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Keep</Button>
            </> : <Button size="sm" variant="ghost" disabled={busy} onClick={() => setAsking(true)}>Disconnect…</Button>}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

const EMPTY = { provider: '', label: '', kind: 'human', subject: '', days: '7', confirmed: false, values: {} as Record<string, string> };

export function FinancialAccountsPage() {
  const { data, isLoading, error } = useQuery({ key: KEY, fetcher: () => api.graphIntelligence.financialAccounts(), staleTime: 15_000 });
  const { data: me } = useMeProfile();
  const [draft, setDraft] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');

  if (isLoading) return <LoadingState lines={4} />;
  if (error || !data) return <ErrorState title="Financial accounts are unavailable" message={String(error)} />;

  const admin = me?.is_admin ?? false;
  const provider = data.providers.find(p => p.id === draft.provider);
  const label = (id: string) => data.providers.find(p => p.id === id)?.label ?? id;

  async function run(change: () => Promise<unknown>): Promise<boolean> {
    setBusy(true);
    setFailure('');
    try {
      await change();
      return true;
    } catch (e) {
      setFailure(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      queryCache.invalidatePrefix(KEY);
      setBusy(false);
    }
  }

  async function connect() {
    if (!provider) return;
    const values = Object.fromEntries(provider.values.map(v => [v.name, draft.values[v.name] ?? v.choices[0] ?? '']));
    const done = await run(() => api.graphIntelligence.connectFinancialAccount({
      provider: provider.id, label: draft.label, subject: { kind: draft.kind, id: draft.subject.trim() }, values,
      history_days: Number(draft.days), read_only_confirmed: draft.confirmed,
    }));
    if (done) setDraft(EMPTY);
  }

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-lg font-semibold text-text-primary">Financial accounts</h1>
        <p className="mt-1 text-sm text-text-secondary">
          Aether reads trades, balances and payments from these accounts. It can never trade or move money.
          {data.schedule_enabled ? ' New activity is read every hour.' : ' Automatic checks are off on this server, so use Check now.'}
        </p>
      </header>
      {failure && <p role="alert" className="text-sm text-danger">{failure}</p>}
      {data.connections.length === 0 && (
        <EmptyState title="No accounts connected" description="Connect an exchange, a wallet or a payment provider." />
      )}
      {data.connections.map(account => (
        <Connection key={account.id} account={account} provider={label(account.provider)} admin={admin} busy={busy} run={run} />
      ))}
      {admin ? (
        <Card>
          <CardHeader><CardTitle>Connect an account</CardTitle></CardHeader>
          <CardContent>
            <form className="grid gap-3 sm:grid-cols-2" autoComplete="off" onSubmit={e => { e.preventDefault(); void connect(); }}>
              <label className="text-xs">Provider
                <select required className={field} value={draft.provider}
                  onChange={e => setDraft({ ...draft, provider: e.target.value, values: {}, confirmed: false })}>
                  <option value="">Choose…</option>
                  {data.providers.map(p => <option key={p.id} value={p.id}>{p.label}</option>)}
                </select>
              </label>
              <label className="text-xs">Name for this account
                <input required maxLength={80} className={field} value={draft.label} onChange={e => setDraft({ ...draft, label: e.target.value })} />
              </label>
              <label className="text-xs">Belongs to
                <select className={field} value={draft.kind} onChange={e => setDraft({ ...draft, kind: e.target.value })}>
                  {Object.entries(KINDS).map(([kind, name]) => <option key={kind} value={kind}>{name}</option>)}
                </select>
              </label>
              <label className="text-xs">Their Aether ID
                <input required maxLength={256} className={field} value={draft.subject} onChange={e => setDraft({ ...draft, subject: e.target.value })} />
              </label>
              {provider?.values.map(v => (
                <label key={v.name} className="text-xs">{v.label}
                  {v.choices.length ? (
                    <select className={field} value={draft.values[v.name] ?? v.choices[0]}
                      onChange={e => setDraft({ ...draft, values: { ...draft.values, [v.name]: e.target.value } })}>
                      {v.choices.map(choice => <option key={choice}>{choice}</option>)}
                    </select>
                  ) : (
                    <input required className={field} type={v.secret ? 'password' : 'text'} autoComplete={v.secret ? 'new-password' : 'off'}
                      spellCheck={false} value={draft.values[v.name] ?? ''}
                      onChange={e => setDraft({ ...draft, values: { ...draft.values, [v.name]: e.target.value } })} />
                  )}
                </label>
              ))}
              <label className="text-xs">Days of history
                <input required type="number" min={1} max={30} className={field} value={draft.days} onChange={e => setDraft({ ...draft, days: e.target.value })} />
              </label>
              {provider?.needs_key && (
                <div className="space-y-2 text-xs text-text-secondary sm:col-span-2">
                  <p>{provider.key_help} {provider.key_checked
                    ? 'Aether asks the provider what the key may do and refuses one that can trade or move money.'
                    : 'This provider does not tell Aether what the key may do.'}</p>
                  {!provider.key_checked && (
                    <label className="flex items-center gap-2 text-sm text-text-primary">
                      <input required type="checkbox" checked={draft.confirmed} onChange={e => setDraft({ ...draft, confirmed: e.target.checked })} />
                      I checked that this key can only read
                    </label>
                  )}
                </div>
              )}
              <div className="sm:col-span-2"><Button type="submit" disabled={busy || !provider}>{busy ? 'Working…' : 'Connect'}</Button></div>
            </form>
          </CardContent>
        </Card>
      ) : <p className="text-xs text-text-secondary">Only a workspace admin can connect or change accounts.</p>}
    </div>
  );
}
