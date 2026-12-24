import type { ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import { DataTable, EmptyState, ErrorState, LoadingState, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { useLastAnswer } from '@aether-app/lib/use-last-answer';
import { plural } from '../flight-recorder/model';
import { fetchLeaderboard, fetchSessionEffort, isRanked, type AgentRow, type KindRow, type Leaderboard, type RankedRow } from './api';
import { RangeDrawing, percent } from './ranges';

function When({ at }: { readonly at: string }) {
  return <>{formatDateTime(at, useTimeContext())}</>;
}

/** What a phone has no column for. */
const Narrow = ({ children }: { readonly children: ReactNode }) => <span className="block text-text-secondary sm:hidden">{children}</span>;

/** Tracked agents by accepted work that held, and what came back to people. It never ranks or times a person. */
export function AgentLeaderboard() {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1100px] flex-col gap-6 text-sm text-text-primary sm:p-4">
      <header>
        <h1 className="text-lg font-semibold">Agent leaderboard</h1>
        <p className="text-text-secondary">Which agents&apos; accepted work held. This is reported by the agents. Aether did not verify it.</p>
      </header>
      <Agents />
      <OwnSessions />
    </div>
  );
}

function Agents() {
  const [params] = useSearchParams();
  const query = new URLSearchParams([...params].filter(([name, value]) => ['from', 'to'].includes(name) && value));
  const { data: answer, error, refetch } = useQuery({ key: `leaderboard:${query}`, fetcher: () => fetchLeaderboard(String(query)) });
  const { shown: data, waiting } = useLastAnswer(answer, error);
  if (!data) {
    return error ? <ErrorState title="The leaderboard could not be loaded" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={8} />;
  }
  if (data === 'not_allowed') return <EmptyState title="Nothing here for this account" description="You may not see the agents of this workspace, or no agent is connected." />;
  if (!data.agents.length && !data.source_truncated) {
    return <EmptyState title="No finished work in this period" description="Something appears here once an agent reports that a task ended or was accepted." />;
  }
  const ranked = data.agents.filter(isRanked);
  const { start, end } = data.window;
  return (
    <>
      <p role="status" className="sr-only">{waiting ? 'Loading the next answer' : ''}</p>
      <div aria-busy={waiting} className={`flex min-w-0 flex-col gap-6 ${waiting ? 'opacity-60' : ''}`}>
        <div className="flex flex-col gap-1 text-text-secondary">
          <p>Work held if it was accepted and nobody took it back within {data.days} days: not rejected, reopened, reversed or refunded. Work whose {data.days} days are not over is not counted yet.</p>
          {start && end && <p>From <When at={start} /> to <When at={end} />.{data.source_truncated && ' Older work was not read.'}</p>}
        </div>
        <Ranked rows={ranked} data={data} />
        <Unranked rows={data.agents.filter(row => !isRanked(row))} data={data} />
        <Effort kinds={data.effort.kinds} />
        {data.began_earlier > 0 && (
          <p className="text-text-secondary">
            Not counted here: {plural(data.began_earlier, 'piece of work', 'pieces of work')} that ended or came back in this period but began, or was accepted, too long before it.
          </p>
        )}
      </div>
    </>
  );
}

/** What stands beside the share and is not part of it. */
function Beside({ row }: { readonly row: AgentRow }) {
  const said = [row.rejected > 0 && `Rejected: ${row.rejected}`, row.unclear > 0 && `Unclear: ${row.unclear}`].filter(Boolean);
  return said.length ? <span className="block text-text-secondary">{said.join(', ')}</span> : null;
}

const held = (row: AgentRow) => (row.followed_up ? `${row.held} of ${row.followed_up}` : 'None yet');

function Ranked({ rows, data }: { readonly rows: readonly RankedRow[]; readonly data: Leaderboard }) {
  if (!rows.length) {
    return <p role="status" className="rounded border border-border-default bg-surface-raised p-4">No agent can be ranked yet. At least two agents each need {data.needed} pieces of accepted work whose {data.days} days are over, of kinds that others did often enough to compare.</p>;
  }
  const shared = (row: RankedRow) => rows.filter(other => other.rank === row.rank).length > 1;
  return (
    <section className="flex min-w-0 flex-col gap-3 rounded border border-border-default bg-surface-raised p-4">
      <h2 className="text-base font-semibold">Share of accepted work that held</h2>
      <RangeDrawing rows={rows} />
      <p className="text-text-secondary">
        Each share is adjusted for the kinds of work an agent did, so it can differ from the plain count beside it. Agents whose ranges overlap share a rank: this much work does not show a difference between them. Harder work within one kind is not visible here. Rejections are counted under the agent&apos;s name, because work that was never accepted is not part of the share.
      </p>
      <DataTable
        caption="Ranked agents"
        columns={[
          { key: 'rank', header: 'Rank', className: 'tabular-nums', render: row => `${row.rank}${shared(row) ? ', shared' : ''}` },
          { key: 'agent', header: 'Agent', render: row => <><span className="break-all">{row.agent}</span><Narrow>{held(row)} held</Narrow><Beside row={row} /></> },
          { key: 'share', header: 'Adjusted share', className: 'tabular-nums', render: row => <>{percent(row.adjusted)}<span className="block text-text-secondary">{percent(row.low)} to {percent(row.high)}</span></> },
          { key: 'held', header: 'Held', className: 'max-sm:hidden tabular-nums', render: row => <>{held(row)}{row.compared < row.followed_up && <span className="block text-text-secondary">{row.compared} compared</span>}</> },
          { key: 'open', header: 'Not over yet', className: 'max-sm:hidden tabular-nums', render: row => row.not_over },
          { key: 'failed', header: 'Failed tasks', className: 'max-sm:hidden tabular-nums', render: row => row.failed },
        ]}
        data={[...rows]}
        keyExtractor={row => row.agent}
      />
    </section>
  );
}

function Unranked({ rows, data: { needed, days } }: { readonly rows: readonly AgentRow[]; readonly data: Leaderboard }) {
  if (!rows.length) return null;
  const reasons = {
    too_few: `Fewer than ${needed} pieces of accepted work whose ${days} days are over`,
    unclear: 'Unclear for too much of its work: the verdicts on record could belong to several pieces',
    nothing_to_compare: `Too little of its work is of a kind that others did at least ${needed} times`, nobody_to_rank_with: 'No other agent can be ranked beside it',
  };
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">Without a rank</h2>
      <DataTable
        caption="Agents without a rank"
        columns={[
          { key: 'agent', header: 'Agent', render: row => <><span className="break-all">{row.agent}</span><span className="block text-text-secondary">{row.reason && reasons[row.reason]}</span><Beside row={row} /></> },
          { key: 'held', header: 'Held', className: 'whitespace-nowrap tabular-nums', render: held },
          { key: 'open', header: 'Not over yet', className: 'max-sm:hidden tabular-nums', render: row => row.not_over },
          { key: 'finished', header: 'Finished without a verdict', className: 'max-sm:hidden tabular-nums', render: row => row.no_verdict },
          { key: 'failed', header: 'Failed tasks', className: 'max-sm:hidden tabular-nums', render: row => row.failed },
        ]}
        data={[...rows]}
        keyExtractor={row => row.agent}
      />
    </section>
  );
}

const BACK = [
  ['reviews', 'Verdicts given'], ['rejected', 'Rejected'], ['reopened', 'Reopened'], ['reversed', 'Reversed or refunded'], ['corrected', 'Corrected'], ['asked_again', 'Asked again'],
] as const;

function Effort({ kinds }: { readonly kinds: readonly KindRow[] }) {
  if (!kinds.length) return null;
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">What came back to people</h2>
      <p className="text-text-secondary">How often each kind of work needed someone again. This describes the work, never a person, and how long it took is not recorded.</p>
      <DataTable
        caption="What came back to people"
        columns={[
          { key: 'kind', header: 'Kind of work', render: row => <><span className="break-all">{row.kind ?? 'Kind not recorded'}</span><span className="block text-text-secondary">{plural(row.works, 'piece of work', 'pieces of work')}</span></> },
          ...BACK.map(([key, header]) => ({ key, header, className: 'max-sm:hidden tabular-nums', render: (row: KindRow) => row[key] })),
          { key: 'all', header: 'What came back', className: 'sm:hidden', render: row => (
            <dl className="grid grid-cols-[1fr_auto] gap-x-3">
              {BACK.map(([key, header]) => [<dt key={key} className="text-text-secondary">{header}</dt>, <dd key={`${key}-n`} className="text-right tabular-nums">{row[key]}</dd>])}
            </dl>
          ) },
        ]}
        data={[...kinds]}
        keyExtractor={row => JSON.stringify(row.kind)}
      />
    </section>
  );
}

const MISSING = 'Sessions that were not imported cannot be counted here.';

/** Read and shown apart from the workspace's agents, and never ranked. */
function OwnSessions() {
  const { data, error, refetch } = useQuery({ key: 'leaderboard:sessions', fetcher: fetchSessionEffort });
  if (data === 'not_allowed') return null;
  return (
    <section aria-labelledby="own-effort" className="flex min-w-0 flex-col gap-2 border-t border-border-default pt-6">
      <h2 id="own-effort" className="text-base font-semibold">Your imported sessions</h2>
      {data ? (data.sessions ? (
        <>
          <p>In {data.asked_further} of {plural(data.sessions, 'session', 'sessions')} the agent was asked for something more: {plural(data.further_requests, 'more request', 'more requests')} in all. What for is not recorded.{data.more && ' Older sessions were not read.'}</p>
          <p className="text-text-secondary">Only you can see this. Session files do not say whether the work was accepted, so they are not ranked. {MISSING}</p>
        </>
      ) : <p className="text-text-secondary">You have no imported session. {MISSING}</p>) : error
        ? <ErrorState title="Your sessions could not be loaded" message="Try again in a moment." onRetry={refetch} />
        : <LoadingState lines={2} />}
    </section>
  );
}
