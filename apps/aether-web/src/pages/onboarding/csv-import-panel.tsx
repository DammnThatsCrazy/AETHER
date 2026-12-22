import { useMemo, useRef, useState, type DragEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { InlineNotice, LinkButton, Panel, PrimaryButton, Spinner, TonePill } from '@aether-app/components/ae-ui';
import {
  acceptImportMapping,
  analyzeImport,
  cancelImport,
  createImport,
  fetchImportDetail,
  fetchSuggestedMapping,
  uploadImportFile,
  type AcceptResult,
  type SuggestedMapping,
} from '@aether-app/features/imports';

type Phase = 'idle' | 'reading' | 'suggested' | 'accepting' | 'done' | 'error';

/** Plain words for a mapped target, e.g. ``identifier.value`` → "identifier". */
const TARGET_LABEL: Record<string, string> = {
  'identifier.value': 'identifier',
  'entity.external_id': 'person id',
  'entity.display_name': 'name',
  'action.action_type': 'event',
  'action.occurred_at': 'time',
  'action.resource_ref': 'order id',
  'action.entity_ref': 'who',
  'action.properties': 'properties',
  'metric.value': 'value',
  'metric.unit': 'currency',
  'resource.external_id': 'sku',
  'resource.name': 'title',
};

const CONFIDENCE_DOT: Record<string, string> = { high: 'var(--ae-sage)', medium: 'var(--ae-amber)', low: 'var(--ae-faint)' };
const COMMIT_POLL_MS = 1200;
const COMMIT_POLL_LIMIT = 25;

function targetLabel(targets: readonly string[]): string {
  const first = targets[0];
  return first ? TARGET_LABEL[first] ?? first.split('.').pop() ?? first : 'skipped';
}

/**
 * CSV step inside Sources. The file goes through the real imports pipeline:
 * create → upload → analyze, then the suggested mapping — a template saved for
 * these headers, else the best starter (contacts, orders, products, events) —
 * which the visitor accepts here. Accepting saves the mapping as a template,
 * validates it, and for an approver approves and commits; anyone else stops
 * at "awaiting approval". Columns can be left out; nothing is guessed into a
 * field the template does not claim.
 */
export function CsvImportPanel() {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>('idle');
  const [error, setError] = useState<string | null>(null);
  const [importId, setImportId] = useState<string | null>(null);
  const [fileName, setFileName] = useState('');
  const [rowCount, setRowCount] = useState(0);
  const [suggestion, setSuggestion] = useState<SuggestedMapping | null>(null);
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set());
  const [switching, setSwitching] = useState(false);
  const [result, setResult] = useState<AcceptResult | null>(null);
  const [committed, setCommitted] = useState<string | null>(null);

  const fields = useMemo(() => {
    if (!suggestion) return [];
    // A skipped column drops its rules; constants stay only while their primitive still has a column.
    const kept = suggestion.fields.filter(f => f.constant || !skipped.has(f.source_column));
    const primitives = new Set(kept.filter(f => !f.constant).map(f => f.primitive));
    return kept.filter(f => !f.constant || primitives.has(f.primitive));
  }, [suggestion, skipped]);

  async function handleFile(file: File | undefined) {
    if (input.current) input.current.value = '';
    if (!file) return;
    setPhase('reading');
    setError(null);
    setFileName(file.name);
    setSkipped(new Set());
    setResult(null);
    setCommitted(null);
    try {
      const session = await createImport();
      setImportId(session.id);
      await uploadImportFile(session.id, file);
      const analysis = await analyzeImport(session.id);
      setRowCount(analysis.row_count);
      setSuggestion(await fetchSuggestedMapping(session.id));
      setPhase('suggested');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The file could not be imported.');
      setPhase('error');
    }
  }

  async function switchTemplate(templateId: string) {
    if (!importId || switching || suggestion?.template?.id === templateId) return;
    setSwitching(true);
    try {
      setSuggestion(await fetchSuggestedMapping(importId, templateId));
      setSkipped(new Set());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That template could not be applied.');
    } finally {
      setSwitching(false);
    }
  }

  function toggle(column: string) {
    setSkipped(prev => {
      const next = new Set(prev);
      if (next.has(column)) next.delete(column);
      else next.add(column);
      return next;
    });
  }

  async function waitForCommit(id: string) {
    for (let i = 0; i < COMMIT_POLL_LIMIT; i += 1) {
      await new Promise(resolve => setTimeout(resolve, COMMIT_POLL_MS));
      const status = (await fetchImportDetail(id)).session.status;
      if (status === 'committed' || status === 'failed' || status === 'cancelled') return status;
    }
    return 'committing';
  }

  async function accept() {
    if (!importId || fields.length === 0) return;
    setPhase('accepting');
    setError(null);
    try {
      const accepted = await acceptImportMapping(importId, {
        fields,
        template_name: suggestion?.template?.name ?? fileName.replace(/\.[^.]+$/, ''),
      });
      setResult(accepted);
      setPhase('done');
      if (accepted.status === 'committing') setCommitted(await waitForCommit(importId));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The mapping could not be accepted.');
      setPhase('suggested');
    }
  }

  async function remove() {
    const id = importId;
    if (input.current) input.current.value = '';
    setPhase('idle');
    setSuggestion(null);
    setImportId(null);
    setFileName('');
    setResult(null);
    if (id && phase !== 'done') {
      try {
        await cancelImport(id);
      } catch {
        // The draft stays visible on the Imports page; nothing else depends on it.
      }
    }
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    void handleFile(e.dataTransfer?.files?.[0]);
  }

  const templates = suggestion?.starter_templates ?? [];
  const activeTemplate = suggestion?.template?.id;
  const mappedCount = (suggestion?.columns ?? []).filter(c => c.mapped && !skipped.has(c.column)).length;

  return (
    <div className="flex w-full flex-col items-center gap-3" data-testid="csv-import-panel">
      <input
        ref={input}
        type="file"
        accept=".csv,text/csv,.tsv,.txt"
        className="hidden"
        data-testid="csv-file-input"
        onChange={e => void handleFile(e.target.files?.[0])}
      />

      {(phase === 'idle' || phase === 'error') && (
        <>
          <div
            role="button"
            tabIndex={0}
            onClick={() => input.current?.click()}
            onKeyDown={e => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
            onDragOver={e => e.preventDefault()}
            onDrop={onDrop}
            className="ae-focus flex w-full max-w-[640px] cursor-pointer flex-col items-center gap-2 rounded-[22px] border-[1.5px] border-dashed px-5 text-center transition-colors hover:border-[var(--ae-blue)] hover:bg-[var(--ae-blue-tint)]"
            style={{ borderColor: 'var(--ae-faint)', background: 'var(--ae-glass-card)', paddingTop: 'clamp(24px,5vw,40px)', paddingBottom: 'clamp(24px,5vw,40px)' }}
          >
            <span className="ae-mono text-[22px]" style={{ color: 'var(--ae-blue-ink)' }}>↑</span>
            <span className="text-[15px] font-medium">Drop a CSV here, or browse</span>
            <span className="text-[12px] leading-normal" style={{ color: 'var(--ae-mute)' }}>
              Contacts, orders, products or events. The first row must be a header.
            </span>
          </div>
          {error && <InlineNotice tone="ember">{error}</InlineNotice>}
          <LinkButton onClick={() => void navigate('/imports')}>See previous imports</LinkButton>
        </>
      )}

      {phase === 'reading' && (
        <Panel className="flex w-full max-w-[640px] flex-col items-center gap-3 p-6 text-center">
          <Spinner />
          <span className="text-[14px] font-medium">Reading the file and matching its columns</span>
          <span className="ae-mono text-[11px]" style={{ color: 'var(--ae-mute)' }}>{fileName}</span>
        </Panel>
      )}

      {(phase === 'suggested' || phase === 'accepting') && suggestion && (
        <Panel className="flex w-full max-w-[640px] flex-col gap-4" style={{ padding: 'clamp(16px,3vw,24px)' }}>
          <div className="flex items-center gap-3">
            <span className="ae-mark-chip ae-mono h-9 w-9 rounded-[10px] text-[11px]" style={{ color: 'var(--ae-mute)' }}>csv</span>
            <span className="flex min-w-0 flex-1 flex-col leading-tight">
              <span className="truncate text-[14px] font-medium">{fileName}</span>
              <span className="ae-mono text-[11px]" style={{ color: 'var(--ae-mute)' }}>
                {rowCount.toLocaleString('en-US')} records · {mappedCount}/{suggestion.columns.length} columns mapped
              </span>
            </span>
            <LinkButton tone="mute" onClick={() => void remove()}>Remove</LinkButton>
          </div>

          {suggestion.source === 'saved' ? (
            <span className="text-[12px]" style={{ color: 'var(--ae-mute)' }} data-testid="csv-saved-template">
              Using your saved mapping <span style={{ color: 'var(--ae-ink)' }}>{suggestion.template?.name}</span>
            </span>
          ) : (
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Template" data-testid="csv-templates">
              {templates.map(t => {
                const on = t.id === activeTemplate;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    title={t.description ?? undefined}
                    disabled={switching}
                    onClick={() => void switchTemplate(t.id)}
                    data-testid={`csv-template-${t.id.replace('starter:', '')}`}
                    className="ae-focus rounded-full border px-3 py-1 text-[12px] backdrop-blur transition-all duration-150 hover:-translate-y-px hover:border-[var(--ae-blue)] disabled:opacity-60"
                    style={{
                      background: on ? 'var(--ae-chip-on)' : 'var(--ae-glass-card)',
                      color: on ? 'var(--ae-chip-on-ink)' : 'var(--ae-ink)',
                      borderColor: on ? 'var(--ae-chip-on)' : 'var(--ae-edge)',
                    }}
                  >
                    {t.name}
                  </button>
                );
              })}
            </div>
          )}

          {suggestion.source === 'none' && (
            <InlineNotice tone="mute">No template fits these columns yet. Pick the closest one above.</InlineNotice>
          )}

          <ul className="flex flex-col" data-testid="csv-columns">
            {suggestion.columns.map(col => {
              const off = skipped.has(col.column);
              const mapped = col.mapped && !off;
              return (
                <li key={col.column}>
                  <button
                    type="button"
                    disabled={!col.mapped}
                    onClick={() => toggle(col.column)}
                    aria-pressed={mapped}
                    title={col.mapped ? (off ? 'Include this column' : 'Leave this column out') : 'No field in this template'}
                    className="ae-focus group flex w-full items-center gap-2.5 rounded-[12px] px-2 py-[7px] text-left text-[13px] transition-colors hover:bg-[var(--ae-glass-card)] disabled:cursor-default"
                    data-testid={`csv-column-${col.column}`}
                  >
                    <span
                      aria-hidden="true"
                      className="h-1.5 w-1.5 flex-none rounded-full transition-opacity"
                      style={{ background: mapped ? CONFIDENCE_DOT[col.confidence] : 'var(--ae-edge)' }}
                    />
                    <span className="ae-mono min-w-0 flex-1 truncate text-[12px]" style={{ color: mapped ? 'var(--ae-ink)' : 'var(--ae-faint)', textDecoration: off ? 'line-through' : undefined }}>
                      {col.column}
                    </span>
                    <span className="transition-transform group-hover:translate-x-0.5" style={{ color: 'var(--ae-faint)' }}>→</span>
                    <span className="min-w-0 flex-1 truncate text-right sm:text-left">
                      {mapped
                        ? <TonePill tone={col.confidence === 'high' ? 'blue' : 'amber'}>{targetLabel(col.targets)}</TonePill>
                        : <span className="text-[12px]" style={{ color: 'var(--ae-faint)' }}>{off ? 'left out' : 'not imported'}</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>

          {error && <InlineNotice tone="ember">{error}</InlineNotice>}

          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <span className="text-[12px]" style={{ color: 'var(--ae-mute)' }}>
              Saved as a template for files like this one.
            </span>
            <PrimaryButton onClick={() => void accept()} disabled={phase === 'accepting' || fields.length === 0} data-testid="csv-accept-import">
              {phase === 'accepting' ? 'Importing…' : `Import ${rowCount.toLocaleString('en-US')} records`}
            </PrimaryButton>
          </div>
        </Panel>
      )}

      {phase === 'done' && result && (
        <Panel className="flex w-full max-w-[640px] flex-col gap-3" style={{ padding: 'clamp(16px,3vw,24px)' }} data-testid="csv-import-result">
          <ImportOutcome result={result} committed={committed} rows={rowCount} />
          <div className="flex flex-wrap items-center gap-4">
            <LinkButton onClick={() => importId && void navigate(`/imports/${importId}`)}>Open import</LinkButton>
            <LinkButton tone="mute" onClick={() => void remove()}>Import another file</LinkButton>
          </div>
        </Panel>
      )}
    </div>
  );
}

function ImportOutcome({ result, committed, rows }: { readonly result: AcceptResult; readonly committed: string | null; readonly rows: number }) {
  if (result.status === 'invalid') {
    const first = result.validation?.errors?.[0]?.message;
    return (
      <InlineNotice tone="ember">
        Some rows don’t fit this mapping{first ? `: ${first}` : '.'} Open the import to adjust it.
      </InlineNotice>
    );
  }
  if (result.status === 'awaiting_approval') {
    return <InlineNotice tone="amber">Mapped and validated. An admin approves it before it’s written.</InlineNotice>;
  }
  if (committed === 'committed') {
    return (
      <span className="flex items-center gap-2 text-[14px] font-medium">
        <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ background: 'var(--ae-sage)' }} />
        {rows.toLocaleString('en-US')} records imported
      </span>
    );
  }
  if (committed === 'failed' || committed === 'cancelled') {
    return <InlineNotice tone="ember">The import didn’t finish. Open it to see why and retry.</InlineNotice>;
  }
  return (
    <span className="flex items-center gap-2.5 text-[14px]">
      <Spinner size={16} /> Writing your records
    </span>
  );
}
