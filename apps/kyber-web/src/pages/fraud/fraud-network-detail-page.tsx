import { useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  Badge, Card, CardContent,
  DataTable, EmptyState, ErrorState, LoadingState, Tabs, TabsContent, TabsList, TabsTrigger,
} from '@aether/ui';
import { PermissionGate } from '@kyber/features/permissions';
import type { EntityType, GraphNode, GraphEdge } from '@kyber/types';
import {
  useFraudNetworkDetail,
  useFraudNetworkGraph,
  useFraudNetworkMembers,
  useFraudNetworkEvidence,
} from '@kyber/features/fraud/use-fraud';
import { GraphCanvas } from '@kyber/components/graph/graph-canvas';
import { EntityNodeDrawer } from '@kyber/components/fraud/entity-node-drawer';
import { EdgeDrawer } from '@kyber/components/fraud/edge-drawer';
import { FraudEvidenceTray } from '@kyber/components/fraud/fraud-evidence-tray';
import { ForTenant } from '@kyber/components/fraud/for-tenant';
import { CaseAttachmentPanel } from '@kyber/components/fraud/case-attachment-panel';

function fmt(v: unknown, fallback = '—'): string {
  if (v === null || v === undefined || v === '') return fallback;
  return String(v);
}

function asRec(v: unknown): Record<string, unknown> {
  return v !== null && typeof v === 'object' ? (v as Record<string, unknown>) : {};
}

function riskVariant(score: unknown): 'default' | 'warning' | 'danger' {
  const n = Number(score ?? 0);
  if (n >= 75) return 'danger';
  if (n >= 45) return 'warning';
  return 'default';
}

type MemberRow = Record<string, unknown>;

const memberColumns = [
  { key: 'entity_id', header: 'Entity ID', render: (r: MemberRow) => fmt(r.entity_id) },
  { key: 'role', header: 'Role', render: (r: MemberRow) => <Badge variant="default">{fmt(r.role)}</Badge> },
  {
    key: 'risk_score',
    header: 'Risk',
    render: (r: MemberRow) => (
      <Badge variant={riskVariant(r.risk_score)}>
        {r.risk_score !== undefined ? Number(r.risk_score).toFixed(1) : '—'}
      </Badge>
    ),
  },
];

/** The API's names for a member, in the graph drawing's own. */
const NODE_TYPES: Record<string, EntityType> = { user: 'human', agent: 'agent', wallet: 'wallet', device: 'device', contract: 'contract' };
const toNode = (n: MemberRow): GraphNode => ({
  id: fmt(n.id), label: fmt(n.label), type: NODE_TYPES[String(n.entity_type)] ?? 'external',
  riskScore: typeof n.risk_score === 'number' ? n.risk_score : undefined, metadata: asRec(n.metadata),
});
const toEdge = (e: MemberRow): GraphEdge => ({
  id: fmt(e.id), source: fmt(e.source), target: fmt(e.target), type: fmt(e.edge_type),
  weight: Number(e.transfer_count ?? 0), metadata: asRec(e.metadata),
});
const rows = (v: unknown) => (Array.isArray(v) ? v as MemberRow[] : []);

export function FraudNetworkDetailPage() {
  return <ForTenant>{tenantId => <FraudNetworkDetail tenantId={tenantId} />}</ForTenant>;
}

function FraudNetworkDetail({ tenantId }: { readonly tenantId: string }) {
  const { networkId = '' } = useParams<{ networkId: string }>();
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [overlay] = useState<'trust' | 'risk' | 'anomaly' | 'none'>('none');

  const { data: network, isLoading, error } = useFraudNetworkDetail(tenantId, networkId);
  const { data: graphData } = useFraudNetworkGraph(tenantId, networkId);
  const { data: membersData } = useFraudNetworkMembers(tenantId, networkId);
  const { data: evidenceData } = useFraudNetworkEvidence(tenantId, networkId);

  const net = asRec(network);
  const members = rows(membersData);
  const { nodes, edges } = useMemo(
    () => ({ nodes: rows(asRec(graphData).nodes).map(toNode), edges: rows(asRec(graphData).edges).map(toEdge) }),
    [graphData],
  );

  if (isLoading) return <LoadingState lines={6} className="p-8" />;
  if (error) return <ErrorState title="Could not load this network" message={error} />;
  if (!network) return (
    <EmptyState title="Network not found" description={`No network with id ${networkId}`} />
  );

  return (
    <PermissionGate>
      <div className="flex flex-col gap-4 p-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold text-text-primary">
              {fmt(net.label) !== '—' ? fmt(net.label) : fmt(net.network_type)}
            </h1>
            <p className="text-xs text-text-muted mt-0.5 font-mono">{networkId}</p>
          </div>
          <div className="flex gap-2 items-center">
            <Badge variant={riskVariant(net.risk_score)}>
              Risk {net.risk_score !== undefined ? Number(net.risk_score).toFixed(1) : '—'}
            </Badge>
            <Badge variant="default">{fmt(net.status)}</Badge>
          </div>
        </div>

        <Tabs defaultValue="graph">
          <TabsList>
            <TabsTrigger value="graph">Graph</TabsTrigger>
            <TabsTrigger value="members">Members</TabsTrigger>
            <TabsTrigger value="evidence">Evidence</TabsTrigger>
            <TabsTrigger value="case">Case</TabsTrigger>
          </TabsList>

          <TabsContent value="graph">
            <Card>
              <CardContent className="p-0 h-[520px]">
                <GraphCanvas
                  nodes={nodes}
                  edges={edges}
                  overlay={overlay}
                  onSelectNode={(node) => { setSelectedNodeId(node?.id ?? null); setSelectedEdgeId(null); }}
                  onSelectEdge={(edge) => { setSelectedEdgeId(edge?.id ?? null); setSelectedNodeId(null); }}
                />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="members">
            {members.length === 0 ? (
              <EmptyState title="No members" description="No member data available." />
            ) : (
              <DataTable columns={memberColumns} data={members} keyExtractor={(row) => fmt(row.entity_id ?? row.id)} />
            )}
          </TabsContent>

          <TabsContent value="evidence">
            <FraudEvidenceTray evidenceData={evidenceData} />
          </TabsContent>

          <TabsContent value="case">
            <CaseAttachmentPanel networkId={networkId} tenantId={tenantId} />
          </TabsContent>
        </Tabs>

        {selectedNodeId && (
          <EntityNodeDrawer
            entityId={selectedNodeId}
            member={rows(asRec(graphData).nodes).find(n => n.id === selectedNodeId) ?? {}}
            onClose={() => setSelectedNodeId(null)}
          />
        )}
        {selectedEdgeId && (
          <EdgeDrawer
            edgeId={selectedEdgeId}
            onClose={() => setSelectedEdgeId(null)}
          />
        )}
      </div>
    </PermissionGate>
  );
}
