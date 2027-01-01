import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { z } from 'zod';
import { Button, DataTable, ErrorState, LoadingState, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { restClient } from '@aether-app/lib/api/rest/client';
import { INFO, INK, SURFACE } from '../flight-recorder/drawing';
import { plural } from '../flight-recorder/model';
import { allowed } from '../ghost-market/api';
import { pageOf } from './api';

const names = z.array(z.string());
const ambiguous = z.object({ state: z.literal('ambiguous'), runs: names });
const unknown = z.object({ state: z.literal('unknown'), reason: z.string() });
const fork = z.object({
  decision_ref: z.string(), at: z.string(), known: z.boolean(), used: names, others: names, tried: names, refused: names, unfit: names, list_complete: z.boolean(),
});
const rewindSchema = z.discriminatedUnion('state', [
  ambiguous, unknown, z.object({ state: z.literal('not_taken_back') }),
  z.object({
    state: z.literal('observed'), agent: z.string(), run: z.string().nullable(), task: z.string().nullable(),
    ended: z.object({ outcome: z.string(), at: z.string() }), accepted_later: z.string().nullable(), forks: z.array(fork), earliest: z.string().nullable(), complete: z.boolean(),
  }),
]);
const work = z.enum(['held', 'taken_back', 'failed', 'not_over', 'unclear', 'no_verdict']);
const echoesSchema = z.discriminatedUnion('state', [
  ambiguous, unknown,
  z.object({
    state: z.literal('observed'), total: z.number(), counts: z.partialRecord(work, z.number()),
    found: z.array(z.object({ decision_ref: z.string(), agent: z.string().nullable(), run: z.string().nullable(), at: z.string(), work })),
  }),
]);
type Rewind = z.infer<typeof rewindSchema>;
type Observed = Extract<Rewind, { state: 'observed' }>;
type Fork = z.infer<typeof fork>;

const UNKNOWN: Record<string, string> = {
  task_not_recorded: 'Unknown: the record does not say which task this decision belongs to.',
  outcome_not_placed: 'Unknown: something was taken back, but the record does not say which work it was. It could be about other work.',
  not_read: 'Unknown: this decision is older than the part of the record that is read here.',
  options_not_recorded: 'Unknown: the options of this decision are not recorded, so none can be compared with it.',
};

interface Address { readonly decisionRef: string; readonly agent: string; readonly run: string | null }

const asked = ({ decisionRef, agent, run }: Address) => String(new URLSearchParams({ decision: decisionRef, agent, ...(run && { run }) }));
const link = 'text-text-primary underline hover:no-underline break-all';
const ENDED: Record<string, string> = {
  failed: 'The task failed', rejected: 'The work was rejected', reopened: 'The work was reopened', reversed: 'The work was reversed',
  refunded: 'The work was refunded', charged_back: 'The payment was charged back',
};
const WORK = { held: 'Held', taken_back: 'Taken back', failed: 'The task failed', not_over: 'Accepted, seven days not over', unclear: 'Unclear', no_verdict: 'No verdict on record' };

function When({ at }: { readonly at: string }) {
  return <>{formatDateTime(at, useTimeContext())}</>;
}

/** What became of the work that this decision was part of: the way back from its end, and decisions like it. */
export function Afterwards(address: Address) {
  const { data, error, refetch } = useQuery({
    key: `rewind:${asked(address)}`, fetcher: () => allowed(restClient.get(`/v1/choice360/rewind?${asked(address)}`, rewindSchema)),
  });
  if (data === 'not_allowed') return null;                  // no such decision for this account: the page above says so
  return (
    <section aria-labelledby="afterwards" className="flex min-w-0 flex-col gap-3 border-t border-border-default pt-4 text-sm text-text-primary">
      <h2 id="afterwards" className="text-base font-semibold">What happened afterwards</h2>
      {data ? <WayBack rewind={data} here={address} /> : error
        ? <ErrorState title="What happened afterwards could not be loaded" message="Try again in a moment." onRetry={refetch} />
        : <LoadingState lines={3} />}
      {data && data.state !== 'ambiguous' && <Echoes {...address} />}
    </section>
  );
}

function WayBack({ rewind, here }: { readonly rewind: Rewind; readonly here: Address }) {
  if (rewind.state === 'ambiguous') return <p>Several decisions have this name, so it is unknown which one this is. Open it from a list to see the right one.</p>;
  if (rewind.state === 'unknown') return <p>{UNKNOWN[rewind.reason] ?? 'Unknown.'}</p>;
  if (rewind.state === 'not_taken_back') return <p>Nothing on record says that this work failed or was taken back.</p>;
  return (
    <>
      <p><strong className="font-medium">{ENDED[rewind.ended.outcome] ?? `The work ended as ${rewind.ended.outcome.replace(/_/g, ' ')}`}</strong> on <When at={rewind.ended.at} />.{rewind.accepted_later && <> It was accepted later, on <When at={rewind.accepted_later} />.</>} These are the decisions of the task, from the last back to the first.</p>
      <ol aria-label="Decisions, newest first" className="flex min-w-0 flex-col">
        {rewind.forks.map((step, index) => <Step key={step.decision_ref} step={step} rewind={rewind} here={here} last={index === rewind.forks.length - 1} />)}
      </ol>
      <p className="text-text-secondary">
        {rewind.earliest ? 'Nobody knows whether another option would have worked.' : 'No decision here has another open option on record.'}
        {!rewind.complete && ' Older decisions of this work may not have been read.'}
      </p>
    </>
  );
}

const Listed = ({ label, options }: { readonly label: string; readonly options: readonly string[] }): ReactNode => (
  options.length ? <span className="block break-words">{label}: {options.join(', ')}</span> : null
);

/** One decision on the way back. A solid mark had nothing else open; a hollow one had. */
function Step({ step, rewind, here, last }: { readonly step: Fork; readonly rewind: Observed; readonly here: Address; readonly last: boolean }) {
  const first = step.decision_ref === rewind.earliest;
  const open = step.others.length > 0;
  return (
    <li data-earliest={first || undefined} className="flex min-w-0 gap-3">
      <div className="relative w-6 shrink-0">
        <svg aria-hidden="true" className="absolute inset-0 h-full w-full">
          {!last && <line x1={12} x2={12} y1={12} y2="100%" stroke={INK} strokeWidth={2} />}
          {first && <circle cx={12} cy={12} r={10.5} fill={SURFACE} stroke="var(--color-text-primary)" strokeWidth={1.5} />}
          <circle cx={12} cy={12} r={6} fill={open || !step.known ? SURFACE : INK} stroke={open ? INFO : INK} strokeWidth={2} strokeDasharray={step.known ? undefined : '3 2'} />
        </svg>
      </div>
      <div className="min-w-0 pb-4">
        {first && <span className="block font-medium">Earliest decision with another open option on record</span>}
        {step.decision_ref === here.decisionRef
          ? <span className="font-medium">This decision</span>
          : <Link className={link} to={pageOf({ decisionRef: step.decision_ref, agent: rewind.agent, run: rewind.run })}>{step.decision_ref}</Link>}
        <span className="block text-text-secondary"><When at={step.at} /></span>
        <Listed label="Used" options={step.used} />
        <Listed label="Also open" options={step.others} />
        <Listed label="Tried first" options={step.tried} />
        <Listed label="Refused" options={step.refused} />
        <Listed label="Could not do it" options={step.unfit} />
        {!step.known && <span className="block text-text-secondary">The options are not recorded</span>}
        {step.known && !open && <span className="block text-text-secondary">{step.list_complete ? 'No other option was open' : 'No other open option is on record'}</span>}
      </div>
    </li>
  );
}

function Echoes(address: Address) {
  const [wanted, setWanted] = useState(false);
  const box = useRef<HTMLElement>(null);
  // The button that was pressed is gone, so the keyboard goes on from the answer.
  useEffect(() => { if (wanted) box.current?.focus(); }, [wanted]);
  return (
    <section ref={box} tabIndex={-1} aria-label="Similar decisions" className="flex min-w-0 flex-col items-start gap-2 focus:outline-none">
      {!wanted && <Button variant="secondary" size="sm" onClick={() => setWanted(true)}>Find similar decisions</Button>}
      {wanted && <Similar {...address} />}
    </section>
  );
}

function Similar(address: Address) {
  const { data, error, refetch } = useQuery({
    key: `echoes:${asked(address)}`, fetcher: () => allowed(restClient.get(`/v1/choice360/echoes?${asked(address)}`, echoesSchema)),
  });
  if (!data) return error ? <ErrorState title="Similar decisions could not be loaded" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={3} />;
  if (data === 'not_allowed' || data.state === 'ambiguous') return <p role="status">Similar decisions are not available for this one.</p>;
  if (data.state === 'unknown') return <p role="status">{UNKNOWN[data.reason] ?? 'Unknown.'}</p>;
  if (!data.total) return <p role="status">No other decision here had the same options, the same refusals and the same path.</p>;
  const { held = 0, taken_back: back = 0, failed = 0, not_over: waiting = 0, unclear = 0, no_verdict: open = 0 } = data.counts;
  const rest = [failed && `${failed} failed`, waiting && `${waiting} ${waiting === 1 ? 'is' : 'are'} accepted but ${waiting === 1 ? 'its' : 'their'} seven days are not over`,
    unclear && `${unclear} ${unclear === 1 ? 'is' : 'are'} unclear`, open && `${open} ${open === 1 ? 'has' : 'have'} no verdict on record`].filter(Boolean);
  return (
    <>
      <h3 className="font-medium">Similar decisions</h3>
      <p role="status">{plural(data.total, 'other decision', 'other decisions')} had the same options, the same refusals and the same path. Of their work, {held} held, {back} {back === 1 ? 'was' : 'were'} taken back{rest.map(part => `, ${part}`)}.</p>
      <div className="w-full min-w-0">
        <DataTable
          caption="Similar decisions"
          columns={[
            { key: 'decision', header: 'Decision', render: row => (
              <><Link className={link} to={pageOf({ decisionRef: row.decision_ref, agent: row.agent, run: row.run })}>{row.decision_ref}</Link><span className="block break-all text-text-secondary">{row.agent}</span></>
            ) },
            { key: 'work', header: 'Its work', render: row => WORK[row.work] },
            { key: 'at', header: 'When', className: 'max-sm:hidden', render: row => <When at={row.at} /> },
          ]}
          data={data.found}
          keyExtractor={row => JSON.stringify([row.agent, row.run, row.decision_ref])}
        />
      </div>
      {data.found.length < data.total && <p className="text-text-secondary">The newest {data.found.length} of {data.total} are listed.</p>}
    </>
  );
}
