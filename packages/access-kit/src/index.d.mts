export type AccessOperationId =
  | 'account.context'
  | 'entities.list'
  | 'entities.get'
  | 'entities.neighborhood'
  | 'agent_access.observed.list'
  | 'agent_access.observed.overview'
  | 'agent_access.observed.get'
  | 'agents.behavior'
  | 'agents.decision'
  | 'agents.choices'
  | 'agents.work'
  | 'experience360.frame.get'
  | 'profile360.get'
  | 'profile360.slot.get'
  | 'profile360.evidence.get'
  | 'profile360.search'
  | 'records.entity.get'
  | 'records.relationship.get'
  | 'governed.sources'
  | 'governed.connection'
  | 'governed.coverage'
  | 'governed.lineage'
  | 'governed.graph_changes'
  | 'attribution.timeline'
  | 'attribution.task_chain'
  | 'attribution.findings'
  | 'attribution.finding'
  | 'origins.explain'
  | 'origins.coverage'
  | 'communications.observations'
  | 'communications.observation'
  | 'communications.message'
  | 'communications.contacts'
  | 'communications.run'
  | 'communications.analysis'
  | 'communications.interpretations'
  | 'usage.summary'
  | 'ads.sources'
  | 'campaigns.list'
  | 'campaigns.show'
  | 'visibility.overview'
  | 'visibility.gaps'
  | 'executions.explain'
  | 'devices.list';

/** Exactly one identifier; it is sent in the request body, never the URL. */
export type Profile360Identifier =
  | { email: string } | { wallet: string } | { device: string }
  | { session: string } | { social: string } | { customer: string };

export interface Profile360ReadOptions {
  /** Defaults to 'entity'. */
  subject_kind?: 'profile' | 'entity' | 'agent' | 'anonymous_subject' | 'account_member' | 'cluster';
  /** RFC 3339 point in time; freshness is evaluated only for current reads. */
  as_of?: string;
}

export type AccessServerPermission = 'read' | 'agent:manage' | 'agent_behavior' | 'campaign:read' | 'analytics';

export interface AccessOperation {
  id: AccessOperationId;
  description: string;
  operation: 'query';
  required_server_permission: AccessServerPermission;
  api: string;
  owner: string;
  cli: string;
  mcp: string | null;
  /** False when a delegated OAuth caller is never offered this operation. */
  delegated: boolean;
  mcp_invoke: 'access_invoke_read';
  authorization: 'server_decides_per_request';
}

export interface AccessFindResult {
  id: AccessOperationId;
  score: number;
  description: string;
  required_server_permission: AccessServerPermission;
  cli: string;
  mcp: string | null;
  mcp_invoke: 'access_invoke_read';
  input_schema: Record<string, unknown>;
}

export interface AccessResult<T = Record<string, unknown>> {
  data: T;
  request_id: string;
  api_request_id?: string;
  interaction: Record<string, unknown>;
}

/** Surfaces the Access Kit exposes; others are catalogued but not yet audited for this adapter. */
export type Experience360SurfaceId = 'profile360';

/** Bounded input. There is no tenant, actor, policy, query, or paging field by design. */
export interface Experience360FrameInput {
  surface: Experience360SurfaceId;
  subject: { kind: string; id: string };
  /** 1-32 unique slot IDs from the chosen surface; omit for the server default. */
  requested_slots?: string[];
  /** RFC 3339 timestamp with a timezone; the server decides whether it is honored. */
  as_of?: string;
  include_evidence?: boolean;
}

/**
 * The server's frame, returned unmodified. Slot `state`, `evidenceRefs`,
 * `limitations`, `policyDisposition`, and frame `state`/`degradation` keep the
 * server's vocabulary; partial, unknown, and degraded are not promoted.
 */
export interface Experience360Frame {
  surfaceId: Experience360SurfaceId;
  subject: { kind: string; id: string };
  state: string;
  slots: Array<Record<string, unknown> & { id: string; state: string }>;
  [key: string]: unknown;
}

export interface AccessClientOptions {
  apiUrl?: string;
  apiKey?: string;
  sessionToken?: string;
}

export interface ContinuationCreateInput {
  title: string;
  entityId: string;
  idempotencyKey: string;
}

export interface ContinuationHandle {
  continuation_id: string;
  title: string;
  title_truncated: boolean;
  entity_ids: string[];
  references_truncated: boolean;
  state_revision: number;
  updated_at: string | null;
}

export interface ContinuationCreateHandle extends ContinuationHandle {
  replayed: boolean;
}

export interface AccessClient {
  operations: {
    list(): AccessOperation[];
    show(id: string): AccessOperation | null;
    invoke(id: AccessOperationId, input?: Record<string, unknown>): Promise<AccessResult>;
  };
  account: { context(): Promise<AccessResult> };
  entities: {
    list(input?: { entity_type?: string; limit?: number; offset?: number }): Promise<AccessResult>;
    get(entityId: string): Promise<AccessResult>;
    neighborhood(entityId: string, input?: { limit?: number }): Promise<AccessResult>;
  };
  observedAccess: {
    list(input?: Record<string, unknown>): Promise<AccessResult>;
    overview(): Promise<AccessResult>;
    get(capabilityId: string): Promise<AccessResult>;
  };
  agents: {
    /** Agent360 behavior read model. The API requires agent:manage. */
    behavior(agentRef: string): Promise<AccessResult>;
    /** One reconstructed decision. The API requires agent:manage. */
    decision(agentRef: string, decisionId: string): Promise<AccessResult>;
    /** One pattern across the workspace's own agents; `option` applies to `selection` only, `agent` also to `assignments`, `used` to `dependencies`, and `after` is the `next` of an `assignments` page. The API requires agent:manage. */
    choices(
      about: 'selection' | 'instructions' | 'corrections' | 'dependencies' | 'commitments' | 'assignments',
      input?: { option?: string; agent?: string; used?: string; after?: string; from?: string; to?: string },
    ): Promise<AccessResult>;
    /** The agent runs behind one exact reference; `version` narrows a model only. The API requires agent:manage. */
    work(
      by: 'run' | 'task' | 'action' | 'event' | 'object' | 'payment' | 'agent' | 'model' | 'person',
      ref: string,
      input?: { version?: string; before?: string },
    ): Promise<AccessResult>;
  };
  usage: { summary(): Promise<AccessResult> };
  experience360: {
    /** POST /v1/experience360/frames, a bounded read. Single attempt, no retry. */
    frame(input: Experience360FrameInput): Promise<AccessResult<Experience360Frame>>;
  };
  profile360: {
    /** POST /v1/profile/resolve: one identifier to the canonical entity ID. */
    search(identifier: Profile360Identifier): Promise<AccessResult<{ entity_id: string; subject: { kind: 'entity'; id: string } }>>;
    /** Full Profile360 frame; evidence is included unless include_evidence is false. */
    get(entityId: string, input?: Profile360ReadOptions & { include_evidence?: boolean }): Promise<AccessResult<Experience360Frame>>;
    /** Up to 8 named slots with evidence. */
    slots(entityId: string, slots: string[], input?: Profile360ReadOptions): Promise<AccessResult<Experience360Frame>>;
    /** Evidence, provenance, freshness and reason codes per slot; slot content omitted. */
    evidence(entityId: string, input?: Profile360ReadOptions & { slots?: string[] }): Promise<AccessResult>;
  };
  governed: {
    /** GET /v1/governed-reads/sources: every SDK app and provider connection with its state. */
    sources(): Promise<AccessResult>;
    /** GET /v1/governed-reads/sources/{id}: one connection and its health (no credentials). */
    connection(connectionId: string): Promise<AccessResult>;
    /** GET /v1/governed-reads/coverage: missing required slots and unmeasured authorities per surface. */
    coverage(): Promise<AccessResult>;
    /** GET /v1/governed-reads/lineage/agents/{id}: ancestors and direct children from the lineage fold. */
    lineage(agentId: string): Promise<AccessResult>;
    /** GET /v1/governed-reads/graph/changes: ledger rows for one subject, structure only. */
    graphChanges(subjectId: string, input?: { since_offset?: number; limit?: number }): Promise<AccessResult>;
  };
  attribution: {
    /** GET /v1/observability/agent/correlation/timeline: a person's (or one agent's) proven links, candidates and gaps. */
    timeline(input: { principal_entity_id?: string; agent_entity_id?: string }): Promise<AccessResult>;
    /** GET /v1/observability/agent/correlation/tasks/{task_ref}/chain: one task's evidence-graded chain. */
    taskChain(taskRef: string): Promise<AccessResult>;
    /** GET /v1/observability/agent/correlation/findings: suspicious-activity findings (evidence, never a verdict). */
    findings(input?: { principal_entity_id?: string }): Promise<AccessResult>;
    /** GET /v1/observability/agent/correlation/findings/{finding_id}: one finding with any reviewer conclusions. */
    finding(findingId: string): Promise<AccessResult>;
  };
  /** Workstream B origin attribution reads. Every field carries its own evidence state. */
  origins: {
    /** GET /v1/observability/agent/origins/requests/{request_ref}/explain: one request's graded origin chain and its gaps. */
    explain(requestRef: string): Promise<AccessResult>;
    /** GET /v1/observability/agent/origins/coverage: per-hop evidence-state counts for a window of at most 31 days. */
    coverage(input?: { from?: string; to?: string }): Promise<AccessResult>;
  };
  /** Workstream E runtime reads. Every field is graded observed, declared or unavailable. */
  executions: {
    /** GET /v1/executions/{action_id}/explain?run=: one action's attempts, roles, grant, cost and gaps. */
    explain(actionId: string, options: { run: string }): Promise<AccessResult>;
  };
  devices: {
    /** GET /v1/devices: the caller's own installations with evidence and coverage (default: last seven days). */
    list(input?: { start?: string; end?: string; cursor?: string; limit?: number }): Promise<AccessResult>;
  };
  /** WO-15 agent ↔ agent communication metadata reads. None returns a message body. */
  communications: {
    /** GET /v1/agent-communications/observations: observed messages by run, sender, channel or transport. */
    list(input?: { run_id?: string; sender?: string; channel?: string; transport?: string; limit?: number; offset?: number }): Promise<AccessResult>;
    /** GET /v1/agent-communications/observations/{observation_id}: one message's metadata record. */
    get(observationId: string): Promise<AccessResult>;
    /** GET /v1/agent-communications/observations/{observation_id}/detail: the Communication 360 message view. */
    message(observationId: string): Promise<AccessResult>;
    /** GET /v1/agent-communications/agents/{agent_entity_id}/contacts: the Agent 360 communication view. */
    contacts(agentEntityId: string, input?: { limit?: number }): Promise<AccessResult>;
    /** GET /v1/agent-communications/runs/{run_id}: the Execution 360 communication view. */
    run(runId: string, input?: { limit?: number }): Promise<AccessResult>;
    /** GET /v1/agent-communications/analysis: the latest structural analysis. */
    analysis(): Promise<AccessResult>;
    /** GET /v1/agent-communications/interpretations: interpretations with review state. */
    interpretations(input?: { method?: string; review_state?: string; limit?: number }): Promise<AccessResult>;
  };
  records: {
    /** GET /v1/profile/{entity_id}/record: the Entity (or Agent) Record. */
    entity(entityId: string, input?: { subject_kind?: 'entity' | 'agent' }): Promise<AccessResult>;
    /** GET /v1/relationships/{source}/{target}/record: the Relationship Record of a directed pair. */
    relationship(sourceEntityId: string, targetEntityId: string): Promise<AccessResult>;
  };
  continuations: {
    /** A governed resource write. The API requires write permission and an idempotency key. */
    create(input: ContinuationCreateInput): Promise<AccessResult<ContinuationCreateHandle>>;
    /** Read back a continuation owned by the authenticated principal. */
    get(continuationId: string): Promise<AccessResult<ContinuationHandle>>;
  };
}

export function createAccessClient(options?: AccessClientOptions): AccessClient;
export function listAccessOperations(): AccessOperation[];
export function getAccessOperation(id: string): AccessOperation | null;
/** Rank the operations this caller is offered against a 2-200 character query (local; no API call). */
export function findAccessOperations(
  input: { query: string; limit?: number },
  env?: Record<string, string | undefined>,
): { query: string; results: AccessFindResult[] };
export interface AccessDiagnosis {
  outcome: 'clean' | 'attention' | 'error';
  checks: Array<{
    operation_id: 'governed.sources' | 'governed.coverage';
    request_id: string | null;
    generated_at: string | null;
    state: string;
    counts: Record<string, number> | null;
    status?: number;
    code?: string;
  }>;
  /** e.g. sources_not_healthy:2, coverage_surfaces:1, tenant_mismatch, read_failed:governed.sources */
  findings: string[];
  /** Operation IDs to call next for detail. */
  follow_up: string[];
}
/** Run the governed source-health and coverage reads and reduce them to an outcome; no IDs are returned. */
export function diagnoseAccess(env?: Record<string, string | undefined>): Promise<AccessDiagnosis>;
/** Strict exit code for an outcome: clean 0, attention 2, error 1. */
export function strictExitCode(outcome: AccessDiagnosis['outcome']): 0 | 1 | 2;
/** Mask an ad account ID to its last four characters (`••••1234`); four or fewer are fully masked. */
export function maskAccount(value: string | number | null | undefined): string | null;
export interface AdSourcesView {
  items: Array<{
    family: string;
    account: string | null;
    account_masked: true;
    state: string | null;
    enabled: boolean;
    health_status: string | null;
    last_sync_at: string | null;
    last_success_at: string | null;
    next_sync_at: string | null;
    error_count: number;
  }>;
  counts: { total: number; active: number; disabled: number; ad_families: number };
  ad_families: string[];
  source_status: string | null;
  degraded: boolean;
}
export function projectAdSources(data: Record<string, unknown>): AdSourcesView;
/** Group the stored AI visibility overview by evidence kind and label each basis. */
export function projectVisibilityOverview(data: Record<string, unknown>): {
  synthetic_probes: Record<'question_sets' | 'claims' | 'sources_cited' | 'agents', { state: string; data: unknown }>;
  first_party_referrals: { state: string; data: unknown };
  site_checks: { state: string; data: unknown };
  gaps: { state: string; data: unknown };
  basis: Record<'synthetic_probes' | 'first_party_referrals' | 'site_checks' | 'gaps', string>;
};
/** The Campaign 360 slots `campaigns.show` offers. */
export const CAMPAIGN360_OFFERED_SLOTS: readonly ['campaign_identity', 'source_classification', 'signal_sources'];
/** One page (at most 50) of the operations this caller is offered; the cursor is bound to that list. */
export function pageOfferedOperations(
  input?: { limit?: number; cursor?: string },
  env?: Record<string, string | undefined>,
): { operations: AccessOperation[]; next_cursor: string | null };
