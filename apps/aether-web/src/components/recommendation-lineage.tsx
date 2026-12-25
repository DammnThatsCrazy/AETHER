import { InlineNotice, Spinner, TonePill } from '@aether-app/components/ae-ui';
import type { Tone } from '@aether-app/components/ae-ui';
import { useRecommendationLineage } from '@aether-app/features/intelligence';
import { LINEAGE_LAYERS } from '@aether-app/features/intelligence/lineage-types';
import type { LineageIssue, LineageLayer, LineageStage, RecommendationLineage } from '@aether-app/features/intelligence/lineage-types';

const LAYER_LABELS: Record<LineageLayer, string> = {
  observed_fact: 'Observed facts',
  resolved_context: 'Resolved context',
  geographic_context: 'Geographic context',
  economic_outcome: 'Economic outcomes',
  behavioral_inference: 'Behavioral inferences',
  recommendation: 'Recommendation',
  authorized_action: 'Authorized action',
  measured_outcome: 'Measured outcomes',
};

const CLAIM_TONES: Record<string, Tone> = {
  observed: 'sage',
  resolved: 'blue',
  inferred: 'amber',
  recommended: 'solar',
  authorized: 'sage',
  executed: 'sage',
  measured: 'blue',
  failed: 'ember',
  rejected: 'ember',
};

/** Plain wording for each integrity code; an unknown code is shown as sent. */
const ISSUE_LABELS: Record<string, string> = {
  recommendation_without_observed_evidence: 'The recommendation rests only on inferences: no observed evidence.',
  evidence_after_recommendation: 'Evidence is dated after the recommendation it supports.',
  decision_before_recommendation: 'A decision is dated before the recommendation.',
  action_without_approved_decision: 'An action has no approved decision behind it.',
  action_before_decision: 'An action is dated before its decision.',
  outcome_on_unexecuted_action: 'An outcome was measured on an action that never ran.',
  outcome_window_before_action: 'An outcome was measured before its action ran.',
  outcome_without_known_action: 'An outcome names an action that is not in this loop.',
  outcome_action_unresolved: 'An outcome names an action this partial read did not reach.',
  outcome_action_run_unresolved: 'Whether the action ran is not known: this read did not reach all its dispatches.',
  stale_evidence: 'The evidence was stale when the recommendation was made.',
};

const TRUNCATION_LABELS: Record<string, string> = {
  decisions: 'decisions',
  actions: 'actions',
  dispatches: 'dispatches',
  outcomes: 'outcomes',
  event_context: 'cited events',
};

function when(value: string | null | undefined): string | null {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
}

function StageRow({ stage, issues }: { readonly stage: LineageStage; readonly issues: readonly LineageIssue[] }) {
  const at = when(stage.at);
  const flagged = issues.some((issue) => issue.severity === 'violation');
  return (
    <li
      className="rounded border p-2 text-xs"
      style={{ borderColor: flagged ? 'var(--ae-ember)' : 'var(--ae-edge-soft)' }}
      data-testid={`lineage-stage-${stage.stage_id}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <TonePill tone={CLAIM_TONES[stage.claim] ?? 'mute'}>{stage.claim}</TonePill>
        <span className="text-text-primary">{stage.summary || stage.record_type.replace(/_/g, ' ')}</span>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 text-text-muted">
        <span>{stage.record_type.replace(/_/g, ' ')}</span>
        {at ? <span>{at}</span> : null}
        {stage.derived_from.length > 0 ? (
          <span>from {stage.derived_from.length} {stage.derived_from.length === 1 ? 'stage' : 'stages'}</span>
        ) : null}
      </div>
      {issues.map((issue) => (
        <p key={issue.code} className="mt-1" style={{ color: issue.severity === 'violation' ? 'var(--ae-ember)' : 'var(--ae-amber)' }}>
          {ISSUE_LABELS[issue.code] ?? issue.code}
        </p>
      ))}
    </li>
  );
}

/** One recommendation's loop, layer by layer. */
export function LineageView({ lineage }: { readonly lineage: RecommendationLineage }) {
  const issuesByStage = new Map<string, LineageIssue[]>();
  for (const issue of lineage.integrity) {
    issuesByStage.set(issue.stage_id, [...(issuesByStage.get(issue.stage_id) ?? []), issue]);
  }
  const violations = lineage.integrity.filter((issue) => issue.severity === 'violation').length;
  const cut = Object.entries(lineage.completeness.truncated).filter(([, truncated]) => truncated).map(([name]) => TRUNCATION_LABELS[name] ?? name);

  return (
    <div className="space-y-3" data-testid="recommendation-lineage">
      <div className="flex flex-wrap items-center gap-2">
        <TonePill tone={lineage.summary.consistent ? 'sage' : 'ember'}>
          {lineage.summary.consistent ? 'In order' : `${violations} order ${violations === 1 ? 'break' : 'breaks'}`}
        </TonePill>
        <TonePill tone={lineage.summary.measured ? 'blue' : 'mute'}>
          {lineage.summary.measured ? 'Outcome measured' : 'No outcome measured yet'}
        </TonePill>
      </div>
      {cut.length > 0 ? (
        <InlineNotice tone="amber">Partial lineage: only the first records of {cut.join(', ')} were read.</InlineNotice>
      ) : null}
      {LINEAGE_LAYERS.map((layer) => {
        const stages = lineage.stages.filter((stage) => stage.layer === layer);
        return (
          <section key={layer} data-testid={`lineage-layer-${layer}`}>
            <h4 className="text-xs font-medium uppercase tracking-wide text-text-secondary">{LAYER_LABELS[layer]}</h4>
            {stages.length === 0 ? (
              <p className="mt-1 text-xs text-text-muted">Nothing recorded in this layer.</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {stages.map((stage) => (
                  <StageRow key={stage.stage_id} stage={stage} issues={issuesByStage.get(stage.stage_id) ?? []} />
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}

/** Reads and shows the lineage for one recommendation. */
export function RecommendationLineagePanel({ recommendationId }: { readonly recommendationId: string }) {
  const lineage = useRecommendationLineage(recommendationId);
  if (lineage.isLoading) {
    return (
      <div className="flex items-center gap-2 text-xs text-text-secondary" role="status">
        <Spinner size={14} />
        Loading lineage…
      </div>
    );
  }
  if (lineage.error || !lineage.data) {
    return <p className="text-xs text-danger">Lineage unavailable.</p>;
  }
  return <LineageView lineage={lineage.data} />;
}
