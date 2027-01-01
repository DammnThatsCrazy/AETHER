/**
 * Source operations for one scope: its sources (now or on an earlier day), work
 * that is repeated or stuck, corrections, rights clean-up and the reach of each
 * source. Read only. A part that could not be read says so and shows no zeros.
 */
import { useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Input, LoadingState, formatInstant, useTimeContext } from '@aether/ui';
import { api, type SourceInventoryView, type SourceOperationsView } from '@kyber/lib/api';

const ATTENTION = new Set(['dead_letter', 'failed', 'blocked', 'drift']);

function Counts({ counts }: { readonly counts: Record<string, number> }) {
  const entries = Object.entries(counts);
  if (entries.length === 0) return <span className="text-text-faint">none</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {entries.map(([state, n]) => <Badge key={state} variant={n > 0 && ATTENTION.has(state) ? 'warning' : 'default'}>{state} {n}</Badge>)}
    </span>
  );
}

function Row<T extends { readonly status: string }>({ label, part, children }: {
  readonly label: string; readonly part: T; readonly children: (read: Extract<T, { status: 'read' }>) => ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle py-1.5 text-sm">
      <span>{label}</span>
      {part.status === 'read' ? children(part as Extract<T, { status: 'read' }>) : <Badge variant="warning">could not be read</Badge>}
    </div>
  );
}

const atLeast = (complete: boolean | undefined) => (complete === false ? <span className="text-xs text-text-muted">newest rows only</span> : null);

interface Loaded {
  readonly inventory: SourceInventoryView;
  /** Operations describe the present, so an earlier day has none. */
  readonly operations: SourceOperationsView | null;
}

export function SourceOperations() {
  const timeCtx = useTimeContext();
  const [tenant, setTenant] = useState('');
  const [day, setDay] = useState('');
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  const load = async (event: FormEvent) => {
    event.preventDefault();
    const turn = ++latest.current;
    const scope = tenant.trim() || undefined;
    setLoading(true);
    setError(null);
    setLoaded(null);
    try {
      const [inventory, operations] = await Promise.all([
        api.admin.kyber.sources.inventory(scope, day ? `${day}T23:59:59Z` : undefined),
        day ? Promise.resolve(null) : api.admin.kyber.sources.operations(scope),
      ]);
      if (turn === latest.current) setLoaded({ inventory, operations });
    } catch (e: unknown) {
      if (turn === latest.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (turn === latest.current) setLoading(false);
    }
  };

  const unread = loaded ? Object.entries(loaded.inventory.systems).filter(([, s]) => s.status !== 'read').map(([name]) => name) : [];
  const operations = loaded?.operations;

  return (
    <Card className="mt-4" data-testid="source-operations">
      <CardHeader><CardTitle>Source operations</CardTitle></CardHeader>
      <CardContent>
        <form className="flex flex-wrap items-end gap-3" onSubmit={e => void load(e)}>
          <Input label="Tenant ID (empty for Olympus)" value={tenant} onChange={e => setTenant(e.target.value)} />
          <Input label="End of day, UTC (empty for now)" type="date" value={day} onChange={e => setDay(e.target.value)} />
          <Button size="sm" type="submit" disabled={loading}>Show</Button>
        </form>
        {loading && <LoadingState lines={4} />}
        {error && <EmptyState title="Unable to load this scope" description={day ? `${error}. Daily history exists only from the day it was switched on.` : error} />}
        {loaded && (
          <div className="mt-4 space-y-4">
            <div>
              <div className="text-xs font-mono text-text-muted">
                {loaded.inventory.count} sources of {loaded.inventory.scope}
                {loaded.inventory.taken_at && <> · kept {formatInstant(loaded.inventory.taken_at, timeCtx)}</>}
              </div>
              {unread.length > 0 && <p className="mt-1 text-xs text-warning">Could not be read: {unread.join(', ')}.</p>}
              {loaded.inventory.items.length > 0 && (
                <table className="mt-2 w-full text-sm">
                  <thead><tr className="text-left text-xs text-text-muted"><th>Source</th><th>Runs at</th><th>State</th><th>Rights</th><th>Last activity</th></tr></thead>
                  <tbody>
                    {loaded.inventory.items.map(item => (
                      <tr key={item.source_id} className="border-t border-border-subtle align-top">
                        <td className="py-1.5"><div>{item.provider} · {item.capability}</div><div className="font-mono text-xs text-text-faint">{item.source_id}</div></td>
                        <td>{item.hosting}</td>
                        <td><Badge>{item.state}</Badge></td>
                        <td><span className="flex flex-wrap gap-1">{item.rights.map(right => <Badge key={right.rights_source}>{right.grant}</Badge>)}</span></td>
                        <td className="text-xs">{item.last_activity_at ? formatInstant(item.last_activity_at, timeCtx) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            {operations && (
              <>
                <div>
                  <div className="text-xs font-mono text-text-muted">Recovery</div>
                  <Row label="Replay and repair jobs" part={operations.recovery.jobs}>{part => (
                    <span className="space-y-1">
                      {Object.keys(part.types).length === 0 && <span className="text-text-faint">none</span>}
                      {Object.entries(part.types).map(([type, view]) => <span key={type} className="flex flex-wrap items-center gap-2"><span className="font-mono text-xs">{type}</span><Counts counts={view.by_state} /></span>)}
                      {atLeast(part.complete)}
                    </span>
                  )}</Row>
                  <Row label="Event outbox" part={operations.recovery.event_outbox}>{part => (
                    <span className="flex flex-wrap items-center gap-2">
                      {part.oldest_waiting_at && <span className="text-xs text-text-muted">oldest waiting {formatInstant(part.oldest_waiting_at, timeCtx)}</span>}
                      <Counts counts={part.by_state} />
                    </span>
                  )}</Row>
                  <Row label="Provider syncs" part={operations.recovery.provider_syncs}>{part => (
                    <span className="flex flex-wrap items-center gap-2"><Counts counts={{ ...part.by_state, ...(part.drift ? { drift: part.drift } : {}) }} />{atLeast(part.complete)}</span>
                  )}</Row>
                  <Row label="Agent graph" part={operations.recovery.agent_graph}>{part => <Counts counts={part.by_state} />}</Row>
                </div>
                <div>
                  <div className="text-xs font-mono text-text-muted">Corrections and withdrawn rights</div>
                  <Row label="Financial corrections" part={operations.corrections.financial_reports}>{part => (
                    <span className="flex flex-wrap items-center gap-2">
                      <Badge>{part.corrections} in {part.reports_read} reports</Badge>
                      <Badge variant={part.graph_shows_replaced ? 'warning' : 'success'}>graph shows {part.graph_shows_replaced} replaced</Badge>
                      {atLeast(part.complete)}
                    </span>
                  )}</Row>
                  <Row label="Clean-up after withdrawn rights" part={operations.withdrawals.clean_up}>{part => (
                    <span className="flex flex-wrap items-center gap-2">
                      {part.oldest_open_at && <span className="text-xs text-text-muted">open since {formatInstant(part.oldest_open_at, timeCtx)}</span>}
                      <Counts counts={part.by_state} />{atLeast(part.complete)}
                    </span>
                  )}</Row>
                </div>
                <div>
                  <div className="text-xs font-mono text-text-muted">What rests on each source</div>
                  {operations.impact.status !== 'read' ? <Badge variant="warning">could not be read</Badge> : operations.impact.sources.length === 0 ? (
                    <p className="text-sm text-text-faint">No stored events yet.</p>
                  ) : (
                    <>
                      <table className="mt-1 w-full text-sm">
                        <thead><tr className="text-left text-xs text-text-muted"><th>Source</th><th>Events</th><th>Semantic facts</th><th>Graph records</th></tr></thead>
                        <tbody>
                          {operations.impact.sources.map(source => (
                            <tr key={source.source_id} className="border-t border-border-subtle">
                              <td className="py-1.5 font-mono text-xs">{source.source_id}</td><td>{source.events}</td><td>{source.semantic_facts}</td><td>{source.graph_records}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {atLeast(operations.impact.complete)}
                    </>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
