import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { DataTable, EmptyState, ErrorState, LoadingState, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { useLastAnswer } from '@aether-app/lib/use-last-answer';
import { pageOf } from '../choice-360/api';
import { listGaps, plural, productName } from '../flight-recorder/model';
import { ENDS, fetchSessionWeather, fetchWeather, weatherOf, type Dependency, type Front, type SessionWeather, type Task, type Weather } from './api';
import { END_NAMES, EndWords, FrontDrawing, share } from './front';

const PASSED_ON = ['kind', 'name', 'version', 'from', 'to'];
const KIND_NAMES = { provider: 'Provider', model: 'Model', rule: 'Rule', instruction: 'Instructions' };
/** A digest names a version of a text without the text. Its first characters are enough to tell two apart. */
const brief = (version: string) => (/^[0-9a-f]{32,}$/.test(version) ? version.slice(0, 8) : version);
const link = 'text-text-primary underline hover:no-underline';

const called = ({ name, version }: { readonly name: string; readonly version: string | null }) => (version ? `${name} ${brief(version)}` : name);
const some = (names: readonly string[], total: number, shown = 3) =>
  `${names.slice(0, shown).join(', ')}${total > shown ? ` and ${total - Math.min(shown, names.length)} more` : ''}`;

function When({ at }: { readonly at: string }) {
  return <>{formatDateTime(at, useTimeContext())}</>;
}

/** What many tasks shared. The change that is looked at stands in the address, so it can be linked to. */
export function AgentWeather() {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1100px] flex-col gap-6 text-sm text-text-primary sm:p-4">
      <header>
        <h1 className="text-lg font-semibold">Agent Weather</h1>
        <p className="text-text-secondary">
          What agents&apos; tasks shared: a provider, a model, a rule or instructions. A task that used it was exposed to it. It does not say why a task ended as it did.
          This is reported by the agents. Aether did not verify it.
        </p>
      </header>
      <Agents />
      <OwnSessions />
    </div>
  );
}

function Agents() {
  const [params] = useSearchParams();
  const query = new URLSearchParams([...params].filter(([name, value]) => PASSED_ON.includes(name) && value));
  const { data: answer, error, refetch } = useQuery({ key: `weather:${query}`, fetcher: () => fetchWeather(String(query)) });
  const { shown: data, waiting } = useLastAnswer(answer, error);
  if (!data) {
    return error ? (
      <>
        <ErrorState title="Agent Weather could not be loaded" message="Try again in a moment." onRetry={refetch} />
        {String(query) && <Every />}
      </>
    ) : <LoadingState lines={8} />;
  }
  if (data === 'not_allowed') return <EmptyState title="Nothing here for this account" description="You may not see the agents of this workspace, or no agent is connected." />;
  if (!data.front && !data.source_truncated && !data.changes_total && !data.now_total) {
    return <EmptyState title="No agent names a provider, model, rule or instructions in this period" description="Something appears here once an agent reports what it used." />;
  }
  return (
    <>
      <p role="status" className="sr-only">{waiting ? 'Loading the next answer' : ''}</p>
      <div aria-busy={waiting} className={`flex min-w-0 flex-col gap-6 ${waiting ? 'opacity-60' : ''}`}>
        {/* An answer that names nothing would be read as one about the version that is still loading. */}
        {data.front && (data.front.state === 'observed' || !waiting) && <OneChange front={data.front} asked={called({ name: params.get('name') ?? '', version: params.get('version') })} loose={params.get('kind') !== 'model' && !params.get('version')} />}
        <Period data={data} />
        {data.changes.length > 0 && <Changes data={data} />}
        {data.now.length > 0 && <Now data={data} />}
      </div>
    </>
  );
}

function Period({ data: { window: { start, end }, source_truncated: cut } }: { readonly data: Weather }) {
  return (
    <p className="text-text-secondary">
      {start && end && <>From <When at={start} /> to <When at={end} />.</>}
      {cut && ' Older work was not read.'}
    </p>
  );
}

function Named({ of }: { readonly of: Dependency }) {
  const [params] = useSearchParams();
  return <Link className={`${link} break-all`} to={weatherOf(of, params)}>{called(of)}</Link>;
}

function Every() {
  const [params] = useSearchParams();
  return <Link className={link} to={weatherOf(undefined, params)}>Show every change</Link>;
}

/** What a phone has no column for. */
const Narrow = ({ children }: { readonly children: ReactNode }) => <span className="block text-text-secondary sm:hidden">{children}</span>;

function Changes({ data }: { readonly data: Weather }) {
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">First used in this period</h2>
      <DataTable
        caption="First used in this period"
        columns={[
          { key: 'name', header: 'What', render: row => (
            <>
              <Named of={row} />
              <span className="block text-text-secondary">
                {KIND_NAMES[row.kind]}{row.kind !== 'model' && `. ${row.previous ? `After ${brief(row.previous)}` : 'No earlier version on record'}`}
              </span>
              <Narrow>{plural(row.agents, 'agent', 'agents')}</Narrow>
            </>
          ) },
          { key: 'at', header: 'First used', render: row => <When at={row.first_seen} /> },
          { key: 'tasks', header: 'Tasks exposed', className: 'tabular-nums', render: row => row.tasks },
          { key: 'agents', header: 'Agents', className: 'max-sm:hidden tabular-nums', render: row => row.agents },
        ]}
        data={data.changes}
        keyExtractor={row => JSON.stringify([row.kind, row.name, row.version])}
      />
      {data.changes.length < data.changes_total && <p className="text-text-secondary">The newest {data.changes.length} of {data.changes_total} are listed.</p>}
    </section>
  );
}

const IN_USE = { yes: 'It was already in use when this period began.', unknown: 'It may have been in use before the part of the record that was read.' };

function OneChange({ front, asked, loose }: { readonly front: NonNullable<Weather['front']>; readonly asked: string; readonly loose: boolean }) {
  const back = <Every />;
  if (front.state !== 'observed') {
    return (
      <div role="status" className="flex flex-col gap-2 rounded border border-border-default bg-surface-raised p-4">
        <p className="break-words font-medium">
          {front.state === 'not_observed' ? `Not observed. No agent here used ${asked}${loose ? ' without a recorded version' : ''} in this period.` : `Unknown. ${asked} is not in the part of the record that was read.`}
        </p>
        {back}
      </div>
    );
  }
  const { exposed } = front;
  return (
    <section aria-labelledby="one-change" className="flex min-w-0 flex-col gap-4 rounded border border-border-default bg-surface-raised p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="one-change" className="break-all text-base font-semibold">{called(front)}</h2>
        {back}
      </div>
      <p>
        {plural(exposed.tasks, 'task', 'tasks')} by {plural(exposed.agents, 'agent', 'agents')} used it{front.before === 'no' ? <>, first on <When at={front.first_seen} />.</> : `. ${IN_USE[front.before]}`}
        {front.kind !== 'model' && (front.version === null ? ' Its version is not recorded, so this may not be a change.' : front.previous ? ` The version before was ${brief(front.previous)}.` : ' No earlier version is on record here, so this may not be a change.')}
      </p>
      <FrontDrawing tasks={exposed.list} />
      <Compared front={front} />
      <Exposed list={exposed.list} total={exposed.tasks} name={front.name} />
    </section>
  );
}

function Compared({ front: { name, compared_from: since, until, exposed, not_exposed: beside, unknown } }: { readonly front: Front }) {
  const rows = [
    { name: 'Exposed', tasks: exposed.compared, ends: exposed.ends }, { name: 'Not exposed', tasks: beside.tasks, ends: beside.ends },
  ];
  const { tasks, version_not_recorded: unsaid, nothing_recorded: nothing, start_not_read: unread } = unknown;
  const outside = exposed.tasks - exposed.compared;
  const why = [unsaid && `${unsaid} used ${name} without a recorded version`, nothing && `${nothing} ${nothing === 1 ? 'names' : 'name'} nothing that they used`,
    unread && `${unread} began before the part of the record that was read`];
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <h3 className="font-medium">Beside tasks at the same time</h3>
      <p className="text-text-secondary">Tasks at work between <When at={since} /> and <When at={until} />.
        {outside > 0 && ` ${plural(outside, 'exposed task was', 'exposed tasks were')} at work outside this time and ${outside === 1 ? 'is' : 'are'} not counted here.`}</p>
      <DataTable
        caption="How the tasks ended"
        columns={[
          { key: 'name', header: 'Tasks', render: row => <span className="flex flex-col"><span>{row.name}</span><span className="text-text-secondary">{plural(row.tasks, 'task', 'tasks')}</span></span> },
          ...ENDS.map(end => ({ key: end, header: END_NAMES[end], className: 'max-sm:hidden tabular-nums', render: (row: (typeof rows)[number]) => share(row.ends, end, row.tasks) })),
          { key: 'all', header: 'How they ended', className: 'sm:hidden', render: row => (
            <dl className="grid grid-cols-[1fr_auto] gap-x-3">
              {ENDS.map(end => [<dt key={end} className="text-text-secondary">{END_NAMES[end]}</dt>, <dd key={`${end}-n`} className="text-right tabular-nums">{share(row.ends, end, row.tasks)}</dd>])}
            </dl>
          ) },
        ]}
        data={rows}
        keyExtractor={row => row.name}
      />
      {tasks > 0 && <p>It is unknown for {plural(tasks, 'more task', 'more tasks')}: {why.filter(Boolean).join(', and ')}.</p>}
      <p className="text-text-secondary">The groups can differ in other ways, such as the kind of work. A difference between them is no proof of a reason.</p>
    </div>
  );
}

function Exposed({ list, total, name }: { readonly list: readonly Task[]; readonly total: number; readonly name: string }) {
  const problem = (task: Task) => (task.switched_to ? `Switched to ${task.switched_to}` : task.problem_with_it ? `Problem with ${name}` : null);
  const titled = (task: Task): ReactNode => (task.decision_ref
    ? <Link className={`${link} break-all`} to={pageOf({ decisionRef: task.decision_ref, agent: task.agent, run: task.run })}>{task.task ?? 'Task not named'}</Link>
    : <span className="break-all">{task.task ?? 'Task not named'}</span>);
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <h3 className="font-medium">Each exposed task</h3>
      <DataTable
        caption="Tasks that used it"
        columns={[
          { key: 'task', header: 'Task', render: task => <>{titled(task)}<span className="block break-all text-text-secondary">{task.agent}</span><Narrow>First use <When at={task.met_at} /></Narrow></> },
          { key: 'end', header: 'How it ended', render: task => <><EndWords end={task.end} />{problem(task) && <span className="block text-text-secondary">{problem(task)}</span>}</> },
          { key: 'met', header: 'First use', className: 'max-sm:hidden', render: task => <When at={task.met_at} /> },
        ]}
        data={list}
        keyExtractor={task => JSON.stringify([task.agent, task.run, task.task])}
      />
      {list.length < total && <p className="text-text-secondary">The first {list.length} of {total} tasks are listed.</p>}
    </div>
  );
}

function Now({ data }: { readonly data: Weather }) {
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">What agents depend on</h2>
      <p className="text-text-secondary">The version that each agent used last, at the end of the period.</p>
      <DataTable
        caption="What agents depend on"
        columns={[
          { key: 'name', header: 'What', render: row => (
            <>
              <Named of={row} />
              <span className="block text-text-secondary">
                {KIND_NAMES[row.kind]}{row.kind !== 'model' && row.version === null && '. Version not recorded'}{row.later_version && '. Another version was first used later'}
              </span>
              <Narrow>{plural(row.tasks, 'task', 'tasks')}, last on <When at={row.last_seen} /></Narrow>
            </>
          ) },
          { key: 'agents', header: 'Agents', render: row => <span className="break-words">{some(row.agents, row.agents_total)}</span> },
          { key: 'tasks', header: 'Tasks', className: 'max-sm:hidden tabular-nums', render: row => row.tasks },
          { key: 'at', header: 'Last used', className: 'max-sm:hidden', render: row => <When at={row.last_seen} /> },
        ]}
        data={data.now}
        keyExtractor={row => JSON.stringify([row.kind, row.name, row.version])}
      />
      {data.now.length < data.now_total && <p className="text-text-secondary">{data.now.length} of {data.now_total} are listed.</p>}
    </section>
  );
}

/** Read and shown apart from the workspace's agents, and never added to their numbers. */
function OwnSessions() {
  const { data, error, refetch } = useQuery({ key: 'weather:sessions', fetcher: fetchSessionWeather });
  if (data === 'not_allowed') return null;
  return (
    <section aria-labelledby="own-sessions" className="flex min-w-0 flex-col gap-2 border-t border-border-default pt-6">
      <h2 id="own-sessions" className="text-base font-semibold">Your imported sessions</h2>
      {data ? <Sessions data={data} /> : error
        ? <ErrorState title="Your sessions could not be loaded" message="Try again in a moment." onRetry={refetch} />
        : <LoadingState lines={3} />}
    </section>
  );
}

function Sessions({ data }: { readonly data: SessionWeather }) {
  if (!data.sessions) return <p className="text-text-secondary">You have no imported session.</p>;
  const gaps = listGaps(data.gaps.map(gap => ({ ...gap, from_seq: null, to_seq: null })), seq => seq);
  return (
    <>
      <p className="text-text-secondary">
        Only you can see these, and they are not part of the numbers above. {plural(data.sessions, 'session', 'sessions')}. A session with several models counts for each.
        {data.more && ' Older sessions were not read.'}
      </p>
      <DataTable
        caption="What your sessions shared"
        columns={[
          { key: 'name', header: 'What', render: row => (
            <span className="break-all">{called({ ...row, name: row.kind === 'program' ? productName(row.name) : row.name })}
              {row.kind !== 'model' && !row.version && <span className="block text-text-secondary">Version not recorded</span>}</span>
          ) },
          { key: 'sessions', header: 'Sessions', className: 'tabular-nums', render: row => `${row.sessions}${row.not_ended ? `, ${row.not_ended} without an end` : ''}` },
          { key: 'failed', header: 'Failed tool calls', className: 'tabular-nums', render: row => `${row.failed_calls} of ${row.calls}` },
          { key: 'at', header: 'First session', className: 'max-sm:hidden', render: row => <When at={row.first_seen} /> },
        ]}
        data={data.dependencies}
        keyExtractor={row => JSON.stringify([row.kind, row.name, row.version])}
      />
      {data.instructions_not_recorded > 0 && <p className="text-text-secondary">{data.instructions_not_recorded} of these sessions {data.instructions_not_recorded === 1 ? 'does' : 'do'} not say which instructions the agent had.</p>}
      {gaps.length > 0 && (
        <details>
          <summary className="cursor-pointer">Not recorded in these sessions</summary>
          <ul className="mt-1 list-disc pl-5 text-text-secondary">{gaps.map(gap => <li key={gap.kind}>{gap.text}</li>)}</ul>
        </details>
      )}
    </>
  );
}
