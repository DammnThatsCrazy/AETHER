import { useMemo } from 'react';
import {
  Card, CardHeader, CardTitle, CardContent,
  Badge, SeverityBadge, StatusIndicator, Button, EmptyState,
  Tabs, TabsList, TabsTrigger, TabsContent,
  DataTable, TerminalSeparator,
  ScrollArea,
} from '@aether/ui';
import { PageWrapper } from '@kyber/components/layout';
import { cn, formatRelativeTime, formatTimestamp } from '@kyber/lib/utils';
import { ActionError } from '@kyber/features/auth';
import { PermissionGate } from '@kyber/features/permissions';
import { useDiagnosticsData } from '@kyber/features/diagnostics';
import type { ErrorFingerprint, Severity, DependencyHealth, CircuitBreakerState, LagMetric } from '@kyber/types';

const SEVERITY_ORDER: readonly Severity[] = ['P0', 'P1', 'P2', 'P3', 'info'];

const circuitBreakerColor: Record<string, string> = {
  closed: 'text-success',
  open: 'text-danger',
  'half-open': 'text-warning',
};

const circuitBreakerBg: Record<string, string> = {
  closed: 'border-success/30',
  open: 'border-danger/30',
  'half-open': 'border-warning/30',
};

function LagCard({ title, lag }: { readonly title: string; readonly lag: LagMetric }) {
  const trendColor = lag.trend === 'improving' ? 'text-success' : lag.trend === 'degrading' ? 'text-danger' : 'text-text-secondary';
  const trendArrow = lag.trend === 'improving' ? '\u2193' : lag.trend === 'degrading' ? '\u2191' : lag.trend === 'stable' ? '\u2194' : '—';

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-3 gap-4 text-center">
          <div>
            <div className="text-2xl font-mono font-bold text-text-primary">{lag.currentMs ?? '—'}</div>
            <div className="text-xs text-text-secondary">Current (ms)</div>
          </div>
          <div>
            <div className="text-2xl font-mono font-bold text-text-secondary">{lag.avgMs ?? '—'}</div>
            <div className="text-xs text-text-secondary">Avg (ms)</div>
          </div>
          <div>
            <div className="text-2xl font-mono font-bold text-text-secondary">{lag.maxMs ?? '—'}</div>
            <div className="text-xs text-text-secondary">Max (ms)</div>
          </div>
        </div>
        <div className={cn('text-center mt-3 text-sm font-mono', trendColor)}>
          {trendArrow} {lag.trend}
        </div>
      </CardContent>
    </Card>
  );
}

export function DiagnosticsPage() {
  const { health, isLoading, error, notShown, suppressError, suppressFailure } = useDiagnosticsData();

  const fingerprintColumns = useMemo(() => [
    {
      key: 'fingerprint',
      header: 'Fingerprint',
      render: (row: ErrorFingerprint) => (
        <span className="font-mono text-accent">{row.fingerprint}</span>
      ),
    },
    {
      key: 'message',
      header: 'Message',
      render: (row: ErrorFingerprint) => (
        <span className="text-text-primary max-w-xs truncate block">{row.message}</span>
      ),
      className: 'max-w-xs',
    },
    {
      key: 'count',
      header: 'Count',
      render: (row: ErrorFingerprint) => (
        <span className="font-mono font-bold">{row.count}</span>
      ),
    },
    {
      key: 'severity',
      header: 'Severity',
      render: (row: ErrorFingerprint) => <SeverityBadge severity={row.severity} />,
    },
    {
      key: 'firstSeen',
      header: 'First Seen',
      render: (row: ErrorFingerprint) => (
        <span className="text-text-secondary">{formatRelativeTime(row.firstSeen)}</span>
      ),
    },
    {
      key: 'lastSeen',
      header: 'Last Seen',
      render: (row: ErrorFingerprint) => (
        <span className="text-text-secondary">{formatRelativeTime(row.lastSeen)}</span>
      ),
    },
    {
      key: 'suppressed',
      header: 'Suppress',
      render: (row: ErrorFingerprint) => (
        row.suppressed ? (
          <span className="text-xs font-mono text-warning">suppressed</span>
        ) : (
          <PermissionGate capability="kyber.incident.manage" fallback={<span className="text-xs font-mono text-text-muted">--</span>}>
            <Button size="sm" variant="ghost" onClick={() => void suppressError(row.fingerprint)}>Suppress</Button>
          </PermissionGate>
        )
      ),
    },
  ], [suppressError]);

  if (isLoading) {
    return (
      <PageWrapper title="System Diagnostics" subtitle="Loading...">
        <Card>
          <CardContent>
            <div className="text-center py-8 text-text-secondary">Loading diagnostics data...</div>
          </CardContent>
        </Card>
      </PageWrapper>
    );
  }

  if (error) {
    return (
      <PageWrapper title="System Diagnostics" subtitle="Error">
        <Card>
          <CardContent>
            <div className="text-center py-8 text-danger">{error}</div>
          </CardContent>
        </Card>
      </PageWrapper>
    );
  }

  if (!health) {
    return (
      <PageWrapper title="System Diagnostics" subtitle="No data">
        <Card>
          <CardContent>
            <div className="text-center py-8 text-text-secondary">No diagnostics data available.</div>
          </CardContent>
        </Card>
      </PageWrapper>
    );
  }

  const overallStatus = health.overall.status;

  return (
    <PageWrapper
      title="System Diagnostics"
      subtitle="Infrastructure health, circuit breakers, and error fingerprints"
      actions={
        <Badge variant={overallStatus === 'healthy' ? 'success' : overallStatus === 'degraded' ? 'warning' : 'danger'}>
          {overallStatus.toUpperCase()}
        </Badge>
      }
    >
      {/* Overall Health */}
      <Card>
        <CardContent>
          <div className="flex items-center gap-4 py-2">
            <StatusIndicator status={overallStatus} size="md" />
            <div>
              <div className="text-lg font-mono font-bold text-text-primary capitalize">{overallStatus}</div>
              {health.overall.message && (
                <div className="text-sm text-text-secondary">{health.overall.message}</div>
              )}
              <div className="text-xs text-text-muted mt-1">
                Last checked: {health.overall.lastChecked ? formatTimestamp(health.overall.lastChecked) : 'Unavailable'}
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {notShown && <p role="status" className="text-sm text-warning">{notShown}</p>}

      <Tabs defaultValue="dependencies">
        <TabsList>
          <TabsTrigger value="dependencies">Services</TabsTrigger>
          <TabsTrigger value="breakers">Circuit Breakers</TabsTrigger>
          <TabsTrigger value="errors">Error Fingerprints</TabsTrigger>
          <TabsTrigger value="metrics">Lag Metrics</TabsTrigger>
        </TabsList>

        {/* Dependencies Tab */}
        <TabsContent value="dependencies">
          {health.dependencies.length === 0 && <EmptyState title={notShown ? 'No service to show' : 'No service has recorded an error'} />}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            {health.dependencies.map((dep: DependencyHealth) => (
              <Card key={dep.name}>
                <CardHeader>
                  <CardTitle>
                    <div className="flex items-center justify-between">
                      <span className="font-mono">{dep.name}</span>
                      <StatusIndicator status={dep.status.status} size="sm" label={dep.status.status} />
                    </div>
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="space-y-2 text-xs">
                    <div className="flex justify-between">
                      <span className="text-text-secondary">Errors</span>
                      <span className="font-mono">{dep.errorCount ?? '—'}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-text-secondary">Last error</span>
                      <span className="font-mono">{dep.lastErrorAt ? formatRelativeTime(dep.lastErrorAt) : 'None recorded'}</span>
                    </div>
                    {dep.latencyMs !== null && (
                      <div className="flex justify-between">
                        <span className="text-text-secondary">Latency</span>
                        <span className="font-mono">{dep.latencyMs}ms</span>
                      </div>
                    )}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </TabsContent>

        {/* Circuit Breakers Tab */}
        <TabsContent value="breakers">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {health.circuitBreakers.map((cb: CircuitBreakerState) => (
              <Card key={cb.name} className={cn('border', circuitBreakerBg[cb.state])}>
                <CardHeader>
                  <CardTitle>
                    <div className="flex items-center justify-between">
                      <span className="font-mono">{cb.name}</span>
                      <span className={cn('text-xs font-mono font-bold uppercase', circuitBreakerColor[cb.state])}>
                        {cb.state}
                      </span>
                    </div>
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="space-y-2 text-xs">
                    <div className="flex justify-between">
                      <span className="text-text-secondary">Failure Count</span>
                      <span className={cn('font-mono', cb.failureCount > 0 ? 'text-danger font-bold' : 'text-text-muted')}>
                        {cb.failureCount}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-text-secondary">Last Failure</span>
                      <span className="text-text-secondary font-mono">
                        {cb.lastFailure ? formatRelativeTime(cb.lastFailure) : 'Never'}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-text-secondary">Next Retry</span>
                      <span className="text-text-secondary font-mono">
                        {cb.nextRetry ? formatRelativeTime(cb.nextRetry) : 'N/A'}
                      </span>
                    </div>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </TabsContent>

        {/* Error Fingerprints Tab */}
        <TabsContent value="errors">
          {/* Severity Distribution */}
          <Card className="mb-4">
            <CardHeader>
              <CardTitle>Severity Distribution</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex items-end gap-4">
                {SEVERITY_ORDER.map((sev) => {
                  const count = health.severityDistribution[sev];
                  const maxCount = Math.max(...Object.values(health.severityDistribution));
                  const heightPct = maxCount > 0 ? (count / maxCount) * 100 : 0;
                  return (
                    <div key={sev} className="flex flex-col items-center gap-1 flex-1">
                      <span className="text-xs font-mono font-bold text-text-primary">{count}</span>
                      <div className="w-full bg-surface-raised rounded-t relative" style={{ height: '80px' }}>
                        <div
                          className={cn(
                            'absolute bottom-0 w-full rounded-t',
                            sev === 'P0' ? 'bg-danger' : sev === 'P1' ? 'bg-warning' : sev === 'P2' ? 'bg-info' : sev === 'P3' ? 'bg-accent' : 'bg-text-muted',
                          )}
                          style={{ height: `${heightPct}%` }}
                        />
                      </div>
                      <SeverityBadge severity={sev} />
                    </div>
                  );
                })}
              </div>
            </CardContent>
          </Card>

          <TerminalSeparator />

          {/* Error Fingerprint Table */}
          <Card>
            <CardHeader>
              <CardTitle>Error Fingerprints</CardTitle>
            </CardHeader>
            <CardContent>
              <ActionError message={suppressFailure} />
              <ScrollArea maxHeight="400px">
                <DataTable
                  columns={fingerprintColumns}
                  data={health.errorFingerprints}
                  keyExtractor={(row) => row.fingerprint}
                />
              </ScrollArea>
            </CardContent>
          </Card>
        </TabsContent>

        {/* Lag Metrics Tab */}
        <TabsContent value="metrics">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <LagCard title="Event Processing Lag" lag={health.eventLag} />
            <LagCard title="Graph Synchronization Lag" lag={health.graphLag} />
          </div>
        </TabsContent>
      </Tabs>
    </PageWrapper>
  );
}
