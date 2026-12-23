import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Button, DataTable, EmptyState, ErrorState, LoadingState, Select, formatDateTime, useTimeContext,
} from '@aether/ui';
import { moments } from '../flight-recorder/model';
import { useRechecked } from '../flight-recorder/use-run';
import { fetchDecision, pageOf, type DecisionAddress, type DecisionAnswer, type ExplainedDecision } from './api';
import { Fingerprint, Timeline } from './timeline';
import {
  askedBy, choiceWords, differences, evidenceWords, factRows, gapWords, headline, known, laterWords, outcome, permissionWords, reasonWords, resultWords, shapeWords,
} from './words';

interface Choice360Props extends DecisionAddress {
  /** An earlier moment to compare with from the start. */
  readonly asOf?: string | null | undefined;
}

/** The chosen view has a strong outline and an underline, so it does not depend on color. */
const PRESSED = 'aria-pressed:border-text-primary aria-pressed:underline aria-pressed:underline-offset-4';

const useDecision = (address: DecisionAddress, asOf: string | null) => useRechecked<DecisionAnswer | 'gone'>(
  `choice-360:${pageOf(address)}:${asOf ?? 'now'}`, () => fetchDecision(address, asOf));

const cannotLoad = (retry: () => void) =>
  <ErrorState title="The decision could not be loaded" message="Try again in a moment." onRetry={retry} />;

/** One agent decision, explained: used beside the Flight Recorder and on its own page. */
export function Choice360({ asOf, ...address }: Choice360Props) {
  const time = useTimeContext();
  const { answer, error, refetch } = useDecision(address, null);
  const [moment, setMoment] = useState(asOf ?? '');

  if (!answer) return error ? cannotLoad(refetch) : <LoadingState lines={5} />;
  if (answer === 'gone') {
    return (
      <EmptyState
        title="This decision is no longer available"
        description="Its session was deleted or its time ran out, the address is wrong, or you do not have access to it."
      />
    );
  }
  const { decision, arrivals } = answer;
  if (decision.state === 'ambiguous') {
    return (
      <section aria-labelledby="which-run" className="text-sm text-text-primary">
        <h2 id="which-run" className="font-medium">More than one run used this decision ID</h2>
        <p className="mb-2 text-text-secondary">Choose the run that you mean. Aether never merges them.</p>
        <ul className="flex flex-col gap-1">
          {decision.candidates.map(({ run_id: run, opened_at: at }) => (
            <li key={`${run}:${at}`}>
              {run ? <Link className="text-text-primary underline hover:no-underline" to={pageOf({ ...address, run })}>{run}</Link> : 'A run without an ID, which cannot be opened'}
              {at && <span className="text-text-secondary">, {formatDateTime(at, time)}</span>}
            </li>
          ))}
        </ul>
      </section>
    );
  }
  if (decision.state === 'unknown') {
    return (
      <EmptyState
        title="Aether cannot tell yet"
        description={decision.reason === 'agent_behavior_source_truncated'
          ? "Aether did not read all of this agent's facts, and this decision may be in the part it did not read."
          : 'It is not settled which agent this address means.'}
      />
    );
  }
  const options = moments(arrivals);
  return (
    <div className="flex min-w-0 flex-col gap-4 text-sm">
      {error && <p role="alert" className="text-text-primary">This decision could not be checked again. What you see may be out of date.</p>}
      <Explained decision={decision} cut={answer.source_truncated} />
      {options.length > 0 && (
        <section className="flex min-w-0 flex-col gap-2">
          <div>
            <Select
              label="Compare with what Aether knew"
              options={[{ value: '', label: 'No comparison' }, ...options.slice(1)]}
              value={moment}
              onChange={setMoment}
            />
          </div>
          {moment && <ThenAndNow key={moment} address={address} asOf={moment} now={decision} />}
        </section>
      )}
    </div>
  );
}

function Explained({ decision, cut }: { readonly decision: ExplainedDecision; readonly cut: boolean }) {
  const time = useTimeContext();
  const gaps = gapWords(decision);
  const [asTable, setAsTable] = useState(false);
  return (
    <>
      <div className="flex flex-col gap-1">
        <h2 className="font-medium text-text-primary">{headline(decision)}</h2>
        {decision.decided_at && <p className="text-text-secondary">{formatDateTime(decision.decided_at, time)}</p>}
        <p className="text-text-secondary">Asked by: {askedBy(decision)}</p>
        <p className="text-text-primary">
          Reported by {decision.source === 'session' ? 'your file' : 'the agent'}, not verified by Aether.
        </p>
        {cut && <p className="text-text-primary">Aether did not read all of this agent&apos;s facts, so more may be known.</p>}
        <p className="flex items-center gap-2 text-text-secondary">
          <Fingerprint decision={decision} />{evidenceWords(decision)}. Shape: {shapeWords(decision)}.
        </p>
      </div>
      <section aria-label="What the agent did" className="flex min-w-0 flex-col gap-2">
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" className={PRESSED} aria-pressed={!asTable} onClick={() => setAsTable(false)}>Timeline</Button>
          <Button variant="secondary" size="sm" className={PRESSED} aria-pressed={asTable} onClick={() => setAsTable(true)}>Options table</Button>
        </div>
        {asTable ? <Options decision={decision} /> : (
          <>
            <Timeline decision={decision} />
            <p className="text-xs text-text-secondary">Marks are in order. Their distances do not show time.</p>
          </>
        )}
      </section>
      <section className="flex min-w-0 flex-col gap-1">
        <DataTable
          caption="What is known about this decision"
          columns={[
            { key: 'name', header: 'Question', render: row => row.name },
            { key: 'known', header: 'Answer', render: row => (
              <>{row.options && <div className="break-words text-text-primary">{row.options}</div>}<div>{row.state}</div></>
            ) },
          ]}
          data={factRows(decision)}
          keyExtractor={row => row.name}
        />
        <p className="text-text-secondary">{choiceWords(decision)}</p>
      </section>
      <section>
        <h3 className="font-medium text-text-primary">Why</h3>
        <p className="text-text-secondary">{reasonWords(decision)}</p>
      </section>
      {decision.permission && (
        <section>
          <h3 className="font-medium text-text-primary">Permission to spend</h3>
          <p className="text-text-secondary">{permissionWords(decision.permission)}</p>
        </section>
      )}
      <section>
        <h3 className="font-medium text-text-primary">Latest known result</h3>
        <p className="break-words text-text-secondary">{resultWords(decision)}</p>
        {decision.result.later.length > 0 && (
          <ul aria-label="What happened later" className="list-disc pl-5 text-text-secondary">
            {decision.result.later.map(item => (
              <li key={`${item.outcome}:${item.at}`}>{laterWords(item)}, {formatDateTime(item.at, time)}</li>
            ))}
          </ul>
        )}
      </section>
      {gaps.length > 0 && (
        <section>
          <h3 className="font-medium text-text-primary">Not recorded</h3>
          <ul aria-label="Not recorded" className="list-disc pl-5 text-xs text-text-secondary">
            {gaps.map(text => <li key={text}>{text}</li>)}
          </ul>
        </section>
      )}
    </>
  );
}

function Options({ decision }: { readonly decision: ExplainedDecision }) {
  return (
    <DataTable
      caption="Options"
      columns={[
        { key: 'name', header: 'Option', render: option => <span className="break-words">{option.name}</span> },
        { key: 'known', header: 'How it is known', render: option => known(option.known) },
        { key: 'result', header: 'Result', render: option => (
          <>{outcome(option.result)}{option.replaced_by && <div>Replaced by {option.replaced_by}, claimed by the agent</div>}</>
        ) },
      ]}
      data={decision.options}
      keyExtractor={option => option.name}
      emptyMessage="No option is recorded."
    />
  );
}

function ThenAndNow({ address, asOf, now }: { readonly address: DecisionAddress; readonly asOf: string; readonly now: ExplainedDecision }) {
  const time = useTimeContext();
  const { answer, error, refetch } = useDecision(address, asOf);
  if (!answer) return error ? cannotLoad(refetch) : <LoadingState lines={2} />;
  const when = `At ${formatDateTime(asOf, time)}, Aether`;
  if (answer === 'gone' || answer.decision.state !== 'available') {
    return <p role="status" className="text-text-primary">Aether has no record of this decision at {formatDateTime(asOf, time)}.</p>;
  }
  const rows = differences(answer.decision, now);
  if (!rows.length) return <p role="status" className="text-text-primary">{when} knew the same about this decision as it does now.</p>;
  return (
    <DataTable
      caption="Then and now"
      columns={[
        { key: 'what', header: 'What changed', render: row => row.what },
        { key: 'then', header: 'Then', render: row => row.then },
        { key: 'now', header: 'Now', render: row => row.now },
      ]}
      data={rows}
      keyExtractor={row => row.what}
    />
  );
}

/** Choice 360 beside another view. It takes the keyboard when it opens; `onClose` gives it back. */
export function Choice360Panel({ onClose, ...props }: Choice360Props & { readonly onClose: () => void }) {
  const panel = useRef<HTMLElement>(null);
  useEffect(() => panel.current?.focus(), []);
  return (
    <aside
      ref={panel}
      tabIndex={-1}
      aria-label="Choice 360"
      onKeyDown={event => { if (event.key === 'Escape') onClose(); }}
      className="flex min-w-0 flex-col gap-3 rounded border border-border-default bg-surface-raised p-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent motion-safe:animate-[ae-slide-in_200ms_ease-out] lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:w-[28rem] lg:shrink-0 lg:overflow-y-auto"
    >
      <div className="flex items-center justify-between gap-2">
        <Link to={pageOf(props)} className="text-xs text-text-primary underline hover:no-underline">Open on its own page</Link>
        <Button variant="secondary" size="sm" aria-label="Close Choice 360" onClick={onClose}>Close</Button>
      </div>
      <Choice360 {...props} />
    </aside>
  );
}
