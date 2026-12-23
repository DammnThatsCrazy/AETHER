import { formatDateTime, useTimeContext } from '@aether/ui';
import { DANGER, INFO, INK, SURFACE, WARNING, useWidth } from '../flight-recorder/drawing';
import { ENDS, type End, type Ends, type Task } from './api';

export const END_NAMES: Record<End, string> = {
  finished: 'Finished', recovered: 'Finished after a problem', failed: 'Failed', stalled: 'Stopped without a recorded end', open: 'Still open',
};
const ROW = 22;
const TOP = 12;
const DRAWN = 40;

/** Every end has its own shape, so none depends on color. */
function EndMark({ end }: { readonly end: End }) {
  if (end === 'finished') return <circle r={5} fill={INFO} />;
  if (end === 'recovered') return <><circle r={7} fill={SURFACE} stroke={INFO} strokeWidth={1.75} /><circle r={3.5} fill={INFO} /></>;
  if (end === 'failed') return <path d="M-4.5-4.5 4.5 4.5M4.5-4.5-4.5 4.5" stroke={DANGER} strokeWidth={2.5} strokeLinecap="round" />;
  if (end === 'stalled') return <circle r={5} fill={SURFACE} stroke={WARNING} strokeWidth={2} strokeDasharray="3 2" />;
  return <circle r={5} fill={SURFACE} stroke={INK} strokeWidth={1.75} />;
}

const Key = ({ end }: { readonly end: End }) => <svg width={18} height={18} aria-hidden="true"><g transform="translate(9 9)"><EndMark end={end} /></g></svg>;

/** The change as a line that crosses the tasks that met it, each at the moment when it first used it. The table below says the same. */
export function FrontDrawing({ tasks }: { readonly tasks: readonly Task[] }) {
  const { ref, width } = useWidth();
  const time = useTimeContext();
  const rows = tasks.slice(0, DRAWN);
  const at = (moment: string) => new Date(moment).getTime();
  const from = Math.min(...rows.map(task => at(task.started_at)));
  const to = Math.max(...rows.map(task => at(task.last_at)), from + 1);
  const left = width < 600 ? 8 : 190;
  const place = (moment: string) => left + 10 + ((at(moment) - from) / (to - from)) * (width - left - 24);
  const middle = (row: number) => TOP + row * ROW + ROW / 2;
  const height = TOP + rows.length * ROW + 28;
  const met = rows.map((task, row) => `${row ? 'L' : 'M'}${place(task.met_at).toFixed(1)} ${middle(row)}`).join('');
  return (
    <figure ref={ref} className="min-w-0">
      <svg width={width} height={height} aria-hidden="true" className="block text-xs">
        {rows.map((task, row) => (
          <g key={JSON.stringify([task.agent, task.run, task.task])} data-task={task.end}>
            <title>{`${task.agent}: ${END_NAMES[task.end]}`}</title>
            {width >= 600 && <text x={0} y={middle(row) + 4} fill="var(--color-text-secondary)">{task.agent.length > 26 ? `${task.agent.slice(0, 25)}…` : task.agent}</text>}
            <path d={`M${place(task.started_at)} ${middle(row)}H${place(task.last_at)}`} stroke={INK} strokeWidth={2} strokeDasharray={task.ended_at ? undefined : '2 4'} />
          </g>
        ))}
        <path data-front d={met} fill="none" stroke="var(--color-text-primary)" strokeWidth={2.5} strokeLinejoin="round" />
        {rows.map((task, row) => (
          <g key={JSON.stringify([task.agent, task.run, task.task])}>
            <circle cx={place(task.met_at)} cy={middle(row)} r={3.5} fill={SURFACE} stroke="var(--color-text-primary)" strokeWidth={2} />
            <g transform={`translate(${place(task.last_at)} ${middle(row)})`}><EndMark end={task.end} /></g>
          </g>
        ))}
        <text x={left} y={height - 6} fill="var(--color-text-secondary)">{formatDateTime(new Date(from).toISOString(), time)}</text>
        {width >= 420 && <text x={width - 4} y={height - 6} textAnchor="end" fill="var(--color-text-secondary)">{formatDateTime(new Date(to).toISOString(), time)}</text>}
      </svg>
      <figcaption>
        <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-text-secondary">
          <li className="flex items-center gap-1.5">
            <svg width={18} height={18} aria-hidden="true"><path d="M9 0V18" stroke="var(--color-text-primary)" strokeWidth={2.5} /><circle cx={9} cy={9} r={3.5} fill={SURFACE} stroke="var(--color-text-primary)" strokeWidth={2} /></svg>
            First use
          </li>
          {ENDS.filter(end => rows.some(task => task.end === end)).map(end => <li key={end} className="flex items-center gap-1.5"><Key end={end} />{END_NAMES[end]}</li>)}
        </ul>
        {rows.length < tasks.length && <p className="mt-1 text-text-secondary">The first {rows.length} tasks are drawn. The table has {tasks.length}.</p>}
      </figcaption>
    </figure>
  );
}

export function EndWords({ end }: { readonly end: End }) {
  return <span className="flex items-center gap-1.5"><Key end={end} />{END_NAMES[end]}</span>;
}

/** How a group of tasks ended, as numbers: the two groups can differ very much in size. */
export const share = (ends: Ends, end: End, of: number) => (of ? `${ends[end]} (${Math.round((ends[end] / of) * 100)}%)` : '0');
