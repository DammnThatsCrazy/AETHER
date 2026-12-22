/**
 * Work evidence in Agent 360 and run evidence (WO-17): the agent's attempts on
 * payment-exception cases and the case tool's verdicts. Artifacts show as
 * digests; the full packet opens on the Case Evidence page. Shown only when
 * ``work_evidence_enabled`` is on; a tally is what reviewers said, never a
 * score Aether made up.
 */

import { Link } from 'react-router-dom';
import {
  Badge, Card, CardContent, CardHeader, CardTitle, ErrorState, LoadingState,
} from '@aether/ui';
import { useAgentWorkAttempts, useRunWorkAttempts, useWorkEvidenceEnabled, type AttemptView } from './use-work-evidence';

function AttemptList({ view }: { view: AttemptView }) {
  if (view.state !== 'available') {
    return <p className="text-sm text-text-secondary">{view.reason ?? `Work evidence is ${view.state}.`}</p>;
  }
  return (
    <div className="space-y-2">
      {view.tally && (
        <p className="text-xs text-text-secondary">
          Reviewer verdicts: {Object.entries(view.tally).map(([k, n]) => `${k.replace(/_/g, ' ')} ${n}`).join(' · ')}
          {view.acceptedShare != null && ` — ${Math.round(view.acceptedShare * 100)}% accepted of reviewed`}
          {view.truncated && ' (newest 200 shown)'}
        </p>
      )}
      <ul className="space-y-1 text-sm" aria-label="Recorded attempts">
        {view.attempts.map((a) => (
          <li key={a.attemptId} className="flex flex-wrap items-center gap-2">
            <Link className="underline" to={`/work-evidence?case=${encodeURIComponent(a.caseId)}`}>{a.caseId}</Link>
            <Badge size="sm">{a.state ?? 'unknown'}</Badge>
            <Badge size="sm">{a.verdict ? `${a.verdict.verdict} (${a.verdict.source ?? 'source unknown'})` : 'unreviewed'}</Badge>
            <span className="text-xs text-text-secondary">{a.startedAt ?? ''} · {a.actions ?? 0} actions</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

type AttemptQuery = ReturnType<typeof useAgentWorkAttempts>;

function Body({ query }: { query: AttemptQuery }) {
  if (query.isLoading && !query.data) return <LoadingState lines={2} />;
  if (query.error) return <ErrorState title="Work evidence is unavailable" message={query.error} onRetry={query.refetch} />;
  return query.data ? <AttemptList view={query.data} /> : null;
}

export function AgentWorkEvidencePanel({ agentRef }: { agentRef: string }) {
  const enabled = useWorkEvidenceEnabled();
  const query = useAgentWorkAttempts(agentRef);
  if (!enabled) return null;
  return (
    <Card>
      <CardHeader><CardTitle>Work evidence</CardTitle></CardHeader>
      <CardContent><Body query={query} /></CardContent>
    </Card>
  );
}

export function RunWorkEvidence({ runId }: { runId: string }) {
  const enabled = useWorkEvidenceEnabled();
  const query = useRunWorkAttempts(runId);
  if (!enabled) return null;
  return (
    <section aria-label="Work evidence for this run" className="space-y-2">
      <h3 className="text-sm font-medium text-text-primary">Work evidence for this run</h3>
      <Body query={query} />
    </section>
  );
}
