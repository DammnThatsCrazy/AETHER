import { useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Button, Card, CardContent, EmptyState, ErrorState, LoadingState, Select, formatDateTime, formatInstant, useTimeContext,
} from '@aether/ui';
import type { Run } from './api';
import { decisionWords, listGaps, moments, productName, readSteps, type Step } from './model';
import { RunTable } from './run-table';
import { TimeRuler } from './time-ruler';
import { useRun } from './use-run';

interface FlightRecorderProps {
  /** The saved session to show, or null when the address names none. */
  readonly sessionRef: string | null;
  /** Called with the decision and, when an earlier moment is shown, that moment. */
  readonly onOpenDecision?: ((decisionRef: string, asOf: string | null) => void) | undefined;
}

const MOST_LISTED = 20;

const chooseSession = <Link to="/imports/agent-sessions" className="text-sm text-accent hover:underline">Choose a session</Link>;

/** One imported agent session over time. */
export function FlightRecorder({ sessionRef, onOpenDecision }: FlightRecorderProps) {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1400px] flex-col gap-4 sm:p-4">
      <header>
        <h1 className="text-lg font-semibold text-text-primary">Flight Recorder</h1>
        <p className="text-sm text-text-secondary">What an agent did, step by step, from a session file that you imported.</p>
      </header>
      {sessionRef
        ? <Recorder key={sessionRef} sessionRef={sessionRef} onOpenDecision={onOpenDecision} />
        : <EmptyState title="No session chosen" description="Open one of your imported agent sessions." action={chooseSession} />}
    </div>
  );
}

function Recorder({ sessionRef, onOpenDecision }: { readonly sessionRef: string } & Pick<FlightRecorderProps, 'onOpenDecision'>) {
  const [asOf, setAsOf] = useState('');
  const { run, arrivals, gone, error, refetch } = useRun(sessionRef, asOf || null);
  if (gone) {
    return (
      <EmptyState
        title="This session is not available"
        description="It was deleted or its time ran out, or the address is wrong. You can see only sessions that you imported."
        action={chooseSession}
      />
    );
  }
  const options = moments(arrivals);
  return (
    <>
      {options.length > 0 && <div><Select label="Show what Aether knew" options={options} value={asOf} onChange={setAsOf} /></div>}
      {run && error && <p role="alert" className="text-sm text-text-primary">This session could not be checked again. What you see may be out of date.</p>}
      {run ? <RunView key={asOf} run={run} onOpenDecision={onOpenDecision} />
        : error ? <ErrorState title="The session could not be loaded" message="Try again in a moment." onRetry={refetch} />
          : <LoadingState lines={6} />}
    </>
  );
}

function RunView({ run, onOpenDecision }: { readonly run: Run } & Pick<FlightRecorderProps, 'onOpenDecision'>) {
  const time = useTimeContext();
  const read = useMemo(() => readSteps(run), [run]);
  const [chosen, setChosen] = useState<readonly number[]>([]);
  const selected = useMemo(() => chosen.flatMap(seq => read.bySeq.get(seq) ?? []), [chosen, read]);
  const { as_of: asOf, known_events: known, total_events: total } = run.knowledge;

  const select = (steps: readonly Step[]) => {
    setChosen(steps.map(step => step.seq));
    if (steps.length === 1 && steps[0]!.decision) onOpenDecision?.(steps[0]!.decision.decision_ref, asOf);
  };

  return (
    <>
      <Card><CardContent className="flex flex-col gap-1 text-sm">
        <p className="font-medium text-text-primary">
          {run.repository ?? 'Repository not recorded'}, {productName(run.agent_product)}
        </p>
        {run.started_at && run.last_event_at && (
          <p className="text-text-secondary">
            {formatInstant(run.started_at, time)} to {formatInstant(run.last_event_at, time)}.
            {run.ended ? ' The session ended.' : ' No end was recorded.'}
          </p>
        )}
        <p className="text-text-primary">Reported by your file, not verified by Aether.</p>
        {asOf && (
          <p className="text-text-primary">
            {known === 0
              ? `At ${formatDateTime(asOf, time)}, Aether knew nothing about this session yet.`
              : `At ${formatDateTime(asOf, time)}, Aether knew of ${known} of ${total} events.`}
          </p>
        )}
      </CardContent></Card>
      {read.steps.length > 0 && (
        <>
          <section aria-label="Run over time" className="min-w-0">
            <TimeRuler run={run} read={read} selected={selected} onSelect={select} />
          </section>
          <p role="status" aria-label="Opened step" className="sr-only">
            {selected.length === 1 ? `Step ${selected[0]!.seq} is open. Its details are after the ruler.`
              : selected.length > 1 ? `${selected.length} steps are open. They are listed after the ruler.` : ''}
          </p>
          {selected.length > 0 && <Selected steps={selected} bySeq={read.bySeq} onSelect={select} />}
          <section>
            <h2 className="mb-1 text-sm font-medium text-text-primary">Not recorded</h2>
            <ul aria-label="Not recorded" className="list-disc pl-5 text-xs text-text-secondary">
              {listGaps(run.gaps, read.shownAt).map(gap => <li key={gap.kind}>{gap.text}</li>)}
            </ul>
          </section>
          <section className="min-w-0">
            <h2 className="mb-1 text-sm font-medium text-text-primary">Every step</h2>
            <RunTable steps={read.steps} selected={selected} onSelect={select} />
          </section>
        </>
      )}
    </>
  );
}

interface SelectedProps {
  readonly steps: readonly Step[];
  readonly bySeq: ReadonlyMap<number, Step>;
  readonly onSelect: (steps: readonly Step[]) => void;
}

const NO_NEXT = {
  none: 'No later tool use by this agent is recorded.',
  stopped: 'This agent stopped before it used another tool.',
  new_request: 'A new request came in, so what this agent used next is not shown as its answer to this step.',
} as const;

function Selected({ steps, bySeq, onSelect }: SelectedProps) {
  const time = useTimeContext();
  const only = steps.length === 1 ? steps[0]! : null;
  const next = only?.decision?.next_seq != null ? bySeq.get(only.decision.next_seq) : undefined;
  const panel = useRef<HTMLElement>(null);
  const link = (step: Step) => (
    // The button goes away with the step it was on, so the panel takes the keyboard.
    <Button variant="secondary" size="sm" onClick={() => { onSelect([step]); panel.current?.focus(); }}>Step {step.seq}: {step.detail || step.what}</Button>
  );
  return (
    <section ref={panel} tabIndex={-1} aria-label="Selected step" className="rounded border border-border-default bg-surface-raised p-3 text-xs text-text-primary">
      {only ? (
        <>
          <h2 className="text-sm font-medium">Step {only.seq}: {only.what}</h2>
          <p>{formatDateTime(only.at, time)}, {only.agent}</p>
          {[only.detail, only.result, only.claimed ? 'Claimed by the agent' : '', decisionWords(only), ...only.missing]
            .filter(Boolean).map(text => <p key={text}>{text}</p>)}
          {only.decision && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {only.lane === 'unknown' ? 'What came next is unknown, because it is not known which agent this was.'
                : next ? <>What this agent used next: {link(next)}</> : NO_NEXT[only.decision.no_next ?? 'none']}
            </div>
          )}
        </>
      ) : (
        <>
          <h2 className="mb-2 text-sm font-medium">{`${steps.length} steps too close together to draw apart`}</h2>
          <div className="flex flex-wrap gap-2">{steps.slice(0, MOST_LISTED).map(step => <span key={step.seq}>{link(step)}</span>)}</div>
          {steps.length > MOST_LISTED && <p className="mt-2">These are the first {MOST_LISTED}. The table below lists all of them.</p>}
        </>
      )}
    </section>
  );
}
