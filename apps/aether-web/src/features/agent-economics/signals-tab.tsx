import { useState } from 'react';
import { Link } from 'react-router-dom';
import { InlineNotice, TonePill } from '@aether-app/components/ae-ui';
import { useCloseReview, useOpenReview, useSignals, type Reading, type Review } from './api';
import { day, words } from './format';
import { Block, field, Loaded, TextButton } from './parts';

/** One review: start it, see it, close it with what was found. */
function ReviewOf({ id, review, outcomes, onDone }: { id: string; review: Review; outcomes: Record<string, string>; onDone: () => void }) {
  const open = useOpenReview();
  const close = useCloseReview();
  const [outcome, setOutcome] = useState('');
  const error = open.error ?? close.error;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {review?.state === 'open' ? (
        <>
          <span>In review since {day(review.opened_at)}.</span>
          <select className={`${field} max-w-full`} aria-label={`What the review of ${id} found`} value={outcome} onChange={e => setOutcome(e.target.value)}>
            <option value="">What did you find?</option>
            {Object.entries(outcomes).map(([code, text]) => <option key={code} value={code}>{text}</option>)}
          </select>
          <button type="button" className="ae-btn-secondary ae-focus px-3 py-1.5" disabled={!outcome || close.busy}
            onClick={async () => { if (await close.call(id, outcome)) onDone(); }}>Close review</button>
        </>
      ) : (
        <>
          {review?.closed_at && <span>Reviewed {day(review.closed_at)}. {review.text}</span>}
          <button type="button" className="ae-btn-secondary ae-focus px-3 py-1.5" disabled={open.busy}
            onClick={async () => { if (await open.call(id)) onDone(); }}>{review ? 'Review again' : 'Start a review'}</button>
        </>
      )}
      {review?.case_id && <Link className="underline" to={`/work-evidence?case=${encodeURIComponent(review.case_id)}`}>Open the case</Link>}
      {error && <InlineNotice tone="ember">{error}</InlineNotice>}
    </div>
  );
}

/** `marked` is the signal an alert linked to. */
export function SignalsBlock({ reading, onExplain, marked }: { reading: Reading; onExplain: (o: string) => void; marked: string | null }) {
  const query = useSignals(reading);
  const live = !reading.sample && !reading.knownAt;
  return (
    <Block title="Worth a look" note="Each of these can have an ordinary explanation. Aether reports it. A person decides." testId="economics-signals">
      <Loaded query={query} what="Signals">{({ signals, settled, outcomes }) => (
        <div className="space-y-4 text-xs">
          {marked && live && ![...signals, ...settled].some(s => s.signal_id === marked) && <p role="status">The records no longer raise the finding in that alert.</p>}
          {signals.length === 0 && <p className="text-text-secondary">Nothing stands out in these records.</p>}
          <ul className="space-y-3">
            {signals.map(s => (
              <li key={s.signal_id} aria-current={s.signal_id === marked || undefined} className={`space-y-1 ${s.signal_id === marked ? 'rounded-xl border border-accent p-3' : ''}`}>
                <p className="font-medium"><TonePill tone={s.state === 'unexplained' ? 'ember' : 'amber'}>{words(s.state)}</TonePill> {s.title} <span className="font-normal text-text-secondary">{day(s.first_seen)}</span></p>
                <p>{s.summary}</p>
                {s.missing.length > 0 && <p className="text-text-secondary">Not known: {s.missing.join(' ')}</p>}
                <p className="text-text-secondary">Next: {s.review}</p>
                {s.operation && <TextButton onClick={() => onExplain(s.operation ?? '')}>Explain {s.operation}</TextButton>}
                {live && <ReviewOf id={s.signal_id} review={s.case} outcomes={outcomes} onDone={query.refetch} />}
              </li>
            ))}
          </ul>
          {!live && signals.length > 0 && <p className="text-text-secondary">Reviews start from today's reading of your own records.</p>}
          {settled.length > 0 && (
            <section aria-label="Reviews whose finding is gone" className="space-y-2 border-t border-border-subtle pt-3">
              <h3 className="font-medium">The records no longer show these</h3>
              {settled.map(s => (
                <div key={s.signal_id} className="space-y-1">
                  <p>{words(s.kind)}: {s.operation ?? s.order ?? s.mandate ?? 'no single record'}</p>
                  {s.case?.state === 'open' && live ? <ReviewOf id={s.signal_id} review={s.case} outcomes={outcomes} onDone={query.refetch} />
                    : <p className="text-text-secondary">{s.case?.text}</p>}
                </div>
              ))}
            </section>
          )}
        </div>
      )}</Loaded>
    </Block>
  );
}
