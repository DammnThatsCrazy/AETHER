import { FinancialTimeline } from './financial-timeline';
import { measurementUnit } from '@aether-app/features/graph/public-measurements';
import { useEffect, useMemo, useState } from 'react';
import { Button } from '@aether/ui';
import { Instant } from '@aether-app/components/instant';
import type { GraphNode } from '@aether-app/components/graph/graph-canvas';
import { api } from '@aether-app/lib/api/endpoints';
import { AnalysisView } from './analysis-view';
import { analysisMap, compareEvents, evidenceMap, graphActors, perspectives, recipes, type EvidenceMap, type Investigation,
  type Perspective, type Recipe } from './financial-evidence';

const input = 'max-w-full text-xs bg-surface-base border border-border-default rounded-md p-2';
const initial: Partial<Record<Recipe, Perspective>> = {
  trace: 'flow', outcome: 'time', exposure: 'dependency', delegation: 'delegation',
  wallet: 'exposure', cost: 'cost', compare: 'exposure', market: 'liquidity', footprint: 'provenance',
};
const asInstant = (v: string) => v ? new Date(v).toISOString() : undefined;

export function InvestigationPanel({ nodes, selected, receipts, onMap, onClose, onImport }: {
  nodes: GraphNode[]; selected: GraphNode | undefined; receipts: string[];
  onMap: (map: EvidenceMap | undefined) => void; onClose: () => void; onImport: (id: string) => void;
}) {
  const actors = graphActors(nodes);
  const id = actors.find(a => a.id === selected?.id)?.id ?? '';
  const anchor = String(selected?.metadata.report_id ?? '');
  const [subject, setSubject] = useState(id);
  const [compare, setCompare] = useState('');
  const [receipt, setReceipt] = useState(anchor);
  const [instrument, setInstrument] = useState('');
  const [provider, setProvider] = useState('');
  const [recipe, setRecipe] = useState<Recipe>(anchor ? 'outcome' : id ? 'footprint' : 'market');
  const [view, setView] = useState<Perspective>('quality');
  const [since, setSince] = useState('');
  const [until, setUntil] = useState('');
  const [asOf, setAsOf] = useState('');
  const [result, setResult] = useState<Investigation>();
  const [previous, setPrevious] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [frame, setFrame] = useState(0);
  const [shock, setShock] = useState('-10');
  const [focus, setFocus] = useState('');
  const actor = (key: string) => {
    const found = actors.find(a => a.id === key);
    return found ? { kind: found.kind, id: found.id } : undefined;
  };
  const frames = result?.analysis?.frames;
  const history = useMemo(() => [...(result?.reports ?? [])].sort(compareEvents), [result]);
  const visible = useMemo(() => {
    const at = frames?.[frame - 1]?.at;
    const shown = frames ? history.filter(r => at && Date.parse(r.observed_at) <= Date.parse(at)) : history.slice(0,frame);
    return shown.reverse().filter(r => !focus || focus === r.id);
  }, [frame,frames,history,focus]);
  const marks = useMemo(() => !result ? undefined : view === 'analysis' ? analysisMap(result, frame)
    : evidenceMap(visible, view), [visible,view,result,frame]);
  const markedSeries = new Set(visible.filter(r => marks?.has(r.series_id)).map(r => r.series_id)).size;
  useEffect(() => { onMap(marks); return () => onMap(undefined); }, [marks,onMap]);
  const anchored = recipe === 'trace' || recipe === 'outcome';
  const needsSubject = !anchored && recipe !== 'market';
  const needsReceipt = anchored || recipe === 'market';
  const models = recipe === 'liquidation' || recipe === 'propagation';
  // Without an instrument, a named provider is the one that fails.
  const outage = recipe === 'propagation' && !instrument && !!provider;
  const percent = shock.trim();
  const validShock = percent === '' || (/^-?\d{1,4}(\.\d{1,4})?$/.test(percent) && Number(percent) >= -100 && Number(percent) <= 1000);
  // Without a subject, completeness covers the public sources.
  const ready = (!needsSubject || actor(subject) || recipe === 'completeness')
    && (!models || outage || validShock) && (recipe !== 'propagation' || instrument || outage) && (!anchored || receipt)
    && (recipe !== 'compare' || (actor(compare) && compare !== subject))
    && (recipe !== 'wallet' || actor(subject)?.kind === 'wallet');
  function reset() {
    setResult(undefined);
    setPrevious([]);
    setError('');
    setFocus('');
  }
  async function query(cursor?: string, trail: string[] = []) {
    reset();
    setBusy(true);
    try {
      const data = await api.graphIntelligence.investigate({
        recipe, subject: needsSubject ? actor(subject) : undefined, compare_to: recipe === 'compare' ? actor(compare) : undefined,
        receipt: needsReceipt && receipt ? receipt : undefined, instrument: instrument || undefined,
        ...(outage ? { outage: provider } : { provider: provider || undefined }), since: asInstant(since), until: asInstant(until), as_of: asInstant(asOf),
        limit: 100, ...(models && !outage && percent && { shock: percent }), ...(cursor && { cursor }),
      });
      setResult(data);
      setPrevious(data.state === 'withheld' ? [] : trail);
      setFrame(data.analysis?.frames ? data.analysis.frames.length : data.reports.length);
      if (!cursor) setView(data.analysis ? 'analysis' : initial[recipe] || 'quality');
    } catch {
      setError(cursor ? 'Page unavailable. Run the investigation again to refresh access and history.'
        : 'Evidence unavailable. Check the window, permissions and API availability.');
    }
    finally { setBusy(false); }
  }
  const options = actors.map(a => <option key={a.id} value={a.id}>{a.label} · {a.kind} · {a.id}</option>);
  const ids = [...new Set([...receipts, ...nodes.flatMap(n => typeof n.metadata.report_id === 'string' ? [n.metadata.report_id] : [])])];
  return <section className="shrink-0 space-y-3 rounded-lg border border-border-default bg-surface-raised p-4 text-sm" aria-label="Financial investigation">
    <div className="flex flex-wrap items-center gap-3">
      <strong>Investigate financial evidence</strong>
      <Button size="sm" variant="secondary" onClick={() => onImport(needsSubject ? subject : '')}>Enrich from MCP</Button>
      <Button className="ml-auto" size="sm" variant="ghost" onClick={onClose}>Close</Button>
    </div>
    <fieldset disabled={busy} onChange={reset} className="flex min-w-0 flex-wrap items-center gap-2">
      <select aria-label="Investigation" className={input} value={recipe} onChange={e => setRecipe(e.target.value as Recipe)}>
        {Object.entries(recipes).map(([k,v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      {needsSubject && <select aria-label="Investigate subject" className={input} value={subject} onChange={e=>setSubject(e.target.value)}>
        <option value="">Choose {recipe === 'wallet' ? 'a wallet' : recipe === 'completeness' ? 'a subject, or all public sources' : 'a subject'}</option>{options}
      </select>}
      {recipe === 'compare' && <select aria-label="Compare with" className={input} value={compare} onChange={e=>setCompare(e.target.value)}>
        <option value="">Compare with…</option>{options}
      </select>}
      {needsReceipt && <>
        <input aria-label="Receipt" className={input} list="financial-receipts" placeholder={anchored ? 'Receipt ID' : 'Optional execution receipt'} value={receipt} onChange={e=>setReceipt(e.target.value)} />
        <datalist id="financial-receipts">{ids.map(v=><option key={v}>{v}</option>)}</datalist>
      </>}
      <input aria-label="Instrument" className={input} placeholder={recipe === 'propagation' ? 'Instrument to shock' : 'Exact instrument'} value={instrument} onChange={e=>setInstrument(e.target.value)} />
      <input aria-label="Provider" className={input} placeholder={recipe === 'propagation' && !instrument ? 'or provider that fails' : 'Provider'} value={provider} onChange={e=>setProvider(e.target.value)} />
      {models && !outage && <label>Price change % <input aria-label="Price change percent" inputMode="decimal"
        className={input + ' w-20'} value={shock} onChange={e=>setShock(e.target.value)} /></label>}
      <label>From <input className={input} type="datetime-local" value={since} onChange={e=>setSince(e.target.value)} /></label>
      <label>Through <input className={input} type="datetime-local" value={until} onChange={e=>setUntil(e.target.value)} /></label>
      <label>Known by <input className={input} type="datetime-local" value={asOf} onChange={e=>setAsOf(e.target.value)} /></label>
      <Button size="sm" disabled={!ready || busy} onClick={() => query()}>{busy ? 'Reading…' : 'Run investigation'}</Button>
    </fieldset>
    <p className="text-xs text-text-secondary">Dates use your local time. Up to 100 results per page. Each scan checks 500 reports about the subject, newest imports first. Ownership and scenarios scan every actor. Receipt history follows up to 12 explicit links. Current consent applies.</p>
    {error && <p role="alert">{error}</p>}
    {result && <>
      <div role="status" className="flex items-center gap-3 flex-wrap">
        <strong>{result.state} · {history.length} reports</strong>
        <span>{result.gaps?.map(g=>g.replace(/_/g,' ')).join(' · ')}</span>
        {result.as_of && <span>Known by <Instant at={result.as_of} /></span>}
        {(history.length > 0 || result.analysis) && <select aria-label="Graph perspective" className={input} value={view} onChange={e=>setView(e.target.value as Perspective)}>
          {Object.entries(perspectives).filter(([k]) => k !== 'analysis' || result.analysis).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select>}
      </div>
      {(result.next_cursor || previous.length > 0) && <div className="flex flex-wrap items-center gap-2 text-xs">
        <strong>Page {previous.length + 1}</strong>
        {previous.length > 0 && <Button size="sm" variant="secondary" disabled={busy}
          onClick={() => query(previous[previous.length - 1], previous.slice(0, -1))}>Previous page</Button>}
        {result.next_cursor && result.page_cursor && <Button size="sm" disabled={busy}
          onClick={() => query(result.next_cursor, [...previous, result.page_cursor!])}>Next page</Button>}
        <p className="w-full">Totals and comparisons cover this page. Other scans may contain duplicates or reversals. Do not sum pages.</p>
        {!history.length && result.next_cursor && <p>No matches here. Continue to older imports.</p>}
      </div>}
      {result.groups?.some(g => g.costs.omitted.length) && <p className="text-xs">
        Excluded amounts are unknown for this actor. An empty total does not mean zero cost.
      </p>}
      {frames && frames.length > 1 && <label className="flex gap-2 text-xs items-center">Replay the graph
        <input type="range" min={1} max={frames.length} value={frame} onChange={e=>{setFocus('');setFrame(Number(e.target.value));}}/>
        {frame} / {frames.length} · {frames[frame-1]?.at}
      </label>}
      {result.analysis && <AnalysisView analysis={result.analysis} select={setFocus}/>}
      {!frames && history.length > 1 && <label className="flex gap-2 text-xs items-center">Replay by event time
        <input type="range" min={1} max={history.length} value={frame} onChange={e=>{setFocus('');setFrame(Number(e.target.value));}}/>
        {frame} / {history.length} · {history[frame-1]?.observed_at}
      </label>}
      {!frames && history.length > 0 && frame < history.length && <p className="text-xs">Replay filters labels and receipts. Totals and comparisons cover the full page.</p>}
      <FinancialTimeline rows={visible} links={result.lineage} select={setFocus}/>
      <div className="max-h-56 overflow-auto space-y-2 text-xs break-words">
        {result.outcome && <p>Reported outcome · {result.outcome.reported_stage || 'unknown'} · cause unknown · settlement unverified</p>}
        {result.shared && <p>Shared providers and instruments · {[...result.shared.providers,...result.shared.instruments].join(', ') || 'none observed'}</p>}
        {result.groups?.map(g => <div className="rounded border border-border-default p-2" key={g.subject.id}>
          <strong>{g.subject.id} · {g.count} reports on this page</strong> · {[...g.providers, ...g.instruments].join(', ')}
          {g.flows?.net.map((movement,i)=><p key={i}>
            Reported net change · {[movement.provider,movement.network,movement.instrument].filter(Boolean).join(' · ')} · {movement.amount} {movement.unit}
          </p>)}
          {!!g.flows?.excluded.length && <p>{g.flows.excluded.length} movements excluded. Verify references, units, reversals and subject.</p>}
          <p>{g.dependencies.map(pair=>pair.join(' / ')).join(' · ')}</p>
          <p>{g.costs.components.map(c=>c.metric+' '+c.amount+' '+c.unit).join(' · ')} {g.costs.omitted.length > 0 && g.costs.omitted.length+' reports with excluded components'}</p>
          {!!g.costs.exclusions?.length && <details>
            <summary className="cursor-pointer">Why amounts were excluded</summary>
            {g.costs.exclusions.map(x => <p key={x.receipt + ':' + x.metric} className="break-words">
              {x.metric} · {x.reasons.map(reason => reason.replace(/_/g, ' ')).join(', ')} · {x.receipt}
            </p>)}
          </details>}
        </div>)}
        {result.matches?.map(m=><p key={m.first+m.second}>{m.state} · {m.first} / {m.second} · compared {m.compared.join(', ') || 'no matching units'} · differences {m.differences.join(', ') || 'none recorded'}
          {!!m.role_mismatches?.length && ' · role conflicts '+m.role_mismatches.join(', ')}
          {!!m.unit_mismatches?.length && ' · different units '+m.unit_mismatches.join(', ')}</p>)}
        {!!history.length && <p>{markedSeries} matching series · {nodes.filter(n=>marks?.has(n.id)).length} objects in this graph view. Select a receipt to isolate its labels.</p>}
        {focus && <button className="underline" onClick={()=>setFocus('')}>Show all receipts</button>}
        {visible.map(r => <article className="border-t border-border-default py-2 space-y-1" key={r.id}>
          <strong>{r.provider} · {r.activity} {r.stage} · {Object.values(r.dimensions).join(' · ')}</strong>
          <p>{r.observed_at} · received {r.received_at} · {r.receipt_integrity && 'receipt integrity verified · '}{r.basis} · {r.freshness} {r.conflicting && '· conflicting'}
            {r.corrected && ' · replaced by a correction'}{r.is_correction && ' · corrects an earlier report'}</p>
          <p>{r.approximate && '≈ '}{Object.entries(r.metrics).map(([k,v])=>k+' '+v+' '+measurementUnit(r,k)).join(' · ')}</p>
          <p>{r.participants.map(p=>p.role+' '+p.kind+' '+p.id).join(' · ')}</p>
          {r.delegation?.map(d=><p key={d.human+d.agent}>{d.human} → {d.agent} · {d.status}</p>)}
          {r.authority?.map(a=><p key={a.agent}>{a.agent} · {a.status === 'inside' ? 'within recorded grant ' + a.grant
            : a.status === 'outside' ? 'outside recorded grant ' + a.grant : 'recorded authority unknown'}
            {[...a.reasons, ...a.notes].map(reason => ' · ' + reason.replace(/_/g, ' ')).join('')}</p>)}
          <p>{r.channel} · {r.source.server} / {r.source.tool} · {r.source.integration} · <button className="underline" onClick={()=>setFocus(r.id)}>{r.id}</button></p>
          {(['trace', 'outcome', 'market'] as const).map(next => <button key={next} className="underline mr-3" onClick={()=>{
            reset();setReceipt(r.id);setRecipe(next);setInstrument('');setProvider('');setSince('');setUntil('');
          }}>{next === 'trace' ? 'Trace this receipt' : next === 'market' ? 'Check market at event' : 'Inspect outcome'}</button>)}
        </article>)}
      </div>
    </>}
  </section>;
}
