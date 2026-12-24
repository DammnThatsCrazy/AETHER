import type { HealthStatus } from './common';

/** `CONTROLLERS` in services/api/actions/agent/runtime_repository.py. */
export type ControllerName =
  | 'governance'
  | 'nous'
  | 'intake'
  | 'discovery'
  | 'enrichment'
  | 'verification'
  | 'commit'
  | 'recovery'
  | 'kinesis'
  | 'catalyst'
  | 'cycle';

export type ControllerDisplayMode = 'functional' | 'named' | 'expressive';

const FUNCTIONAL_NAMES: Record<ControllerName, string> = {
  governance: 'Policy & Governance',
  nous: 'Top Orchestrator',
  intake: 'Signal Intake',
  discovery: 'Discovery',
  enrichment: 'Enrichment',
  verification: 'Evidence Verification',
  commit: 'Action Commit',
  recovery: 'Recovery & Rollback',
  kinesis: 'Continuity & Briefing',
  catalyst: 'Schedule & Catalysts',
  cycle: 'Continuation Runtime',
};

const EXPRESSIVE_NAMES: Record<ControllerName, string> = {
  governance: 'The Arbiter',
  nous: 'CHAR — The Red Comet',
  intake: 'The Gatekeeper',
  discovery: 'The Scout',
  enrichment: 'The Scholar',
  verification: 'The Auditor',
  commit: 'The Executor',
  recovery: 'The Restorer',
  kinesis: 'The Chronicler',
  catalyst: 'The Clockmaker',
  cycle: 'The Wheel',
};

/** A controller this build has not heard of still shows, under its own name. */
export function controllerLabel(name: ControllerName, mode: ControllerDisplayMode): string {
  const known = mode === 'functional' ? FUNCTIONAL_NAMES[name] : mode === 'expressive' ? EXPRESSIVE_NAMES[name] : undefined;
  return known ?? name.toUpperCase();
}

export interface Controller {
  readonly name: ControllerName;
  readonly health: HealthStatus;
  readonly queueDepth: number;
  readonly workerCount: number;
  /** Absent until a worker of this controller has reported. */
  readonly lastActivity?: string | undefined;
}

export interface ControllerObjective {
  readonly id: string;
  readonly title: string;
  readonly type: string;
  /** `OBJECTIVE_STATUSES` in services/api/actions/agent/runtime_repository.py. */
  readonly status: string;
  readonly priority: number;
}

export interface CHARStatus {
  readonly overallDirective: string;
  readonly activePriorities: readonly string[];
  readonly escalations: readonly string[];
  readonly briefSummary: string;
  readonly coordinationState: 'nominal' | 'elevated' | 'critical' | 'unknown';
}
