import { useState } from 'react';
import { ChoiceChip, TonePill, type Tone } from '@aether-app/components/ae-ui';
import { useCasebook, useCrossChain, useSharedWallet } from './api';
import { money, words } from './format';
import { Block, Loaded } from './parts';

const TONE: Record<string, Tone> = {
  corroborated: 'sage', in_scope: 'sage', observed: 'sage', final: 'sage', delivered: 'sage',
  conflicting: 'ember', out_of_scope: 'ember', failed: 'ember', blocked: 'ember', refunded: 'solar', unknown: 'amber', pending: 'amber',
};
const ROWS = [['identity', 'Who'], ['authority', 'Allowed'], ['execution', 'Done'], ['settlement', 'Paid'], ['delivery', 'Delivered']] as const;

function SharedWallet({ book }: { book: { title: string; text: string; toggles: { id: string; label: string; default: boolean }[] } }) {
  const [have, setHave] = useState(() => book.toggles.filter(t => t.default).map(t => t.id));
  const query = useSharedWallet(have);
  return (
    <Block title={book.title} note={book.text} testId="economics-shared-wallet">
      <div className="grid gap-5 lg:grid-cols-[20rem_1fr]">
        <fieldset className="space-y-2 text-xs">
          <legend className="mb-2 text-text-secondary">Evidence you can see</legend>
          {book.toggles.map(t => (
            <label key={t.id} className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5 accent-[var(--ae-blue)]" checked={have.includes(t.id)}
                onChange={() => setHave(h => (h.includes(t.id) ? h.filter(x => x !== t.id) : [...h, t.id]))} />
              <span>{t.label}</span>
            </label>
          ))}
        </fieldset>
        <Loaded query={query} what="This example">{r => (
          <div className="space-y-3 text-xs" aria-live="polite">
            <dl className="space-y-2">
              {ROWS.map(([key, label]) => (
                <div key={key} className="grid grid-cols-[5rem_1fr] gap-2 border-b border-border-subtle pb-2">
                  <dt className="text-text-secondary">{label}</dt>
                  <dd className="space-y-1"><TonePill tone={TONE[r[key].state] ?? 'mute'}>{words(r[key].state)}</TonePill><p>{r[key].text}</p></dd>
                </div>
              ))}
            </dl>
            {r.amount && <p>Net expense <strong className="font-medium">{money(r.amount.net, r.amount.decimals, r.amount.asset)}</strong></p>}
            <p className="text-sm font-medium">{r.decision}</p>
          </div>
        )}</Loaded>
      </div>
    </Block>
  );
}

function CrossChain({ book }: { book: { title: string; text: string; statuses: string[]; default: string } }) {
  const [status, setStatus] = useState(book.default);
  const query = useCrossChain(status);
  return (
    <Block title={book.title} note={book.text} testId="economics-cross-chain">
      <div className="flex flex-wrap gap-2" role="group" aria-label="What the route reports">
        {book.statuses.map(s => <ChoiceChip key={s} size="sm" selected={s === status} onClick={() => setStatus(s)}>{words(s.toLowerCase())}</ChoiceChip>)}
      </div>
      <Loaded query={query} what="This example">{r => (
        <div className="space-y-2 text-xs" aria-live="polite">
          <p className="text-sm font-medium">{r.payout} <TonePill tone={TONE[r.state] ?? 'mute'}>{words(r.state)}</TonePill></p>
          <p>{r.finding}</p>
          <p className="text-text-secondary">Next: {r.follow_up}</p>
        </div>
      )}</Loaded>
    </Block>
  );
}

export function WorkedExamples() {
  const query = useCasebook();
  return (
    <Loaded query={query} what="The worked examples">{book => (
      <div className="space-y-4"><SharedWallet book={book.shared_wallet} /><CrossChain book={book.cross_chain} /></div>
    )}</Loaded>
  );
}
