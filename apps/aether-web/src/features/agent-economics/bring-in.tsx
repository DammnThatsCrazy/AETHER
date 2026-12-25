import { useState, type ReactNode } from 'react';
import { queryCache } from '@aether/ui';
import { InlineNotice, PrimaryButton, SecondaryButton } from '@aether-app/components/ae-ui';
import { useBringIn, useLatest, useReadFile, type Brought, type FileRead } from './api';
import { many, words } from './format';
import { Block, field, Table } from './parts';

const KINDS = ['line', 'mandate', 'engagement', 'account_link', 'coverage', 'balance', 'commitment', 'route_leg', 'group', 'decision',
  'move', 'rights'] as const;
const NAMES: Record<(typeof KINDS)[number], string> = {
  line: 'Payments and costs', mandate: 'Permissions', engagement: 'Orders', account_link: 'Accounts', coverage: 'Complete periods',
  balance: 'Balances', commitment: 'Money already promised', route_leg: 'Payment steps', group: 'Groups', decision: 'Who chose',
  move: 'Agent moves', rights: 'Data rights',
};
const OUTCOME: Record<string, string> = { stored: 'new', corrected: 'corrected', unchanged: 'already here', rejected: 'refused' };

const tally = (of: Record<string, number>, name: (code: string) => string) =>
  Object.entries(of).map(([code, n]) => `${n} ${name(code)}`).join(', ') || 'nothing';

/** Every answer on the page was worked out before the new records arrived. */
const forgetAnswers = () => queryCache.invalidatePrefix('agent-economics:');

function Done({ children }: { children: ReactNode }) {
  return <p role="status" className="text-xs">{children}</p>;
}

function FromAether() {
  const bring = useBringIn();
  const mark = useLatest();
  const [organization, setOrganization] = useState('');
  const [found, setFound] = useState<Brought | null>(null);
  const changed = found ? found.restated + found.doubted : 0;
  const run = async (dryRun: boolean) => {
    const current = mark();
    const r = await bring.call(organization.trim(), dryRun);
    if (current() || !dryRun) setFound(r);
    if (r && !dryRun) forgetAnswers();
  };
  return (
    <Block title="Use what Aether already has" testId="economics-intake" note="Permissions, case costs, AI calls, order payments and x402 receipts. Records join only on an exact id. The first time is your choice. After that, Aether brings in changes each day.">
      <form className="flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); void run(true); }}>
        <input className={field} aria-label="Organization these agents belong to" placeholder="Organization" value={organization}
          onChange={e => { setOrganization(e.target.value); mark(); setFound(null); }} />
        <button type="submit" className="ae-btn-secondary ae-focus px-4 py-1.5 text-xs" disabled={!organization.trim() || bring.busy}>Show what would come in</button>
        {found?.dry_run && found.records + changed > 0 && <PrimaryButton disabled={bring.busy} onClick={() => { void run(false); }}>{found.records > 0 ? `Bring in ${found.records}` : `Update ${changed}`}</PrimaryButton>}
      </form>
      {bring.error && <InlineNotice tone="ember">{bring.error}</InlineNotice>}
      {found && <Done>{found.records + changed === 0 ? 'There is nothing to bring in yet.' : found.dry_run ? `Ready: ${[...Object.entries(found.by_kind).map(([k, n]) => `${NAMES[k as keyof typeof NAMES] ?? words(k)} ${n}`), ...(found.restated ? [`Costs that a newer figure replaces, kept as estimates ${found.restated}`] : []), ...(found.doubted ? [`Payments the source no longer confirms, kept as claims ${found.doubted}`] : [])].join(', ')}. Nothing is stored yet.` : `Done: ${tally(found.outcomes, c => OUTCOME[c] ?? words(c))}.`}</Done>}
      {found && found.skipped.length > 0 && (
        <Table label="Left out" rows={found.skipped} rowKey={s => `${s.source}-${s.reason}`} empty="" columns={[
          { head: 'Left out from', cell: s => words(s.source) }, { head: 'Why', cell: s => s.text }, { head: 'Count', num: true, cell: s => s.count },
        ]} />
      )}
    </Block>
  );
}

function FromFile() {
  const read = useReadFile();
  const mark = useLatest();
  const [kind, setKind] = useState<string>('line');
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [reason, setReason] = useState('');
  const [found, setFound] = useState<FileRead | null>(null);
  const run = async (picked: { text: string } | null, as: string, dryRun: boolean) => {
    const current = mark();
    const r = picked && await read.call(as, picked.text, dryRun, reason.trim());
    if (current() || !dryRun) setFound(r);
    if (r && !dryRun && r.errors.length === 0) forgetAnswers();
  };
  return (
    <Block title="Use a spreadsheet" testId="economics-csv" note="One kind of record in each CSV file, up to 500 rows. The first row holds the field names. Write amounts as whole numbers in the smallest unit.">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select className={field} aria-label="Kind of record" value={kind} onChange={e => { setKind(e.target.value); void run(file, e.target.value, true); }}>
          {KINDS.map(k => <option key={k} value={k}>{NAMES[k]}</option>)}
        </select>
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" className="max-w-full text-xs file:mr-2 file:rounded-lg file:border file:border-solid file:border-border-default file:bg-transparent file:px-3 file:py-1.5 file:text-text-primary" onChange={async e => {
          const chosen = e.target.files?.[0];
          const next = chosen ? { name: chosen.name, text: await chosen.text() } : null;
          setFile(next);
          await run(next, kind, true);
        }} />
      </div>
      {read.error && <InlineNotice tone="ember">{read.error}</InlineNotice>}
      {found && found.errors.length > 0 && (
        <>
          <InlineNotice tone="ember">Some rows cannot be read, so nothing is stored. Fix them and choose the file again.</InlineNotice>
          <Table label="Rows to fix" rows={found.errors} rowKey={e => String(e.row)} empty="" columns={[
            { head: 'Row', num: true, cell: e => e.row }, { head: 'What is wrong', cell: e => e.error },
          ]} />
        </>
      )}
      {found && found.errors.length === 0 && found.dry_run && file && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span role="status">{file.name}: {many(found.rows, 'row')} can be read.</span>
          <input className={field} aria-label="Why it changed, if this corrects a record" placeholder="Why it changed, if this is a correction" value={reason} onChange={e => setReason(e.target.value)} />
          <SecondaryButton disabled={read.busy} onClick={() => { void run(file, kind, false); }}>Store {many(found.rows, 'row')}</SecondaryButton>
        </div>
      )}
      {found && !found.dry_run && found.errors.length === 0 && <Done>Done: {tally(found.outcomes, c => OUTCOME[c] ?? words(c))}.</Done>}
    </Block>
  );
}

export function BringIn() {
  return <div className="grid items-start gap-4 lg:grid-cols-2 [&>*]:min-w-0"><FromAether /><FromFile /></div>;
}
