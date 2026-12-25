import type { ReactNode } from 'react';
import { ErrorState, LoadingState } from '@aether/ui';
import { Panel, TonePill } from '@aether-app/components/ae-ui';
import { COVERAGE, words } from './format';

export function Block({ title, note, testId, action, children }: {
  title: string; note?: ReactNode; testId?: string; action?: ReactNode; children: ReactNode;
}) {
  return (
    <Panel className="p-5">
      <section aria-label={title} data-testid={testId} className="space-y-3 text-sm">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-[15px] font-medium text-text-primary">{title}</h2>
            {note && <p className="mt-0.5 max-w-[68ch] text-xs text-text-secondary">{note}</p>}
          </div>
          {action}
        </div>
        {children}
      </section>
    </Panel>
  );
}

export function CoveragePill({ state }: { state: string }) {
  const c = COVERAGE[state] ?? { label: words(state), tone: 'mute' as const, mark: '·' };
  return <TonePill tone={c.tone} className="gap-1 text-[11px]"><span aria-hidden="true">{c.mark}</span>{c.label}</TonePill>;
}

/** Old data stays up while a new answer loads, so the page does not jump. */
export function Loaded<T>({ query, what, children }: {
  query: { data: T | null; isLoading: boolean; error: string | null; refetch: () => void }; what: string;
  children: (data: T) => ReactNode;
}) {
  if (query.data) return <>{children(query.data)}</>;
  if (query.error) return <ErrorState title={`${what} could not be read`} message={query.error} onRetry={query.refetch} />;
  return <LoadingState lines={3} />;
}

export interface Column<R> { readonly head: string; readonly num?: boolean; readonly cell: (row: R) => ReactNode }

/** `titled` shows the label too, for a block that holds more than one table. */
export function Table<R>({ label, titled = false, columns, rows, empty, rowKey }: {
  label: string; titled?: boolean; columns: readonly Column<R>[]; rows: readonly R[]; empty: string; rowKey: (row: R, i: number) => string;
}) {
  const title = titled && <h3 className="mb-1 text-xs font-medium text-text-primary">{label}</h3>;
  if (rows.length === 0) return <div>{title}<p className="text-xs text-text-secondary">{empty}</p></div>;
  return (
    <div className="overflow-x-auto">
      {title}
      <table aria-label={label} className="w-full border-collapse text-left text-xs">
        <thead>
          <tr>
            {columns.map(c => (
              <th key={c.head} scope="col" className={`whitespace-nowrap border-b border-border-default py-1.5 pr-4 font-normal text-text-secondary ${c.num ? 'text-right' : ''}`}>{c.head}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={rowKey(row, i)}>
              {columns.map(c => (
                <td key={c.head} className={`border-b border-border-subtle py-2 pr-4 align-top text-text-primary ${c.num ? 'whitespace-nowrap text-right tabular-nums' : ''}`}>{c.cell(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TextButton({ onClick, children, label }: { onClick: () => void; children: ReactNode; label?: string }) {
  return (
    <button type="button" aria-label={label} onClick={onClick} className="ae-focus rounded text-left underline decoration-border-default underline-offset-2 hover:decoration-current">
      {children}
    </button>
  );
}

export const field = 'ae-focus rounded-lg border border-border-default bg-transparent px-2.5 py-1.5 text-xs text-text-primary dark:[color-scheme:dark]';
