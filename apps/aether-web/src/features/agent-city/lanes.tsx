import { useState, type PointerEvent } from 'react';
import { formatDateTime, useTimeContext } from '@aether/ui';
import { DANGER, INFO, INK, Shape, SURFACE, useWidth, WARNING } from '../flight-recorder/drawing';
import type { City } from './api';
import { HOUR, LOOKS, type Look, type Mark } from './model';

const ROW = 38;
const LINE = 26;
const EDGE = 10;            // room for a whole mark at each end
const REACH = 16;
const DAY = 24 * HOUR;
const DRAWN: readonly Look[] = ['succeeded', 'no_result', 'reopened', 'failed'];

export const WORDS: Record<Look, string> = {
  succeeded: 'Succeeded', reopened: 'Succeeded, later reopened', failed: 'Failed', no_result: 'No result yet',
};

function LookShape({ look }: { readonly look: Look }) {
  if (look === 'succeeded') return <Shape look="finished" />;
  if (look !== 'reopened') return <Shape look={look} />;
  return <g><circle r={5.5} fill={SURFACE} stroke={WARNING} strokeWidth={2} /><circle r={2} fill={WARNING} /></g>;
}

interface LanesProps {
  readonly city: City;
  readonly marks: readonly Mark[];
  readonly moment: number;
}

/** Two weeks, one lane per agent, drawn as they stood at one moment. */
export function Lanes({ city, marks, moment }: LanesProps) {
  const time = useTimeContext();
  const { ref, width } = useWidth();
  const [pointed, setPointed] = useState<string | null>(null);
  const start = Date.parse(city.window.start);
  const end = Date.parse(city.window.end);
  const second = Date.parse(city.window.second_week);
  const xOf = (at: number) => EDGE + ((at - start) / (end - start)) * (width - 2 * EDGE);
  /** Where a mark stands: its end, or its start while no end is known. */
  const placeOf = ({ look, from, to }: Mark) => xOf(look === 'no_result' ? from : to);
  const yOf = (agent: string) => city.agents.indexOf(agent) * ROW + LINE;
  const height = city.agents.length * ROW + 6;
  const days = Array.from({ length: Math.round((end - start) / DAY) }, (_, index) => ({ day: index + 1, x: xOf(start + index * DAY) }));
  const every = width < 480 ? 7 : width < 760 ? 2 : 1;
  // The few that did not simply succeed are drawn last, so no success hides them.
  const drawn = DRAWN.flatMap(look => marks.filter(mark => mark.look === look));
  const read = marks.find(mark => mark.task.ref === pointed);

  const point = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - box.left;
    const agent = city.agents[Math.floor((event.clientY - box.top) / ROW)];
    const near = marks.filter(mark => mark.task.agent === agent)
      .map(mark => ({ mark, away: Math.abs(placeOf(mark) - x) }))
      .sort((a, b) => a.away - b.away)[0];
    setPointed(near && near.away <= REACH ? near.mark.task.ref : null);
  };

  return (
    <div className="min-w-0">
      {/* The drawing takes its width from the page, so it must not widen the page. */}
      <div ref={ref} className="overflow-hidden rounded border border-border-default bg-surface-raised [contain:inline-size]">
        <svg
          width={width} height={height} className="block touch-pan-y" role="img"
          aria-label="Every task that had started by this moment, one lane per agent. The table below has the same numbers."
          onPointerMove={point} onPointerDown={point} onPointerLeave={() => setPointed(null)}
        >
          <rect x={xOf(second)} width={width - xOf(second)} height={height} fill="var(--color-surface-overlay)" opacity={0.5} />
          {days.map(({ day, x }) => <line key={day} x1={x} x2={x} y1={0} y2={height} stroke="var(--color-border-subtle)" />)}
          {city.agents.map(agent => (
            <g key={agent}>
              <text x={EDGE} y={yOf(agent) - 14} fontSize={11} fill={INK}>{agent}</text>
              <line x1={0} x2={width} y1={yOf(agent)} y2={yOf(agent)} stroke="var(--color-border-default)" />
            </g>
          ))}
          <line x1={xOf(moment)} x2={xOf(moment)} y1={0} y2={height} stroke="var(--color-text-primary)" strokeWidth={1.5} />
          {drawn.map(mark => ({ ...mark, x: placeOf(mark) })).map(({ task, look, from, to, x }) => (
            <g key={task.ref} data-task={task.ref} data-look={look}>
              <line
                x1={xOf(from)} x2={xOf(to)} y1={yOf(task.agent)} y2={yOf(task.agent)} strokeWidth={3} opacity={0.6}
                stroke={look === 'failed' ? DANGER : look === 'no_result' ? WARNING : INFO}
              />
              <g transform={`translate(${x} ${yOf(task.agent)})`}>
                {task.ref === pointed && <circle r={9} fill="none" stroke="var(--color-text-primary)" strokeWidth={1.5} />}
                <LookShape look={look} />
              </g>
            </g>
          ))}
        </svg>
      </div>
      <div className="overflow-hidden [contain:inline-size]"><svg width={width} height={18} aria-hidden className="block">
        {days.filter(({ day }) => (day - 1) % every === 0).map(({ day, x }) => (
          <text key={day} x={x} y={13} fontSize={11} textAnchor={day === 1 ? 'start' : 'middle'} fill={INK}>Day {day}</text>
        ))}
      </svg></div>
      <p className="min-h-8 text-xs text-text-primary" aria-hidden>
        {read
          ? `${read.task.agent}, ${WORDS[read.look].toLowerCase()}, started ${formatDateTime(read.from, time)}${read.look === 'no_result' ? '' : `, ended ${formatDateTime(read.to, time)}`}`
          : 'Point at a mark to read it.'}
      </p>
      <ul aria-label="What the marks mean" className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-secondary">
        {LOOKS.map(look => (
          <li key={look} className="inline-flex items-center gap-1.5">
            <svg width={16} height={16} viewBox="-8 -8 16 16" aria-hidden><LookShape look={look} /></svg>{WORDS[look]}
          </li>
        ))}
        <li>The second week, shaded, starts no new task. It shows what held.</li>
      </ul>
    </div>
  );
}
