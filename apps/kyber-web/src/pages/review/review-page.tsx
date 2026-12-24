/**
 * Changes an agent proposed for one tenant's graph, waiting for a person.
 *
 * Every change in a batch is shown in full before it can be approved, and the
 * page says what approving did: approving may write nothing, or only some of it.
 */

import { useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, Input, LoadingState,
  useMutation, useQuery,
} from '@aether/ui';
import { ForTenant } from '@kyber/components/fraud/for-tenant';
import { PageWrapper } from '@kyber/components/layout';
import { ActionError } from '@kyber/features/auth';
import { PermissionGate } from '@kyber/features/permissions';
import { api, type AgentReviewApproval, type AgentReviewBatch } from '@kyber/lib/api/endpoints';
import { cn, formatRelativeTime } from '@kyber/lib/utils';

const STATUS: Record<string, { label: string; variant: 'default' | 'success' | 'warning' | 'info' }> = {
  pending: { label: 'Waiting', variant: 'info' },
  approved: { label: 'Approved, not written', variant: 'warning' },
  committed: { label: 'Written', variant: 'success' },
  quarantined: { label: 'Not fully written', variant: 'warning' },
  rejected: { label: 'Declined', variant: 'default' },
};

const NOT_WRITTEN: Record<string, string> = {
  not_enabled: 'writing approved changes to the graph is switched off on this server.',
  kill_switch_engaged: 'the emergency stop is on. Write them from here once it is lifted.',
};

function whatHappened({ commit, commit_blocked }: AgentReviewApproval): string {
  if (commit === null) {
    return `Approved. Nothing was written: ${NOT_WRITTEN[commit_blocked ?? ''] ?? 'the server gave no reason.'}`;
  }
  const missed = commit.results.filter(r => r.status !== 'committed');
  const written = commit.results.length - missed.length;
  return [
    `Approved. ${written} of ${commit.results.length} changes written to the graph.`,
    ...missed.map(r => `${r.mutation_id}: ${r.status.replace(/_/g, ' ')}.`),
  ].join(' ');
}

function where(target: Record<string, unknown>): string {
  return target.kind === 'edge'
    ? `${target.from_vertex_id} → ${target.edge_type} → ${target.to_vertex_id}`
    : `${target.vertex_type} ${target.vertex_id}`;
}

function StatusBadge({ status }: { readonly status: string }) {
  const known = STATUS[status];
  return <Badge variant={known?.variant ?? 'default'}>{known?.label ?? status}</Badge>;
}

function Reviews({ tenantId }: { readonly tenantId: string }) {
  const { batchId } = useParams<{ batchId?: string }>();
  const navigate = useNavigate();
  const [outcomes, setOutcomes] = useState<Record<string, string>>({});
  const opened = useRef<string | undefined>(undefined);
  const key = `agent-reviews:${tenantId}`;
  const { data, isLoading, error } = useQuery({
    key, fetcher: () => api.agent.reviewBatches(tenantId), staleTime: 15_000,
  });

  if (error) return <ErrorState title="Proposed changes unavailable" message={error} />;
  if (isLoading && !data) return <LoadingState lines={5} />;
  const batches = data ?? [];
  if (batches.length === 0) {
    return <EmptyState title="Nothing is waiting" description="No agent has proposed a change for this tenant." />;
  }
  // Reading the list again redraws the panel, so the batch open and what happened to it are kept here.
  opened.current ??= batches.find(b => b.status === 'pending')?.batch_id ?? batches[0]?.batch_id;
  const selected = batches.find(b => b.batch_id === (batchId ?? opened.current));

  return (
    <div className="grid grid-cols-12 gap-4">
      <nav aria-label="Batches" className="col-span-12 lg:col-span-4 space-y-2">
        {batches.map(b => (
          <button
            key={b.batch_id}
            aria-current={b === selected}
            onClick={() => navigate(`/review/${encodeURIComponent(b.batch_id)}`)}
            className={cn(
              'w-full text-left px-3 py-3 rounded border transition-colors',
              b === selected ? 'border-accent bg-accent/10' : 'border-border-subtle hover:border-accent/30',
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-mono text-text-primary truncate">{b.batch_id}</span>
              <StatusBadge status={b.status} />
            </div>
            <div className="text-xs text-text-secondary mt-1">
              {b.mutations.length} change{b.mutations.length === 1 ? '' : 's'} · {formatRelativeTime(b.created_at)}
            </div>
          </button>
        ))}
      </nav>
      <div className="col-span-12 lg:col-span-8">
        {selected
          ? <Batch key={selected.batch_id} tenantId={tenantId} batch={selected} refreshKey={key}
              outcome={outcomes[selected.batch_id]}
              onDone={text => setOutcomes(all => ({ ...all, [selected.batch_id]: text }))} />
          : <EmptyState title="Batch not found" description="This tenant has no batch with that ID. Choose one from the list." />}
      </div>
    </div>
  );
}

function Batch({ tenantId, batch, refreshKey, outcome, onDone }: {
  readonly tenantId: string; readonly batch: AgentReviewBatch; readonly refreshKey: string;
  readonly outcome: string | undefined; readonly onDone: (text: string) => void;
}) {
  const [reason, setReason] = useState('');
  const decide = useMutation({
    mutationFn: async (approve: boolean) => {
      if (approve) return whatHappened(await api.agent.approveReviewBatch(tenantId, batch.batch_id, reason.trim()));
      await api.agent.rejectReviewBatch(tenantId, batch.batch_id, reason.trim());
      return 'Declined. Nothing was written.';
    },
    onSuccess: onDone,
    invalidateKeys: [refreshKey],
  });
  const waiting = batch.status === 'pending';
  const unwritten = !waiting && batch.mutations.some(m => m.status === 'approved');
  const blocked = decide.isLoading || !reason.trim();

  return (
    <Card>
      <CardHeader>
        <CardTitle>{batch.batch_id}</CardTitle>
        <StatusBadge status={batch.status} />
      </CardHeader>
      <CardContent className="space-y-4">
        {batch.reviewed_by && (
          <p className="text-xs text-text-secondary">
            Decided by {batch.reviewed_by}{batch.review_notes ? `: ${batch.review_notes}` : ''}
          </p>
        )}
        {batch.mutations.map(m => (
          <section key={m.mutation_id} className="border border-border-subtle rounded p-3 space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-mono text-text-primary break-all">{m.operation} {where(m.target)}</span>
              <Badge size="sm">Class {m.mutation_class}</Badge>
              <span className="text-xs text-text-muted">{m.status.replace(/_/g, ' ')}</span>
            </div>
            <pre className="text-xs font-mono text-text-secondary whitespace-pre-wrap break-all">
              {JSON.stringify(m.diff, null, 2)}
            </pre>
          </section>
        ))}

        {outcome && <p role="status" className="text-sm text-text-primary">{outcome}</p>}
        <ActionError message={decide.error} />

        {(waiting || unwritten) && (
          <PermissionGate anyCapability={['kyber.command.rebuild', 'kyber.incident.manage']}>
            <div className="space-y-3">
              <Input label="Reason" value={reason} onChange={e => setReason(e.target.value)} />
              <div className="flex gap-2">
                <PermissionGate capability="kyber.command.rebuild">
                  <Button size="sm" disabled={blocked} onClick={() => void decide.mutate(true)}>
                    {waiting ? 'Approve' : 'Write approved changes'}
                  </Button>
                </PermissionGate>
                {waiting && (
                  <PermissionGate capability="kyber.incident.manage">
                    <Button size="sm" variant="danger" disabled={blocked} onClick={() => void decide.mutate(false)}>
                      Decline
                    </Button>
                  </PermissionGate>
                )}
              </div>
            </div>
          </PermissionGate>
        )}
      </CardContent>
    </Card>
  );
}

export function ReviewPage() {
  return (
    <PageWrapper title="Review & Approval" subtitle="Changes agents want to make to one tenant's graph">
      <PermissionGate
        capability="kyber.tenant.mirror.read"
        fallback={(
          <EmptyState
            title="Tenant record access required"
            description="Your Kyber role does not include reading a tenant's own records, which this page shows."
          />
        )}
      >
        <ForTenant>{tenantId => <Reviews tenantId={tenantId} />}</ForTenant>
      </PermissionGate>
    </PageWrapper>
  );
}
