/**
 * Trading platforms and observation coverage (WO-18, ADR-015).
 *
 * Label sources: the built-in registry, the tenant registry, the tenant's
 * private Dune label queries and the operator-granted Olympus Labs feed. A
 * label identifies a platform; it creates no trade, integration or ownership
 * claim. Coverage shows every rate with its numerator and denominator. Aether
 * observes reported trading only; it never trades, signs or moves funds.
 */

import { useState } from 'react';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, Input, LoadingState,
} from '@aether/ui';
import {
  useDuneFeed, useDuneFeedAction, useDuneFeedRollback, useDuneFeedSchedule, useSaveDuneFeed, useTradingCoverage, useTradingEnabled,
  useTradingLabelsEnabled, useTradingPlatforms, type CoverageRateView, type TradingCoverageView,
} from '@aether-app/features/trading';

const SOURCE_LABEL: Readonly<Record<string, string>> = {
  registry: 'Built-in registry',
  tenant_registry: 'Your registry',
  tenant_dune: 'Your Dune label queries',
  olympus_dune: 'Olympus Labs feed',
};

const STATE_VARIANT: Readonly<Record<string, 'success' | 'warning' | 'danger' | 'default'>> = {
  available: 'success', empty: 'default', withheld: 'warning', no_grant: 'default', review_required: 'warning',
  revoked: 'danger', expired: 'danger', not_configured: 'default',
};

function SourceStates({ sources }: { sources: Record<string, { state: string; rows?: number | null | undefined }> }) {
  return (
    <ul className="grid gap-2 sm:grid-cols-2" aria-label="Label sources" data-testid="trading-label-sources">
      {Object.entries(sources).map(([source, info]) => (
        <li key={source} className="flex items-center justify-between rounded border border-border-subtle px-3 py-2 text-sm">
          <span>{SOURCE_LABEL[source] ?? source}</span>
          <span className="flex items-center gap-2">
            {info.rows != null && <span className="text-xs text-text-secondary">{info.rows} rows</span>}
            <Badge size="sm" variant={STATE_VARIANT[info.state] ?? 'default'}>{info.state.replace(/_/g, ' ')}</Badge>
          </span>
        </li>
      ))}
    </ul>
  );
}

function PlatformSearch() {
  const [q, setQ] = useState('');
  const query = useTradingPlatforms(q);
  return (
    <Card>
      <CardHeader><CardTitle>Platform labels</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <Input
          aria-label="Search platforms"
          placeholder="Search by name, alias or hostname"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {query.isLoading && !query.data ? <LoadingState lines={3} />
          : query.error ? <ErrorState title="Platform labels are unavailable" message={query.error} onRetry={query.refetch} />
            : query.data ? (
              <>
                <SourceStates sources={query.data.sources} />
                {query.data.items.length === 0
                  ? <EmptyState title="No matching platform" />
                  : (
                    <ul className="divide-y divide-border-subtle text-sm" data-testid="trading-platform-results">
                      {query.data.items.map((item) => (
                        <li key={`${item.source}-${item.platform_id}`} className="flex flex-wrap items-center gap-2 py-1.5">
                          <span className="font-medium">{item.display_name}</span>
                          {item.category && <Badge size="sm">{item.category.replace(/_/g, ' ')}</Badge>}
                          <span className="text-xs text-text-secondary">{SOURCE_LABEL[item.source] ?? item.source}</span>
                          {item.hostnames && item.hostnames.length > 0 && (
                            <span className="font-mono text-xs text-text-muted">{item.hostnames.join(', ')}</span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                <p className="text-xs text-text-muted">
                  A label identifies a platform. It creates no trade, integration or ownership claim.
                </p>
              </>
            ) : null}
      </CardContent>
    </Card>
  );
}

/** Private Dune label setup: labels only (project, label, category, domains,
 *  contracts). Rows with people or trades are refused by the API. */
function DuneLabelSetup() {
  const feed = useDuneFeed();
  const save = useSaveDuneFeed();
  const action = useDuneFeedAction();
  const schedule = useDuneFeedSchedule();
  const rollback = useDuneFeedRollback();
  const [queries, setQueries] = useState('');
  const [authorize, setAuthorize] = useState(false);
  const feedRecord = (feed.data?.feed ?? null) as Record<string, unknown> | null;
  const grant = (feed.data?.grant ?? null) as Record<string, unknown> | null;
  // The backend stores the persisted state as `schedule_active` (`schedule` is the configured mode).
  const hourly = Boolean(feedRecord?.['schedule_active']);
  const savedIds = Array.isArray(feedRecord?.['query_ids'])
    ? (feedRecord?.['query_ids'] as unknown[]).map(String) : [];
  const ids = queries.split(/[\s,]+/).map((v) => v.trim()).filter(Boolean);

  const onSave = async () => {
    const result = await save.call(ids, authorize, true);
    if (result) {
      await action.call('refresh');
      feed.refetch();
    }
  };

  return (
    <Card>
      <CardHeader><CardTitle>Dune label queries</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        {feed.isLoading && !feed.data ? <LoadingState lines={2} /> : feed.error
          ? <ErrorState title="The Dune label feed is unavailable" message={feed.error} onRetry={feed.refetch} />
          : (
            <>
              <p className="text-sm text-text-secondary">
                Add up to 10 Dune queries that return platform labels (project, label, category, domains and
                contracts). Results with people, wallets of individuals or trades are refused.
              </p>
              {feedRecord && (
                <p className="text-xs text-text-secondary" data-testid="dune-feed-summary">
                  Grant: {String(grant?.['state'] ?? 'none')} · Schedule: {hourly ? 'hourly' : 'stopped'}
                </p>
              )}
              <Input
                aria-label="Dune query IDs or links"
                placeholder="1234567, https://dune.com/queries/7654321"
                value={queries}
                onChange={(e) => setQueries(e.target.value)}
              />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={authorize} onChange={(e) => setAuthorize(e.target.checked)} />
                Import private labels now and refresh hourly
              </label>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" disabled={ids.length === 0 || !authorize || save.busy} onClick={onSave}>Save and sync</Button>
                {feedRecord && (
                  <>
                    <Button size="sm" variant="secondary" disabled={action.busy} onClick={async () => { await action.call('refresh'); feed.refetch(); }}>Refresh now</Button>
                    <Button size="sm" variant="secondary" disabled={schedule.busy} onClick={async () => { await schedule.call(!hourly); feed.refetch(); }}>
                      {hourly ? 'Stop hourly refresh' : 'Resume hourly refresh'}
                    </Button>
                    <Button size="sm" variant="secondary" disabled={action.busy} onClick={async () => { await action.call('revoke'); feed.refetch(); }}>Revoke labels</Button>
                  </>
                )}
              </div>
              {savedIds.length > 0 && (
                <div className="space-y-1" data-testid="dune-feed-rollback">
                  <p className="text-xs text-text-secondary">
                    Restore a query&apos;s previous snapshot. Stop the hourly refresh first.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {savedIds.map((queryId) => (
                      <Button
                        key={queryId}
                        size="sm"
                        variant="secondary"
                        disabled={hourly || rollback.busy}
                        title={hourly ? 'Stop the hourly refresh before rolling back' : undefined}
                        onClick={async () => { await rollback.call(queryId); feed.refetch(); }}
                      >
                        Roll back {queryId}
                      </Button>
                    ))}
                  </div>
                </div>
              )}
              {(save.error || action.error || schedule.error || rollback.error) && (
                <p role="alert" className="text-xs text-danger">
                  {save.error ?? action.error ?? schedule.error ?? rollback.error}
                </p>
              )}
            </>
          )}
      </CardContent>
    </Card>
  );
}

const pct = (r: CoverageRateView): string =>
  r.denominator === 0 ? 'n/a (0)' : `${(100 * (r.rate ?? 0)).toFixed(1)}% (${r.numerator}/${r.denominator})`;

const age = (seconds: number | null | undefined): string => {
  if (seconds == null) return 'never';
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h`;
  return `${Math.round(seconds / 86400)} d`;
};

function CoverageTable({ data }: { data: TradingCoverageView }) {
  if (data.sources.length === 0) {
    return <EmptyState title="No trading observations in this window" description="Nothing has been reported yet." />;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs" data-testid="trading-coverage-table">
        <thead className="text-text-secondary">
          <tr>
            <th className="py-1 pr-3">Source</th><th className="pr-3">Accepted / attempts</th><th className="pr-3">Duplicates</th>
            <th className="pr-3">Conflicts</th><th className="pr-3">Consent denied</th><th className="pr-3">Invalid</th>
            <th className="pr-3">Missing actor</th><th className="pr-3">Unknown steps</th><th className="pr-3">Ambiguous steps</th>
            <th>Data age</th>
          </tr>
        </thead>
        <tbody>
          {data.sources.map((s) => (
            <tr key={s.provider} className="border-t border-border-subtle">
              <td className="py-1 pr-3 font-medium">{s.provider}</td>
              <td className="pr-3">{s.accepted} / {s.attempts}</td>
              <td className="pr-3">{pct(s.duplicates)}</td>
              <td className="pr-3">{pct(s.conflicts)}</td>
              <td className="pr-3">{pct(s.consent_denied)}</td>
              <td className="pr-3">{pct(s.invalid)}</td>
              <td className="pr-3">{pct(s.missing_actor_evidence)}</td>
              <td className="pr-3">{pct(s.unknown_route_steps)}</td>
              <td className="pr-3">{pct(s.ambiguous_route_steps)}</td>
              <td>{age(s.data_age_seconds)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CoverageDashboard() {
  const [days, setDays] = useState(30);
  const query = useTradingCoverage(days);
  const feeds = query.data?.label_feeds;
  return (
    <Card id="coverage">
      <CardHeader><CardTitle>Observation coverage</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <div className="flex gap-2" role="group" aria-label="Coverage window">
          {[7, 30, 90].map((d) => (
            <Button key={d} size="sm" variant={d === days ? 'primary' : 'secondary'} onClick={() => setDays(d)}>{d} days</Button>
          ))}
        </div>
        {query.isLoading && !query.data ? <LoadingState lines={3} />
          : query.error ? <ErrorState title="Coverage is unavailable" message={query.error} onRetry={query.refetch} />
            : query.data ? (
              <>
                <CoverageTable data={query.data} />
                {feeds && (
                  <ul className="space-y-1 text-xs text-text-secondary" aria-label="Label feeds">
                    {(['tenant_dune', 'olympus_dune'] as const).map((key) => {
                      const feed = feeds[key];
                      if (!feed) return null;
                      return (
                        <li key={key}>
                          {SOURCE_LABEL[key]}: {feed.state ?? 'unknown'} · labels {age(feed.label_age_seconds)} old ·
                          failed pulls {pct(feed.failed_pulls)}
                        </li>
                      );
                    })}
                  </ul>
                )}
                <p className="text-xs text-text-muted">
                  Compare these denominators with your providers&apos; own totals before claiming coverage.
                </p>
              </>
            ) : null}
      </CardContent>
    </Card>
  );
}

export function TradingPlatformsPage() {
  const enabled = useTradingEnabled();
  const labels = useTradingLabelsEnabled();
  if (!enabled) {
    return (
      <EmptyState
        title="Trading observability is off"
        description="Ask your administrator to turn on trading observability for this workspace."
      />
    );
  }
  return (
    <div className="space-y-6" data-testid="trading-platforms-page">
      <div>
        <h1 className="text-lg font-semibold">Trading platforms</h1>
        <p className="text-xs text-text-secondary">
          Platform labels and reported trading coverage. Aether observes reported activity; it never trades, signs
          or moves funds.
        </p>
      </div>
      <CoverageDashboard />
      {labels ? (
        <>
          <PlatformSearch />
          <DuneLabelSetup />
        </>
      ) : (
        <EmptyState title="Platform labels are off" description="Route steps are recorded without platform labels." />
      )}
    </div>
  );
}
