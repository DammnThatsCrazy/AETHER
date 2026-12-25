import { TonePill, type Tone } from '@aether-app/components/ae-ui';
import {
  useBuyerLens, useOperatorLens, usePlatformLens, useSellerLens, type BuyerLens, type Earned, type OperatorLens, type PlatformLens,
  type Reading, type SellerLens,
} from './api';
import { day, money, words } from './format';
import { Block, Loaded, Table, TextButton } from './parts';

export const LENSES = [
  { id: 'operator', label: 'I run agents' },
  { id: 'seller', label: 'I sell to agents' },
  { id: 'buyer', label: 'I buy agent work' },
  { id: 'platform', label: 'I run a wallet or platform' },
] as const;
export type Lens = (typeof LENSES)[number]['id'];

const RELATION: Record<string, Tone> = { independent: 'sage', related: 'solar', unknown: 'amber' };

type Explain = (operation: string) => void;

const ANSWER: Record<string, { tone: Tone; label: string }> = {
  yes: { tone: 'sage', label: 'Yes' }, no: { tone: 'ember', label: 'No' }, unknown: { tone: 'amber', label: 'Not known yet' },
};

function EarnedCosts({ earned, show, onExplain }: { earned: Earned; show: (u: string) => string; onExplain: Explain }) {
  const { checklist } = earned;
  const mark = (state: string) => <TonePill tone={ANSWER[state]?.tone ?? 'mute'} className="shrink-0">{ANSWER[state]?.label ?? words(state)}</TonePill>;
  return (
    <section aria-label={checklist.title} className="grid gap-5 [&>*]:min-w-0 border-t border-border-subtle pt-4 text-xs md:col-span-2 md:grid-cols-2">
      <div className="space-y-2">
        <h3 className="font-medium text-text-primary">Earned for each unit of cost</h3>
        <p className="text-2xl font-medium tabular-nums">{earned.ratio ?? 'Not shown'}</p>
        <p className="text-text-secondary">{earned.text} Earned {show(earned.earned)}, spent {show(earned.costs)}.</p>
        <Table label="First purchase after earning" rows={earned.first_earned_purchase} rowKey={f => f.mandate} empty="No independent customer has paid yet." columns={[
          { head: 'Job', cell: f => f.mandate },
          { head: 'First earned', cell: f => <TextButton onClick={() => onExplain(f.earned)}>{day(f.earned_at)}</TextButton> },
          { head: 'Then bought', cell: f => f.bought && f.bought_at ? <TextButton onClick={() => onExplain(f.bought ?? '')}>{f.bought}, {day(f.bought_at)}</TextButton> : 'Nothing yet' },
        ]} />
        {earned.first_earned_purchase.length > 0 && <p className="text-text-secondary">The order of dates does not show which money paid for a purchase.</p>}
      </div>
      <div className="space-y-2">
        <h3 className="flex flex-wrap items-center gap-2 font-medium text-text-primary">{checklist.title} {mark(checklist.state)}</h3>
        <ul className="space-y-2">{checklist.checks.map(c => <li key={c.code} className="flex items-start gap-2">{mark(c.state)}<span>{c.text}</span></li>)}</ul>
        <p className="text-text-secondary">{checklist.note}</p>
      </div>
    </section>
  );
}

function Operator({ lens, onExplain }: { lens: OperatorLens; onExplain: Explain }) {
  const show = (u: string) => money(u, lens.decimals, lens.unit);
  const { budget } = lens.budget;
  const limit = (u: string) => (budget ? money(u, budget.decimals, budget.asset) : u); // a limit keeps its own asset
  return (
    <div className="grid gap-5 md:grid-cols-2 [&>*]:min-w-0">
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
          <p>{limit(budget.remaining)} left of {limit(budget.cap)}. {lens.budget.text}</p>
        ) : <p className="text-text-secondary">{lens.budget.text}</p>}
        {lens.hire_loops.length > 0 && (
          <p><TonePill tone="amber">Look at this</TonePill> These agents hired each other in a loop. Money that goes round is not income.</p>
        )}
      </div>
      <EarnedCosts earned={lens.earned} show={show} onExplain={onExplain} />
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
          <li key={state}><strong className="font-medium">{t.orders}</strong> {words(state)} <span className="text-text-secondary">{t.net === null ? 'Net not known' : show(t.net)}</span></li>
        ))}
        {lens.repeat_customers.length > 0 && (
          <li><strong className="font-medium">{lens.repeat_customers.length}</strong> came back <span className="text-text-secondary">{lens.repeat_customers.map(c => c.payer).join(', ')}</span></li>
        )}
      </ul>
      <Table label="Orders sold" rows={lens.orders.filter(o => !o.inside_scope)} rowKey={o => o.order} empty="No orders are recorded for this scope." columns={[
        { head: 'Order', cell: o => o.operations[0] ? <TextButton onClick={() => onExplain(o.operations[0] ?? '')}>{o.order}</TextButton> : o.order },
        { head: 'Buyer', cell: o => o.buyer },
        { head: 'What happened', cell: o => o.text },
        ...(lens.orders.some(o => o.ordered_units) ? [{ head: 'Units delivered', num: true,
          cell: (o: SellerLens['orders'][number]) => o.ordered_units ? `${o.delivered_units ?? 'Not known'} of ${o.ordered_units}` : '' }] : []),
        { head: 'Net', num: true, cell: o => o.net === null ? 'Not known' : show(o.net) },
      ]} />
      {lens.shared_payers.length > 0 && (
        <Table label="Accounts that pay for several customers" titled rows={lens.shared_payers} rowKey={p => p.payer} empty="" columns={[
          { head: 'Account', cell: p => <span className="break-all">{p.payer}</span> },
          { head: 'Customers on the orders', cell: p => p.buyers.join(', ') },
          { head: 'Who is behind it', cell: p => p.not_known.length === 0 ? p.known.join(', ')
            : `${p.known.length ? `Known for ${p.known.join(', ')}. ` : ''}Not known for ${p.not_known.join(', ')} until they share a link to the account.` },
        ]} />
      )}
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
      <div className="grid gap-5 md:grid-cols-3 [&>*]:min-w-0">
        {cut('Task', lens.by_task, i => lens.by_task[i]?.task ?? 'No task')}
        {cut('Job', lens.by_mandate, i => lens.by_mandate[i]?.mandate ?? 'No job')}
        {cut('Supplier', lens.by_supplier, i => lens.by_supplier[i]?.supplier ?? 'No supplier')}
        {cut('Project', lens.by_project, i => lens.by_project[i]?.project ?? 'No project')}
        {cut('Deployment', lens.by_deployment, i => lens.by_deployment[i]?.deployment ?? 'No deployment')}
        {cut('Budget', lens.by_budget, i => lens.by_budget[i]?.budget ?? 'No budget')}
      </div>
      <ul className="flex flex-wrap gap-2" aria-label="Spending checks">
        {checks.map(([label, rows]) => (
          <li key={label}><TonePill tone={rows.length ? 'amber' : 'mute'} className="text-[11px]">{label}: {rows.length || 'none'}</TonePill></li>
        ))}
      </ul>
    </div>
  );
}

function Platform({ lens }: { lens: PlatformLens }) {
  const t = lens.totals;
  return (
    <div className="space-y-4">
      <p className="text-xs">
        {t.permissions} permissions: {t.with_a_limit} with a spending rule, {t.with_a_rule_version} with a rule version, {t.ended} ended.{' '}
        <TonePill tone={t.ended_and_still_open_elsewhere ? 'amber' : 'mute'}>Ended but still open somewhere: {t.ended_and_still_open_elsewhere || 'none'}</TonePill>
      </p>
      <Table titled label="Permissions" rows={lens.permissions} rowKey={p => p.mandate} empty="No permissions are recorded." columns={[
        { head: 'Permission', cell: p => p.mandate }, { head: 'Rule version', cell: p => p.policy_version ?? 'Not recorded' },
        { head: 'State', cell: p => <>{p.text}{p.still_open.length > 0 && <span className="block break-all text-text-secondary">{p.still_open.map(a => a.account_ref).join(', ')}</span>}</> },
        { head: 'Rules broken', num: true, cell: p => p.has_limit ? p.breaches || 'None' : 'No rule' },
        { head: 'Time to close', num: true, cell: p => p.slowest_close_minutes === null ? '' : `${p.slowest_close_minutes} min` },
      ]} />
      <Table titled label="Sources" rows={lens.sources} rowKey={s => s.source_system} empty="No source has reported." columns={[
        { head: 'Source', cell: s => <>{words(s.source_system)} {s.recent === false && <TonePill tone="amber">Quiet</TonePill>}</> },
        { head: 'Permissions', num: true, cell: s => s.permissions }, { head: 'Accounts', num: true, cell: s => s.accounts },
        { head: 'Payments', num: true, cell: s => s.payments }, { head: 'Who chose', num: true, cell: s => s.decisions },
        { head: 'Only claimed', num: true, cell: s => s.only_claimed }, { head: 'Last report', cell: s => s.last_seen ? day(s.last_seen) : 'Not known' },
      ]} />
    </div>
  );
}

const COPY: Record<Lens, { title: string; note: string }> = {
  operator: { title: 'Does the team pay its own way?', note: 'Who paid, how much rests on one customer, and what the agents may still spend.' },
  seller: { title: 'Was each order paid and delivered?', note: 'Every order this scope sold to someone outside it.' },
  buyer: { title: 'What did the agents spend, and on what?', note: 'Each amount counts once, however many reports mention it.' },
  platform: { title: 'Do your permissions hold everywhere?', note: 'Whether each permission, its rules and its ending reach every account it opened.' },
};

export function LensPanel({ reading, scope, lens, onExplain }: { reading: Reading; scope: string; lens: Lens; onExplain: Explain }) {
  const operator = useOperatorLens(reading, scope, lens === 'operator');
  const seller = useSellerLens(reading, scope, lens === 'seller');
  const buyer = useBuyerLens(reading, scope, lens === 'buyer');
  const platform = usePlatformLens(reading, scope, lens === 'platform');
  return (
    <Block title={COPY[lens].title} note={COPY[lens].note} testId={`economics-lens-${lens}`}>
      {lens === 'operator' && <Loaded query={operator} what="This view">{d => <Operator lens={d.result} onExplain={onExplain} />}</Loaded>}
      {lens === 'seller' && <Loaded query={seller} what="This view">{d => <Seller lens={d.result} onExplain={onExplain} />}</Loaded>}
      {lens === 'buyer' && <Loaded query={buyer} what="This view">{d => <Buyer lens={d.result} onExplain={onExplain} />}</Loaded>}
      {lens === 'platform' && <Loaded query={platform} what="This view">{d => <Platform lens={d.result} />}</Loaded>}
    </Block>
  );
}
