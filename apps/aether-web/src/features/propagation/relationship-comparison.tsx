import { DataTable, EmptyState, LoadingState, useQuery } from '@aether/ui';
import { asList, asRecord, fmt } from '@aether-app/components/domain-intelligence';
import { api } from '@aether-app/lib/api/endpoints';

type Row = Record<string, unknown>;
const DAYS = 14;
const LOOK_BACK = 90;

const STATES: Record<string, string> = {
  new: 'This relationship is new.', reactivated: 'This relationship had ended and came back.', ended: 'This relationship has ended.',
  dormant: 'This relationship is still there, but the first member has not entered anything lately.', unchanged: 'This relationship did not change in this time.',
  unknown: 'The records do not say when this relationship began, so nothing can be compared.',
};
const PERIODS: Record<string, string> = { before: 'Before', during: 'During', after: 'After' };
const REASONS: Record<string, string> = {
  too_few_opportunities: 'too few first entries to give a rate', no_relationship_on_record: 'no relationship on record',
  relationship_time_unknown: 'some records of the relationship have no time', some_contacts_are_not_linked_members: 'some contacts are not linked members',
  before_period_is_partial: 'the time before is not fully covered', during_period_is_partial: 'the time during it is not fully covered',
  after_period_is_partial: 'the time after is not fully covered',
};

export interface Pair { readonly source: string; readonly recipient: string; readonly until: string }

const percent = (rate: unknown) => (typeof rate === 'number' ? ` (${Math.round(rate * 100)}%)` : '');

/** One relationship over equal periods. It describes timing and says nothing about cause. */
export function RelationshipComparison({ pair }: { readonly pair: Pair }) {
  const end = new Date(pair.until);
  const found = useQuery({
    key: `propagation:relationship:${pair.source}:${pair.recipient}:${pair.until}`,
    fetcher: () => api.propagation.relationship({
      source: pair.source, recipient: pair.recipient, days: DAYS, window_end: end.toISOString(),
      window_start: new Date(end.getTime() - LOOK_BACK * 86_400_000).toISOString(),
    }),
  });
  if (found.error) return <EmptyState title="This comparison is unavailable" description={String(found.error)} />;
  if (!found.data) return <LoadingState lines={3} />;
  const data = asRecord(found.data);
  const reach = asRecord(data.reach);
  const reasons = asList(data.reasons).map(String);
  const periods = asList(data.periods).map(asRecord);
  return (
    <section aria-label="Comparison" className="space-y-2 text-sm">
      <h2 className="font-semibold text-text-primary break-words">{pair.recipient} after {pair.source}</h2>
      <p>{STATES[String(data.state)] ?? fmt(data.state)}</p>
      {periods.length > 0 && (
        <DataTable
          caption={`Periods of ${DAYS} days`}
          columns={[
            { key: 'name', header: 'Period', render: (p: Row) => PERIODS[String(p.name)] ?? fmt(p.name) },
            { key: 'followed', header: 'Entered after', render: (p: Row) => `${p.responses} of ${p.opportunities}${percent(p.response_rate)}` },
            { key: 'back', header: 'The other way', render: (p: Row) => `${p.responses_back} of ${p.opportunities_back}` },
            { key: 'others', header: 'Others they could see', render: (p: Row) => fmt(p.others_seen) },
          ]}
          data={periods}
          keyExtractor={(p: Row) => String(p.name)}
        />
      )}
      {typeof reach.together === 'number' && (
        <p>Their entries could be seen by {String(reach.source)} and {String(reach.recipient)} members, {String(reach.both)} of them the same: {String(reach.together)} together.</p>
      )}
      <p className="text-xs text-text-secondary">
        This compares timing. It does not show that one entry caused the other.
        {reasons.length > 0 && ` Limits: ${reasons.map(r => REASONS[r] ?? r.replace(/_/g, ' ')).join('; ')}.`}
      </p>
    </section>
  );
}
