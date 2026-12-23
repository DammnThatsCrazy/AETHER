import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { CaseFileList, CaseFileView, SharedCaseFileView } from '@aether-app/features/case-files';

function Page({ title, about, children }: { readonly title: string; readonly about: string; readonly children: ReactNode }) {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[900px] flex-col gap-4 sm:p-4">
      <header>
        <h1 className="text-lg font-semibold text-text-primary">{title}</h1>
        <p className="text-sm text-text-secondary">{about}</p>
      </header>
      {children}
    </div>
  );
}

/** Every sealed decision of the workspace (`/case-files`). */
export function CaseFilesPage() {
  return <Page title="Case files" about="Agent decisions kept as they were explained at one moment."><CaseFileList /></Page>;
}

/** One sealed decision, and who outside may open it (`/case-files/:fileRef`). */
export function CaseFilePage() {
  const { fileRef = '' } = useParams();
  return (
    <Page title="Case file" about="One agent decision, kept as it was explained when it was sealed.">
      <Link to="/case-files" className="text-sm text-text-primary underline hover:no-underline">All case files</Link>
      <CaseFileView key={fileRef} fileRef={fileRef} />
    </Page>
  );
}

/** A case file that another workspace shows to the signed-in person (`/shared-case/:releaseRef`). */
export function SharedCasePage() {
  const { releaseRef = '' } = useParams();
  return <Page title="Shared case file" about="One agent decision of another workspace, shown to you for a limited time."><SharedCaseFileView key={releaseRef} releaseRef={releaseRef} /></Page>;
}
