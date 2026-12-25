import { useState, type FormEvent } from 'react';
import { InlineNotice, PrimaryButton, SecondaryButton, TonePill, type Tone } from '@aether-app/components/ae-ui';
import {
  useAnswer, useMoveShare, useOffer, useOrders, useReadOffer, useSharedOrders, useShares, type Offer, type Share, type ShareSide,
} from './api';
import { day, money, words } from './format';
import { Block, field, Loaded, Table, TextButton } from './parts';

const OWN = { sample: null, knownAt: null };
const STATE: Record<string, readonly [string, Tone]> = {
  offered: ['Code not used yet', 'mute'], confirm: ['Needs your yes', 'amber'], waiting: ['Waiting for them', 'mute'], open: ['Open', 'sage'],
  ended: ['Ended', 'mute'], ended_by_them: ['Closed on their side', 'mute'], expired: ['Over', 'mute'],
};
const CHECK: Record<string, readonly [string, Tone]> = {
  same: ['✓ Same', 'sage'], different: ['✕ Different', 'ember'], only_you: ['Only you say', 'amber'], only_them: ['Only they say', 'amber'],
};
const Problem = ({ error }: { error: string | null }) => error ? <InlineNotice tone="ember">{error}</InlineNotice> : null;
const inDays = (n: number): string => new Date(Date.now() + n * 86_400_000).toISOString().slice(0, 10);

function PickOrder({ label, value, onPick }: { label: string; value: string; onPick: (order: string) => void }) {
  const orders = useOrders(OWN).data?.result.tree.orders ?? [];
  return (
    <select className={`${field} max-w-full`} aria-label={label} value={value} onChange={e => onPick(e.target.value)}>
      <option value="">Your order</option>
      {orders.map(o => <option key={o.order_id} value={o.order_id}>{o.order_id}</option>)}
    </select>
  );
}

function OfferForm({ onDone }: { onDone: () => void }) {
  const offer = useOffer();
  const [name, setName] = useState('');
  const [purpose, setPurpose] = useState('');
  const [until, setUntil] = useState(inDays(90));
  const [rows, setRows] = useState([{ reference: '', order: '' }]);
  const [code, setCode] = useState<string | null>(null);
  const edit = (i: number, change: Partial<{ reference: string; order: string }>) => setRows(rows.map((r, j) => j === i ? { ...r, ...change } : r));
  const full = rows.filter(r => r.reference.trim() && r.order);
  const twice = new Set(full.map(r => r.reference.trim())).size < full.length || new Set(full.map(r => r.order)).size < full.length;
  const send = async (e: FormEvent) => {
    e.preventDefault();
    const made = await offer.call({ own_name: name.trim(), purpose: purpose.trim(), until: `${until}T23:59:59Z`,
      orders: Object.fromEntries(full.map(r => [r.reference.trim(), r.order])) });
    if (made) { setCode(made.code); onDone(); }
  };
  if (code) {
    return (
      <div className="space-y-2 text-xs">
        <p role="status">Send this code to the other company yourself. It is shown only now, works once and lasts a week.</p>
        <textarea readOnly rows={4} aria-label="Code to send" className={`${field} w-full break-all font-mono`} value={code} onFocus={e => e.target.select()} />
        <p className="text-text-secondary">You will see who used it, and nothing opens until you confirm that it is them.</p>
        <SecondaryButton onClick={() => { setCode(null); setRows([{ reference: '', order: '' }]); }}>Done</SecondaryButton>
      </div>
    );
  }
  return (
    <form className="space-y-3 text-xs" onSubmit={send}>
      <div className="flex flex-wrap gap-2">
        <input className={field} aria-label="Your company, as they know it" placeholder="Your company, as they know it" value={name} onChange={e => setName(e.target.value)} />
        <input className={field} aria-label="What it is for" placeholder="What it is for" value={purpose} onChange={e => setPurpose(e.target.value)} />
        <label className="flex items-center gap-2 text-text-secondary">Until
          <input type="date" className={field} min={inDays(1)} max={inDays(364)} value={until} onChange={e => setUntil(e.target.value)} />
        </label>
      </div>
      {rows.map((r, i) => (
        <div key={i} className="flex flex-wrap gap-2">
          <input className={field} aria-label={`Reference ${i + 1}`} placeholder="Reference you both know" value={r.reference} onChange={e => edit(i, { reference: e.target.value })} />
          <PickOrder label={`Order ${i + 1}`} value={r.order} onPick={order => edit(i, { order })} />
          {rows.length > 1 && <TextButton label={`Remove order ${i + 1}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</TextButton>}
        </div>
      ))}
      {twice && <p role="status">A reference or an order is in the list twice.</p>}
      <div className="flex flex-wrap items-center gap-3">
        <TextButton onClick={() => setRows([...rows, { reference: '', order: '' }])}>Add another order</TextButton>
        <PrimaryButton type="submit" disabled={offer.busy || !name.trim() || !purpose.trim() || !until || full.length < rows.length || twice}>Get a code</PrimaryButton>
      </div>
      <Problem error={offer.error} />
    </form>
  );
}

function AnswerForm({ onDone }: { onDone: () => void }) {
  const read = useReadOffer();
  const answer = useAnswer();
  const [code, setCode] = useState('');
  const [offer, setOffer] = useState<Offer | null>(null);
  const [name, setName] = useState('');
  const [mine, setMine] = useState<Record<string, string>>({});
  const [sent, setSent] = useState(false);
  const picked = Object.fromEntries(Object.entries(mine).filter(([, order]) => order));
  const twice = new Set(Object.values(picked)).size < Object.keys(picked).length;
  return (
    <div className="space-y-3 text-xs">
      <form className="flex flex-wrap gap-2" onSubmit={async e => { e.preventDefault(); setSent(false); setMine({}); setOffer(await read.call(code.trim())); }}>
        <input className={`${field} min-w-0 flex-1`} aria-label="Code you were sent" placeholder="Code you were sent" value={code} onChange={e => { setCode(e.target.value); setOffer(null); }} />
        <button type="submit" className="ae-btn-secondary ae-focus px-4 py-1.5" disabled={read.busy || !code.trim()}>Read the offer</button>
      </form>
      {offer && (
        <form className="space-y-3" onSubmit={async e => {
          e.preventDefault();
          if (await answer.call(code.trim(), name.trim(), picked)) { setOffer(null); setCode(''); setSent(true); onDone(); }
        }}>
          <p><strong className="font-medium">{offer.their_name}</strong> wants to look at these orders with you until {day(offer.until)}. Purpose: {offer.purpose}</p>
          <p className="text-text-secondary">That is the name they typed. Check that the code came from them. Leave out any order you do not want to share.</p>
          {offer.references.map(r => (
            <div key={r} className="flex flex-wrap items-center gap-2">
              <span className="min-w-[8rem] break-all">{r}</span>
              <PickOrder label={`Your order for ${r}`} value={mine[r] ?? ''} onPick={order => setMine({ ...mine, [r]: order })} />
            </div>
          ))}
          {twice && <p role="status">One of your orders is picked twice.</p>}
          <div className="flex flex-wrap gap-2">
            <input className={field} aria-label="Your company, as they know you" placeholder="Your company, as they know you" value={name} onChange={e => setName(e.target.value)} />
            <PrimaryButton type="submit" disabled={answer.busy || !name.trim() || twice || Object.keys(picked).length === 0}>Agree to share</PrimaryButton>
          </div>
        </form>
      )}
      {sent && <p role="status">Agreed. The orders open once they confirm that it is you.</p>}
      <Problem error={read.error ?? answer.error} />
    </div>
  );
}

const totals = (rows: ShareSide['paid']): string => rows === null ? 'Not known' : rows.map(r => money(r.amount, r.decimals, r.asset)).join(', ') || 'None';
const ROWS: readonly (readonly [string, string, (s: ShareSide) => string])[] = [
  ['role', 'Role', s => words(s.role)], ['paid', 'Money paid', s => totals(s.paid)], ['claimed', 'Said to be paid, not proven', s => totals(s.claimed)],
  ['billed', 'Billed', s => totals(s.billed)], ['ordered', 'Day ordered', s => s.ordered_at ? day(s.ordered_at) : 'Not recorded'],
  ['delivered', 'Day delivered', s => s.delivered_at ? day(s.delivered_at) : 'Not recorded'],
  ['units', 'Units delivered', s => s.delivered_units === null ? 'Not recorded' : String(s.delivered_units)],
  ['acceptance', 'Acceptance', s => words(s.acceptance)], ['support', 'How the delivery is known', s => words(s.verification)],
];
const NOTHING = ['None', 'Not recorded'];

function BothSides({ id, name }: { id: string; name: string }) {
  return (
    <Loaded query={useSharedOrders(id)} what="The shared orders">{({ found, only_you }) => (
      <div className="space-y-4 border-t border-border-subtle pt-3">
        {found.map(({ reference, yours, theirs, checks }) => yours && theirs ? (
          <Table key={reference} titled label={reference} rows={ROWS.filter(r => ![r[2](yours), r[2](theirs)].every(v => NOTHING.includes(v)))}
            rowKey={r => r[0]} empty="" columns={[
              { head: 'What', cell: r => {
                const [text, tone] = CHECK[checks.find(c => c.what === r[0])?.state ?? ''] ?? [];
                return <>{r[1]}{text && tone && <span className="mt-0.5 block"><TonePill tone={tone}>{text}</TonePill></span>}</>;
              } },
              { head: 'You', cell: r => r[2](yours) }, { head: name, cell: r => r[2](theirs) },
            ]} />
        ) : <p key={reference} className="text-xs">{reference}: {yours ? 'they have' : 'you have'} no such order any more.</p>)}
        {found.length === 0 && <p className="text-xs">You both agreed, but no order was named by both.</p>}
        {only_you.length > 0 && <p className="text-xs text-text-secondary">They did not add their side of {only_you.join(', ')}.</p>}
        <p className="text-xs text-text-secondary">Each side comes from that company's own records. A difference does not say who is right.</p>
      </div>
    )}</Loaded>
  );
}

function OneShare({ share, onDone }: { share: Share; onDone: () => void }) {
  const move = useMoveShare();
  const [looking, setLooking] = useState(false);
  const [ending, setEnding] = useState(false);
  const [label, tone] = STATE[share.state] ?? [words(share.state), 'mute' as const];
  const to = async (next: 'confirm' | 'end') => { if (await move.call(share.share_id, next)) { setEnding(false); setLooking(false); onDone(); } };
  return (
    <li className="space-y-2 rounded-xl border border-border-subtle p-3 text-xs">
      <p className="font-medium">{share.their_name ?? (share.state === 'offered' ? 'Nobody has answered yet' : 'No name to show')} <TonePill tone={tone}>{label}</TonePill></p>
      <p>{share.text}</p>
      <p className="text-text-secondary">{share.purpose}. Until {day(share.until)}. {share.orders.map(o => `${o.reference} is your ${o.order}`).join(', ')}.</p>
      <div className="flex flex-wrap items-center gap-2">
        {share.state === 'confirm' && !ending && <PrimaryButton disabled={move.busy} onClick={() => { void to('confirm'); }}>Yes, it is them</PrimaryButton>}
        {share.state === 'open' && <SecondaryButton aria-expanded={looking} onClick={() => setLooking(!looking)}>{looking ? 'Hide the orders' : 'Look at the orders'}</SecondaryButton>}
        {['offered', 'confirm', 'waiting', 'open'].includes(share.state) && (ending ? (
          <>
            <span>They keep what they have already seen or written down.</span>
            <SecondaryButton disabled={move.busy} onClick={() => { void to('end'); }}>End it now</SecondaryButton>
            <TextButton onClick={() => setEnding(false)}>Keep it</TextButton>
          </>
        ) : <TextButton onClick={() => setEnding(true)}>End sharing</TextButton>)}
      </div>
      <Problem error={move.error} />
      {looking && share.state === 'open' && <BothSides id={share.share_id} name={share.their_name ?? 'Them'} />}
    </li>
  );
}

/** Orders two companies on Aether agree to look at together. Always today's own records, never a sample. */
export function SharedOrders() {
  const shares = useShares();
  return (
    <div className="space-y-4">
      <Block title="Shared orders" testId="economics-shares" note="Agree with another company on Aether to look at the same orders. You each see the other's dates, amounts and acceptance for those orders, and nothing else. Either of you can end it at any time.">
        <Loaded query={shares} what="Shared orders">{({ shares: rows }) => rows.length === 0
          ? <p className="text-xs text-text-secondary">You are not sharing any orders.</p>
          : <ul className="space-y-3">{rows.map(s => <OneShare key={s.share_id} share={s} onDone={shares.refetch} />)}</ul>}</Loaded>
      </Block>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Block title="Offer orders" testId="economics-offer" note="Name the orders and get a code to send. An administrator does this."><OfferForm onDone={shares.refetch} /></Block>
        <Block title="Use a code" testId="economics-answer-code" note="Read what they offer before you agree to anything."><AnswerForm onDone={shares.refetch} /></Block>
      </div>
    </div>
  );
}
