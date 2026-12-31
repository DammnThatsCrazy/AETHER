import type { Analysis, AnalysisRow } from './financial-evidence';

const words = (key: string) => key.replace(/_/g, ' ');
const cell = (value: AnalysisRow[string]) => {
  if (value === null) return '—';
  if (typeof value === 'boolean') return value ? 'yes' : 'no';
  if (Array.isArray(value)) return value.map(words).join(', ') || '—';
  return String(value);
};

/** One table per section. The API supplies every number, so nothing is recalculated here. */
export function AnalysisView({ analysis, select }: { analysis: Analysis; select: (id: string) => void }) {
  const sections = Object.entries(analysis.sections);
  return <section aria-label="Analysis" className="space-y-3 rounded border border-border-default p-3 text-xs">
    <p><strong>{analysis.reports_considered} reports analysed.</strong> {analysis.method}</p>
    {sections.every(([, rows]) => !rows.length) && <p>Nothing to show for these reports.</p>}
    {sections.filter(([, rows]) => rows.length).map(([name, rows]) => {
      const columns = Object.keys(rows[0]!).filter(key => key !== 'receipts' && rows.some(row => {
        const value = row[key];
        return value !== null && !(Array.isArray(value) && !value.length);
      }));
      return <div key={name}>
        <h4 className="mb-1 font-semibold capitalize">{words(name)}</h4>
        <div className="max-h-64 overflow-auto" tabIndex={0} role="region" aria-label={words(name) + ' table'}>
          <table className="w-full text-left">
            <thead><tr>
              {columns.map(key => <th key={key} scope="col" className="whitespace-nowrap py-1 pr-4 font-medium text-text-secondary">{words(key)}</th>)}
              <th scope="col" className="py-1 font-medium text-text-secondary">receipts</th>
            </tr></thead>
            <tbody>{rows.map((row, i) => <tr key={i} className="border-t border-border-default align-top">
              {columns.map(key => <td key={key} className="max-w-64 break-words py-1 pr-4 tabular-nums">{cell(row[key] ?? null)}</td>)}
              <td className="whitespace-nowrap py-1">
                {row.receipts.slice(0, 3).map(id => <button key={id} type="button" className="mr-2 underline"
                  aria-label={'Show receipt ' + id} onClick={() => select(id)}>{id.slice(0, 8)}</button>)}
                {row.receipts.length > 3 && '+' + (row.receipts.length - 3)}
              </td>
            </tr>)}</tbody>
          </table>
        </div>
      </div>;
    })}
    {!!analysis.excluded.length && <details>
      <summary className="cursor-pointer">{analysis.excluded.length} exclusions</summary>
      {analysis.excluded.map((x, i) => <p key={i} className="break-words">{x.reasons.map(words).join(', ')} · {x.receipt}</p>)}
    </details>}
  </section>;
}
