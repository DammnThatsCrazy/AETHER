import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { Button, formatDateTime, useTimeContext } from '@aether/ui';
import type { Run } from './api';
import {
  SMALLEST_SPAN, describe, layOut, layOutBars, layOutBreaks, padded, plural, ticks,
  type Item, type RunSteps, type Span, type Step,
} from './model';

const ROW = 48;
const LINE = 30;            // the lane's line, below its name
const HIT = 24;
const WIDTH_BEFORE_MEASURING = 800;

const INFO = 'var(--color-info)';
const DANGER = 'var(--color-danger)';
const WARNING = 'var(--color-warning)';
const INK = 'var(--color-text-secondary)';
const SURFACE = 'var(--color-surface-raised)';

type Look = 'finished' | 'failed' | 'not_permitted' | 'no_result' | 'claimed' | 'event';

const LEGEND: readonly (readonly [Look, string])[] = [
  ['finished', 'Tool finished'], ['failed', 'Tool failed'], ['not_permitted', 'Not permitted'],
  ['no_result', 'No result recorded'], ['claimed', 'Claimed by the agent'], ['event', 'Other event'],
];

function lookOf(step: Step): Look {
  if (step.claimed) return 'claimed';
  if (step.kind === 'tool_failed') return 'failed';
  if (step.kind === 'permission_denied') return 'not_permitted';
  return step.kind === 'tool_started' ? step.state ?? 'no_result' : 'event';
}

/** Every look has its own shape, so none depends on color. */
function Shape({ look }: { readonly look: Look }) {
  if (look === 'finished') return <circle r={5} fill={INFO} stroke={SURFACE} />;
  if (look === 'failed') return <path d="M-4.5-4.5 4.5 4.5M4.5-4.5-4.5 4.5" stroke={DANGER} strokeWidth={2.5} strokeLinecap="round" />;
  if (look === 'not_permitted') return <path d="M-5-5h10v10h-10zM-5 5 5-5" fill={SURFACE} stroke={DANGER} strokeWidth={1.75} />;
  if (look === 'no_result') return <circle r={4.5} fill={SURFACE} stroke={WARNING} strokeWidth={2} strokeDasharray="3 2" />;
  if (look === 'claimed') return <path d="M0-6 6 0 0 6-6 0z" fill={SURFACE} stroke={INK} strokeWidth={2} />;
  return <path d="M0-6V6" stroke={INK} strokeWidth={2} strokeLinecap="round" />;
}

/** Calls that failed or were not permitted. A failed call has a step for its start and one for its end, so calls are counted. */
const failuresIn = (item: Item) =>
  new Set(item.steps.filter(step => ['failed', 'not_permitted'].includes(lookOf(step))).map(step => step.call ?? step.seq)).size;

/** A small cross and a count, centered below a circle. */
function Failures({ count }: { readonly count: number | string }) {
  const left = -(8 + String(count).length * 5.5) / 2;
  return (
    <g>
      <path d={`M${left} 11l5 5m0-5l-5 5`} stroke={DANGER} strokeWidth={1.75} strokeLinecap="round" />
      <text x={left + 8} y={17} fontSize={10} fill="var(--color-text-primary)">{count}</text>
    </g>
  );
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(WIDTH_BEFORE_MEASURING);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box || typeof ResizeObserver === 'undefined') return;
    const measure = () => setWidth(box.clientWidth || WIDTH_BEFORE_MEASURING);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

interface TimeRulerProps {
  readonly run: Run;
  readonly read: RunSteps;
  readonly selected: readonly Step[];
  readonly onSelect: (steps: readonly Step[]) => void;
}

/** The run drawn over time, one lane per agent. */
export function TimeRuler({ run, read, selected, onSelect }: TimeRulerProps) {
  const time = useTimeContext();
  const hatch = useId();
  const help = useId();
  const { steps } = read;
  const whole = useMemo(() => {
    const last = Math.max(...run.marks.slice(-1).map(mark => read.times.get(mark.seq)!));
    return padded(steps[0]!.t, last);
  }, [run, read, steps]);
  const [zoom, setZoom] = useState<Span | null>(null);
  const span = zoom ?? whole;
  const { ref, width } = useWidth();
  const [reading, setReading] = useState<number | null>(null);
  const [at, setAt] = useState(steps[0]!.seq);          // the step the keyboard is on
  const moveFocus = useRef(false);

  const items = useMemo(() => layOut(steps, span, width), [steps, span, width]);
  const failuresOf = useMemo(() => new Map(items
    .filter(item => item.steps.length > 1)
    .map(item => [item, failuresIn(item)] as const)
    .filter(([, count]) => count > 0)), [items]);
  const bars = useMemo(() => layOutBars(steps, span, width), [steps, span, width]);
  const breaks = useMemo(() => layOutBreaks(run, read, span, width), [run, read, span, width]);
  const rows = useMemo(() => new Map(run.lanes.map((lane, index) => [lane.lane, index])), [run]);
  const height = run.lanes.length * ROW;
  const yOf = (lane: string) => (rows.get(lane) ?? 0) * ROW + LINE;
  const holding = (seq: number | null) => items.find(item => item.steps.some(step => step.seq === seq));
  const onSeq = holding(at) ?? items[0];
  const pointed = holding(reading);
  const chosen = new Set(selected.map(step => step.seq));

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    ref.current?.querySelector<SVGGElement>('[data-step][tabindex="0"]')?.focus();
  });

  /** Puts the keyboard on a step, and moves the view when the step is outside it. */
  const goTo = (step: Step) => {
    moveFocus.current = true;
    setAt(step.seq);
    if (step.t < span.from || step.t > span.to) {
      const half = (span.to - span.from) / 2;
      setZoom({ from: step.t - half, to: step.t + half });
    }
  };

  const open = (item: Item) => {
    const first = item.steps[0]!;
    const last = item.steps.at(-1)!;
    setAt(first.seq);
    if (item.steps.length > 1 && last.t - first.t >= SMALLEST_SPAN) {
      moveFocus.current = true;
      setZoom(padded(first.t, last.t));
    } else {
      onSelect(item.steps);
    }
  };

  const onKeyDown = (event: KeyboardEvent, item: Item) => {
    const index = items.indexOf(item);
    const first = steps.indexOf(item.steps[0]!);
    // Inside the view, the next mark. Past its edge, the next step of the run.
    const targets: Record<string, Step | undefined> = {
      ArrowRight: items[index + 1]?.steps[0] ?? steps.find(step => step.t > span.to),
      ArrowLeft: items[index - 1]?.steps[0] ?? steps.slice(0, first).filter(step => step.t < span.from).at(-1),
      Home: steps[0],
      End: steps.at(-1),
    };
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      open(item);
    } else if (event.key in targets) {
      event.preventDefault();
      const target = targets[event.key];
      if (target) goTo(target);
    }
  };

  const scale = (factor: number) => {
    const middle = (span.from + span.to) / 2;
    const half = Math.max(((span.to - span.from) * factor) / 2, SMALLEST_SPAN);
    const next = { from: Math.max(middle - half, whole.from), to: Math.min(middle + half, whole.to) };
    setZoom(next.from === whole.from && next.to === whole.to ? null : next);
  };
  const shift = (share: number) => {
    const by = (span.to - span.from) * share;
    const kept = by < 0 ? Math.max(by, whole.from - span.from) : Math.min(by, whole.to - span.to);
    setZoom({ from: span.from + kept, to: span.to + kept });
  };

  const say = (step: Step) => describe(step, formatDateTime(step.at, time));
  const nameOf = (item: Item) => {
    if (item.steps.length === 1) return say(item.steps[0]!);
    const failed = failuresIn(item);
    const missing = item.steps.filter(step => step.missing.length).length;
    const times = item.steps.map(step => step.at).sort();
    const decisions = item.steps.filter(step => step.decision).length;
    return [
      `${item.steps.length} steps`, item.steps[0]!.agent,
      `${formatDateTime(times[0]!, time)} to ${formatDateTime(times.at(-1)!, time)}`,
      failed ? `${plural(failed, 'call', 'calls')} failed or not permitted` : '',
      decisions ? plural(decisions, 'decision', 'decisions') : '',
      missing ? `${plural(missing, 'step has', 'steps have')} something not recorded` : '',
    ].filter(Boolean).join(', ');
  };
  const startOf = steps[0]!.t;
  const shown = (instant: number) => formatDateTime(Math.min(Math.max(instant, startOf), read.times.get(run.marks.at(-1)!.seq)!), time);
  const range = `${shown(span.from)} to ${shown(span.to)}`;

  return (
    <div className="min-w-0">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Button variant="secondary" size="sm" onClick={() => scale(0.5)} disabled={span.to - span.from <= SMALLEST_SPAN * 2}>Zoom in</Button>
        <Button variant="secondary" size="sm" onClick={() => scale(2)} disabled={!zoom}>Zoom out</Button>
        <Button variant="secondary" size="sm" onClick={() => shift(-0.5)} disabled={span.from <= whole.from}>Earlier</Button>
        <Button variant="secondary" size="sm" onClick={() => shift(0.5)} disabled={span.to >= whole.to}>Later</Button>
        <Button variant="secondary" size="sm" onClick={() => setZoom(null)} disabled={!zoom}>Whole run</Button>
        <span className="text-xs text-text-secondary" role="status">{range}</span>
      </div>
      {/* The drawing takes its width from the page, so it must not widen the page. */}
      <div className="max-h-[32rem] overflow-y-auto rounded [contain:inline-size] border border-border-default bg-surface-raised">
        <div ref={ref}>
          <svg width={width} height={height + 8} role="group" aria-label={`Time ruler, ${range}`} aria-describedby={help} className="block">
            <defs>
              <pattern id={hatch} width={5} height={5} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <path d="M0 0V5" stroke={WARNING} strokeWidth={2} />
              </pattern>
            </defs>
            {ticks(startOf, span, width).map(tick => (
              <line key={tick.label} x1={tick.x} x2={tick.x} y1={0} y2={height + 8} stroke="var(--color-border-subtle)" />
            ))}
            {run.lanes.map((lane, index) => (
              <g key={lane.lane}>
                <text data-lane-label x={8} y={index * ROW + 13} fontSize={11} fill={INK}>{lane.label}</text>
                <line x1={0} x2={width} y1={index * ROW + LINE} y2={index * ROW + LINE} stroke="var(--color-border-default)" />
              </g>
            ))}
            {breaks.map(gap => (
              <rect
                key={`${gap.kind}:${gap.lane}:${gap.x1}`}
                data-gap={gap.kind}
                x={gap.x1}
                width={Math.max(gap.x2 - gap.x1, 4)}
                y={gap.lane === null ? 0 : yOf(gap.lane) - 5}
                height={gap.lane === null ? height : 10}
                fill={`url(#${hatch})`}
              />
            ))}
            {bars.map(bar => (
              <line key={bar.seq} x1={bar.x1} x2={bar.x2} y1={yOf(bar.lane)} y2={yOf(bar.lane)} stroke={bar.failed ? DANGER : INFO} strokeWidth={3} opacity={0.6} />
            ))}
            {items.map(item => {
              const first = item.steps[0]!;
              const alone = item.steps.length === 1;
              const pill = Math.max(18, String(item.steps.length).length * 6 + 8);
              const isChosen = item.steps.some(step => chosen.has(step.seq));
              const tall = failuresOf.has(item) ? HIT + 7 : HIT;
              const flagged = item.steps.some(step => step.decision);
              return (
                <g
                  key={first.seq}
                  data-step={first.seq}
                  data-lane={item.lane}
                  data-x={item.x}
                  role="button"
                  aria-label={nameOf(item)}
                  aria-pressed={isChosen}
                  tabIndex={item === onSeq ? 0 : -1}
                  transform={`translate(${item.x} ${yOf(item.lane)})`}
                  className="group cursor-pointer focus:outline-none"
                  onClick={() => open(item)}
                  onKeyDown={event => onKeyDown(event, item)}
                  onFocus={() => { setAt(first.seq); setReading(first.seq); }}
                  onPointerEnter={() => setReading(first.seq)}
                >
                  <rect x={-HIT / 2} y={-HIT / 2} width={HIT} height={tall} rx={4} strokeWidth={2} fill={isChosen ? 'var(--color-surface-overlay)' : 'transparent'} stroke={isChosen ? INK : 'none'} />
                  <rect x={-HIT / 2} y={-HIT / 2} width={HIT} height={tall} rx={4} strokeWidth={2} fill="none" stroke="var(--color-text-primary)" className="opacity-0 group-focus-visible:opacity-100" />
                  {alone ? <Shape look={lookOf(first)} /> : (
                    <>
                      <rect x={-pill / 2} y={-8} width={pill} height={16} rx={8} fill={SURFACE} stroke={INK} />
                      <text textAnchor="middle" y={3.5} fontSize={10} fill="var(--color-text-primary)">{item.steps.length}</text>
                    </>
                  )}
                  {flagged && <path data-decision d="M-4-13H4L0-8z" fill="var(--color-text-primary)" />}
                </g>
              );
            })}
            {/* Beside the buttons, not in them: each button's name already says the count. */}
            {[...failuresOf].map(([item, count]) => (
              <g key={item.steps[0]!.seq} data-failures={item.steps[0]!.seq} aria-hidden pointerEvents="none" transform={`translate(${item.x} ${yOf(item.lane)})`}>
                <Failures count={count} />
              </g>
            ))}
          </svg>
        </div>
      </div>
      <div className="overflow-hidden [contain:inline-size]"><svg width={width} height={18} aria-hidden className="block">
        {ticks(startOf, span, width).map(tick => (
          <text key={tick.label} x={tick.x} y={13} fontSize={11} textAnchor="middle" fill={INK}>{tick.label}</text>
        ))}
      </svg></div>
      {run.gaps.some(gap => gap.kind === 'clock_moved_back') && (
        <p className="text-xs text-text-primary">
          {"The computer's clock moved back during this run. In the hatched part, steps are in order but their distances are not real."}
        </p>
      )}
      <p id={help} className="sr-only">Use the arrow keys to move between marks and Enter to open one.</p>
      <p className="min-h-8 text-xs text-text-primary" aria-hidden>
        {pointed ? nameOf(pointed) : 'Point at a mark to read it. With the keyboard, use the arrow keys, then Enter to open.'}
      </p>
      <ul aria-label="What the marks mean" className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-secondary">
        {LEGEND.map(([look, text]) => (
          <li key={look} className="inline-flex items-center gap-1.5">
            <svg width={16} height={16} viewBox="-8 -8 16 16" aria-hidden><Shape look={look} /></svg>{text}
          </li>
        ))}
        <li className="inline-flex items-center gap-1.5">
          <svg width={16} height={16} viewBox="-8 -8 16 16" aria-hidden><path d="M-4-3H4L0 2z" fill="var(--color-text-primary)" /></svg>Decision
        </li>
        <li className="inline-flex items-center gap-1.5">
          <svg width={16} height={16} aria-hidden><rect y={3} width={16} height={10} fill={`url(#${hatch})`} /></svg>Something not recorded
        </li>
        <li className="inline-flex items-center gap-1.5">
          <svg width={18} height={16} viewBox="-9 6 18 16" aria-hidden><Failures count="n" /></svg>Calls in a circle that failed or were not permitted
        </li>
        <li>A number is that many steps too close to show. Open it to zoom in.</li>
      </ul>
    </div>
  );
}
