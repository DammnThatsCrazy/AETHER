import { useState, useEffect, useCallback } from 'react';
import type { SystemHealth, DependencyHealth, CircuitBreakerState, ErrorFingerprint, Severity, HealthStatus } from '@kyber/types';
import { api } from '@kyber/lib/api/endpoints';

interface HealthApiResponse {
  status: string;
  timestamp?: string | undefined;
  services?: Record<string, { status: string; latency_ms?: number | undefined; error?: string | null | undefined }> | undefined;
  [key: string]: unknown;
}

interface ErrorsApiResponse {
  errors: {
    fingerprint: string;
    message: string;
    occurrence_count: number;
    first_seen: string;
    last_seen: string;
    severity: string;
    suppressed?: boolean | undefined;
  }[];
  count: number;
}

type CircuitBreakers = Record<string, { state: string; failures: number; last_failure?: string | null | undefined; next_retry?: string | null | undefined }>;
type Lag = Partial<{ current_ms: number; avg_ms: number; max_ms: number; trend: string }>;

interface DiagnosticReportResponse {
  generated_at?: string;
  service_health?: Record<string, { status: string; errors?: number; last_error?: string | null | undefined }>;
  event_lag?: Lag;
  graph_lag?: Lag;
  [key: string]: unknown;
}

/** The server's five severities (`ErrorSeverity` in shared/diagnostics) on Kyber's scale. */
const SEVERITY: Record<string, Severity> = { critical: 'P0', high: 'P1', medium: 'P2', low: 'P3', warning: 'info' };

function mapHealthStatus(raw: string): HealthStatus['status'] {
  if (raw === 'ok' || raw === 'healthy') return 'healthy';
  if (raw === 'degraded') return 'degraded';
  if (raw === 'unhealthy' || raw === 'down' || raw === 'critical') return 'unhealthy';
  return 'unknown';
}

function mapBreakerState(raw: string): CircuitBreakerState['state'] {
  if (raw === 'half_open') return 'half-open';
  return raw === 'closed' || raw === 'open' || raw === 'half-open' ? raw : 'unknown';
}

export function mapToSystemHealth(
  healthResp: HealthApiResponse,
  errorsResp: ErrorsApiResponse,
  circuitBreakers: CircuitBreakers,
  report: DiagnosticReportResponse,
): SystemHealth {
  const observedAt = healthResp.timestamp ?? report.generated_at;
  const checked = observedAt ? { lastChecked: observedAt } : {};
  const lag = (value: Lag | undefined): SystemHealth['eventLag'] => ({
    currentMs: typeof value?.current_ms === 'number' ? value.current_ms : null,
    avgMs: typeof value?.avg_ms === 'number' ? value.avg_ms : null,
    maxMs: typeof value?.max_ms === 'number' ? value.max_ms : null,
    trend: value?.trend === 'improving' || value?.trend === 'degrading' || value?.trend === 'stable'
      ? value.trend
      : 'unknown',
  });

  const dependencies: DependencyHealth[] = [
    ...Object.entries(healthResp.services ?? {}).map(([name, svc]) => ({
      name,
      status: { status: mapHealthStatus(svc.status), ...checked },
      latencyMs: svc.latency_ms ?? null,
      errorCount: null,
      lastErrorAt: undefined,
    })),
    ...Object.entries(report.service_health ?? {}).map(([name, svc]) => ({
      name,
      status: { status: mapHealthStatus(svc.status), ...checked },
      latencyMs: null,
      errorCount: svc.errors ?? null,
      lastErrorAt: svc.last_error ?? undefined,
    })),
  ];

  const cbStates: CircuitBreakerState[] = Object.entries(circuitBreakers).map(([name, cb]) => ({
    name,
    state: mapBreakerState(cb.state),
    failureCount: cb.failures,
    lastFailure: cb.last_failure ?? undefined,
    nextRetry: cb.next_retry ?? undefined,
  }));

  const errorFingerprints: ErrorFingerprint[] = errorsResp.errors.map(e => ({
    fingerprint: e.fingerprint,
    message: e.message,
    count: e.occurrence_count,
    firstSeen: e.first_seen,
    lastSeen: e.last_seen,
    severity: SEVERITY[e.severity] ?? 'info',
    suppressed: e.suppressed ?? false,
  }));

  const severityDistribution: Record<Severity, number> = { P0: 0, P1: 0, P2: 0, P3: 0, info: 0 };
  for (const ef of errorFingerprints) severityDistribution[ef.severity] += ef.count;

  return {
    overall: { status: mapHealthStatus(healthResp.status), ...checked },
    dependencies,
    circuitBreakers: cbStates,
    errorFingerprints,
    severityDistribution,
    eventLag: lag(report.event_lag),
    graphLag: lag(report.graph_lag),
  };
}

const reasonOf = (e: unknown) => (e instanceof Error ? e.message : 'The request failed');

/**
 * Health is open to every Kyber role; the rest is not. What was refused is
 * named in `notShown`, so an empty list is never read as "no errors".
 */
export function useDiagnosticsData() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notShown, setNotShown] = useState<string | null>(null);
  const [suppressFailure, setSuppressFailure] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.allSettled([
      api.diagnostics.health(), api.diagnostics.errors(), api.diagnostics.circuitBreakers(), api.diagnostics.report(),
    ]).then(([status, errors, breakers, report]) => {
      if (!active) return;
      setIsLoading(false);
      if (status.status === 'rejected') {
        setError(reasonOf(status.reason));
        return;
      }
      const parts = [['errors', errors], ['circuit breakers', breakers], ['services', report]] as const;
      const missing = parts.flatMap(([name, part]) => (part.status === 'rejected' ? [{ name, reason: reasonOf(part.reason) }] : []));
      setNotShown(missing.length === 0
        ? null
        : `Not shown: ${missing.map(m => m.name).join(', ')}. ${[...new Set(missing.map(m => m.reason))].join('. ')}`);
      setHealth(mapToSystemHealth(
        status.value,
        errors.status === 'fulfilled' ? errors.value : { errors: [], count: 0 },
        breakers.status === 'fulfilled' ? breakers.value : {},
        report.status === 'fulfilled' ? report.value : {},
      ));
    });
    return () => { active = false; };
  }, []);

  const suppressError = useCallback(async (fingerprint: string) => {
    setSuppressFailure(null);
    try {
      await api.diagnostics.suppressError(fingerprint);
      setHealth(prev => prev && {
        ...prev,
        errorFingerprints: prev.errorFingerprints.map(ef => (ef.fingerprint === fingerprint ? { ...ef, suppressed: true } : ef)),
      });
    } catch (err) {
      setSuppressFailure(reasonOf(err));
    }
  }, []);

  return { health, isLoading, error, notShown, suppressError, suppressFailure };
}
