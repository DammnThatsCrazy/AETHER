import { useState } from 'react';
import { Badge, Button, DataTable, EmptyState, ErrorState, LoadingState, useQuery } from '@aether/ui';
import { z } from 'zod';
import { Instant } from '@aether-app/components/instant';
import { api } from '@aether-app/lib/api/endpoints';

const word = z.string().nullable().default(null);
const link = z.object({
  predicate: z.string(), source: word, basis: word, definition_version: word, model_version: word,
  source_event_id: word, valid_from: word, valid_to: word, recorded_at: word,
}).passthrough();
const page = z.object({
  members: z.array(z.object({
    entity_id: z.string(), entity_type: z.string(), label: z.string(),
    membership_confidence: z.number().nullable(), joined_at: word, links: z.array(link).default([]),
  })),
  meta: z.object({ total: z.number(), cursor: word, as_of: z.string(), partial: z.boolean() }),
});
type Member = z.infer<typeof page>['members'][number];

/** Where a membership came from, or that nobody recorded it. */
const origin = ({ links }: Member) => {
  const said = links.flatMap(l => [l.source, l.basis?.replace(/_/g, ' '), l.model_version && `model ${l.model_version}`,
    l.definition_version && `definition ${l.definition_version}`, l.source_event_id && `event ${l.source_event_id}`]).filter(Boolean);
  return said.length ? [...new Set(said)].join(', ') : 'Not recorded';
};

const COLUMNS = [
  { key: 'label', header: 'Label', render: (m: Member) => <span className="inline-block min-w-40 break-all font-mono text-xs text-text-primary">{m.label}</span> },
  { key: 'entity_type', header: 'Type', render: (m: Member) => <Badge size="sm">{m.entity_type}</Badge> },
  { key: 'confidence', header: 'Confidence', render: (m: Member) => <span className="text-xs">{m.membership_confidence === null ? 'Not recorded' : `${Math.round(m.membership_confidence * 100)}%`}</span> },
  { key: 'joined_at', header: 'Joined', render: (m: Member) => <span className="text-xs text-text-secondary">{m.joined_at ? <Instant at={m.joined_at} dayOnly /> : 'Not recorded'}</span> },
  { key: 'origin', header: 'Recorded by', render: (m: Member) => <span className="break-words text-xs text-text-secondary">{origin(m)}</span> },
];

function Part({ clusterId, tenantId, asOf, cursor, shown }: {
  readonly clusterId: string; readonly tenantId: string; readonly asOf: string; readonly cursor?: string; readonly shown: number;
}) {
  const [more, setMore] = useState(false);
  const { data, isLoading, error, refetch } = useQuery({
    key: `cluster-members:${JSON.stringify([tenantId, clusterId, asOf, cursor ?? null])}`,
    fetcher: async () => {
      const said = await api.clusters.members(clusterId, { tenant_id: tenantId, limit: 200, ...(cursor ? { cursor } : asOf ? { as_of: asOf } : {}) }) as { data?: unknown };
      return page.parse(said.data ?? said);
    },
  });
  if (error) return <ErrorState title="Members could not be read" message="The list is unavailable right now." onRetry={refetch} />;
  if (isLoading || !data) return <LoadingState lines={3} />;
  const { members, meta } = data;
  const count = shown + members.length;
  if (!count) return <EmptyState title="No members" description={asOf ? 'This cluster had no members then.' : 'No entity members found for this cluster.'} />;
  return (
    <>
      {!cursor && <p className="text-xs text-text-secondary">{meta.total} member{meta.total === 1 ? '' : 's'} on <Instant at={meta.as_of} /></p>}
      {!cursor && meta.partial && <p role="status" className="text-xs text-text-secondary">Some links lead to records that no longer exist or that you may not see. They are not counted.</p>}
      <DataTable<Member> columns={COLUMNS} data={members} keyExtractor={m => m.entity_id} />
      {meta.cursor && (more
        ? <Part clusterId={clusterId} tenantId={tenantId} asOf={asOf} cursor={meta.cursor} shown={count} />
        : <Button variant="ghost" size="sm" onClick={() => setMore(true)}>Show more ({meta.total - count} left)</Button>)}
    </>
  );
}

/** Everybody in the cluster now, or on an earlier day. */
export function ClusterMembersTab({ clusterId, tenantId }: { readonly clusterId: string; readonly tenantId: string }) {
  const [on, setOn] = useState('');
  const asOf = on ? new Date(`${on}T23:59:59.999`).toISOString() : '';
  return (
    <div className="space-y-2">
      <label className="flex w-fit flex-wrap items-center gap-2 text-xs text-text-secondary">
        Members at the end of
        <input type="date" value={on} max={new Date().toISOString().slice(0, 10)} onChange={e => setOn(e.target.value)}
          className="h-8 rounded-md border border-border-default bg-surface-default px-2 text-text-primary" />
      </label>
      <Part key={`${clusterId}:${asOf}`} clusterId={clusterId} tenantId={tenantId} asOf={asOf} shown={0} />
    </div>
  );
}
