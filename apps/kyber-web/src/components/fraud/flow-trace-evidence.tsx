import { Badge, ErrorState, LoadingState } from '@aether/ui';
import { useFlowTraceEvidence } from '@kyber/features/fraud/use-fraud';

interface Transfer { id: string; from: string; to: string; asset: string | null; amount: string | null; paths: string[]; disputes: string[] }
interface Dispute { id: string; amount: string | null; currency: string | null; transfers: string[]; paths: string[] }
interface Evidence {
  transfers: Transfer[];
  disputes: Dispute[];
  accounts: { id: string; findings: { id: string; about: string; claim: string }[] }[];
  disputed: Record<string, string | null>;
  explanations: { kind: string; state: string }[];
  missing: string[];
  steps_without_an_id: number;
}

const COULD_BE: Record<string, string> = {
  circular_funding: 'Money sent round in a circle',
  one_common_source: 'One account paying several others',
  coordinated_activity: 'Accounts acting together',
  same_market_move: 'Accounts reacting to the same market move',
};
const STATE: Record<string, string> = {
  found: 'Seen here', not_found: 'Not seen', not_known: 'Not known, the trace is partial',
  not_checked: 'Not checked', not_permitted: 'Not open to you',
};

const sums = (by: Record<string, string | null>) =>
  Object.entries(by).map(([unit, total]) => (total === null ? `an unknown amount of ${unit}` : `${total} ${unit}`)).join(' and ');

/** What is on record about the exact transfers of a trace. It never calls an account a fraud. */
export function FlowTraceEvidence({ tenantId, traceId }: { readonly tenantId: string; readonly traceId: string }) {
  const { data, isLoading, error } = useFlowTraceEvidence(tenantId, traceId);
  if (isLoading) return <LoadingState lines={3} />;
  if (error) return <ErrorState title="Could not load the evidence" message={error} />;
  const seen = data as Evidence | null;
  if (!seen) return null;
  const of = new Map(seen.transfers.map(t => [t.id, t]));
  const found = seen.accounts.filter(a => a.findings.length > 0);

  return (
    <section aria-label="Evidence on these transfers" className="flex flex-col gap-3 text-sm">
      <h3 className="font-medium text-text-primary">Evidence on these transfers</h3>
      {seen.disputes.length === 0 ? (
        <p className="text-text-secondary">No dispute is on record for these transfers.</p>
      ) : (
        <>
          <p className="text-text-secondary">
            {sums(seen.disputed)} disputed. Each dispute is counted once, however many paths it lies on. A dispute is not yet a final loss.
          </p>
          <ul className="flex flex-col gap-1">
            {seen.disputes.map(d => (
              <li key={d.id} className="text-text-secondary">
                {d.amount ?? 'Unknown amount'} {d.currency}, on{' '}
                {d.transfers.map(ref => `${of.get(ref)?.from ?? '?'} → ${of.get(ref)?.to ?? '?'}`).join(', ')}, in {d.paths.length}{' '}
                {d.paths.length === 1 ? 'path' : 'paths'}
              </li>
            ))}
          </ul>
        </>
      )}
      {found.length > 0 && (
        <ul className="flex flex-col gap-1">
          {found.map(a => (
            <li key={a.id}>
              <span className="font-mono">{a.id}</span>{' '}
              {[...new Set(a.findings.map(f => `${f.about} (${f.claim})`))].map(text => <Badge key={text} variant="warning">{text}</Badge>)}
            </li>
          ))}
        </ul>
      )}
      <p className="text-text-secondary">
        A finding belongs to the account it names, and not to its neighbours. A path shows where money could have gone. It does not show that a
        later payment used the same money.
      </p>
      <div>
        <h4 className="text-text-muted">What could explain the pattern</h4>
        <ul>
          {seen.explanations.map(e => <li key={e.kind}>{COULD_BE[e.kind] ?? e.kind}: {STATE[e.state] ?? e.state}</li>)}
        </ul>
      </div>
      {(seen.missing.length > 0 || seen.steps_without_an_id > 0) && (
        <p role="status">Some transfers of this trace can no longer be read, so evidence on them is missing here.</p>
      )}
    </section>
  );
}
