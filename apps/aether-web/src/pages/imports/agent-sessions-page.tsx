import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  Button, Card, DataTable, EmptyState, ErrorState, LoadingState, Modal, ModalBody, ModalFooter, ModalHeader,
  formatDate, formatInstant, useTimeContext, type TimeContext,
} from '@aether/ui';
import {
  removeSession, useSavedSessions, useSessionFile,
  type Inspection, type SessionEvent, type SessionRefused, type SessionSummary,
} from '@aether-app/features/agent-sessions';

const EVENTS_PER_PAGE = 200;
const WIDE = 'hidden md:table-cell'; // a column that only wide screens show

/** What importing the inspected file would do, and whether it can be done. */
const OUTCOMES: Record<Inspection['would'], { readonly text: string; readonly importable: boolean }> = {
  imported: { text: 'Nothing is saved yet. Check the file, then import it.', importable: true },
  replaced: { text: 'This is a newer file for a session you already imported. It will replace the saved one.', importable: true },
  unchanged: { text: 'This session is already imported. Importing it again changes nothing.', importable: false },
  older_than_stored: { text: 'You already imported a newer file for this session. This one will not replace it.', importable: false },
  conflict: { text: 'This session conflicts with one already in Aether, so it cannot be imported.', importable: false },
  import_blocked: { text: 'This session was erased after a privacy request, so it cannot be imported again.', importable: false },
  too_many_sessions: { text: 'You already have 500 saved sessions. Delete one, then choose this file again.', importable: false },
};

const RESULTS = {
  imported: 'Session imported.',
  replaced: 'Saved session replaced with the newer file.',
  unchanged: 'This session was already imported. Nothing changed.',
  older_than_stored: 'A newer file is already saved. Nothing changed.',
} as const;

const REFUSALS: Record<string, string> = {
  too_large: 'This file is larger than 5 MB, so it cannot be imported.',
  too_many_events: 'This file has more than 20,000 events, so it cannot be imported.',
  unsupported_format: 'This file uses a format this version of Aether does not support.',
  expired: 'This session ended more than 90 days ago, so it can no longer be imported.',
  in_the_future: 'This file has times in the future. Check the clock on the computer that recorded it.',
  digest_changed: 'The file changed after you checked it. Choose it again.',
  conflict: OUTCOMES.conflict.text,
  import_blocked: OUTCOMES.import_blocked.text,
  too_many_sessions: OUTCOMES.too_many_sessions.text,
  person_required: 'Sign in as a person to import sessions. API keys cannot.',
  legal_hold: 'This session is on legal hold and cannot be deleted.',
  signed_out: 'You are signed out. Sign in again, then choose the file again.',
  not_allowed: 'You do not have permission to do this in this workspace.',
  result_unknown: 'Aether did not answer, so it is not known whether this worked. Check the list below before you try again.',
  unavailable: 'Aether could not be reached or could not answer. Nothing was changed. Try again.',
};

function explain({ code, where }: SessionRefused): string {
  return REFUSALS[code]
    ?? `This is not a valid session file, so nothing was saved.${where ? ` The problem is at ${where}.` : ''}`;
}

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

const GAPS: Record<string, (count: number) => string> = {
  built_in_tools_not_recorded: () => 'Which built-in tools were available is not recorded.',
  call_without_result: n => `${plural(n, 'tool call has', 'tool calls have')} no recorded result.`,
  events_not_exported: n => `${plural(n, 'later event was', 'later events were')} left out because the file reached its limit.`,
  permission_without_call: n => `${plural(n, 'permission event', 'permission events')} could not be matched to a tool call.`,
  program_not_read: n => `${plural(n, 'command', 'commands')} could not be read, so some programs may be missing.`,
  recorder_error: n => `The recorder failed ${plural(n, 'time', 'times')}, so some events may be missing.`,
};

const listed = (items: SessionSummary['tools']) => items.map(item => `${item.name} (${item.count})`).join(', ') || 'None';
const repository = (summary: SessionSummary) => summary.repository ?? 'Unknown repository';

function Fact({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-text-secondary">{label}</dt>
      <dd className="mt-0.5 break-words text-text-primary">{children}</dd>
    </div>
  );
}

function Facts({ summary, time }: { readonly summary: SessionSummary; readonly time: TimeContext }) {
  const { test_results: tests, after_failure: next, forks } = summary;
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
      <Fact label="Repository">{repository(summary)}</Fact>
      <Fact label="Agent">
        {`${summary.agent_product} ${summary.agent_version ?? '(version unknown)'}, ${summary.environment}`}
      </Fact>
      <Fact label="Time">{`${formatInstant(summary.started_at, time)} to ${formatInstant(summary.last_event_at, time)}`}</Fact>
      <Fact label="Session end">{summary.ended ? 'Recorded' : 'Not recorded'}</Fact>
      <Fact label="Tools used">{listed(summary.tools)}</Fact>
      <Fact label="Programs run">{listed(summary.programs)}</Fact>
      <Fact label="Models">{summary.models.join(', ') || 'None named'}</Fact>
      <Fact label="Instruction files in its folder">
        {summary.instructions ? summary.instructions.map(({ name, digest }) => `${name} ${digest?.slice(0, 8) ?? '(could not be read)'}`).join(', ') || 'None' : 'Not recorded'}
      </Fact>
      <Fact label="Failed calls">
        {summary.failures === 0 ? 'None' : `${summary.failures}; next used the same tool ${next.same_tool}, another tool ${next.other_tool}`}
      </Fact>
      <Fact label="Permission denied">{summary.permission_denied}</Fact>
      <Fact label="Test results">{`${tests.passed} passed, ${tests.failed} failed, ${tests.unknown} unknown`}</Fact>
      <Fact label="Pull requests">{summary.pull_requests.map(number => `#${number}`).join(', ') || 'None'}</Fact>
      <Fact label="Agent said it changed approach">{`${forks.switched} switched, ${forks.gave_up} gave up`}</Fact>
      <Fact label="Deleted automatically">{formatDate(summary.expires_at, time)}</Fact>
    </dl>
  );
}

function detail(event: SessionEvent): string {
  return Object.entries(event)
    .filter(([name, value]) => !['seq', 'at', 'kind'].includes(name) && value !== null)
    .map(([name, value]) => `${name}: ${Array.isArray(value) ? value.join(', ') || 'none' : String(value)}`)
    .join(' · ');
}

const EVENT_COLUMNS = [
  { key: 'seq', header: 'No.', render: (event: SessionEvent) => event.seq },
  { key: 'at', header: 'Time (UTC)', className: 'whitespace-nowrap', render: (event: SessionEvent) => event.at },
  { key: 'kind', header: 'Event', render: (event: SessionEvent) => event.kind },
  { key: 'detail', header: 'Recorded fields', className: 'min-w-64 break-all', render: detail },
];

function Events({ events }: { readonly events: readonly SessionEvent[] }) {
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(0);
  const end = Math.min(start + EVENTS_PER_PAGE, events.length);
  return (
    <div className="space-y-2">
      <Button variant="secondary" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide events' : `Show all ${events.length} events`}
      </Button>
      {open && (
        <div role="group" aria-label="Events, scrollable" tabIndex={0} className="max-h-96 overflow-auto">
          <DataTable
            caption="Every event in the file"
            className="overflow-visible"
            columns={EVENT_COLUMNS}
            data={events.slice(start, end)}
            keyExtractor={event => String(event.seq)}
          />
        </div>
      )}
      {open && events.length > EVENTS_PER_PAGE && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
          <span>{`Events ${start + 1} to ${end} of ${events.length}`}</span>
          <Button variant="secondary" size="sm" disabled={start === 0} onClick={() => setStart(start - EVENTS_PER_PAGE)}>Previous</Button>
          <Button variant="secondary" size="sm" disabled={end === events.length} onClick={() => setStart(end)}>Next</Button>
        </div>
      )}
    </div>
  );
}

export function AgentSessionsPage() {
  const time = useTimeContext();
  const [cursors, setCursors] = useState<readonly string[]>([]);
  const saved = useSavedSessions(cursors.at(-1) ?? null);
  const file = useSessionFile();
  const [done, setDone] = useState('');
  const [deleting, setDeleting] = useState<SessionSummary | null>(null);
  const [notDeleted, setNotDeleted] = useState<SessionRefused | null>(null);

  // The button that was used disappears, so keyboard focus moves to what happened.
  const messages = useRef<HTMLDivElement>(null);
  const [finished, setFinished] = useState(0);
  useEffect(() => {
    if (finished > 0) messages.current?.focus();
  }, [finished]);

  const reload = () => {
    setCursors([]);
    saved.refresh();
  };

  const choose = (chosen: File | undefined) => {
    if (!chosen) return;
    setDone('');
    setNotDeleted(null);
    void file.choose(chosen);
  };

  const confirm = async () => {
    const outcome = await file.confirm();
    if (outcome) setDone(RESULTS[outcome.result]);
    setFinished(count => count + 1);
    reload();
  };

  const remove = async (session: SessionSummary) => {
    setDeleting(null);
    setDone('');
    const refusal = await removeSession(session.session_ref);
    setNotDeleted(refusal);
    if (!refusal) setDone('Session deleted.');
    setFinished(count => count + 1);
    void file.recheck(session.session_ref);
    reload();
  };

  const problem = file.refused ?? notDeleted;
  const inspection = file.chosen?.inspection;
  const sessions = saved.page?.sessions ?? [];

  const columns = [
    {
      key: 'repository',
      header: 'Repository',
      // A phone has no room for the columns below, so their facts move into this cell.
      render: ({ summary }: { summary: SessionSummary }) => (
        <>
          <span className="[overflow-wrap:anywhere]">{repository(summary)}</span>
          <div className="mt-1 space-y-0.5 text-text-secondary md:hidden">
            <div>Started {formatInstant(summary.started_at, time)}</div>
            <div>{plural(summary.event_count, 'event', 'events')}</div>
            <div>Deleted automatically {formatDate(summary.expires_at, time)}</div>
          </div>
        </>
      ),
    },
    { key: 'started', header: 'Started', className: WIDE, render: (row: { summary: SessionSummary }) => formatInstant(row.summary.started_at, time) },
    { key: 'events', header: 'Events', className: WIDE, render: (row: { summary: SessionSummary }) => row.summary.event_count },
    { key: 'expires', header: 'Deleted automatically', className: WIDE, render: (row: { summary: SessionSummary }) => formatDate(row.summary.expires_at, time) },
    {
      key: 'delete',
      header: 'Action',
      className: 'w-px whitespace-nowrap',
      render: ({ summary }: { summary: SessionSummary }) => {
        const session = `the session from ${formatInstant(summary.started_at, time)} in ${repository(summary)}`;
        return (
          <div className="flex gap-1 max-sm:flex-col">
            <Button asChild variant="secondary" size="sm">
              <Link to={`/explore?view=flight&session=${summary.session_ref}`} aria-label={`Open ${session}`}>Open</Link>
            </Button>
            <Button variant="ghost" size="sm" aria-label={`Delete ${session}`} onClick={() => setDeleting(summary)}>Delete</Button>
          </div>
        );
      },
    },
  ];

  return (
    <div className="space-y-6 p-4 sm:p-8">
      <div>
        <Link to="/imports" className="text-sm text-accent hover:underline">Imports</Link>
        <h1 className="mt-1 text-xl font-semibold text-text-primary">Agent sessions</h1>
        <p className="mt-0.5 text-sm text-text-secondary">See what your coding agents did. Only you can see the sessions you import.</p>
      </div>

      {saved.off ? (
        <EmptyState
          title="Agent session import is turned off"
          description="Whoever runs this Aether can turn it on with AGENT_SESSION_IMPORT_ENABLED."
        />
      ) : (
        <>
          <Card className="space-y-3">
            <h2 className="text-sm font-medium text-text-primary">Import a session</h2>
            <p className="text-sm text-text-secondary">
              The file lists what the agent did. It does not contain prompts, code or file contents.
            </p>
            <input
              type="file"
              accept=".json,application/json"
              aria-label="Session file"
              disabled={file.busy && !!file.chosen}
              onChange={event => {
                choose(event.target.files?.[0]);
                event.target.value = ''; // so choosing the same file again counts
              }}
              className="max-w-full text-sm text-text-secondary"
            />
            <div ref={messages} tabIndex={-1} className="space-y-3">
              <p role="status" className="text-sm text-text-secondary">
                {file.busy ? (file.chosen ? 'Importing…' : 'Checking the file…') : done}
              </p>
              {problem && <p role="alert" className="text-sm text-danger">{explain(problem)}</p>}
            </div>
          </Card>

          {file.chosen && inspection && (
            <section aria-label="What the file contains" className="ui-card space-y-4">
              <div>
                <h2 className="text-sm font-medium text-text-primary">What the file contains</h2>
                <p className="mt-0.5 break-all text-xs text-text-secondary">{file.chosen.name}</p>
              </div>
              <Facts summary={inspection.summary} time={time} />
              <div>
                <h3 className="text-xs text-text-secondary">Not in this file</h3>
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-text-secondary">
                  {inspection.summary.gaps.map(gap => (
                    <li key={gap.kind}>{GAPS[gap.kind]?.(gap.count) ?? `${gap.kind}: ${gap.count}`}</li>
                  ))}
                </ul>
              </div>
              <Events key={inspection.digest} events={inspection.record.events} />
              <p className="text-sm text-text-primary">{OUTCOMES[inspection.would].text}</p>
              {OUTCOMES[inspection.would].importable && (
                <Button onClick={() => void confirm()} disabled={file.busy}>Import this session</Button>
              )}
            </section>
          )}

          <section aria-label="Imported sessions" className="space-y-3">
            <h2 className="text-sm font-medium text-text-primary">Imported sessions</h2>
            {saved.loading && !saved.page ? (
              <LoadingState lines={4} />
            ) : saved.error ? (
              <ErrorState title="Sessions could not be loaded" message={saved.error} onRetry={saved.refresh} />
            ) : sessions.length === 0 && cursors.length === 0 ? (
              <EmptyState title="No sessions imported yet" description="Choose a session file above to check it and import it." />
            ) : (
              <DataTable
                caption="Imported sessions"
                columns={columns}
                data={sessions}
                keyExtractor={row => row.summary.session_ref}
              />
            )}
            {(cursors.length > 0 || saved.page?.next_cursor) && (
              <div className="flex gap-2">
                <Button variant="secondary" size="sm" disabled={cursors.length === 0} onClick={() => setCursors(cursors.slice(0, -1))}>
                  Newer sessions
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={!saved.page?.next_cursor}
                  onClick={() => saved.page?.next_cursor && setCursors([...cursors, saved.page.next_cursor])}
                >
                  Older sessions
                </Button>
              </div>
            )}
          </section>
        </>
      )}

      <Modal open={deleting !== null} onClose={() => setDeleting(null)} label="Delete this session?">
        <ModalHeader><h2 className="text-sm font-medium text-text-primary">Delete this session?</h2></ModalHeader>
        <ModalBody>
          <p className="text-sm text-text-secondary">
            {deleting && `This deletes the session from ${formatInstant(deleting.started_at, time)} in ${repository(deleting)} from Aether. Your copy of the file is not affected.`}
          </p>
        </ModalBody>
        <ModalFooter>
          <Button variant="ghost" size="sm" onClick={() => setDeleting(null)}>Keep session</Button>
          <Button variant="danger" size="sm" onClick={() => deleting && void remove(deleting)}>Delete session</Button>
        </ModalFooter>
      </Modal>
    </div>
  );
}
