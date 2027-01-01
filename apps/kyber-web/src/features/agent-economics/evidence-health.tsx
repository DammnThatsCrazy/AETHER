/** One tenant's agent economics records, in counts and codes. The server sends no amount, name or account. */
import { Card, CardContent, CardHeader, CardTitle, EmptyState, LoadingState, useQuery } from '@aether/ui';
import { z } from 'zod';
import { ForTenant } from '@kyber/components/fraud/for-tenant';
import { restClient, RestClientError } from '@kyber/lib/api/rest/client';

const counts = z.record(z.string(), z.number());
const healthSchema = z.object({
  records: counts, revisions: z.number(), corrected: z.number(), withdrawn: z.number(), verification: counts,
  synthetic: z.number(), last_recorded_at: z.string().nullable(), snapshots: counts, reading: z.string(),
  digest: z.string().optional(), scopes: counts.optional(), gaps: counts.optional(), set_aside: counts.optional(),
  gap_text: z.record(z.string(), z.string()).optional(), sources: counts, replay: counts,
  reporting_lag: z.object({ records: z.number(), median_days: z.number().nullable(), longest_days: z.number().nullable() }),
});

const REPLAY = { matches: 'Same answer again', differs: 'A different answer', cannot_rebuild: 'Cannot be rebuilt' };
const SOURCES = { recent: 'Reported lately', quiet: 'Gone quiet' };

const plain = (code: string) => code.replace(/_/g, ' ');

function Counts({ title, of, text = {}, none }: { title: string; of: Record<string, number> | undefined; text?: Record<string, string>; none: string }) {
  const rows = Object.entries(of ?? {});
  return (
    <section aria-label={title} className="space-y-1 text-xs">
      <h3 className="font-medium text-text-primary">{title}</h3>
      {rows.length === 0 ? <p className="text-text-muted">{none}</p> : rows.map(([code, n]) => (
        <div key={code} className="flex justify-between gap-3"><span className="text-text-secondary">{text[code] ?? plain(code)}</span><span className="tabular-nums">{n}</span></div>
      ))}
    </section>
  );
}

function Health({ tenantId }: { tenantId: string }) {
  const { data, isLoading, error } = useQuery<z.infer<typeof healthSchema> | 'off'>({
    key: `agent-economics-health:${tenantId}`,
    fetcher: () => restClient.get('/v1/work-evidence/economics/diagnostics', healthSchema).catch((e: unknown) => {
      if (e instanceof RestClientError && e.status === 404) return 'off' as const;
      throw e;
    }),
  });
  if (isLoading) return <LoadingState lines={4} />;
  if (data === 'off') {
    return <EmptyState title="Not on for this tenant" description="Turn on the feature and add the tenant to the allowed list first." />;
  }
  if (error || !data) return <EmptyState title="Unable to load the record counts" description={error ?? 'No answer came back.'} />;
  return (
    <div className="space-y-4">
      <p className="text-xs text-text-secondary">
        {data.revisions} revisions stored, {data.corrected} corrected, {data.withdrawn} withdrawn, {data.synthetic} from a sample.
        {data.last_recorded_at ? ` Last one ${data.last_recorded_at.slice(0, 16).replace('T', ' ')} UTC.` : ' Nothing has arrived yet.'}
        {data.reading !== 'available' && ` The totals could not be worked out: ${plain(data.reading)}.`}
        {data.reporting_lag.median_days !== null && ` A record usually arrives ${data.reporting_lag.median_days} days after the event. The slowest took ${data.reporting_lag.longest_days}.`}
      </p>
      <div className="grid gap-5 md:grid-cols-3">
        <Counts title="Records by kind" of={data.records} none="No records." />
        <Counts title="How they were checked" of={data.verification} none="No records." />
        <Counts title="Answers by scope" of={data.scopes} none="No answers yet." />
        <Counts title="What is missing" of={data.gaps} text={data.gap_text ?? {}} none="Nothing is missing." />
        <Counts title="Set aside" of={data.set_aside} none="Nothing was set aside." />
        <Counts title="Kept results" of={data.snapshots} none="None kept." />
        <Counts title="Sources" of={data.sources} text={SOURCES} none="No source has reported." />
        <Counts title="Kept results worked out again" of={data.replay} text={REPLAY} none="None kept." />
      </div>
      {data.digest && <p className="break-all font-mono text-[11px] text-text-muted">{data.digest}</p>}
    </div>
  );
}

export function AgentEconomicsHealth() {
  return (
    <Card data-testid="agent-economics-health">
      <CardHeader><CardTitle>Agent economics records</CardTitle></CardHeader>
      <CardContent><ForTenant>{tenantId => <Health tenantId={tenantId} />}</ForTenant></CardContent>
    </Card>
  );
}
