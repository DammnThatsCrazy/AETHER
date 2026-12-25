/**
 * Campaign 360 conversion drill-down (v1.1 Workstream D, flag `attribution_graph_v1`).
 *
 * Reads the one conversion reader the API, MCP and CLI share: the list of
 * conversions credited to this campaign in the page window and model, and,
 * for the selected one, every credit on its active run, its money, the agent
 * proof and the gaps. A failed or model-mismatched read says so; it never
 * shows zero.
 */
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState } from '@aether/ui';
import { useAttributedConversions, useConversionExplanation } from './use-campaign-360';

type AnyRecord = Record<string, unknown>;

const rec = (value: unknown): AnyRecord => (value && typeof value === 'object' && !Array.isArray(value) ? value as AnyRecord : {});
const list = (value: unknown): AnyRecord[] => (Array.isArray(value) ? value.filter((v) => v && typeof v === 'object') as AnyRecord[] : []);
const str = (value: unknown, fallback = '—'): string => (value === null || value === undefined || value === '' ? fallback : String(value));
const money = (amount: unknown, currency: unknown): string => (amount == null ? '—' : `${String(amount)} ${str(currency, '')}`.trim());

const UNAVAILABLE_COPY: Record<string, string> = {
  no_run_for_model: 'No attribution run for this model covers this conversion.',
  attribution_read_failed: 'The attribution store could not be read. This is not zero.',
  run_incomplete: 'The attribution run for this conversion has not completed.',
  conversion_row_missing: 'The record of this conversion is missing, but its credit is still counted.',
};

export function AttributionDrilldown({ campaignId, model, timeStart, timeEnd }: {
  campaignId: string;
  model: string;
  timeStart?: string;
  timeEnd?: string;
}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const selected = searchParams.get('conversion');
  // The server cursor is bound to campaign, model and window: start over when they change.
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  useEffect(() => { setCursor(undefined); }, [campaignId, model, timeStart, timeEnd]);
  const { data, loading, error } = useAttributedConversions(campaignId, {
    model,
    ...(timeStart ? { start_date: timeStart } : {}),
    ...(timeEnd ? { end_date: timeEnd } : {}),
    ...(cursor ? { cursor } : {}),
  });

  const select = (conversionId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set('conversion', conversionId);
    setSearchParams(next, { replace: true });
  };

  const page = rec(data);
  const conversions = list(page.conversions);
  return (
    <div className="space-y-4">
      <Card data-testid="attribution-drilldown">
        <CardHeader><CardTitle className="text-sm">Attributed conversions</CardTitle></CardHeader>
        <CardContent>
          {loading && <LoadingState lines={3} />}
          {!loading && (error || page.state === 'unavailable') && (
            <ErrorState title="Conversions unavailable" message={error ?? 'The attribution store could not be read. This is not zero.'} />
          )}
          {!loading && !error && page.state !== 'unavailable' && conversions.length === 0 && (
            <EmptyState title="No attributed conversions" description={page.state === 'no_run_for_model'
              ? 'No attribution run uses this model in the window.'
              : 'No conversion in this window has an active credit for this campaign.'} />
          )}
          {conversions.length > 0 && (
            <ul className="divide-y divide-border-subtle">
              {conversions.map((c) => {
                const id = str(c.conversion_id);
                return (
                  <li key={id}>
                    <button
                      type="button"
                      className="w-full text-left py-2 text-xs flex justify-between gap-2 hover:bg-surface-overlay"
                      aria-pressed={selected === id}
                      onClick={() => select(id)}
                    >
                      <span className="font-mono">{id}</span>
                      <span className="text-text-muted">{str(c.occurred_at)}</span>
                      <span>weight {str(c.campaign_weight)}</span>
                      <span>{money(c.attributed_net, c.currency)}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {(cursor || typeof page.next_cursor === 'string') && (
            <div className="flex gap-2 pt-2 text-xs">
              {cursor && (
                <button type="button" className="underline" onClick={() => setCursor(undefined)}>First conversions</button>
              )}
              {typeof page.next_cursor === 'string' && page.next_cursor && (
                <button type="button" className="underline" onClick={() => setCursor(String(page.next_cursor))}>
                  Next conversions
                </button>
              )}
            </div>
          )}
        </CardContent>
      </Card>
      {selected && <ConversionExplanation campaignId={campaignId} conversionId={selected} model={model} />}
    </div>
  );
}

export function ConversionExplanation({ campaignId, conversionId, model }: {
  campaignId: string;
  conversionId: string;
  model: string;
}) {
  const { data, loading, error } = useConversionExplanation(campaignId, conversionId, { model });
  const graphHref = `/graph?overlay=campaign&campaign=${encodeURIComponent(campaignId)}&conversion=${encodeURIComponent(conversionId)}&attribution_model=${encodeURIComponent(model)}`;
  const d = rec(data);
  const conversion = rec(d.conversion);
  const amounts = d.conversion && conversion.money ? rec(conversion.money) : null;
  const proof = d.proof ? rec(d.proof) : null;
  const chain = proof ? rec(proof.chain) : {};
  const task = chain.task ? rec(chain.task) : null;
  const principal = task?.declared_principal ? rec(task.declared_principal) : null;
  const gaps = [...list(d.gaps), ...(proof ? list(proof.gaps) : [])];

  return (
    <Card data-testid="conversion-explanation">
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="text-sm">Conversion {conversionId}</CardTitle>
        <Link className="text-xs underline" to={graphHref}>Open in graph</Link>
      </CardHeader>
      <CardContent className="space-y-4 text-xs">
        {loading && <LoadingState lines={4} />}
        {!loading && error && <ErrorState title="Explanation unavailable" message={error} />}
        {!loading && !error && d.state === 'unavailable' && (
          <p className="text-warning">{UNAVAILABLE_COPY[str(d.reason, '')] ?? `Unavailable: ${str(d.reason)}`}</p>
        )}
        {!loading && !error && d.state === 'available' && (
          <>
            {amounts && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div>Gross <strong>{money(amounts.gross, amounts.currency)}</strong></div>
                <div>Refund <strong>{money(amounts.refund, amounts.currency)}</strong></div>
                <div>Chargeback <strong>{money(amounts.chargeback, amounts.currency)}</strong></div>
                <div>Net <strong>{money(amounts.net, amounts.currency)}</strong></div>
              </div>
            )}
            <div className="text-text-muted">
              Model <strong>{str(rec(d.run).model_type)}</strong> · run {str(rec(d.run).attribution_run_id)}
            </div>
            <table className="w-full">
              <thead>
                <tr className="text-left text-text-muted">
                  <th>Campaign</th><th>Channel</th><th>Touch</th><th>Weight</th><th>Gross</th><th>Net</th>
                </tr>
              </thead>
              <tbody>
                {list(d.credits).map((c) => (
                  <tr
                    key={str(c.credit_id)}
                    data-testid="credit-row"
                    data-this-campaign={c.this_campaign === true ? 'true' : 'false'}
                    className={c.this_campaign === true ? 'font-semibold bg-accent/10' : ''}
                  >
                    <td>{str(c.campaign_id)}{c.this_campaign === true ? ' (this campaign)' : ''}</td>
                    <td>{str(c.channel)}</td>
                    <td className="font-mono">{c.touchpoint_id
                      ? <Link className="underline" to={`${graphHref}&focus=${encodeURIComponent(String(c.touchpoint_id))}`}>{str(c.touchpoint_id)}</Link> : '—'}</td>
                    <td>{str(c.weight)}</td>
                    <td>{money(c.gross, c.currency)}</td>
                    <td>{money(c.net, c.currency)}</td>
                  </tr>
                ))}
                <tr className="text-text-muted">
                  <td>Unattributed</td><td /><td /><td>{str(d.unattributed_weight)}</td><td /><td />
                </tr>
              </tbody>
            </table>
            {proof && (
              <div className="space-y-1">
                <div>
                  Agent proof{' '}
                  <Badge size="sm">{proof.state === 'proven' ? 'Proven' : proof.state === 'unavailable' ? 'Unavailable' : 'Not proven'}</Badge>
                </div>
                {list(chain.proven_links).map((link) => (
                  <div key={str(link.verdict_id)} className="font-mono text-text-muted">
                    {str(link.key_kind)} · {str(link.evidence_class)}
                  </div>
                ))}
                {principal && (
                  <div>
                    Principal named by the agent: <strong>{str(principal.ref)}</strong> (declared, not proof)
                  </div>
                )}
              </div>
            )}
            {gaps.length > 0 && (
              <ul className="list-disc pl-4 text-warning">
                {gaps.map((gap, i) => <li key={`${str(gap.code)}-${i}`}>{str(gap.detail ?? gap.code)}{gap.remedy ? ` ${str(gap.remedy)}` : ""}</li>)}
              </ul>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
