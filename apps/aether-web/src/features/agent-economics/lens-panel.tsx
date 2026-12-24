import { TonePill, type Tone } from '@aether-app/components/ae-ui';
import {
  useBuyerLens, useOperatorLens, useSellerLens, type BuyerLens, type OperatorLens, type Reading, type SellerLens,
} from './api';
import { money, words } from './format';
import { Block, Loaded, Table, TextButton } from './parts';

export const LENSES = [
  { id: 'operator', label: 'I run agents' },
  { id: 'seller', label: 'I sell to agents' },
  { id: 'buyer', label: 'I buy agent work' },
] as const;
export type Lens = (typeof LENSES)[number]['id'];

const RELATION: Record<string, Tone> = { independent: 'sage', related: 'solar', unknown: 'amber' };

type Explain = (operation: string) => void;

function Operator({ lens }: { lens: OperatorLens }) {
  const show = (u: string) => money(u, lens.decimals, lens.unit);
  const { budget } = lens.budget;
  return (
    <div className="grid gap-5 md:grid-cols-2">
      <div className="space-y-2">
        <h3 className="text-xs font-medium text-text-primary">Who paid</h3>
        <Table label="Who paid" rows={lens.who_paid} rowKey={(r, i) => `${r.payer}-${r.source}-${i}`} empty="Nobody has paid yet." columns={[
          { head: 'Payer', cell: r => <>{r.payer} <TonePill tone={RELATION[r.relation] ?? 'mute'}>{words(r.relation)}</TonePill></> },
          { head: 'As', cell: r => words(r.source) },
          { head: 'Paid, less refunds', num: true, cell: r => show(r.net) },
        ]} />
      </div>
      <div className="space-y-3 text-xs">
        <h3 className="font-medium text-text-primary">If the largest customer left</h3>
        {lens.dependence.largest_payer && lens.dependence.net ? (
          <p>
            {lens.dependence.largest_payer} paid {show(lens.dependence.net)} of the {show(lens.dependence.independent_total)} from
            independent customers. Without it, customers less costs would be{' '}
            {lens.dependence.periods.map(p => show(p.margin_without)).join(', then ')}.
          </p>
        ) : <p className="text-text-secondary">No independent customer has paid yet.</p>}
        <h3 className="font-medium text-text-primary">Spending limit</h3>
        {budget ? (
          <p>{show(budget.remaining)} left of {show(budget.cap)}. {lens.budget.text}</p>
        ) : <p className="text-text-secondary">{lens.budget.text}</p>}
        {lens.hire_loops.length > 0 && (
          <p><TonePill tone="amber">Look at this</TonePill> These agents hired each other in a loop. Money that goes round is not income.</p>
        )}
      </div>
    </div>
  );
}

function Seller({ lens, onExplain }: { lens: SellerLens; onExplain: Explain }) {
  const show = (u: string) => money(u, lens.decimals, lens.unit);
  const states = Object.entries(lens.totals).filter(([, t]) => t.orders > 0);
  return (
    <div className="space-y-4">
      <ul className="flex flex-wrap gap-x-6 gap-y-2 text-xs">
        {states.map(([state, t]) => (
          <li key={state}><strong className="font-medium">{t.orders}</strong> {words(state)} <span className="text-text-secondary">{show(t.net)}</span></li>
        ))}
        {lens.repeat_customers.length > 0 && (
          <li><strong className="font-medium">{lens.repeat_customers.length}</strong> came back <span className="text-text-secondary">{lens.repeat_customers.map(c => c.payer).join(', ')}</span></li>
        )}
      </ul>
      <Table label="Orders sold" rows={lens.orders.filter(o => !o.inside_scope)} rowKey={o => o.order} empty="No orders are recorded for this scope." columns={[
        { head: 'Order', cell: o => o.operations[0] ? <TextButton onClick={() => onExplain(o.operations[0] ?? '')}>{o.order}</TextButton> : o.order },
        { head: 'Buyer', cell: o => o.buyer },
        { head: 'What happened', cell: o => o.text },
        { head: 'Net', num: true, cell: o => show(o.net) },
      ]} />
      {lens.no_order.payments.length > 0 && <p className="text-xs">{show(lens.no_order.collected)} came in with no order. Do not call it a sale until an order explains it.</p>}
    </div>
  );
}

function Buyer({ lens, onExplain }: { lens: BuyerLens; onExplain: Explain }) {
  const show = (u: string) => money(u, lens.decimals, lens.unit);
  const checks: [string, readonly unknown[]][] = [
    ['Possibly charged twice', lens.charged_twice], ['No order or task', lens.no_order_or_task],
    ['Outside its authority', lens.authority], ['Spent after authority ended', lens.after_authority_ended],
    ['Settled late', lens.settled_late],
  ];
  const cut = (what: string, rows: readonly { spend: string; operations: string[] }[], name: (i: number) => string) => (
    <Table label={`Spend by ${what}`} rows={rows} rowKey={(_, i) => `${what}-${i}`} empty="No spend is recorded." columns={[
      { head: what, cell: r => { const i = rows.indexOf(r); const first = r.operations[0];
        return first ? <TextButton onClick={() => onExplain(first)}>{name(i)}</TextButton> : name(i); } },
      { head: 'Spend', num: true, cell: r => show(r.spend) },
    ]} />
  );
  return (
    <div className="space-y-4">
      <p className="text-xs">Total spend <strong className="font-medium">{show(lens.spend)}</strong></p>
      <div className="grid gap-5 md:grid-cols-3">
        {cut('Task', lens.by_task, i => lens.by_task[i]?.task ?? 'No task')}
        {cut('Job', lens.by_mandate, i => lens.by_mandate[i]?.mandate ?? 'No job')}
        {cut('Supplier', lens.by_supplier, i => lens.by_supplier[i]?.supplier ?? 'No supplier')}
      </div>
      <ul className="flex flex-wrap gap-2" aria-label="Spending checks">
        {checks.map(([label, rows]) => (
          <li key={label}><TonePill tone={rows.length ? 'amber' : 'mute'} className="text-[11px]">{label}: {rows.length || 'none'}</TonePill></li>
        ))}
      </ul>
    </div>
  );
}

const COPY: Record<Lens, { title: string; note: string }> = {
  operator: { title: 'Does the team pay its own way?', note: 'Who paid, how much rests on one customer, and what the agents may still spend.' },
  seller: { title: 'Was each order paid and delivered?', note: 'Every order this scope sold to someone outside it.' },
  buyer: { title: 'What did the agents spend, and on what?', note: 'Each amount counts once, however many reports mention it.' },
};

export function LensPanel({ reading, scope, lens, onExplain }: { reading: Reading; scope: string; lens: Lens; onExplain: Explain }) {
  const operator = useOperatorLens(reading, scope, lens === 'operator');
  const seller = useSellerLens(reading, scope, lens === 'seller');
  const buyer = useBuyerLens(reading, scope, lens === 'buyer');
  return (
    <Block title={COPY[lens].title} note={COPY[lens].note} testId={`economics-lens-${lens}`}>
      {lens === 'operator' && <Loaded query={operator} what="This view">{d => <Operator lens={d.result} />}</Loaded>}
      {lens === 'seller' && <Loaded query={seller} what="This view">{d => <Seller lens={d.result} onExplain={onExplain} />}</Loaded>}
      {lens === 'buyer' && <Loaded query={buyer} what="This view">{d => <Buyer lens={d.result} onExplain={onExplain} />}</Loaded>}
    </Block>
  );
}
