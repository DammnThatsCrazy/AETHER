/**
 * The graph page's campaign attribution overlay (flag `attribution_graph_v1`).
 *
 * One answer of the server's attribution_v1 view feeds the drawing, the table and the timeline, so they
 * cannot disagree. What is asked (model, period, layers, filters, the selected event) lives in the page's
 * address, with the same names the Access Kit puts in its links. An event is explained by the server from
 * the same snapshot; if the data changed in between, the page says so.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Button, ErrorState, LoadingState, Select, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { api } from '@aether-app/lib/api/endpoints';
import { GraphCanvas } from '@aether-app/components/graph/graph-canvas';
import { entityHref } from '@aether-app/features/relationships/use-relationships';

interface Node { readonly id: string; readonly type: string; readonly actor_kind: string | null; readonly stopped?: string | null }
interface Edge {
  readonly id: string; readonly source: string; readonly target: string; readonly type: string; readonly layer: string | null; readonly counted: boolean;
  readonly evidence: readonly string[]; readonly valid_from: string | null; readonly weight?: string; readonly campaign_id?: string | null;
  readonly channel?: string | null; readonly payment_state?: string | null; readonly confidence?: number | null;
}
interface Money { readonly gross?: string | null; readonly net?: string | null; readonly currency?: string | null }
interface Focus {
  readonly id: string; readonly kind: 'node' | 'edge' | 'campaign' | 'missing'; readonly detail?: string; readonly node?: Node; readonly edge?: Edge; readonly share?: Money & { readonly weight: string };
  readonly edges: readonly Edge[]; readonly timeline: readonly string[]; readonly paths: readonly (readonly string[])[]; readonly more_paths: boolean;
  readonly parents: readonly { readonly from: string; readonly edge_id: string; readonly on_path: boolean }[]; readonly evidence: readonly string[];
  readonly stops: readonly { readonly node: string; readonly detail: string }[];
}
interface View {
  readonly state: string; readonly reason: string | null; readonly nodes: readonly Node[]; readonly edges: readonly Edge[]; readonly gaps?: readonly { readonly code: string; readonly detail: string }[];
  readonly conversion?: { readonly state: string | null; readonly money: Money | null } | null; readonly layer_counts: Record<string, number>; readonly as_of: string; readonly snapshot: string | null;
  readonly truncated: boolean; readonly continuation_token: string | null; readonly focus?: Focus | null;
}
type Question = Parameters<typeof api.campaigns.attributionGraph>[1];

const PAGES = 5;
const REASONS: Record<string, string> = {
  graph_read_failed: 'The graph could not be read. This is not zero.',
  attribution_read_failed: 'The attribution store could not be read. This is not zero.',
  no_run_for_model: 'No attribution run for this model covers this conversion.',
  run_incomplete: 'The attribution run for this conversion has not completed.',
  conversion_row_missing: 'The record of this conversion is missing, but its credit is still counted.',
};
const KINDS: Record<string, string> = { ATTRIBUTION_CREDIT: 'Credit', TOUCHPOINT_SUBJECT: 'Who it was about' };
const kindOf = (e: Edge) => e.layer === 'EXCLUDED' ? 'Not contact' : e.layer ?? KINDS[e.type] ?? 'No layer';
const NOT_SAID = 'Not stated';
const said = (value: unknown) => (value === null || value === undefined || value === '' ? NOT_SAID : String(value));
const money = (m: Money | null | undefined) => (m?.net == null ? null : `${m.net} ${m.currency ?? ''}`.trim());
const LINK = 'underline hover:no-underline';

/** Names in the page's address, in the order of the command: address, option of the command. */
const ASKED = [
  ['attribution_model', 'model'], ['start', 'start'], ['end', 'end'], ['layers', 'layers'], ['depth', 'depth'], ['roles', 'roles'],
  ['channels', 'channels'], ['payment', 'payment-states'], ['confidence', 'min-confidence'], ['focus', 'focus'],
] as const;

function questionOf(params: URLSearchParams, conversionId: string | null): Question {
  const text = (name: string) => params.get(name) || undefined;
  const list = (name: string) => text(name)?.split(',').filter(Boolean);
  const number = (name: string) => { const n = Number(text(name)); return text(name) !== undefined && Number.isFinite(n) ? n : undefined; };
  const [start, end] = [text('start'), text('end')];
  return Object.fromEntries(Object.entries({
    conversion_id: conversionId ?? undefined, model: text('attribution_model'),
    time_range: start || end ? { ...(start ? { start } : {}), ...(end ? { end } : {}) } : undefined,
    relationship_layers: list('layers'), depth: number('depth'), actor_roles: list('roles'), channels: list('channels'),
    payment_states: list('payment'), min_confidence: number('confidence'),
  }).filter(([, value]) => value !== undefined)) as Question;
}

/** The first pages of one snapshot. If the data changed between two of them, reading starts over once. */
async function pagesOf(campaignId: string, question: Question, count: number, again = true): Promise<View> {
  let view: View | null = null;
  const nodes = new Map<string, Node>();
  const edges: Edge[] = [];
  for (let page = 0; page < count && (!view || view.continuation_token); page += 1) {
    try {
      view = await api.campaigns.attributionGraph(campaignId, { ...question, ...(view?.continuation_token ? { continuation_token: view.continuation_token } : {}) }) as unknown as View;
    } catch (error) {
      if (page === 0 || !again) throw error;
      return pagesOf(campaignId, question, count, false);
    }
    view.nodes.forEach(n => nodes.set(n.id, n));
    edges.push(...view.edges);
  }
  return { ...view!, nodes: [...nodes.values()], edges };
}

function When({ at }: { readonly at: string | null }) {
  const time = useTimeContext();
  return <>{at ? formatDateTime(at, time) : 'No time recorded'}</>;
}

function Part({ title, children }: { readonly title: string; readonly children: ReactNode }) {
  return <section className="space-y-1"><h4 className="font-semibold">{title}</h4>{children}</section>;
}

const FIELDS: readonly (readonly [string, (e: Edge) => string])[] = [
  ['Type', e => e.type], ['Kind', kindOf], ['Counted as contact', e => (e.counted ? 'Yes' : 'No')], ['From', e => e.source], ['To', e => e.target], ['Time', e => said(e.valid_from)],
  ['Campaign', e => said(e.campaign_id)], ['Weight', e => said(e.weight)], ['Channel', e => said(e.channel)], ['Payment', e => said(e.payment_state)], ['Confidence', e => said(e.confidence)],
  ['Evidence', e => (e.evidence.length ? e.evidence.join(', ') : 'None recorded')],
];

function Compared({ links }: { readonly links: readonly Edge[] }) {
  return (
    <div className="overflow-x-auto">
      <table aria-label="Two links compared" className="w-full text-left">
        <tbody>
          {FIELDS.map(([name, read]) => {
            const [a, b] = links.map(read);
            return (
              <tr key={name} data-differs={a !== b} className={a === b ? 'text-text-muted' : 'font-semibold'}>
                <th scope="row" className="pr-3 font-normal">{name}{a === b ? '' : ' (differs)'}</th><td className="pr-3 break-all">{a}</td><td className="break-all">{b}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function AttributionGraphPanel({ campaignId, conversionId, workspace = '' }: { campaignId: string; conversionId: string | null; workspace?: string | null }) {
  const [params, setParams] = useSearchParams();
  const question = questionOf(params, conversionId);
  // Everything that was read or picked belongs to one workspace, campaign and question.
  const scope = JSON.stringify([workspace, campaignId, question]);
  const [held, setHeld] = useState<{ scope: string; pages: number; compare: readonly string[] }>({ scope, pages: 1, compare: [] });
  const { pages, compare } = held.scope === scope ? held : { pages: 1, compare: [] as readonly string[] };
  const [shape, setShape] = useState<'drawing' | 'timeline'>('drawing');
  // An event picked for another workspace or conversion is dropped, from the address too.
  const here = `${workspace}:${campaignId}:${conversionId ?? ''}`;
  const [home, setHome] = useState(here);
  const focus = home === here ? params.get('focus') : null;

  const ask = (changes: Record<string, string | null>) => setParams(before => {
    const next = new URLSearchParams(before);
    Object.entries(changes).forEach(([name, value]) => (value ? next.set(name, value) : next.delete(name)));
    return next;
  }, { replace: true });
  useEffect(() => {
    if (home === here) return;
    if (params.has('focus')) ask({ focus: null });
    else setHome(here);
  });

  const { data, isLoading, error, refetch } = useQuery<View>({ key: `campaign-attribution-graph:${scope}:${pages}`, fetcher: () => pagesOf(campaignId, question, pages) });
  const one = useQuery<View>({
    key: `campaign-attribution-event:${scope}:${focus ?? ''}`, enabled: Boolean(focus),
    fetcher: () => api.campaigns.attributionGraph(campaignId, { ...question, max_edges: 1, focus: focus ?? '' }) as unknown as Promise<View>,
  });
  const event = focus ? one.data?.focus ?? null : null;
  const edges = useMemo(() => data?.edges ?? [], [data]);
  const byId = useMemo(() => new Map([...(event?.edges ?? []), ...edges].map(e => [e.id, e])), [edges, event]);
  const drawing = useMemo(() => ({
    nodes: (data?.nodes ?? []).map(n => ({ id: n.id, label: n.id, kind: n.actor_kind ?? n.type.toLowerCase(), metadata: {} })),
    edges: edges.map(e => ({ id: e.id, source: e.source, target: e.target, relationType: e.type, interactionClass: e.counted ? e.layer ?? '' : 'GROUP', weight: 1, metadata: {} })),
  }), [data, edges]);
  const way = useMemo(() => [...new Set(event?.paths?.flat() ?? [])], [event]);
  const picked = useMemo((): readonly string[] => (event?.node ? [event.node.id] : event?.edge ? [event.edge.source, event.edge.target] : []), [event]);
  const inOrder = useMemo(() => [...edges].sort((a, b) => Number(!a.valid_from) - Number(!b.valid_from) || (a.valid_from ?? '').localeCompare(b.valid_from ?? '') || a.id.localeCompare(b.id)), [edges]);

  const select = (id: string) => ask({ focus: id });
  const event_ = (id: string) => <button type="button" className={`${LINK} break-all text-left`} aria-pressed={focus === id} onClick={() => select(id)}>{id}</button>;
  const told = (e: Edge | undefined) => e && (
    <><button type="button" className={`${LINK} font-mono`} aria-pressed={focus === e.id} onClick={() => select(e.id)}>{e.type}</button> from {event_(e.source)} to {event_(e.target)}</>);
  const choices = (name: 'channels' | 'payment', read: (e: Edge) => string | null | undefined) =>
    [{ value: '', label: 'Any' }, ...[...new Set([params.get(name), ...edges.map(read)].filter((v): v is string => Boolean(v)))].sort().map(v => ({ value: v, label: v }))];
  const filter = (name: string) => (value: string) => ask({ [name]: value || null, focus: null });
  const both = compare.map(id => byId.get(id)).filter((e): e is Edge => Boolean(e));
  const counted = Object.entries(data?.layer_counts ?? {}).map(([layer, n]) => `${layer}: ${n}`).join(' · ');
  const quote = (value: string) => `'${value.replace(/'/g, "'\\''")}'`;
  const command = ['aether attribution graph', quote(campaignId), ...(conversionId ? ['--conversion', quote(conversionId)] : []),
    ...ASKED.flatMap(([name, option]) => (params.get(name) && (name !== 'focus' || focus) ? [`--${option}`, quote(params.get(name)!)] : []))].join(' ');

  return (
    <section data-testid="attribution-graph-panel" className="border border-border-default rounded-md p-3 space-y-3 text-xs">
      <header className="flex items-center gap-2 flex-wrap">
        <strong>Attribution view</strong>
        <code className="font-mono">{campaignId}</code>
        {conversionId && <code className="font-mono">{conversionId}</code>}
        {data?.state === 'available' && <span className="text-text-muted">{counted || 'No counted links'}</span>}
        {money(data?.conversion?.money) && <span>Conversion after refunds: <strong>{money(data?.conversion?.money)}</strong></span>}
      </header>
      <div className="flex flex-wrap items-end gap-3">
        <Select label="Actors" value={params.get('roles') ?? ''} onChange={filter('roles')} options={[{ value: '', label: 'People and agents' }, { value: 'human', label: 'People only' }, { value: 'agent', label: 'Agents only' }]} />
        <Select label="Channel" value={params.get('channels') ?? ''} onChange={filter('channels')} options={choices('channels', e => e.channel)} />
        <Select label="Payment" value={params.get('payment') ?? ''} onChange={filter('payment')} options={choices('payment', e => e.payment_state)} />
        <Select label="Confidence" value={params.get('confidence') ?? ''} onChange={filter('confidence')}
          options={['', ...new Set([params.get('confidence') ?? '', '0.5', '0.8', '0.95'].filter(Boolean))].map(v => ({ value: v, label: v ? `At least ${Math.round(Number(v) * 100)}%` : 'Any' }))} />
        <div className="flex gap-1" role="group" aria-label="Show as">
          <Button size="sm" variant={shape === 'drawing' ? 'primary' : 'ghost'} aria-pressed={shape === 'drawing'} onClick={() => setShape('drawing')}>Drawing</Button>
          <Button size="sm" variant={shape === 'timeline' ? 'primary' : 'ghost'} aria-pressed={shape === 'timeline'} onClick={() => setShape('timeline')}>Timeline</Button>
        </div>
      </div>
      {isLoading && !data && <LoadingState lines={3} />}
      {!isLoading && error && <ErrorState title="Attribution view unavailable" message={String(error)} />}
      {data?.state === 'unavailable' && <p className="text-warning">{REASONS[data.reason ?? ''] ?? `Attribution view unavailable: ${said(data.reason)}`}</p>}
      {data?.state === 'available' && edges.length === 0 && <p className="text-text-muted">No link matches.</p>}

      <div className={focus ? 'grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : ''}>
        <div className="space-y-3 min-w-0">
          {edges.length > 0 && shape === 'drawing' && (
            <GraphCanvas className="min-h-[280px] h-[320px]" nodes={drawing.nodes} edges={drawing.edges} overlay="none" highlightedNodeIds={picked} pathEdgeIds={way}
              onSelectNode={n => n && select(n.id)} onSelectEdge={e => e && select(e.id)} />
          )}
          {edges.length > 0 && shape === 'timeline' && (
            <ol className="space-y-1 border-l border-border-default pl-3">
              {inOrder.map(e => <li key={e.id} data-testid="moment" data-link={e.id}><span className="text-text-muted"><When at={e.valid_from} /></span> {told(e)}</li>)}
            </ol>
          )}
          {edges.length > 0 && (
            <div className="overflow-x-auto">
              <table aria-label="Links" className="w-full text-left">
                <thead><tr className="text-text-muted"><th>Compare</th><th>Link</th><th>From</th><th>To</th><th>Kind</th><th>Time</th></tr></thead>
                <tbody>
                  {edges.map(e => (
                    <tr key={e.id} data-link={e.id} aria-selected={focus === e.id} className={focus === e.id ? 'bg-accent/10' : ''}>
                      <td><input type="checkbox" aria-label={`Compare ${e.type} from ${e.source} to ${e.target}`} checked={compare.includes(e.id)}
                        onChange={() => setHeld({ scope, pages, compare: compare.includes(e.id) ? compare.filter(id => id !== e.id) : [...compare.slice(-1), e.id] })} /></td>
                      <td className="pr-2"><button type="button" className={`${LINK} font-mono`} aria-pressed={focus === e.id} onClick={() => select(e.id)}>{e.type}</button></td>
                      <td className="min-w-24 pr-2">{event_(e.source)}</td><td className="min-w-24 pr-2">{event_(e.target)}</td>
                      <td className="pr-2">{kindOf(e)}{e.counted ? '' : ', not counted'}</td><td><When at={e.valid_from} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data?.continuation_token && pages < PAGES && <Button size="sm" variant="ghost" onClick={() => setHeld({ scope, pages: pages + 1, compare })}>Show more links</Button>}
          {data?.continuation_token && pages >= PAGES && <p className="text-text-muted">More links exist. Choose a filter or an event to see them.</p>}
          {both.length === 2 && <Compared links={both} />}
        </div>

        {focus && (
          <aside data-testid="attribution-edge-detail" className="p-3 rounded bg-surface-raised space-y-3 min-w-0 self-start">
            <div className="flex justify-between gap-2"><h3 className="font-semibold break-all">{focus}</h3><button type="button" className={LINK} onClick={() => ask({ focus: null })}>Close</button></div>
            {one.isLoading && !event && <LoadingState lines={3} />}
            {!one.isLoading && one.error && <ErrorState title="Event unavailable" message={one.error} />}
            {one.data?.state === 'available' && data?.state === 'available' && one.data.snapshot !== data.snapshot && (
              <p className="text-warning">The data changed after this page was read. <button type="button" className={LINK} onClick={refetch}>Read it again</button></p>
            )}
            {event?.kind === 'missing' && <p>{event.detail}</p>}
            {event && event.kind !== 'missing' && (
              <>
                {event.node && <p>{event.node.type}. {event.node.type === 'Conversion' || event.node.type === 'Touchpoint' ? null
                  : <Link className={LINK} to={entityHref(event.node.actor_kind ?? event.node.type, event.node.id).to}>{entityHref(event.node.actor_kind ?? event.node.type, event.node.id).label}</Link>}</p>}
                {event.edge && <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3">{FIELDS.map(([name, read]) => <div key={name} className="contents"><dt className="text-text-muted">{name}</dt><dd className="break-all">{read(event.edge!)}</dd></div>)}</dl>}
                {event.share && <p>Credit {event.share.weight}, {money(event.share) ?? 'amount not stated'} after refunds.</p>}
                <Part title="In order"><ol className="space-y-1">{event.timeline.map(id => <li key={id}><span className="text-text-muted"><When at={byId.get(id)?.valid_from ?? null} /></span> {told(byId.get(id))}</li>)}</ol></Part>
                <Part title="Ways from the conversion">
                  {event.paths.length === 0 && <p>No way from the conversion to this is on record.</p>}
                  <ol className="list-decimal pl-4 space-y-1">{event.paths.map(path => <li key={path.join()}>{path.map(id => byId.get(id)?.type).join(', then ')}</li>)}</ol>
                  {event.more_paths && <p>There are more ways than these.</p>}
                </Part>
                <Part title="Possible sources">
                  {event.parents.length === 0 && <p>None on record.</p>}
                  <ul className="space-y-1">{event.parents.map(p => <li key={p.edge_id}>{event_(p.from)} by <span className="font-mono">{byId.get(p.edge_id)?.type}</span>{p.on_path ? ', on a way from the conversion' : ', another possible source'}</li>)}</ul>
                </Part>
                <Part title="Evidence"><p className="break-all">{event.evidence.length ? event.evidence.join(', ') : 'None recorded'}</p></Part>
                {event.stops.length > 0 && <Part title="Where the view ends"><ul className="space-y-1">{event.stops.map(s => <li key={s.node}><span className="break-all">{s.node}</span>: {s.detail}</li>)}</ul></Part>}
              </>
            )}
          </aside>
        )}
      </div>

      {(data?.gaps ?? []).length > 0 && <ul className="list-disc pl-4 text-warning">{data!.gaps!.map((g, i) => <li key={`${g.code}-${i}`}>{g.detail}</li>)}</ul>}
      <details><summary>Same view in the terminal</summary><code data-testid="same-question" className="block break-all font-mono pt-1">{command}</code></details>
      {data && <p className="text-text-muted">As of <When at={data.as_of} /></p>}
    </section>
  );
}
