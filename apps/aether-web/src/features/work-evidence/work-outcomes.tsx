import { useState } from 'react';
import { Badge, EmptyState, ErrorState, LoadingState } from '@aether/ui';
import { useWorkEvidenceEnabled, useWorkOutcomes, type OutcomeGrouping, type OutcomeRow, type WorkOutcomes } from './use-work-evidence';

const GROUPINGS: Record<OutcomeGrouping, string> = { harness: 'Harness', model: 'Model', agent: 'Agent', campaign: 'Campaign' };

const NO_COST: Record<string, string> = {
  cost_not_complete: 'Not shown: some cases have no complete cost',
  no_accepted_case: 'No accepted case',
};

const money = (sums: Record<string, string>): string | null =>
  Object.entries(sums).map(([currency, value]) => `${value} ${currency}`).join(', ') || null;

function groupName(row: OutcomeRow, by: OutcomeGrouping): string {
  if (row.group === 'several') return `More than one ${GROUPINGS[by].toLowerCase()}`;
  if (row.group === 'not_reported') return by === 'campaign' ? 'No linked campaign' : 'Not reported';
  return row.group;
}

function ordersSaid({ count, not_verified: open, net, refunded }: OutcomeRow['orders']): string {
  if (count === 0) return '—';
  const back = Object.values(refunded).some(v => Number(v) !== 0) ? `, after ${money(refunded)} refunded` : '';
  const missing = open > 0 ? ` · ${open} of ${count} without a confirmed payment` : '';
  return `${money(net) ?? '—'}${back}${missing}`;
}

function failedSaid(row: { failed: number; decided: number }): string {
  return row.decided === 0 ? '—' : `${row.failed} of ${row.decided}`;
}

function Comparison({ found }: { found: WorkOutcomes }) {
  if (found.comparison.withheld) {
    return <p>Not compared: no kind of case has {found.comparison.minimum} decided cases in two groups.</p>;
  }
  return (
    <ul>
      {found.comparison.classes.map(c => (
        <li key={c.exception_class}>
          On {c.exception_class.replace(/_/g, ' ')} cases, failed: {c.groups.map(g => `${g.group} ${failedSaid(g)}`).join(' · ')}
        </li>
      ))}
    </ul>
  );
}

/** Agent cases side by side: accepted and failed, what an accepted one cost, and the orders they were about. */
export function WorkOutcomesPanel({ campaignId }: { campaignId?: string }) {
  const [by, setBy] = useState<OutcomeGrouping>('harness');
  const enabled = useWorkEvidenceEnabled();
  const { data, isLoading, error, refetch } = useWorkOutcomes(by, campaignId);
  if (!enabled) return null;
  const options = (Object.keys(GROUPINGS) as OutcomeGrouping[]).filter(g => !campaignId || g !== 'campaign');
  return (
    <div className="space-y-2 text-xs" data-testid="work-outcomes">
      <label className="flex items-center gap-2">
        Group by
        <select className="rounded border border-border-subtle bg-transparent px-2 py-1" value={by} onChange={e => setBy(e.target.value as OutcomeGrouping)}>
          {options.map(g => <option key={g} value={g}>{GROUPINGS[g]}</option>)}
        </select>
      </label>
      {isLoading && !data && <LoadingState lines={3} />}
      {error && <ErrorState title="Agent results are unavailable" message={error} onRetry={refetch} />}
      {data && data.groups.length === 0 && (
        <EmptyState title="No agent cases" description={campaignId ? 'No agent case is about an order that this campaign is credited with.' : 'No agent case has been recorded yet.'} />
      )}
      {data && data.groups.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left">
              <thead>
                <tr>{[GROUPINGS[by], 'Cases', 'Accepted', 'Failed', 'Cost per accepted case', 'Orders, net'].map(h => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {data.groups.map(row => (
                  <tr key={row.group} className="border-t border-border-subtle align-top">
                    <th scope="row" className="py-1 pr-3 font-normal">{groupName(row, by)}</th>
                    <td className="py-1 pr-3">{row.cases}{row.undecided > 0 && <> <Badge size="sm">{row.undecided} undecided</Badge></>}</td>
                    <td className="py-1 pr-3">{row.accepted}</td>
                    <td className="py-1 pr-3">{failedSaid(row)}</td>
                    <td className="py-1 pr-3">{row.cost === null ? '—' : row.cost.per_accepted ? money(row.cost.per_accepted) ?? '—' : NO_COST[row.cost.withheld ?? ''] ?? 'Not known'}</td>
                    <td className="py-1 pr-3">{ordersSaid(row.orders)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Comparison found={data} />
          {campaignId && (data.shared_with_other_campaigns ?? 0) > 0 && (
            <p>{data.shared_with_other_campaigns} of these cases are about orders that other campaigns are credited with too.</p>
          )}
          <p className="text-text-secondary">
            The cost includes the failed cases. This is what was observed: nobody assigned the cases at random, so it does not show that one group works better.
          </p>
        </>
      )}
    </div>
  );
}
