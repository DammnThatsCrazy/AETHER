import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle,
  EmptyState, ErrorState, LoadingState, useToast,
} from '@aether/ui';
import { PermissionGate } from '@kyber/features/permissions';
import {
  useFlowTraces,
  useFlowTraceDetail,
  useCreateFlowTrace,
} from '@kyber/features/fraud/use-fraud';
import { FlowTraceEvidence } from '@kyber/components/fraud/flow-trace-evidence';
import { FlowTracePaths } from '@kyber/components/fraud/flow-trace-paths';
import { ForTenant } from '@kyber/components/fraud/for-tenant';
import { flowTraceDetailPath } from '@kyber/routes';

function fmt(v: unknown, fallback = '—'): string {
  if (v === null || v === undefined || v === '') return fallback;
  return String(v);
}

function asRec(v: unknown): Record<string, unknown> {
  return v !== null && typeof v === 'object' ? (v as Record<string, unknown>) : {};
}

/** Why a trace does not cover everything; keys are the API's `partial_reasons`. */
const PARTIAL_REASONS: Record<string, string> = {
  hop_limit: 'The trace stopped at its hop limit, and the money may have moved on from there.',
  transfers_per_entity_limit: 'An account has more than 200 transfers, and only 200 were read.',
  path_limit: 'There are more than 500 paths, and only 500 are listed.',
  amount_unreadable: 'At least one amount could not be read, so its total is unknown.',
  asset_not_stated: 'At least one transfer does not name its asset.',
  transfer_incomplete: 'At least one transfer record is missing details and was left out.',
};

type Direction = 'upstream' | 'downstream' | 'both';
const DIRECTIONS: readonly string[] = ['upstream', 'downstream', 'both'];

export function FlowTracePage() {
  return <ForTenant>{tenantId => <FlowTrace tenantId={tenantId} />}</ForTenant>;
}

function FlowTrace({ tenantId }: { readonly tenantId: string }) {
  const { traceId = '' } = useParams<{ traceId?: string }>();
  const { toast } = useToast();
  const navigate = useNavigate();
  const [asked] = useSearchParams();
  const askedDirection = asked.get('direction') ?? '';
  const [form, setForm] = useState({
    anchor_entity_id: asked.get('anchor') ?? '',
    direction: (DIRECTIONS.includes(askedDirection) ? askedDirection : 'downstream') as Direction,
    max_hops: 5,
    min_amount_usd: 0,
  });

  const { data: traces, isLoading: tracesLoading, error: tracesError, refetch } = useFlowTraces(tenantId, { limit: 50 });
  const { data: traceDetail, isLoading: detailLoading, error: detailError } = useFlowTraceDetail(tenantId, traceId);
  const createTrace = useCreateFlowTrace(tenantId);

  const traceList = Array.isArray(traces) ? traces as Record<string, unknown>[] : [];

  async function handleCreate() {
    if (!form.anchor_entity_id.trim()) {
      toast.error('Anchor entity ID is required');
      return;
    }
    const made = await createTrace.mutate({
      anchor_entity_id: form.anchor_entity_id.trim(),
      direction: form.direction,
      max_hops: form.max_hops,
      ...(form.min_amount_usd > 0 ? { min_amount_usd: form.min_amount_usd } : {}),
    });
    if (made === null) {
      toast.error('Trace failed');
    } else {
      toast.success('Trace created');
      setForm({ anchor_entity_id: '', direction: 'downstream', max_hops: 5, min_amount_usd: 0 });
      refetch();
      void navigate(flowTraceDetailPath(fmt(asRec(made).id)));
    }
  }

  const trace = asRec(traceDetail);
  const partialReasons = Array.isArray(trace.partial_reasons) ? trace.partial_reasons as string[] : [];

  return (
    <PermissionGate>
      <div className="flex flex-col gap-4 p-6">
        <div>
          <h1 className="text-xl font-semibold text-text-primary">Flow of Funds Trace</h1>
          <p className="text-sm text-text-muted mt-0.5">
            Trace money movement from an anchor entity
          </p>
        </div>

        <PermissionGate capability="kyber.command.recompute">
          <Card>
            <CardHeader><CardTitle>New Trace</CardTitle></CardHeader>
            <CardContent>
              <div className="flex flex-wrap gap-3 items-end">
                <div>
                  <label htmlFor="trace-anchor" className="text-xs text-text-muted block">Anchor Entity ID</label>
                  <input
                    id="trace-anchor"
                    className="mt-1 border border-border-default rounded px-2 py-1 text-sm bg-surface-raised text-text-primary w-48"
                    value={form.anchor_entity_id}
                    onChange={e => setForm(f => ({ ...f, anchor_entity_id: e.target.value }))}
                    placeholder="e.g. entity-123"
                  />
                </div>
                <div>
                  <label htmlFor="trace-direction" className="text-xs text-text-muted block">Direction</label>
                  <select
                    id="trace-direction"
                    className="mt-1 border border-border-default rounded px-2 py-1 text-sm bg-surface-raised text-text-primary"
                    value={form.direction}
                    onChange={e => setForm(f => ({ ...f, direction: e.target.value as Direction }))}
                  >
                    <option value="downstream">Downstream</option>
                    <option value="upstream">Upstream</option>
                    <option value="both">Both</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="trace-hops" className="text-xs text-text-muted block">Max Hops</label>
                  <input
                    id="trace-hops"
                    type="number"
                    min={1}
                    max={10}
                    className="mt-1 border border-border-default rounded px-2 py-1 text-sm bg-surface-raised text-text-primary w-20"
                    value={form.max_hops}
                    onChange={e => setForm(f => ({ ...f, max_hops: Number(e.target.value) }))}
                  />
                </div>
                <div>
                  <label htmlFor="trace-amount" className="text-xs text-text-muted block">Min Amount USD</label>
                  <input
                    id="trace-amount"
                    type="number"
                    min={0}
                    className="mt-1 border border-border-default rounded px-2 py-1 text-sm bg-surface-raised text-text-primary w-24"
                    value={form.min_amount_usd}
                    onChange={e => setForm(f => ({ ...f, min_amount_usd: Number(e.target.value) }))}
                  />
                </div>
                <Button onClick={handleCreate} disabled={createTrace.isLoading}>
                  {createTrace.isLoading ? 'Tracing…' : 'Trace'}
                </Button>
              </div>
            </CardContent>
          </Card>
        </PermissionGate>

        {traceId && (
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                Trace Result
                {!!trace.cycle_detected && (
                  <Badge variant="danger">Cycle Detected</Badge>
                )}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {detailLoading ? (
                <LoadingState lines={4} />
              ) : detailError ? (
                <ErrorState title="Could not load this trace" message={detailError} />
              ) : (
                <div className="flex flex-col gap-4">
                  <div className="flex flex-wrap gap-3 text-sm">
                    <div>
                      <span className="text-text-muted">Anchor:</span>{' '}
                      <span className="font-mono">{fmt(trace.anchor_entity_id)}</span>
                    </div>
                    <div>
                      <span className="text-text-muted">Direction:</span>{' '}
                      <Badge variant="default">{fmt(trace.direction)}</Badge>
                    </div>
                    <div>
                      <span className="text-text-muted">Sources:</span>{' '}
                      {fmt((trace.source_nodes as unknown[])?.length ?? 0)}
                    </div>
                    <div>
                      <span className="text-text-muted">Sinks:</span>{' '}
                      {fmt((trace.sink_nodes as unknown[])?.length ?? 0)}
                    </div>
                  </div>
                  {trace.partial === true && (
                    <p role="status" className="text-sm text-text-secondary">
                      This trace is partial. {partialReasons.map(r => PARTIAL_REASONS[r] ?? r).join(' ')}
                    </p>
                  )}
                  {!!trace.anchor_entity_id && typeof trace.partial !== 'boolean' && (
                    <p role="status" className="text-sm text-text-secondary">
                      This trace was made before transfers were counted by asset, so its totals may mix assets. Run it again.
                    </p>
                  )}
                  <FlowTracePaths tenantId={tenantId} traceId={traceId} />
                  <FlowTraceEvidence tenantId={tenantId} traceId={traceId} />
                </div>
              )}
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader><CardTitle>Recent Traces</CardTitle></CardHeader>
          <CardContent>
            {tracesLoading ? (
              <LoadingState lines={3} />
            ) : tracesError ? (
              <ErrorState title="Could not load traces" message={tracesError} onRetry={refetch} />
            ) : traceList.length === 0 ? (
              <EmptyState title="No traces yet" description="No trace has been run for this tenant." />
            ) : (
              <div className="flex flex-col gap-1">
                {traceList.map((t, i) => (
                  <Link
                    key={fmt(t.id) || i}
                    to={flowTraceDetailPath(fmt(t.id))}
                    className="flex items-center justify-between px-2 py-1.5 text-xs hover:bg-surface-raised rounded"
                  >
                    <span className="font-mono text-text-secondary">{fmt(t.anchor_entity_id)}</span>
                    <div className="flex gap-2">
                      <Badge variant="default">{fmt(t.direction)}</Badge>
                      {!!t.cycle_detected && <Badge variant="danger">Cycle</Badge>}
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </PermissionGate>
  );
}
