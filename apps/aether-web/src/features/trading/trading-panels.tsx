/**
 * Trading observability panels (WO-18, ADR-015): the Profile "Trading & DeFi"
 * activity list and the Agent 360 trading decisions panel. Both are reported
 * activity; Aether never trades, signs or moves funds. Shown only when
 * ``trading_observability_enabled`` is on.
 */

import {
  Badge, Card, CardContent, CardHeader, CardTitle, ErrorState, LoadingState, TradingActivity, TradingRoute,
  humanizeTradingKind,
} from '@aether/ui';
import { useState } from 'react';
import {
  instrumentLabel, useAgentTrading, useTradingActivity, useTradingEnabled, useTradingReconciliation,
  type AgentTradingView, type TradingReconciliationView,
} from './use-trading';

const WINDOWS: readonly { readonly label: string; readonly days: number | null }[] = [
  { label: '7 days', days: 7 }, { label: '30 days', days: 30 }, { label: '90 days', days: 90 }, { label: 'All', days: null },
];

const PROTECTION_TEXT: Readonly<Record<string, string>> = {
  broker_held: 'Broker-held stop', intended: 'Intended stop only', none: 'No stop',
};

function ReconciliationBody({ view }: { view: TradingReconciliationView }) {
  if (view.state === 'unavailable') {
    return <p className="text-sm text-text-secondary">Reconciliation is unavailable; this does not mean there were no orders.</p>;
  }
  if (view.state === 'suppressed') return <p className="text-sm text-text-secondary">Hidden: consent no longer holds.</p>;
  return (
    <div className="space-y-2">
      {view.orders.length === 0 ? (
        <p className="text-sm text-text-secondary">No reported orders in this window.</p>
      ) : (
      <table className="w-full text-left text-xs" data-testid="trading-reconciliation-table">
        <thead className="text-text-muted">
          <tr><th>Order</th><th>Mode</th><th>Status</th><th>Filled / qty</th><th>Fees</th><th>Protection</th><th>Issues</th></tr>
        </thead>
        <tbody>
          {view.orders.map((order) => (
            <tr key={`${order.provider}:${order.portfolio_id}:${order.order_id}:${order.mode}`} className="border-t border-border-subtle align-top">
              <td className="py-1 font-mono">{order.order_id}{order.instrument ? ` · ${instrumentLabel(order.instrument)}` : ''}</td>
              <td><Badge size="sm">{order.mode}</Badge></td>
              <td>{order.status ?? '—'}</td>
              <td>{order.filled_quantity ?? 'Indeterminate'} / {order.quantity ?? '—'}</td>
              <td>{Object.entries(order.fees).map(([asset, v]) => `${v} ${asset}`).join(', ') || '—'}</td>
              <td>
                {PROTECTION_TEXT[order.protection.kind] ?? order.protection.kind}
                {order.protection.stop_order_id ? ` (${order.protection.stop_order_id})` : ''}
              </td>
              <td>
                {order.issues.length === 0 ? '—' : order.issues.map((issue) => (
                  <Badge key={issue} size="sm" variant="danger">{humanizeTradingKind(issue)}</Badge>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      )}
      {(view.orphan_fills ?? 0) > 0 && (
        <p className="text-xs text-danger">{view.orphan_fills} fill(s) name an order no report described.</p>
      )}
      {(view.fees_incomplete_modes ?? []).length > 0 && (
        <p className="text-xs text-danger">
          Fee totals are incomplete for {view.fees_incomplete_modes!.join(', ')}: an amount exceeds the supported precision.
        </p>
      )}
      <p className="text-xs text-text-muted">
        As reported; not independently verified. Modes are never summed together.
        {view.suppressed ? ` ${view.suppressed} hidden by consent.` : ''}
        {view.truncated ? ' Only the most recent reports were reconciled.' : ''}
      </p>
    </div>
  );
}

/** Reported orders reconciled with their fills, fees and protective stops, over a chosen window. */
export function ProfileTradingReconciliationPanel({ entityId }: { entityId: string }) {
  const enabled = useTradingEnabled();
  const [days, setDays] = useState<number | null>(30);
  const query = useTradingReconciliation(entityId, days);
  if (!enabled) return null;
  return (
    <Card data-testid="profile-trading-reconciliation">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Order reconciliation</CardTitle>
          <div className="flex gap-1" role="group" aria-label="Window">
            {WINDOWS.map((w) => (
              <button
                key={w.label}
                type="button"
                aria-pressed={days === w.days}
                className={`rounded px-2 py-0.5 text-xs ${days === w.days ? 'bg-surface-raised font-medium text-text-primary' : 'text-text-secondary'}`}
                onClick={() => setDays(w.days)}
              >
                {w.label}
              </button>
            ))}
          </div>
        </div>
      </CardHeader>
      <CardContent>
        {query.isLoading && !query.data ? <LoadingState lines={3} />
          : query.error ? <ErrorState title="Reconciliation is unavailable" message={query.error} onRetry={query.refetch} />
            : query.data ? <ReconciliationBody view={query.data} /> : null}
      </CardContent>
    </Card>
  );
}

export function ProfileTradingActivityPanel({ entityId }: { entityId: string }) {
  const enabled = useTradingEnabled();
  const query = useTradingActivity(entityId);
  if (!enabled) return null;
  return (
    <Card data-testid="profile-trading-activity">
      <CardHeader><CardTitle>Reported trading activity</CardTitle></CardHeader>
      <CardContent>
        {query.isLoading && !query.data ? <LoadingState lines={3} />
          : query.error ? <ErrorState title="Trading activity is unavailable" message={query.error} onRetry={query.refetch} />
            : query.data ? (
              <TradingActivity
                state={query.data.state}
                reason={query.data.reason ?? null}
                items={query.data.items.map((item) => ({ ...item, instrument: instrumentLabel(item.instrument) }))}
                suppressed={query.data.suppressed ?? 0}
                truncated={query.data.truncated ?? false}
              />
            ) : null}
      </CardContent>
    </Card>
  );
}

function Counts({ label, counts }: { label: string; counts: Record<string, number> }) {
  const entries = Object.entries(counts);
  if (entries.length === 0) return null;
  return (
    <p className="text-xs text-text-secondary">
      {label}: {entries.map(([key, n]) => `${humanizeTradingKind(key)} ${n}`).join(' · ')}
    </p>
  );
}

function AgentTradingBody({ view }: { view: AgentTradingView }) {
  if (view.state !== 'available') {
    return <TradingActivity state={view.state} reason={view.reason ?? null} items={[]} />;
  }
  return (
    <div className="space-y-3" data-testid="agent-trading">
      <Counts label="Reports by kind" counts={view.summary.by_kind} />
      <Counts label="By mode" counts={view.summary.by_mode} />
      {view.summary.inconsistent_reviews > 0 && (
        <p className="text-xs text-danger" data-testid="agent-trading-inconsistent">
          {view.summary.inconsistent_reviews} decision(s) approved while a gate failed or was stale.
        </p>
      )}
      {(view.summary.inconsistent_orders ?? 0) > 0 && (
        <p className="text-xs text-danger" data-testid="agent-trading-unprotected">
          {view.summary.inconsistent_orders} order(s) reported as needing protection without a broker-held stop.
        </p>
      )}
      {Object.entries(view.summary.order_protection_by_mode ?? {}).map(([mode, counts]) => (
        <Counts key={`protection-${mode}`} label={`Order protection (${mode})`} counts={counts} />
      ))}
      <div className="flex flex-wrap gap-1 text-xs">
        {view.desk_roles.map((role) => <Badge key={`role-${role}`} size="sm">{role}</Badge>)}
        {view.strategies.map((s) => <Badge key={`strategy-${s}`} size="sm" variant="info">{s}</Badge>)}
      </div>
      {view.principals.length > 0 && (
        <p className="text-xs text-text-secondary">
          Acts for: {view.principals.map((p) => `${p.id} (${p.kind})`).join(', ')}
        </p>
      )}
      {view.platforms.length > 0 && (
        <p className="text-xs text-text-secondary">
          Platforms on its routes: {view.platforms.map((p) => p.display_name).join(', ')}
        </p>
      )}
      <ul className="divide-y divide-border-subtle" aria-label="Reported decisions">
        {view.decisions.map((d) => (
          <li key={d.observation_id} className="space-y-1 py-2">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium capitalize">{humanizeTradingKind(d.kind)}</span>
              <Badge size="sm">{d.mode}</Badge>
              {instrumentLabel(d.instrument) && <span className="font-mono text-xs">{instrumentLabel(d.instrument)}</span>}
              {d.consistency?.status === 'inconsistent' && <Badge size="sm" variant="danger">Approved with failing gate</Badge>}
            </div>
            <TradingRoute route={d.route} />
          </li>
        ))}
      </ul>
      <p className="text-xs text-text-muted">As reported by the agent's tools; Aether never executes trades.</p>
    </div>
  );
}

export function AgentTradingPanel({ agentId }: { agentId: string }) {
  const enabled = useTradingEnabled();
  const query = useAgentTrading(agentId);
  if (!enabled) return null;
  return (
    <Card id="trading">
      <CardHeader><CardTitle>Trading decisions</CardTitle></CardHeader>
      <CardContent>
        {query.isLoading && !query.data ? <LoadingState lines={3} />
          : query.error ? <ErrorState title="Agent trading is unavailable" message={query.error} onRetry={query.refetch} />
            : query.data ? <AgentTradingBody view={query.data} /> : null}
      </CardContent>
    </Card>
  );
}
