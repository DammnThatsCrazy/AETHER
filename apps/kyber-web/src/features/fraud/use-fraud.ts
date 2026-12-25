import { useQuery, useMutation } from '@aether/ui';
import { api } from '@kyber/lib/api/endpoints';

const STALE = 60_000;

export function useFraudStats() {
  return useQuery({
    key: 'fraud:stats',
    fetcher: () => api.fraud.stats(),
    staleTime: STALE,
  });
}

export function useFraudConfig() {
  return useQuery({
    key: 'fraud:config',
    fetcher: () => api.fraud.getConfig(),
    staleTime: STALE,
  });
}

export function useEvaluateFraud() {
  return useMutation({
    mutationFn: ({ event, context }: { event: Record<string, unknown>; context?: Record<string, unknown> }) =>
      api.fraud.evaluate(event, context),
  });
}

export function useEvaluateFraudBatch() {
  return useMutation({
    mutationFn: (events: unknown[]) => api.fraud.evaluateBatch(events),
  });
}

export function useUpdateFraudConfig() {
  return useMutation({
    mutationFn: (config: Record<string, unknown>) => api.fraud.updateConfig(config),
  });
}

// ── Fraud networks and fund traces: each belongs to one tenant, and nothing is
// asked for until one is chosen. ─────────────────────────────────────────────

export function useFraudNetworks(tenantId: string | null, params?: { status?: string; limit?: number }) {
  return useQuery({
    key: `fraud-networks:${tenantId}:${JSON.stringify(params)}`,
    fetcher: () => api.fraudNetworks.list(tenantId ?? '', params),
    staleTime: STALE,
    enabled: Boolean(tenantId),
  });
}

export function useFraudNetworkDetail(tenantId: string | null, networkId: string) {
  return useQuery({
    key: `fraud-network:${tenantId}:${networkId}`,
    fetcher: () => api.fraudNetworks.get(tenantId ?? '', networkId),
    staleTime: STALE,
    enabled: Boolean(tenantId && networkId),
  });
}

export function useFraudNetworkGraph(tenantId: string | null, networkId: string) {
  return useQuery({
    key: `fraud-network-graph:${tenantId}:${networkId}`,
    fetcher: () => api.fraudNetworks.graph(tenantId ?? '', networkId),
    staleTime: STALE,
    enabled: Boolean(tenantId && networkId),
  });
}

export function useFraudNetworkMembers(tenantId: string | null, networkId: string) {
  return useQuery({
    key: `fraud-network-members:${tenantId}:${networkId}`,
    fetcher: () => api.fraudNetworks.members(tenantId ?? '', networkId),
    staleTime: STALE,
    enabled: Boolean(tenantId && networkId),
  });
}

export function useFraudNetworkEvidence(tenantId: string | null, networkId: string) {
  return useQuery({
    key: `fraud-network-evidence:${tenantId}:${networkId}`,
    fetcher: () => api.fraudNetworks.evidence(tenantId ?? '', networkId),
    staleTime: STALE,
    enabled: Boolean(tenantId && networkId),
  });
}

export function useBuildFraudNetwork(tenantId: string) {
  return useMutation({
    mutationFn: (body: Parameters<typeof api.fraudNetworks.build>[1]) => api.fraudNetworks.build(tenantId, body),
  });
}

export function useFlowTraces(tenantId: string | null, params?: { limit?: number }) {
  return useQuery({
    key: `flow-traces:${tenantId}:${JSON.stringify(params)}`,
    fetcher: () => api.flowTrace.list(tenantId ?? '', params),
    staleTime: STALE,
    enabled: Boolean(tenantId),
  });
}

export function useFlowTraceDetail(tenantId: string | null, traceId: string) {
  return useQuery({
    key: `flow-trace:${tenantId}:${traceId}`,
    fetcher: () => api.flowTrace.get(tenantId ?? '', traceId),
    staleTime: STALE,
    enabled: Boolean(tenantId && traceId),
  });
}

export function useFlowTracePaths(tenantId: string | null, traceId: string) {
  return useQuery({
    key: `flow-trace-paths:${tenantId}:${traceId}`,
    fetcher: () => api.flowTrace.paths(tenantId ?? '', traceId),
    staleTime: STALE,
    enabled: Boolean(tenantId && traceId),
  });
}

export function useFlowTraceEvidence(tenantId: string | null, traceId: string) {
  return useQuery({
    key: `flow-trace-evidence:${tenantId}:${traceId}`,
    fetcher: () => api.flowTrace.evidence(tenantId ?? '', traceId),
    staleTime: STALE,
    enabled: Boolean(tenantId && traceId),
  });
}

export function useCreateFlowTrace(tenantId: string) {
  return useMutation({
    mutationFn: (body: Parameters<typeof api.flowTrace.create>[1]) => api.flowTrace.create(tenantId, body),
  });
}

// ── Journey risk hooks (wired to durable decision APIs) ──────────────────────

export function useJourneyRisk(journeyId: string) {
  return useQuery({
    key: `journey-risk:${journeyId}`,
    fetcher: () => api.journeysMeasurement.risk(journeyId),
    staleTime: STALE,
    enabled: Boolean(journeyId),
  });
}

export function useJourneyFraudDecisions(journeyId: string, params?: { limit?: number }) {
  return useQuery({
    key: `journey-fraud-decisions:${journeyId}:${JSON.stringify(params)}`,
    fetcher: () => api.journeysMeasurement.journeyFraudDecisions(journeyId, params),
    staleTime: STALE,
    enabled: Boolean(journeyId),
  });
}

export function useJourneyFraudNetworks(journeyId: string) {
  return useQuery({
    key: `journey-fraud-networks:${journeyId}`,
    fetcher: () => api.journeysMeasurement.journeyFraudNetworks(journeyId),
    staleTime: STALE,
    enabled: Boolean(journeyId),
  });
}

export function useJourneyRiskExplain(journeyId: string) {
  return useQuery({
    key: `journey-risk-explain:${journeyId}`,
    fetcher: () => api.journeysMeasurement.riskExplain(journeyId),
    staleTime: STALE,
    enabled: Boolean(journeyId),
  });
}

export function useRecalculateJourneyRisk() {
  return useMutation({
    mutationFn: (journeyId: string) => api.journeysMeasurement.recalculateRisk(journeyId),
  });
}

// ── Fraud decision CRUD hooks ─────────────────────────────────────────────────

export function useFraudDecisions(params?: { risk_tier?: string; decision?: string; review_state?: string; limit?: number }) {
  return useQuery({
    key: `fraud-decisions:${JSON.stringify(params)}`,
    fetcher: () => api.fraudDecisions.list(params),
    staleTime: STALE,
  });
}

export function useFraudDecision(decisionId: string) {
  return useQuery({
    key: `fraud-decision:${decisionId}`,
    fetcher: () => api.fraudDecisions.get(decisionId),
    staleTime: STALE,
    enabled: Boolean(decisionId),
  });
}

export function useReviewFraudDecision() {
  return useMutation({
    mutationFn: ({ id, review_state, reviewed_by }: { id: string; review_state: string; reviewed_by: string }) =>
      api.fraudDecisions.review(id, { review_state, reviewed_by }),
  });
}

export function useSuppressFraudDecision() {
  return useMutation({
    mutationFn: ({ id, reviewed_by, suppression_reason }: { id: string; reviewed_by: string; suppression_reason: string }) =>
      api.fraudDecisions.suppress(id, { reviewed_by, suppression_reason }),
  });
}
