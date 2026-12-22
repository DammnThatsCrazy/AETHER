import { DANGER, INK, SURFACE, Shape, useWidth } from '../flight-recorder/drawing';
import type { ExplainedDecision } from './api';
import { lookOf, outcome, timelineWords } from './words';

const ROW = 44;
const LINE = 30;            // the lane's line, below its name
const EDGE = 16;

/** One lane per option, from the request to the latest known result. Places show order, not time. */
export function Timeline({ decision }: { readonly decision: ExplainedDecision }) {
  const { ref, width } = useWidth();
  const { options, path, facts } = decision;
  const step = (width - EDGE * 2) / (path.length + 1);
  const xOf = (index: number) => EDGE + index * step;
  const lanes = ['Asked', ...options.map(option => option.name), 'Result'];
  const yOf = (lane: number) => lane * ROW + LINE;
  const laneOf = (name: string) => options.findIndex(option => option.name === name) + 1;
  const height = lanes.length * ROW;
  const end = xOf(path.length + 1);
  const turned = facts.replaced.options.length ? path.map(tried => facts.replaced.options.includes(tried.option)).lastIndexOf(true) : -1;
  const next = path[turned + 1];

  return (
    <div className="rounded border border-border-default bg-surface-raised [contain:inline-size]">
      <div ref={ref}>
        <svg width={width} height={height} role="img" aria-label={timelineWords(decision)} className="block">
          {lanes.map((lane, index) => {
            const option = options[index - 1];
            const tried = path.some(attempt => attempt.option === option?.name);
            const note = option && !tried ? outcome(option.result).toLowerCase() : '';
            return (
              <g key={`${index}:${lane}`} {...(option ? { 'data-option': lane } : {})}>
                <text x={8} y={index * ROW + 13} fontSize={11}>
                  <tspan fill="var(--color-text-primary)">{lane}</tspan>
                  {note && <tspan fill={INK}>{`: ${note}`}</tspan>}
                  {option?.known === 'claimed' && <tspan fill={INK}>, claimed by the agent</tspan>}
                </text>
                <line x1={EDGE} x2={end} y1={yOf(index)} y2={yOf(index)} stroke="var(--color-border-default)" />
              </g>
            );
          })}
          <g transform={`translate(${xOf(0)} ${yOf(0)})`}><Shape look="event" /></g>
          {turned >= 0 && next && (
            <line
              x1={xOf(turned + 1)} y1={yOf(laneOf(path[turned]!.option))} x2={xOf(turned + 2)} y2={yOf(laneOf(next.option))}
              stroke={INK} strokeDasharray="4 3"
            />
          )}
          {path.map((attempt, index) => (
            <g key={index} data-try={attempt.option} transform={`translate(${xOf(index + 1)} ${yOf(laneOf(attempt.option))})`}>
              <circle r={8} fill={SURFACE} />
              <Shape look={lookOf(attempt.state)} />
            </g>
          ))}
          <g transform={`translate(${end} ${yOf(lanes.length - 1)})`}><Shape look={lookOf(decision.result.state)} /></g>
        </svg>
      </div>
    </div>
  );
}

const BAR = 6;
const TALLEST = 5;

/** The decision's shape: options, repeats, switches and returns, as four small bars. */
export function Fingerprint({ decision }: { readonly decision: ExplainedDecision }) {
  const { options, retries, switches, reversals } = decision.fingerprint;
  return (
    <svg width={34} height={20} viewBox="0 0 34 20" aria-hidden className="shrink-0">
      {[options, retries, switches, reversals].map((count, index) => {
        const tall = Math.min(count, TALLEST) * 3.5;
        return <rect key={index} x={index * (BAR + 3)} y={18 - tall} width={BAR} height={tall + 1.5} rx={1} fill={index === 0 ? 'var(--color-info)' : count ? DANGER : INK} />;
      })}
    </svg>
  );
}
