import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { GapOwners } from '../agent-work/gap-owners';
import { Button, DataTable, EmptyState, ErrorState, Input, LoadingState, Select, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { useLastAnswer } from '@aether-app/lib/use-last-answer';
import { pageOf } from '../choice-360/api';
import { reasonFor } from '../choice-360/words';
import { plural } from '../flight-recorder/model';
import { ABOUT, fetchPattern, patternsOf, type About, type Answers, type Rate } from './api';

const NAMES: Record<About, string> = {
  selection: 'Selection', instructions: 'Standing instructions', corrections: 'Corrections', dependencies: 'Shared causes', commitments: 'Outside commitments', assignments: 'Who agents work for',
};
const INTRO: Record<About, string> = {
  selection: 'How options came to be used, and what replaced them. Only decisions that Aether observed are counted.',
  instructions: 'One request that sets work off many times. Aether shows what ran and under which permission. It stops nothing.',
  corrections: 'Which work relied on a version of a source that was replaced later. A later use is shown as recorded, not as caused by anything.',
  dependencies: 'Agents that share a provider, model or rule met one common cause. That is not many separate endorsements.',
  commitments: 'Work agreed with somebody outside. Delivery, acceptance, dispute and payment are recorded apart, and none proves another.',
  assignments: 'How many people the agents worked for. Two people who share an agent are not tied to each other by it. People are counted and never named.',
};
const FILTERS: Record<About, readonly string[]> = {
  selection: ['option', 'agent', 'from', 'to'], instructions: ['from', 'to'], corrections: ['from', 'to'], dependencies: ['used', 'from', 'to'], commitments: ['from', 'to'], assignments: ['agent', 'after', 'from', 'to'],
};
const EMPTY: Record<About, (data: never) => boolean> = {
  selection: (data: Answers['selection']) => !data.decisions, instructions: (data: Answers['instructions']) => !data.instructions.length && !data.unlinked && !data.began_earlier,
  corrections: (data: Answers['corrections']) => !data.sources.length && !data.not_named, dependencies: (data: Answers['dependencies']) => !data.tasks.all && !data.tasks.began_earlier,
  commitments: (data: Answers['commitments']) => !data.commitments.length, assignments: (data: Answers['assignments']) => !data.tasks.all && !data.tasks.began_earlier,
};

const LEFT_OUT: Record<string, string> = {
  basis_not_recorded: 'without a recorded basis', default: 'used by default', eligibility_not_recorded: 'without a recorded check', fallback: 'used as a fallback',
  follow_up_not_over: 'still in the follow-up period', follow_up_not_recorded: 'without a recorded end', forced: 'required', list_not_complete: 'with an incomplete list of options',
  no_follow_up: 'without later work on record', not_decided: 'without a decision', only_eligible: 'with one allowed option', option_not_eligible: 'where a check did not allow it',
  retrieved_only: 'that only read it', several_chosen: 'with several choices',
};
const WITHHELD: Record<string, string> = {
  no_decision_qualifies: 'No decision qualifies.', no_independent_log: 'Aether has no list from the agents themselves to compare with, so it cannot say how many decisions it never saw.',
  log_is_smaller_than_the_record: "The agents' own list is shorter than the record.", no_task_qualifies: 'No task qualifies.', nobody_qualifies: 'Nobody qualifies yet.',
  source_truncated: 'Not every record was read.',
};
const BASES: Record<string, string> = {
  discretionary: 'Own choice', forced: 'Required', default: 'By default', only_eligible: 'Only one allowed', fallback: 'Fallback', unknown: 'Not recorded',
};
const GRANTS: Record<string, string> = {
  applied: 'with a permission in force', not_in_force: 'with a permission that was not in force', not_cited: 'that named no permission', not_on_record: 'with a permission that is not on record',
  for_another_agent: "with another agent's permission", several: 'that named several permissions', unknown: 'where this cannot be told',
};
const STATES: Record<string, string> = {
  active: 'Active', paused: 'Paused', revoked: 'Revoked', not_recorded: 'Not recorded', claimed: 'Claimed', confirmed: 'Confirmed by somebody else', accepted: 'Accepted',
  rejected: 'Rejected', open: 'Open', resolved: 'Resolved', recorded: 'Recorded', several: 'Several on record',
};
const KINDS: Record<string, string> = { provider: 'Provider', model: 'Model', rule: 'Rule', instruction: 'Instruction' };
const LEVELS: Record<string, string> = { used: 'Relied on it', retrieved: 'Read it', available: 'Had it at hand' };

const say = (words: Record<string, string>, key: string) => words[key] ?? key.replace(/_/g, ' ');
const listed = (counts: Record<string, number>, words: Record<string, string>) => Object.entries(counts).map(([key, n]) => `${n} ${say(words, key)}`).join(', ');
const LINK = 'underline hover:no-underline';

function When({ at }: { readonly at: string }) {
  return <>{formatDateTime(at, useTimeContext())}</>;
}
const Quiet = ({ children }: { readonly children: ReactNode }) => <span className="block text-text-secondary">{children}</span>;
const Narrow = ({ children }: { readonly children: ReactNode }) => <span className="block text-text-secondary sm:hidden">{children}</span>;

/** Work of before the period that went on in it. It is not new here, so it is not counted. */
function Older({ count, what }: { readonly count: number; readonly what: string }) {
  return count ? <> {plural(count, `${what} that began before the period is`, `${what}s that began before the period are`)} not counted.</> : null;
}

/** A rate with what it was counted from. Without one, why it is withheld. */
function Share({ of }: { readonly of: Rate }) {
  const out = listed(of.excluded, LEFT_OUT);
  return (
    <>
      {of.rate === null ? <span>{say(WITHHELD, of.withheld ?? 'Not known.')}</span> : <span className="tabular-nums">{of.numerator} of {of.denominator} ({Math.round(of.rate * 100)}%)</span>}
      {out && <Quiet>Not counted: {out}</Quiet>}
    </>
  );
}

/** Patterns across the decisions of the workspace's own tracked agents. It names no person and gives no advice. */
export function AgentPatterns() {
  const [params] = useSearchParams();
  const about = ABOUT.find(name => name === params.get('about')) ?? 'selection';
  const period = Object.fromEntries(['from', 'to'].flatMap(name => (params.get(name) ? [[name, params.get(name)!]] : [])));
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1100px] flex-col gap-4 text-sm text-text-primary sm:p-4">
      <header>
        <h1 className="text-lg font-semibold">Agent choices</h1>
        <p className="text-text-secondary">This is reported by the agents. Aether did not verify it.</p>
      </header>
      <nav aria-label="Readings" className="flex flex-wrap gap-x-4 gap-y-2 border-b border-border-default pb-2">
        {ABOUT.map(name => (
          <Link key={name} to={patternsOf(name, period)} aria-current={name === about ? 'page' : undefined} className={name === about ? 'font-semibold underline' : LINK}>{NAMES[name]}</Link>
        ))}
      </nav>
      <p className="text-text-secondary">{INTRO[about]}</p>
      <Reading key={about} about={about} />
    </div>
  );
}

function Reading({ about }: { readonly about: About }) {
  const [params] = useSearchParams();
  const query = new URLSearchParams([...params].filter(([name, value]) => FILTERS[about].includes(name) && value));
  const { data: answer, error, refetch } = useQuery({ key: `patterns:${about}:${query}`, fetcher: () => fetchPattern(about, String(query)) });
  const { shown: data, waiting } = useLastAnswer(answer, error);
  if (!data) {
    return error ? <ErrorState title="This could not be loaded" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={8} />;
  }
  if (data === 'not_allowed') return <EmptyState title="Nothing here for this account" description="You may not see the agents of this workspace, or no agent is connected." />;
  if (data === 'outdated') {
    query.delete('after');
    return <EmptyState title="This list has changed" description="New work was recorded since the page before." action={<Link className={LINK} to={patternsOf(about, Object.fromEntries(query))}>Start from the first page</Link>} />;
  }
  const { start, end } = data.window;
  return (
    <>
      <p role="status" className="sr-only">{waiting ? 'Loading the next answer' : ''}</p>
      <div aria-busy={waiting} className={`flex min-w-0 flex-col gap-6 ${waiting ? 'opacity-60' : ''}`}>
        {start && end && <p className="text-text-secondary">From <When at={start} /> to <When at={end} />.{data.source_truncated && ' Older work was not read.'}</p>}
        {(EMPTY[about] as (data: unknown) => boolean)(data)
          ? <EmptyState title="Nothing recorded in this period" description="Something appears here once an agent reports it." />
          : <Shown about={about} data={data} />}
        <GapOwners owners={data.owners} />
      </div>
    </>
  );
}

function Shown({ about, data }: { readonly about: About; readonly data: Answers[About] }) {
  if (about === 'selection') return <Selection data={data as Answers['selection']} />;
  if (about === 'instructions') return <Instructions data={data as Answers['instructions']} />;
  if (about === 'corrections') return <Corrections data={data as Answers['corrections']} />;
  if (about === 'dependencies') return <Dependencies data={data as Answers['dependencies']} />;
  if (about === 'assignments') return <Assignments data={data as Answers['assignments']} />;
  return <Commitments data={data as Answers['commitments']} />;
}

function Selection({ data }: { readonly data: Answers['selection'] }) {
  const [params, setParams] = useSearchParams();
  const choose = (option: string) => {
    const next = new URLSearchParams(params);
    if (option) next.set('option', option);
    else next.delete('option');
    setParams(next);
  };
  const { option, selection, substitution } = data;
  const agent = params.get('agent');
  return (
    <>
      <div className="flex flex-col gap-1">
        <p>{plural(data.decisions, 'decision', 'decisions')} observed{agent ? ` for ${agent}` : ''}.</p>
        <p className="text-text-secondary">How complete is this? <Share of={data.coverage} /></p>
      </div>
      <DataTable
        caption="How the first option came to be used"
        columns={[{ key: 'basis', header: 'Basis', render: ([basis]) => say(BASES, basis) }, { key: 'n', header: 'Decisions', className: 'tabular-nums', render: ([, n]) => n }]}
        data={Object.entries(data.bases)}
        keyExtractor={([basis]) => basis}
      />
      <Select label="Option" value={option ?? ''} onChange={choose} options={[{ value: '', label: 'Choose an option' }, ...data.options.map(name => ({ value: name, label: name }))]} />
      {option && selection && substitution && (
        <DataTable
          caption={`How ${option} was used`}
          columns={[{ key: 'what', header: 'What', render: row => row.what }, { key: 'share', header: 'How often', render: row => row.share }]}
          data={[
            { what: 'Chosen first when the agent had a free choice', share: <Share of={selection} /> },
            { what: 'Replaced after it was used first', share: <>
              <Share of={substitution} />
              {Object.entries(substitution.reasons).map(([reason, n]) => <Quiet key={reason}>{n}: {reasonFor(reason === 'unknown' ? null : reason)}</Quiet>)}
              {Object.entries(substitution.replaced_by).map(([name, n]) => <Quiet key={name}>{n} by {name}</Quiet>)}
              {substitution.numerator > 0 && <Quiet>{plural(substitution.recovered, 'replacement was', 'replacements were')} confirmed to work</Quiet>}
            </> },
            { what: 'Confirmed to work by somebody else', share: plural(data.fulfilled ?? 0, 'decision', 'decisions') },
          ]}
          keyExtractor={row => row.what}
        />
      )}
    </>
  );
}

function Instructions({ data }: { readonly data: Answers['instructions'] }) {
  return (
    <>
      {data.instructions.length > 0 && (
        <DataTable
          caption="Standing instructions"
          columns={[
            { key: 'name', header: 'Instruction', render: row => <><span className="break-all">{row.name}</span>{row.versions.length > 0 && <Quiet>Version {row.versions.join(', ')}</Quiet>}<Narrow>Set off {plural(row.triggers, 'time', 'times')}</Narrow></> },
            { key: 'state', header: 'State', render: row => <>{say(STATES, row.state)}{row.after_stop > 0 && <Quiet>{plural(row.after_stop, 'run', 'runs')} began after that</Quiet>}</> },
            { key: 'triggers', header: 'Set off', className: 'max-sm:hidden tabular-nums', render: row => <>{row.triggers}{row.runs > row.triggers && <Quiet>{row.runs} runs, with retries</Quiet>}</> },
            { key: 'grants', header: 'Runs', render: row => Object.entries(row.grants).map(([state, n]) => <span key={state} className="block">{n} {say(GRANTS, state)}</span>) },
            { key: 'last', header: 'Last run', className: 'max-sm:hidden', render: row => (row.last ? <When at={row.last} /> : null) },
          ]}
          data={data.instructions}
          keyExtractor={row => row.name}
        />
      )}
      {data.instructions_total > data.instructions.length && <p className="text-text-secondary">{data.instructions_total - data.instructions.length} more are not listed.</p>}
      <p className="text-text-secondary">{plural(data.unlinked, 'run names', 'runs name')} no instruction. Aether does not guess one.<Older count={data.began_earlier} what="run" /></p>
      <section>
        <h2 className="text-base font-semibold">Asked again</h2>
        <p>People who asked for the same kind of work again within {data.repeat.days} days: <Share of={data.repeat} /></p>
        <p className="text-text-secondary">Retries, schedules and work that one agent gave another are not requests. People are counted and never named.</p>
      </section>
    </>
  );
}

type Source = Answers['corrections']['sources'][number];

function Corrections({ data }: { readonly data: Answers['corrections'] }) {
  return (
    <>
      {data.sources.map(source => <SourceVersions key={source.source} source={source} />)}
      {data.sources_total > data.sources.length && <p className="text-text-secondary">{data.sources_total - data.sources.length} more are not listed.</p>}
      {data.not_named > 0 && <p className="text-text-secondary">{plural(data.not_named, 'source is', 'sources are')} not listed, because the name could hold private text.</p>}
    </>
  );
}

function SourceVersions({ source }: { readonly source: Source }) {
  const old = source.versions.filter(version => version.superseded_at && version.used > 0);
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="break-all text-base font-semibold">{source.source}</h2>
      <DataTable
        caption={`Versions of ${source.source}`}
        columns={[
          { key: 'version', header: 'Version', render: row => <>{row.version ?? 'Not recorded'}{row.superseded_at && <Quiet>{row.superseded_by ? `Replaced by ${row.superseded_by}` : 'Withdrawn'}</Quiet>}</> },
          { key: 'used', header: LEVELS.used!, className: 'tabular-nums', render: row => row.used },
          { key: 'retrieved', header: LEVELS.retrieved!, className: 'tabular-nums', render: row => row.retrieved },
          { key: 'available', header: LEVELS.available!, className: 'tabular-nums', render: row => row.available },
          { key: 'after', header: 'Relied on after it was replaced', className: 'max-sm:hidden tabular-nums', render: row => (row.superseded_at ? row.used_after : '') },
        ]}
        data={source.versions}
        keyExtractor={row => row.version ?? ''}
      />
      {old.length > 0 && <p>Tasks that relied on an old version and used the new one later: <Share of={source.reach} /></p>}
      {source.agents_on_old_total > 0 && <p className="break-all">Last seen on an old version: {source.agents_on_old.join(', ')}{source.agents_on_old_total > source.agents_on_old.length && ` and ${source.agents_on_old_total - source.agents_on_old.length} more`}.</p>}
      {old.map(version => (
        <details key={version.version ?? ''}>
          <summary>Work that met version {version.version}</summary>
          <ul className="flex flex-col gap-1 pt-1">
            {version.list.map(item => (
              <li key={`${item.agent}:${item.task}:${item.run}`} className="break-all">
                {say(LEVELS, item.level)}: {item.decision_ref
                  ? <Link className={LINK} to={pageOf({ decisionRef: item.decision_ref, agent: item.agent, run: item.run })}>{item.agent}, {item.task ?? item.run}</Link>
                  : `${item.agent ?? 'Agent not recorded'}, ${item.task ?? item.run ?? 'task not recorded'}`}
              </li>
            ))}
          </ul>
        </details>
      ))}
    </section>
  );
}

const ENDED: Record<string, string> = { completed: 'finished', failed: 'failed' };

/** Finds a provider, model or rule by the words of its name and version. */
function Finder() {
  const [params, setParams] = useSearchParams();
  const current = params.get('used') ?? '';
  const [{ of, used }, setUsed] = useState({ of: current, used: current });
  if (of !== current) setUsed({ of: current, used: current });       // it was changed elsewhere, such as by a link
  const id = useId();
  const find = (event: FormEvent) => {
    event.preventDefault();
    const next = new URLSearchParams(params);
    if (used.trim()) next.set('used', used.trim());
    else next.delete('used');
    setParams(next);
  };
  return (
    <form onSubmit={find} className="flex flex-wrap items-end gap-3">
      <div className="flex flex-col gap-1">
        <label htmlFor={id} className="text-xs text-text-secondary">Provider, model or rule</label>
        <Input id={id} autoComplete="off" maxLength={256} value={used} placeholder="Any" onChange={event => setUsed({ of, used: event.target.value })} />
      </div>
      <Button type="submit" variant="secondary" size="sm">Find</Button>
    </form>
  );
}

function Work({ row }: { readonly row: Answers['dependencies']['dependencies'][number] }) {
  const more = row.share.numerator - row.work.length;
  return (
    <details>
      <summary>Newest tasks</summary>
      <ul>
        {row.work.map(item => (
          <li key={`${item.agent}:${item.task}:${item.run}`} className="break-all">
            {item.agent}, {item.task ?? item.run}, <When at={item.at} />, {item.end ? say(ENDED, item.end) : 'no result recorded'}
          </li>
        ))}
      </ul>
      {more > 0 && <Quiet>{more} more</Quiet>}
    </details>
  );
}

function Dependencies({ data }: { readonly data: Answers['dependencies'] }) {
  const [params] = useSearchParams();
  const used = params.get('used');
  return (
    <>
      <Finder />
      {used && !data.dependencies.length ? <p>No task named “{used}” in this period.</p> : <DataTable
        caption="What tasks shared"
        columns={[
          { key: 'name', header: 'Shared', render: row => <><span className="break-all">{row.name}{row.version && ` ${row.version}`}</span><Quiet>{say(KINDS, row.kind)}, {plural(row.agents, 'agent', 'agents')}</Quiet></> },
          { key: 'share', header: 'Tasks', render: row => <><Share of={row.share} /><Work row={row} /></> },
          { key: 'paths', header: 'Passed between these agents', render: row => (row.paths.length
            ? <>{row.paths.map(path => <span key={`${path.from}:${path.to}`} className="block break-all">{path.from} to {path.to}, {path.state === 'both_sides' ? 'on both records' : 'on one record only'}</span>)}{row.paths_total > row.paths.length && <Quiet>{row.paths_total - row.paths.length} more</Quiet>}</>
            : 'Nothing on record') },
        ]}
        data={data.dependencies}
        keyExtractor={row => `${row.kind}:${row.name}:${row.version}`}
      />}
      <p className="text-text-secondary">
        Counted from tasks that name something they used. {plural(data.tasks.unknown, 'task names', 'tasks name')} nothing that {data.tasks.unknown === 1 ? 'it' : 'they'} used.<Older count={data.tasks.began_earlier} what="task" />
        {data.dependencies_total > data.dependencies.length && ` ${data.dependencies_total - data.dependencies.length} more are not listed.`}
      </p>
    </>
  );
}

type Agent = Answers['assignments']['agents'][number];
const SERVES: Record<string, string> = {
  exclusive: 'One person, and its permission is for that person only', several: 'Several people', one_seen: 'One person seen so far', unknown: 'Not recorded',
};
const FOR: Record<string, string> = { bound: 'for one person', ambiguous: 'names two people, so it counts for neither', unassigned: 'names nobody' };

/** Tasks by whether their person is known. */
function TaskCount({ tasks }: { readonly tasks: Agent['tasks'] }) {
  return <>
    <span className="tabular-nums">{tasks.all}</span>
    {tasks.ambiguous > 0 && <Quiet>{tasks.ambiguous} {tasks.ambiguous === 1 ? 'names' : 'name'} two people</Quiet>}
    {tasks.unassigned > 0 && <Quiet>{tasks.unassigned} {tasks.unassigned === 1 ? 'names' : 'name'} nobody</Quiet>}
  </>;
}

function Assignments({ data }: { readonly data: Answers['assignments'] }) {
  const [params] = useSearchParams();
  const agent = params.get('agent');
  const { start, end } = data.window;
  // A page belongs to the period that it was cut from, so the links keep that period.
  const kept = { ...(start && { from: start }), ...(end && { to: end }) };
  const one = agent ? data.agents[0] : undefined;
  const copies = data.copies.seen ? `${plural(data.copies.seen, 'running copy was', 'running copies were')} named` : 'No running copy was named';
  return (
    <>
      <div className="flex flex-col gap-1">
        <p className="text-base font-semibold">{plural(data.people, 'person', 'people')}, {plural(data.tasks.all, 'task', 'tasks')}, {plural(data.agents_total, 'agent', 'agents')}</p>
        <p>{plural(data.shared, 'agent', 'agents')} worked for more than one person. At most {plural(data.at_once, 'task', 'tasks')} went on at once.</p>
        <p className="text-text-secondary">
          {copies}{data.copies.tasks_without > 0 && `, and ${plural(data.copies.tasks_without, 'task names', 'tasks name')} none`}.
          {data.messages.sent > 0 && ` ${plural(data.messages.sent, 'message', 'messages')} reached agents ${plural(data.messages.reached, 'time', 'times')}.`}
          <Older count={data.tasks.began_earlier} what="task" />
        </p>
      </div>
      {agent && <p><Link className={LINK} to={patternsOf('assignments', kept)}>All agents</Link></p>}
      {agent ? (one ? <AgentTasks row={one} /> : <p>No task of “{agent}” in this period.</p>) : <DataTable
        caption="Agents and how many people they worked for"
        columns={[
          { key: 'agent', header: 'Agent', render: (row: Agent) => <><Link className={`${LINK} break-all`} to={patternsOf('assignments', { ...kept, agent: row.agent })}>{row.agent}</Link><Quiet>{row.copies.seen > 0 ? plural(row.copies.seen, 'running copy', 'running copies') : 'Copies not named'}</Quiet></> },
          { key: 'people', header: 'Worked for', render: (row: Agent) => <>{say(SERVES, row.kind)}{row.kind === 'several' && <Quiet>{row.people} people</Quiet>}</> },
          { key: 'tasks', header: 'Tasks', render: (row: Agent) => <TaskCount tasks={row.tasks} /> },
          { key: 'once', header: 'Most at once', className: 'max-sm:hidden tabular-nums', render: (row: Agent) => row.at_once },
          { key: 'last', header: 'Last active', className: 'max-sm:hidden', render: (row: Agent) => { const span = row.active.at(-1); return span ? <When at={span.end} /> : null; } },
        ]}
        data={data.agents}
        keyExtractor={(row: Agent) => row.agent}
      />}
      {data.next && <p><Link className={LINK} to={patternsOf('assignments', { ...kept, ...(agent && { agent }), after: data.next })}>{agent ? 'Next tasks' : 'Next agents'}</Link></p>}
    </>
  );
}

function AgentTasks({ row }: { readonly row: Agent }) {
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="break-all text-base font-semibold">{row.agent}</h2>
      <p>{say(SERVES, row.kind)}. {plural(row.tasks.all, 'task', 'tasks')}, at most {row.at_once} at once, in {plural(row.active_total, 'period', 'periods')} of activity.</p>
      <DataTable
        caption={`Tasks of ${row.agent}`}
        columns={[
          { key: 'task', header: 'Task', render: item => <span className="break-all">{item.task}</span> },
          { key: 'person', header: 'Person', render: item => say(FOR, item.person) },
          { key: 'at', header: 'Began', render: item => <When at={item.at} /> },
          { key: 'end', header: 'Result', className: 'max-sm:hidden', render: item => (item.end ? say(ENDED, item.end) : 'no result recorded') },
        ]}
        data={row.work}
        keyExtractor={item => `${item.task}:${item.run}`}
      />
    </section>
  );
}

const PARTS = [['delivery', 'Delivery'], ['acceptance', 'Acceptance'], ['dispute', 'Dispute'], ['settlement', 'Payment']] as const;
const ROLES: Record<string, string> = { creator: 'who asked', worker: 'who worked', signer: 'who signed', payer: 'who paid', beneficiary: 'who it was for' };

function Commitments({ data }: { readonly data: Answers['commitments'] }) {
  type Row = Answers['commitments']['commitments'][number];
  return (
    <>
      <DataTable
        caption="Outside commitments"
        columns={[
          { key: 'name', header: 'Commitment', render: (row: Row) => <><span className="break-all">{row.name}</span><Quiet><When at={row.first} /></Quiet></> },
          { key: 'offer', header: 'Accepted offer', render: (row: Row) => <>
            {row.conflict ? 'More than one was accepted' : row.accepted_offer ? `${row.accepted_offer.offer}${row.accepted_offer.version ? `, version ${row.accepted_offer.version}` : ''}` : 'Not recorded'}
            <Quiet>{plural(row.bids, 'bid', 'bids')}{row.revised > 0 && `, ${row.revised} revised`}</Quiet>
          </> },
          ...PARTS.map(([key, header]) => ({ key, header, className: 'max-sm:hidden', render: (row: Row) => say(STATES, row[key].state) })),
          { key: 'all', header: 'Where it stands', className: 'sm:hidden', render: (row: Row) => (
            <dl>{PARTS.map(([key, header]) => <div key={key}><dt className="inline text-text-secondary">{header}: </dt><dd className="inline">{say(STATES, row[key].state)}</dd></div>)}</dl>
          ) },
          { key: 'roles', header: 'Not on record', className: 'max-sm:hidden', render: (row: Row) => Object.entries(row.roles).filter(([, state]) => state === 'not_recorded').map(([role]) => say(ROLES, role)).join(', ') || 'Nothing missing' },
        ]}
        data={data.commitments}
        keyExtractor={row => row.name}
      />
      {data.commitments_total > data.commitments.length && <p className="text-text-secondary">{data.commitments_total - data.commitments.length} more are not listed.</p>}
    </>
  );
}
