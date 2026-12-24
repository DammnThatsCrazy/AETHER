import { useEffect, useState } from 'react';
import { Button, Card, CardContent, CardHeader, CardTitle, CapabilityStateBadge, EmptyState, LoadingState, formatInstant, resolveCapabilityState, useTimeContext } from '@aether/ui';
import type { CapabilityState, TimeContext } from '@aether/ui';
import { PageWrapper } from '@kyber/components/layout';
import { ActionError, useKyberScope } from '@kyber/features/auth';
import { useCapabilities } from '@kyber/features/permissions';
import { api } from '@kyber/lib/api';

type AnyRecord = Record<string, unknown>;

// Delivery jobs run on a queue lifecycle (a different axis from the connector
// credential lifecycle), so map each state explicitly onto the shared honest
// matrix. The raw state stays the badge label; tones remain truthful — only a
// completed job reads live, in-flight states are progress, terminal failures error.
const DELIVERY_STATE_CAPABILITY: Record<string, CapabilityState> = {
  succeeded: 'partner_live',
  queued: 'credential_waiting',
  running: 'connection_testing',
  leased: 'connection_testing',
  failed: 'error',
  dead_letter: 'error',
  cancelled: 'disabled',
};

function deliveryStateCapability(state: string): CapabilityState {
  return DELIVERY_STATE_CAPABILITY[state] ?? resolveCapabilityState(state) ?? 'unavailable';
}

function formatTs(ts: string | null | undefined, timeCtx: TimeContext): string {
  if (!ts) return '—';
  try { return formatInstant(ts, timeCtx); } catch { return String(ts); }
}

function truncate(s: unknown, n = 12): string {
  const str = String(s ?? '');
  return str.length > n ? str.slice(0, n) + '…' : str;
}

type TabId = 'all' | 'dead_letter';

export interface DeliveryReplayPostcondition {
  readonly replayed: boolean;
  readonly reason?: string;
  readonly job?: AnyRecord;
}

export function deliveryReplayPostcondition(
  result: unknown,
  expectedJobId: string,
  expectedTenantId: string,
): DeliveryReplayPostcondition {
  if (!result || typeof result !== 'object') {
    return { replayed: false, reason: 'The server did not return a replay result.' };
  }
  const response = result as AnyRecord;
  if (response.replayed !== true) {
    return {
      replayed: false,
      reason: typeof response.reason === 'string' && response.reason.trim()
        ? response.reason
        : 'The server did not confirm that the job was replayed.',
    };
  }
  if (!response.job || typeof response.job !== 'object') {
    return { replayed: false, reason: 'The server confirmed replay without returning the updated job.' };
  }
  const job = response.job as AnyRecord;
  if (String(job.id ?? '') !== expectedJobId) {
    return { replayed: false, reason: 'The replay response belongs to a different job.' };
  }
  if (String(job.tenant_id ?? '') !== expectedTenantId) {
    return { replayed: false, reason: 'The replay response belongs to a different tenant.' };
  }
  if (job.state !== 'queued' || Number(job.attempt_count) !== 0) {
    return { replayed: false, reason: 'The updated job is not queued with its attempt count reset.' };
  }
  return { replayed: true, job };
}

interface ReplayDialogProps {
  readonly job: AnyRecord;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
  readonly busy: boolean;
}

function ReplayDialog({ job, onConfirm, onCancel, busy }: ReplayDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="bg-surface-default rounded-lg shadow-xl p-6 w-full max-w-sm space-y-4">
        <h2 className="text-base font-semibold">Replay dead-letter job?</h2>
        <p className="text-sm text-text-secondary">
          This will re-queue job <span className="font-mono">{truncate(job.id)}</span> for
          tenant <span className="font-mono">{String(job.tenant_id ?? '—')}</span> via{' '}
          <span className="font-mono">{String(job.provider_adapter ?? '—')}</span>.
          The job will start from attempt 1 with fresh leasing.
        </p>
        <div className="flex gap-2 justify-end">
          <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={onConfirm} disabled={busy}>{busy ? 'Replaying…' : 'Replay'}</Button>
        </div>
      </div>
    </div>
  );
}

export function DeliveryOpsPage() {
  const timeCtx = useTimeContext();
  const [tab, setTab] = useState<TabId>('all');
  const [jobs, setJobs] = useState<AnyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tenantFilter, setTenantFilter] = useState('');
  const [providerFilter, setProviderFilter] = useState('');
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [replayTarget, setReplayTarget] = useState<AnyRecord | null>(null);
  const [replayMsg, setReplayMsg] = useState<string | null>(null);
  const [replayFailure, setReplayFailure] = useState<string | null>(null);
  const [replaying, setReplaying] = useState(false);
  const openTenant = useKyberScope().tenantId;
  const mayReplay = useCapabilities().has('kyber.command.replay');
  const PAGE_SIZE = 20;

  function load(p: number) {
    setLoading(true);
    const params: Record<string, string | number | undefined> = { page: p, per_page: PAGE_SIZE };
    if (tab === 'dead_letter') params.state = 'dead_letter';
    if (tenantFilter) params.tenant_id = tenantFilter;
    if (providerFilter) params.provider_adapter = providerFilter;

    (api.admin.kyber.listDeliveryJobs(params) as Promise<AnyRecord>)
      .then((d) => {
        const items = (((d).items) ?? []) as AnyRecord[];
        setJobs(items);
        setHasMore(items.length === PAGE_SIZE);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }

  useEffect(() => { load(page); }, [tab, page, tenantFilter, providerFilter]);

  function handleReplay(job: AnyRecord) {
    const jobId = String(job.id ?? '');
    const tenantId = String(job.tenant_id ?? '');
    if (!jobId || !tenantId) {
      setReplayTarget(null);
      setReplayMsg('Replay blocked: the selected job is missing its exact job or tenant scope.');
      return;
    }
    setReplaying(true);
    setReplayFailure(null);
    (api.admin.kyber.replayDeliveryJob(jobId, tenantId) as Promise<unknown>)
      .then((result) => {
        const postcondition = deliveryReplayPostcondition(result, jobId, tenantId);
        if (!postcondition.replayed) {
          throw new Error(postcondition.reason);
        }
        setReplayTarget(null);
        setReplayMsg(`Job ${truncate(job.id)} confirmed queued for tenant ${truncate(tenantId, 16)}.`);
        setTimeout(() => setReplayMsg(null), 4000);
        load(page);
      })
      .catch((e: unknown) => {
        setReplayTarget(null);
        setReplayFailure(`Replay failed: ${e instanceof Error ? e.message : String(e)}`);
      })
      .finally(() => setReplaying(false));
  }

  return (
    <PageWrapper
      title="Delivery Operations"
      subtitle="Cross-tenant delivery job management. Secrets and credentials are never shown here."
    >
      <ActionError message={replayFailure} />
      {replayMsg && (
        <div className="rounded border border-border-default px-3 py-2 text-sm bg-surface-subtle mb-2">
          {replayMsg}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 mb-4">
        <div className="flex gap-1">
          {(['all', 'dead_letter'] as TabId[]).map((t) => (
            <Button
              key={t}
              size="sm"
              variant={tab === t ? 'primary' : 'secondary'}
              onClick={() => { setTab(t); setPage(1); }}
            >
              {t === 'all' ? 'All Jobs' : 'Dead-Letter'}
            </Button>
          ))}
        </div>
        <input
          className="border border-border-default rounded px-2 py-1 text-sm bg-surface-default text-text-primary font-mono w-48"
          placeholder="Filter by tenant ID…"
          value={tenantFilter}
          onChange={(e) => { setTenantFilter(e.target.value); setPage(1); }}
        />
        <input
          className="border border-border-default rounded px-2 py-1 text-sm bg-surface-default text-text-primary font-mono w-36"
          placeholder="Provider…"
          value={providerFilter}
          onChange={(e) => { setProviderFilter(e.target.value); setPage(1); }}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{tab === 'dead_letter' ? 'Dead-Letter Jobs' : 'All Delivery Jobs'}</CardTitle>
        </CardHeader>
        <CardContent>
          {loading
            ? <LoadingState lines={4} />
            : error
              ? <EmptyState title="Unable to load jobs" description={error} />
              : jobs.length === 0
                ? <EmptyState title="No jobs found" />
                : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs font-mono border-collapse">
                      <thead>
                        <tr className="border-b border-border-default text-text-muted">
                          <th className="py-2 px-2 text-left">Job ID</th>
                          <th className="py-2 px-2 text-left">Tenant</th>
                          <th className="py-2 px-2 text-left">Provider</th>
                          <th className="py-2 px-2 text-left">State</th>
                          <th className="py-2 px-2 text-right">Attempts</th>
                          <th className="py-2 px-2 text-left">Created</th>
                          <th className="py-2 px-2 text-left">External ID</th>
                          {tab === 'dead_letter' && <th className="py-2 px-2 text-left">Last Error</th>}
                          {tab === 'dead_letter' && <th className="py-2 px-2" />}
                        </tr>
                      </thead>
                      <tbody>
                        {jobs.map((j) => {
                          const state = String(j.state ?? '—');
                          return (
                            <tr key={String(j.id)} className="border-b border-border-subtle hover:bg-surface-hover">
                              <td className="py-1.5 px-2 text-text-muted">{truncate(j.id)}</td>
                              <td className="py-1.5 px-2 text-text-primary">{truncate(j.tenant_id, 16)}</td>
                              <td className="py-1.5 px-2">{String(j.provider_adapter ?? '—')}</td>
                              <td className="py-1.5 px-2">{j.state == null
                                ? <span className="text-text-muted">—</span>
                                : <CapabilityStateBadge state={deliveryStateCapability(state)} label={state} />}</td>
                              <td className="py-1.5 px-2 text-right">{String(j.attempt_count ?? 0)}/{String(j.max_attempts ?? '—')}</td>
                              <td className="py-1.5 px-2 text-text-muted">{formatTs(j.created_at as string, timeCtx)}</td>
                              <td className="py-1.5 px-2">
                                {j.external_id
                                  ? j.external_url
                                    ? <a href={String(j.external_url)} target="_blank" rel="noreferrer" className="text-link hover:underline">{truncate(j.external_id, 20)}</a>
                                    : <span>{truncate(j.external_id, 20)}</span>
                                  : <span className="text-text-faint">—</span>}
                              </td>
                              {tab === 'dead_letter' && (
                                <td className="py-1.5 px-2 text-danger max-w-xs truncate" title={String(j.error_summary ?? '')}>
                                  {j.error_summary ? truncate(j.error_summary, 40) : '—'}
                                </td>
                              )}
                              {tab === 'dead_letter' && (
                                <td className="py-1.5 px-2">
                                  {!mayReplay ? null : j.tenant_id === openTenant
                                    ? <Button size="sm" variant="secondary" onClick={() => setReplayTarget(j)}>Replay</Button>
                                    : <span className="text-text-muted">Open this tenant to replay</span>}
                                </td>
                              )}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
          <div className="flex gap-2 justify-end mt-3">
            {page > 1 && <Button size="sm" variant="secondary" onClick={() => setPage(p => p - 1)}>Previous</Button>}
            {hasMore && <Button size="sm" variant="secondary" onClick={() => setPage(p => p + 1)}>Next</Button>}
          </div>
        </CardContent>
      </Card>

      {replayTarget && (
        <ReplayDialog
          job={replayTarget}
          onConfirm={() => handleReplay(replayTarget)}
          onCancel={() => setReplayTarget(null)}
          busy={replaying}
        />
      )}
    </PageWrapper>
  );
}
