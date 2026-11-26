import { useState } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, DataTable, EmptyState, ErrorState, LoadingState } from '@aether/ui';
import { PageWrapper } from '@kyber/components/layout';
import { useGraphHistoryFleet, useGraphHistoryTenant } from '@kyber/features/graph-history';

type Row = Record<string, unknown>;

const TITLE = 'Graph History';

function Metric({ label, value }: { readonly label: string; readonly value: unknown }) {
  return <Card><CardContent><div className="text-xs text-text-muted font-mono">{label}</div><div className="mt-1 text-2xl font-semibold text-text-primary">{String(value ?? 0)}</div></CardContent></Card>;
}

function RunBadge({ passed }: { readonly passed: unknown }) {
  if (passed === true) return <Badge variant="success">Passed</Badge>;
  if (passed === false) return <Badge variant="danger">Failed</Badge>;
  return <Badge variant="default">No run</Badge>;
}

function TenantDetail({ tenantId }: { readonly tenantId: string }) {
  const { data, loading, error, queued, runParity } = useGraphHistoryTenant(tenantId);
  if (loading) return <LoadingState lines={4} />;
  if (error) return <ErrorState title="Unable to load tenant history health" message={error} />;
  if (!data) return null;
  const gateway = (data.gateway as Row | undefined) ?? {};
  const last = (data.last_parity as Row | null) ?? null;
  const promotion = (data.promotion as Row | null) ?? null;
  const checkpoints = (data.checkpoints as Row[] | undefined) ?? [];
  const blocking = (data.blocking as string[] | undefined) ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        {data.ready ? <Badge variant="success">Reconstruction ready</Badge> : <Badge variant="warning">Not ready</Badge>}
        <span className="text-sm text-text-secondary">Gateway {String(gateway.effective_mode ?? '—')} (global {String(gateway.global_mode ?? '—')}, auto-enforce {gateway.auto_enforce_on_parity ? 'on' : 'off'})</span>
        <Button size="sm" variant="secondary" onClick={() => { void runParity(); }}>Run parity now</Button>
        {queued ? <span className="text-xs text-text-muted font-mono">Parity job queued: {queued}</span> : null}
      </div>
      {blocking.length > 0 ? (
        <div className="flex flex-wrap gap-2">{blocking.map((b) => <Badge key={b} variant="warning">{b}</Badge>)}</div>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Last parity run</CardTitle></CardHeader>
          <CardContent className="space-y-1 text-sm text-text-secondary">
            {last ? (
              <>
                <div className="flex items-center gap-2"><RunBadge passed={last.passed} /><span>{String(last.ran_at ?? '')}</span></div>
                <div>Ledger rows: {String(last.ledger_rows ?? 0)} · last offset {String(last.last_offset ?? '—')}</div>
                <div>Parity verified: {String(Boolean(last.parity_verified))} · digest verified: {String(Boolean(last.digest_verified))}{last.truncated ? ' · truncated' : ''}</div>
                <div>Runs: {String(last.runs ?? 0)} · consecutive failures: {String(last.consecutive_failures ?? 0)}</div>
              </>
            ) : <EmptyState title="No parity run yet" description="Run parity to verify this tenant's projection against its ledger." />}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Gateway promotion</CardTitle></CardHeader>
          <CardContent className="space-y-1 text-sm text-text-secondary">
            {promotion ? (
              <>
                <div>Promoted: {String(promotion.promoted_at ?? '—')}</div>
                <div>Last verified: {String(promotion.last_verified_at ?? '—')}</div>
                {promotion.last_parity_failed ? <div className="text-danger">A parity run failed after promotion: something wrote around the gateway.</div> : null}
              </>
            ) : <div>Not promoted. The tenant follows the global gateway mode.</div>}
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader><CardTitle>Replay checkpoints</CardTitle></CardHeader>
        <CardContent>
          <DataTable data={checkpoints} keyExtractor={(r) => String(r.checkpoint_id ?? r.ledger_offset ?? 'checkpoint')} columns={[
            { key: 'offset', header: 'Ledger offset', render: r => String(r.ledger_offset ?? '—') },
            { key: 'rows', header: 'Rows', render: r => String(r.row_count ?? '—') },
            { key: 'created', header: 'Created', render: r => String(r.created_at ?? '—') },
          ]} emptyMessage={data.checkpoint_read_error ? `Checkpoints unavailable (${String(data.checkpoint_read_error)})` : 'No replay checkpoints'} />
        </CardContent>
      </Card>
    </div>
  );
}

export function GraphHistoryPage() {
  const { data, loading, error } = useGraphHistoryFleet();
  const [selected, setSelected] = useState<string | null>(null);
  if (loading) return <PageWrapper title={TITLE}><LoadingState lines={8} /></PageWrapper>;
  if (error) return <PageWrapper title={TITLE}><ErrorState title="Unable to load graph history" message={error} /></PageWrapper>;

  const totals = data.totals;
  return (
    <PageWrapper title={TITLE} subtitle="Whether each tenant's graph history is the truth its projection serves: parity runs, gateway enforcement and replay checkpoints.">
      <div className="grid gap-4 md:grid-cols-4">
        <Metric label="Tenants" value={totals.tenants} />
        <Metric label="Promoted to enforce" value={totals.promoted} />
        <Metric label="Last run failed" value={totals.failing} />
        <Metric label="Failed after promotion" value={totals.failed_after_promotion} />
      </div>
      <Card className="mt-4">
        <CardHeader><CardTitle>Tenants</CardTitle></CardHeader>
        <CardContent>
          <DataTable data={data.tenants} keyExtractor={(r) => String(r.tenant_id)} columns={[
            { key: 'tenant', header: 'Tenant', render: r => <button type="button" className="font-mono text-left underline-offset-2 hover:underline" onClick={() => setSelected(String(r.tenant_id))}>{String(r.tenant_id)}</button> },
            { key: 'last', header: 'Last run', render: r => <RunBadge passed={r.last_run_passed} /> },
            { key: 'at', header: 'Ran at', render: r => String(r.last_run_at ?? '—') },
            { key: 'failures', header: 'Consecutive failures', render: r => String(r.consecutive_failures ?? 0) },
            { key: 'promoted', header: 'Gateway', render: r => r.failed_after_promotion ? <Badge variant="danger">Failed after promotion</Badge> : r.promoted ? <Badge variant="success">Enforce</Badge> : <Badge variant="default">Global mode</Badge> },
          ]} emptyMessage="No parity runs or promotions yet" />
        </CardContent>
      </Card>
      {selected ? (
        <Card className="mt-4">
          <CardHeader><CardTitle>Tenant {selected}</CardTitle></CardHeader>
          <CardContent><TenantDetail tenantId={selected} /></CardContent>
        </Card>
      ) : null}
    </PageWrapper>
  );
}
