import { TonePill } from '@aether-app/components/ae-ui';
import { useAccounts, useMoney, useOrders, useReference, useSignals, type Reading } from './api';
import { day, money, words } from './format';
import { Block, Loaded, Table, TextButton } from './parts';

export function MoneyBlock({ reading }: { reading: Reading }) {
  const query = useMoney(reading);
  return (
    <Block title="Money and limits" note="A limit is permission to spend. A balance is money held. Credits can only buy one service. They are never added together." testId="economics-money">
      <Loaded query={query} what="Balances and limits">{({ result: m }) => (
        <div className="grid gap-5 lg:grid-cols-2">
          <Table label="Spending limits" rows={m.budgets} rowKey={b => b.mandate} empty="No spending limits are recorded." columns={[
            { head: 'Job', cell: b => b.mandate }, { head: 'Agent or person', cell: b => b.actor_ref ?? 'Not recorded' },
            { head: 'Limit', num: true, cell: b => money(b.cap, b.decimals, b.asset) },
            { head: 'May still spend', num: true, cell: b => b.usable ? money(b.usable, b.decimals, b.asset) : 'Not known' },
          ]} />
          <div className="space-y-5">
            <Table label="Balances" rows={m.liquidity} rowKey={(b, i) => `${b.account_ref}-${i}`} empty="No balances are recorded." columns={[
              { head: 'Account', cell: b => <span className="break-all">{b.account_ref}</span> },
              { head: 'Can be spent', num: true, cell: b => b.spendable ? money(b.spendable, b.decimals, b.asset) : 'Not known' },
              { head: 'Age', num: true, cell: b => b.age_days === null ? '' : `${b.age_days} days` },
            ]} />
            <Table label="How long it lasts" rows={m.runway} rowKey={(r, i) => `${r.asset}-${r.credit_pool ?? 'money'}-${i}`} empty="There is nothing to work this out from." columns={[
              { head: 'Pool', cell: r => r.credit_pool ?? `Money in ${r.asset}` },
              { head: 'Left', num: true, cell: r => r.left ? money(r.left, r.decimals, r.asset) : 'Not known' },
              { head: 'At this pace', cell: r => r.days_left !== null ? `${r.days_left} days` : r.reasons[0]?.text ?? words(r.state) },
            ]} />
            <p className="text-xs"><TonePill tone={m.bills.state === 'reconciled' ? 'sage' : 'amber'}>Bills {words(m.bills.state)}</TonePill> {m.bills.reasons.map(r => r.text).join(' ')}</p>
          </div>
        </div>
      )}</Loaded>
    </Block>
  );
}

export function AccountsBlock({ reading, onExplain }: { reading: Reading; onExplain: (o: string) => void }) {
  const query = useAccounts(reading);
  return (
    <Block title="Who controls each account" note="Creating an account, spending from it and answering for it are separate facts. An address alone never says who acted." testId="economics-accounts">
      <Loaded query={query} what="Accounts">{({ result: a }) => (
        <div className="space-y-5">
          {a.accounts.length === 0 && <p className="text-xs text-text-secondary">No accounts are recorded.</p>}
          <ul className="grid gap-3 md:grid-cols-2">
            {a.accounts.map(x => (
              <li key={`${x.network ?? ''}-${x.account_ref}`} className="space-y-2 rounded-xl border border-border-subtle p-3 text-xs">
                <p className="break-all font-medium">{x.account_ref} {x.shared && <TonePill tone="amber">Shared</TonePill>}</p>
                <dl className="space-y-1">
                  {Object.entries(x.questions).map(([k, q]) => (
                    <div key={k} className="grid grid-cols-[9.5rem_1fr] gap-2"><dt className="text-text-secondary">{q.question}</dt><dd>{q.text}</dd></div>
                  ))}
                </dl>
              </li>
            ))}
          </ul>
          <Table label="Changes to accounts" rows={a.changes} rowKey={(c, i) => `${c.at}-${i}`} empty="No changes are recorded." columns={[
            { head: 'Date', cell: c => day(c.at) }, { head: 'Change', cell: c => words(c.label) },
            { head: 'Role', cell: c => words(c.role) }, { head: 'Held by', cell: c => c.actor_ref ?? 'Not named' },
            { head: 'Account', cell: c => <span className="break-all">{c.account_ref}</span> },
          ]} />
          {a.routes.length > 0 && (
            <Table label="Payments that crossed networks" rows={a.routes} rowKey={r => r.operation} empty="" columns={[
              { head: 'Payment', cell: r => <TextButton onClick={() => onExplain(r.operation)}>{r.operation}</TextButton> },
              { head: 'State', cell: r => words(r.state) }, { head: 'What it shows', cell: r => r.text },
            ]} />
          )}
        </div>
      )}</Loaded>
    </Block>
  );
}

export function OrdersBlock({ reading }: { reading: Reading }) {
  const query = useOrders(reading);
  return (
    <Block title="Who hired whom" note="An order set under another was placed to help fill it." testId="economics-orders">
      <Loaded query={query} what="Orders">{({ result: { tree, findings } }) => (
        <div className="space-y-4">
          <Table label="Orders" rows={tree.orders} rowKey={o => o.order_id} empty="No orders are recorded." columns={[
            { head: 'Order', cell: o => <span style={{ paddingLeft: `${Math.min(o.depth, 8) * 14}px` }}>{o.depth > 0 && <span aria-hidden="true" className="text-text-secondary">└ </span>}{o.order_id}</span> },
            { head: 'Buyer', cell: o => o.buyer }, { head: 'Supplier', cell: o => o.supplier },
            { head: 'Delivered', cell: o => o.delivered_at ? day(o.delivered_at) : 'Not recorded' },
            { head: 'Result', cell: o => words(o.acceptance) },
            { head: 'Net', num: true, cell: o => money(o.net, tree.decimals, tree.unit) },
          ]} />
          {findings.length > 0 && (
            <ul className="space-y-1 text-xs">{findings.map((f, i) => <li key={`${f.code}-${f.subject}-${i}`}><TonePill tone="amber">{f.subject}</TonePill> {f.text}</li>)}</ul>
          )}
        </div>
      )}</Loaded>
    </Block>
  );
}

export function SignalsBlock({ reading, onExplain }: { reading: Reading; onExplain: (o: string) => void }) {
  const query = useSignals(reading);
  return (
    <Block title="Worth a look" note="Each of these can have an ordinary explanation. Aether reports it. A person decides." testId="economics-signals">
      <Loaded query={query} what="Signals">{({ signals }) => signals.length === 0
        ? <p className="text-xs text-text-secondary">Nothing stands out in these records.</p>
        : (
          <ul className="space-y-3">
            {signals.map((s, i) => (
              <li key={`${s.kind}-${i}`} className="space-y-1 text-xs">
                <p className="font-medium"><TonePill tone="amber">{words(s.state)}</TonePill> {s.title} <span className="font-normal text-text-secondary">{day(s.first_seen)}</span></p>
                <p>{s.summary}</p>
                <p className="text-text-secondary">Next: {s.review}</p>
                {s.operation && <TextButton onClick={() => onExplain(s.operation ?? '')}>Explain {s.operation}</TextButton>}
              </li>
            ))}
          </ul>
        )}</Loaded>
    </Block>
  );
}

export function StandardsBlock() {
  const query = useReference();
  return (
    <Block title="What each kind of evidence can show" note="The protocols and records an agent payment can leave behind. A listing says nothing about how good or how common one is." testId="economics-standards">
      <Loaded query={query} what="The list">{({ standards }) => (
        <div className="space-y-2">
          {Object.entries(standards.layers).map(([layer, about]) => (
            <details key={layer} className="rounded-xl border border-border-subtle px-3 py-2 text-xs">
              <summary className="ae-focus cursor-pointer">{about}</summary>
              <ul className="mt-2 space-y-3">
                {standards.entries.filter(e => e.layer === layer).map(e => (
                  <li key={e.id} className="space-y-0.5">
                    <p className="font-medium">{e.name} <span className="font-normal text-text-secondary">{e.status}</span></p>
                    <p>Shows: {e.can_show.join(' ')}</p>
                    <p className="text-text-secondary">Does not show: {e.cannot_show.join(' ')}</p>
                  </li>
                ))}
              </ul>
            </details>
          ))}
          <ul className="list-disc space-y-1 pl-4 pt-1 text-xs text-text-secondary">{standards.traps.map(t => <li key={t.id}>{t.text}</li>)}</ul>
        </div>
      )}</Loaded>
    </Block>
  );
}
