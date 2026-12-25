import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Button, ErrorState, LoadingState, useQuery } from '@aether/ui';
import { useChoice360Enabled } from '../agent-patterns';
import { pageOf } from '../choice-360/api';
import { GapOwners } from './gap-owners';
import { fetchWork, workOf, type AgentRun, type Search } from './api';

const WORDS: Record<string, string> = {
  not_recorded: 'Not recorded', succeeded: 'Finished', failed: 'Failed', aborted: 'Stopped', started: 'Started',
  applied: 'Permission in force', not_in_force: 'Permission not in force', not_on_record: 'Permission not found',
  not_cited: 'No permission named', none: 'No permission named', for_another_agent: "Another agent's permission", unknown: 'Unknown',
  settled: 'Paid', authorized: 'Authorized, not paid', initiated: 'Started, not paid', mixed: 'Several, with different results',
  accepted: 'Accepted', rejected: 'Rejected', returned: 'Returned', reopened: 'Reopened', refunded: 'Refunded',
};
const GAPS: Record<string, string> = {
  person_not_recorded: 'Who this was for is not recorded.', several_people_named: 'The run names several people, so it is counted for none of them.',
  ending_not_recorded: 'How the run ended is not recorded.', amount_not_recorded: 'A payment has no recorded amount.',
  run_named_by_its_trace: 'The source gave no run ID, so its trace ID stands in for it.',
  facts_without_a_run: 'Some records name no run.', calls_without_a_version: 'Some calls do not say which version of the model ran.',
  moment_not_read_whole: 'Too many records share one moment to read them all. Some runs may be missing.',
  runs_not_read_whole: 'A run is too long to read whole. Its newest records are shown.',
};
const say = (words: Record<string, string>, key: string) => words[key] ?? key.replace(/_/g, ' ');
const LINK = 'break-all font-mono underline hover:no-underline';

const when = (at: string) => new Date(at).toLocaleString();
const person = ({ ref, state }: AgentRun['person']): ReactNode =>
  ref ? <Link className={LINK} to={`/users/${encodeURIComponent(ref)}`}>{ref}</Link>
    : state === 'withheld' ? 'You may not see who' : state === 'ambiguous' ? 'Several people are named' : 'Not recorded';

function Field({ name, children }: { name: string; children: ReactNode }) {
  return <div className="min-w-0"><dt className="text-text-secondary">{name}</dt><dd className="break-words text-text-primary">{children}</dd></div>;
}

function Run({ run, here }: { run: AgentRun; here: Search }) {
  const choices = useChoice360Enabled();
  const matched = new Set(run.matched);
  return (
    <li className="min-w-0 space-y-3 py-4 text-xs" data-testid="agent-run">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        {here.by === 'run'
          ? <h3 className="break-all font-mono text-sm text-text-primary">{run.run_id}</h3>
          : <h3 className="text-sm"><Link className={LINK} to={workOf({ by: 'run', from: run.run_id })}>{run.run_id}</Link></h3>}
        <span className="text-text-secondary"><time dateTime={run.started_at}>{when(run.started_at)}</time> to <time dateTime={run.last_at}>{when(run.last_at)}</time></span>
      </div>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field name="The run">{say(WORDS, run.states.invocation)}</Field>
        <Field name="Permission">{say(WORDS, run.states.authority)}</Field>
        <Field name="Payment">{say(WORDS, run.states.settlement)}</Field>
        <Field name="Result">{say(WORDS, run.states.outcome)}</Field>
        <Field name="Agent">{run.agent_ref ? <Link className={LINK} to={`/agents/${encodeURIComponent(run.agent_ref)}`}>{run.agent_ref}</Link> : 'Not recorded'}</Field>
        <Field name="For">{person(run.person)}</Field>
        {run.models.length > 0 && (
          <Field name="Model">
            {run.models.map(({ model, version }) => (
              <Link key={`${model}:${version}`} className={`${LINK} mr-2`} to={workOf({ by: 'model', from: model, version })}>{model}{version ? ` ${version}` : ''}</Link>
            ))}
          </Field>
        )}
        {run.parent_run_id && <Field name="Started by"><Link className={LINK} to={workOf({ by: 'run', from: run.parent_run_id })}>{run.parent_run_id}</Link></Field>}
      </dl>
      {run.effects.length > 0 && (
        <ul aria-label="Payments" className="space-y-1">
          {run.effects.map(effect => (
            <li key={effect.evidence} className="flex flex-wrap gap-x-3">
              <span className="text-text-primary">{effect.amount === null ? 'Amount not recorded' : `${effect.amount} ${effect.currency ?? '(currency not recorded)'}`}</span>
              <span className="text-text-secondary">{say(WORDS, effect.status)}</span>
              {effect.object && <span className="break-all font-mono text-text-secondary">{effect.object}</span>}
            </li>
          ))}
        </ul>
      )}
      {(run.tasks.length > 0 || run.actions.length > 0 || (choices && run.decisions.length > 0)) && (
        <p className="flex flex-wrap gap-x-4 gap-y-1">
          {run.tasks.map(task => <span key={task}>Task <Link className={LINK} to={workOf({ by: 'task', from: task })}>{task}</Link></span>)}
          {run.actions.map(action => <span key={action}>Action <Link className={LINK} to={`/executions/${encodeURIComponent(action)}?run=${encodeURIComponent(run.run_id)}`}>{action}</Link></span>)}
          {choices && run.agent_ref && run.decisions.map(decision => (
            <span key={decision}>Decision <Link className={LINK} to={pageOf({ decisionRef: decision, agent: run.agent_ref, run: run.run_id })}>{decision}</Link></span>
          ))}
        </p>
      )}
      {run.gaps.length > 0 && <ul aria-label="What is not known" className="space-y-1 text-text-secondary">{run.gaps.map(gap => <li key={gap}>{say(GAPS, gap)}</li>)}</ul>}
      <details>
        <summary className="cursor-pointer text-text-secondary">{run.evidence.length} records, {run.matched.length} matched your search</summary>
        <ul className="mt-1 space-y-1">
          {run.evidence.map(id => <li key={id} className="break-all font-mono text-text-secondary">{id}{matched.has(id) ? ' (matched)' : ''}</li>)}
        </ul>
      </details>
    </li>
  );
}

function Part({ search, before }: { search: Search; before: string | null }) {
  const [older, setOlder] = useState(false);
  const { data, isLoading, error, refetch } = useQuery({
    key: `agent-work:${JSON.stringify([search.by, search.from, search.version ?? null, before])}`,
    fetcher: () => fetchWork(search, before),
    staleTime: 30_000,
  });
  if (error) return <ErrorState title="Agent work could not be read" message="Its records are unavailable right now." onRetry={refetch} />;
  if (isLoading || !data) return <LoadingState lines={3} />;
  if (data === 'not_in_plan') return <p role="alert" className="text-sm text-text-secondary">The plan of this workspace does not include agent work.</p>;
  if (data === 'not_allowed') {
    return <p role="alert" className="text-sm text-text-secondary">Your role may not read {search.by === 'person' ? "which agent work was done for a person" : 'agent work'}. An admin of this workspace can change that.</p>;
  }
  return (
    <>
      {data.state === 'ambiguous' && <p role="status" className="text-sm text-text-primary">Several runs use this ID. They are listed apart, because the records do not say which one is meant.</p>}
      {data.runs.length > 0
        ? <ul className="divide-y divide-border-default">{data.runs.map(run => <Run key={JSON.stringify([run.run_id, run.agent_ref, run.deployment_id])} run={run} here={search} />)}</ul>
        : !data.next_before && <p className="text-sm text-text-secondary">{data.state === 'partial' ? 'There are records, but none of them names a run.' : before ? 'There are no older runs.' : 'No agent work was found for this exact ID.'}</p>}
      {data.gaps.length > 0 && <ul className="space-y-1 text-xs text-text-secondary">{data.gaps.map(gap => <li key={gap.kind}>{say(GAPS, gap.kind)} ({gap.count})</li>)}</ul>}
      <GapOwners owners={data.owners} />
      {data.next_before && (older
        ? <Part search={search} before={data.next_before} />
        : <Button variant="ghost" size="sm" onClick={() => setOlder(true)}>Show older runs</Button>)}
    </>
  );
}

/** The agent runs behind one exact reference. The same run shows the same facts wherever it is listed. */
export function AgentRuns(search: Search) {
  return <Part key={JSON.stringify(search)} search={search} before={null} />;
}

/** The same list as a section of an agent's, a person's or a run's own page. */
export function AgentRunsSection({ title, ...search }: Search & { readonly title: string }) {
  return (
    <section aria-label={title} className="min-w-0 space-y-2">
      <h2 className="text-sm font-medium text-text-primary">{title}</h2>
      <AgentRuns {...search} />
    </section>
  );
}
