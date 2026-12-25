import { useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle,
  DataTable, EmptyState, ErrorState, Input, LoadingState, Modal,
  ModalBody, ModalFooter, ModalHeader, TerminalSeparator, useToast,
} from '@aether/ui';
import { useQuery, useMutation } from '@aether/ui';
import { formatRelativeTime } from '@kyber/lib/utils';
import { api } from '@kyber/lib/api/endpoints';
import { ForTenant } from '@kyber/components/fraud/for-tenant';
import { ActionError } from '@kyber/features/auth';
import { PermissionGate } from '@kyber/features/permissions';

function asRec(v: unknown): Record<string, unknown> {
  return v !== null && typeof v === 'object' ? (v as Record<string, unknown>) : {};
}

function fmt(v: unknown, fallback = '—'): string {
  if (v === null || v === undefined || v === '') return fallback;
  return String(v);
}

function severityVariant(s: unknown): 'danger' | 'warning' | 'default' {
  const str = String(s ?? '').toLowerCase();
  if (str === 'critical' || str === 'high') return 'danger';
  if (str === 'medium' || str === 'warning') return 'warning';
  return 'default';
}

// ── Health overview ────────────────────────────────────────────────────────────

function CisHealthPanel() {
  const { data, error } = useQuery({
    key: 'cis:health:global',
    fetcher: () => api.cis.getGlobalHealth(),
    staleTime: 15_000,
  });

  if (error) return <ErrorState title="CIS health unavailable" message={error} />;
  if (data === null) return <LoadingState lines={4} />;
  if (data.tenants.length === 0) return <EmptyState title="No tenant has been scored yet" />;

  return (
    <DataTable
      keyExtractor={t => t.tenant_id}
      data={data.tenants}
      columns={[
        { key: 'tenant', header: 'Tenant', render: t => <span className="font-mono text-xs">{t.tenant_id}</span> },
        { key: 'health', header: 'Health (of 100)', render: t => <span className="font-mono">{fmt(t.health_score)}</span> },
        { key: 'drift', header: 'Drift', render: t => <span className="font-mono">{fmt(t.drift_score)}</span> },
        { key: 'contamination', header: 'Contamination', render: t => <span className="font-mono">{fmt(t.contamination_index)}</span> },
        { key: 'computed', header: 'Computed', render: t => <span className="text-xs text-text-muted">{t.last_computed_at ? formatRelativeTime(t.last_computed_at) : '—'}</span> },
      ]}
    />
  );
}

// ── Mutations list ─────────────────────────────────────────────────────────────

type MutationRow = Record<string, unknown>;

function CisMutationsPanel({ tenantId }: { readonly tenantId: string }) {
  const { toast } = useToast();
  const [actionId, setActionId] = useState<{ id: string; action: 'quarantine' | 'approve' } | null>(null);
  const [reason, setReason] = useState('');
  const key = `cis:mutations:${tenantId}`;

  const { data, isLoading, error } = useQuery({
    key,
    fetcher: () => api.cis.getMutations(tenantId, { limit: 50 }),
    staleTime: 15_000,
  });

  const act = useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'quarantine' | 'approve' }) =>
      (action === 'approve' ? api.cis.approveMutation : api.cis.quarantineMutation)(tenantId, id, reason.trim()),
    onSuccess: (_, { action }) => {
      toast.success(action === 'approve' ? 'Change released' : 'Change held again');
      setActionId(null);
    },
    invalidateKeys: [key],
  });

  const mutations = Array.isArray(asRec(data).mutations) ? asRec(data).mutations as MutationRow[] : [];

  function ask(id: string, action: 'quarantine' | 'approve') {
    act.reset();
    setReason('');
    setActionId({ id, action });
  }

  if (error) return <ErrorState title="CIS mutations unavailable" message={error} />;
  if (isLoading && !data) return <LoadingState lines={5} />;
  if (mutations.length === 0) return <EmptyState title="No mutations" description="No graph change has been held for this tenant." />;

  return (
    <>
      <DataTable<MutationRow>
        keyExtractor={m => String(m.mutation_id)}
        data={mutations}
        emptyMessage="No mutations"
        columns={[
          {
            key: 'id',
            header: 'Mutation ID',
            render: m => <span className="text-xs font-mono text-text-muted" title={fmt(m.mutation_id)}>{fmt(m.mutation_id).slice(0, 12)}</span>,
          },
          { key: 'type', header: 'Type', render: m => <Badge size="sm">{fmt(m.entity_type)}</Badge> },
          { key: 'entity', header: 'Changes', render: m => <span className="text-xs font-mono">{fmt(m.entity_id)}</span> },
          {
            key: 'risk',
            header: 'Risk',
            render: m => <Badge variant={severityVariant(m.risk_band)} size="sm">{fmt(m.risk_band)} {fmt(m.risk_score, '')}</Badge>,
          },
          {
            key: 'status',
            header: 'Status',
            render: m => {
              const s = fmt(m.status);
              return (
                <span className="flex flex-wrap items-center gap-1">
                  <Badge variant={s === 'quarantined' ? 'warning' : s === 'released' ? 'success' : 'default'} size="sm">{s}</Badge>
                  {s === 'quarantined' && (
                    <span className="text-[10px] text-text-muted">{m.held_by_kyber === true ? 'Held by Kyber' : 'Held by the workspace'}</span>
                  )}
                </span>
              );
            },
          },
          {
            key: 'actions',
            header: '',
            render: m => (
              <>
                {m.status === 'quarantined' && (
                  <PermissionGate capability="kyber.command.rebuild">
                    <Button variant="ghost" size="sm" onClick={() => ask(String(m.mutation_id), 'approve')}>Approve</Button>
                  </PermissionGate>
                )}
                {m.status === 'released' && (
                  <PermissionGate capability="kyber.incident.manage">
                    <Button variant="ghost" size="sm" onClick={() => ask(String(m.mutation_id), 'quarantine')}>Quarantine</Button>
                  </PermissionGate>
                )}
              </>
            ),
          },
        ]}
      />

      {actionId && (
        <Modal open onClose={() => setActionId(null)}>
          <ModalHeader>
            <h2 className="font-mono text-sm font-medium capitalize">{actionId.action} mutation</h2>
          </ModalHeader>
          <ModalBody>
            <p className="text-xs text-text-muted mb-3 font-mono break-all">ID: {actionId.id}</p>
            <Input label="Reason" value={reason} onChange={e => setReason(e.target.value)} autoFocus />
            <ActionError message={act.error} />
          </ModalBody>
          <ModalFooter>
            <Button variant="ghost" size="sm" onClick={() => setActionId(null)}>Cancel</Button>
            <Button
              variant={actionId.action === 'quarantine' ? 'danger' : 'primary'}
              size="sm"
              disabled={!reason.trim() || act.isLoading}
              onClick={() => void act.mutate(actionId)}
            >
              Confirm {actionId.action}
            </Button>
          </ModalFooter>
        </Modal>
      )}
    </>
  );
}

// ── Forensics (single node) ────────────────────────────────────────────────────

function CisForensicsPanel({ nodeId }: { nodeId: string }) {
  const navigate = useNavigate();
  const { data, error } = useQuery({
    key: `cis:forensics:${nodeId}`,
    fetcher: () => api.cis.getForensics(nodeId),
    staleTime: 60_000,
    enabled: !!nodeId,
  });

  if (error) return <ErrorState title="CIS forensics unavailable" message={error} />;
  if (data === null) return <LoadingState lines={6} className="pt-2" />;
  if (data.origin_nodes.length + data.unstable_agents.length + data.hallucination_chains.length === 0) {
    return <EmptyState title="No contamination found" description={`Nothing recorded upstream of ${nodeId}.`} />;
  }

  return (
    <div className="space-y-4 pt-2">
      <div className="flex items-center gap-2">
        <button onClick={() => navigate('/cis')} className="text-xs text-text-muted hover:text-accent font-mono">← CIS</button>
        <span className="text-xs text-text-muted">/</span>
        <span className="text-xs font-mono text-text-primary">{nodeId}</span>
      </div>

      <div className="grid grid-cols-2 gap-3">
        {[
          { label: 'Highest contamination', value: fmt(data.max_contamination_score) },
          { label: 'Nodes affected', value: fmt(data.affected_nodes_count) },
        ].map(m => (
          <Card key={m.label}>
            <CardContent className="p-3">
              <div className="text-xs text-text-muted">{m.label}</div>
              <div className="text-sm font-mono text-text-primary mt-0.5">{m.value}</div>
            </CardContent>
          </Card>
        ))}
      </div>

      <NodeList label="Where it started" ids={data.origin_nodes.map(node => node.node_id)} />
      <NodeList label="How it spread" ids={data.propagation_path} />
      <NodeList label="Unstable agents" ids={data.unstable_agents} />
      <NodeList label="Unsupported claims" ids={data.hallucination_chains.map(chain => (typeof chain === 'string' ? chain : JSON.stringify(chain)))} />
    </div>
  );
}

function NodeList({ label, ids }: { readonly label: string; readonly ids: readonly string[] }) {
  return (
    <section>
      <TerminalSeparator label={label} />
      {ids.length === 0 ? <p className="text-xs text-text-muted">None found</p> : (
        <ol className="flex flex-wrap gap-2">
          {ids.map((id, i) => <li key={i} className="font-mono text-xs border border-border-subtle rounded px-2 py-1 break-all">{id}</li>)}
        </ol>
      )}
    </section>
  );
}

// ── Drift panel ────────────────────────────────────────────────────────────────

function CisDriftPanel({ tenantId }: { readonly tenantId: string }) {
  const { data, error } = useQuery({
    key: `cis:drift:${tenantId}`,
    fetcher: () => api.cis.getDrift(),
    staleTime: 30_000,
  });

  if (error) return <ErrorState title="CIS drift unavailable" message={error} />;
  if (data === null) return <LoadingState lines={4} />;
  if (data.clusters.length === 0) return <EmptyState title={`No drift recorded in the last ${data.window_hours} hours`} />;

  return (
    <DataTable
      keyExtractor={c => c.cluster_id}
      data={data.clusters}
      columns={[
        { key: 'cluster', header: 'Cluster', render: c => <span className="font-mono text-xs">{c.cluster_id}</span> },
        { key: 'max', header: 'Highest drift', render: c => <span className="font-mono">{fmt(c.max_drift)}</span> },
        { key: 'avg', header: 'Average drift', render: c => <span className="font-mono">{fmt(c.avg_drift)}</span> },
        { key: 'alerts', header: 'Alerts', render: c => <span className="font-mono">{c.alert_count}</span> },
        { key: 'seen', header: 'Last seen', render: c => <span className="text-xs text-text-muted">{c.last_seen ? formatRelativeTime(c.last_seen) : '—'}</span> },
      ]}
    />
  );
}

// ── Page entry ─────────────────────────────────────────────────────────────────

type CisView = 'overview' | 'mutations' | 'drift';

export function CisPage() {
  const { nodeId } = useParams<{ nodeId?: string }>();
  const [view, setView] = useState<CisView>('overview');

  if (nodeId) {
    return (
      <div className="p-6 max-w-4xl">
        <CisForensicsPanel nodeId={nodeId} />
      </div>
    );
  }

  const tabs: { id: CisView; label: string }[] = [
    { id: 'overview', label: 'Health' },
    { id: 'mutations', label: 'Mutations' },
    { id: 'drift', label: 'Drift' },
  ];

  return (
    <div className="p-6 max-w-5xl space-y-4">
      <div>
        <h1 className="text-lg font-bold font-mono text-text-primary">Cognitive Integrity System</h1>
        <p className="text-xs text-text-muted mt-0.5">Graph mutation detection, drift monitoring, and forensic node analysis</p>
      </div>

      <TerminalSeparator />

      {/* Tab strip */}
      <div className="flex gap-2">
        {tabs.map(t => (
          <button
            key={t.id}
            onClick={() => setView(t.id)}
            className={`font-mono text-xs px-3 py-1 rounded border transition-colors ${
              view === t.id
                ? 'bg-accent/20 text-accent border-accent/40'
                : 'text-text-muted border-border-default hover:text-text-secondary'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {view === 'overview' && <CisHealthPanel />}
      {view === 'mutations' && <ForTenant>{tenantId => <CisMutationsPanel tenantId={tenantId} />}</ForTenant>}
      {view === 'drift' && <ForTenant>{tenantId => <CisDriftPanel tenantId={tenantId} />}</ForTenant>}
    </div>
  );
}
