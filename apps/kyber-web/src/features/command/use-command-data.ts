import { useState } from 'react';
import { useQuery } from '@aether/ui';
import type { CHARStatus, Controller, ControllerDisplayMode, ControllerObjective, HealthStatus } from '@kyber/types';
import { api } from '@kyber/lib/api/endpoints';

type AgentStatus = Awaited<ReturnType<typeof api.agent.status>>;
type Objectives = Awaited<ReturnType<typeof api.agent.objectives>>['objectives'];

const NEEDS_SOMEONE = new Set(['blocked', 'failed']);
export const needsSomeone = (objective: ControllerObjective) => NEEDS_SOMEONE.has(objective.status);

/** `stale` is the server's word for a worker that has stopped reporting. */
function toHealth(status: string): HealthStatus {
  if (status === 'healthy' || status === 'degraded' || status === 'unhealthy') return { status };
  if (status === 'stale') return { status: 'unhealthy', message: 'stale' };
  return { status: 'unknown' };
}

function toController(c: AgentStatus['controllers'][number]): Controller {
  return {
    name: c.controller as Controller['name'],
    health: toHealth(c.status),
    queueDepth: c.queue_depth,
    workerCount: c.worker_count,
    // With no worker the server dates the row "now", which is not a report.
    lastActivity: c.worker_count > 0 ? c.updated_at ?? undefined : undefined,
  };
}

function toObjective(o: Objectives[number]): ControllerObjective {
  return { id: o.objective_id, title: o.goal, type: o.type, status: o.status, priority: o.priority };
}

function toCHARStatus(stopped: boolean, controllers: readonly Controller[], objectives: readonly ControllerObjective[]): CHARStatus {
  const reporting = controllers.filter(c => c.workerCount > 0);
  const failing = reporting.filter(c => c.health.status !== 'healthy');
  const waiting = objectives.filter(needsSomeone);
  return {
    overallDirective: stopped ? 'Agents are stopped' : 'Agents may run',
    activePriorities: objectives.filter(o => o.status === 'active').slice(0, 5).map(o => o.title),
    escalations: waiting.slice(0, 5).map(o => `${o.title} (${o.status})`),
    briefSummary: `${reporting.length} of ${controllers.length} controllers have workers reporting`,
    coordinationState: stopped ? 'critical' : failing.length > 0 || waiting.length > 0 ? 'elevated' : reporting.length === 0 ? 'unknown' : 'nominal',
  };
}

export function useCommandData() {
  const [displayMode, setDisplayMode] = useState<ControllerDisplayMode>('functional');
  const { data, error } = useQuery({
    key: 'command:overview',
    fetcher: async () => {
      const [status, listed] = await Promise.all([api.agent.status(), api.agent.objectives()]);
      const controllers = status.controllers.map(toController);
      const objectives = listed.objectives.map(toObjective);
      return { controllers, objectives, charStatus: toCHARStatus(status.kill_switch, controllers, objectives) };
    },
  });

  return {
    controllers: data?.controllers ?? [],
    objectives: data?.objectives ?? [],
    charStatus: data?.charStatus ?? null,
    displayMode,
    setDisplayMode,
    isLoading: data === null && error === null,
    error,
  };
}
