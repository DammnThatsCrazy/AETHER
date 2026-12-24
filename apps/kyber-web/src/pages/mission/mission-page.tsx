import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, EnvironmentBadge, ErrorState,
  LoadingState, SeverityBadge, StatusIndicator, TerminalSeparator, useQuery,
} from '@aether/ui';
import { ForTenant } from '@kyber/components/fraud/for-tenant';
import { PageWrapper } from '@kyber/components/layout';
import { RecommendationObservabilityPanel } from '@kyber/components/recommendation-observability-panel';
import { useDiagnosticsData } from '@kyber/features/diagnostics';
import { useSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';
import { api } from '@kyber/lib/api/endpoints';
import { getEnvironment } from '@kyber/lib/env';
import { cn, formatCompactNumber, formatRelativeTime } from '@kyber/lib/utils';
import type { Severity, SystemHealth } from '@kyber/types';

const SEVERITY_COLORS: Record<Severity, string> = {
  P0: 'border-l-danger',
  P1: 'border-l-warning',
  P2: 'border-l-caution',
  P3: 'border-l-info',
  info: 'border-l-accent',
};
const SEVERITY_ORDER: Record<Severity, number> = { P0: 0, P1: 1, P2: 2, P3: 3, info: 4 };
const HEALTH_TEXT: Record<SystemHealth['overall']['status'], string> = {
  healthy: 'text-success', degraded: 'text-warning', unhealthy: 'text-danger', unknown: 'text-text-muted',
};

/** The last tenant viewed, one click from Fleet health. */
function LastTenantLink() {
  const [tenant] = useSelectedTenant();
  if (!tenant) return null;
  return (
    <Link
      to={`/tenant-mirror?tenant=${encodeURIComponent(tenant)}`}
      className="aether-focus-visible rounded-md border border-border-default px-2 py-1 text-xs text-text-secondary hover:text-text-primary"
      data-testid="kyber-last-tenant"
    >
      Back to {tenant} →
    </Link>
  );
}

function PlatformHealth({ health, notShown }: { readonly health: SystemHealth; readonly notShown: string | null }) {
  const { overall, circuitBreakers } = health;
  const closed = circuitBreakers.filter(cb => cb.state === 'closed').length;
  const topError = health.errorFingerprints
    .filter(e => !e.suppressed)
    .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])[0];
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      <Card>
        <CardHeader><CardTitle>Platform</CardTitle></CardHeader>
        <CardContent>
          <div className="flex items-center gap-2">
            <StatusIndicator status={overall.status} />
            <span className={cn('text-sm font-bold font-mono', HEALTH_TEXT[overall.status])}>{overall.status.toUpperCase()}</span>
          </div>
          <p className="text-xs text-text-muted mt-1">
            {overall.lastChecked ? `Checked ${formatRelativeTime(overall.lastChecked)}` : 'Time of check not given'}
          </p>
          {notShown && <p role="status" className="text-xs text-warning mt-1">{notShown}</p>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Diagnostics</CardTitle>
          <Link to="/diagnostics" className="text-xs text-accent hover:underline">Open Diagnostics</Link>
        </CardHeader>
        <CardContent className="space-y-2">
          <p className="text-xs text-text-secondary">
            {circuitBreakers.length === 0 ? 'No circuit breaker is recorded.' : `${closed} of ${circuitBreakers.length} circuit breakers closed`}
          </p>
          {topError && (
            <div className={cn('p-2 border-l-2 rounded bg-surface-raised text-xs', SEVERITY_COLORS[topError.severity])}>
              <div className="flex items-center gap-2 mb-0.5">
                <SeverityBadge severity={topError.severity} />
                <span className="text-text-muted font-mono">{topError.fingerprint} ×{topError.count}</span>
              </div>
              <div className="text-text-secondary">{topError.message}</div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** One question, one card: a part that cannot be read says so and leaves the others standing. */
function Asked<T>({ title, name, ask, children }: {
  readonly title: string;
  readonly name: string;
  readonly ask: () => Promise<T>;
  readonly children: (data: T) => ReactNode;
}) {
  const { data, error } = useQuery({ key: `fleet-health:${name}`, fetcher: ask });
  return (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent>
        {error ? <p role="alert" className="text-xs text-danger">{error}</p>
          : data === null ? <LoadingState lines={2} />
            : children(data)}
      </CardContent>
    </Card>
  );
}

const Figure = ({ value, label }: { readonly value: string; readonly label: string }) => (
  <div>
    <div className="text-2xl font-bold font-mono text-text-primary">{value}</div>
    <div className="text-xs text-text-muted">{label}</div>
  </div>
);

function bySeverity(alerts: readonly { severity?: string | undefined }[]): [string, number][] {
  const counts = new Map<string, number>();
  for (const { severity = 'not stated' } of alerts) counts.set(severity, (counts.get(severity) ?? 0) + 1);
  return [...counts];
}

function TenantToday({ tenantId }: { readonly tenantId: string }) {
  return (
    <div className="space-y-3">
      <TerminalSeparator label={tenantId} />
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <Asked title="Last 24 hours" name="activity" ask={api.analytics.dashboardSummary}>
          {summary => (
            <div className="flex flex-wrap gap-6">
              <Figure value={formatCompactNumber(summary.total_events)} label="events" />
              <Figure value={formatCompactNumber(summary.total_sessions)} label="sessions" />
              <Figure value={formatCompactNumber(summary.unique_users)} label="users" />
            </div>
          )}
        </Asked>
        <Asked title="Alerts" name="alerts" ask={() => api.intelligence.alerts()}>
          {({ alerts, count }) => (
            <>
              <Figure value={String(count)} label="recorded" />
              <div className="flex flex-wrap gap-2 mt-2">
                {bySeverity(alerts).map(([severity, n]) => <Badge key={severity}>{severity}: {n}</Badge>)}
              </div>
            </>
          )}
        </Asked>
        <Asked title="Agent controllers" name="controllers" ask={api.agent.status}>
          {({ controllers, kill_switch }) => (
            <>
              <Figure value={`${controllers.filter(c => c.status === 'healthy').length} of ${controllers.length}`} label="reporting healthy" />
              {kill_switch && <p className="text-xs text-danger mt-1">Agents are stopped.</p>}
              <Link to="/command" className="text-xs text-accent hover:underline">Open Command</Link>
            </>
          )}
        </Asked>
      </div>
      <Asked title="What changed" name="insights" ask={api.automation.insights}>
        {insights => (insights.length === 0 ? <EmptyState title="Nothing unusual was found" /> : (
          <ul className="space-y-2">
            {insights.map((insight, i) => (
              <li key={i} className="flex items-center gap-2 text-sm text-text-primary">
                <Badge>{insight.severity}</Badge>
                <span>{insight.message}</span>
              </li>
            ))}
          </ul>
        ))}
      </Asked>
    </div>
  );
}

export function MissionPage() {
  const { health, isLoading, error, notShown } = useDiagnosticsData();
  return (
    <PageWrapper
      title="Fleet health"
      subtitle="The platform first, then the tenant you have open"
      actions={
        <div className="flex items-center gap-2">
          <LastTenantLink />
          <Link to="/review" className="text-xs text-accent hover:underline">Review queue</Link>
          <EnvironmentBadge environment={getEnvironment()} />
        </div>
      }
    >
      <RecommendationObservabilityPanel />
      {isLoading ? <LoadingState lines={5} />
        : error ? <ErrorState message={error} />
          : health === null ? <EmptyState title="No data available" />
            : <PlatformHealth health={health} notShown={notShown} />}
      <ForTenant>{tenantId => <TenantToday tenantId={tenantId} />}</ForTenant>
    </PageWrapper>
  );
}
