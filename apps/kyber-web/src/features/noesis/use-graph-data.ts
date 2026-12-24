import { useCallback, useEffect, useRef, useState } from 'react';
import type { GraphNode, GraphEdge, GraphLayer, GraphOverlay, EntityType } from '@kyber/types';
import { api, type GraphVertex } from '@kyber/lib/api/endpoints';

const TYPES: Record<string, EntityType> = {
  User: 'customer', Wallet: 'wallet', Agent: 'agent', Protocol: 'protocol', Contract: 'contract',
};

function mapVertex({ vertex_id, vertex_type, properties = {} }: GraphVertex): GraphNode {
  const kind = vertex_type ?? '';
  const name = properties.name ?? properties.display_name ?? properties.label;
  const score = (key: string) => {
    const value = properties[key];
    return typeof value === 'number' ? value : undefined;
  };
  return {
    id: vertex_id,
    type: TYPES[kind] ?? (kind.endsWith('Cluster') ? 'cluster' : 'external'),
    label: typeof name === 'string' && name ? name : vertex_id,
    trustScore: score('trust_score'),
    riskScore: score('risk_score'),
    anomalyScore: score('anomaly_score'),
    metadata: { ...properties, kind },
  };
}

const added = <T extends { id: string }>(have: T[], more: T[]): T[] => {
  const ids = new Set(have.map(item => item.id));
  const news = more.filter(item => !ids.has(item.id));
  return news.length === 0 ? have : [...have, ...news];
};

/**
 * One tenant's graph. The server lists its nodes in one answer and its links
 * one node at a time, so links arrive as nodes are chosen (`loadLinks`).
 */
export function useGraphData(tenantId: string | null) {
  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [shownFirst, setShownFirst] = useState<number | null>(null);
  const [linksNotice, setLinksNotice] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeLayer, setActiveLayer] = useState<GraphLayer>('all');
  const [activeOverlay, setActiveOverlay] = useState<GraphOverlay>('none');
  const [visibleTypes, setVisibleTypes] = useState<EntityType[]>(['customer', 'wallet', 'agent', 'protocol', 'contract', 'cluster']);
  const asked = useRef(new Set<string>());

  useEffect(() => {
    if (tenantId === null) return;
    let active = true;
    api.tenantGraph.vertices(tenantId)
      .then(({ vertices, truncated }) => {
        if (!active) return;
        setNodes(have => added(vertices.map(mapVertex), have));
        setShownFirst(truncated ? vertices.length : null);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load graph data');
      })
      .finally(() => { if (active) setIsLoading(false); });
    return () => { active = false; };
  }, [tenantId]);

  const loadLinks = useCallback(async (id: string) => {
    if (tenantId === null || asked.current.has(id)) return;
    asked.current.add(id);
    try {
      const { found, anchor, neighbors = [], truncated } = await api.tenantGraph.around(tenantId, id);
      if (!found || !anchor) {
        setLinksNotice(`${id} is not in this tenant’s graph.`);
        return;
      }
      setNodes(have => added(have, [anchor, ...neighbors].map(mapVertex)));
      setEdges(have => {
        const joined = new Set(have.flatMap(e => [`${e.source}|${e.target}`, `${e.target}|${e.source}`]));
        // The answer says that two nodes are linked, not how or which way.
        return added(have, neighbors.filter(n => !joined.has(`${id}|${n.vertex_id}`)).map(n => ({
          id: `${id}|${n.vertex_id}`, source: id, target: n.vertex_id, type: 'linked', undirected: true as const, metadata: {},
        })));
      });
      setLinksNotice(truncated ? `${id} has more links than are shown.` : null);
    } catch (err) {
      asked.current.delete(id);
      setLinksNotice(`The links of ${id} could not be read: ${err instanceof Error ? err.message : 'request failed'}`);
    }
  }, [tenantId]);

  const shown = nodes.filter(n => n.type === 'external' || visibleTypes.includes(n.type));
  const ids = new Set(shown.map(n => n.id));

  return {
    nodes: shown,
    edges: edges.filter(e => ids.has(e.source) && ids.has(e.target)),
    shownFirst,
    linksNotice,
    loadLinks,
    isLoading,
    error,
    activeLayer,
    setActiveLayer,
    activeOverlay,
    setActiveOverlay,
    visibleTypes,
    setVisibleTypes,
  };
}
