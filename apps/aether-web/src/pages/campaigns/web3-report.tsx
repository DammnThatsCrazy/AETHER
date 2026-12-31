import { formatCampaignUSD as dollars } from '@aether/ui';
import { useState } from 'react';
import { Eyebrow, InlineNotice } from '@aether-app/components/ae-ui';
import { GlassSection } from '@aether-app/components/ae-campaigns-geo-ui';
import { asList, asRecord, chainName, num, pct, text } from './campaign-model';

const stateLabels: Record<string, string> = {
  empty: 'No eligible wallet activity in this period.',
  unsupported_scope: 'Choose last touch without a pinned run to see wallet activity.',
  window_too_large: 'Choose a shorter period to see all eligible wallet activity.',
  unavailable: 'Wallet reporting is temporarily unavailable.',
};

const ACTION_NAMES: Record<string, string> = {
  bridge: 'Bridges', transfer: 'Transfers', swap: 'Swaps', mint: 'Mints', stake: 'Stakes',
};

export function Web3Report({ report }: { report: unknown }) {
  const [filter, setFilter] = useState('');
  const data = asRecord(report);
  if (!data.state) return null;
  const message = stateLabels[String(data.state)];
  if (message) return <InlineNotice tone="blue">Web3 · {message}</InlineNotice>;
  const segments = asList(data.breakdown).map(asRecord);
  const segment = segments.find(r => JSON.stringify([r.chain, r.app]) === filter);
  const scope = segment ?? data;
  const metrics = [
    ['Wallet sessions', text(scope.sessions)],
    ['Connected wallets', text(scope.connected_wallets)],
    ['Active wallets', text(scope.active_wallets)],
    ['Converting wallets', text(scope.converting_wallets)],
    ['Activation', pct(num(scope.activation_rate))],
    ['Wallet conversion', pct(num(scope.conversion_rate))],
    ['Finalized actions', text(scope.actions)],
    ['Cross-chain actions', text(scope.cross_chain_actions)],
    ['Priced volume', dollars(scope.volume_usd)],
    ['Price coverage', pct(num(scope.price_coverage))],
    ...(!segment ? [
      ['Cost per active wallet', dollars(data.cost_per_active_usd)],
      ['Cost per converting wallet', dollars(data.cost_per_converting_usd)],
    ] : []),
  ];
  const exclusions = Object.entries(asRecord(data.excluded));
  const routes = asList(data.routes).map(asRecord);
  const kinds = asList(data.kinds).map(asRecord);
  return (
    <GlassSection testId="campaign-web3" className="gap-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Eyebrow>Web3 · {data.state === 'partial' ? 'Partial coverage' : 'Campaign activity'}</Eyebrow>
          <h3 className="mt-1 text-lg font-medium">Wallets and on-chain volume</h3>
        </div>
        {segments.length > 0 && (
          <select aria-label="Network and app" className="rounded-lg border border-border-default bg-surface-raised p-2 text-sm"
            value={segment ? filter : ''} onChange={event => setFilter(event.target.value)}>
            <option value="">All networks and apps</option>
            {segments.map(r => {
              const key = JSON.stringify([r.chain, r.app]);
              return <option key={key} value={key}>{chainName(r.chain)} · {text(r.app)}</option>;
            })}
          </select>
        )}
      </div>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
        {metrics.map(([label, value]) => (
          <div key={label} className="min-w-0 rounded-lg bg-surface-raised p-3">
            <dt className="text-xs text-text-secondary">{label}</dt>
            <dd className="mt-1 break-words text-lg font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-text-secondary">
        Last eligible click in the same session · {text(data.lookback_hours)}h maximum.
        Volume counts the source transfer once and stays separate from revenue.
      </p>
      {Number(scope.unpriced_count) > 0 && (
        <InlineNotice tone="amber">
          {text(scope.unpriced_count)} unpriced actions excluded from USD volume · {Object.entries(asRecord(scope.unpriced_native)).map(([asset, amount]) => text(amount) + ' ' + asset).join(', ')}
        </InlineNotice>
      )}
      {!segment && kinds.length > 0 && (
        <ul aria-label="Actions by kind" className="flex flex-col gap-1.5 text-sm">
          {kinds.map(r => (
            <li key={String(r.kind)} className="flex flex-wrap justify-between gap-2">
              <span>{ACTION_NAMES[String(r.kind)] ?? text(r.kind)}</span>
              <span>{text(r.actions)} finalized · {text(r.active_wallets)} wallets · {dollars(r.volume_usd)} priced</span>
            </li>
          ))}
        </ul>
      )}
      {!segment && routes.map(r => (
        <div key={String(r.source) + '-' + String(r.destination)} className="flex flex-wrap justify-between gap-2 text-sm">
          <span>deBridge · {chainName(r.source)} → {chainName(r.destination)}</span>
          <span>{text(r.actions)} completed · {dollars(r.volume_usd)} priced</span>
        </div>
      ))}
      {!segment && (exclusions.length > 0 || Number(data.unattributed_wallets) > 0) && (
        <div className="text-xs text-text-secondary">
          <strong>Excluded</strong> · {exclusions.map(([reason, count]) => text(count) + ' ' + reason.replace(/_/g, ' ')).join(' · ')}
          {Number(data.unattributed_wallets) > 0 && <span> · {text(data.unattributed_wallets)} unresolved wallets</span>}
        </div>
      )}
    </GlassSection>
  );
}
