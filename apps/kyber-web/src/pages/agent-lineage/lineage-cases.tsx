import { useEffect, useState } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, DataTable, Input } from '@aether/ui';
import { api } from '@kyber/lib/api';

type AnyRecord = Record<string, any>;

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** Latest lineage reconcile per tenant (WO-10): failures first, then the most restated. */
export function LineageFleetCard() {
  const [fleet, setFleet] = useState<AnyRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.admin.kyber.agentLineageFleet()
      .then((data) => setFleet((data as AnyRecord) ?? {}))
      .catch((e) => setError(message(e)));
  }, []);
  const tenants = ((fleet?.tenants as AnyRecord[] | undefined) ?? []);
  return (
    <Card>
      <CardHeader><CardTitle>Lineage fleet</CardTitle></CardHeader>
      <CardContent>
        {error ? <p className="text-xs text-danger">Fleet unavailable: {error}</p> : (
          <DataTable data={tenants} keyExtractor={(r) => String(r.tenant_id)} columns={[
            { key: 'tenant', header: 'Tenant', render: r => <span className="font-mono">{String(r.tenant_id)}</span> },
            { key: 'last', header: 'Last reconcile', render: r => r.last_ok === false
              ? <Badge variant="danger">Failed ({String(r.last_error ?? 'error')})</Badge>
              : <Badge variant="success">OK</Badge> },
            { key: 'at', header: 'At', render: r => String(r.reconciled_at ?? '—') },
            { key: 'facts', header: 'Facts applied', render: r => String(r.facts_applied ?? '—') },
            { key: 'restated', header: 'Restatements', render: r => String(r.restatements ?? 0) },
          ]} emptyMessage="No lineage reconcile recorded yet" />
        )}
      </CardContent>
    </Card>
  );
}

const CONCLUSIONS: readonly [string, string][] = [
  ['dismissed', 'Dismiss'],
  ['needs_more_evidence', 'Needs more evidence'],
  ['confirmed_common_control', 'Confirm common control'],
];

/** Investigation cases for a tenant principal: open, then conclude each hypothesis. */
export function LineageCasesCard({ tenantId, principalId }: { readonly tenantId: string; readonly principalId: string }) {
  const [cases, setCases] = useState<AnyRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<Record<string, string>>({});
  const reload = () => {
    api.admin.kyber.agentLineageCases(tenantId)
      .then((data) => setCases((((data as AnyRecord)?.items as AnyRecord[]) ?? [])
        .filter((c) => c.principal_entity_id === principalId)))
      .catch((e) => setError(message(e)));
  };
  useEffect(reload, [tenantId, principalId]);

  const open = () => api.admin.kyber.agentLineageOpenCase(tenantId, principalId).then(reload).catch((e) => setError(message(e)));
  const conclude = (caseId: string, hypothesisId: string, conclusion: string) => {
    const refs = (evidence[hypothesisId] ?? '').split(',').map((r) => r.trim()).filter(Boolean);
    api.admin.kyber.agentLineageConclude(tenantId, caseId, hypothesisId, { conclusion, evidence_refs: refs })
      .then(reload).catch((e) => setError(message(e)));
  };

  return (
    <Card>
      <CardHeader><CardTitle>Investigation cases</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-center gap-3">
          <Button size="sm" variant="secondary" onClick={() => { void open(); }}>Open a case for this principal</Button>
          <span className="text-xs text-text-muted">A conclusion is recorded as reviewed; it never changes the lineage attribution.</span>
        </div>
        {error ? <p className="text-xs text-danger">{error}</p> : null}
        {cases.length === 0 ? <p className="text-xs text-text-muted">No case for this principal.</p> : cases.map((c) => (
          <div key={String(c.id)} className="rounded border border-border-default p-3 space-y-2">
            <div className="flex items-center gap-2 text-sm">
              <span className="font-mono">{String(c.id)}</span>
              <Badge variant={c.status === 'closed' ? 'default' : 'info'}>{String(c.status)}</Badge>
              <span className="text-text-muted text-xs">opened {String(c.opened_at)} by {String(c.opened_by)}</span>
            </div>
            {((c.hypotheses as AnyRecord[]) ?? []).map((h) => (
              <div key={String(h.hypothesis_id)} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-mono">{String(h.cluster_id)}</span>
                <Badge variant={h.state === 'verified' ? 'success' : 'warning'}>{String(h.state)}</Badge>
                <span>{String((h.basis ?? {}).member_count ?? '?')} agents</span>
                {h.conclusion ? (
                  <Badge variant="default">{String(h.conclusion.conclusion)} · {String(h.conclusion.reviewer)}</Badge>
                ) : c.status !== 'closed' ? (
                  <>
                    <Input aria-label={`Evidence refs for ${String(h.hypothesis_id)}`} placeholder="evidence refs, comma separated"
                      value={evidence[h.hypothesis_id] ?? ''}
                      onChange={(e) => setEvidence({ ...evidence, [h.hypothesis_id]: e.target.value })} />
                    {CONCLUSIONS.map(([value, label]) => (
                      <Button key={value} size="sm" variant="ghost" onClick={() => conclude(String(c.id), String(h.hypothesis_id), value)}>{label}</Button>
                    ))}
                  </>
                ) : null}
              </div>
            ))}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
