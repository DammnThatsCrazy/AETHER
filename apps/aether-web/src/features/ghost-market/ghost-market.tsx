import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Button, DataTable, EmptyState, ErrorState, Input, LoadingState, Select, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { pageOf } from '../choice-360/api';
import { reasonFor } from '../choice-360/words';
import { useLastAnswer } from '@aether-app/lib/use-last-answer';
import { worldsOf } from '../parallel-worlds';
import { useWidth } from '../flight-recorder/drawing';
import { listGaps, plural } from '../flight-recorder/model';
import { KINDS, fetchMarket, fetchSessionGhosts, ghostsOf, type Ghost, type Ground, type Kind, type Market, type OptionRow, type SessionGhosts } from './api';
import { Bar, Legend, PARTS } from './bar';

const FIRST = 50;
const MOST = 500;
const FEW_OPTIONS = 12;
const FILTERS = ['option', 'kind', 'agent', 'from', 'to'];
const KIND_NAMES: Record<Kind, string> = { passed_over: 'Passed over', blocked: 'Blocked by a rule', tried: 'Tried' };
const link = 'text-text-primary underline hover:no-underline';

const plain = (code: string) => code.replace(/[_-]/g, ' ');

/** What became of an option that was not used, and why. */
function whyWords({ kind, reason, rule }: Pick<Ghost, 'kind' | 'reason'> & Partial<Pick<Ghost, 'rule'>>): string {
  if (kind !== 'blocked') return `${KIND_NAMES[kind]}: ${reasonFor(reason)}`;
  if (rule === undefined) return 'Not permitted';
  const codes = rule?.codes.map(plain).join(', ');
  return `Blocked by ${rule?.policy ? `the rule ${rule.policy}` : 'a rule'}${codes ? `: ${codes}` : ''}`;
}

/** What agents could have used and did not. The filters stand in the address, so a view can be linked to. */
export function GhostMarket() {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1100px] flex-col gap-6 text-sm text-text-primary sm:p-4">
      <header>
        <h1 className="text-lg font-semibold">Ghost Market</h1>
        <p className="text-text-secondary">Options that agents could see and did not use. This is reported by the agents. Aether did not verify it.</p>
      </header>
      <Agents />
      <OwnSessions />
    </div>
  );
}

function Agents() {
  const [params, setParams] = useSearchParams();
  const [limit, setLimit] = useState(FIRST);
  const query = new URLSearchParams([...params].filter(([name, value]) => FILTERS.includes(name) && value));
  query.set('limit', String(limit));
  const { data: answer, error, refetch } = useQuery({ key: `ghosts:${query}`, fetcher: () => fetchMarket(String(query)) });
  const { shown: data, waiting } = useLastAnswer(answer, error);
  const choose = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next);
    setLimit(FIRST);
  };
  const clear = () => {
    const next = new URLSearchParams(params);
    FILTERS.forEach(name => next.delete(name));
    setParams(next);
    setLimit(FIRST);
  };
  const narrowed = FILTERS.some(name => params.get(name));
  if (!data) {
    return error ? (
      <>
        <ErrorState title="Ghost Market could not be loaded" message="Try again in a moment." onRetry={refetch} />
        {narrowed && <Button className="self-start" variant="secondary" size="sm" onClick={clear}>Clear the filters</Button>}
      </>
    ) : <LoadingState lines={8} />;
  }
  if (data === 'not_allowed') return <EmptyState title="Nothing here for this account" description="You may not see the agents of this workspace, or no agent is connected." />;
  if (!narrowed && !data.source_truncated && data.decisions.read === 0) {
    return <EmptyState title="No agent decision is recorded yet" description="An agent's decision appears here once the options that it could see are recorded." />;
  }
  return (
    <>
      <p role="status" className="sr-only">{waiting ? 'Loading the next answer' : ''}</p>
      <Filters data={data} params={params} choose={choose} onClear={narrowed ? clear : undefined} />
      <div aria-busy={waiting} className={`flex min-w-0 flex-col gap-6 ${waiting ? 'opacity-60' : ''}`}>
        {data.asked && <Asked asked={data.asked} />}
        <Counted data={data} />
        {data.options.length > 0 && <Options data={data} />}
        {data.decisions.read > 0 && <Ghosts data={data} onMore={limit < MOST ? () => setLimit(MOST) : undefined} />}
        <EmptyGround ground={data.empty_ground} />
      </div>
    </>
  );
}

function Filters({ data, params, choose, onClear }: {
  readonly data: Market; readonly params: URLSearchParams; readonly choose: (name: string, value: string) => void; readonly onClear: (() => void) | undefined;
}) {
  const current = params.get('option') ?? '';
  const [{ of, option }, setOption] = useState({ of: current, option: current });
  if (of !== current) setOption({ of: current, option: current });       // it was changed elsewhere, such as by a link
  const [optionId, listId] = [useId(), useId()];
  const agent = params.get('agent') ?? '';
  const agents = agent && !data.agents.includes(agent) ? [agent, ...data.agents] : data.agents;
  const ask = (event: FormEvent) => {
    event.preventDefault();
    choose('option', option.trim());
  };
  return (
    <form onSubmit={ask} className="flex flex-wrap items-end gap-3">
      <div className="flex flex-col gap-1">
        <label htmlFor={optionId} className="text-xs text-text-secondary">Option</label>
        <Input id={optionId} list={listId} role="combobox" aria-expanded={false} autoComplete="off" maxLength={256} value={option} placeholder="Any" onChange={event => setOption({ of, option: event.target.value })} />
        <datalist id={listId}>{data.options.map(({ name }) => <option key={name} value={name} />)}</datalist>
      </div>
      <Button type="submit" variant="secondary" size="sm">Show</Button>
      <Select label="What happened" value={params.get('kind') ?? ''} onChange={value => choose('kind', value)}
        options={[{ value: '', label: 'Anything' }, ...KINDS.map(kind => ({ value: kind, label: KIND_NAMES[kind] }))]} />
      <Select label="Agent" value={agent} onChange={value => choose('agent', value)}
        options={[{ value: '', label: 'Every agent' }, ...agents.map(name => ({ value: name, label: name }))]} />
      {onClear && <Button type="button" variant="secondary" size="sm" onClick={onClear}>Clear</Button>}
    </form>
  );
}

function Asked({ asked: { option, agent, state, decisions } }: { readonly asked: NonNullable<Market['asked']> }) {
  const words = {
    observed: `${agent ?? 'Agents here'} had ${option} on the list in ${plural(decisions, 'decision', 'decisions')}.`,
    not_observed: `Not observed. ${agent ? `${agent} did not have` : 'No agent here had'} ${option} on its list in this period.`,
    unknown: `Unknown. ${option} is not in the part of the record that was read.`,
  }[state];
  return (
    <div role="status" className="rounded border border-border-default bg-surface-raised p-4">
      <p className="break-words font-medium">{words}</p>
      {state !== 'observed' && <p className="mt-1 text-text-secondary">Agents at another company may have dropped it. Their records are never shown here, so this is not proof that nobody did.</p>}
    </div>
  );
}

function Counted({ data }: { readonly data: Market }) {
  const time = useTimeContext();
  const { read, not_settled: open } = data.decisions;
  const { start, end } = data.window;
  return (
    <p className="text-text-secondary">
      {`${plural(read, 'decision', 'decisions')} with a recorded option${open ? `, ${open} of them not settled` : ''}`}
      {start && end && `, from ${formatDateTime(start, time)} to ${formatDateTime(end, time)}`}.
      {data.source_truncated && ' Older work was not read.'}
    </p>
  );
}

const numbers = (row: OptionRow) => (
  <dl className="grid grid-cols-[1fr_auto] gap-x-3">
    {PARTS.map(part => [<dt key={part.name} className="text-text-secondary">{part.name}</dt>, <dd key={part.key} className="text-right tabular-nums">{row[part.key]}</dd>])}
  </dl>
);

function Options({ data }: { readonly data: Market }) {
  const [params] = useSearchParams();
  const [all, setAll] = useState(false);
  const { ref, width } = useWidth();
  const rows = all ? data.options : data.options.slice(0, FEW_OPTIONS);
  const most = Math.max(...data.options.map(row => PARTS.reduce((sum, part) => sum + row[part.key], 0)), 1);
  const bar = Math.max(80, Math.min(360, width * (width < 600 ? 0.5 : 0.34)));
  const hidden = data.options_total - rows.length;
  return (
    <section ref={ref} className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">Used and not used</h2>
      <Legend />
      <DataTable
        caption="Options"
        columns={[
          { key: 'name', header: 'Option', render: row => (
            <>
              <Link className={`${link} break-all`} to={ghostsOf(row.name, params)}>{row.name}</Link>
              {/* A phone has no room for the bar in a column of its own. */}
              <div className="mt-2 sm:hidden"><Bar row={row} most={most} width={bar} /></div>
            </>
          ) },
          { key: 'bar', header: 'Decisions', className: 'max-sm:hidden', render: row => <Bar row={row} most={most} width={bar} /> },
          ...PARTS.map(part => ({ key: part.key, header: part.name, className: 'max-sm:hidden tabular-nums', render: (row: OptionRow) => row[part.key] })),
          { key: 'all', header: 'Counts', className: 'sm:hidden', render: numbers },
        ]}
        data={rows}
        keyExtractor={row => row.name}
      />
      {hidden > 0 && (
        <p className="flex flex-wrap items-center gap-3 text-text-secondary">
          {plural(hidden, 'more option', 'more options')}.
          {!all && <Button variant="secondary" size="sm" onClick={() => setAll(true)}>Show {data.options.length === data.options_total ? 'all' : `the first ${data.options.length}`}</Button>}
        </p>
      )}
    </section>
  );
}

/** Why it was not used and, for a named rule, a way to see what is open without it. */
function Why({ ghost }: { readonly ghost: Ghost }) {
  const rule = ghost.kind === 'blocked' && ghost.rule?.policy;
  const [params] = useSearchParams();
  return (
    <span className="flex flex-col">
      <span>{whyWords(ghost)}</span>
      {rule && <Link className={link} to={worldsOf({ change: 'rule', rule, from: params.get('from') ?? undefined, to: params.get('to') ?? undefined })}>Replay without this rule</Link>}
    </span>
  );
}

function When({ at, children }: { readonly at: string | null; readonly children?: ReactNode }) {
  const time = useTimeContext();
  return <span className="flex flex-col"><span>{at ? formatDateTime(at, time) : 'Time not recorded'}</span>{children}</span>;
}

function Ghosts({ data, onMore }: { readonly data: Market; readonly onMore: (() => void) | undefined }) {
  const page = ({ decision_ref: decisionRef, agent, run }: Ghost) => pageOf({ decisionRef, agent, run });
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">What was dropped, and what was used instead</h2>
      <DataTable
        caption="Options that were not used"
        columns={[
          { key: 'option', header: 'Not used', render: ghost => (
            <>
              <Link className={`${link} break-all`} to={page(ghost)}>{ghost.option}</Link>
              <span className="mt-1 flex flex-col text-text-secondary sm:hidden"><Why ghost={ghost} /><When at={ghost.at} /></span>
            </>
          ) },
          { key: 'why', header: 'What happened', className: 'max-sm:hidden', render: ghost => <Why ghost={ghost} /> },
          { key: 'winner', header: 'Used instead', render: ghost => <span className="break-all">{ghost.winner ?? 'None'}</span> },
          { key: 'agent', header: 'Agent', className: 'max-sm:hidden', render: ghost => <span className="break-all">{ghost.agent ?? 'Not recorded'}</span> },
          { key: 'at', header: 'When', className: 'max-sm:hidden', render: ghost => <When at={ghost.at} /> },
        ]}
        data={data.ghosts}
        keyExtractor={ghost => JSON.stringify([ghost.agent, ghost.run, ghost.decision_ref, ghost.option])}
        emptyMessage="Nothing was dropped in these decisions."
      />
      {data.ghosts.length < data.ghosts_total && (
        <p className="flex items-center gap-3 text-text-secondary">
          {data.ghosts.length} of {data.ghosts_total} shown.
          {onMore && <Button variant="secondary" size="sm" onClick={onMore}>Show more</Button>}
        </p>
      )}
    </section>
  );
}

function EmptyGround({ ground }: { readonly ground: Ground }) {
  const { failed, no_result: open, groups } = ground;
  if (!groups.length) return null;
  return (
    <section aria-labelledby="empty-ground" className="flex min-w-0 flex-col gap-2">
      <h2 id="empty-ground" className="text-base font-semibold">Empty ground</h2>
      <p className="text-text-secondary">
        No recorded option completed these tasks. {[
          failed && `${plural(failed, 'task', 'tasks')} failed`,
          open && `${open} ${open === 1 ? 'has' : 'have'} no recorded end and may still be running`,
        ].filter(Boolean).join(', and ')}.
      </p>
      {groups.map(group => {
        const count = group.failed + group.no_result;
        return (
          <div key={group.reason ?? ''} className="min-w-0 rounded border-2 border-dashed border-border-default p-4">
            <h3 className="font-medium">{group.reason === 'missing_capability' ? 'No option could do the job' : 'Reason unknown'}: {plural(count, 'task', 'tasks')}</h3>
            <DataTable
              caption={group.reason === 'missing_capability' ? 'Tasks that no option could do' : 'Tasks without a recorded reason'}
              columns={[
                { key: 'task', header: 'Task', render: task => <Link className={`${link} inline-block min-w-16 break-all`} to={pageOf({ decisionRef: task.decision_ref, agent: task.agent, run: task.run })}>{task.task}</Link> },
                { key: 'options', header: 'Options on record', render: task => <span className="break-words">{task.options.join(', ')}{task.options_total > task.options.length && ` and ${task.options_total - task.options.length} more`}</span> },
                { key: 'state', header: 'End', render: task => (task.state === 'failed' ? 'Failed' : 'Not recorded') },
                { key: 'at', header: 'When', className: 'max-sm:hidden', render: task => <When at={task.at} /> },
              ]}
              data={group.tasks}
              keyExtractor={task => JSON.stringify([task.agent, task.run, task.task])}
            />
            {group.tasks.length < count && <p className="mt-2 text-text-secondary">The newest {group.tasks.length} are listed.</p>}
          </div>
        );
      })}
    </section>
  );
}

/** Read and shown apart from the workspace's agents, and never added to their numbers. */
function OwnSessions() {
  const { data, error, refetch } = useQuery({ key: 'ghosts:sessions', fetcher: fetchSessionGhosts });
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

function Sessions({ data }: { readonly data: SessionGhosts }) {
  if (!data.sessions) return <p className="text-text-secondary">You have no imported session.</p>;
  const gaps = listGaps(data.gaps.map(gap => ({ ...gap, from_seq: null, to_seq: null })), seq => seq);
  return (
    <>
      <p className="text-text-secondary">
        Only you can see these, and they are not part of the numbers above. {plural(data.sessions, 'session', 'sessions')}: {data.recorded} recorded and {data.claimed} only claimed by the agent.
        {data.more && ' Older sessions or decisions were not read.'}
      </p>
      <DataTable
        caption="Tools not used in your sessions"
        columns={[
          { key: 'option', header: 'Not used', render: ghost => <Link className={`${link} break-all`} to={pageOf({ decisionRef: ghost.decision_ref })}>{ghost.option}</Link> },
          { key: 'why', header: 'What happened', render: ghost => (
            <span className="flex flex-col"><span>{whyWords(ghost)}</span>{ghost.known !== 'observed' && <span className="text-text-secondary">Claimed by the agent</span>}</span>
          ) },
          { key: 'winner', header: 'Used instead', render: ghost => <span className="break-all">{ghost.winner ?? 'None'}</span> },
          { key: 'at', header: 'When', className: 'max-sm:hidden', render: ghost => <When at={ghost.at} /> },
        ]}
        data={data.ghosts}
        keyExtractor={ghost => JSON.stringify([ghost.decision_ref, ghost.option])}
        emptyMessage="Nothing was dropped in these sessions."
      />
      {data.ghosts.length < data.ghosts_total && <p className="text-text-secondary">{data.ghosts.length} of {data.ghosts_total} shown.</p>}
      {gaps.length > 0 && (
        <details>
          <summary className="cursor-pointer">Not recorded in these sessions</summary>
          <ul className="mt-1 list-disc pl-5 text-text-secondary">{gaps.map(gap => <li key={gap.kind}>{gap.text}</li>)}</ul>
        </details>
      )}
    </>
  );
}
