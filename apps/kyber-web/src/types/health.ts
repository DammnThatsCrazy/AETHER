import type { HealthStatus, Severity } from './common';

export interface SystemHealth {
  readonly overall: HealthStatus;
  readonly dependencies: readonly DependencyHealth[];
  readonly circuitBreakers: readonly CircuitBreakerState[];
  readonly errorFingerprints: readonly ErrorFingerprint[];
  readonly severityDistribution: Record<Severity, number>;
  readonly eventLag: LagMetric;
  readonly graphLag: LagMetric;
}

export interface DependencyHealth {
  readonly name: string;
  readonly status: HealthStatus;
  readonly latencyMs: number | null;
  readonly errorCount: number | null;
  readonly lastErrorAt?: string | undefined;
}

export interface CircuitBreakerState {
  readonly name: string;
  readonly state: 'closed' | 'open' | 'half-open' | 'unknown';
  readonly failureCount: number;
  readonly lastFailure?: string | undefined;
  readonly nextRetry?: string | undefined;
}

export interface ErrorFingerprint {
  readonly fingerprint: string;
  readonly message: string;
  readonly count: number;
  readonly firstSeen: string;
  readonly lastSeen: string;
  readonly severity: Severity;
  readonly suppressed: boolean;
}

export interface LagMetric {
  readonly currentMs: number | null;
  readonly avgMs: number | null;
  readonly maxMs: number | null;
  readonly trend: 'improving' | 'degrading' | 'stable' | 'unknown';
}
