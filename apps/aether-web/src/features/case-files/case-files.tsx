import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  Button, DataTable, EmptyState, ErrorState, Input, LoadingState, formatDateTime, queryCache, useMutation, useQuery, useTimeContext,
} from '@aether/ui';
import { Explained } from '../choice-360/choice-360';
import {
  deleteFile, fetchFile, fetchFiles, fetchShared, filePage, releaseFile, sealedDecision, sharedPage, withdrawRelease,
  type CaseFile, type CaseFileSummary, type FilePerson, type Release, type SharedCaseFile,
} from './api';

const LIST = 'case-files';
const SEAL_LIMIT = 'The seal shows only that the file is as it was sealed. It does not show that what the agent reported is true.';
const SEALS: Record<CaseFile['seal'], string> = {
  intact: 'The seal checks: this file is as it was sealed.',
  changed: 'This file was changed after it was sealed. Do not rely on it.',
  unchecked: 'The seal could not be checked right now, so it is not known whether this file was changed.',
};
const PEOPLE: Record<FilePerson['state'], string> = {
  known: '', not_recorded: 'No person was recorded for this decision.', withheld: 'The person is not shown.',
  erased: 'The person was erased on request, and every earlier release of this file ended.',
};
const STATES: Record<Release['state'], string> = { open: 'Can be opened', expired: 'Time ran out', withdrawn: 'Ended' };

const gone = <EmptyState title="There is nothing to show here" description="The address is wrong, the file is gone or its time ran out, or it is not for the account you are signed in with." />;

export function CaseFileList() {
  const time = useTimeContext();
  const [offset, setOffset] = useState(0);
  const { data, error, refetch } = useQuery({ key: offset ? `${LIST}:${offset}` : LIST, fetcher: () => fetchFiles(offset), staleTime: 0 });
  if (!data) return error ? <ErrorState title="The case files could not be loaded" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={4} />;
  if (data === 'gone') return gone;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <DataTable<CaseFileSummary>
        caption="Case files"
        columns={[
          { key: 'decision', header: 'Decision', render: file => <Link className="break-all text-text-primary underline hover:no-underline" to={filePage(file.file_ref)}>{file.decision}</Link> },
          { key: 'agent', header: 'Agent', render: file => <span className="break-words">{file.agent}</span> },
          { key: 'sealed', header: 'Sealed', render: file => formatDateTime(file.sealed_at, time) },
        ]}
        data={data.files}
        keyExtractor={file => file.file_ref}
        emptyMessage={offset ? 'No older files.' : "No case file yet. Open an agent's decision in Choice 360 to seal one."}
      />
      {(offset > 0 || data.more) && (
        <div className="flex gap-2">
          {offset > 0 && <Button variant="secondary" size="sm" onClick={() => setOffset(0)}>Newest files</Button>}
          {data.more && <Button variant="secondary" size="sm" onClick={() => setOffset(offset + data.files.length)}>Older files</Button>}
        </div>
      )}
    </div>
  );
}

function Sealed({ content, person, children }: { readonly content: unknown; readonly person: FilePerson; readonly children: ReactNode }) {
  const sealed = sealedDecision(content, person);
  return (
    <>
      <section className="flex flex-col gap-1" aria-label="The seal">
        {children}
        <p className="text-text-secondary">{SEAL_LIMIT}</p>
        {PEOPLE[person.state] && <p className="text-text-secondary">{PEOPLE[person.state]}</p>}
      </section>
      {sealed
        ? <Explained decision={sealed.decision} cut={!sealed.allRead} group={null} />
        : <p role="alert" className="text-text-primary">The content of this file cannot be read.</p>}
    </>
  );
}

const Digest = ({ value }: { readonly value: string }) => <p className="break-all text-xs text-text-secondary">SHA-256 of the content: <code>{value}</code></p>;

/** One file, inside the workspace that sealed it. */
export function CaseFileView({ fileRef }: { readonly fileRef: string }) {
  const time = useTimeContext();
  const key = `case-file:${fileRef}`;
  const { data: file, error, refetch } = useQuery({ key, fetcher: () => fetchFile(fileRef), staleTime: 0 });
  const [deleted, setDeleted] = useState(false);
  if (deleted) return <p role="status" className="text-sm text-text-primary">The case file and its releases are deleted. <Link className="underline hover:no-underline" to="/case-files">All case files</Link></p>;
  if (error || !file) return error ? <ErrorState title="The case file could not be loaded" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={5} />;
  if (file === 'gone') return gone;
  return (
    <div className="flex min-w-0 flex-col gap-4 text-sm">
      <Sealed content={file.content} person={file.person}>
        <p role={file.seal === 'intact' ? undefined : 'alert'} className="font-medium text-text-primary">{SEALS[file.seal]}</p>
        <p className="text-text-secondary">Sealed {formatDateTime(file.sealed_at, time)}. Each time somebody opens this file, it is written to the audit log.</p>
        <Digest value={file.digest} />
      </Sealed>
      {file.can_release && file.releases && (
        <>
          <Releases file={file} releases={file.releases} onChange={refetch} />
          <AskFirst
            label="Delete case file"
            question="Delete this file for good? Every release of it ends."
            act={() => deleteFile(fileRef)}
            failed="It could not be deleted. A legal hold may cover it."
            onDone={() => { queryCache.invalidate(LIST); queryCache.invalidate(key); setDeleted(true); }}
          />
        </>
      )}
    </div>
  );
}

function Releases({ file, releases, onChange }: { readonly file: CaseFile; readonly releases: readonly Release[]; readonly onChange: () => void }) {
  const time = useTimeContext();
  return (
    <section className="flex min-w-0 flex-col gap-3">
      <div>
        <h2 className="font-medium text-text-primary">Show it to somebody outside</h2>
        <p className="text-text-secondary">
          Only the person with this email address can open it, signed in to Aether. Aether sends no email: copy the address of the page and pass it on.
        </p>
      </div>
      {releases.length > 0 && (
        <DataTable<Release>
          caption="Who can open it"
          columns={[
            { key: 'email', header: 'Person', render: item => <><div className="break-all text-text-primary">{item.email}</div>{item.show_person && <div>Also sees who the agent worked for</div>}</> },
            { key: 'state', header: 'Until', render: item => <><div className="text-text-primary">{STATES[item.state]}</div><div>{formatDateTime(item.expires_at, time)}</div></> },
            { key: 'openings', header: 'Opened', render: item => (item.last_opened_at ? `${item.openings}×, last ${formatDateTime(item.last_opened_at, time)}` : 'Not yet') },
            { key: 'act', header: 'Change', render: item => item.state === 'open' && (
              <div className="flex flex-col items-start gap-1">
                <CopyAddress releaseRef={item.release_ref} email={item.email} />
                <AskFirst
                  label="End it" name={`End it for ${item.email}`} question="They can no longer open it. End it?" act={() => withdrawRelease(file.file_ref, item.release_ref)}
                  failed="This could not be confirmed. Check again in a moment." onDone={onChange}
                />
              </div>
            ) },
          ]}
          data={[...releases]}
          keyExtractor={item => item.release_ref}
        />
      )}
      {file.seal === 'intact' ? <NewRelease file={file} onDone={onChange} /> : <p className="text-text-primary">It can be shown to somebody only while its seal checks.</p>}
    </section>
  );
}

function CopyAddress({ releaseRef, email }: { readonly releaseRef: string; readonly email: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const url = `${window.location.origin}${sharedPage(releaseRef)}`;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setState('copied');
    } catch {
      setState('failed');
    }
  };
  return (
    <>
      <Button variant="secondary" size="sm" aria-label={`Copy the page address for ${email}`} onClick={() => void copy()}>{state === 'copied' ? 'Copied' : 'Copy address'}</Button>
      {state === 'failed' && <span role="status" className="break-all text-xs text-text-primary">Copy it by hand: {url}</span>}
    </>
  );
}

function NewRelease({ file, onDone }: { readonly file: CaseFile; readonly onDone: () => void }) {
  const [email, setEmail] = useState('');
  const [days, setDays] = useState('14');
  const [showPerson, setShowPerson] = useState(false);
  const { mutate, isLoading, error } = useMutation({
    mutationFn: (body: { email: string; days: number; show_person: boolean }) => releaseFile(file.file_ref, body),
    onSuccess: () => { setEmail(''); setShowPerson(false); onDone(); },
    onError: onDone,
  });
  const length = Number(days);
  const valid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) && Number.isInteger(length) && length >= 1 && length <= 90;
  return (
    <form
      aria-label="Show it to one more person"
      className="flex flex-col items-start gap-3"
      onSubmit={event => { event.preventDefault(); if (valid) void mutate({ email: email.trim(), days: length, show_person: showPerson }); }}
    >
      <div className="flex flex-wrap gap-3">
        <Input label="Their email address" type="email" autoComplete="off" value={email} onChange={event => setEmail(event.target.value)} />
        <Input label="Days, 1 to 90" type="number" min={1} max={90} step={1} value={days} onChange={event => setDays(event.target.value)} />
      </div>
      {file.person.state === 'known' && (
        <label className="flex items-start gap-2 text-text-primary">
          <input type="checkbox" className="mt-1" checked={showPerson} onChange={event => setShowPerson(event.target.checked)} />
          Also show them who the agent worked for
        </label>
      )}
      <Button type="submit" size="sm" disabled={!valid || isLoading}>{isLoading ? 'Working…' : 'Let them open it'}</Button>
      {error && <p role="alert" className="text-text-primary">This could not be confirmed. The list above shows who can open it.</p>}
    </form>
  );
}

export function AskFirst({ label, name, question, act, failed, onDone }: {
  readonly label: string; readonly name?: string; readonly question: string; readonly act: () => Promise<unknown>;
  readonly failed: string; readonly onDone: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const { mutate, isLoading, error } = useMutation<void, unknown>({ mutationFn: act, onSuccess: () => { setAsking(false); onDone(); } });
  if (!asking) return <div><Button variant="secondary" size="sm" aria-label={name ?? label} onClick={() => setAsking(true)}>{label}</Button></div>;
  return (
    <div role="group" aria-label={question} className="flex flex-wrap items-center gap-2">
      <span className="text-text-primary">{question}</span>
      <Button variant="secondary" size="sm" autoFocus disabled={isLoading} onClick={() => setAsking(false)}>Cancel</Button>
      <Button variant="danger" size="sm" disabled={isLoading} onClick={() => void mutate()}>{label}</Button>
      {error && <p role="alert" className="text-text-primary">{failed}</p>}
    </div>
  );
}

/** A file that a workspace showed to the signed-in person. */
export function SharedCaseFileView({ releaseRef }: { readonly releaseRef: string }) {
  const time = useTimeContext();
  const { data, error, refetch } = useQuery<SharedCaseFile | 'gone' | 'broken'>({ key: `shared-case:${releaseRef}`, fetcher: () => fetchShared(releaseRef), staleTime: 0 });
  if (error || !data) return error ? <ErrorState title="The case file cannot be shown right now" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={5} />;
  if (data === 'gone') return gone;
  if (data === 'broken') return <EmptyState title="This file is not shown" description="It was changed after it was sealed. Ask the person who gave you this address." />;
  return (
    <div className="flex min-w-0 flex-col gap-4 text-sm">
      <Sealed content={data.content} person={data.person}>
        <p className="font-medium text-text-primary">{SEALS.intact}</p>
        <p className="text-text-secondary">
          {data.shared_by ?? 'A workspace'} sealed it {formatDateTime(data.sealed_at, time)} and lets you read it until {formatDateTime(data.expires_at, time)}. They can see each time you open it.
        </p>
        <Digest value={data.digest} />
      </Sealed>
    </div>
  );
}
