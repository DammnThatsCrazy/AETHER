import { useState } from 'react';
import { Eyebrow, InlineNotice } from '@aether-app/components/ae-ui';
import { GlassSection } from '@aether-app/components/ae-campaigns-geo-ui';
import { api } from '@aether-app/lib/api/endpoints';
import { asList, asRecord, num, text } from './campaign-model';

type Row = Record<string, unknown>;

const STATES: Record<string, string> = {
  empty: 'No verified on-chain actions in this period.',
  window_too_large: 'Choose a shorter period.',
  unavailable: 'Linked financial activity is temporarily unavailable.',
};

const totals = (rows: unknown) =>
  asList(rows).map(asRecord).map(r => `${text(r.amount)} ${text(r.unit)}`).join(' · ') || 'None reported';

const wallets = (n: number) => `${n} wallet${n === 1 ? '' : 's'}`;

/** Payments, receipts and funded agents reported after each wallet's first verified action. */
export function Web3Finance({ campaignId, start, end }: { campaignId: string; start?: string | undefined; end?: string | undefined }) {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Row | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function load() {
    setBusy(true);
    setError('');
    try {
      setData(asRecord(await api.campaigns.web3Finance(campaignId, {
        ...(start !== undefined ? { time_start: start } : {}),
        ...(end !== undefined ? { time_end: end } : {}),
        followup_days: days,
      })));
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const seen = asRecord(data?.wallets);
  const later = asRecord(data?.later);
  const checked = asRecord(data?.verified_actions);
  const gaps = asList(data?.gaps).map(String);
  const withheld = (num(seen.verified) ?? 0) - (num(seen.consented) ?? 0);
  const unlinked = (num(seen.consented) ?? 0) - (num(seen.linked) ?? 0);
  const message = data ? STATES[String(data.state)] : undefined;

  return (
    <GlassSection testId="campaign-web3-finance" className="gap-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Eyebrow>Web3 · Later activity</Eyebrow>
          <h3 className="mt-1 text-lg font-medium">What these wallets did next</h3>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Follow-up period" className="rounded-lg border border-border-default bg-surface-raised p-2 text-sm disabled:opacity-60"
            disabled={busy}
            value={days} onChange={event => { setDays(Number(event.target.value)); setData(null); }}>
            {[7, 30, 90, 180].map(n => <option key={n} value={n}>{n} days after the period</option>)}
          </select>
          <button type="button" className="ae-btn-secondary ae-focus px-3.5 py-1.5 text-sm" disabled={busy} onClick={() => { void load(); }}>
            {busy ? 'Loading…' : 'Show later activity'}
          </button>
        </div>
      </div>
      {error && <InlineNotice tone="ember">{error}</InlineNotice>}
      {message && <InlineNotice tone="blue">{message}</InlineNotice>}
      {data && !message && (
        <>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {([
              ['Wallets with later reports', `${text(seen.with_later_activity)} of ${text(seen.linked)} linked`],
              ['Paid', totals(later.paid)],
              ['Received', totals(later.received)],
              ['Actions also in reports', `${text(checked.also_reported)} of ${text(checked.total)}`],
            ] as const).map(([label, value]) => (
              <div key={label} className="min-w-0 rounded-lg bg-surface-raised p-3">
                <dt className="text-xs text-text-secondary">{label}</dt>
                <dd className="mt-1 break-words text-base font-medium tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
          {Number(checked.different_amounts) > 0 && (
            <InlineNotice tone="amber">{text(checked.different_amounts)} reported amounts differ from the chain.</InlineNotice>
          )}
          {asList(data.agents).length > 0 && (
            <div className="flex flex-col gap-1.5 text-sm">
              <strong className="text-xs text-text-secondary">Agents in these reports</strong>
              {asList(data.agents).map(asRecord).map(a => (
                <div key={String(a.id)} className="flex flex-wrap justify-between gap-2">
                  <span className="break-all">{text(a.id)}</span>
                  <span>{text(a.reports)} reports · funded {totals(a.funded)}</span>
                </div>
              ))}
            </div>
          )}
          {asList(data.reports).length > 0 && (
            <ul aria-label="Later reports" className="flex max-h-72 flex-col gap-1.5 overflow-y-auto text-sm">
              {asList(data.reports).map(asRecord).map(r => (
                <li key={String(r.id)} className="flex flex-wrap justify-between gap-2">
                  <span>{String(r.observed_at).slice(0, 10)} · {text(r.provider)} · {text(r.activity)}</span>
                  <span>{Object.entries(asRecord(r.metrics)).map(([name, value]) =>
                    `${name.replace(/_/g, ' ')} ${text(value)} ${String(asRecord(r.metric_units)[name] ?? '')}`.trim()).join(' · ')}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-text-secondary">
            Reported after each wallet's first verified action. This does not show that the campaign caused it.
            {withheld > 0 && ` ${wallets(withheld)} left out: no consent to link financial activity.`}
            {unlinked > 0 && ` ${wallets(unlinked)} not linked to a known wallet or person.`}
            {gaps.some(g => g.endsWith('_limit')) && ' More activity exists than is shown. Choose a shorter period.'}
          </p>
        </>
      )}
    </GlassSection>
  );
}
