import type { Decision, Gap, Mark, Run } from './api';

/** What the ruler and the table both show. Each is one mark; a finished call is one step with its start. */
export interface Step {
  readonly seq: number;
  readonly at: string;
  /** Place on the ruler in ms. Never earlier than the step before it, because file order wins over the clock. */
  readonly t: number;
  readonly endT: number | null;
  readonly lane: string;
  /** The tool call it belongs to. */
  readonly call: string | null;
  readonly agent: string;
  readonly kind: string;
  readonly what: string;
  readonly detail: string;
  readonly result: string;
  readonly state: Mark['state'];
  readonly claimed: boolean;
  readonly decision: Decision | null;
  /** Gaps that start here, in words. */
  readonly missing: readonly string[];
}

const KINDS: Record<string, string> = {
  session_started: 'Session started',
  session_ended: 'Session ended',
  request_received: 'Request received',
  turn_finished: 'Agent finished its turn',
  context_compacted: 'Agent shortened its context',
  tool_started: 'Used a tool',
  tool_finished: 'Tool finished',
  tool_failed: 'Tool failed',
  permission_requested: 'Asked for permission',
  permission_denied: 'Not permitted',
  subagent_started: 'Helper started',
  subagent_finished: 'Helper finished',
  test_result: 'Test result',
  pull_request: 'Pull request',
  fork_reported: 'Agent reported a change',
};

const STATES = { finished: 'Finished', failed: 'Failed', not_permitted: 'Not permitted', no_result: 'No result recorded' } as const;

export const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

const GAPS: Record<string, (count: number) => string> = {
  acceptance_not_recorded: () => 'Whether the work was accepted is not recorded.',
  reopening_not_recorded: () => 'Whether the work was reopened later is not recorded.',
  built_in_tools_not_recorded: () => 'Which built-in tools were available is not recorded.',
  call_without_result: n => `${plural(n, 'tool call has', 'tool calls have')} no recorded result.`,
  clock_moved_back: n => `The computer's clock moved back ${plural(n, 'time', 'times')}. Steps keep their recorded order.`,
  events_not_exported: n => `${plural(n, 'later event was', 'later events were')} left out because the file reached its limit.`,
  gaps_at_that_time_not_kept: () => 'What was known to be missing at that time was not kept.',
  helper_start_not_recorded: n => `${plural(n, 'helper has', 'helpers have')} an end but no recorded start.`,
  permission_without_call: n => `${plural(n, 'permission event', 'permission events')} could not be matched to a tool call.`,
  program_not_read: n => `${plural(n, 'command', 'commands')} could not be read, so some programs may be missing.`,
  recorder_error: n => `The recorder failed ${plural(n, 'time', 'times')}, so some events may be missing.`,
  step_without_agent: n => `${plural(n, 'step does', 'steps do')} not say which agent took ${n === 1 ? 'it' : 'them'}.`,
  report_without_agent: n => `${plural(n, 'reported change', 'reported changes')} could be from more than one agent.`,
};

const GAPS_AT_A_STEP: Record<string, string> = {
  call_without_result: 'No result recorded',
  clock_moved_back: 'Clock moved back after this step',
  events_not_exported: 'Later events left out',
  permission_without_call: 'Not matched to a tool call',
  step_without_agent: 'Which agent took this step is not recorded',
  report_without_agent: 'More than one agent could have reported this',
};

/** Gaps that belong to one agent. The others break every lane. */
const ONE_LANE = new Set(['call_without_result', 'permission_without_call', 'report_without_agent', 'step_without_agent']);

const duration = (ms: number) => (ms < 1000 ? `${ms} ms` : `${Math.round(ms / 100) / 10} s`);

const TRIGGERS = { switched: 'Then switched (claimed by the agent)', gave_up: 'Then gave up (claimed by the agent)' } as const;

/** What a decision adds to the step that opened it. Empty where the step says it already. */
export function decisionWords(step: Step): string {
  const trigger = step.decision?.trigger;
  return (trigger === 'switched' || trigger === 'gave_up') && step.kind !== 'fork_reported' ? TRIGGERS[trigger] : '';
}

export interface RunSteps {
  readonly steps: readonly Step[];
  readonly bySeq: ReadonlyMap<number, Step>;
  /** Ruler place of every event, also of those drawn with their start. */
  readonly times: ReadonlyMap<number, number>;
  /** The step that shows an event: itself, or the start of its finished call. */
  readonly shownAt: (seq: number) => number;
}

/**
 * Places every event in file order. While the clock was behind, times say
 * nothing about place, so those events are spread evenly until it caught up.
 * If it never did, they keep their recorded distances from the step back.
 */
function placeInTime(run: Run): Map<number, number> {
  const { marks } = run;
  const indexes = new Map(marks.map((mark, index) => [mark.seq, index]));
  const recorded = marks.map(mark => Date.parse(mark.at));
  const placed = [...recorded];
  for (const gap of run.gaps) {
    const from = gap.kind === 'clock_moved_back' ? indexes.get(gap.from_seq!) : undefined;
    const to = indexes.get(gap.to_seq ?? -1);
    if (from === undefined || to === undefined || to <= from) continue;
    const start = Math.max(recorded[from]!, from ? placed[from - 1]! : -Infinity);
    const caughtUp = recorded[to]! >= start;
    for (let i = from + 1; i <= to; i += 1) {
      placed[i] = caughtUp
        ? start + ((recorded[to]! - start) * (i - from)) / (to - from)
        : start + Math.max(recorded[i]! - recorded[from + 1]!, 0);
    }
  }
  const times = new Map<number, number>();
  let latest = -Infinity;
  marks.forEach((mark, index) => {
    latest = Math.max(latest, placed[index]!);
    times.set(mark.seq, latest);
  });
  return times;
}

export function readSteps(run: Run): RunSteps {
  const agents = new Map(run.lanes.map(lane => [lane.lane, lane.label]));
  const attempts = new Map(run.attempts.map(attempt => [attempt.start_seq, attempt]));
  const drawnWithStart = new Map(run.attempts.flatMap(a => (a.state === 'finished' && a.end_seq !== null ? [[a.end_seq, a.start_seq] as const] : [])));
  const shownAt = (seq: number) => drawnWithStart.get(seq) ?? seq;
  const decisions = new Map(run.decisions.map(decision => [decision.seq, decision]));
  const missing = new Map<number, string[]>();
  for (const gap of run.gaps) {
    if (gap.from_seq === null) continue;
    const seq = shownAt(gap.from_seq);
    missing.set(seq, [...(missing.get(seq) ?? []), GAPS_AT_A_STEP[gap.kind] ?? gap.kind]);
  }
  const times = placeInTime(run);
  const steps = run.marks.filter(mark => !drawnWithStart.has(mark.seq)).map((mark): Step => {
    const attempt = attempts.get(mark.seq);
    const state = mark.kind === 'tool_started' && mark.state ? STATES[mark.state] : '';
    const took = attempt?.duration_ms != null ? ` after ${duration(attempt.duration_ms)}` : '';
    return {
      seq: mark.seq,
      at: mark.at,
      t: times.get(mark.seq)!,
      endT: mark.end_seq === null ? null : times.get(mark.end_seq) ?? null,
      lane: mark.lane,
      call: mark.call_ref,
      agent: agents.get(mark.lane) ?? mark.lane,
      kind: mark.kind,
      what: KINDS[mark.kind] ?? mark.kind,
      detail: mark.label,
      result: state && `${state}${took}`,
      state: mark.state,
      claimed: mark.basis === 'claimed',
      decision: decisions.get(mark.seq) ?? null,
      missing: (missing.get(mark.seq) ?? []).filter(text => text !== state),
    };
  });
  return { steps, bySeq: new Map(steps.map(step => [step.seq, step])), times, shownAt };
}

/** A step in one line, for the ruler's labels and its reading line. */
export function describe(step: Step, time: string): string {
  return [
    `Step ${step.seq}`, step.what, time, step.agent, step.detail, step.result,
    step.claimed ? 'claimed by the agent' : '', decisionWords(step), ...step.missing,
  ].filter(Boolean).join(', ');
}

/** One line per kind of gap, and where to find those that have a place. */
export function listGaps(gaps: readonly Gap[], shownAt: RunSteps['shownAt']): readonly { readonly kind: string; readonly text: string }[] {
  const kinds = new Map<string, { count: number; places: number[] }>();
  for (const gap of gaps) {
    const entry = kinds.get(gap.kind) ?? { count: 0, places: [] };
    entry.count += gap.count;
    if (gap.from_seq !== null) entry.places.push(shownAt(gap.from_seq));
    kinds.set(gap.kind, entry);
  }
  return [...kinds].map(([kind, { count, places }]) => {
    const shown = places.slice(0, 5).join(', ');
    const more = places.length > 5 ? ` and ${places.length - 5} more` : '';
    const where = places.length ? ` Shown at step ${shown}${more}.` : '';
    return { kind, text: `${GAPS[kind]?.(count) ?? `${kind}: ${count}`}${where}` };
  });
}

const ordinal = (n: number, last: number) => (n === 0 ? 'the first import' : n === last ? 'the latest import' : `import ${n + 1}`);

/** Each moment at which what Aether knew changed. The empty value is now. */
export function moments(arrivals: Run['knowledge']['arrivals']) {
  if (!arrivals.length) return [];
  const last = arrivals.length - 1;
  return [
    { value: '', label: 'Now' },
    ...arrivals.slice(0, -1).map((arrival, n) => ({ value: arrival.at, label: `After ${ordinal(n, last)} (${arrival.events} events)` })).reverse(),
    { value: new Date(Date.parse(arrivals[0]!.at) - 1).toISOString(), label: 'Before the first import' },
  ];
}

const PRODUCTS: Record<string, string> = { claude_code: 'Claude Code', codex: 'Codex' };

export const productName = (product: string) => PRODUCTS[product] ?? product;

// ── The ruler ───────────────────────────────────────────────────────────────

export interface Span { readonly from: number; readonly to: number }

/** Closer than this, times cannot be told apart, because they are recorded in milliseconds. */
export const SMALLEST_SPAN = 100;
export const MOST_DRAWN = 400;
const CLOSEST = 28;
const EDGE = 15;

/** The span with some room on both sides, so no mark sits on the edge. */
export function padded(from: number, to: number): Span {
  const room = Math.max((to - from) * 0.03, SMALLEST_SPAN / 2);
  return { from: from - room, to: to + room };
}

export interface Item { readonly steps: readonly Step[]; readonly lane: string; readonly x: number }

const placeIn = (span: Span, width: number) => (t: number) => ((t - span.from) / (span.to - span.from)) * width;

/** Steps in view, with those too close to tell apart grouped. Never more than `MOST_DRAWN` items. */
export function layOut(steps: readonly Step[], span: Span, width: number): readonly Item[] {
  const place = placeIn(span, width);
  const visible = steps.filter(step => step.t >= span.from && step.t <= span.to);
  for (let closest = CLOSEST; ; closest *= 2) {
    const open = new Map<string, { steps: Step[]; start: number }>();
    const groups: { steps: Step[]; start: number }[] = [];
    for (const step of visible) {
      const x = place(step.t);
      const group = open.get(step.lane);
      if (group && x - group.start < closest) {
        group.steps.push(step);
      } else {
        const next = { steps: [step], start: x };
        open.set(step.lane, next);
        groups.push(next);
      }
    }
    if (groups.length <= MOST_DRAWN || closest > width) {
      return groups.map(group => ({
        steps: group.steps,
        lane: group.steps[0]!.lane,
        // Where its first step is, so items never overlap. Kept whole at both edges.
        x: Math.min(Math.max(group.start, EDGE), width - EDGE),
      }));
    }
  }
}

export interface Bar { readonly seq: number; readonly lane: string; readonly failed: boolean; readonly x1: number; readonly x2: number }

/** How long each call took, where that is wide enough to see. */
export function layOutBars(steps: readonly Step[], span: Span, width: number): readonly Bar[] {
  const place = placeIn(span, width);
  const taken = new Set<string>();
  const bars: Bar[] = [];
  for (const step of steps) {
    if (step.endT === null || step.endT < span.from || step.t > span.to) continue;
    const x1 = Math.max(place(step.t), 0);
    const x2 = Math.min(place(step.endT), width);
    const cell = `${step.lane}:${Math.round(x1 / 4)}:${Math.round(x2 / 4)}`;
    if (x2 - x1 < 6 || taken.has(cell)) continue;
    taken.add(cell);
    bars.push({ seq: step.seq, lane: step.lane, failed: step.state === 'failed', x1, x2 });
  }
  return bars;
}

const SECOND = 1000;
const MINUTE = 60 * SECOND;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const TICK_STEPS = [
  10, 20, 50, 100, 200, 500, SECOND, 2 * SECOND, 5 * SECOND, 10 * SECOND, 30 * SECOND,
  MINUTE, 2 * MINUTE, 5 * MINUTE, 10 * MINUTE, 30 * MINUTE, HOUR, 2 * HOUR, 6 * HOUR, 12 * HOUR, DAY,
];

function elapsed(ms: number): string {
  if (ms === 0) return 'Start';
  const parts = ([[DAY, 'd'], [HOUR, 'h'], [MINUTE, 'min']] as const).flatMap(([size, unit]) => {
    const count = Math.floor(ms / size);
    ms -= count * size;
    return count ? [`${count} ${unit}`] : [];
  });
  if (ms) parts.push(`${ms / SECOND} s`);
  return `+${parts.join(' ')}`;
}

/** Time since the run started, at even steps. */
export function ticks(start: number, span: Span, width: number): readonly { readonly x: number; readonly label: string }[] {
  const place = placeIn(span, width);
  const least = ((span.to - span.from) * 110) / width;
  const step = TICK_STEPS.find(size => size >= least) ?? Math.ceil(least / DAY) * DAY;
  const found = [];
  for (let t = Math.max(Math.ceil((span.from - start) / step), 0) * step; start + t <= span.to; t += step) {
    const x = place(start + t);
    if (x >= 20 && x <= width - 36) found.push({ x, label: elapsed(t) });
  }
  return found;
}

export interface Break { readonly kind: string; readonly lane: string | null; readonly x1: number; readonly x2: number }

/** Gaps with a place, in view. `lane` is null for one that affects every agent. */
export function layOutBreaks(run: Run, read: RunSteps, span: Span, width: number): readonly Break[] {
  const place = placeIn(span, width);
  const lanes = new Map(run.marks.map(mark => [mark.seq, mark.lane]));
  const taken = new Set<string>();
  const breaks: Break[] = [];
  for (const gap of run.gaps) {
    const from = gap.from_seq === null ? undefined : read.times.get(gap.from_seq);
    if (from === undefined) continue;
    const to = read.times.get(gap.to_seq ?? gap.from_seq!) ?? from;
    if (to < span.from || from > span.to) continue;
    const lane = ONE_LANE.has(gap.kind) ? lanes.get(gap.from_seq!) ?? null : null;
    const x1 = Math.max(place(from), 0);
    const cell = `${gap.kind}:${lane}:${Math.floor(x1 / CLOSEST)}`;
    if (taken.has(cell)) continue;      // it would be drawn on top of one already there
    taken.add(cell);
    breaks.push({ kind: gap.kind, lane, x1, x2: Math.min(Math.max(place(to), x1 + 16), width) });
  }
  return breaks;
}
