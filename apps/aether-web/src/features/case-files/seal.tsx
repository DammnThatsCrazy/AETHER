import { Link } from 'react-router-dom';
import { Button, useMutation } from '@aether/ui';
import { filePage, sealFile } from './api';

/** Keep a tracked agent's decision as a case file. */
export function SealCaseFile({ agent, decision, run }: { readonly agent: string; readonly decision: string; readonly run?: string | null | undefined }) {
  const { mutate, isLoading, error, data } = useMutation({ mutationFn: sealFile });
  return (
    <section className="flex flex-col items-start gap-1">
      <h3 className="font-medium text-text-primary">Keep this as it is now</h3>
      <p className="text-text-secondary">A case file keeps this explanation and shows later whether it was changed. It does not say who the person was.</p>
      {data && typeof data === 'object' ? (
        <p role="status" className="text-text-primary">Sealed. <Link className="underline hover:no-underline" to={filePage(data.file_ref)}>Open the case file</Link></p>
      ) : (
        <Button variant="secondary" size="sm" disabled={isLoading} onClick={() => void mutate({ agent, decision, ...(run ? { run } : {}) })}>
          {isLoading ? 'Sealing…' : 'Seal a case file'}
        </Button>
      )}
      {data === 'names_person' && <p role="alert" className="text-text-primary">It could not be sealed, because it names the person elsewhere, for example in an option. Nothing was kept.</p>}
      {data === 'refused' && <p role="alert" className="text-text-primary">It could not be sealed. Nothing was kept.</p>}
      {error && <p role="alert" className="text-text-primary">This could not be confirmed. Look in all case files before you try again.</p>}
      <Link to="/case-files" className="text-xs text-text-primary underline hover:no-underline">All case files</Link>
    </section>
  );
}
