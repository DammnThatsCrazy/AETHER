import { createStore, useStore } from '@kyber/state';
import type { Entity, Profile360PanelDrillItem, Profile360Graph, Profile360Payload, Profile360State, Profile360Quality, Profile360Consent, Profile360Provenance, TimelineEvent } from '@kyber/types';

const initialState: Profile360State = {
  entities: {},
  payloads: {},
  timelines: {},
  graphs: {},
  drillStack: [],
  highlightedNodeIds: [],
  activeTimelineFilters: [],
  summariesById: {},
  clustersByEntityId: {},
  journeysByEntityId: {},
  campaignsByEntityId: {},
  attributionByEntityId: {},
  walletsByEntityId: {},
  agentsByEntityId: {},
  sessionsByEntityId: {},
  devicesByEntityId: {},
  recommendationsByEntityId: {},
  qualityByEntityId: {},
  consentByEntityId: {},
  provenanceByEntityId: {},
  loadingByKey: {},
  errorsByKey: {},
  staleByKey: {},
};

export const profile360Store = createStore<Profile360State>(initialState);

export function useProfile360Store<S>(selector: (state: Profile360State) => S): S {
  return useStore(profile360Store, selector);
}

export const profile360Actions = {
  upsertPayload(payload: Profile360Payload) {
    profile360Store.setState((state) => ({
      ...state,
      entities: { ...state.entities, [payload.entity.id]: payload.entity },
      payloads: { ...state.payloads, [payload.entity.id]: payload },
      timelines: { ...state.timelines, [payload.entity.id]: payload.timeline },
      graphs: { ...state.graphs, [payload.entity.id]: payload.graph },
    }));
  },
  upsertEntity(entity: Entity) {
    profile360Store.setState((state) => ({ ...state, entities: { ...state.entities, [entity.id]: entity } }));
  },
  upsertGraph(entityId: string, graph: Profile360Graph) {
    profile360Store.setState((state) => ({ ...state, graphs: { ...state.graphs, [entityId]: graph } }));
  },
  pushDrill(item: Omit<Profile360PanelDrillItem, 'depth' | 'openedAt'>) {
    profile360Store.setState((state) => ({
      ...state,
      drillStack: [
        ...state.drillStack,
        { ...item, depth: state.drillStack.length, openedAt: new Date().toISOString() },
      ],
    }));
  },
  popDrill(depth?: number) {
    profile360Store.setState((state) => ({
      ...state,
      drillStack: depth === undefined ? state.drillStack.slice(0, -1) : state.drillStack.slice(0, depth + 1),
    }));
  },
  clearDrill() {
    profile360Store.setState((state) => ({ ...state, drillStack: [] }));
  },
  highlightNodes(nodeIds: readonly string[]) {
    profile360Store.setState((state) => ({ ...state, highlightedNodeIds: nodeIds }));
  },
  setTimelineFilters(filters: readonly string[]) {
    profile360Store.setState((state) => ({ ...state, activeTimelineFilters: filters }));
  },
  upsertDimension(entityId: string, dimension: string, data: unknown) {
    const key = `${dimension}ByEntityId` as keyof typeof initialState;
    profile360Store.setState((state) => ({
      ...state,
      [key]: { ...(state[key] as Record<string, unknown>), [entityId]: data },
    }));
  },
  upsertQuality(entityId: string, quality: Profile360Quality) {
    profile360Store.setState((state) => ({
      ...state,
      qualityByEntityId: { ...state.qualityByEntityId, [entityId]: quality },
    }));
  },
  upsertConsent(entityId: string, consent: Profile360Consent) {
    profile360Store.setState((state) => ({
      ...state,
      consentByEntityId: { ...state.consentByEntityId, [entityId]: consent },
    }));
  },
  upsertProvenance(entityId: string, provenance: Profile360Provenance) {
    profile360Store.setState((state) => ({
      ...state,
      provenanceByEntityId: { ...state.provenanceByEntityId, [entityId]: provenance },
    }));
  },
  setLoading(key: string, loading: boolean) {
    profile360Store.setState((state) => ({
      ...state,
      loadingByKey: { ...state.loadingByKey, [key]: loading },
    }));
  },
  setError(key: string, error: string | null) {
    profile360Store.setState((state) => ({
      ...state,
      errorsByKey: { ...state.errorsByKey, [key]: error },
    }));
  },
  markStale(key: string) {
    profile360Store.setState((state) => ({
      ...state,
      staleByKey: { ...state.staleByKey, [key]: true },
    }));
  },
  clearStale(key: string) {
    profile360Store.setState((state) => ({
      ...state,
      staleByKey: { ...state.staleByKey, [key]: false },
    }));
  },
  resetDrillStack() {
    profile360Store.setState((state) => ({ ...state, drillStack: [] }));
  },
};

export function toTimelineEvent(input: unknown, fallbackId: string): TimelineEvent {
  const value = (input && typeof input === 'object' ? input : {}) as Record<string, unknown>;
  const timestamp = value.timestamp ?? value.created_at;
  if (typeof timestamp !== 'string' || !timestamp) {
    throw new Error('Profile timeline event is missing its backend observation timestamp');
  }
  return {
    id: String(value.id ?? fallbackId),
    timestamp,
    type: String(value.type ?? value.event_type ?? 'event'),
    title: String(value.title ?? value.event_type ?? value.type ?? 'Profile event'),
    description: String(value.description ?? value.summary ?? ''),
    severity: (value.severity === 'P0' || value.severity === 'P1' || value.severity === 'P2' || value.severity === 'P3' || value.severity === 'info') ? value.severity : 'info',
    controller: value.controller ? String(value.controller) : undefined,
    traceId: value.trace_id || value.traceId ? String(value.trace_id ?? value.traceId) : undefined,
    metadata: (value.metadata ?? value.properties ?? {}) as Record<string, unknown>,
  };
}
