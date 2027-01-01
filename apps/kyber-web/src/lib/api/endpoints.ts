/**
 * KYBER API Endpoints — full coverage of the Aether backend.
 * All REST responses are wrapped in { data, status, timestamp }.
 * Each method extracts `.data` automatically unless noted.
 */
import { z } from 'zod';
import { RestClientError, restClient } from './rest/client';
import { log } from '@kyber/lib/logging';
import { fleetHealthResponseSchema, tenantDiagnosticsResponseSchema } from '@kyber/types/payment-rails';
import type {
  SessionsResponse, DevicesResponse, JourneysResponse, WalletsResponse,
  RelationshipsResponse, DelegationsResponse,
  UnifiedFinancialProfile, IntelligenceProfile,
  WalletRiskProfile, Web3WalletProfile, EntityCluster,
  AttributionJourney, WhyExplanation, BehavioralSignal,
  Profile360Response, EntityGraph,
} from '@olympuslabs/aether-shared';

// ─── Response wrapper ────────────────────────────────────────────────────────
const wrap = <T extends z.ZodType>(dataSchema: T) =>
  z.object({ data: dataSchema, status: z.string(), timestamp: z.string() });

/** Aether's own lists carry their cursor beside the rows, with no status. */
const listPageSchema = z.object({
  data: z.array(z.unknown()),
  pagination: z.object({ has_more: z.boolean(), next_cursor: z.string().nullish() }),
});
const toListPage = (page: z.infer<typeof listPageSchema>) => ({
  items: page.data, has_more: page.pagination.has_more, next_cursor: page.pagination.next_cursor ?? null,
});

/** A Kyber route about one tenant. The server refuses it unless that tenant is open. */
const kyberTenantPath = (tenantId: string, ...parts: string[]) =>
  ['/v1/kyber/tenants', ...[tenantId, ...parts].map(encodeURIComponent)].join('/');

// ─── Common primitives ───────────────────────────────────────────────────────
const unknownSchema = z.unknown();

const agentReviewsSchema = z.object({
  total: z.number(),
  batches: z.array(z.object({
    batch_id: z.string(),
    objective_id: z.string().nullish(),
    status: z.string(),
    created_at: z.string(),
    reviewed_by: z.string().nullish(),
    review_notes: z.string().nullish(),
    mutations: z.array(z.object({
      mutation_id: z.string(),
      mutation_class: z.number(),
      operation: z.string(),
      status: z.string(),
      target: z.record(z.string(), z.unknown()),
      diff: z.record(z.string(), z.unknown()),
    })),
  })),
});
export type AgentReviewBatch = z.infer<typeof agentReviewsSchema>['batches'][number];

/** `commit` is null when approving wrote nothing; `commit_blocked` then says why. */
const agentReviewApprovalSchema = z.object({
  commit: z.object({ results: z.array(z.object({ mutation_id: z.string(), status: z.string() })) }).nullable(),
  commit_blocked: z.string().nullable(),
});
export type AgentReviewApproval = z.infer<typeof agentReviewApprovalSchema>;

const demoSeedStatusSchema = z.object({
  seeded: z.boolean(),
  is_demo_tenant: z.boolean(),
  tenant_id: z.string(),
  tenant_name: z.string().nullable(),
  data_origin: z.string().nullable(),
  namespace: z.string(),
  dataset_version: z.string(),
  checksum: z.string(),
  run_count: z.number(),
  owned_record_count: z.number(),
  latest_run: z.object({
    seed_run_id: z.string().nullable(),
    dataset_version: z.string().nullable(),
    namespace: z.string().nullable(),
    tenant_id: z.string().nullable(),
    checksum: z.string().nullable(),
    status: z.string().nullable(),
    started_at: z.string().nullable(),
    completed_at: z.string().nullable(),
    inserted_counts: z.record(z.string(), z.number()),
    updated_counts: z.record(z.string(), z.number()),
    skipped_counts: z.record(z.string(), z.number()),
  }).nullable(),
});

export type DemoSeedStatus = z.infer<typeof demoSeedStatusSchema>;
const listOf = (item: z.ZodType) => z.object({ data: z.array(item), total: z.number(), has_more: z.boolean().optional() });

const buildQS = (params: Record<string, string | number | boolean | undefined>) => {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined) qs.set(k, String(v));
  }
  const s = qs.toString();
  return s ? `?${s}` : '';
};

// ─── Intelligence-projection plane helpers (risk360 / fraud360) ──────────────
// The read-only plane routes (/v1/risk360, /v1/fraud360) return a bare
// `ProjectionResult.model_dump(mode="json")` (and a bare health dict) — they do
// NOT add the shared { data, status, timestamp } envelope most Kyber REST routes
// return. A proxy/gateway MAY still add the envelope. `projectionPayload`
// accepts both shapes and normalizes to the inner payload so a bare model_dump
// never fails schema validation.
const projectionEnvelopeSchema = z.object({
  data: z.unknown(),
  status: z.string(),
  timestamp: z.string(),
});

function projectionPayload(value: unknown): unknown {
  if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
    const envelope = projectionEnvelopeSchema.safeParse(value);
    if (envelope.success) return envelope.data.data;
  }
  return value;
}

// 400/404/503 from a projection route means the plane cannot serve this request
// right now — routes not mounted (plane disabled), provider not registered, or
// subject kind unserved. Resolve those to `null` so the operator surfaces render
// a graceful "plane not enabled / not found" empty state instead of crashing on
// an error. Every other failure still throws to the caller.
function planeUnavailableToNull(err: unknown): null {
  if (err instanceof RestClientError && (err.status === 400 || err.status === 404 || err.status === 503)) {
    return null;
  }
  throw err;
}

// ─── Provider Runtime (Universal Provider Runtime) contract schemas ──────────
// The manifest-driven catalog shape for the Kyber provider-connections UI.
// Agreed contract with the backend (Team C) — the UI renders ONLY from this
// shape and never adds connector-specific code. Extra manifest keys survive via
// passthrough so operators can still see raw payload bytes.
const providerRuntimeEnvironmentAvailabilitySchema = z
  .object({
    local: z.boolean().default(false),
    integration: z.boolean().default(false),
    staging: z.boolean().default(false),
    production: z.boolean().default(false),
  })
  .passthrough();

const providerRuntimeReadinessSchema = z
  .object({
    // Coarse 1-5 productization level. 0 is the backend's fallback for a
    // manifest with no readiness (renders as unscored, not as a page failure).
    level: z.number().int().min(0).max(5),
    // Readiness token (replay_validated / credential_waiting / ...), if present.
    state: z.string().nullish(),
  })
  .passthrough();

const providerRuntimeAvailabilitySchema = z
  .object({
    environments: providerRuntimeEnvironmentAvailabilitySchema,
    tenant_self_service: z.boolean().nullish(),
    kyber_managed: z.boolean().nullish(),
    olympus_system: z.boolean().nullish(),
  })
  .passthrough();

const providerRuntimeAuthenticationSchema = z
  .object({
    // oauth2 | api_key | composite | webhook_only | none
    type: z.string(),
  })
  .passthrough();

const providerRuntimeCatalogEntrySchema = z
  .object({
    identity: z.string(),
    display_name: z.string(),
    category: z.string(),
    readiness: providerRuntimeReadinessSchema,
    availability: providerRuntimeAvailabilitySchema,
    authentication: providerRuntimeAuthenticationSchema,
    // Capability badges read from the plugin's honest adapter accessors:
    // auth/account/pull/webhook/report/stream/reconciliation → boolean.
    capabilities: z.record(z.string(), z.boolean()),
    certification_state: z.string(),
    // Installed-source attribution ("legacy" | "plugin" | ...).
    source: z.string().nullish(),
  })
  .passthrough();

/** The S3 envelope: { providers: [...], count }. */
const providerRuntimeCatalogEnvelopeSchema = z
  .object({
    providers: z.array(providerRuntimeCatalogEntrySchema),
    count: z.number(),
  })
  .passthrough();

const providerRuntimeHealthSchema = z
  .object({
    providers_loaded: z.number(),
    legacy_count: z.number().nullish(),
    native_count: z.number().nullish(),
    environment: z.string().nullish(),
  })
  .passthrough();

// ─── Shared schemas ───────────────────────────────────────────────────────────
const healthSchema = z.object({
  status: z.string(),
  uptime: z.number().optional(),
  version: z.string().optional(),
  services: z.record(z.string(), z.object({ status: z.string(), latency_ms: z.number().optional(), error: z.string().optional().nullable() }).passthrough()).optional(),
  timestamp: z.string().optional(),
}).passthrough();

/** /v1/cis/* answers are bare, without the usual envelope. */
const cisGlobalHealthSchema = z.object({
  tenants: z.array(z.object({
    tenant_id: z.string(),
    health_score: z.number().nullish(),
    drift_score: z.number().nullish(),
    contamination_index: z.number().nullish(),
    last_computed_at: z.string().nullish(),
  }).passthrough()),
}).passthrough();

const cisDriftSchema = z.object({
  window_hours: z.number(),
  clusters: z.array(z.object({
    cluster_id: z.string(),
    avg_drift: z.number().nullish(),
    max_drift: z.number().nullish(),
    alert_count: z.number(),
    last_seen: z.string().nullish(),
  }).passthrough()),
}).passthrough();

const cisForensicsSchema = z.object({
  origin_nodes: z.array(z.object({ node_id: z.string() }).passthrough()),
  propagation_path: z.array(z.string()),
  affected_nodes_count: z.number(),
  hallucination_chains: z.array(z.unknown()),
  unstable_agents: z.array(z.string()),
  max_contamination_score: z.number(),
}).passthrough();

const errorEntrySchema = z.object({
  fingerprint: z.string(),
  message: z.string(),
  occurrence_count: z.number(),
  first_seen: z.string(),
  last_seen: z.string(),
  severity: z.string(),
  service: z.string().optional(),
  category: z.string().optional(),
  resolved: z.boolean().optional(),
  suppressed: z.boolean().optional(),
}).passthrough();

const circuitBreakerSchema = z.record(z.string(), z.object({
  state: z.string(),
  failures: z.number(),
  last_failure: z.string().optional().nullable(),
  next_retry: z.string().optional().nullable(),
}).passthrough());

const alertSchema = z.object({
  id: z.string().optional(),
  name: z.string(),
  condition: z.string().optional(),
  channels: z.array(z.string()).optional(),
  severity: z.string().optional(),
  active: z.boolean().optional(),
  created_at: z.string().optional(),
}).passthrough();

const webhookSchema = z.object({
  id: z.string().optional(),
  url: z.string(),
  events: z.array(z.string()),
  active: z.boolean().optional(),
}).passthrough();

const taskSchema = z.object({
  task_id: z.string(),
  worker_type: z.string(),
  priority: z.string(),
  status: z.string(),
  created_at: z.string(),
  started_at: z.string().optional().nullable(),
  completed_at: z.string().optional().nullable(),
  result: z.unknown().optional().nullable(),
  error: z.string().optional().nullable(),
}).passthrough();

/** /v1/agent/health — every field optional + passthrough so the backend can grow the
 *  payload without breaking Kyber. The server nests the stop and the counts; the
 *  transform gives the page the flat values it shows. */
const agentOpsHealthSchema = z.object({
  status: z.string().optional(),
  kill_switch: z.union([z.boolean(), z.object({ enabled: z.boolean() }).passthrough()]).optional(),
  runs: z.object({
    queued: z.number().optional(),
    running: z.number().optional(),
    failed: z.number().optional(),
    stuck: z.number().optional(),
  }).passthrough().optional(),
  workers: z.object({ count: z.number().optional(), stale: z.number().optional() }).passthrough().optional(),
  queue_depth: z.number().optional(),
  worker_count: z.number().optional(),
  stale_workers: z.number().optional(),
  active_runs: z.number().optional(),
  failed_runs: z.number().optional(),
  stuck_runs: z.number().optional(),
}).passthrough().transform(health => ({
  ...health,
  kill_switch: typeof health.kill_switch === 'object' ? health.kill_switch.enabled : health.kill_switch,
  worker_count: health.worker_count ?? health.workers?.count,
  stale_workers: health.stale_workers ?? health.workers?.stale,
  queue_depth: health.queue_depth ?? health.runs?.queued,
  active_runs: health.active_runs ?? health.runs?.running,
  failed_runs: health.failed_runs ?? health.runs?.failed,
  stuck_runs: health.stuck_runs ?? health.runs?.stuck,
}));

const vertexSchema = z.object({
  vertex_id: z.string(),
  vertex_type: z.string().nullish(),
  properties: z.record(z.string(), z.unknown()).optional(),
}).passthrough();
export type GraphVertex = z.infer<typeof vertexSchema>;

const agentObjectiveSchema = z.object({
  objective_id: z.string(),
  goal: z.string(),
  type: z.string(),
  status: z.string(),
  priority: z.number(),
}).passthrough();

/** /v1/agent/runs — durable worker run records (snake_case per agent routes). */
const agentRunSchema = z.object({
  run_id: z.string(),
  tenant_id: z.string().optional(),
  objective_id: z.string().optional().nullable(),
  controller: z.string().optional(),
  queue: z.string().optional(),
  status: z.string(),
  attempt: z.number().optional(),
  created_at: z.string().optional(),
  updated_at: z.string().optional(),
  error: z.string().optional().nullable(),
}).passthrough();

const agentRunsResponseSchema = z.object({ runs: z.array(agentRunSchema) }).passthrough();

/** /v1/agent/briefings — operator briefings feed. */
const agentBriefingSchema = z.object({
  id: z.string(),
  tenant_id: z.string().optional(),
  type: z.string(),
  title: z.string(),
  body: z.string(),
  created_at: z.string(),
}).passthrough();

/** /v1/agent/ops/alerts — compressed operational alerts. */
const agentOpsAlertSchema = z.object({
  id: z.string(),
  severity: z.string(),
  kind: z.string(),
  message: z.string(),
  count: z.number(),
  dedupe_key: z.string().optional(),
  first_seen_at: z.string().optional(),
  last_seen_at: z.string().optional(),
}).passthrough();

const profileSchema = z.object({
  user_id: z.string().optional(),
  events: z.array(z.unknown()).optional(),
  connections: z.array(z.unknown()).optional(),
  timeline: z.array(z.unknown()).optional(),
  intelligence: z.record(z.string(), z.unknown()).optional(),
  identifiers: z.array(z.unknown()).optional(),
}).passthrough();

/** /v1/kyber/semantic/fleet-health — operator-scoped semantic fleet scorecard.
 *  Counts, abstention_rate, model_versions and status_breakdown are computed
 *  from the store. queue_lag_seconds / graph_promotion_rate /
 *  cross_tenant_contamination are HARDCODED backend placeholders (semantic
 *  routes overwrite them with 0/0/false) — parsed here so the payload
 *  round-trips, but the UI must never present them as live metrics. */
const semanticFleetHealthSchema = z.object({
  enabled_tenants: z.number(),
  classified_observations: z.number(),
  sentiment_observations: z.number().optional(),
  abstention_rate: z.number(),
  quarantined_observations: z.number(),
  consent_restricted_observations: z.number(),
  model_versions: z.array(z.string()),
  status_breakdown: z.record(z.string(), z.number()),
  queue_lag_seconds: z.number().optional(),
  graph_promotion_rate: z.number().optional(),
  cross_tenant_contamination: z.boolean().optional(),
}).passthrough();

/** /v1/kyber/semantic/review-queue — one open review item (semantic_review_queue row). */
const semanticReviewQueueItemSchema = z.object({
  id: z.string(),
  tenant_id: z.string(),
  queue_type: z.string(),
  subject_ref: z.string().nullable().optional(),
  source_event_id: z.string().nullable().optional(),
  status: z.string(),
  payload: z.record(z.string(), z.unknown()).optional(),
  created_at: z.string(),
}).passthrough();

/** /v1/kyber/semantic/review-queue — read-only display: no resolve/approve
 *  endpoint is exposed for this queue. `queues` is the canonical Kyber
 *  taxonomy appended by the route. */
const semanticReviewQueueSchema = z.object({
  items: z.array(semanticReviewQueueItemSchema),
  count: z.number(),
  counts_by_queue: z.record(z.string(), z.number()),
  queues: z.array(z.string()),
}).passthrough();

/** /v1/kyber/patterns — one discovered pattern as listed in the discovery queue. */
const discoveredPatternSummarySchema = z.object({
  pattern_id: z.string(),
  kind: z.string(),
  title: z.string(),
  summary: z.string().optional(),
  status: z.string(),
  priority: z.string().optional(),
  severity: z.string().optional(),
  severity_score: z.number().optional(),
  confidence: z.number(),
  confidence_cap: z.number().optional(),
  novelty: z.number().optional(),
  affected_entity_count: z.number(),
  risk_categories: z.array(z.string()),
  first_observed_at: z.string().nullable().optional(),
  last_observed_at: z.string().nullable().optional(),
  version: z.number().optional(),
  times_observed: z.number().optional(),
  suppressed_by_feedback: z.boolean().optional(),
  claim_state: z.string().optional(),
  detector_title: z.string().optional(),
  pinned: z.boolean().optional(),
  surfaced_at: z.string().nullable().optional(),
  changed_at: z.string().nullable().optional(),
  deprecated_at: z.string().nullable().optional(),
}).passthrough();

/** /v1/kyber/patterns/whats-new — new / changed / retired since this operator last looked. */
const patternWhatsNewSchema = z.object({
  scope: z.string(),
  withheld: z.boolean(),
  since: z.string(),
  since_source: z.string().optional(),
  last_seen_at: z.string().nullable(),
  new: z.array(discoveredPatternSummarySchema),
  changed: z.array(discoveredPatternSummarySchema),
  retired: z.array(discoveredPatternSummarySchema),
}).passthrough();

/** /v1/kyber/patterns/{id}/graph — the pattern as a renderable subgraph. */
const patternSubgraphSchema = z.object({
  pattern_id: z.string(),
  kind: z.string(),
  title: z.string().nullable(),
  nodes: z.array(z.object({ id: z.string(), kind: z.string(), label: z.string(), role: z.string() })),
  edges: z.array(z.object({ source: z.string(), target: z.string(), type: z.string() })),
  truncated: z.boolean(),
}).passthrough();

/** /v1/kyber/patterns/queue — the operator view of the surfaced feed (or one status). */
const discoveredPatternListSchema = z.object({
  items: z.array(discoveredPatternSummarySchema),
  count: z.number(),
  total: z.number(),
}).passthrough();

/** /v1/kyber/patterns/{id} — full record: evidence, competing explanations, review history. */
const discoveredPatternDetailSchema = discoveredPatternSummarySchema.extend({
  evidence: z.array(z.object({
    type: z.string(),
    basis: z.string(),
    strength: z.number(),
    detail: z.record(z.string(), z.unknown()),
    source_event_refs: z.array(z.string()),
  }).passthrough()),
  competing_explanations: z.array(z.object({ id: z.string(), note: z.string() })),
  affected_entities: z.array(z.object({ kind: z.string(), id: z.string(), key: z.string() }).passthrough()),
  review_history: z.array(z.record(z.string(), z.unknown())),
  similar_patterns: z.array(discoveredPatternSummarySchema.passthrough()),
  members: z.array(discoveredPatternSummarySchema.passthrough()),
  promotion: z.record(z.string(), z.unknown()).nullable().optional(),
}).passthrough();

export type DiscoveredPatternSummary = z.infer<typeof discoveredPatternSummarySchema>;
export type DiscoveredPatternList = z.infer<typeof discoveredPatternListSchema>;
export type DiscoveredPatternDetail = z.infer<typeof discoveredPatternDetailSchema>;
export type PatternWhatsNew = z.infer<typeof patternWhatsNewSchema>;
export type PatternSubgraph = z.infer<typeof patternSubgraphSchema>;

/** /v1/kyber/measurement/source-classification/operations — traffic-intelligence
 *  operations scorecard (spec §15.3). All fields optional + passthrough so the
 *  backend can grow the payload without breaking Kyber; counts default to 0 and
 *  rates to 0..1 floats in the UI. Source-class / proof-level breakdowns are
 *  open records keyed by the canonical registry vocabulary. */
const sourceClassificationOperationsSchema = z.object({
  tenant_id: z.string().optional(),
  window: z.object({ start: z.string().optional(), end: z.string().optional() }).passthrough().optional(),
  totals: z.object({
    touchpoints: z.number().optional(),
    attribution_eligible: z.number().optional(),
    machine_excluded: z.number().optional(),
  }).passthrough().optional(),
  classification_by_source_class: z.record(z.string(), z.number()).optional(),
  classification_by_proof_level: z.record(z.string(), z.number()).optional(),
  direct_unknown_rate: z.number().optional(),
  evidence_conflict_count: z.number().optional(),
  invalid_source_link_count: z.number().optional(),
  source_link_replay_count: z.number().optional(),
  handoff_correlation: z.object({
    success: z.number().optional(),
    expired: z.number().optional(),
    failed: z.number().optional(),
  }).passthrough().optional(),
  install_referrer_retrieval: z.record(z.string(), z.number()).optional(),
  universal_link_processing_count: z.number().optional(),
  deferred_attribution: z.object({
    resolved: z.number().optional(),
    unmatched: z.number().optional(),
    expired: z.number().optional(),
  }).passthrough().optional(),
  adattributionkit_ingestion_count: z.number().optional(),
  sdk_deep_link_parse_failures: z.number().optional(),
  reclassification_jobs: z.object({
    running: z.number().optional(),
    failed: z.number().optional(),
    completed: z.number().optional(),
  }).passthrough().optional(),
  utm_inconsistency_rate: z.number().optional(),
  classification_drift: z.object({
    legacy_vs_canonical_divergence_rate: z.number().nullable().optional(),
  }).passthrough().optional(),
}).passthrough();

// ─── Operator continuations (M5b router; mirror packages/shared/continuation.ts) ──
/** A typed reference to any first-class object (shared ContinuationContext twin). */
const continuationReferenceSchema = z.object({
  kind: z.string(),
  id: z.string(),
}).passthrough();

/** Human-facing summary of a continuation (shared ContinuationSummary twin). */
const continuationSummarySchema = z.object({
  title: z.string(),
  subtitle: z.string().nullable().optional(),
  last_meaningful_action: z.string().nullable().optional(),
}).passthrough();

/**
 * One durable operator continuation — wire twin of the shared
 * `ContinuationContext` contract (`packages/shared/continuation.ts`). Additive
 * fields stay open (passthrough) so the M5b router can grow the payload.
 */
const continuationContextSchema = z.object({
  version: z.string(),
  id: z.string(),
  principal_id: z.string(),
  tenant_id: z.string().nullable().optional(),
  app_kind: z.enum(['aether', 'kyber']).nullable().optional(),
  source_client: z.string(),
  surface: z.string(),
  resource_references: z.array(continuationReferenceSchema).optional(),
  canonical_context: z.record(z.string(), z.unknown()).nullable().optional(),
  summary: continuationSummarySchema,
  state_revision: z.number().optional(),
  sensitivity: z.string().optional(),
  freshness: z.string().nullable().optional(),
  expires_at: z.string().nullable().optional(),
  updated_at: z.string(),
}).passthrough();

/**
 * The backend selection token minted at handoff — wire twin of the shared
 * `ContinuationSelection` contract. `token` is the deep-link token the operator
 * copies to their phone.
 */
const continuationSelectionSchema = z.object({
  token: z.string(),
  tenant_scope: z.string(),
  principal_id: z.string(),
  mode: z.enum(['explicit', 'query']).optional(),
  resource_ids: z.array(z.string()).nullable().optional(),
  saved_view_id: z.string().nullable().optional(),
  query_id: z.string().nullable().optional(),
  as_of: z.string().nullable().optional(),
  expires_at: z.string().nullable().optional(),
  created_at: z.string(),
}).passthrough();

// ─── API ─────────────────────────────────────────────────────────────────────
export interface SystemSourcesView {
  readonly olympus: {
    readonly connections: ReadonlyArray<{
      readonly connection_id: string;
      readonly provider_identity: string;
      readonly display_name: string;
      readonly state: string;
      readonly credential_stored: boolean;
      readonly account_count: number;
      readonly updated_at?: string | null;
    }>;
    readonly grants: ReadonlyArray<{
      readonly grant_id: string;
      readonly source_id: string;
      readonly connector_id: string;
      readonly connector_class: string;
      readonly olympus_baseline_allowed: boolean;
      readonly model_training_allowed: boolean;
      readonly commercial_reuse_allowed: boolean;
      readonly granted_at: string;
    }>;
  };
  readonly tenants: {
    readonly providers: Record<string, { readonly connections: Record<string, number>; readonly grants: Record<string, number> }>;
    readonly tenant_count: number;
    readonly connection_count: number;
  };
  readonly truncated: boolean;
}

/** A part that could not be read carries `status: 'unavailable'` and no numbers. */
type SourcePart<T> = ({ readonly status: 'read' } & T) | { readonly status: 'unavailable' };
type StateCounts = { readonly by_state: Record<string, number>; readonly complete?: boolean };

export interface SourceOperationsView {
  readonly scope: string;
  readonly read_at: string;
  readonly recovery: {
    readonly jobs: SourcePart<{ readonly types: Record<string, { readonly by_state: Record<string, number> }>; readonly complete: boolean }>;
    readonly event_outbox: SourcePart<StateCounts & { readonly oldest_waiting_at: string | null; readonly dead_letter: number }>;
    readonly provider_syncs: SourcePart<StateCounts & { readonly drift: number }>;
    readonly agent_graph: SourcePart<StateCounts>;
  };
  readonly corrections: {
    readonly financial_reports: SourcePart<{
      readonly reports_read: number; readonly corrections: number; readonly replaced: number;
      readonly graph_shows_replaced: number; readonly complete: boolean;
    }>;
  };
  readonly withdrawals: {
    readonly clean_up: SourcePart<StateCounts & { readonly open_by_component: Record<string, number>; readonly oldest_open_at: string | null }>;
  };
  readonly impact: SourcePart<{
    readonly sources: ReadonlyArray<{
      readonly source_id: string; readonly events: number; readonly semantic_facts: number;
      readonly events_in_graph: number; readonly graph_records: number;
    }>;
    readonly events_read: number; readonly events_in_cold_storage: number; readonly complete: boolean;
  }>;
}

export interface SourceInventoryView {
  readonly scope: string;
  readonly count: number;
  readonly complete: boolean;
  readonly taken_at?: string;
  readonly systems: Record<string, { readonly status: string; readonly count?: number }>;
  readonly items: ReadonlyArray<{
    readonly source_id: string; readonly provider: string; readonly capability: string; readonly hosting: string;
    readonly state: string; readonly last_activity_at: string | null;
    readonly rights: ReadonlyArray<{ readonly rights_source: string; readonly grant: string }>;
    readonly accounts?: ReadonlyArray<{
      readonly account_id: string | null; readonly access?: string | null;
      readonly last_run?: {
        readonly status: string | null; readonly completed_at: string | null; readonly records_received: number | null;
        readonly records_rejected: number | null; readonly safe_error_code: string | null; readonly reconciliation_status: string | null;
      } | null;
    }>;
    readonly streams?: ReadonlyArray<{
      readonly stream: string; readonly state?: string | null; readonly through?: string | null; readonly installations?: number;
      /** What a collector outside Aether says about itself. Aether only judges how old the statement is. */
      readonly health?: {
        readonly status: string; readonly reported_at: string; readonly through: string | null; readonly target: string | null;
        readonly failures: number; readonly late: number; readonly new_source_fields: number; readonly schema_breaks: number;
      };
    }>;
  }>;
}

export interface SourceSnapshotsView {
  readonly items: readonly string[];
  readonly count: number;
  readonly schedule_enabled: boolean;
}

/** What a tenant's sources delivered in a window, against the facts made from it. */
export interface SourceReconciliationView {
  readonly since: string; readonly until: string;
  readonly bronze_rows: number; readonly facts_missing: number; readonly without_meaning: number;
  readonly externalized: number; readonly refused: number; readonly more: number;
}

interface RuleTimes {
  readonly domain: string; readonly valid_from: string | null; readonly valid_to: string | null; readonly tenant_id: string | null;
}
export interface SourceAuthorityRuleView extends RuleTimes {
  readonly rule_id: string; readonly source_precedence: readonly string[]; readonly conflict_strategy: string;
}
export interface EquivalenceKeyView extends RuleTimes {
  readonly key_id: string; readonly key_components: readonly string[]; readonly equivalence_window: string | null;
  readonly semantic_dedupe_policy: string;
}

export const api = {

  demoSeed: {
    status: (tenantId: string) =>
      restClient.get(
        `/v1/demo-seed/status${buildQS({ tenant_id: tenantId })}`,
        wrap(demoSeedStatusSchema),
      ).then(r => r.data),
  },

  // ── Analytics ──────────────────────────────────────────────────────────────
  analytics: {
    dashboardSummary: () =>
      restClient.get('/v1/analytics/dashboard/summary', wrap(z.object({
        period: z.string(),
        total_events: z.number(),
        total_sessions: z.number(),
        unique_users: z.number(),
        top_event_types: z.array(z.object({ event_type: z.string(), count: z.number() })),
      }).passthrough())).then(r => r.data),

    queryEvents: (query: {
      event_type?: string;
      start_date?: string;
      end_date?: string;
      user_id?: string;
      session_id?: string;
      limit?: number;
    }) =>
      restClient.post('/v1/analytics/events/query', listPageSchema, query).then(page => page.data),

    getEvent: (eventId: string) =>
      restClient.get(`/v1/analytics/events/${eventId}`, wrap(unknownSchema)).then(r => r.data),

    graphql: (query: string, variables?: Record<string, unknown>) =>
      restClient.post('/v1/analytics/graphql', wrap(z.object({
        data: z.unknown().nullable(),
        errors: z.array(z.object({ message: z.string() }).passthrough()).optional().nullable(),
      })), { query, variables }).then(r => r.data),

    export: (params: { format?: 'csv' | 'json' | 'parquet'; start_date?: string; end_date?: string; event_type?: string }) =>
      restClient.post('/v1/analytics/export', wrap(z.object({ export_id: z.string(), status: z.string() })), params).then(r => r.data),

    exportStatus: (exportId: string) =>
      restClient.get(`/v1/analytics/export/${exportId}`, wrap(z.object({ export_id: z.string(), status: z.string(), download_url: z.string().optional() }))).then(r => r.data),

    sources: () =>
      restClient.get('/v1/analytics/sources', wrap(unknownSchema)).then(r => r.data),

    getSource: (sourceId: string) =>
      restClient.get(`/v1/analytics/sources/${sourceId}`, wrap(unknownSchema)).then(r => r.data),

    channels: () =>
      restClient.get('/v1/analytics/channels', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Diagnostics ────────────────────────────────────────────────────────────
  diagnostics: {
    health: () =>
      restClient.get('/v1/diagnostics/health', wrap(healthSchema)).then(r => r.data),

    errors: (params?: { severity?: string; limit?: number; resolved?: boolean }) =>
      restClient.get(`/v1/diagnostics/errors${buildQS({ ...params })}`, wrap(z.object({
        errors: z.array(errorEntrySchema), count: z.number(),
      }))).then(r => r.data),

    report: () =>
      restClient.get('/v1/diagnostics/report', wrap(z.object({
        generated_at: z.string(),
        service_health: z.record(z.string(), z.object({ status: z.string(), errors: z.number(), last_error: z.string().nullish() }).passthrough()),
      }).passthrough())).then(r => r.data),

    resolveError: (fingerprint: string) =>
      restClient.post(`/v1/diagnostics/errors/${fingerprint}/resolve`, wrap(z.object({ fingerprint: z.string(), resolved: z.boolean() }))),

    suppressError: (fingerprint: string) =>
      restClient.post(`/v1/kyber/platform/diagnostics/errors/${encodeURIComponent(fingerprint)}/suppress`, wrap(z.object({ fingerprint: z.string(), suppressed: z.boolean() }))),

    circuitBreakers: () =>
      restClient.get('/v1/diagnostics/circuit-breakers', wrap(circuitBreakerSchema)).then(r => r.data),
  },

  // ── Intelligence ───────────────────────────────────────────────────────────
  intelligence: {
    alerts: (limit = 50) =>
      restClient.get(`/v1/intelligence/alerts?limit=${limit}`, wrap(z.object({ alerts: z.array(alertSchema), count: z.number(), queried_at: z.string().optional() }))).then(r => r.data),

    walletRisk: (address: string) =>
      restClient.get(`/v1/intelligence/wallet/${address}/risk`, wrap(unknownSchema)).then(r => r.data as WalletRiskProfile),

    walletProfile: (address: string) =>
      restClient.get(`/v1/intelligence/wallet/${address}/profile`, wrap(unknownSchema)).then(r => r.data as Web3WalletProfile),

    entityCluster: (entityId: string) =>
      restClient.get(`/v1/intelligence/entity/${entityId}/cluster`, wrap(unknownSchema)).then(r => r.data as EntityCluster),

    protocolAnalytics: (protocolId: string) =>
      restClient.get(`/v1/intelligence/protocol/${protocolId}/analytics`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Agent / Controllers ────────────────────────────────────────────────────
  agent: {
    status: () =>
      restClient.get('/v1/agent/status', wrap(z.object({
        kill_switch: z.boolean(),
        controllers: z.array(z.object({
          controller: z.string(), status: z.string(), queue_depth: z.number(), worker_count: z.number(), updated_at: z.string().nullish(),
        }).passthrough()),
      }).passthrough())).then(r => r.data),

    getTask: (taskId: string) =>
      restClient.get(`/v1/agent/tasks/${taskId}`, wrap(taskSchema)).then(r => r.data),

    submitTask: (workerType: string, priority: string, payload: Record<string, unknown>) =>
      restClient.post('/v1/agent/tasks', wrap(taskSchema), { worker_type: workerType, priority, payload }),

    health: () =>
      restClient.get('/v1/agent/health', wrap(agentOpsHealthSchema)).then(r => r.data),

    controllersStatus: () =>
      restClient.get('/v1/agent/controllers/status', wrap(unknownSchema)).then(r => r.data),

    /** Run history — filterable by status (queued|running|completed|failed|retry|stale) and objective. */
    runs: (params?: { status?: string; objectiveId?: string; limit?: number }) =>
      restClient.get(`/v1/agent/runs${buildQS({ status: params?.status, objective_id: params?.objectiveId, limit: params?.limit })}`, wrap(agentRunsResponseSchema)).then(r => r.data),

    /** Stuck/recoverable runs. NOTE: POST /v1/agent/runs/{run_id}/status is worker-only — never called from the UI. */
    stuckRuns: () =>
      restClient.get('/v1/agent/runs/stuck', wrap(agentRunsResponseSchema)).then(r => r.data),

    briefings: (limit = 50) =>
      restClient.get(`/v1/agent/briefings${buildQS({ limit })}`, wrap(z.object({ briefings: z.array(agentBriefingSchema) }).passthrough())).then(r => r.data),

    generateBriefing: () =>
      restClient.post('/v1/agent/briefings/generate', wrap(unknownSchema), {}).then(r => r.data),

    opsAlerts: () =>
      restClient.get('/v1/agent/ops/alerts', wrap(z.object({ alerts: z.array(agentOpsAlertSchema) }).passthrough())).then(r => r.data),

    submitObjective: (goal: string, payload: Record<string, unknown> = {}, options?: { objectiveType?: string; severity?: string; priority?: number; idempotencyKey?: string }) =>
      restClient.post('/v1/agent/objectives', wrap(unknownSchema), {
        goal,
        payload,
        objective_type: options?.objectiveType ?? 'operator_directive',
        severity: options?.severity ?? 'medium',
        priority: options?.priority ?? 2,
        idempotency_key: options?.idempotencyKey ?? '',
      }).then(r => r.data),

    objectives: (status?: string, limit = 100) =>
      restClient.get(`/v1/agent/objectives${buildQS({ status, limit })}`, wrap(z.object({ objectives: z.array(agentObjectiveSchema) }).passthrough())).then(r => r.data),

    objective: (objectiveId: string) =>
      restClient.get(`/v1/agent/objectives/${objectiveId}`, wrap(unknownSchema)).then(r => r.data),

    pauseObjective: (objectiveId: string, reason = '') =>
      restClient.post(`/v1/agent/objectives/${objectiveId}/pause`, wrap(unknownSchema), { reason }).then(r => r.data),

    resumeObjective: (objectiveId: string, reason = '') =>
      restClient.post(`/v1/agent/objectives/${objectiveId}/resume`, wrap(unknownSchema), { reason }).then(r => r.data),

    cancelObjective: (objectiveId: string, reason = '') =>
      restClient.post(`/v1/agent/objectives/${objectiveId}/cancel`, wrap(unknownSchema), { reason }).then(r => r.data),

    dispatch: (objectiveId: string, controller = 'nous') =>
      restClient.post('/v1/agent/dispatch', wrap(unknownSchema), { objective_id: objectiveId, controller }).then(r => r.data),

    reviewBatches: (tenantId: string, params: { limit: number; offset: number } | { batch_id: string }) =>
      restClient.get(`${kyberTenantPath(tenantId, 'agent-reviews')}${buildQS({ ...params })}`, wrap(agentReviewsSchema)).then(r => r.data),

    approveReviewBatch: (tenantId: string, batchId: string, reason: string) =>
      restClient.post(kyberTenantPath(tenantId, 'agent-reviews', batchId, 'approve'), wrap(agentReviewApprovalSchema), { reason }).then(r => r.data),

    rejectReviewBatch: (tenantId: string, batchId: string, reason: string) =>
      restClient.post(kyberTenantPath(tenantId, 'agent-reviews', batchId, 'reject'), wrap(unknownSchema), { reason }).then(r => r.data),

    events: (params?: { objectiveId?: string; limit?: number }) =>
      restClient.get(`/v1/agent/events${buildQS({ objective_id: params?.objectiveId, limit: params?.limit })}`, wrap(unknownSchema)).then(r => r.data),

    agentGraph: (agentId: string, layer = 'all') =>
      restClient.get(`/v1/agent/${agentId}/graph?layer=${layer}`, wrap(unknownSchema)).then(r => r.data),

    agentTrust: (agentId: string) =>
      restClient.get(`/v1/agent/${agentId}/trust`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Profile — full + all contextual sub-resources ─────────────────────────
  profile: {
    /** Full holistic profile — identity, consent, timeline, graph, intelligence, lake data. */
    full: (userId: string, opts?: { timeline_limit?: number }) =>
      restClient.get(`/v1/profile/${userId}?include_timeline=true&include_graph=true&include_intelligence=true&include_lake=true${opts?.timeline_limit ? `&timeline_limit=${opts.timeline_limit}` : ''}`, wrap(profileSchema)).then(r => r.data),

    /** Dashboard-ready snapshot — frequency, recency, top events, loyalty tier, risk scores. */
    summary: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/summary`, wrap(unknownSchema)).then(r => r.data),

    /** Chronological event stream for the user. */
    timeline: (userId: string, params?: { limit?: number; event_type?: string }) =>
      restClient.get(`/v1/profile/${userId}/timeline${buildQS({ ...params })}`, wrap(z.object({ user_id: z.string(), events: z.array(z.unknown()), count: z.number() }))).then(r => r.data),

    /** Graph neighbourhood — identity links, ownership, delegation edges. */
    graph: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/graph`, wrap(unknownSchema)).then(r => r.data),

    /** Session rollups — device type, OS, browser, platform, geo, entry/exit URL, duration. */
    sessions: (userId: string, limit = 20) =>
      restClient.get(`/v1/profile/${userId}/sessions?limit=${limit}`, wrap(unknownSchema)).then(r => r.data as SessionsResponse),

    /** Observed devices — deterministic + probabilistic fingerprint matches. */
    devices: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/devices`, wrap(unknownSchema)).then(r => r.data as DevicesResponse),

    /** Platform distribution — web / iOS / Android / SDK / API with event counts. */
    platforms: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/platforms`, wrap(unknownSchema)).then(r => r.data),

    /** Cross-session journey chains — steps, drop-off flags, campaign linkage. */
    journeys: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/journeys`, wrap(unknownSchema)).then(r => r.data as JourneysResponse),

    /**
     * Web3 wallet profiles — for every wallet linked to the user:
     * balances by token, recent transactions, protocol interactions,
     * on-chain loyalty signals, and wallet risk scores.
     */
    wallets: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/wallets`, wrap(unknownSchema)).then(r => r.data as WalletsResponse),

    /** All identifiers — wallets, emails, device IDs, session IDs, social handles. */
    identifiers: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/identifiers`, wrap(unknownSchema)).then(r => r.data),

    /**
     * Earned rewards, redeemed rewards, loyalty tier, points balance,
     * campaign participation history, and lifetime value (Web2 + Web3 unified).
     */
    rewards: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/rewards`, wrap(unknownSchema)).then(r => r.data),

    /**
     * Financial profile — Web2 payments + Web3 on-chain flows unified:
     * inflows, outflows, settlements, transfers by asset, top counterparties.
     */
    financials: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/financials`, wrap(unknownSchema)).then(r => r.data as UnifiedFinancialProfile),

    /** Typed relationship edges — ownership, delegation, H2H/H2A/A2H/A2A flows. */
    relationships: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/relationships`, wrap(unknownSchema)).then(r => r.data as RelationshipsResponse),

    /** Protocol interactions derived from event stream + economic graph. */
    protocols: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/protocols`, wrap(unknownSchema)).then(r => r.data),

    /** Intelligence layer — risk scores, trust scores, anomaly scores, model features. */
    intelligence: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/intelligence`, wrap(unknownSchema)).then(r => r.data as IntelligenceProfile),

    /** Data provenance — source attribution for every data point in the profile. */
    provenance: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/provenance`, wrap(unknownSchema)).then(r => r.data),

    /** Generic deep-drill on any linked object (e.g. a specific wallet, journey, device). */
    drill: (userId: string, objectType: string, objectId: string) =>
      restClient.get(`/v1/profile/${userId}/drill/${objectType}/${objectId}`, wrap(unknownSchema)).then(r => r.data),

    /** Gold-tier data lake view for a specific domain (identity | market | onchain | social). */
    lake: (userId: string, domain: 'identity' | 'market' | 'onchain' | 'social') =>
      restClient.get(`/v1/profile/${userId}/lake/${domain}`, wrap(unknownSchema)).then(r => r.data),

    /** Aggregated social intelligence — 12 platforms with summary (total_followers_deduped, influence_level, etc.).
     *  Backend: GET /v1/profile/{id}/social-intelligence?window={window} */
    socialIntelligence: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/social-intelligence${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),

    resolve: (params: { wallet?: string; email?: string; device?: string; session?: string; social?: string; customer?: string }) =>
      restClient.get(`/v1/profile/resolve${buildQS(params)}`, wrap(z.object({ resolved_user_id: z.string() }))).then(r => r.data),

    /** Agent profiles linked to this entity. */
    agents: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/agents`, wrap(unknownSchema)).then(r => r.data),

    /** Active and historical delegations. */
    delegations: (userId: string, opts?: { role?: 'grantor' | 'grantee' | 'both'; active?: boolean }) =>
      restClient.get(`/v1/profile/${userId}/delegations${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Asset transfer flows in/out of this entity. */
    flows: (userId: string, limit = 100) =>
      restClient.get(`/v1/profile/${userId}/flows?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Behavior snapshot: automation ratio, decision latency, anomaly flags. */
    behavior: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/behavior`, wrap(unknownSchema)).then(r => r.data),

    /** Next-action predictions and risk projections. */
    predictions: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/predictions`, wrap(unknownSchema)).then(r => r.data),

    /** Campaign attribution derived from the analytics stream. */
    campaigns: (userId: string, limit = 50) =>
      restClient.get(`/v1/profile/${userId}/campaigns?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Multi-touch attribution touchpoints (first/last touch, conversion chain). */
    attribution: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/attribution?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Consent state, activation eligibility, DSR state, allowed use-cases. */
    consent: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/consent`, wrap(unknownSchema)).then(r => r.data),

    /** Activation eligibility: allowed/observe_only/restricted/blocked. */
    activationEligibility: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/activation-eligibility`, wrap(unknownSchema)).then(r => r.data),

    /** Profile quality scorecard: completeness, freshness, confidence, readiness. */
    quality: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/quality`, wrap(unknownSchema)).then(r => r.data),

    /** Per-dimension data freshness: sources, last update, stale warnings. */
    dataFreshness: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/data-freshness`, wrap(unknownSchema)).then(r => r.data),

    /** Unified economic profile (Web2 + Web3 + agentic). */
    economic: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/economic?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Economic sub-view: Web3 asset composition, PNL, trading profile. */
    economicWeb3: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/economic/web3?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Economic sub-view: TradFi/Web2 financial signals (requires 'credit' consent). */
    economicWeb2: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/economic/web2?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Economic sub-view: Agentic spend, delegations, settlement summary. */
    economicAgentic: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/economic/agentic`, wrap(unknownSchema)).then(r => r.data),

    /** Economic sub-view: Campaign-level ROAS, CPA, LTV. */
    economicCampaigns: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/economic/campaigns?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Economic risk warnings: anomalies, source gaps, stale flags. */
    economicWarnings: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/economic/warnings`, wrap(unknownSchema)).then(r => r.data),

    /** Agent execution history (as owner or participant). */
    agentExecutions: (userId: string, opts?: { limit?: number; status?: string }) =>
      restClient.get(`/v1/profile/${userId}/agent-executions${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Entity-level actions (decisions executed, operations initiated). */
    actions: (userId: string, limit = 100) =>
      restClient.get(`/v1/profile/${userId}/actions?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Raw event stream (alias to timeline with optional type filter). */
    events: (userId: string, opts?: { limit?: number; event_type?: string }) =>
      restClient.get(`/v1/profile/${userId}/events${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Entity tier (Whale/Shark/Dolphin/Fish/Shrimp) + percentile rank. */
    tier: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/tier?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** On-chain portfolio composition by asset category. */
    assetComposition: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/asset-composition?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Realized + unrealized PNL and TVL delta. */
    pnl: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/pnl?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** On-chain trading behavior: favorite pairs, protocol loyalty, gas strategy. */
    tradingProfile: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/trading-profile?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** City-level location history. */
    locationHistory: (userId: string, opts?: { window?: string; limit?: number }) =>
      restClient.get(`/v1/profile/${userId}/location-history${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** 24×7 activity heatmap in entity's primary timezone. */
    temporalHeatmap: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/temporal-heatmap?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Per-journey ROAS, CPA, LTV, retarget score. */
    journeyEconomics: (userId: string, opts?: { window?: string; limit?: number }) =>
      restClient.get(`/v1/profile/${userId}/journey-economics${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Conversion rate and average value per device type. */
    devicePerformance: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/device-performance?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Staged conversion funnel. */
    funnel: (userId: string, opts?: { window?: string; campaign_id?: string }) =>
      restClient.get(`/v1/profile/${userId}/funnel${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Median time between funnel stage conversions. */
    timeToConvert: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/time-to-convert?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Retargeting recommendations for analyst review. */
    retargetRecommendations: (userId: string, opts?: { status?: string; limit?: number }) =>
      restClient.get(`/v1/profile/${userId}/retarget-recommendations${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Protocol metrics: TVL, volume, fee revenue (DAO/Protocol entity types). */
    protocolMetrics: (userId: string, window = '30d') =>
      restClient.get(`/v1/profile/${userId}/protocol-metrics?window=${window}`, wrap(unknownSchema)).then(r => r.data),

    /** Governance proposals, votes, participation rate. */
    governanceActivity: (userId: string, opts?: { window?: string; limit?: number }) =>
      restClient.get(`/v1/profile/${userId}/governance-activity${buildQS({ ...opts })}`, wrap(unknownSchema)).then(r => r.data),

    /** Entity recommendations: intelligence, retarget, next best action. */
    recommendations: (userId: string, limit = 20) =>
      restClient.get(`/v1/profile/${userId}/recommendations?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Outcome history linked to this entity. */
    outcomes: (userId: string, limit = 20) =>
      restClient.get(`/v1/profile/${userId}/outcomes?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Full outcome ledger: recs → decisions → actions → outcomes → feedback. */
    outcomeLedger: (userId: string, limit = 100) =>
      restClient.get(`/v1/profile/${userId}/outcome-ledger?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Primary identity cluster. */
    cluster: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/cluster`, wrap(unknownSchema)).then(r => r.data),

    /** All clusters this entity belongs to. */
    clusters: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/clusters`, wrap(unknownSchema)).then(r => r.data),

    /** Identity confidence score breakdown. */
    identityConfidence: (userId: string) =>
      restClient.get(`/v1/profile/${userId}/identity-confidence`, wrap(unknownSchema)).then(r => r.data),

    /** Identity merge history (empty envelope if unavailable). */
    mergeHistory: (userId: string, limit = 50) =>
      restClient.get(`/v1/profile/${userId}/merge-history?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    /** Identity split history (empty envelope if unavailable). */
    splitHistory: (userId: string, limit = 50) =>
      restClient.get(`/v1/profile/${userId}/split-history?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Profile360 normalized surfaces ─────────────────────────────────────────
  profile360: {
    full: (entityType: string, entityId: string) =>
      restClient.get(`/v1/profile360/${entityType}/${entityId}?include=identity,system,financial,graph,timeline,analytics,debug`, wrap(unknownSchema)).then(r => r.data as Profile360Response),

    graph: (entityType: string, entityId: string, params?: { cursor?: string; limit?: number; start?: string; end?: string }) =>
      restClient.get(`/v1/profile360/${entityType}/${entityId}/graph${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    timeline: (entityType: string, entityId: string, params?: { cursor?: string; limit?: number; start?: string; end?: string; type?: string }) =>
      restClient.get(`/v1/profile360/${entityType}/${entityId}/timeline${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Identity ───────────────────────────────────────────────────────────────
  identity: {
    getProfile: (userId: string) =>
      restClient.get(`/v1/identity/profiles/${userId}`, wrap(profileSchema)).then(r => r.data),

    createProfile: (profile: Record<string, unknown>) =>
      restClient.post('/v1/identity/profiles', wrap(profileSchema), profile).then(r => r.data),

    updateProfile: (userId: string, updates: Record<string, unknown>) =>
      restClient.put(`/v1/identity/profiles/${userId}`, wrap(profileSchema), updates).then(r => r.data),

    mergeProfiles: (primaryId: string, secondaryId: string) =>
      restClient.post('/v1/identity/merge', wrap(unknownSchema), { primary_id: primaryId, secondary_id: secondaryId }).then(r => r.data),

    graphNeighborhood: (userId: string) =>
      restClient.get(`/v1/identity/profiles/${userId}/graph`, wrap(z.object({ user_id: z.string(), connections: z.array(z.unknown()) }).passthrough())).then(r => r.data),
  },

  // ── Entities ───────────────────────────────────────────────────────────────
  entities: {
    list: (params?: { entity_type?: string; limit?: number; offset?: number }) =>
      restClient.get(`/v1/entities${buildQS({ ...params })}`, wrap(z.object({ entities: z.array(z.unknown()), count: z.number() }))).then(r => r.data),

    get: (entityId: string) =>
      restClient.get(`/v1/entities/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    getGraph: (entityId: string) =>
      restClient.get(`/v1/entities/${entityId}/graph`, wrap(unknownSchema)).then(r => r.data as EntityGraph),

    search: (query: string, type?: string, limit = 20) =>
      restClient.get(`/v1/entities/search${buildQS({ q: query, type, limit })}`, wrap(z.object({ results: z.array(z.unknown()), total: z.number() }))).then(r => r.data),
  },

  // ── Tenant graph ───────────────────────────────────────────────────────────
  tenantGraph: {
    vertices: (tenantId: string) =>
      restClient.get(`/v1/kyber/graph/tenants/${encodeURIComponent(tenantId)}`, wrap(z.object({
        tenantVisible: z.object({ vertices: z.array(vertexSchema), truncated: z.boolean() }).passthrough(),
      }).passthrough())).then(r => r.data.tenantVisible),

    around: (tenantId: string, vertexId: string) =>
      restClient.get(`/v1/kyber/graph/tenants/${encodeURIComponent(tenantId)}/entities/${encodeURIComponent(vertexId)}`, wrap(z.object({
        tenantVisible: z.object({
          found: z.boolean(), anchor: vertexSchema.nullish(), neighbors: z.array(vertexSchema).optional(), truncated: z.boolean().optional(),
        }).passthrough(),
      }).passthrough())).then(r => r.data.tenantVisible),
  },

  // ── Notifications ──────────────────────────────────────────────────────────
  notifications: {
    listAlerts: () =>
      restClient.get('/v1/notifications/alerts', wrap(z.array(alertSchema))).then(r => r.data),

    createAlert: (alert: { name: string; condition: string; channels: string[]; recipients?: string[] }) =>
      restClient.post('/v1/notifications/alerts', wrap(alertSchema), alert),

    listWebhooks: () =>
      restClient.get('/v1/notifications/webhooks', wrap(z.array(webhookSchema))).then(r => r.data),

    createWebhook: (webhook: { url: string; events: string[]; secret?: string }) =>
      restClient.post('/v1/notifications/webhooks', wrap(webhookSchema), webhook),

    deleteWebhook: (webhookId: string) =>
      restClient.delete(`/v1/notifications/webhooks/${webhookId}`, wrap(z.object({ deleted: z.boolean() }))),
  },

  // ── Population ─────────────────────────────────────────────────────────────
  population: {
    summary: () =>
      restClient.get('/v1/population/summary', wrap(z.object({
        total_groups: z.number().optional(), total_members: z.number().optional(),
        by_type: z.record(z.string(), z.number()).optional(), computed_at: z.string().optional(),
      }).passthrough())).then(r => r.data),

    groups: (type?: string, limit = 50) =>
      restClient.get(`/v1/population/groups${buildQS({ population_type: type, limit })}`, wrap(z.object({ groups: z.array(z.unknown()), count: z.number() }))).then(r => r.data),
  },

  // ── Behavioral ─────────────────────────────────────────────────────────────
  behavioral: {
    summary: () =>
      restClient.get('/v1/behavioral/summary', wrap(z.object({
        total_signals: z.number().optional(), by_family: z.record(z.string(), z.number()).optional(),
        top_families: z.array(z.unknown()).optional(), computed_at: z.string().optional(),
      }).passthrough())).then(r => r.data),

    scan: (entityId: string) =>
      restClient.post(`/v1/behavioral/scan/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    entity: (entityId: string) =>
      restClient.get(`/v1/behavioral/entity/${entityId}`, wrap(unknownSchema)).then(r => r.data as { entity_id: string; signals: BehavioralSignal[] }),

    signals: (entityId: string, params?: { family?: string; limit?: number }) =>
      restClient.get(`/v1/behavioral/entity/${entityId}/signals${buildQS({ ...params })}`, wrap(z.object({ entity_id: z.string(), signals: z.array(z.unknown()), count: z.number() }))).then(r => r.data as { entity_id: string; signals: BehavioralSignal[]; count: number }),

    /** Signal registry — definitions, families, source events, outputs, consumers. */
    registry: () =>
      restClient.get('/v1/behavioral/registry', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Behavior (snapshot history) ────────────────────────────────────────────
  behavior: {
    latest: (entityId: string) =>
      restClient.get(`/v1/behavior/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    history: (entityId: string, params?: { window?: string; limit?: number }) =>
      restClient.get(`/v1/behavior/${entityId}/history${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Expectations ───────────────────────────────────────────────────────────
  expectations: {
    summary: () =>
      restClient.get('/v1/expectations/summary', wrap(unknownSchema)).then(r => r.data),

    contradictions: (limit = 50) =>
      restClient.get(`/v1/expectations/contradictions?limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    silence: () =>
      restClient.get('/v1/expectations/silence', wrap(unknownSchema)).then(r => r.data),

    group: (populationId: string) =>
      restClient.get(`/v1/expectations/group/${populationId}`, wrap(unknownSchema)).then(r => r.data),

    groupGaps: (populationId: string) =>
      restClient.get(`/v1/expectations/group/${populationId}/gaps`, wrap(unknownSchema)).then(r => r.data),

    entity: (entityId: string) =>
      restClient.get(`/v1/expectations/entity/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    entitySignals: (entityId: string, params?: { signal_type?: string; limit?: number }) =>
      restClient.get(`/v1/expectations/entity/${entityId}/signals${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    explain: (entityId: string) =>
      restClient.get(`/v1/expectations/entity/${entityId}/explain`, wrap(unknownSchema)).then(r => r.data as WhyExplanation),

    scan: (entityId: string) =>
      restClient.post(`/v1/expectations/scan/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    getSignal: (signalId: string) =>
      restClient.get(`/v1/expectations/signal/${signalId}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Automation ─────────────────────────────────────────────────────────────
  automation: {
    ingest: (event: { type: string; campaign_id?: string; user?: Record<string, unknown>; wallet_address?: string; timestamp?: string; properties?: Record<string, unknown> }) =>
      restClient.post('/v1/automation/ingest', wrap(unknownSchema), event).then(r => r.data),

    metrics: (campaignId: string, hours = 24) =>
      restClient.get(`/v1/automation/metrics/${campaignId}?hours=${hours}`, wrap(unknownSchema)).then(r => r.data),

    overview: (hours = 24) =>
      restClient.get(`/v1/automation/overview?hours=${hours}`, wrap(unknownSchema)).then(r => r.data),

    insights: () =>
      restClient.get('/v1/automation/insights', z.array(z.object({
        type: z.string(), severity: z.string(), message: z.string(), timestamp: z.string().nullish(),
      }).passthrough())),

    report: (campaignId: string) =>
      restClient.post(`/v1/automation/report/${campaignId}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Campaigns ──────────────────────────────────────────────────────────────
  campaigns: {
    list: (params?: { status?: string; limit?: number; offset?: number }) =>
      restClient.get(`/v1/campaigns${buildQS({ ...params })}`, wrap(z.object({ campaigns: z.array(z.unknown()), total: z.number() }))).then(r => r.data),

    get: (campaignId: string) =>
      restClient.get(`/v1/campaigns/${campaignId}`, wrap(unknownSchema)).then(r => r.data),

    create: (campaign: Record<string, unknown>) =>
      restClient.post('/v1/campaigns', wrap(unknownSchema), campaign).then(r => r.data),

    update: (campaignId: string, updates: Record<string, unknown>) =>
      restClient.patch(`/v1/campaigns/${campaignId}`, wrap(unknownSchema), updates).then(r => r.data),

    delete: (campaignId: string) =>
      restClient.delete(`/v1/campaigns/${campaignId}`, wrap(z.object({ deleted: z.boolean() }))),

    touchpoint: (campaignId: string, tp: { channel?: string; source?: string; user_id?: string; session_id?: string; event_type?: string; is_conversion?: boolean; revenue_usd?: number; timestamp?: string; properties?: Record<string, unknown> }) =>
      restClient.post(`/v1/campaigns/${campaignId}/touchpoints`, wrap(unknownSchema), tp).then(r => r.data),

    /** Multi-touch attribution — models: multi_touch | first_touch | last_touch | linear | time_decay */
    attribution: (campaignId: string, params?: { model?: string; start_date?: string; end_date?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/attribution${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    // ── Campaign 360 Exploration ──────────────────────────────────────────────

    overview: (campaignId: string, params?: { time_start?: string; time_end?: string; tz?: string; attribution_model?: string; attribution_run_id?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/overview${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    population: (campaignId: string, params?: { population?: string; channel?: string; cluster_id?: string; time_start?: string; time_end?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/population${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    entities: (campaignId: string, params?: { entity_type?: string; time_start?: string; time_end?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/entities${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    clusters: (campaignId: string, params?: { attribution_run_id?: string; time_start?: string; time_end?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/clusters${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    journeys: (campaignId: string, params?: { time_start?: string; time_end?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/journeys${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    conversions: (campaignId: string, params?: { cluster_id?: string; conversion_type?: string; status?: string; attribution_run_id?: string; channel?: string; after?: string; before?: string; include_unattributed?: boolean; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/conversions${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    touchpoints: (campaignId: string, params?: { channel?: string; touchpoint_type?: string; after?: string; before?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/campaigns/${campaignId}/touchpoints${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    graph: (campaignId: string, body: { population?: string; time_range?: { start: string; end: string }; depth?: number; max_nodes?: number; max_edges?: number; filters?: Record<string, unknown> }) =>
      restClient.post(`/v1/campaigns/${campaignId}/graph`, wrap(unknownSchema), body).then(r => r.data),
  },

  // ── Attribution ────────────────────────────────────────────────────────────
  attribution: {
    resolve: (params: { user_id: string; event: Record<string, unknown>; model?: string; touchpoints?: unknown[] }) =>
      restClient.post('/v1/attribution/resolve', wrap(unknownSchema), params).then(r => r.data),

    recordTouchpoint: (touchpoint: { user_id: string; channel: string; source: string; campaign?: string; event_type: string; timestamp: string; properties?: Record<string, unknown> }) =>
      restClient.post('/v1/attribution/touchpoints', wrap(unknownSchema), touchpoint).then(r => r.data),

    journey: (userId: string) =>
      restClient.get(`/v1/attribution/journey/${userId}`, wrap(unknownSchema)).then(r => r.data as AttributionJourney),

    clearJourney: (userId: string) =>
      restClient.delete(`/v1/attribution/journey/${userId}`, wrap(unknownSchema)),

    models: () =>
      restClient.get('/v1/attribution/models', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Consent ────────────────────────────────────────────────────────────────
  consent: {
    getProfile: (userId: string) =>
      restClient.get(`/v1/consent/${userId}`, wrap(z.object({
        user_id: z.string(),
        purposes: z.record(z.string(), z.boolean()),
        updated_at: z.string().optional(),
        version: z.string().optional(),
      }).passthrough())).then(r => r.data),

    update: (userId: string, purposes: Record<string, boolean>) =>
      restClient.post(`/v1/consent/${userId}`, wrap(unknownSchema), { purposes }),

    listDsrRequests: (params?: { status?: string; limit?: number }) =>
      restClient.get(`/v1/consent/dsr${buildQS({ ...params })}`, wrap(z.object({ requests: z.array(z.unknown()), count: z.number() }))).then(r => r.data),

    getDsrRequest: (requestId: string) =>
      restClient.get(`/v1/consent/dsr/${requestId}`, wrap(unknownSchema)).then(r => r.data),

    completeDsr: (requestId: string, notes?: string) =>
      restClient.post(`/v1/consent/dsr/${requestId}/complete`, wrap(unknownSchema), { notes }),

    getRecords: (userId: string) =>
      restClient.get(`/v1/consent/records/${encodeURIComponent(userId)}`, wrap(z.object({
        user_id: z.string(),
        purposes: z.array(z.string()),
        granted: z.boolean().optional(),
        source: z.string().optional(),
        snapshot_id: z.string().optional().nullable(),
        mode: z.string().optional().nullable(),
        jurisdiction: z.string().optional().nullable(),
        gpc_observed: z.boolean().optional().nullable(),
        dnt_observed: z.boolean().optional().nullable(),
      }).passthrough())).then(r => r.data),

    retentionManifest: () =>
      restClient.get('/v1/consent/retention-manifest', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Rewards ────────────────────────────────────────────────────────────────
  rewards: {
    evaluate: (event: { event_type: string; user_address: string; channel?: string; session_id?: string; properties?: Record<string, unknown> }) =>
      restClient.post('/v1/rewards/evaluate', wrap(unknownSchema), event).then(r => r.data),

    listCampaigns: (params?: { status?: string; limit?: number }) =>
      restClient.get(`/v1/rewards/campaigns${buildQS({ ...params })}`, wrap(z.object({ campaigns: z.array(z.unknown()), count: z.number() }))).then(r => r.data),

    getCampaign: (campaignId: string) =>
      restClient.get(`/v1/rewards/campaigns/${campaignId}`, wrap(unknownSchema)).then(r => r.data),

    createCampaign: (campaign: Record<string, unknown>) =>
      restClient.post('/v1/rewards/campaigns', wrap(unknownSchema), campaign).then(r => r.data),

    queueStats: () =>
      restClient.get('/v1/rewards/queue/stats', wrap(unknownSchema)).then(r => r.data),

    userRewards: (address: string) =>
      restClient.get(`/v1/rewards/user/${address}`, wrap(unknownSchema)).then(r => r.data),

    processQueue: () =>
      restClient.post('/v1/rewards/process', wrap(unknownSchema)).then(r => r.data),

    getProof: (rewardId: string) =>
      restClient.get(`/v1/rewards/proof/${rewardId}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Oracle (proof generation / verification) ───────────────────────────────
  oracle: {
    generateProof: (params: { entity_id: string; data_type: string; chain: string }) =>
      restClient.post('/v1/oracle/proof', wrap(z.object({
        proof_id: z.string(), proof: z.string(), chain: z.string(), expires_at: z.string().optional(),
      }).passthrough()), params).then(r => r.data),

    verifyProof: (proofId: string, proof: string) =>
      restClient.post('/v1/oracle/verify', wrap(z.object({
        verified: z.boolean(), proof_id: z.string(), verified_at: z.string().optional(),
      }).passthrough()), { proof_id: proofId, proof }).then(r => r.data),

    getStatus: (proofId: string) =>
      restClient.get(`/v1/oracle/proof/${proofId}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Scoring (via ML serving) ────────────────────────────────────────────────
  scoring: {
    entityScore: (entityId: string, features?: Record<string, unknown>) =>
      restClient.post('/v1/ml/predict', wrap(unknownSchema), { model_name: 'trust_scoring', entity_id: entityId, features: features ?? {}, use_cache: true }).then(r => r.data),

    walletScore: (address: string) =>
      restClient.get(`/v1/intelligence/wallet/${address}/risk`, wrap(unknownSchema)).then(r => r.data),

    batch: (entityIds: readonly string[]) =>
      restClient.post('/v1/ml/predict/batch', wrap(z.object({ scores: z.array(z.unknown()), computed_at: z.string() })), { model_name: 'trust_scoring', entities: entityIds.map(id => ({ entity_id: id, features: {}, use_cache: true })) }).then(r => r.data),

    features: (entityId: string) =>
      restClient.get(`/v1/ml/features/${entityId}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── ML Serving ─────────────────────────────────────────────────────────────
  ml: {
    models: () =>
      restClient.get('/v1/ml/models', wrap(z.object({ models: z.array(unknownSchema) }))).then(r => r.data.models),

    predict: (modelName: string, entityId: string, features?: Record<string, unknown>, useCache = true) =>
      restClient.post('/v1/ml/predict', wrap(unknownSchema), { model_name: modelName, entity_id: entityId, features: features ?? {}, use_cache: useCache }).then(r => r.data),

    predictBatch: (modelName: string, entities: Array<{ entity_id: string; features?: Record<string, unknown> }>) =>
      restClient.post('/v1/ml/predict/batch', wrap(unknownSchema), { model_name: modelName, entities }).then(r => r.data),

    features: (entityId: string) =>
      restClient.get(`/v1/ml/features/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    overview: () =>
      restClient.get('/v1/admin/kyber/ml/overview', wrap(unknownSchema)).then(r => r.data),

    alerts: () =>
      restClient.get('/v1/admin/kyber/ml/alerts', wrap(unknownSchema)).then(r => r.data),

    audit: (modelId?: string) =>
      restClient.get(`/v1/admin/kyber/ml/audit${modelId ? `?model_id=${encodeURIComponent(modelId)}` : ''}`, wrap(unknownSchema)).then(r => r.data),

    rollbackEligibility: (modelId: string) =>
      restClient.get(`/v1/admin/kyber/ml/models/${encodeURIComponent(modelId)}/rollback-eligibility`, wrap(unknownSchema)).then(r => r.data),

    trainingHistory: (modelId: string) =>
      restClient.get(`/v1/admin/kyber/ml/models/${encodeURIComponent(modelId)}/training-history`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Fraud ──────────────────────────────────────────────────────────────────
  fraud: {
    evaluate: (event: Record<string, unknown>, context?: Record<string, unknown>) =>
      restClient.post('/v1/fraud/evaluate', wrap(unknownSchema), { event, context }).then(r => r.data),

    evaluateBatch: (events: unknown[]) =>
      restClient.post('/v1/fraud/evaluate/batch', wrap(unknownSchema), { events }).then(r => r.data),

    getConfig: () =>
      restClient.get('/v1/fraud/config', wrap(unknownSchema)).then(r => r.data),

    updateConfig: (config: Record<string, unknown>) =>
      restClient.put('/v1/fraud/config', wrap(unknownSchema), config).then(r => r.data),

    stats: () =>
      restClient.get('/v1/fraud/stats', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Fraud Networks ─────────────────────────────────────────────────────────
  // One tenant's own networks, through Kyber's routes: the server answers only
  // while that tenant is open, and records the operator as the author.
  fraudNetworks: {
    build: (tenantId: string, body: {
      anchor_entity_ids: string[];
      network_type: string;
      label?: string;
      metadata?: Record<string, unknown>;
    }) =>
      restClient.post(kyberTenantPath(tenantId, 'fraud-networks'), wrap(unknownSchema), body).then(r => r.data),

    list: (tenantId: string, params?: { status?: string; limit?: number }) =>
      restClient.get(`${kyberTenantPath(tenantId, 'fraud-networks')}${buildQS({ ...params })}`, wrap(z.array(unknownSchema))).then(r => r.data),

    get: (tenantId: string, networkId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'fraud-networks', networkId), wrap(unknownSchema)).then(r => r.data),

    graph: (tenantId: string, networkId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'fraud-networks', networkId, 'graph'), wrap(unknownSchema)).then(r => r.data),

    members: (tenantId: string, networkId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'fraud-networks', networkId, 'members'), wrap(z.array(unknownSchema))).then(r => r.data),

    evidence: (tenantId: string, networkId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'fraud-networks', networkId, 'evidence'), wrap(z.array(unknownSchema))).then(r => r.data),

    openInvestigation: (tenantId: string, networkId: string, body: { title: string }) =>
      restClient.post(kyberTenantPath(tenantId, 'fraud-networks', networkId, 'open-investigation'), wrap(unknownSchema), body).then(r => r.data),
  },

  // ── Fraud Decisions (durable decision CRUD) ────────────────────────────────
  fraudDecisions: {
    list: (params?: { risk_tier?: string; decision?: string; review_state?: string; limit?: number }) =>
      restClient.get(`/v1/fraud/decisions${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
    get: (id: string) =>
      restClient.get(`/v1/fraud/decisions/${id}`, wrap(unknownSchema)).then(r => r.data),
    review: (id: string, body: { review_state: string; reviewed_by: string }) =>
      restClient.post(`/v1/fraud/decisions/${id}/review`, wrap(unknownSchema), body).then(r => r.data),
    suppress: (id: string, body: { reviewed_by: string; suppression_reason: string }) =>
      restClient.post(`/v1/fraud/decisions/${id}/suppress`, wrap(unknownSchema), body).then(r => r.data),
  },

  // ── Flow Trace ─────────────────────────────────────────────────────────────
  flowTrace: {
    create: (tenantId: string, body: {
      anchor_entity_id: string;
      direction: 'upstream' | 'downstream' | 'both';
      max_hops?: number;
      min_amount_usd?: number;
    }) =>
      restClient.post(kyberTenantPath(tenantId, 'flow-traces'), wrap(unknownSchema), body).then(r => r.data),

    list: (tenantId: string, params?: { limit?: number }) =>
      restClient.get(`${kyberTenantPath(tenantId, 'flow-traces')}${buildQS({ ...params })}`, wrap(z.array(unknownSchema))).then(r => r.data),

    get: (tenantId: string, traceId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'flow-traces', traceId), wrap(unknownSchema)).then(r => r.data),

    paths: (tenantId: string, traceId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'flow-traces', traceId, 'paths'), wrap(z.array(unknownSchema))).then(r => r.data),

    evidence: (tenantId: string, traceId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'flow-traces', traceId, 'evidence'), wrap(unknownSchema)).then(r => r.data),
  },

  // ── Traffic ────────────────────────────────────────────────────────────────
  traffic: {
    reportSource: (source: { session_id: string; source: string; timestamp: string; [k: string]: unknown }) =>
      restClient.post('/v1/track/traffic-source', wrap(unknownSchema), source).then(r => r.data),

    trackEvent: (event: { type: string; session_id: string; timestamp: string; data?: Record<string, unknown> }) =>
      restClient.post('/v1/track/events', wrap(unknownSchema), event).then(r => r.data),
  },

  // ── Delegation ─────────────────────────────────────────────────────────────
  delegation: {
    grant: (delegation: { grantor_entity_id: string; grantee_entity_id: string; scope: string[]; starts_at?: string; ends_at?: string }) =>
      restClient.post('/v1/delegations', wrap(unknownSchema), delegation).then(r => r.data),

    get: (delegationId: string) =>
      restClient.get(`/v1/delegations/${delegationId}`, wrap(unknownSchema)).then(r => r.data),

    revoke: (delegationId: string) =>
      restClient.post(`/v1/delegations/${delegationId}/revoke`, wrap(unknownSchema)).then(r => r.data),

    list: (params?: { grantor?: string; grantee?: string; active?: boolean; limit?: number }) =>
      restClient.get(`/v1/delegations${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data as DelegationsResponse),

    validate: (params: { grantee_entity_id: string; action: string; resource: string; amount?: number }) =>
      restClient.post('/v1/delegations/validate', wrap(unknownSchema), params).then(r => r.data),
  },

  // ── Providers (BYOK) ───────────────────────────────────────────────────────
  providers: {
    storeKey: (key: { provider_name: string; api_key: string; endpoint?: string }) =>
      restClient.post('/v1/providers/keys', wrap(unknownSchema), key).then(r => r.data),

    listKeys: () =>
      restClient.get('/v1/providers/keys', wrap(z.array(unknownSchema))).then(r => r.data),

    deleteKey: (provider: string) =>
      restClient.delete(`/v1/providers/keys/${provider}`, wrap(unknownSchema)),

    usage: (params?: { category?: string; provider_name?: string }) =>
      restClient.get(`/v1/providers/usage${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    usageSummary: () =>
      restClient.get('/v1/providers/usage/summary', wrap(unknownSchema)).then(r => r.data),

    health: () =>
      restClient.get('/v1/providers/health', wrap(unknownSchema)).then(r => r.data),

    categories: () =>
      restClient.get('/v1/providers/categories', wrap(unknownSchema)).then(r => r.data),

    test: (params: { category: string; method: string; params: Record<string, unknown>; preferred_provider?: string }) =>
      restClient.post('/v1/providers/test', wrap(unknownSchema), params).then(r => r.data),
  },

  // ── Provider connections (tenant-scoped; read-only here) ───────────────────
  // Tenant-scoped provider-connection lifecycle lives under /v1/provider-connections/*.
  // The Kyber UI is aggregate-only by design and does NOT claim create/test/sync;
  // these read endpoints exist for the manifest-driven catalog only.
  providerConnections: {
    /** Merged provider manifest list (catalog + installed), tenant-scoped. */
    providers: () =>
      restClient.get('/v1/provider-connections/providers', wrap(unknownSchema)).then(r => r.data),
    /** One provider manifest, tenant-scoped. */
    manifest: (identityKey: string) =>
      restClient.get(`/v1/provider-connections/providers/${encodeURIComponent(identityKey)}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Realtime (returns URLs for EventSource) ────────────────────────────────
  realtime: {
    sseUrl: (entityId?: string) => `/v1/realtime/sse${entityId ? `?entity_id=${encodeURIComponent(entityId)}` : ''}`,
  },

  // ── Ingestion ──────────────────────────────────────────────────────────────
  ingest: {
    event: (event: { event_type: string; session_id: string; properties?: Record<string, unknown>; timestamp?: string; user_id?: string; device_id?: string }) =>
      restClient.post('/v1/ingest/events', wrap(unknownSchema), event).then(r => r.data),

    batch: (events: unknown[]) =>
      restClient.post('/v1/ingest/events/batch', wrap(unknownSchema), { events }).then(r => r.data),

    feed: (feed: { source: string; entity_type: string; data: Record<string, unknown> }) =>
      restClient.post('/v1/ingest/feed', wrap(unknownSchema), feed).then(r => r.data),
  },

  // ── Web3 ───────────────────────────────────────────────────────────────────
  web3: {
    chains: {
      list: (params?: { vm_family?: string; limit?: number }) =>
        restClient.get(`/v1/web3/chains${buildQS({ ...params })}`, wrap(z.object({ chains: z.array(unknownSchema), count: z.number() }))).then(r => r.data.chains),
      get: (chainId: string) =>
        restClient.get(`/v1/web3/chains/${chainId}`, wrap(unknownSchema)).then(r => r.data),
      register: (chain: Record<string, unknown>) =>
        restClient.post('/v1/web3/chains', wrap(unknownSchema), chain).then(r => r.data),
    },
    transactions: {
      verify: (chainId: string, transactionHash: string) =>
        restClient.post('/v1/web3/transactions/verify', wrap(unknownSchema), {
          chain_id: chainId,
          transaction_hash: transactionHash,
        }).then(r => r.data),
      verification: (chainId: string, transactionHash: string) =>
        restClient.get(
          `/v1/web3/transactions/${encodeURIComponent(chainId)}/${encodeURIComponent(transactionHash)}/verification`,
          wrap(unknownSchema),
        ).then(r => r.data),
    },
    protocols: {
      list: (params?: { family?: string; chain?: string; q?: string; limit?: number }) =>
        restClient.get(`/v1/web3/protocols${buildQS({ ...params })}`, wrap(z.object({ protocols: z.array(unknownSchema), count: z.number() }))).then(r => r.data.protocols),
      get: (protocolId: string) =>
        restClient.get(`/v1/web3/protocols/${protocolId}`, wrap(unknownSchema)).then(r => r.data),
      register: (protocol: Record<string, unknown>) =>
        restClient.post('/v1/web3/protocols', wrap(unknownSchema), protocol).then(r => r.data),
    },
    contracts: {
      get: (chainId: string, address: string) =>
        restClient.get(`/v1/web3/contracts/${chainId}/${address}`, wrap(unknownSchema)).then(r => r.data),
      unclassified: (params?: { chain_id?: string; limit?: number }) =>
        restClient.get(`/v1/web3/contracts/unclassified${buildQS({ ...params })}`, wrap(z.object({ contracts: z.array(unknownSchema), count: z.number() }))).then(r => r.data.contracts),
      register: (contract: Record<string, unknown>) =>
        restClient.post('/v1/web3/contracts', wrap(unknownSchema), contract).then(r => r.data),
      reclassify: (chainId: string, address: string, body: Record<string, unknown>) =>
        restClient.post(`/v1/web3/contracts/${chainId}/${address}/reclassify`, wrap(unknownSchema), body).then(r => r.data),
    },
    tokens: {
      list: (params?: { chain_id?: string; stablecoins?: boolean; limit?: number }) =>
        restClient.get(`/v1/web3/tokens${buildQS({ ...params })}`, wrap(z.object({ tokens: z.array(unknownSchema), count: z.number() }))).then(r => r.data.tokens),
      register: (token: Record<string, unknown>) =>
        restClient.post('/v1/web3/tokens', wrap(unknownSchema), token).then(r => r.data),
    },
    apps: {
      list: (limit = 50) =>
        restClient.get(`/v1/web3/apps?limit=${limit}`, wrap(z.object({ apps: z.array(unknownSchema), count: z.number() }))).then(r => r.data.apps),
      register: (app: Record<string, unknown>) =>
        restClient.post('/v1/web3/apps', wrap(unknownSchema), app).then(r => r.data),
    },
    domains: {
      get: (domain: string) =>
        restClient.get(`/v1/web3/domains/${encodeURIComponent(domain)}`, wrap(unknownSchema)).then(r => r.data),
      register: (domain: Record<string, unknown>) =>
        restClient.post('/v1/web3/domains', wrap(unknownSchema), domain).then(r => r.data),
    },
    governance: {
      listSpaces: (params?: { protocol_id?: string; limit?: number }) =>
        restClient.get(`/v1/web3/governance/spaces${buildQS({ ...params })}`, wrap(z.object({ spaces: z.array(unknownSchema), count: z.number() }))).then(r => r.data.spaces),
      registerSpace: (space: Record<string, unknown>) =>
        restClient.post('/v1/web3/governance/spaces', wrap(unknownSchema), space).then(r => r.data),
    },
    classify: {
      contract: (chainId: string, address: string) =>
        restClient.post('/v1/web3/classify/contract', wrap(unknownSchema), { chain_id: chainId, address }).then(r => r.data),
      method: (selector: string) =>
        restClient.post('/v1/web3/classify/method', wrap(unknownSchema), { selector }).then(r => r.data),
      domain: (domain: string) =>
        restClient.post('/v1/web3/classify/domain', wrap(unknownSchema), { domain }).then(r => r.data),
      observation: (observation: Record<string, unknown>, buildGraph = false) =>
        restClient.post('/v1/web3/classify/observation', wrap(unknownSchema), { ...observation, build_graph: buildGraph }).then(r => r.data),
    },
    observations: {
      batch: (observations: unknown[], buildGraph = false, source?: string, sourceTag?: string) =>
        restClient.post('/v1/web3/observations/batch', wrap(unknownSchema), { observations, build_graph: buildGraph, source, source_tag: sourceTag }).then(r => r.data),
    },
    migrations: {
      list: (protocolId: string, limit = 50) =>
        restClient.get(`/v1/web3/migrations/${protocolId}?limit=${limit}`, wrap(z.object({ protocol_id: z.string(), migrations: z.array(unknownSchema), count: z.number() }))).then(r => r.data.migrations),
      record: (migration: Record<string, unknown>) =>
        restClient.post('/v1/web3/migrations', wrap(unknownSchema), migration).then(r => r.data),
      detect: (protocolId: string, address: string, chainId: string) =>
        restClient.post('/v1/web3/migrations/detect', wrap(unknownSchema), { protocol_id: protocolId, address, chain_id: chainId }).then(r => r.data),
    },
    coverage: {
      status: () =>
        restClient.get('/v1/web3/coverage/status', wrap(unknownSchema)).then(r => r.data),
      health: () =>
        restClient.get('/v1/web3/coverage/health', wrap(unknownSchema)).then(r => r.data),
    },
  },

  // ── On-Chain ───────────────────────────────────────────────────────────────
  onchain: {
    recordAction: (action: Record<string, unknown>) =>
      restClient.post('/v1/onchain/actions', wrap(unknownSchema), action).then(r => r.data),

    agentActions: (agentId: string) =>
      restClient.get(`/v1/onchain/actions/${agentId}`, wrap(z.object({ agent_id: z.string(), actions: z.array(unknownSchema), count: z.number() }))).then(r => r.data.actions),

    getContract: (address: string) =>
      restClient.get(`/v1/onchain/contracts/${address}`, wrap(unknownSchema)).then(r => r.data),

    configureListener: (config: Record<string, unknown>) =>
      restClient.post('/v1/onchain/listener/configure', wrap(unknownSchema), config).then(r => r.data),

    rpcHealth: () =>
      restClient.get('/v1/onchain/rpc/health', wrap(unknownSchema)).then(r => r.data),
  },

  // ── x402 (HTTP Payment Tracking) ──────────────────────────────────────────
  x402: {
    capture: (transaction: Record<string, unknown>) =>
      restClient.post('/v1/x402/capture', wrap(unknownSchema), transaction).then(r => r.data),

    graph: () =>
      restClient.get('/v1/x402/graph', wrap(unknownSchema)).then(r => r.data),

    agentHistory: (agentId: string) =>
      restClient.get(`/v1/x402/agent/${agentId}`, wrap(unknownSchema)).then(r => r.data),

    snapshotGraph: () =>
      restClient.post('/v1/x402/graph/snapshot', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Flows (transfers / wallets / assets) ───────────────────────────────────
  flows: {
    transfers: {
      record: (transfer: { from_entity_id: string; to_entity_id: string; asset_id: string; amount: number; [k: string]: unknown }) =>
        restClient.post('/v1/flows/transfers', wrap(unknownSchema), transfer).then(r => r.data),
      list: (entityId: string, limit = 50) =>
        restClient.get(`/v1/flows/transfers${buildQS({ entity_id: entityId, limit })}`, wrap(z.object({ entity_id: z.string(), transfers: z.array(unknownSchema), count: z.number() }))).then(r => r.data.transfers),
    },
    wallets: {
      link: (wallet: { owner_entity_id: string; chain: string; address: string }) =>
        restClient.post('/v1/flows/wallets', wrap(unknownSchema), wallet).then(r => r.data),
      list: (entityId: string, limit = 50) =>
        restClient.get(`/v1/flows/wallets${buildQS({ entity_id: entityId, limit })}`, wrap(z.object({ entity_id: z.string(), wallets: z.array(unknownSchema), count: z.number() }))).then(r => r.data.wallets),
    },
    assets: {
      register: (asset: { asset_type: string; chain: string; symbol: string; [k: string]: unknown }) =>
        restClient.post('/v1/flows/assets', wrap(unknownSchema), asset).then(r => r.data),
      get: (assetId: string) =>
        restClient.get(`/v1/flows/assets/${assetId}`, wrap(unknownSchema)).then(r => r.data),
    },
  },

  // ── RWA (Real-World Assets) ────────────────────────────────────────────────
  rwa: {
    assets: {
      list: (params?: { asset_class?: string; chain?: string; limit?: number }) =>
        restClient.get(`/v1/rwa/assets${buildQS({ ...params })}`, wrap(z.object({ assets: z.array(unknownSchema), count: z.number() }))).then(r => r.data.assets),
      get: (assetId: string) =>
        restClient.get(`/v1/rwa/assets/${assetId}`, wrap(unknownSchema)).then(r => r.data),
      create: (asset: Record<string, unknown>) =>
        restClient.post('/v1/rwa/assets', wrap(unknownSchema), asset).then(r => r.data),
      holders: (assetId: string, limit = 50) =>
        restClient.get(`/v1/rwa/assets/${assetId}/holders?limit=${limit}`, wrap(z.object({ asset_id: z.string(), holders: z.array(unknownSchema), count: z.number() }))).then(r => r.data.holders),
      cashflows: (assetId: string, params?: { cashflow_type?: string; limit?: number }) =>
        restClient.get(`/v1/rwa/assets/${assetId}/cashflows${buildQS({ ...params })}`, wrap(z.object({ asset_id: z.string(), cashflows: z.array(unknownSchema), count: z.number() }))).then(r => r.data.cashflows),
      reserveCredibility: (assetId: string) =>
        restClient.get(`/v1/rwa/assets/${assetId}/reserve-credibility`, wrap(unknownSchema)).then(r => r.data),
      redemptionPressure: (assetId: string) =>
        restClient.get(`/v1/rwa/assets/${assetId}/redemption-pressure`, wrap(unknownSchema)).then(r => r.data),
    },
    policies: {
      create: (policy: Record<string, unknown>) =>
        restClient.post('/v1/rwa/policies', wrap(unknownSchema), policy).then(r => r.data),
      forAsset: (assetId: string) =>
        restClient.get(`/v1/rwa/assets/${assetId}/policies`, wrap(z.object({ asset_id: z.string(), policies: z.array(unknownSchema), count: z.number() }))).then(r => r.data.policies),
    },
    simulateTransfer: (params: { asset_id: string; from_entity: string; to_entity: string; amount: number }) =>
      restClient.post('/v1/rwa/simulate-transfer', wrap(unknownSchema), params).then(r => r.data),
    recordCashflow: (cashflow: Record<string, unknown>) =>
      restClient.post('/v1/rwa/cashflows', wrap(unknownSchema), cashflow).then(r => r.data),
    exposure: (entityId: string, params?: { entity_type?: string; include_inferred?: boolean; include_beneficial?: boolean }) =>
      restClient.get(`/v1/rwa/exposure/${entityId}${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
    registerHolder: (holder: Record<string, unknown>) =>
      restClient.post('/v1/rwa/holders', wrap(unknownSchema), holder).then(r => r.data),
  },

  // ── Cross-Domain ───────────────────────────────────────────────────────────
  crossdomain: {
    institutions: {
      list: (params?: { institution_type?: string; q?: string; limit?: number }) =>
        restClient.get(`/v1/crossdomain/institutions${buildQS({ ...params })}`, wrap(z.object({ institutions: z.array(unknownSchema), count: z.number() }))).then(r => r.data.institutions),
      get: (id: string) =>
        restClient.get(`/v1/crossdomain/institutions/${id}`, wrap(unknownSchema)).then(r => r.data),
      register: (institution: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/institutions', wrap(unknownSchema), institution).then(r => r.data),
    },
    accounts: {
      list: (params?: { owner?: string; institution?: string; account_type?: string; limit?: number }) =>
        restClient.get(`/v1/crossdomain/accounts${buildQS({ ...params })}`, wrap(z.object({ accounts: z.array(unknownSchema), count: z.number() }))).then(r => r.data.accounts),
      get: (id: string) =>
        restClient.get(`/v1/crossdomain/accounts/${id}`, wrap(unknownSchema)).then(r => r.data),
      positions: (id: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/accounts/${id}/positions?limit=${limit}`, wrap(z.object({ account_id: z.string(), positions: z.array(unknownSchema), count: z.number() }))).then(r => r.data.positions),
      register: (account: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/accounts', wrap(unknownSchema), account).then(r => r.data),
    },
    instruments: {
      list: (params?: { instrument_type?: string; issuer?: string; q?: string; limit?: number }) =>
        restClient.get(`/v1/crossdomain/instruments${buildQS({ ...params })}`, wrap(z.object({ instruments: z.array(unknownSchema), count: z.number() }))).then(r => r.data.instruments),
      get: (id: string) =>
        restClient.get(`/v1/crossdomain/instruments/${id}`, wrap(unknownSchema)).then(r => r.data),
      bySymbol: (symbol: string) =>
        restClient.get(`/v1/crossdomain/instruments/symbol/${encodeURIComponent(symbol)}`, wrap(unknownSchema)).then(r => r.data),
      register: (instrument: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/instruments', wrap(unknownSchema), instrument).then(r => r.data),
    },
    orders: {
      list: (accountId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/orders/${accountId}?limit=${limit}`, wrap(z.object({ account_id: z.string(), orders: z.array(unknownSchema), count: z.number() }))).then(r => r.data.orders),
      record: (order: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/orders', wrap(unknownSchema), order).then(r => r.data),
    },
    executions: {
      byOrder: (orderId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/executions/order/${orderId}?limit=${limit}`, wrap(z.object({ order_id: z.string(), executions: z.array(unknownSchema), count: z.number() }))).then(r => r.data.executions),
      byAccount: (accountId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/executions/account/${accountId}?limit=${limit}`, wrap(z.object({ account_id: z.string(), executions: z.array(unknownSchema), count: z.number() }))).then(r => r.data.executions),
      record: (execution: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/executions', wrap(unknownSchema), execution).then(r => r.data),
    },
    balances: {
      latest: (accountId: string) =>
        restClient.get(`/v1/crossdomain/balances/${accountId}/latest`, wrap(unknownSchema)).then(r => r.data),
      record: (balance: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/balances', wrap(unknownSchema), balance).then(r => r.data),
    },
    cashMovements: {
      list: (accountId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/cash-movements/${accountId}?limit=${limit}`, wrap(z.object({ account_id: z.string(), movements: z.array(unknownSchema), count: z.number() }))).then(r => r.data.movements),
      record: (movement: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/cash-movements', wrap(unknownSchema), movement).then(r => r.data),
    },
    compliance: {
      listActions: (entityId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/compliance/actions/${entityId}?limit=${limit}`, wrap(z.object({ entity_id: z.string(), actions: z.array(unknownSchema), count: z.number() }))).then(r => r.data.actions),
      recordAction: (action: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/compliance/actions', wrap(unknownSchema), action).then(r => r.data),
    },
    events: {
      byEntity: (entityId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/events/entity/${entityId}?limit=${limit}`, wrap(z.object({ entity_id: z.string(), events: z.array(unknownSchema), count: z.number() }))).then(r => r.data.events),
      byInstrument: (instrumentId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/events/instrument/${instrumentId}?limit=${limit}`, wrap(z.object({ instrument_id: z.string(), events: z.array(unknownSchema), count: z.number() }))).then(r => r.data.events),
      record: (event: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/events', wrap(unknownSchema), event).then(r => r.data),
    },
    links: {
      list: (entityId: string, limit = 50) =>
        restClient.get(`/v1/crossdomain/links/${entityId}?limit=${limit}`, wrap(z.object({ entity_id: z.string(), links: z.array(unknownSchema), count: z.number() }))).then(r => r.data.links),
      highConfidence: (params?: { min_confidence?: number; limit?: number }) =>
        restClient.get(`/v1/crossdomain/links/high-confidence${buildQS({ ...params })}`, wrap(z.object({ links: z.array(unknownSchema), count: z.number(), min_confidence: z.number() }))).then(r => r.data.links),
      create: (link: Record<string, unknown>) =>
        restClient.post('/v1/crossdomain/links', wrap(unknownSchema), link).then(r => r.data),
    },
    fusion: {
      exposure: (entityId: string) =>
        restClient.get(`/v1/crossdomain/fusion/exposure/${entityId}`, wrap(unknownSchema)).then(r => r.data),
      profile: (entityId: string) =>
        restClient.get(`/v1/crossdomain/fusion/profile/${entityId}`, wrap(unknownSchema)).then(r => r.data),
    },
    coverage: {
      status: () => restClient.get('/v1/crossdomain/coverage/status', wrap(unknownSchema)).then(r => r.data),
      health: () => restClient.get('/v1/crossdomain/coverage/health', wrap(unknownSchema)).then(r => r.data),
    },
  },

  // ── Lake (data lake) ───────────────────────────────────────────────────────
  lake: {
    ingest: (params: { domain: string; source: string; source_tag: string; records: unknown[] }) =>
      restClient.post('/v1/lake/ingest', wrap(unknownSchema), params).then(r => r.data),

    rollback: (params: { domain: string; source_tag: string; tiers?: string[] }) =>
      restClient.post('/v1/lake/rollback', wrap(unknownSchema), params).then(r => r.data),

    audit: (domain: string, sourceTag: string) =>
      restClient.get(`/v1/lake/audit/${domain}/${encodeURIComponent(sourceTag)}`, wrap(unknownSchema)).then(r => r.data),

    materialize: (params: { domain: string; entity_id: string; metric: string; value: unknown; [k: string]: unknown }) =>
      restClient.post('/v1/lake/materialize', wrap(unknownSchema), params).then(r => r.data),

    gold: (domain: string, entityId: string) =>
      restClient.get(`/v1/lake/gold/${domain}/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    quality: (domain: string) =>
      restClient.get(`/v1/lake/quality/${domain}`, wrap(unknownSchema)).then(r => r.data),

    status: () =>
      restClient.get('/v1/lake/status', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Admin (tenant / billing) ───────────────────────────────────────────────
  admin: {
    tenants: {
      /** For every role that may open a tenant; the rest of this group is the owner's. */
      list: (params?: { limit?: number; offset?: number }) =>
        restClient.get(`/v1/kyber/tenants${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data as { tenants: unknown[]; total: number }),
      create: (tenant: { name: string; plan: string; contact_email: string; settings?: Record<string, unknown> }) =>
        restClient.post('/v1/admin/tenants', wrap(z.object({ id: z.string() })), tenant).then(r => r.data),
      get: (tenantId: string) =>
        restClient.get(`/v1/admin/tenants/${tenantId}`, wrap(unknownSchema)).then(r => r.data),
      update: (tenantId: string, updates: Record<string, unknown>) =>
        restClient.patch(`/v1/admin/tenants/${tenantId}`, wrap(unknownSchema), updates).then(r => r.data),
      deactivate: (tenantId: string) =>
        restClient.post(`/v1/admin/tenants/${tenantId}/deactivate`, wrap(unknownSchema), {}).then(r => r.data),
      delete: (tenantId: string) =>
        restClient.delete(`/v1/admin/tenants/${tenantId}`, wrap(unknownSchema)).then(r => r.data),
    },
    apiKeys: {
      create: (tenantId: string, key: { name: string; scopes?: string[] }) =>
        restClient.post(`/v1/admin/tenants/${tenantId}/api-keys`, wrap(z.object({ api_key: z.string() })), key).then(r => r.data),
      list: (tenantId: string) =>
        restClient.get(`/v1/admin/tenants/${tenantId}/api-keys`, wrap(z.array(unknownSchema))).then(r => r.data),
      revoke: (keyId: string) =>
        restClient.delete(`/v1/admin/api-keys/${keyId}`, wrap(z.object({ revoked: z.boolean() }))),
    },
    billing: {
      info: (tenantId: string) =>
        restClient.get(`/v1/admin/tenants/${tenantId}/billing`, wrap(unknownSchema)).then(r => r.data),
      usage: (tenantId: string) =>
        restClient.get(`/v1/admin/tenants/${tenantId}/billing/usage`, wrap(unknownSchema)).then(r => r.data),
      invoices: (tenantId: string, limit = 10) =>
        restClient.get(`/v1/admin/tenants/${tenantId}/billing/invoices?limit=${limit}`, wrap(z.object({ tenant_id: z.string(), invoices: z.array(unknownSchema), count: z.number() }))).then(r => r.data.invoices),
      getInvoice: (tenantId: string, invoiceId: string) =>
        restClient.get(`/v1/admin/tenants/${tenantId}/billing/invoices/${invoiceId}`, wrap(unknownSchema)).then(r => r.data),
      createCheckoutSession: (tenantId: string, params: Record<string, unknown>) =>
        restClient.post(`/v1/admin/tenants/${tenantId}/billing/checkout-session`, wrap(unknownSchema), params).then(r => r.data),
      createPortalSession: (tenantId: string) =>
        restClient.post(`/v1/admin/tenants/${tenantId}/billing/portal-session`, wrap(unknownSchema)).then(r => r.data),
      createOverageInvoice: (tenantId: string, params: Record<string, unknown>) =>
        restClient.post(`/v1/admin/tenants/${tenantId}/billing/overage-invoice`, wrap(unknownSchema), params).then(r => r.data),
    },
    kyber: {
      rewardsHealth: () =>
        restClient.get('/v1/admin/kyber/rewards/health', wrap(unknownSchema)).then(r => r.data),
      tenantRewardCampaigns: (tenantId: string, limit = 20, offset = 0) =>
        restClient.get(
          `/v1/admin/kyber/tenants/${encodeURIComponent(tenantId)}/campaigns${buildQS({ limit, offset })}`,
          wrap(unknownSchema),
        ).then(r => r.data),
      tenantRewardDecisions: (tenantId: string, limit = 20, offset = 0) =>
        restClient.get(
          `/v1/admin/kyber/tenants/${encodeURIComponent(tenantId)}/decisions${buildQS({ limit, offset })}`,
          wrap(unknownSchema),
        ).then(r => r.data),
      tenantRewardActions: (tenantId: string, limit = 20, offset = 0) =>
        restClient.get(
          `/v1/admin/kyber/tenants/${encodeURIComponent(tenantId)}/actions${buildQS({ limit, offset })}`,
          wrap(unknownSchema),
        ).then(r => r.data),
      tenantRewardAudit: (tenantId: string, limit = 20, offset = 0) =>
        restClient.get(
          `/v1/admin/kyber/tenants/${encodeURIComponent(tenantId)}/audit${buildQS({ limit, offset })}`,
          wrap(unknownSchema),
        ).then(r => r.data),
      strategicOverview: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/strategic-overview${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      tenantValueHealth: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/tenant-value-health${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      tenantExpansionOpportunities: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/tenant-expansion-opportunities${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      tenantChurnRisk: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/tenant-churn-risk${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      recommendationFamilyPerformance: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/recommendation-family-performance${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      playbookPerformance: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/playbook-performance${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      outcomeCaptureHealth: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/outcome-capture-health${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      modelConfidenceDrift: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/model-confidence-drift${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      verticalSolutionSignals: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/vertical-solution-signals${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      revenueOpportunities: (window = '30d') =>
        restClient.get(`/v1/admin/kyber/revenue-opportunities${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
      solutionPackages: () =>
        restClient.get('/v1/admin/kyber/solution-packages', wrap(unknownSchema)).then(r => r.data),
      solutionPackage: (packageId: string) =>
        restClient.get(`/v1/admin/kyber/solution-packages/${packageId}`, wrap(unknownSchema)).then(r => r.data),
      packageReadiness: () =>
        restClient.get('/v1/admin/kyber/package-readiness', wrap(unknownSchema)).then(r => r.data),
      deploymentModes: () =>
        restClient.get('/v1/admin/kyber/deployment-modes', wrap(unknownSchema)).then(r => r.data),
      deploymentReadiness: () =>
        restClient.get('/v1/admin/kyber/deployment-readiness', wrap(unknownSchema)).then(r => r.data),
      revopsOverview: () =>
        restClient.get('/v1/admin/kyber/revops/overview', wrap(unknownSchema)).then(r => r.data),
      revopsContracts: () =>
        restClient.get('/v1/admin/kyber/revops/contracts', wrap(unknownSchema)).then(r => r.data),
      revopsUsage: () =>
        restClient.get('/v1/admin/kyber/revops/usage', wrap(unknownSchema)).then(r => r.data),
      revopsInvoicePreviews: () =>
        restClient.get('/v1/admin/kyber/revops/invoice-previews', wrap(unknownSchema)).then(r => r.data),
      revopsValueCreated: () =>
        restClient.get('/v1/admin/kyber/revops/value-created', wrap(unknownSchema)).then(r => r.data),
      revopsRevenueLeakage: () =>
        restClient.get('/v1/admin/kyber/revops/revenue-leakage', wrap(unknownSchema)).then(r => r.data),
      revopsExpansionBillingOpportunities: () =>
        restClient.get('/v1/admin/kyber/revops/expansion-billing-opportunities', wrap(unknownSchema)).then(r => r.data),
      auditExportHealth: () =>
        restClient.get('/v1/admin/kyber/audit-export-health', wrap(unknownSchema)).then(r => r.data),
      gtmMaterials: () =>
        restClient.get('/v1/admin/kyber/gtm/materials', wrap(unknownSchema)).then(r => r.data),
      gtmMaterial: (materialId: string) =>
        restClient.get(`/v1/admin/kyber/gtm/materials/${materialId}`, wrap(unknownSchema)).then(r => r.data),
      buyerPersonas: () =>
        restClient.get('/v1/admin/kyber/gtm/buyer-personas', wrap(unknownSchema)).then(r => r.data),
      pricingModels: () =>
        restClient.get('/v1/admin/kyber/gtm/pricing-models', wrap(unknownSchema)).then(r => r.data),
      roiCalculators: () =>
        restClient.get('/v1/admin/kyber/gtm/roi-calculators', wrap(unknownSchema)).then(r => r.data),
      salesReadiness: () =>
        restClient.get('/v1/admin/kyber/gtm/sales-readiness', wrap(unknownSchema)).then(r => r.data),
      customerSuccessOverview: () =>
        restClient.get('/v1/admin/kyber/customer-success/overview', wrap(unknownSchema)).then(r => r.data),
      customerSuccessAccounts: () =>
        restClient.get('/v1/admin/kyber/customer-success/accounts', wrap(unknownSchema)).then(r => r.data),
      expansionOpportunities: () =>
        restClient.get('/v1/admin/kyber/customer-success/expansion-opportunities', wrap(unknownSchema)).then(r => r.data),
      renewalRisks: () =>
        restClient.get('/v1/admin/kyber/customer-success/renewal-risks', wrap(unknownSchema)).then(r => r.data),
      accountPlan: (tenantId: string) =>
        restClient.get(`/v1/admin/kyber/customer-success/account-plans/${tenantId}`, wrap(unknownSchema)).then(r => r.data),
      generateEbr: (tenantId: string) =>
        restClient.post(`/v1/admin/kyber/customer-success/ebr/${tenantId}/generate`, wrap(unknownSchema), {}).then(r => r.data),
      customerSuccessTriggersGenerate: () =>
        restClient.post('/v1/admin/kyber/customer-success/triggers/generate', wrap(unknownSchema), {}).then(r => r.data),
      // ── Security & Governance Command Center ──────────────────────────────
      securityOverview: () =>
        restClient.get('/v1/admin/kyber/security/overview', wrap(unknownSchema)).then(r => r.data),
      securityAuditEvents: (tenantId?: string) =>
        restClient.get(`/v1/admin/kyber/security/audit-events${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      securityPolicyDecisions: (tenantId?: string) =>
        restClient.get(`/v1/admin/kyber/security/policy-decisions${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      securityTenantIsolation: (run = false) =>
        restClient.get(`/v1/admin/kyber/security/tenant-isolation${buildQS({ run })}`, wrap(unknownSchema)).then(r => r.data),
      securityOperatorAccess: () =>
        restClient.get('/v1/admin/kyber/security/operator-access', wrap(unknownSchema)).then(r => r.data),
      securityDataRetention: (tenantId?: string) =>
        restClient.get(`/v1/admin/kyber/security/data-retention${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      securityCreateRetentionPolicy: (body: Record<string, unknown>) =>
        restClient.post('/v1/admin/kyber/security/data-retention/policies', wrap(unknownSchema), body).then(r => r.data),
      securityUpdateRetentionPolicy: (policyId: string, body: Record<string, unknown>) =>
        restClient.patch(`/v1/admin/kyber/security/data-retention/policies/${policyId}`, wrap(unknownSchema), body).then(r => r.data),
      securityDataRequests: (tenantId?: string) =>
        restClient.get(`/v1/admin/kyber/security/data-requests${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      securityProcessDataRequest: (dataRequestId: string, body: Record<string, unknown>) =>
        restClient.patch(`/v1/admin/kyber/security/data-requests/${dataRequestId}`, wrap(unknownSchema), body).then(r => r.data),
      securityEvidencePacks: (tenantId?: string) =>
        restClient.get(`/v1/admin/kyber/security/governance-evidence-packs${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      securityGenerateEvidencePack: (body: Record<string, unknown>) =>
        restClient.post('/v1/admin/kyber/security/governance-evidence-packs/generate', wrap(unknownSchema), body).then(r => r.data),
      securityBreakGlassList: (tenantId?: string) =>
        restClient.get(`/v1/admin/kyber/security/break-glass${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      securityBreakGlassRequest: (body: Record<string, unknown>) =>
        restClient.post('/v1/admin/kyber/security/break-glass/request', wrap(unknownSchema), body).then(r => r.data),
      securityBreakGlassApprove: (requestId: string) =>
        restClient.post(`/v1/admin/kyber/security/break-glass/${requestId}/approve`, wrap(unknownSchema), {}).then(r => r.data),
      securityBreakGlassDeny: (requestId: string, reason = '') =>
        restClient.post(`/v1/admin/kyber/security/break-glass/${requestId}/deny`, wrap(unknownSchema), { reason }).then(r => r.data),
      securityBreakGlassRevoke: (requestId: string) =>
        restClient.post(`/v1/admin/kyber/security/break-glass/${requestId}/revoke`, wrap(unknownSchema), {}).then(r => r.data),

      // ── Reliability command center ─────────────────────────────────────
      reliabilityOverview: () =>
        restClient.get('/v1/admin/kyber/reliability/overview', wrap(unknownSchema)).then(r => r.data),
      reliabilityServices: () =>
        restClient.get('/v1/admin/kyber/reliability/services', wrap(unknownSchema)).then(r => r.data),
      reliabilityPipelines: () =>
        restClient.get('/v1/admin/kyber/reliability/pipelines', wrap(unknownSchema)).then(r => r.data),
      reliabilityQueues: () =>
        restClient.get('/v1/admin/kyber/reliability/queues', wrap(unknownSchema)).then(r => r.data),
      reliabilitySlos: () =>
        restClient.get('/v1/admin/kyber/reliability/slos', wrap(unknownSchema)).then(r => r.data),
      incidents: (status?: string) =>
        restClient.get(`/v1/admin/kyber/incidents${buildQS({ status })}`, wrap(unknownSchema)).then(r => r.data),
      incident: (incidentId: string) =>
        restClient.get(`/v1/admin/kyber/incidents/${incidentId}`, wrap(unknownSchema)).then(r => r.data),
      createIncident: (body: unknown) =>
        restClient.post('/v1/admin/kyber/incidents', wrap(unknownSchema), body).then(r => r.data),
      patchIncident: (incidentId: string, body: unknown) =>
        restClient.patch(`/v1/admin/kyber/incidents/${incidentId}`, wrap(unknownSchema), body).then(r => r.data),
      runbooks: () =>
        restClient.get('/v1/admin/kyber/runbooks', wrap(unknownSchema)).then(r => r.data),
      createRunbook: (body: unknown) =>
        restClient.post('/v1/admin/kyber/runbooks', wrap(unknownSchema), body).then(r => r.data),
      patchRunbook: (runbookId: string, body: unknown) =>
        restClient.patch(`/v1/admin/kyber/runbooks/${runbookId}`, wrap(unknownSchema), body).then(r => r.data),
      postmortems: () =>
        restClient.get('/v1/admin/kyber/postmortems', wrap(unknownSchema)).then(r => r.data),
      createPostmortem: (body: unknown) =>
        restClient.post('/v1/admin/kyber/postmortems', wrap(unknownSchema), body).then(r => r.data),
      patchPostmortem: (postmortemId: string, body: unknown) =>
        restClient.patch(`/v1/admin/kyber/postmortems/${postmortemId}`, wrap(unknownSchema), body).then(r => r.data),

      // ── Intelligence Quality / Drift Detection (aggregate-only) ───────────
      intelligenceQualityOverview: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/overview', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityTenants: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/tenants', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityDriftEvents: (driftType?: string, status?: string) =>
        restClient.get(`/v1/admin/kyber/intelligence-quality/drift-events${buildQS({ drift_type: driftType, status })}`, wrap(unknownSchema)).then(r => r.data),
      intelligenceQualitySchemaDrift: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/schema-drift', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityIdentity: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/identity', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityGraph: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/graph', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityRecommendations: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/recommendations', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityOutcomes: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/outcomes', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityPlaybooks: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/playbooks', wrap(unknownSchema)).then(r => r.data),
      intelligenceQualityContamination: () =>
        restClient.get('/v1/admin/kyber/intelligence-quality/contamination', wrap(unknownSchema)).then(r => r.data),
      acknowledgeDriftEvent: (driftEventId: string) =>
        restClient.post(`/v1/admin/kyber/intelligence-quality/drift-events/${driftEventId}/acknowledge`, wrap(unknownSchema), {}).then(r => r.data),
      resolveDriftEvent: (driftEventId: string, body: unknown = {}) =>
        restClient.post(`/v1/admin/kyber/intelligence-quality/drift-events/${driftEventId}/resolve`, wrap(unknownSchema), body).then(r => r.data),

      // ── Connector health (aggregate-only) ─────────────────────────────────
      connectorsOverview: () =>
        restClient.get('/v1/admin/kyber/connectors/overview', wrap(unknownSchema)).then(r => r.data),

      // ── Sources of one scope (no tenant = Aether's own `olympus` scope) ───
      sources: {
        inventory: (tenantId?: string, asOf?: string) =>
          restClient.get(`/v1/admin/kyber/connectors/sources${buildQS({ tenant_id: tenantId, as_of: asOf })}`, wrap(unknownSchema))
            .then(r => r.data as SourceInventoryView),
        operations: (tenantId?: string) =>
          restClient.get(`/v1/admin/kyber/connectors/sources/operations${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema))
            .then(r => r.data as SourceOperationsView),
        snapshots: (tenantId?: string) =>
          restClient.get(`/v1/admin/kyber/connectors/sources/snapshots${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema))
            .then(r => r.data as SourceSnapshotsView),
        reconciliation: (tenantId: string) =>
          restClient.get(`/v1/admin/kyber/connectors/sources/reconciliation${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema))
            .then(r => r.data as SourceReconciliationView),
      },

      // ── Which source decides (no tenant = rules for every tenant) ─────────
      sourceAuthority: {
        rules: (tenantId?: string) =>
          restClient.get(`/v1/admin/kyber/connectors/source-authority/rules${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema))
            .then(r => r.data as { readonly items: readonly SourceAuthorityRuleView[] }),
        keys: (tenantId?: string) =>
          restClient.get(`/v1/admin/kyber/connectors/source-authority/equivalence-keys${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema))
            .then(r => r.data as { readonly items: readonly EquivalenceKeyView[] }),
        addRule: (body: {
          readonly domain: string; readonly source_precedence: readonly string[]; readonly conflict_strategy: string; readonly tenant_id?: string;
        }) => restClient.post('/v1/admin/kyber/connectors/source-authority/rules', wrap(unknownSchema), body).then(r => r.data),
        addKey: (body: {
          readonly domain: string; readonly key_components: readonly string[]; readonly semantic_dedupe_policy: string;
          readonly equivalence_window?: string; readonly tenant_id?: string;
        }) => restClient.post('/v1/admin/kyber/connectors/source-authority/equivalence-keys', wrap(unknownSchema), body).then(r => r.data),
        closeRule: (ruleId: string, tenantId?: string) =>
          restClient.post(`/v1/admin/kyber/connectors/source-authority/rules/${encodeURIComponent(ruleId)}/close${buildQS({ tenant_id: tenantId })}`,
            wrap(unknownSchema), {}).then(r => r.data),
        closeKey: (keyId: string, tenantId?: string) =>
          restClient.post(`/v1/admin/kyber/connectors/source-authority/equivalence-keys/${encodeURIComponent(keyId)}/close${buildQS({ tenant_id: tenantId })}`,
            wrap(unknownSchema), {}).then(r => r.data),
      },

      // ── Provider Runtime (Universal Provider Runtime; aggregate-only) ─────
      // Operator-gated Kyber views over the provider-runtime registry and
      // connection ledger. Never tenant-scoped create/test/sync — those stay
      // under /v1/provider-connections/* (tenant API key).
      providerConnections: {
        /** Merged provider manifest catalog (the manifest-driven UI surface). */
        providers: () =>
          restClient.get(
            '/v1/admin/kyber/provider-connections/providers',
            wrap(providerRuntimeCatalogEnvelopeSchema),
          ).then(r => r.data),
        /** Per-provider connection counts by lifecycle state (aggregate-only). */
        overview: () =>
          restClient.get('/v1/admin/kyber/provider-connections/overview', wrap(unknownSchema)).then(r => r.data),
        /** Olympus-owned sources in full; tenant sources aggregated by provider. */
        systemSources: () =>
          restClient.get('/v1/admin/kyber/provider-connections/system-sources', wrap(unknownSchema))
            .then(r => r.data as SystemSourcesView),
        /** Registry summary: providers loaded, legacy vs native plugin counts. */
        health: () =>
          restClient.get('/v1/admin/kyber/provider-connections/health', wrap(providerRuntimeHealthSchema)).then(r => r.data),
        /** Connections + health for one tenant (operator drill-down). */
        tenant: (tenantId: string) =>
          restClient.get(
            `/v1/admin/kyber/provider-connections/tenants/${encodeURIComponent(tenantId)}`,
            wrap(unknownSchema),
          ).then(r => r.data),
        /** Run the certification harness against an installed provider plugin. */
        certify: (identityKey: string) =>
          restClient.post(
            '/v1/admin/kyber/provider-connections/certify',
            wrap(unknownSchema),
            { identity_key: identityKey },
          ).then(r => r.data),
      },

      // ── External agent telemetry (fleet observability) ────────────────────
      agentTelemetryDeployments: () =>
        restClient.get('/v1/admin/kyber/agent-telemetry/deployments', wrap(unknownSchema)).then(r => r.data),
      agentTelemetryDeployment: (tenantId: string, deploymentId: string) =>
        restClient.get(`/v1/admin/kyber/agent-telemetry/deployments/${encodeURIComponent(tenantId)}/${encodeURIComponent(deploymentId)}`, wrap(unknownSchema)).then(r => r.data),

      // ── High-cardinality principal lineage investigation ──────────────────
      agentLineageFleet: () =>
        restClient.get('/v1/admin/kyber/agent-lineage/fleet', wrap(unknownSchema)).then(r => r.data),
      agentLineageCases: (tenantId: string) =>
        restClient.get(`/v1/admin/kyber/agent-lineage/tenants/${encodeURIComponent(tenantId)}/investigations`, wrap(unknownSchema)).then(r => r.data),
      agentLineageOpenCase: (tenantId: string, principalId: string) =>
        restClient.post(`/v1/admin/kyber/agent-lineage/tenants/${encodeURIComponent(tenantId)}/principals/${encodeURIComponent(principalId)}/investigations`, wrap(unknownSchema), {}).then(r => r.data),
      agentLineageConclude: (tenantId: string, caseId: string, hypothesisId: string,
                             body: { conclusion: string; evidence_refs?: string[]; note?: string }) =>
        restClient.post(`/v1/admin/kyber/agent-lineage/tenants/${encodeURIComponent(tenantId)}/investigations/${encodeURIComponent(caseId)}/hypotheses/${encodeURIComponent(hypothesisId)}/conclusion`, wrap(unknownSchema), body).then(r => r.data),
      agentLineageInvestigation: (tenantId: string, principalId: string) =>
        restClient.get(`/v1/admin/kyber/agent-lineage/tenants/${encodeURIComponent(tenantId)}/principals/${encodeURIComponent(principalId)}/investigation`, wrap(unknownSchema)).then(r => r.data),
      agentLineageAgents: (tenantId: string, principalId: string, query: Record<string, string>) =>
        restClient.get(`/v1/admin/kyber/agent-lineage/tenants/${encodeURIComponent(tenantId)}/principals/${encodeURIComponent(principalId)}/agents?${new URLSearchParams(query).toString()}`, wrap(unknownSchema)).then(r => r.data),
      agentLineageAgent: (tenantId: string, agentId: string) =>
        restClient.get(`/v1/admin/kyber/agent-lineage/tenants/${encodeURIComponent(tenantId)}/agents/${encodeURIComponent(agentId)}`, wrap(unknownSchema)).then(r => r.data),

      // ── Payment rail observability (fleet health, aggregate-only) ─────────
      paymentRailsHealth: () =>
        restClient.get('/v1/admin/kyber/payment-rails/health', wrap(fleetHealthResponseSchema)).then(r => r.data),
      paymentRailsTenant: (tenantId: string) =>
        restClient.get(`/v1/admin/kyber/payment-rails/${encodeURIComponent(tenantId)}`, wrap(tenantDiagnosticsResponseSchema)).then(r => r.data),

      // ── Card-linked payment rail observability (diagnostics, aggregate-only) ──
      cardLinkedDiagnostics: (tenantId: string) =>
        restClient.get(`/v1/admin/kyber/payment-rails/card-linked/diagnostics${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      cardLinkedClusters: (tenantId: string) =>
        restClient.get(`/v1/admin/kyber/payment-rails/card-linked/clusters${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      cardLinkedReleaseGate: () =>
        restClient.get('/v1/admin/kyber/payment-rails/card-linked/release-gate', wrap(unknownSchema)).then(r => r.data),

      // ── AI outcome efficiency (fleet health, aggregate-only) ──────────────
      aiEfficiencyHealth: () =>
        restClient.get('/v1/admin/kyber/ai-efficiency/health', wrap(unknownSchema)).then(r => r.data),
      aiEfficiencyTenant: (tenantId: string) =>
        restClient.get(`/v1/admin/kyber/ai-efficiency/${encodeURIComponent(tenantId)}`, wrap(unknownSchema)).then(r => r.data),

      // ── Cluster Targeting Intelligence (fleet diagnostics, aggregate-only) ─
      // Recompute is audited and idempotent; it never mutates external
      // campaign platforms and never executes campaigns.
      targetingHealth: () =>
        restClient.get('/v1/admin/kyber/targeting/health', wrap(unknownSchema)).then(r => r.data),
      targetingLeakageQueue: (severity?: string) =>
        restClient.get(`/v1/admin/kyber/targeting/leakage-queue${buildQS({ severity })}`, wrap(unknownSchema)).then(r => r.data),
      targetingMappingQuality: () =>
        restClient.get('/v1/admin/kyber/targeting/mapping-quality', wrap(unknownSchema)).then(r => r.data),
      targetingRecompute: (body: { tenantId: string; intentId?: string; asOf?: string; observationId?: string }) =>
        restClient.post('/v1/admin/kyber/targeting/recompute', wrap(unknownSchema), body).then(r => r.data),
      targetingReleaseReadiness: () =>
        restClient.get('/v1/admin/kyber/targeting/release-readiness', wrap(unknownSchema)).then(r => r.data),
      targetingAudit: (limit = 100) =>
        restClient.get(`/v1/admin/kyber/targeting/audit${buildQS({ limit })}`, wrap(unknownSchema)).then(r => r.data),

      // ── Dune feeder health ────────────────────────────────────────────────
      duneFeederHealth: () =>
        restClient.get('/v1/admin/dune-feeder/health', wrap(unknownSchema)).then(r => r.data),
      duneFeederGold: (sourceTag?: string) =>
        restClient.get(`/v1/admin/dune-feeder/gold${sourceTag ? `?source_tag=${encodeURIComponent(sourceTag)}` : ''}`, wrap(unknownSchema)).then(r => r.data),

      // ── OODA Suggestion Intelligence (operator view) ───────────────────
      suggestionsList: (params?: { status?: string; priority?: string; limit?: number; offset?: number }) =>
        restClient.get(`/v1/suggestions${buildQS({ ...params, include_closed: true })}`, wrap(z.array(z.unknown()))).then(r => r.data),
      suggestionsSummary: () =>
        restClient.get('/v1/suggestions/summary', wrap(unknownSchema)).then(r => r.data),
      suggestionsReviewQueue: (limit = 50) =>
        restClient.get(`/v1/suggestions/review-queue${buildQS({ limit })}`, wrap(z.array(z.unknown()))).then(r => r.data),
      approveSuggestion: (suggestionId: string, body: { notes?: string } = {}) =>
        restClient.post(`/v1/suggestions/${suggestionId}/approve`, wrap(unknownSchema), body).then(r => r.data),
      rejectSuggestion: (suggestionId: string, body: { reason: string; notes?: string }) =>
        restClient.post(`/v1/suggestions/${suggestionId}/reject`, wrap(unknownSchema), body).then(r => r.data),
      suppressSuggestion: (suggestionId: string, body: { reason: string; suppress_duration_hours?: number }) =>
        restClient.post(`/v1/suggestions/${suggestionId}/suppress`, wrap(unknownSchema), body).then(r => r.data),

      // ── Semantic intelligence fleet operations (operator view) ─────────
      // require_operator backend-side; read-only — no disposition endpoints exist.
      semanticFleetHealth: () =>
        restClient.get('/v1/kyber/semantic/fleet-health', wrap(semanticFleetHealthSchema)).then(r => r.data),
      semanticReviewQueue: (queueType?: string) =>
        restClient.get(`/v1/kyber/semantic/review-queue${buildQS({ queue_type: queueType })}`, wrap(semanticReviewQueueSchema)).then(r => r.data),

      // ── Pattern discovery (operator queue, tenant named explicitly) ───────
      patternQueue: (tenantId: string, params?: { status?: string | undefined; kind?: string | undefined; limit?: number; offset?: number }) =>
        restClient.get(`/v1/kyber/patterns/queue${buildQS({ tenant_id: tenantId, ...params })}`, wrap(discoveredPatternListSchema)).then(r => r.data),
      patternStats: (tenantId: string) =>
        restClient.get(`/v1/kyber/patterns/stats${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema)).then(r => r.data),
      patternDetail: (tenantId: string, patternId: string) =>
        restClient.get(`/v1/kyber/patterns/${encodeURIComponent(patternId)}${buildQS({ tenant_id: tenantId })}`, wrap(discoveredPatternDetailSchema)).then(r => r.data),
      runPatternDiscovery: (tenantId: string, body: { window_hours?: number; kinds?: string[] } = {}) =>
        restClient.post(`/v1/kyber/patterns/runs${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema), body).then(r => r.data),
      reviewPattern: (tenantId: string, patternId: string, body: { verdict: string; reason: string; duplicate_of?: string }) =>
        restClient.post(`/v1/kyber/patterns/${encodeURIComponent(patternId)}/review${buildQS({ tenant_id: tenantId })}`, wrap(discoveredPatternDetailSchema), body).then(r => r.data),
      promotePattern: (tenantId: string, patternId: string, body: { reason: string }) =>
        restClient.post(`/v1/kyber/patterns/${encodeURIComponent(patternId)}/promote${buildQS({ tenant_id: tenantId })}`, wrap(discoveredPatternDetailSchema), body).then(r => r.data),
      deprecatePattern: (tenantId: string, patternId: string, body: { reason: string }) =>
        restClient.post(`/v1/kyber/patterns/${encodeURIComponent(patternId)}/deprecate${buildQS({ tenant_id: tenantId })}`, wrap(discoveredPatternDetailSchema), body).then(r => r.data),
      curatePattern: (tenantId: string, patternId: string, body: { action: string; title?: string; reason?: string }) =>
        restClient.post(`/v1/kyber/patterns/${encodeURIComponent(patternId)}/curate${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema), body).then(r => r.data),
      patternWhatsNew: (tenantId: string, scope = 'feed') =>
        restClient.get(`/v1/kyber/patterns/whats-new${buildQS({ tenant_id: tenantId, scope })}`, wrap(patternWhatsNewSchema)).then(r => r.data),
      markPatternsSeen: (tenantId: string, scope = 'feed') =>
        restClient.post(`/v1/kyber/patterns/whats-new/seen${buildQS({ tenant_id: tenantId })}`, wrap(unknownSchema), { scope }).then(r => r.data),
      patternGraph: (tenantId: string, patternId: string) =>
        restClient.get(`/v1/kyber/patterns/${encodeURIComponent(patternId)}/graph${buildQS({ tenant_id: tenantId })}`, wrap(patternSubgraphSchema)).then(r => r.data),

      // ── Delivery operations (cross-tenant, operator-only) ─────────────────
      // Uses /v1/admin/delivery/jobs — no tenantId required, operator auth
      listDeliveryJobs: (params?: Record<string, string | number | undefined>) =>
        restClient.get(`/v1/admin/delivery/jobs${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
      replayDeliveryJob: (jobId: string, tenantId: string) =>
        restClient.post(kyberTenantPath(tenantId, 'delivery', 'jobs', jobId, 'replay'), wrap(unknownSchema), {}).then(r => r.data),
    },
  },

  // ── Kyber ops — read-only command receipts (durable command lifecycle) ──────
  // snake_case per D6. These surfaces render backend-provided command state and
  // govern nothing; approve/execute/verify/dry-run are the command queue's concern.
  kyberOps: {
    /** Open commands with their durable lifecycle state, newest first. */
    commandReceipts: (params: { status?: string; limit?: number } = {}) =>
      restClient.get(
        `/v1/kyber/ops/commands${buildQS({
          status: params.status ?? 'open',
          limit: params.limit ?? 100,
        })}`,
        wrap(z.object({
          commands: z.array(z.object({
            command_id: z.string(),
            command_type: z.string(),
            status: z.string(),
            requested_by: z.string(),
            reason: z.string(),
            created_at: z.string().nullable().optional(),
            updated_at: z.string().nullable().optional(),
          }).passthrough()),
          count: z.number().nullable(),
          status_filter: z.string().nullable().optional(),
        }).passthrough()),
      ).then(r => r.data),

    /** One command's durable receipt detail — execution + verification state. */
    commandReceipt: (commandId: string) =>
      restClient.get(
        `/v1/kyber/ops/commands/${encodeURIComponent(commandId)}`,
        wrap(z.object({
          command: z.object({
            command_id: z.string(),
            command_type: z.string(),
            status: z.string(),
            requested_by: z.string(),
            reason: z.string(),
            created_at: z.string().nullable().optional(),
            updated_at: z.string().nullable().optional(),
          }).passthrough(),
          execution: z.object({
            execution_id: z.string(),
            attempt: z.number().nullable().optional(),
            started_at: z.string().nullable().optional(),
            completed_at: z.string().nullable().optional(),
            error: z.string().nullable().optional(),
          }).passthrough().nullable(),
          verification: z.object({
            verification_id: z.string(),
            outcome: z.string(),
            failure_reason: z.string().nullable().optional(),
            started_at: z.string().nullable().optional(),
            completed_at: z.string().nullable().optional(),
          }).passthrough().nullable(),
          verified: z.boolean(),
          generated_at: z.string().nullable().optional(),
        }).passthrough()),
      ).then(r => r.data),
  },

  // ── Operator continuations (M5b router) ─────────────────────────────────────
  // Flag-gated by `settings.continuation.enabled`: when the gate is off these
  // routes 404. The UI hooks gate on `enableKyberContinuations` first, so no
  // request fires while the flag is off (D8). Shapes mirror the tenant
  // `/v1/continuations` twins in `packages/shared/continuation.ts`.
  continuations: {
    /** GET /v1/kyber/continuations/recent — recent operator continuations. */
    recent: () =>
      restClient.get(
        '/v1/kyber/continuations/recent',
        wrap(z.object({ continuations: z.array(continuationContextSchema) }).passthrough()),
      ).then(r => r.data),

    /** GET /v1/kyber/continuations — the operator continuation feed. */
    list: (params?: { status?: string; limit?: number }) =>
      restClient.get(
        `/v1/kyber/continuations${buildQS({ ...params })}`,
        wrap(z.object({
          continuations: z.array(continuationContextSchema),
          count: z.number().optional(),
        }).passthrough()),
      ).then(r => r.data),

    /** GET /v1/kyber/continuations/{id} — one operator continuation. */
    get: (continuationId: string) =>
      restClient.get(
        `/v1/kyber/continuations/${encodeURIComponent(continuationId)}`,
        wrap(continuationContextSchema),
      ).then(r => r.data),

    /** POST /v1/kyber/continuations — mint an operator continuation. */
    create: (input: Record<string, unknown>) =>
      restClient.post('/v1/kyber/continuations', wrap(continuationContextSchema), input).then(r => r.data),

    /** POST /v1/kyber/continuations/{id}/handoff — mint the deep-link selection token. */
    handoff: (continuationId: string, input?: Record<string, unknown>) =>
      restClient.post(
        `/v1/kyber/continuations/${encodeURIComponent(continuationId)}/handoff`,
        wrap(continuationSelectionSchema),
        input ?? {},
      ).then(r => r.data),

    /** DELETE /v1/kyber/continuations/{id} — delete an operator continuation. */
    remove: (continuationId: string) =>
      restClient.delete(
        `/v1/kyber/continuations/${encodeURIComponent(continuationId)}`,
        wrap(z.object({ deleted: z.boolean() })),
      ).then(r => r.data),
  },

  // ── Graph — Kyber sees the COMBINED graph of ALL tenants ──────────────────
  //
  // Kyber has omniscient scope: every entity, every tenant, every connection.
  // Aether (tenant layer) sees only its own users.
  //
  // Interaction classes on edges:
  //   H2H — human ↔ human   (referrals, commerce, social, identity links)
  //   H2A — human → agent   (delegation, hiring, configuration)
  //   A2H — agent → human   (purchases on behalf, notifications, reporting)
  //   A2A — agent ↔ agent   (sub-delegation, pipeline calls, A2A payments)
  graph: {
    /**
     * Full entity graph rooted at entityId across ALL tenants.
     * Nodes: human, agent, wallet, device, org, contract.
     * Edges typed with interaction_class (H2H/H2A/A2H/A2A) and
     * relation_type (owns, delegates_to, buys_from, transfers_to, same_person…).
     */
    entityGraph: (entityId: string) =>
      restClient.get(`/v1/entities/${entityId}/graph`, wrap(unknownSchema)).then(r => r.data),

    /**
     * Search all entities across tenants — the global entity registry.
     * Returns nodes with kind, trust_score, cluster_id.
     */
    searchEntities: (query: string, type?: string, limit = 50) =>
      restClient.get(`/v1/entities/search${buildQS({ q: query, type, limit })}`, wrap(z.object({ results: z.array(z.unknown()), total: z.number() }))).then(r => r.data),

    /**
     * Identity cluster for an entity — all probabilistically co-resolved
     * actors, with shared devices, IPs, wallets, and campaigns that form
     * the "collective tissue" between them.
     */
    cluster: (entityId: string) =>
      restClient.get(`/v1/intelligence/entity/${entityId}/cluster`, wrap(unknownSchema)).then(r => r.data),

    /**
     * Cross-domain fusion profile — unified view of an entity spanning Web2,
     * Web3, and institutional data across ALL tenants.
     * Exposes H2H commerce flows, A2A pipelines, and H2A delegation in one payload.
     */
    fusionProfile: (entityId: string) =>
      restClient.get(`/v1/crossdomain/fusion/profile/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    /** Aggregate financial exposure across all domains (cross-tenant). */
    fusionExposure: (entityId: string) =>
      restClient.get(`/v1/crossdomain/fusion/exposure/${entityId}`, wrap(unknownSchema)).then(r => r.data),

    /** All identity links for an entity — across all tenants. */
    links: (entityId: string, params?: { limit?: number }) =>
      restClient.get(`/v1/crossdomain/links/${entityId}${buildQS({ ...params })}`, wrap(z.object({ entity_id: z.string(), links: z.array(unknownSchema), count: z.number() }))).then(r => r.data.links),

    /**
     * Global high-confidence links — the strongest cross-entity connections
     * in the entire network regardless of tenant boundary.
     * Use to surface "same_person" or "shared_wallet" clusters at scale.
     */
    highConfidenceLinks: (minConfidence = 0.8, limit = 50) =>
      restClient.get(`/v1/crossdomain/links/high-confidence?min_confidence=${minConfidence}&limit=${limit}`, wrap(z.object({ links: z.array(unknownSchema), count: z.number(), min_confidence: z.number() }))).then(r => r.data.links),

    /** All delegation records (grantor or grantee) — H→A, H→H, A→A chains across tenants. */
    delegations: (params: { grantor?: string; grantee?: string; active?: boolean; limit?: number }) =>
      restClient.get(`/v1/delegations${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data as DelegationsResponse),

    validateDelegation: (params: { grantee_entity_id: string; action: string; resource: string; amount?: number }) =>
      restClient.post('/v1/delegations/validate', wrap(unknownSchema), params).then(r => r.data),

    /**
     * Wallet intelligence — risk scores, features, graph neighbourhood for
     * an on-chain address.  Works across all tenants who have ingested this wallet.
     */
    walletProfile: (address: string) =>
      restClient.get(`/v1/intelligence/wallet/${address}/profile`, wrap(unknownSchema)).then(r => r.data),

    walletRisk: (address: string) =>
      restClient.get(`/v1/intelligence/wallet/${address}/risk`, wrap(unknownSchema)).then(r => r.data),

    /**
     * x402 economic graph — global agent payment flows and net settlement
     * positions across the entire Aether network.
     */
    x402Graph: () =>
      restClient.get('/v1/x402/graph', wrap(unknownSchema)).then(r => r.data),

    agentX402: (agentId: string) =>
      restClient.get(`/v1/x402/agent/${agentId}`, wrap(unknownSchema)).then(r => r.data),

    /** Graph health — layer coverage, backend mode, four-layer counts. */
    health: (tenantId: string) =>
      restClient.get(`/v1/graph/health${buildQS({ tenantId })}`, wrap(unknownSchema)).then(r => r.data),

    /** Graph contracts — layer listing, route surface, version. */
    contracts: () =>
      restClient.get('/v1/graph/contracts', wrap(unknownSchema)).then(r => r.data),
  },

  // ── Investigations (one tenant's cases) ────────────────────────────────────
  investigations: {
    create: (tenantId: string, body: { title: string }) =>
      restClient.post(kyberTenantPath(tenantId, 'investigations'), wrap(unknownSchema), body).then(r => r.data),

    list: (tenantId: string, params?: { status?: string; limit?: number }) =>
      restClient.get(`${kyberTenantPath(tenantId, 'investigations')}${buildQS({ ...params })}`, wrap(z.array(unknownSchema))).then(r => r.data),

    get: (tenantId: string, caseId: string) =>
      restClient.get(kyberTenantPath(tenantId, 'investigations', caseId), wrap(unknownSchema)).then(r => r.data),

    transitionStatus: (tenantId: string, caseId: string, body: {
      status: 'open' | 'triage' | 'active' | 'escalated' | 'closed';
      reason?: string;
    }) => restClient.patch(kyberTenantPath(tenantId, 'investigations', caseId, 'status'), wrap(unknownSchema), body).then(r => r.data),

    attachFraudNetwork: (tenantId: string, caseId: string, body: { network_id: string }) =>
      restClient.post(kyberTenantPath(tenantId, 'investigations', caseId, 'fraud-network'), wrap(unknownSchema), body).then(r => r.data),

    addAnnotation: (tenantId: string, caseId: string, body: { body: string }) =>
      restClient.post(kyberTenantPath(tenantId, 'investigations', caseId, 'annotations'), wrap(unknownSchema), body).then(r => r.data),
  },

  // ── Graph Intelligence (GraphTraversalEngine-backed routes) ──────────────
  graphIntelligence: {
    traverse: (body: {
      tenantId: string;
      start: { kind: string; id: string; label?: string };
      depth: number;
      direction?: 'in' | 'out' | 'both';
      limit?: number;
    }) => restClient.post('/v1/graph/traverse', unknownSchema, body),

    path: (body: {
      tenantId: string;
      from: { kind: string; id: string; label?: string };
      to: { kind: string; id: string; label?: string };
      maxDepth?: number;
    }) => restClient.post('/v1/graph/path', unknownSchema, body),

    temporal: (body: {
      tenantId: string;
      anchor: { kind: string; id: string; label?: string };
      asOf: string;
      depth?: number;
    }) => restClient.post('/v1/graph/temporal', unknownSchema, body),

    overlay: (body: {
      tenantId: string;
      overlays: string[];
      limit?: number;
    }) => restClient.post('/v1/graph/overlay', unknownSchema, body),

    filter: (body: {
      tenantId: string;
      filter: Record<string, unknown>;
      limit?: number;
    }) => restClient.post('/v1/graph/filter', unknownSchema, body),

    paths: (body: import('@olympuslabs/aether-shared/operational-intelligence').PathQuery) =>
      restClient.post('/v1/graph/paths', unknownSchema, body),

    expand: (body: import('@olympuslabs/aether-shared/operational-intelligence').NodeExpansionRequest) =>
      restClient.post('/v1/graph/paths/expand', unknownSchema, body),

    explain: (body: { tenant_id: string; path_id: string }) =>
      restClient.post('/v1/graph/paths/explain', unknownSchema, body),

    createSnapshot: (body: {
      tenant_id: string;
      query?: Record<string, unknown>;
      path_ids?: string[];
      node_ids?: string[];
      edge_ids?: string[];
      graph_watermark?: string;
    }) => restClient.post('/v1/graph/snapshots', unknownSchema, body),

    getSnapshot: (id: string, tenant_id: string) =>
      restClient.get(`/v1/graph/snapshots/${id}?tenant_id=${encodeURIComponent(tenant_id)}`, unknownSchema),

    compareSnapshot: (id: string, body: { tenantId: string; anchor: unknown; asOf: string; compareTo: string }) =>
      restClient.post(`/v1/graph/snapshots/${id}/compare`, unknownSchema, body),

    createJob: (body: import('@olympuslabs/aether-shared/operational-intelligence').PathQuery) =>
      restClient.post('/v1/graph/paths/jobs', unknownSchema, body),

    getJob: (jobId: string, tenant_id: string) =>
      restClient.get(`/v1/graph/paths/jobs/${jobId}?tenant_id=${encodeURIComponent(tenant_id)}`, unknownSchema),
  },

  // ── Entity Intelligence (profile, timeline, relationships) ─────────────────
  entityIntelligence: {
    profile: (body: {
      tenantId: string;
      entity: { kind: string; id: string };
      dimensions?: string[];
      consistency?: string;
    }) => restClient.post('/v1/entities/profile', unknownSchema, body),

    timeline: (body: {
      tenantId: string;
      entity: { kind: string; id: string };
      fromTime?: string;
      toTime?: string;
      limit?: number;
      cursor?: string;
    }) => restClient.post('/v1/entities/timeline/query', unknownSchema, body),

    relationships: (body: {
      tenantId: string;
      entity: { kind: string; id: string };
      relationshipTypes?: string[];
      minScore?: number;
      depth?: number;
      limit?: number;
      cursor?: string;
    }) => restClient.post('/v1/entities/relationships/query', unknownSchema, body),
  },

  // ── Event Replay (Bronze-tier source_tag replay) ───────────────────────────
  eventReplay: {
    submit: (body: {
      tenantId: string;
      sourceTag: string;
      fromTime: string;
      toTime?: string;
      eventTypes?: string[];
      dryRun?: boolean;
    }) => restClient.post('/v1/events/replay', unknownSchema, body),

    getJob: (jobId: string, tenantId: string) =>
      restClient.get(`/v1/events/replay/${jobId}${buildQS({ tenantId })}`, unknownSchema),

    listJobs: (tenantId: string, limit = 50) =>
      restClient.get(`/v1/events/replay${buildQS({ tenantId, limit })}`, unknownSchema),

    cancel: (jobId: string, tenantId: string) =>
      restClient.post(`/v1/events/replay/${jobId}/cancel`, unknownSchema, { tenantId }),
  },

  // ── Governance (policy decisions + audit — operator view) ─────────────────
  governance: {
    evaluate: (body: {
      tenantId: string;
      principal: { kind: string; id: string };
      action: string;
      resource: { kind: string; id: string };
      context?: Record<string, unknown>;
      policyIds?: string[];
    }) => restClient.post('/v1/governance/decisions/evaluate', unknownSchema, body),

    listDecisions: (tenantId: string, params?: {
      principal_id?: string;
      allowed?: boolean;
      limit?: number;
    }) => restClient.get(`/v1/governance/decisions${buildQS({ tenantId, ...params })}`, unknownSchema),

    getDecision: (decisionId: string, tenantId: string) =>
      restClient.get(`/v1/governance/decisions/${decisionId}${buildQS({ tenantId })}`, unknownSchema),

    audit: (tenantId: string, params?: { limit?: number; principal_id?: string }) =>
      restClient.get(`/v1/governance/audit${buildQS({ tenantId, ...params })}`, unknownSchema),
  },

  // ── Cognitive Integrity System (CIS) ──────────────────────────────────────
  cis: {
    getHealth: (tenantId?: string) =>
      restClient.get(`/v1/cis/health${tenantId ? buildQS({ tenant_id: tenantId }) : ''}`, unknownSchema),

    getGlobalHealth: () =>
      restClient.get('/v1/cis/health/global', cisGlobalHealthSchema),

    getMutations: (tenantId: string, params?: { status?: string; limit?: number; offset?: number }) =>
      restClient.get(`${kyberTenantPath(tenantId, 'held-changes')}${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),

    quarantineMutation: (tenantId: string, mutationId: string, reason: string) =>
      restClient.post(kyberTenantPath(tenantId, 'held-changes', mutationId, 'quarantine'), wrap(unknownSchema), { reason }).then(r => r.data),

    approveMutation: (tenantId: string, mutationId: string, reason: string) =>
      restClient.post(kyberTenantPath(tenantId, 'held-changes', mutationId, 'approve'), wrap(unknownSchema), { reason }).then(r => r.data),

    getContamination: () =>
      restClient.get('/v1/cis/contamination', unknownSchema),

    getForensics: (nodeId: string) =>
      restClient.get(`/v1/cis/forensics/${encodeURIComponent(nodeId)}`, cisForensicsSchema),

    getDrift: (params?: { window?: string; cluster_id?: string; limit?: number }) =>
      restClient.get(`/v1/cis/drift${buildQS({ ...params })}`, cisDriftSchema),

    getRetrieval: (params?: { window?: string; model_name?: string; limit?: number }) =>
      restClient.get(`/v1/cis/retrieval${buildQS({ ...params })}`, unknownSchema),

    getReasoning: (params?: { chain_id?: string; limit?: number }) =>
      restClient.get(`/v1/cis/reasoning${buildQS({ ...params })}`, unknownSchema),

    getTenantGovernance: (tenantId: string) =>
      restClient.get(`/v1/cis/tenants/${tenantId}/governance`, unknownSchema),

  },

  // ── Commerce ───────────────────────────────────────────────────────────────
  commerce: {
    recordPayment: (payment: Record<string, unknown>) =>
      restClient.post('/v1/commerce/payments', wrap(unknownSchema), payment).then(r => r.data),

    recordHire: (hire: Record<string, unknown>) =>
      restClient.post('/v1/commerce/hires', wrap(unknownSchema), hire).then(r => r.data),

    feesReport: (period?: string) =>
      restClient.get(`/v1/commerce/fees/report${period ? `?period=${period}` : ''}`, wrap(unknownSchema)).then(r => r.data),

    agentSpend: (agentId: string) =>
      restClient.get(`/v1/commerce/agent/${agentId}/spend`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── SDK Health Monitoring ──────────────────────────────────────────────────
  graphHistory: {
    fleet: () =>
      restClient.get('/v1/kyber/graph-history', wrap(unknownSchema)).then(r => r.data),
    tenant: (tenantId: string) =>
      restClient.get(`/v1/kyber/graph-history/tenants/${encodeURIComponent(tenantId)}`, wrap(unknownSchema)).then(r => r.data),
    runParity: (tenantId: string) =>
      restClient.post(`/v1/kyber/graph-history/tenants/${encodeURIComponent(tenantId)}/parity`, wrap(unknownSchema), {}).then(r => r.data),
  },
  journeyHealth: {
    overview: () =>
      restClient.get('/v1/admin/journey-health', wrap(unknownSchema)).then(r => r.data),
    tenant: (tenantId: string) =>
      restClient.get(`/v1/admin/journey-health/tenants/${encodeURIComponent(tenantId)}`, wrap(unknownSchema)).then(r => r.data),
    sdkParity: () =>
      restClient.get('/v1/admin/journey-health/sdk-parity', wrap(unknownSchema)).then(r => r.data),
    droppedEvents: () =>
      restClient.get('/v1/admin/journey-health/dropped-events', wrap(unknownSchema)).then(r => r.data),
  },

  sdkHealth: {
    fleet: () =>
      restClient.get('/v1/diagnostics/sdk/health', wrap(unknownSchema)).then(r => r.data),

    sdkScore: (sdkId: string) =>
      restClient
        .get(`/v1/diagnostics/sdk/health/${encodeURIComponent(sdkId)}`, wrap(unknownSchema))
        .then(r => r.data),

    silent: () =>
      restClient.get('/v1/diagnostics/sdk/silent', wrap(unknownSchema)).then(r => r.data),

    driftIncidents: (params?: { drift_type?: string; severity?: string; limit?: number }) =>
      restClient
        .get(`/v1/diagnostics/sdk/drift/incidents${buildQS({ ...params })}`, wrap(unknownSchema))
        .then(r => r.data),

    driftReport: () =>
      restClient.get('/v1/diagnostics/sdk/drift/report', wrap(unknownSchema)).then(r => r.data),

    manifest: (params?: { sdk_id?: string; sdk_version?: string; cohort?: string }) =>
      restClient
        .get(`/v1/config/sdk/manifest${buildQS({ ...params })}`, wrap(unknownSchema))
        .then(r => r.data),

    rolloutStatus: () =>
      restClient.get('/v1/config/sdk/rollout', wrap(unknownSchema)).then(r => r.data),

    pipelineLag: () =>
      restClient.get('/v1/health/pipeline', wrap(unknownSchema)).then(r => r.data),
  },

  // WS-E Kyber ingestion control plane (blueprint Gate G). The observability and
  // replay surfaces are Kyber-operator-only router surfaces; bodies report
  // `enabled:false`/disabled while AETHER_INGESTION_OBSERVABILITY_ENABLED is OFF,
  // so the UI renders honest disabled/empty states rather than errors.
  ingestionOps: {
    versionTiers: () =>
      restClient.get('/v1/config/sdk/versions', wrap(unknownSchema)).then(r => r.data),
    // These answer with the bare body, not the usual envelope.
    observabilityStatus: () =>
      restClient.get('/v1/kyber/ingest/observability', unknownSchema),
    funnel: () =>
      restClient.get('/v1/kyber/ingest/observability/funnel', unknownSchema),
    trace: (eventId: string, tenantId: string) =>
      restClient
        .get(`/v1/kyber/ingest/observability/traces/${encodeURIComponent(eventId)}${buildQS({ tenant_id: tenantId })}`, unknownSchema),
    recentTraces: (limit = 50) =>
      restClient.get(`/v1/kyber/ingest/observability/traces${buildQS({ limit })}`, unknownSchema),
    replayStatus: () =>
      restClient.get('/v1/kyber/ingest/replay/status', unknownSchema),
  },

  measurement: {
    overview: (window = '30d') =>
      restClient.get(`/v1/measurement/overview${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
    quality: (window = '30d') =>
      restClient.get(`/v1/measurement/quality${buildQS({ window })}`, wrap(unknownSchema)).then(r => r.data),
    freshness: () =>
      restClient.get('/v1/measurement/freshness', wrap(unknownSchema)).then(r => r.data),
    health: () =>
      restClient.get('/v1/measurement/health', wrap(unknownSchema)).then(r => r.data),
    kyberOverview: () =>
      restClient.get('/v1/kyber/measurement/overview', wrap(unknownSchema)).then(r => r.data),
    kyberTenant: (tenantId: string) =>
      restClient.get(`/v1/kyber/measurement/tenants/${tenantId}`, wrap(unknownSchema)).then(r => r.data),
    restartConnector: (connectorId: string) =>
      restClient.post(`/v1/kyber/measurement/connectors/${connectorId}/restart`, wrap(unknownSchema), {}).then(r => r.data),
    backfillConnector: (connectorId: string, params: Record<string, string>) =>
      restClient.post(`/v1/kyber/measurement/connectors/${connectorId}/backfill`, wrap(unknownSchema), params).then(r => r.data),
    recomputeConversion: (conversionId: string) =>
      restClient.post(`/v1/kyber/measurement/conversions/${conversionId}/recompute`, wrap(unknownSchema), {}).then(r => r.data),
    recomputeAll: (tenantId: string) =>
      restClient.post(`/v1/kyber/measurement/tenants/${tenantId}/recompute-all`, wrap(unknownSchema), {}).then(r => r.data),
    sourceClassificationHealth: () =>
      restClient.get('/v1/kyber/measurement/source-classification/health', wrap(unknownSchema)).then(r => r.data),
    /** Traffic-intelligence operations scorecard (spec §15.3) — tenant/platform/sdk/time filtered. */
    sourceClassificationOperations: (params?: { tenant?: string; platform?: string; sdk?: string; start?: string; end?: string }) =>
      restClient.get(
        `/v1/kyber/measurement/source-classification/operations${buildQS({ ...params })}`,
        wrap(sourceClassificationOperationsSchema),
      ).then(r => r.data),
    reclassifySources: (params: { start_date: string; end_date: string; dry_run: boolean; limit: number; request_id?: string }) =>
      restClient.post('/v1/kyber/measurement/source-classification/reclassify', wrap(unknownSchema), params).then(r => r.data),

    // Communications Intelligence — fleet projection/resolution health
    commsFleetHealth: (tenantId?: string) =>
      restClient.get(`/v1/comms/admin/health${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ''}`, wrap(unknownSchema)).then(r => r.data),

    // Communications Intelligence — operator actions (audited)
    commsRebuildState: (body: { tenant_id: string; entity_id: string; channel?: string }) =>
      restClient.post('/v1/comms/admin/state/rebuild', wrap(unknownSchema), body).then(r => r.data),

    commsReprojectGraph: (body: { tenant_id: string; campaign_id: string; limit?: number }) =>
      restClient.post('/v1/comms/admin/graph/reproject', wrap(unknownSchema), body).then(r => r.data),

    // Communications Intelligence — durable sync-run history (§12.4)
    commsSyncRuns: (tenantId: string, limit = 100) =>
      restClient.get(`/v1/comms/admin/sync-runs?tenant_id=${encodeURIComponent(tenantId)}&limit=${limit}`, wrap(unknownSchema)).then(r => r.data),

    // Communications Intelligence — observe-only suppression reconciliation (§16)
    commsReconcileSuppressions: (body: { tenant_id: string; provider: string; provider_reported?: Array<Record<string, unknown>> }) =>
      restClient.post('/v1/comms/admin/suppressions/reconcile', wrap(unknownSchema), body).then(r => r.data),
  },

  conversions: {
    list: (params: { profile_id?: string; campaign_id?: string; cluster_id?: string; attribution_run_id?: string; channel?: string; creative_id?: string; conversion_type?: string; status?: string; include_unattributed?: boolean; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/conversions${buildQS(params)}`, listPageSchema).then(toListPage),
    get: (id: string) =>
      restClient.get(`/v1/conversions/${id}`, wrap(unknownSchema)).then(r => r.data),
    attribution: (id: string) =>
      restClient.get(`/v1/conversions/${id}/attribution`, wrap(unknownSchema)).then(r => r.data),
    adjustments: (id: string) =>
      restClient.get(`/v1/conversions/${id}/adjustments`, wrap(unknownSchema)).then(r => r.data),
    recompute: (id: string) =>
      restClient.post(`/v1/conversions/${id}/recompute`, wrap(unknownSchema), {}).then(r => r.data),
  },

  journeysMeasurement: {
    list: (params: { profile_id?: string; campaign_id?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/journeys${buildQS(params)}`, listPageSchema).then(toListPage),
    get: (id: string) =>
      restClient.get(`/v1/journeys/${id}`, wrap(unknownSchema)).then(r => r.data),
    versions: (id: string) =>
      restClient.get(`/v1/journeys/${id}/versions`, wrap(unknownSchema)).then(r => r.data),
    steps: (id: string, params?: { family?: string; status?: string; session_id?: string; wallet_id?: string; chain_id?: string; campaign_id?: string; after?: string; before?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/journeys/${id}/steps${buildQS({ ...params })}`, listPageSchema.passthrough()),
    step: (journeyId: string, stepId: string, params?: { include_activity?: boolean }) =>
      restClient.get(`/v1/journeys/${journeyId}/steps/${stepId}${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
    transitions: (id: string) =>
      restClient.get(`/v1/journeys/${id}/transitions`, wrap(unknownSchema)).then(r => r.data),
    explain: (id: string) =>
      restClient.get(`/v1/journeys/${id}/explain`, wrap(unknownSchema)).then(r => r.data),
    rebuild: (id: string, trigger_reason?: string) =>
      restClient.post(`/v1/journeys/${id}/rebuild`, wrap(unknownSchema), { trigger_reason: trigger_reason ?? 'operator' }).then(r => r.data),
    health: () =>
      restClient.get('/v1/kyber/measurement/journey-health', wrap(unknownSchema)).then(r => r.data),
    risk: (id: string) =>
      restClient.get(`/v1/journeys/${id}/risk`, wrap(unknownSchema)).then(r => r.data),
    journeyFraudDecisions: (id: string, params?: { limit?: number }) =>
      restClient.get(`/v1/journeys/${id}/fraud-decisions${buildQS({ ...params })}`, wrap(unknownSchema)).then(r => r.data),
    journeyFraudNetworks: (id: string) =>
      restClient.get(`/v1/journeys/${id}/fraud-networks`, wrap(unknownSchema)).then(r => r.data),
    riskExplain: (id: string) =>
      restClient.get(`/v1/journeys/${id}/risk-explain`, wrap(unknownSchema)).then(r => r.data),
    recalculateRisk: (id: string) =>
      restClient.post(`/v1/journeys/${id}/risk/recalculate`, wrap(unknownSchema), {}).then(r => r.data),
  },

  attributionRuns: {
    list: (params: { campaign_id?: string; conversion_id?: string; model_type?: string; status?: string; limit?: number }) =>
      restClient.get(`/v1/attribution/runs${buildQS(params)}`, listPageSchema).then(toListPage),
    get: (id: string) =>
      restClient.get(`/v1/attribution/runs/${id}`, wrap(unknownSchema)).then(r => r.data),
    create: (params: { conversion_id: string; model_config_id?: string }) =>
      restClient.post('/v1/attribution/runs', wrap(unknownSchema), params).then(r => r.data),
    backfill: (params: { start_at: string; end_at: string; model_type?: string }) =>
      restClient.post('/v1/attribution/backfills', wrap(unknownSchema), params).then(r => r.data),
    compare: (params: { model_a_id: string; model_b_id: string; conversion_ids: string[] }) =>
      restClient.get(`/v1/attribution/model-comparisons${buildQS({ model_a_id: params.model_a_id, model_b_id: params.model_b_id })}`, wrap(unknownSchema)).then(r => r.data),
  },

  spend: {
    list: (params: { campaign_id?: string; platform?: string; limit?: number; cursor?: string }) =>
      restClient.get(`/v1/spend${buildQS(params)}`, listPageSchema).then(toListPage),
    import: (records: unknown[]) =>
      restClient.post('/v1/spend/imports', wrap(unknownSchema), { records }).then(r => r.data),
    reconciliation: (params: { campaign_id: string; period_start: string; period_end: string }) =>
      restClient.get(`/v1/spend/reconciliation${buildQS(params)}`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Kyber Operator — privileged tenant access and fleet intelligence ─────────
  kyberOperator: {
    enterTenant: (params: {
      tenant_id: string;
      access_reason: string;
      purpose: 'incident_response' | 'customer_support' | 'compliance_audit' | 'security_investigation' | 'data_request' | 'diagnostics' | 'break_glass';
      duration_minutes?: number;
    }) =>
      restClient.post('/v1/kyber/operator/tenant-entry', wrap(unknownSchema), params).then(r => r.data),

    exitTenant: (sessionId: string) =>
      restClient.delete(`/v1/kyber/operator/tenant-entry${buildQS({ session_id: sessionId })}`, wrap(unknownSchema)).then(r => r.data),

    tenantEnvelope: (tenantId: string) =>
      restClient.get(`/v1/kyber/tenants/${encodeURIComponent(tenantId)}/operational-envelope`, wrap(unknownSchema)).then(r => r.data),
  },

  // ── Risk 360 (read-only intelligence projection plane) ──────────────────────
  // Subject kinds served by the risk360 registry row: entity | relationship |
  // cluster | population. Routes are flag-gated server-side
  // (AETHER_RISK360_ENABLED, default OFF) — a 404/503 resolves to `null` (see
  // `planeUnavailableToNull`) so the operator workbench renders its "plane not
  // enabled / not found" empty state. The payload is a bare ProjectionResult
  // model_dump (tolerant of an added {data,status,timestamp} envelope).
  risk360: {
    projection: (subject: { subjectKind: string; subjectId: string }) =>
      restClient.get(
        `/v1/risk360/${encodeURIComponent(subject.subjectKind)}/${encodeURIComponent(subject.subjectId)}`,
        unknownSchema,
      )
        .then(projectionPayload)
        .catch(planeUnavailableToNull),

    health: () =>
      restClient.get('/v1/risk360/health', unknownSchema)
        .then(projectionPayload)
        .catch(planeUnavailableToNull),
  },

  // ── Fraud 360 (read-only domain-synthesis projection plane) ─────────────────
  // Subject kinds served by the fraud360 registry row: entity | relationship |
  // agent. Same flag-gated server-side behavior (AETHER_FRAUD360_ENABLED,
  // default OFF) and bare-ProjectionResult payload as risk360.
  fraud360: {
    projection: (subject: { subjectKind: string; subjectId: string }) =>
      restClient.get(
        `/v1/fraud360/${encodeURIComponent(subject.subjectKind)}/${encodeURIComponent(subject.subjectId)}`,
        unknownSchema,
      )
        .then(projectionPayload)
        .catch(planeUnavailableToNull),

    health: () =>
      restClient.get('/v1/fraud360/health', unknownSchema)
        .then(projectionPayload)
        .catch(planeUnavailableToNull),
  },
};
