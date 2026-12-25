import { Card, CardContent, CardHeader, CardTitle, DataTable, EmptyState, LoadingState, useQuery } from '@aether/ui';
import { asList, asRecord, fmt } from '@aether-app/components/domain-intelligence';
import { api } from '@aether-app/lib/api/endpoints';

type Row = Record<string, unknown>;

const BLOCKED: Record<string, string> = {
  control_group_was_exposed: 'the control group met it too', group_on_both_sides: 'one group was on both sides', groups_not_recorded: 'it did not say who was in which group', groups_differed_before: 'the groups already differed before',
  no_control_group: 'it had no control group', no_treatment_group: 'nobody was in the tested group', no_difference_shown: 'the difference may be chance',
  period_not_set: 'its period was not set', person_in_both_groups: 'somebody was in both groups', some_records_have_no_time: 'some records have no time',
  too_few_groups: 'it had too few groups', too_few_outcomes: 'it had too few results', too_small_for_its_plan: 'it was smaller than planned',
};
const points = (n: unknown) => (typeof n === 'number' ? `${n > 0 ? '+' : ''}${(n * 100).toFixed(1)}` : '—');

/** What finished tests with a control group showed. Only these can speak of an effect. */
export function ControlTests() {
  const tests = useQuery({ key: 'experiments:complete', fetcher: () => api.experiments.finished(), staleTime: 30_000 });
  const rows = asList(tests.data).map(asRecord).filter(row => row.analysis);
  return (
    <Card>
      <CardHeader><CardTitle>Tests with a control group</CardTitle></CardHeader>
      <CardContent className="space-y-2">
        {tests.error ? <EmptyState title="Tests are unavailable" description={String(tests.error)} />
          : !tests.data ? <LoadingState lines={2} />
          : rows.length === 0 ? <EmptyState title="No finished tests" description="Without one, everything on this page is timing only and shows no effect." />
          : (
            <DataTable
              caption="Finished tests"
              columns={[
                { key: 'name', header: 'Test', render: (r: Row) => <span className="break-words">{fmt(r.name)}</span> },
                { key: 'difference', header: 'Difference, points', render: (r: Row) => {
                  const [low, high] = asList(asRecord(r.analysis).interval_95);
                  return `${points(asRecord(r.analysis).difference)}${low === undefined ? '' : ` (${points(low)} to ${points(high)})`}`;
                } },
                { key: 'claim', header: 'What it shows', render: (r: Row) => {
                  const said = asRecord(r.analysis);
                  return said.claim === 'effect_in_this_test' ? 'An effect in this test'
                    : `No effect shown: ${asList(said.blocked_by).map(b => BLOCKED[String(b)] ?? String(b).replace(/_/g, ' ')).join('; ')}`;
                } },
              ]}
              data={rows}
              keyExtractor={(r: Row) => String(r.experiment_id)}
            />
          )}
        <p className="text-xs text-text-secondary">A result holds for the people and the period of its test. It never shows that one member moved another.</p>
      </CardContent>
    </Card>
  );
}
