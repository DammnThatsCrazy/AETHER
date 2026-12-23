import type { City, Task } from './api';

export const HOUR = 3_600_000;

/** How a task looks at one moment. Each started task has exactly one look. */
export const LOOKS = ['succeeded', 'reopened', 'failed', 'no_result'] as const;
export type Look = (typeof LOOKS)[number];

export interface Mark {
  readonly task: Task;
  readonly look: Look;
  readonly from: number;
  /** Where the task ended, or the moment itself while no end is known. */
  readonly to: number;
}

const happened = (at: string | null, moment: number) => at !== null && Date.parse(at) <= moment;

/** The tasks that had started by `moment`, as they stood then. Dragging and playing both draw this. */
export function marksAt(tasks: readonly Task[], moment: number): Mark[] {
  return tasks.filter(task => happened(task.started_at, moment)).map(task => {
    const ended = happened(task.ended_at, moment);
    const look = !ended ? 'no_result' : happened(task.reopened_at, moment) ? 'reopened' : task.state;
    return { task, look, from: Date.parse(task.started_at), to: ended ? Date.parse(task.ended_at!) : moment };
  });
}

export interface Row extends Readonly<Record<Look, number>> {
  readonly name: string;
  readonly started: number;
}

/** One row for each agent, then their sum. */
export function countsAt(agents: readonly string[], marks: readonly Mark[]): Row[] {
  const row = (name: string, own: readonly Mark[]): Row => {
    const count = (look: Look) => own.filter(mark => mark.look === look).length;
    return { name, started: own.length, succeeded: count('succeeded'), reopened: count('reopened'), failed: count('failed'), no_result: count('no_result') };
  };
  return [...agents.map(agent => row(agent, marks.filter(mark => mark.task.agent === agent))), row('All agents', marks)];
}

export const hoursIn = ({ start, end }: City['window']) => (Date.parse(end) - Date.parse(start)) / HOUR;
