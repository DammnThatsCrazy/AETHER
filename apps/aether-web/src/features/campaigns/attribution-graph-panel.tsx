/**
 * The graph page's campaign attribution overlay (flag `attribution_graph_v1`).
 *
 * Loads the server's attribution_v1 view for a campaign (and optionally one
 * conversion) and lists its edges by layer. Edges the server marks
 * counted: false (cross-source correlation, credits) are shown but labelled.
 * Selecting an edge shows its evidence, timestamp and source.
 */
import { useState } from 'react';
import { Badge, Button, ErrorState, LoadingState, useQuery } from '@aether/ui';
import { api } from '@aether-app/lib/api/endpoints';

type AnyRecord = Record<string, unknown>;

const rec = (value: unknown): AnyRecord => (value && typeof value === 'object' && !Array.isArray(value) ? value as AnyRecord : {});
const list = (value: unknown): AnyRecord[] => (Array.isArray(value) ? value.filter((v) => v && typeof v === 'object') as AnyRecord[] : []);
const str = (value: unknown, fallback = '—'): string => (value === null || value === undefined || value === '' ? fallback : String(value));

export function AttributionGraphPanel({ campaignId, conversionId }: { campaignId: string; conversionId: string | null }) {
  // The cursor and selection belong to one campaign and conversion; the server
  // refuses a cursor minted for another, so they never carry across.
  const scope = `${campaignId}:${conversionId ?? ''}`;
  const [paging, setPaging] = useState<{ scope: string; cursor?: string; selected: string | null }>({ scope, selected: null });
  const current = paging.scope === scope ? paging : { scope, selected: null };
  const cursor = current.cursor;
  const selected = current.selected;
  const setCursor = (next: string) => setPaging({ scope, cursor: next, selected: null });
  const setSelected = (id: string) => setPaging({ ...current, selected: id });
  const { data, isLoading, error } = useQuery({
    key: `campaign-attribution-graph:${campaignId}:${conversionId ?? ''}:${cursor ?? ''}`,
    fetcher: () => api.campaigns.attributionGraph(campaignId, {
      ...(conversionId ? { conversion_id: conversionId } : {}),
      ...(cursor ? { continuation_token: cursor } : {}),
    }),
  });
  const view = rec(data);
  const edges = list(view.edges);
  const layerCounts = rec(view.layer_counts);
  const edge = edges.find((e) => e.id === selected) ?? null;

  return (
    <section data-testid="attribution-graph-panel" className="border border-border-default rounded-md p-3 space-y-2 text-xs">
      <header className="flex items-center gap-2 flex-wrap">
        <strong>Attribution view</strong>
        <code className="font-mono">{campaignId}</code>
        {conversionId && <code className="font-mono">{conversionId}</code>}
        <span className="text-text-muted">
          {Object.entries(layerCounts).map(([layer, count]) => `${layer}: ${String(count)}`).join(' · ') || 'No counted edges'}
        </span>
      </header>
      {isLoading && <LoadingState lines={3} />}
      {!isLoading && error && <ErrorState title="Attribution view unavailable" message={String(error)} />}
      {!isLoading && !error && view.state === 'unavailable' && (
        <p className="text-warning">Attribution view unavailable: {str(view.reason)}</p>
      )}
      {edges.length > 0 && (
        <ul className="divide-y divide-border-subtle">
          {edges.map((e) => (
            <li key={str(e.id)}>
              <button type="button" className="w-full text-left py-1 flex gap-2" onClick={() => setSelected(str(e.id))}>
                <span className="font-mono">{str(e.type)}</span>
                <span>{str(e.source)} → {str(e.target)}</span>
                <Badge size="sm">{str(e.layer, 'credit')}</Badge>
                {e.counted === false && <span className="text-text-muted">not counted</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
      {edge && (
        <div data-testid="attribution-edge-detail" className="p-2 rounded bg-surface-raised space-y-1">
          <div>Source {str(edge.source)} → target {str(edge.target)}</div>
          <div>Valid from {str(edge.valid_from)}</div>
          <div>Evidence {Array.isArray(edge.evidence) && edge.evidence.length ? edge.evidence.map(String).join(', ') : 'none recorded'}</div>
        </div>
      )}
      {view.truncated === true && typeof view.continuation_token === 'string' && (
        <Button size="sm" variant="ghost" onClick={() => setCursor(view.continuation_token as string)}>Next page</Button>
      )}
      <p className="text-text-muted">As of {str(view.as_of)}</p>
    </section>
  );
}
