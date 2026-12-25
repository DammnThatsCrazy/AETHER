import { useSearchParams } from 'react-router-dom';
import { EmptyState } from '@aether/ui';
import { ChoiceChip, InlineNotice, SecondaryButton } from '@aether-app/components/ae-ui';
import {
  AccountsBlock, BringIn, CountsBlock, CoveragePill, ExplainPanel, field, FreshnessNotice, LENSES, LensPanel, Loaded, MethodsBlock, MinimumBlock, MoneyBlock, NextEvidencePanel, OrdersBlock,
  PeriodChart, SavedResults, scopeName, SharedOrders, SignalsBlock, span, StandardsBlock, StressLab, TimeMachine, useAgentEconomicsEnabled,
  useOverview, useReference, WorkedExamples, type Lens, type Overview, type Reading,
} from '@aether-app/features/agent-economics';
import { Block } from '@aether-app/features/agent-economics/parts';

const TABS = [
  ['answer', 'The answer'], ['whatif', 'Stress lab'], ['time', 'Time machine'], ['records', 'Money and accounts'],
  ['signals', 'Worth a look'], ['check', 'Check the method'], ['examples', 'Worked examples'], ['saved', 'Keep and share'],
  ['shared', 'Shared orders'], ['add', 'Add records'],
] as const;

const HEADLINE: Record<string, string> = {
  covered_every_period: 'Customers paid for all of it.',
  shortfall: 'Customers did not cover the costs.',
  unknown: 'The records do not settle it yet.',
};

/** The widest scope first: a group, then an organization, then an actor or a job. */
function widest(scopes: readonly string[]): string {
  return ['group/', 'org/', 'actor/', 'mandate/'].flatMap(k => scopes.filter(s => s.startsWith(k)))[0] ?? '';
}

function Answer({ overview, scope, reading, lens, setLens, operation, explain }: {
  overview: Overview; scope: string; reading: Reading; lens: Lens; setLens: (l: Lens) => void; operation: string | null;
  explain: (operation: string | null) => void;
}) {
  const { projection } = overview;
  const view = projection.views[scope];
  if (!view) return null;
  /** A gap in only some periods names them, so it is not read as a statement about all of them. */
  const gaps = [...new Set(view.periods.flatMap(p => p.gaps))].map(g => {
    const where = view.periods.filter(p => p.gaps.includes(g));
    return `${where.length < view.periods.length ? `${where.map(p => span(p.start, p.end)).join(', ')}: ` : ''}${projection.gap_text[g] ?? g}`;
  });
  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem] [&>*]:min-w-0">
      <div className="space-y-4">
        <Block title={HEADLINE[view.independent_coverage] ?? ''} testId="economics-answer" action={<CoveragePill state={view.independent_coverage} />}
          note="Only money from independent customers counts as earned. Support, transfers and money the agents pay each other do not.">
          {gaps.length > 0 && <InlineNotice>{gaps.map(g => <span key={g} className="block">{g}</span>)}</InlineNotice>}
          {projection.quarantined.length > 0 && <InlineNotice>{projection.quarantined.length} records were set aside because they disagree or do not add up.</InlineNotice>}
          <PeriodChart periods={view.periods} unit={projection.unit} decimals={projection.decimals} onOperation={explain} />
        </Block>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Read it as">
          {LENSES.map(l => <ChoiceChip key={l.id} size="sm" selected={lens === l.id} onClick={() => setLens(l.id)}>{l.label}</ChoiceChip>)}
        </div>
        <LensPanel reading={reading} scope={scope} lens={lens} onExplain={explain} />
      </div>
      <div className="space-y-4 xl:sticky xl:top-4">
        {operation && <ExplainPanel reading={reading} operation={operation} onClose={() => explain(null)} />}
        <NextEvidencePanel reading={reading} scope={scope} />
      </div>
    </div>
  );
}

export function AgentEconomicsPage() {
  const enabled = useAgentEconomicsEnabled();
  const [params, setParams] = useSearchParams();
  const set = (changes: Record<string, string | null>) => setParams(old => {
    const next = new URLSearchParams(old);
    for (const [k, v] of Object.entries(changes)) if (v) next.set(k, v); else next.delete(k);
    return next;
  }, { replace: true });

  const reading: Reading = { sample: params.get('sample'), knownAt: params.get('known_at') };
  const reference = useReference();
  const overview = useOverview(reading);
  const views = overview.data?.projection.views ?? {};
  const scopes = Object.keys(views);
  const asked = params.get('scope') ?? '';
  const scope = asked in views ? asked : widest(scopes);
  const tab = TABS.find(([id]) => id === params.get('tab'))?.[0] ?? 'answer';
  const lens = LENSES.find(l => l.id === params.get('lens'))?.id ?? 'operator';
  const explain = (operation: string | null) => set({ operation, ...(operation ? { tab: null } : {}) });

  if (!enabled) {
    return <EmptyState title="Agent economics is not on for this workspace" description="An administrator can ask Aether to turn it on." />;
  }
  const samples = reference.data?.samples ?? [];
  return (
    <div className="space-y-4" data-testid="agent-economics-page">
      <header className="space-y-1">
        <h1 className="text-xl font-medium text-text-primary">Agent economics</h1>
        <p className="max-w-[68ch] text-sm text-text-secondary">See whether your agents earn what they spend, and which records show it.</p>
      </header>
      <div className="flex flex-wrap items-end gap-3 text-xs">
        <label className="space-y-1"><span className="block text-text-secondary">Records</span>
          <select className={field} value={reading.sample ?? ''} onChange={e => set({ sample: e.target.value, scope: null, operation: null })}>
            <option value="">Your records</option>
            <optgroup label="Samples">{samples.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}</optgroup>
          </select>
        </label>
        {scopes.length > 0 && (
          <label className="space-y-1"><span className="block text-text-secondary">For</span>
            <select className={field} value={scope} onChange={e => set({ scope: e.target.value })}>
              {scopes.map(s => <option key={s} value={s}>{scopeName(s)}</option>)}
            </select>
          </label>
        )}
        <label className="space-y-1"><span className="block text-text-secondary">As known on</span>
          <input type="date" className={field} value={reading.knownAt?.slice(0, 10) ?? ''}
            onChange={e => set({ known_at: e.target.value ? `${e.target.value}T23:59:59Z` : null })} />
        </label>
        {reading.knownAt && <SecondaryButton className="!px-3 !py-1.5 text-xs" onClick={() => set({ known_at: null })}>Back to today</SecondaryButton>}
      </div>
      {reading.sample && <InlineNotice tone="blue">This is a sample. No real agent, account or customer is in it.</InlineNotice>}
      <nav className="flex flex-wrap gap-1 border-b border-border-default" aria-label="Agent economics">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" aria-current={tab === id ? 'page' : undefined} onClick={() => set({ tab: id === 'answer' ? null : id })}
            className={`ae-focus -mb-px border-b-2 px-3 py-2 text-xs ${tab === id ? 'border-accent text-text-primary' : 'border-transparent text-text-secondary hover:text-text-primary'}`}>
            {label}
          </button>
        ))}
      </nav>
      {tab === 'examples' ? <><WorkedExamples /><StandardsBlock /></> : tab === 'add' ? <BringIn /> : tab === 'shared' ? <SharedOrders /> : (
        <Loaded query={overview} what="Agent economics">{data => !scope && reading.knownAt ? (
          <EmptyState title="Nothing was known by that date" description="No record had arrived yet. Pick a later date, or go back to today." />
        ) : !scope ? (
          <EmptyState title="No records yet" description="Bring in what Aether already has, add a spreadsheet, or open a sample to see how it reads."
            action={<div className="flex flex-wrap justify-center gap-2"><SecondaryButton onClick={() => set({ tab: 'add' })}>Add records</SecondaryButton><SecondaryButton onClick={() => set({ sample: 'baseline', known_at: null })}>Open a sample</SecondaryButton></div>} />
        ) : (
          <>
            <FreshnessNotice freshness={data.freshness.scopes[scope]} onRead={known_at => set({ known_at })} />
            {tab === 'answer' && <Answer overview={data} scope={scope} reading={reading} lens={lens} setLens={l => set({ lens: l })} operation={params.get('operation')} explain={explain} />}
            {tab === 'whatif' && <StressLab reading={reading} scope={scope} periods={views[scope]?.periods ?? []} />}
            {tab === 'time' && <TimeMachine reading={reading} scope={scope} start={data.window.start} />}
            {tab === 'records' && <><MoneyBlock reading={reading} onExplain={explain} /><CountsBlock reading={reading} /><OrdersBlock reading={reading} /><AccountsBlock reading={reading} onExplain={explain} /></>}
            {tab === 'signals' && <SignalsBlock reading={reading} onExplain={explain} marked={params.get('signal')} />}
            {tab === 'check' && <><MethodsBlock reading={reading} scope={scope} /><MinimumBlock reading={reading} /></>}
            {tab === 'saved' && <SavedResults reading={reading} scope={scope} />}
          </>
        )}</Loaded>
      )}
    </div>
  );
}
