import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import type {
  ApplicabilityReport,
  ExplorationCompleteness,
  ExplorationContextV1,
  ExplorationTruth,
} from '@olympuslabs/aether-shared/exploration-contract';
import {
  useExplorationClient,
  useExplorationContext,
  useGraphContext,
  type ExplorationStatus,
} from '@aether/ui/exploration';
import { api } from '@aether-app/lib/api/endpoints';
import { RestClientError } from '@aether-app/lib/api/rest/client';
import type { GraphNode, GraphEdge } from '@aether-app/components/graph/graph-canvas';
import { classifyEdgeType, isShownInLayer, SHOWN_WITH_LAYER } from '@olympuslabs/aether-shared';
import { assertCanonicalTruthState } from '@aether-app/features/profile360';

// ── Types ──────────────────────────────────────────────────────────────────────

export interface GraphCluster {
  id: string;
  label: string;
  nodeIds: string[];
  size: number;
}

export type GraphLayer = 'all' | 'H2H' | 'H2A' | 'A2H' | 'A2A';
export type GraphOverlay = 'none' | 'trust' | 'risk' | 'campaign' | 'economic' | 'fraud';
export type GraphZoomLevel = 'macro' | 'cluster' | 'entity';

// ── Helpers ────────────────────────────────────────────────────────────────────

function asRecord(v: unknown): Record<string, unknown> {
  return v !== null && typeof v === 'object' ? (v as Record<string, unknown>) : {};
}

/**
 * The class a link is drawn with. A cluster link is a calculated group, not
 * contact between people, so it has a class of its own. `null` is unknown.
 */
function linkClass(edgeType: string): string | null {
  return classifyEdgeType(edgeType) ?? (edgeType in SHOWN_WITH_LAYER ? 'GROUP' : null);
}

// ── Mappers ────────────────────────────────────────────────────────────────────

function mapNode(raw: unknown): GraphNode {
  const r = asRecord(raw);
  const props = asRecord(r.properties ?? r.metadata);
  const trustRaw = props.trust_score ?? r.trust_score;
  const riskRaw = props.risk_score ?? r.risk_score;
  const id = String(r.id ?? r.entity_id ?? '');
  return {
    id,
    label: String(r.label ?? r.name ?? r.display_name ?? props.display_name ?? props.server_name ?? props.tool_name ?? id),
    kind: String(r.type ?? r.kind ?? r.entity_type ?? 'unknown'),
    ...(typeof trustRaw === 'number' ? { trustScore: trustRaw } : {}),
    ...(typeof riskRaw === 'number' ? { riskScore: riskRaw } : {}),
    metadata: props,
  };
}

function mapDelegationEdge(raw: unknown, idx: number): GraphEdge | null {
  const r = asRecord(raw);
  const source = String(r.grantor_entity_id ?? r.grantor_id ?? r.source ?? '');
  const target = String(r.grantee_entity_id ?? r.grantee_id ?? r.target ?? '');
  if (!source || !target) return null;
  const edgeType = String(r.relation_type ?? r.type ?? '');
  const layer = linkClass(edgeType);
  if (!layer) {
    console.warn(`[graph] Unknown delegation edge type "${edgeType}" — filtered (fail closed)`);
    return null;
  }
  return {
    id: String(r.id ?? r.delegation_id ?? `del-${idx}`),
    source,
    target,
    relationType: edgeType,
    interactionClass: layer,
    weight: typeof r.weight === 'number' ? r.weight : 1,
    metadata: asRecord(r.properties ?? r.metadata),
  };
}

function mapLinkEdge(raw: unknown, entityId: string, idx: number): GraphEdge | null {
  const r = asRecord(raw);
  const otherId = String(r.entity_id ?? r.linked_entity_id ?? r.target_entity_id ?? '');
  if (!otherId || otherId === entityId) return null;
  const edgeType = String(r.relation_type ?? r.interaction_class ?? r.link_type ?? '');
  const layer = linkClass(edgeType);
  if (!layer) {
    console.warn(`[graph] Unknown link edge type "${edgeType}" — filtered (fail closed)`);
    return null;
  }
  const confidence = typeof r.confidence === 'number' ? r.confidence : 0.5;
  return {
    id: String(r.id ?? r.link_id ?? `link-${entityId}-${idx}`),
    source: entityId,
    target: otherId,
    relationType: edgeType,
    interactionClass: layer,
    weight: typeof r.weight === 'number' ? r.weight : confidence,
    metadata: asRecord(r.properties ?? r.metadata),
  };
}

function mapGraphEdge(raw: unknown, idx: number): GraphEdge | null {
  const r = asRecord(raw);
  const fromId = String(r.from ?? r.from_ ?? r.from_vertex_id ?? '');
  const toId = String(r.to ?? r.to_vertex_id ?? '');
  if (!fromId || !toId) return null;
  const edgeType = String(r.edge_type ?? r.type ?? r.relation_type ?? '');
  // This lineage edge is already emitted by the agent-run projector. Keep its
  // policy evidence visible while the shared relationship taxonomy catches up.
  const layer = linkClass(edgeType) ?? (edgeType === 'EVALUATED_BY_POLICY' ? 'A2A' : null);
  if (!layer) {
    console.warn(`[graph] Unknown graph edge type "${edgeType}" — filtered (fail closed)`);
    return null;
  }
  const confidence = typeof r.confidence === 'number' ? r.confidence : 0.5;
  const metadata = asRecord(r.properties ?? r.metadata);
  // The graph contract carries an edge's validity start beside its
  // properties; keep it so time-aware views can replay the relationship.
  const validFrom = typeof r.validFrom === 'string' ? r.validFrom : null;
  return {
    id: String(r.id ?? r.edge_id ?? `edge-${fromId}-${toId}-${idx}`),
    source: fromId,
    target: toId,
    relationType: edgeType,
    interactionClass: layer,
    weight: typeof r.weight === 'number' ? r.weight : confidence,
    metadata: validFrom && metadata.valid_from === undefined ? { ...metadata, valid_from: validFrom } : metadata,
  };
}

// ── Cluster derivation from entity properties ─────────────────────────────────

function deriveClusters(rawEntities: unknown[]): GraphCluster[] {
  const byCluster = new Map<string, string[]>();
  for (const raw of rawEntities) {
    const r = asRecord(raw);
    const props = asRecord(r.properties ?? r.metadata);
    const clusterId = String(props.cluster_id ?? r.cluster_id ?? '');
    const entityId = String(r.id ?? r.entity_id ?? '');
    if (!clusterId || !entityId) continue;
    if (!byCluster.has(clusterId)) byCluster.set(clusterId, []);
    byCluster.get(clusterId)!.push(entityId);
  }
  return Array.from(byCluster.entries())
    .filter(([, ids]) => ids.length > 1)
    .map(([id, nodeIds]) => ({
      id,
      label: `Cluster ${id.slice(0, 6)}`,
      nodeIds,
      size: nodeIds.length,
    }));
}

// ── BFS shortest path ──────────────────────────────────────────────────────────

export function bfsPath(
  startId: string,
  endId: string,
  edges: GraphEdge[],
): { nodeIds: string[]; edgeIds: string[] } | null {
  if (startId === endId) return { nodeIds: [startId], edgeIds: [] };
  const adj = new Map<string, { neighborId: string; edgeId: string }[]>();
  for (const e of edges) {
    if (!adj.has(e.source)) adj.set(e.source, []);
    if (!adj.has(e.target)) adj.set(e.target, []);
    adj.get(e.source)!.push({ neighborId: e.target, edgeId: e.id });
    adj.get(e.target)!.push({ neighborId: e.source, edgeId: e.id });
  }
  const visited = new Set<string>([startId]);
  const queue: { nodeId: string; pathNodes: string[]; pathEdges: string[] }[] = [
    { nodeId: startId, pathNodes: [startId], pathEdges: [] },
  ];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    for (const { neighborId, edgeId } of adj.get(cur.nodeId) ?? []) {
      if (visited.has(neighborId)) continue;
      const pNodes = [...cur.pathNodes, neighborId];
      const pEdges = [...cur.pathEdges, edgeId];
      if (neighborId === endId) return { nodeIds: pNodes, edgeIds: pEdges };
      visited.add(neighborId);
      queue.push({ nodeId: neighborId, pathNodes: pNodes, pathEdges: pEdges });
    }
  }
  return null;
}

// ── Hook ───────────────────────────────────────────────────────────────────────

const ENTITY_LINK_SAMPLE = 30;

export function useGraphData(options?: { asOf?: string | null; tenantId?: string }) {
  const client = useExplorationClient();
  const mountedContext = useExplorationContext();
  // The graph provider is the host authority for the complete scope. The
  // legacy exploration context only carries tenant + surface, so using it as
  // the request scope would silently drop workspace/environment isolation.
  const graphContext = useGraphContext();
  const [allNodes, setAllNodes] = useState<GraphNode[]>([]);
  const [allEdges, setAllEdges] = useState<GraphEdge[]>([]);
  const [clusters, setClusters] = useState<GraphCluster[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<ExplorationStatus>('loading');
  const [truth, setTruth] = useState<ExplorationTruth | null>(null);
  const [completeness, setCompleteness] = useState<ExplorationCompleteness | null>(null);
  const [applicability, setApplicability] = useState<ApplicabilityReport | null>(null);

  const [activeLayer, setActiveLayer] = useState<GraphLayer>('all');
  const [overlay, setOverlay] = useState<GraphOverlay>('none');
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);

  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision(n => n + 1), []);
  const lastRevision = useRef(0);
  const asOf = options?.asOf ?? null;
  useEffect(() => {
    let cancelled = false;
    if (lastRevision.current === revision) setIsLoading(true);
    lastRevision.current = revision;
    setStatus('loading');
    setError(null);

    async function fetchGraph(): Promise<{ nodes: GraphNode[]; edges: GraphEdge[]; clusters: GraphCluster[] }> {
      const context: ExplorationContextV1 = {
        ...mountedContext,
        scope: {
          // `/v1/explore/query` currently accepts only the tenant and surface
          // coordinates. Keep the complete graph scope above for authority
          // and cache partitioning, but never serialize unsupported
          // workspace/environment fields into this transport request.
          tenant_id: graphContext.scope.tenant_id,
          surface: 'graph',
        },
        temporal: asOf
          ? { ...mountedContext.temporal, mode: 'as_of', as_of: asOf }
          : mountedContext.temporal,
        presentation: { ...mountedContext.presentation, view: 'graph', page_size: 500 },
      };
      const envelope = await client.queryLatest<{ nodes: unknown[]; edges: unknown[] }>(
        { context, limit: 500 },
        { key: `graph:${graphContext.scope.tenant_id}:${graphContext.scope.workspace_id}:${graphContext.scope.environment_id}:${asOf ?? 'live'}` },
      );
      assertCanonicalTruthState(envelope.truth.overall_state);
      const rawEntities = Array.isArray(envelope.data?.nodes) ? envelope.data.nodes : [];
      const nodes = rawEntities.map(mapNode).filter(n => n.id.length > 0);
      const rawEdges = Array.isArray(envelope.data?.edges) ? envelope.data.edges : [];
      const edgeMap = new Map<string, GraphEdge>();
      rawEdges.forEach((raw, index) => {
        const edge = mapGraphEdge(raw, index);
        if (edge && !edgeMap.has(edge.id)) edgeMap.set(edge.id, edge);
      });
      setTruth(envelope.truth);
      setCompleteness(envelope.completeness);
      setApplicability(envelope.applicability);
      return {
        nodes,
        edges: Array.from(edgeMap.values()),
        clusters: deriveClusters(rawEntities),
      };
    }

    fetchGraph()
      .then(({ nodes, edges, clusters }) => {
        if (cancelled) return;
        setAllNodes(nodes);
        setAllEdges(edges);
        setClusters(clusters);
        setIsLoading(false);
        setStatus('ready');
      })
      .catch(err => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Failed to load graph');
        setIsLoading(false);
        setStatus(err instanceof RestClientError && err.status === 404 ? 'not_enabled' : 'error');
        setTruth(null);
        setCompleteness(null);
        setApplicability(null);
      });

    return () => { cancelled = true; };
  }, [asOf, client, graphContext, mountedContext, revision]);

  const nodes = useMemo(() => allNodes, [allNodes]);

  const edges = useMemo(() => {
    if (activeLayer === 'all') return allEdges;
    return allEdges.filter(e => e.interactionClass === activeLayer || isShownInLayer(e.relationType, activeLayer));
  }, [allEdges, activeLayer]);

  const getNeighbors = useCallback((nodeId: string): GraphNode[] => {
    const ids = new Set<string>();
    for (const e of allEdges) {
      if (e.source === nodeId) ids.add(e.target);
      if (e.target === nodeId) ids.add(e.source);
    }
    return allNodes.filter(n => ids.has(n.id));
  }, [allNodes, allEdges]);

  return {
    nodes, edges, clusters, refresh,
    isLoading, error, status, truth, completeness, applicability,
    activeLayer, setActiveLayer,
    overlay, setOverlay,
    selectedNodeId, setSelectedNodeId,
    selectedEdgeId, setSelectedEdgeId,
    getNeighbors,
  };
}

// ── Semantic zoom hook ─────────────────────────────────────────────────────────
//
// Macro level: returns cluster-aggregate nodes (one node per cluster).
// Cluster level: expands a single cluster into its member nodes.
// Entity level: full flat graph (default useGraphData behaviour).
//
// The backend decides what to return based on depth=0 (macro) vs depth=1+.
// This prevents the frontend from rendering millions of raw nodes directly.

interface ZoomState {
  level: GraphZoomLevel;
  expandedClusterId: string | null;
  nodes: GraphNode[];
  edges: GraphEdge[];
  isLoading: boolean;
  error: string | null;
}

export function useGraphZoom(tenantId?: string) {
  const graphContext = useGraphContext();
  const [zoomLevel, setZoomLevel] = useState<GraphZoomLevel>('entity');
  const [expandedClusterId, setExpandedClusterId] = useState<string | null>(null);
  const [zoomNodes, setZoomNodes] = useState<GraphNode[]>([]);
  const [zoomEdges, setZoomEdges] = useState<GraphEdge[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancelRef = useRef<boolean>(false);

  const fetchMacro = useCallback(async () => {
    cancelRef.current = false;
    setIsLoading(true);
    setError(null);
    // This legacy helper predates GraphContext and only has a tenant-only
    // backend contract. Never let its optional argument select another
    // tenant; a mismatch is an explicit blocked state until the API gains a
    // workspace/environment-aware request contract.
    if (tenantId && tenantId !== graphContext.scope.tenant_id) {
      setError('Graph scope does not match the authenticated tenant');
      setIsLoading(false);
      return;
    }
    try {
      // depth=0 is rejected by the backend (min=1). Use depth=1 with cluster node_types
      // so we get only cluster-aggregate vertices without expanding their members.
      const resp = await api.graphIntelligence.query({
        tenant_id: graphContext.scope.tenant_id,
        depth: 1,
        node_types: [
          'IdentityCluster', 'HouseholdCluster', 'OrgCluster', 'DeviceCluster',
          'WalletCluster', 'BehavioralCluster', 'GeographicCluster', 'EconomicSegment',
          'EconomicCluster', 'CampaignCohort', 'JourneyCluster',
          'FraudNetworkCluster', 'RiskCluster', 'DormantCohort',
          'ReactivatedCohort', 'UnresolvedCluster',
        ],
        limit: 500,
      });
      if (cancelRef.current) return;
      const data = asRecord(resp);
      const nodes = (Array.isArray(data.nodes) ? data.nodes : []).map(mapNode).filter(n => n.id.length > 0);
      setZoomNodes(nodes);
      setZoomEdges([]);
      setZoomLevel('macro');
    } catch (err) {
      if (!cancelRef.current) setError(err instanceof Error ? err.message : 'Failed to load macro graph');
    } finally {
      if (!cancelRef.current) setIsLoading(false);
    }
  }, [graphContext.scope.tenant_id, tenantId]);

  const expandCluster = useCallback(async (clusterId: string) => {
    cancelRef.current = false;
    setIsLoading(true);
    setError(null);
    if (tenantId && tenantId !== graphContext.scope.tenant_id) {
      setError('Graph scope does not match the authenticated tenant');
      setIsLoading(false);
      return;
    }
    try {
      const resp = await api.graphIntelligence.query({
        tenant_id: graphContext.scope.tenant_id,
        anchors: [clusterId],
        depth: 1,
        limit: 500,
      });
      if (cancelRef.current) return;
      const data = asRecord(resp);
      const nodes = (Array.isArray(data.nodes) ? data.nodes : []).map(mapNode).filter(n => n.id.length > 0);
      const rawEdges = Array.isArray(data.edges) ? data.edges : [];
      const edgeMap = new Map<string, GraphEdge>();
      rawEdges.forEach((raw, i) => {
        const r = asRecord(raw);
        const edgeType = String(r.type ?? r.edge_type ?? '');
        const layer = linkClass(edgeType);
        if (!layer) return;
        const e: GraphEdge = {
          id: String(r.id ?? `e-${i}`),
          source: String(r.source ?? r.from_vertex_id ?? ''),
          target: String(r.target ?? r.to_vertex_id ?? ''),
          relationType: edgeType,
          interactionClass: layer,
          weight: 1,
          metadata: asRecord(r.properties),
        };
        if (e.source && e.target) edgeMap.set(e.id, e);
      });
      setZoomNodes(nodes);
      setZoomEdges(Array.from(edgeMap.values()));
      setExpandedClusterId(clusterId);
      setZoomLevel('cluster');
    } catch (err) {
      if (!cancelRef.current) setError(err instanceof Error ? err.message : 'Failed to expand cluster');
    } finally {
      if (!cancelRef.current) setIsLoading(false);
    }
  }, [graphContext.scope.tenant_id, tenantId]);

  const resetZoom = useCallback(() => {
    cancelRef.current = true;
    setZoomLevel('entity');
    setExpandedClusterId(null);
    setZoomNodes([]);
    setZoomEdges([]);
    setError(null);
  }, []);

  useEffect(() => {
    return () => { cancelRef.current = true; };
  }, []);

  return {
    zoomLevel, expandedClusterId,
    zoomNodes, zoomEdges,
    isLoading, error,
    fetchMacro, expandCluster, resetZoom,
  };
}
