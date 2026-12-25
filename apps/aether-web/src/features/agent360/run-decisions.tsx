import { Link } from 'react-router-dom';
import { ErrorState } from '@aether/ui';
import { useChoice360Enabled } from '../agent-patterns';
import { pageOf } from '../choice-360/api';
import { useAgentBehavior } from './use-agent360';

const SHOWN = 20;

type ValueRecord = Record<string, unknown>;
const asRecord = (value: unknown): ValueRecord => (value && typeof value === 'object' && !Array.isArray(value) ? value as ValueRecord : {});

function Decisions({ agentRef, run }: { agentRef: string; run: string }) {
  const { data, error, refetch } = useAgentBehavior(agentRef);
  const section = data?.sections?.decisions;
  const all = Array.isArray(section?.data) ? section.data.map(asRecord) : [];
  const made = all.filter(decision => asRecord(decision.scope).run_id === run);
  return (
    <section aria-label="Decisions in this run" className="space-y-2">
      <h3 className="text-sm font-medium text-text-primary">Decisions in this run</h3>
      {error && <ErrorState title="Decisions unavailable" message={error} onRetry={refetch} />}
      {data && !data.sections && <p className="text-xs text-text-secondary">This agent&apos;s decisions could not be read.</p>}
      {made.length > 0 && (
        <ul className="space-y-1 text-xs">
          {made.slice(0, SHOWN).map((decision, i) => {
            const name = String(decision.decision_id);
            return (
              <li key={`${name}:${i}`} className="flex flex-wrap gap-x-3">
                <Link className="break-all font-mono underline hover:no-underline" to={pageOf({ decisionRef: name, agent: agentRef, run })}>{name}</Link>
                <span className="text-text-secondary">{String(decision.disposition ?? 'unknown').replace(/_/g, ' ')}</span>
              </li>
            );
          })}
        </ul>
      )}
      {made.length > SHOWN && <p className="text-xs text-text-secondary">The first {SHOWN} of {made.length} are shown.</p>}
      {data?.sections && !data.source_truncated && !made.length && <p className="text-xs text-text-secondary">No decision was reported for this run.</p>}
      {data?.source_truncated && <p className="text-xs text-text-secondary">Only this agent&apos;s recent activity was read, so older decisions are not shown.</p>}
    </section>
  );
}

/** Why each choice of one run was made: links into Choice 360, where that is on. */
export function RunDecisions(props: { agentRef: string; run: string }) {
  return useChoice360Enabled() ? <Decisions {...props} /> : null;
}
