import { useEffect, useState } from 'react';
import { ChoiceChip, InlineNotice, PrimaryButton, SecondaryButton } from '@aether-app/components/ae-ui';
import { useCompared, useLatest, useStress, type Period, type Reading, type Shock, type Stressed } from './api';
import { money, span, words } from './format';
import { Block, CoveragePill, field, Loaded, Table } from './parts';
import { PeriodChart } from './period-chart';

interface Draft { payer: boolean; sponsor: boolean; category: string; cost: number; receipts: number; supplier: number }
const CALM: Draft = { payer: false, sponsor: false, category: '', cost: 0, receipts: 0, supplier: 0 };

function shocksOf(d: Draft): Shock[] {
  return [
    ...(d.payer ? [{ kind: 'lose_payer', payer: 'largest' } as const] : []),
    ...(d.sponsor ? [{ kind: 'sponsor_leaves' } as const] : []),
    ...(d.category && d.cost ? [{ kind: 'cost_change', category: d.category, percent: d.cost } as const] : []),
    ...(d.receipts ? [{ kind: 'receipts_change', percent: d.receipts } as const] : []),
    ...(d.supplier ? [{ kind: 'supplier_change', percent: d.supplier } as const] : []),
  ];
}

function Slider({ label, value, min, max, onChange }: { label: string; value: number; min: number; max: number; onChange: (v: number) => void }) {
  return (
    <label className="block space-y-1 text-xs">
      <span className="flex justify-between"><span>{label}</span><span className="tabular-nums">{value > 0 ? '+' : ''}{value}%</span></span>
      <input type="range" min={min} max={max} step={5} value={value} onChange={e => onChange(Number(e.target.value))} className="w-full accent-[var(--ae-blue)]" />
    </label>
  );
}

function Outcome({ result }: { result: Stressed }) {
  return (
    <div className="space-y-4" data-testid="economics-stress-result">
      <InlineNotice tone="mute">{result.label} {result.rounding}</InlineNotice>
      <p className="flex flex-wrap items-center gap-2 text-xs">
        <CoveragePill state={result.before.independent_coverage} /> <span aria-hidden="true">→</span><span className="sr-only">becomes</span>
        <CoveragePill state={result.after.independent_coverage} />
      </p>
      <ul className="list-disc space-y-1 pl-4 text-xs">{result.changes.map(c => <li key={c}>{c}</li>)}</ul>
      <PeriodChart periods={result.after.periods} unit={result.unit} decimals={result.decimals} />
      <div className="space-y-1.5 text-xs">
        <h3 className="font-medium">Room left after this</h3>
        {result.break_points.map(b => (
          <p key={b.index}>Period {b.index + 1}: {b.reason ?? [
            b.receipts_drop_percent != null ? `stops covering its costs if customers pay ${b.receipts_drop_percent}% less` : null,
            b.cost_rise_percent != null ? `or if costs rise ${b.cost_rise_percent}%` : null].filter(Boolean).join(', ')}</p>
        ))}
      </div>
    </div>
  );
}

/** Stress lab: the same records with something taken away or made dearer. Writes nothing. */
export function StressLab({ reading, scope, periods }: { reading: Reading; scope: string; periods: readonly Period[] }) {
  const [draft, setDraft] = useState<Draft>(CALM);
  const [result, setResult] = useState<Stressed | null>(null);
  const stress = useStress();
  const mark = useLatest();
  const forget = () => { mark(); setResult(null); };
  const shocks = shocksOf(draft);
  const categories = [...new Set(periods.flatMap(p => Object.keys(p.costs)))].sort();
  useEffect(forget, [reading.sample, reading.knownAt, scope]);
  const run = async () => {
    const current = mark();
    const answer = await stress.call(reading, scope, shocks);
    if (answer && current()) setResult(answer.result);
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
      <Block title="Stress lab" note="Change one thing or several, then see whether customers still cover the costs." testId="economics-stress">
        <div className="flex flex-wrap gap-2">
          <ChoiceChip size="sm" selected={draft.payer} onClick={() => setDraft(d => ({ ...d, payer: !d.payer }))}>Largest customer leaves</ChoiceChip>
          <ChoiceChip size="sm" selected={draft.sponsor} onClick={() => setDraft(d => ({ ...d, sponsor: !d.sponsor }))}>Sponsors stop paying</ChoiceChip>
        </div>
        <Slider label="All customer payments" value={draft.receipts} min={-100} max={100} onChange={receipts => setDraft(d => ({ ...d, receipts }))} />
        <Slider label="What hired agents charge" value={draft.supplier} min={-50} max={300} onChange={supplier => setDraft(d => ({ ...d, supplier }))} />
        <label className="block space-y-1 text-xs">
          <span>One kind of cost</span>
          <select className={`${field} w-full`} value={draft.category} onChange={e => setDraft(d => ({ ...d, category: e.target.value }))}>
            <option value="">None</option>
            {categories.map(c => <option key={c} value={c}>{words(c)}</option>)}
          </select>
        </label>
        {draft.category && <Slider label={`Price of ${words(draft.category)}`} value={draft.cost} min={-50} max={300} onChange={cost => setDraft(d => ({ ...d, cost }))} />}
        <div className="flex gap-2 pt-1">
          <PrimaryButton onClick={() => { void run(); }} disabled={stress.busy || shocks.length === 0}>{stress.busy ? 'Working it out…' : 'Run scenario'}</PrimaryButton>
          <SecondaryButton onClick={() => { setDraft(CALM); forget(); }}>Reset</SecondaryButton>
        </div>
        {stress.error && <InlineNotice tone="ember">{stress.error}</InlineNotice>}
      </Block>
      <Block title="What would have happened">
        {result ? <Outcome result={result} /> : <p className="text-xs text-text-secondary">Choose a change and run the scenario. Your records stay as they are.</p>}
      </Block>
    </div>
  );
}

const CHANGE: Record<string, string> = { added: 'arrived', corrected: 'was corrected', withdrawn: 'was withdrawn' };

/** Evidence time machine: what the records said on a past day, against what they say now. */
export function TimeMachine({ reading, scope, start }: { reading: Reading; scope: string; start: string }) {
  const [then, setThen] = useState('');
  const query = useCompared(reading, scope, then ? `${then}T00:00:00Z` : null);
  return (
    <Block title="Evidence time machine" testId="economics-compare"
      note="A bill can arrive after a month looks finished. Pick a day to see what the records said then, and what changed the answer since.">
      <label className="flex flex-wrap items-center gap-2 text-xs">
        <span>What did we know on</span>
        <input type="date" className={field} value={then} min={start.slice(0, 10)} onChange={e => setThen(e.target.value)} />
      </label>
      {then && <Loaded query={query} what="The comparison">{({ result, window }) => (
        <div className="space-y-4">
          <p className="flex flex-wrap items-center gap-2 text-xs">
            Then {result.coverage_then ? <CoveragePill state={result.coverage_then} /> : 'nothing was recorded'} now {result.coverage_now ? <CoveragePill state={result.coverage_now} /> : 'nothing is recorded'}
          </p>
          <Table label="Then and now" rows={result.periods} rowKey={p => p.start} empty="" columns={[
            { head: 'Period', cell: p => span(p.start, p.end) },
            { head: 'Then', cell: p => p.then ? <CoveragePill state={p.then.state} /> : 'Nothing recorded' },
            { head: 'Customers less costs then', num: true, cell: p => p.then ? money(p.then.margin, window.decimals, window.unit) : '–' },
            { head: 'Now', cell: p => p.now ? <CoveragePill state={p.now.state} /> : 'Nothing recorded' },
            { head: 'Customers less costs now', num: true, cell: p => p.now ? money(p.now.margin, window.decimals, window.unit) : '–' },
          ]} />
          <div className="space-y-1 text-xs">
            <h3 className="font-medium">What changed it</h3>
            {result.because.length === 0 ? <p className="text-text-secondary">{result.changed ? 'No single record explains the change.' : 'Nothing has changed the answer since then.'}</p> : (
              <ul className="space-y-1">
                {result.because.map(b => (
                  <li key={`${b.kind}-${b.record_id}-${b.recorded_at}`}>
                    <span className="font-medium">{b.record_id}</span> ({words(b.kind)}) {CHANGE[b.change] ?? words(b.change)} on {b.recorded_at.slice(0, 10)}
                    {b.correction_reason ? `: ${b.correction_reason}` : '.'}
                  </li>
                ))}
              </ul>
            )}
            {result.not_tested > 0 && <p className="text-text-secondary">{result.not_tested} more records arrived and were not checked one by one.</p>}
          </div>
        </div>
      )}</Loaded>}
    </Block>
  );
}
