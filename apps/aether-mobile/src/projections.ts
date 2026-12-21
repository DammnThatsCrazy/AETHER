/**
 * Aether Mobile projection layer (M3b).
 *
 * App-local typed client for the mobile-gateway projection endpoints:
 * `/v1/mobile/config`, `/v1/mobile/today`, `/v1/mobile/profile`,
 * `/v1/mobile/briefing`, `/v1/mobile/alerts`.
 *
 * The wire contracts live in `@olympuslabs/aether-shared` (`packages/shared/mobile-projection.ts`)
 * as parity-tested twins of the Python-authoritative builders
 * (`services/api/ingestion/mobile/projections.py`) and are re-exported here under the app-local
 * names the screens consume — a single canonical shape, no app-local drift.
 *
 * All screens are READ-ONLY by construction (M2 "no offline mutation" invariant):
 * these methods issue GETs only. Query parameters that scope a projection to the
 * requesting installation / principal (``installation_id``, ``user_id``) are passed
 * explicitly — the backend routes require them. Only redacted content is typed
 * here — notification titles are the backend's redacted projection, never raw
 * bodies/PII.
 */
import {
  HttpClient,
  normalizeBaseUrl,
  type HttpClientDeps,
  type MobileAlertsProjection,
  type MobileBriefingProjection,
  type MobileProfileSummary,
  type MobileSavedView,
  type MobileTodayProjection,
  type WireMobileConfig,
} from '@aether/mobile-core';

import { auth, config, deviceFetch } from './client';

// ── Canonical shared wire twins (re-exported app-local aliases) ──────────────

export type TodayProjection = MobileTodayProjection;
export type AlertsProjection = MobileAlertsProjection;
export type BriefingProjection = MobileBriefingProjection;
export type ProfileProjection = MobileProfileSummary;
export type SavedView = MobileSavedView;
export type MobileConfigWire = WireMobileConfig;

// ── Alert severity / banding (display concern; presentation, not wire truth) ─

/** Severity vocabulary (mirrors the shared notification contract). */
export const alertSeverities = ['P0', 'P1', 'P2', 'P3', 'info'] as const;
export type AlertSeverity = (typeof alertSeverities)[number];

/** Severity bands the Today digest groups counts by. */
export const alertBands = ['critical', 'high', 'medium', 'info'] as const;
export type AlertBand = (typeof alertBands)[number];

/** Band a severity falls into: P0/P1 → critical … info → info. */
export function bandForSeverity(severity: AlertSeverity): AlertBand {
  switch (severity) {
    case 'P0':
    case 'P1':
      return 'critical';
    case 'P2':
      return 'high';
    case 'P3':
      return 'medium';
    case 'info':
      return 'info';
  }
}

// ── Query-param builder (snake_case wire keys, URL-encoded values) ───────────

function withQuery(path: string, params: Record<string, string | undefined>): string {
  const entries = Object.entries(params).filter(
    (entry): entry is [string, string] => entry[1] !== undefined && entry[1] !== '',
  );
  if (entries.length === 0) return path;
  const qs = entries
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
    .join('&');
  return `${path}?${qs}`;
}

// ── Typed read-only client ───────────────────────────────────────────────────

const deps: HttpClientDeps = { fetch: deviceFetch, auth };

/** Typed GET client for the mobile-gateway projections. */
export class ProjectionClient {
  private readonly http: HttpClient;

  constructor() {
    this.http = new HttpClient(normalizeBaseUrl(config.apiBaseUrl), deps);
  }

  getConfig(installationId: string): Promise<MobileConfigWire> {
    return this.http.request<MobileConfigWire>(
      'GET',
      withQuery('/v1/mobile/config', { installation_id: installationId }),
    );
  }

  getToday(profileUserId?: string): Promise<TodayProjection> {
    return this.http.request<TodayProjection>(
      'GET',
      withQuery('/v1/mobile/today', { profile_user_id: profileUserId }),
    );
  }

  getProfile(userId: string): Promise<ProfileProjection> {
    return this.http.request<ProfileProjection>(
      'GET',
      withQuery('/v1/mobile/profile', { user_id: userId }),
    );
  }

  getBriefing(): Promise<BriefingProjection> {
    return this.http.request<BriefingProjection>('GET', '/v1/mobile/briefing');
  }

  getAlerts(): Promise<AlertsProjection> {
    return this.http.request<AlertsProjection>('GET', '/v1/mobile/alerts');
  }

  /** GET /v1/devices: the signed-in person's own installations (Workstream E). */
  getDevices(start: string, end: string): Promise<DevicesProjection> {
    return this.http.request<DevicesProjection>('GET', withQuery('/v1/devices', { start, end }));
  }

  /** GET /v1/executions/{id}/explain?run=: one action's graded runtime story. */
  getExecutionExplain(actionId: string, run: string): Promise<ExecutionExplainProjection> {
    return this.http.request<ExecutionExplainProjection>(
      'GET',
      withQuery(`/v1/executions/${encodeURIComponent(actionId)}/explain`, { run }),
    );
  }
}

// ── Workstream E runtime reads (services/api/actions/agent/execution_explain_routes.py) ──

export interface DeviceRow {
  installation_id: string;
  platform: string | null;
  app_kind: string | null;
  environment: string | null;
  app_version: string | null;
  roles: string[];
  registered_at: string | null;
  last_evidence_at: string | null;
  state: 'registered' | 'revoked';
  gaps: string[];
}

export interface DevicesProjection {
  state: string;
  devices: DeviceRow[];
  coverage: { with_evidence: number | null; eligible: number | null; ratio: number | null };
  next_cursor: string | null;
}

export interface ExplainInstallation {
  installation_id: string;
  platform?: string | null;
  state: string;
  grade: string;
}

export interface ExplainAttempt {
  invocation_id: string;
  requested_model: string | null;
  provider: string | null;
  model: string | null;
  model_version: string | null;
  compute_site: string | null;
  status: string | null;
  cost: string | null;
  currency: string | null;
  retry_of_invocation_id: string | null;
  executing_installation: ExplainInstallation | null;
  /** The client's own account of a call the server also recorded; never merged into the attempt. */
  client_reported: ({ grade: string } & Record<string, unknown>) | null;
  grades: Record<string, string>;
}

export interface ExecutionExplainProjection {
  state: string;
  action: { action_id: string; workflow_run_id?: string | null; status?: string | null; grade: string };
  agent: { agent_id: string | null; operator: { id: string | null; grade: string }; owner: { id: string | null; grade: string } };
  request_origin: { principal_id: string | null; installation: ExplainInstallation | null; grade: string };
  attempts: ExplainAttempt[];
  cost_total: { amount: string; currency: string } | null;
  total_state: string;
  known_cost_by_currency: Record<string, string>;
  gaps: Array<{ code: string } & Record<string, unknown>>;
}

/** Shared instance bound to the app's config + auth. */
export const projections = new ProjectionClient();
