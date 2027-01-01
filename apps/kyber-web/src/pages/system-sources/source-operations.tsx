/**
 * Source operations for one scope: its sources (now or on an earlier day), work
 * that is repeated or stuck, corrections, rights clean-up, events without their
 * fact and the reach of each source. Read only. A part that could not be read says so and shows no zeros.
 */
import { useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Input, LoadingState, formatInstant, useTimeContext } from '@aether/ui';
import { api, type SourceInventoryView, type SourceOperationsView, type SourceReconciliationView, type SourceSnapshotsView } from '@kyber/lib/api';

const ATTENTION = new Set(['dead_letter', 'failed', 'blocked', 'drift', 'failing', 'silent', 'degraded', 'missing', 'gaps', 'error', 'expired', 'reauthorization_required']);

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

type Item = SourceInventoryView['items'][number];

/** The accounts and streams of one source, closed until asked for. */
function Parts({ item }: { readonly item: Item }) {
  const timeCtx = useTimeContext();
  const accounts = item.accounts ?? [];
  const streams = item.streams ?? [];
  if (accounts.length + streams.length === 0) return null;
  return (
    <details className="mt-1 text-xs">
      <summary className="cursor-pointer text-text-muted">Accounts {accounts.length}, streams {streams.length}</summary>
      <ul className="mt-1 space-y-1">
        {accounts.map((account, i) => (
          <li key={`account-${account.account_id ?? i}`} className="flex flex-wrap items-center gap-2">
            <span className="font-mono">{account.account_id ?? 'whole connection'}</span>
            {account.access && <Badge>{account.access}</Badge>}
            {account.last_run && (
              <>
                <Badge variant={ATTENTION.has(account.last_run.status ?? '') ? 'warning' : 'default'}>last run {account.last_run.status ?? 'unknown'}</Badge>
                <span>{account.last_run.records_received ?? 0} received, {account.last_run.records_rejected ?? 0} rejected</span>
                {account.last_run.reconciliation_status && <Badge variant={ATTENTION.has(account.last_run.reconciliation_status) ? 'warning' : 'default'}>{account.last_run.reconciliation_status}</Badge>}
                {account.last_run.safe_error_code && <span className="font-mono">{account.last_run.safe_error_code}</span>}
              </>
            )}
          </li>
        ))}
        {streams.map(({ stream, state, through, installations, health }) => (
          <li key={`stream-${stream}`} className="flex flex-wrap items-center gap-2">
            <span className="font-mono">{stream}</span>
            {state && <Badge>{state}</Badge>}
            {installations !== undefined && <span>{installations} installations</span>}
            {through && <span>through {formatInstant(through, timeCtx)}</span>}
            {health && (
              <>
                <Badge variant={ATTENTION.has(health.status) ? 'warning' : 'default'}>{health.status}</Badge>
                <span>collector last reported {formatInstant(health.reported_at, timeCtx)}</span>
                <Counts counts={Object.fromEntries(Object.entries({
                  failures: health.failures, late: health.late, 'schema breaks': health.schema_breaks, 'new fields': health.new_source_fields,
                }).filter(([, n]) => n > 0))} />
              </>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

const atLeast = (complete: boolean | undefined) => (complete === false ? <span className="text-xs text-text-muted">newest rows only</span> : null);

interface Loaded {
  readonly inventory: SourceInventoryView;
  /** Operations describe the present, so an earlier day has none. */
  readonly operations: SourceOperationsView | null;
  readonly snapshots: SourceSnapshotsView | null;
  /** Null when the consent or rights authority could not be asked. */
  readonly facts: SourceReconciliationView | null;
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
      const [inventory, operations, snapshots] = await Promise.all([
        api.admin.kyber.sources.inventory(scope, day ? `${day}T23:59:59Z` : undefined),
        day ? Promise.resolve(null) : api.admin.kyber.sources.operations(scope),
        api.admin.kyber.sources.snapshots(scope).catch(() => null),
      ]);
      const facts = day ? null : await api.admin.kyber.sources.reconciliation(inventory.scope).catch(() => null);
      if (turn === latest.current) setLoaded({ inventory, operations, snapshots, facts });
    } catch (e: unknown) {
      if (turn === latest.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (turn === latest.current) setLoading(false);
    }
  };

  const history = (kept: SourceSnapshotsView | null) => {
    if (!kept) return 'Daily history could not be read.';
    const days = kept.items.length === 0 ? 'No days kept yet.'
      : `Days kept: ${kept.items.length}, from ${formatInstant(kept.items[kept.items.length - 1]!, timeCtx)} to ${formatInstant(kept.items[0]!, timeCtx)}.`;
    return `${days} ${kept.schedule_enabled ? 'A new one is kept every day.' : 'Keeping new days is switched off.'}`;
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
              <div className="text-xs text-text-muted">{history(loaded.snapshots)}</div>
              {unread.length > 0 && <p className="mt-1 text-xs text-warning">Could not be read: {unread.join(', ')}.</p>}
              {loaded.inventory.items.length > 0 && (
                <div className="overflow-x-auto"><table className="mt-2 w-full text-sm [&_td]:py-1.5 [&_td]:pr-3 [&_th]:pr-3 [&_th]:whitespace-nowrap">
                  <thead><tr className="text-left text-xs text-text-muted"><th>Source</th><th>Runs at</th><th>State</th><th>Rights</th><th>Last activity</th></tr></thead>
                  <tbody>
                    {loaded.inventory.items.map(item => (
                      <tr key={item.source_id} className="border-t border-border-subtle align-top">
                        <td className="py-1.5"><div>{[item.provider, item.capability].filter(Boolean).join(' · ')}</div><div className="font-mono text-xs text-text-faint">{item.source_id}</div><Parts item={item} /></td>
                        <td>{item.hosting}</td>
                        <td><Badge variant={ATTENTION.has(item.state) ? 'warning' : 'default'}>{item.state}</Badge></td>
                        <td><span className="flex flex-wrap gap-1">{item.rights.map(right => <span key={right.rights_source} title={right.rights_source}><Badge variant={right.grant === 'withdrawn' || right.grant === 'unknown' ? 'warning' : 'default'}>{right.grant}</Badge></span>)}</span></td>
                        <td className="text-xs">{item.last_activity_at ? formatInstant(item.last_activity_at, timeCtx) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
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
                  <div className="text-xs font-mono text-text-muted">From delivery to fact, last 24 hours</div>
                  <Row label="Events without their semantic fact" part={loaded.facts ? { status: 'read' as const, facts: loaded.facts } : { status: 'unavailable' as const }}>{({ facts }) => (
                    <span className="flex flex-wrap items-center gap-2">
                      <Counts counts={{ received: facts.bronze_rows, missing: facts.facts_missing, refused: facts.refused, 'without meaning': facts.without_meaning, 'in cold storage': facts.externalized }} />
                      {facts.more > 0 && <span className="text-xs text-text-muted">first rows only</span>}
                    </span>
                  )}</Row>
                </div>
                <div>
                  <div className="text-xs font-mono text-text-muted">What rests on each source</div>
                  {operations.impact.status !== 'read' ? <Badge variant="warning">could not be read</Badge> : operations.impact.sources.length === 0 ? (
                    <p className="text-sm text-text-faint">No stored events yet.</p>
                  ) : (
                    <>
                      <div className="overflow-x-auto"><table className="mt-1 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
                        <thead><tr className="text-left text-xs text-text-muted"><th>Source</th><th>Events</th><th>Semantic facts</th><th>Graph records</th></tr></thead>
                        <tbody>
                          {operations.impact.sources.map(source => (
                            <tr key={source.source_id} className="border-t border-border-subtle">
                              <td className="py-1.5 font-mono text-xs">{source.source_id}</td><td>{source.events}</td><td>{source.semantic_facts}</td><td>{source.graph_records}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table></div>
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
