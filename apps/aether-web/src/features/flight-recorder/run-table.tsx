import { useEffect, useMemo, useState } from 'react';
import { Button, DataTable, formatDateTime, useTimeContext } from '@aether/ui';
import { decisionWords, type Step } from './model';

const PER_PAGE = 200;

interface RunTableProps {
  readonly steps: readonly Step[];
  readonly selected: readonly Step[];
  readonly onSelect: (steps: readonly Step[]) => void;
}

/** The same steps as the ruler, in words. Opens the page that holds the selected step. */
export function RunTable({ steps, selected, onSelect }: RunTableProps) {
  const time = useTimeContext();
  const [start, setStart] = useState(0);
  const first = selected[0]?.seq;
  useEffect(() => {
    const index = steps.findIndex(step => step.seq === first);
    if (index >= 0) setStart(index - (index % PER_PAGE));
    // Only a new selection turns the page, not a new copy of the same run.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [first]);
  const end = Math.min(start + PER_PAGE, steps.length);
  const page = useMemo(() => steps.slice(start, end), [steps, start, end]);

  const columns = [
    { key: 'step', header: 'Step', render: (step: Step) => (
      <span className={selected.includes(step) ? 'font-semibold text-text-primary' : ''}>
        {step.seq}{selected.includes(step) && ' (selected)'}
      </span>
    ) },
    { key: 'time', header: 'Time', className: 'whitespace-nowrap max-sm:whitespace-normal', render: (step: Step) => formatDateTime(step.at, time) },
    { key: 'agent', header: 'Agent', className: 'max-sm:hidden', render: (step: Step) => step.agent },
    { key: 'what', header: 'What happened', render: (step: Step) => (
      <>
        <div>{step.what}</div>
        {step.detail && <div className="break-words text-text-secondary">{step.detail}</div>}
        <div className="text-text-secondary sm:hidden">{step.agent}</div>
      </>
    ) },
    { key: 'result', header: 'Result', render: (step: Step) => (
      <>
        {[step.result, step.claimed ? 'Claimed by the agent' : '', decisionWords(step), ...step.missing]
          .filter(Boolean).map(text => <div key={text}>{text}</div>)}
      </>
    ) },
  ];

  return (
    <>
      <DataTable
        caption="Every step of this run"
        columns={columns}
        data={page}
        keyExtractor={step => String(step.seq)}
        onRowClick={step => onSelect([step])}
      />
      {steps.length > PER_PAGE && (
        <div className="mt-2 flex items-center gap-2 text-xs text-text-secondary">
          <span role="status">{`Steps ${start + 1} to ${end} of ${steps.length}`}</span>
          <Button variant="secondary" size="sm" disabled={start === 0} onClick={() => setStart(start - PER_PAGE)}>Previous</Button>
          <Button variant="secondary" size="sm" disabled={end === steps.length} onClick={() => setStart(start + PER_PAGE)}>Next</Button>
        </div>
      )}
    </>
  );
}
