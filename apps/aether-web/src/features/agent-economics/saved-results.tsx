import { useState } from 'react';
import { InlineNotice, PrimaryButton, SecondaryButton } from '@aether-app/components/ae-ui';
import { useCheckResult, useDownload, useKeepResult, useSignExport, useSnapshots, type Reading } from './api';
import { scopeName, words } from './format';
import { Block, field, Loaded, Table, TextButton } from './parts';

const CHECK: Record<string, string> = {
  matches: 'Worked out again from the same records. It matches.',
  differs: 'Worked out again from the same records. It does not match, so do not rely on it.',
  cannot_rebuild: 'It cannot be worked out again.',
};

export function SavedResults({ reading, scope }: { reading: Reading; scope: string }) {
  const snapshots = useSnapshots();
  const keep = useKeepResult();
  const check = useCheckResult();
  const download = useDownload();
  const sign = useSignExport();
  const [checked, setChecked] = useState<Record<string, string>>({});
  const [audience, setAudience] = useState('');
  const [purpose, setPurpose] = useState('');
  const [signed, setSigned] = useState<string | null>(null);
  const signable = /^(org|group)\//.test(scope);
  const live = !reading.sample && !reading.knownAt;

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Block title="Results you kept" testId="economics-snapshots" note="A kept result names every record it used, so anyone can check it later. If a record it used is withdrawn, the result is emptied."
        action={<PrimaryButton disabled={keep.busy || !live} onClick={async () => { if (await keep.call(scope)) snapshots.refetch(); }}>Keep this result</PrimaryButton>}>
        {!live && <p className="text-xs text-text-secondary">Only today's result from your own records can be kept.</p>}
        {(keep.error ?? check.error) && <InlineNotice tone="ember">{keep.error ?? check.error}</InlineNotice>}
        <Loaded query={snapshots} what="Kept results">{({ snapshots: rows }) => (
          <Table label="Kept results" rows={rows} rowKey={s => s.snapshot_id} empty="You have not kept any results." columns={[
            { head: 'Kept', cell: s => s.kept_at.slice(0, 10) },
            { head: 'State', cell: s => words(s.state) },
            { head: 'Fingerprint', cell: s => s.digest ? <code className="text-[11px]">{s.digest.replace('sha256:', '').slice(0, 12)}</code> : 'Removed' },
            { head: 'Check', cell: s => checked[s.snapshot_id] ?? (
              <TextButton onClick={async () => {
                const r = await check.call(s.snapshot_id);
                if (r) setChecked(c => ({ ...c, [s.snapshot_id]: [CHECK[r.check.state] ?? words(r.check.state), ...r.check.why.map(w => w.text)].join(' ') }));
              }}>Check it</TextButton>) },
          ]} />
        )}</Loaded>
      </Block>
      <Block title="Take it with you" testId="economics-export" note="The file carries the digests someone else needs to check it.">
        <div className="flex flex-wrap gap-2">
          <SecondaryButton disabled={download.busy} onClick={() => { void download.call(reading, 'csv'); }}>Download CSV</SecondaryButton>
          <SecondaryButton disabled={download.busy} onClick={() => { void download.call(reading, 'json'); }}>Download JSON</SecondaryButton>
        </div>
        {download.error && <InlineNotice tone="ember">{download.error}</InlineNotice>}
        <form className="space-y-2 border-t border-border-subtle pt-3 text-xs" onSubmit={async e => {
          e.preventDefault();
          const r = await sign.call(reading, scope, audience.trim(), purpose.trim());
          setSigned(r ? r.disclosure_id : null);
        }}>
          <h3 className="font-medium">Signed totals for one reader</h3>
          <p className="text-text-secondary">
            {signable ? `Totals for ${scopeName(scope)}, with no person or customer named. Your name is recorded as the one who allowed it.`
              : 'Choose an organization or a group first. A job or an actor could name a person.'}
          </p>
          <div className="flex flex-wrap gap-2">
            <input className={field} aria-label="Who will read it" placeholder="Who will read it" value={audience} onChange={e => setAudience(e.target.value)} />
            <input className={field} aria-label="What it is for" placeholder="What it is for" value={purpose} onChange={e => setPurpose(e.target.value)} />
            <button type="submit" className="ae-btn-secondary ae-focus px-4 py-1.5" disabled={!signable || sign.busy || !audience.trim() || !purpose.trim()}>Sign and download</button>
          </div>
          {signed && <p role="status">Signed as {signed}.</p>}
          {sign.error && <InlineNotice tone="ember">{sign.error}</InlineNotice>}
        </form>
      </Block>
    </div>
  );
}
