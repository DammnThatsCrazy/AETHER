import { useState } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, ErrorState, LoadingState, queryCache, useQuery } from '@aether/ui';
import { useMeProfile } from '@aether-app/features/account';
import { api } from '@aether-app/lib/api/endpoints';
import { asList, asRecord, chainName, text } from './campaign-model';

const KEY = 'campaigns:web3-policy';
const SOLANA = 'solana:mainnet';
const KINDS = {
  transfer: ['Transfer', 'Recipient address'],
  swap: ['Swap', 'Router or program address'],
  mint: ['Mint', 'Collection address'],
  stake: ['Stake', 'Staking contract or validator'],
} as const;
type Kind = keyof typeof KINDS;

const EMPTY = { kind: 'transfer' as Kind, chain: '1', contract: '', token: '', asset: '', decimals: '18', goal: false };
const field = 'w-full rounded-md border border-border-default bg-surface-raised px-2 py-1.5 text-sm';

function address(value: string, chain: string): string {
  // EVM addresses are stored in lowercase. Solana addresses are case-sensitive.
  return chain === SOLANA ? value.trim() : value.trim().toLowerCase();
}

/** Which contracts count as campaign results, and how often Aether rechecks the chain. */
export function Web3PolicyCard() {
  const { data, isLoading, error } = useQuery({ key: KEY, fetcher: () => api.campaigns.web3Policy(), staleTime: 30_000 });
  const { data: me } = useMeProfile();
  const [draft, setDraft] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const admin = me?.is_admin ?? false;

  if (isLoading) return <LoadingState lines={3} />;
  if (error) return <ErrorState title="On-chain actions are unavailable" message={String(error)} />;

  const stored = asRecord(asRecord(data).stored);
  const policy = asRecord(stored.policy);
  const routes = asList(policy.routes).map(asRecord);
  const actions = asList(policy.actions).map(asRecord);
  const last = asRecord(stored.last_check);
  const scheduled = asRecord(data).schedule_enabled === true;

  async function write(change: () => Promise<unknown>): Promise<boolean> {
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

  function save(next: { routes?: unknown[]; actions?: unknown[]; enabled?: boolean; interval_minutes?: number }) {
    const { enabled, interval_minutes, ...parts } = next;
    const value = { routes, actions, ...parts };
    if (!value.routes.length && !value.actions.length) return write(() => api.campaigns.deleteWeb3Policy());
    return write(() => api.campaigns.saveWeb3Policy({
      policy: value,
      enabled: enabled ?? stored.enabled ?? true,
      window_hours: stored.window_hours ?? 24,
      interval_minutes: interval_minutes ?? stored.interval_minutes ?? 60,
    }));
  }

  async function add() {
    const token = address(draft.token, draft.chain);
    const saved = await save({ actions: [...actions, {
      kind: draft.kind, chain: draft.chain, contract: address(draft.contract, draft.chain), goal: draft.goal,
      asset: { asset_id: draft.asset.trim(), decimals: Number(draft.decimals), ...(token ? { token } : {}) },
    }] });
    if (saved) setDraft(EMPTY);
  }

  return (
    <Card data-testid="web3-policy">
      <CardHeader>
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-medium text-text-primary">On-chain actions that count</h2>
            <p className="mt-0.5 text-xs text-text-secondary">
              Aether checks each one on the blockchain. It only reads, and never moves funds.
            </p>
          </div>
          <Badge size="sm" variant={scheduled && stored.enabled ? 'success' : 'default'}>
            {!stored.policy ? 'Not set up' : !stored.enabled ? 'Paused' : scheduled ? `Checked every ${text(stored.interval_minutes)} min` : 'Automatic checks off on this server'}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {last.state !== undefined && (
          <p className="text-xs text-text-secondary">
            Last check: {String(last.state).replace(/_/g, ' ')}
            {Object.entries(asRecord(last.counts)).map(([name, count]) => ` · ${text(count)} ${name.replace(/_/g, ' ')}`).join('')}
          </p>
        )}
        {routes.map((r, i) => (
          <div key={`route-${i}`} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span>deBridge {text(r.asset_id)} · {chainName(asRecord(r.source).chain)} → {chainName(asRecord(r.destination).chain)}</span>
            {admin && <Button size="sm" variant="ghost" disabled={busy} aria-label={`Remove bridge ${i + 1}`}
              onClick={() => { void save({ routes: routes.filter((_, n) => n !== i) }); }}>Remove</Button>}
          </div>
        ))}
        {actions.map((a, i) => (
          <div key={`${text(a.kind)}-${text(a.chain)}-${text(a.contract)}-${text(asRecord(a.asset).token)}`} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="min-w-0">
              {KINDS[a.kind as Kind]?.[0] ?? text(a.kind)} · {chainName(a.chain)} · {text(asRecord(a.asset).asset_id)}{a.goal ? ' · conversion' : ''}
              <span className="block break-all font-mono text-xs text-text-secondary">{text(a.contract)}</span>
            </span>
            {admin && <Button size="sm" variant="ghost" disabled={busy} aria-label={`Remove action ${i + 1}`}
              onClick={() => { void save({ actions: actions.filter((_, n) => n !== i) }); }}>Remove</Button>}
          </div>
        ))}
        {admin && stored.policy !== undefined && (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <label className="flex items-center gap-2">
              Check every
              <select className="rounded-md border border-border-default bg-surface-raised p-1.5" disabled={busy}
                value={String(stored.interval_minutes)} onChange={e => { void save({ interval_minutes: Number(e.target.value) }); }}>
                {[...new Set([15, 60, 360, 1440, Number(stored.interval_minutes)])].sort((a, b) => a - b).map(n => <option key={n} value={n}>{n} minutes</option>)}
              </select>
            </label>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => { void save({ enabled: !stored.enabled }); }}>
              {stored.enabled ? 'Pause checks' : 'Resume checks'}
            </Button>
          </div>
        )}
        {admin ? (
          <form className="grid gap-3 border-t border-border-default pt-4 sm:grid-cols-2 lg:grid-cols-3" onSubmit={e => { e.preventDefault(); void add(); }}>
            <label className="text-xs">Action
              <select className={field} value={draft.kind} onChange={e => setDraft({ ...draft, kind: e.target.value as Kind })}>
                {Object.entries(KINDS).map(([kind, [label]]) => <option key={kind} value={kind}>{label}</option>)}
              </select>
            </label>
            <label className="text-xs">Network
              <select className={field} value={draft.chain} onChange={e => setDraft({
                ...draft, chain: e.target.value, ...(draft.token ? {} : { decimals: e.target.value === SOLANA ? '9' : '18' }) })}>
                {['1', '8453', '42161', '10', '137', SOLANA].map(c => <option key={c} value={c}>{chainName(c)}</option>)}
              </select>
            </label>
            <label className="text-xs">{KINDS[draft.kind][1]}
              <input required className={field} value={draft.contract} onChange={e => setDraft({ ...draft, contract: e.target.value })} />
            </label>
            <label className="text-xs">Token address (empty for the network's own coin)
              <input className={field} value={draft.token} onChange={e => setDraft({ ...draft, token: e.target.value })} />
            </label>
            <label className="text-xs">Asset price ID, for example usd-coin
              <input required maxLength={128} className={field} value={draft.asset} onChange={e => setDraft({ ...draft, asset: e.target.value })} />
            </label>
            <label className="text-xs">Decimals
              <input required type="number" min={0} max={36} className={field} value={draft.decimals} onChange={e => setDraft({ ...draft, decimals: e.target.value })} />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={draft.goal} onChange={e => setDraft({ ...draft, goal: e.target.checked })} />
              Counts as a conversion
            </label>
            <div><Button type="submit" size="sm" disabled={busy}>{busy ? 'Saving…' : 'Add action'}</Button></div>
          </form>
        ) : <p className="text-xs text-text-secondary">Only a workspace admin can change these.</p>}
        {failure && <p role="alert" className="text-sm text-danger">{failure}</p>}
      </CardContent>
    </Card>
  );
}
