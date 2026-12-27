import {
  Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState,
} from '@aether/ui';
import { Link } from 'react-router-dom';
import { patternsOf, useChoice360Enabled } from '../agent-patterns';
import { pageOf } from '../choice-360/api';
import { useState } from 'react';
import { decideContinuity, useAgentBehavior } from './use-agent360';

type ValueRecord = Record<string, unknown>;

function asRecord(value: unknown): ValueRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as ValueRecord : {};
}

function asList(value: unknown): ValueRecord[] {
  return Array.isArray(value) ? value.map(asRecord) : [];
}

function rate(value: unknown): string {
  const env = asRecord(value);
  if (env.value === null || env.value === undefined) {
    return env.n ? `Not enough evidence (n=${String(env.n)})` : 'Not measured';
  }
  const interval = Array.isArray(env.interval) ? ` (95% interval ${env.interval.join('–')}, n=${String(env.n)})` : '';
  return `${Math.round(Number(env.value) * 100)}%${interval}`;
}

function runOf(decision: ValueRecord): string | null {
  const run = asRecord(decision.scope).run_id;
  return typeof run === 'string' ? run : null;
}

const words = (value: unknown) => String(value).replace(/_/g, ' ');

/** One sentence for a human change to a decision: what is linked, open or in conflict. */
function overrideSentence(override: ValueRecord): string {
  const kind = override.override_kind && override.override_kind !== 'unspecified' ? ` (${words(override.override_kind)})` : '';
  const outcome = override.outcome_state === 'linked' ? `Outcome: ${words(override.outcome_after)}.`
    : override.outcome_state === 'ambiguous' ? 'Reported outcomes disagree.' : 'Outcome unconfirmed.';
  return `A person changed this decision${kind}. ${outcome}`;
}

function ContinuityReview({ agent, identity, refresh }: { agent: string; identity: ValueRecord; refresh: () => void }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const rows = [...asList(identity.queued_reviews), ...asList(identity.continuity_decisions)];
  if (!rows.length) return null;

  async function decide(id: string, decision: 'confirm' | 'reject') {
    setFailed(false);
    setBusy(true);
    try {
      await decideContinuity(agent, id, decision);
      await refresh();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="space-y-2 text-xs">
      <h4 className="font-medium">Agent continuity</h4>
      <p>A review records whether deployments report the same agent. To resolve identity, open each deployment and verify its canonical Agent binding.</p>
      {rows.map(row => {
        const id = String(row.id ?? row.review_id);
        const deployments = Array.isArray(row.deployment_ids) ? row.deployment_ids.map(String) : [];
        return (
          <div key={id} className="space-y-2 border-t border-border-default py-2">
            <p>{String(row.claim ?? 'Do these deployments report the same agent?')}</p>
            {typeof row.binding_resolution === 'string' && (
              <p>Canonical binding · {row.binding_resolution.replace(/_/g, ' ')}</p>
            )}
            {deployments.map(deployment => (
              <Link className="block underline" key={deployment} to={`/deployments/${encodeURIComponent(deployment)}`}>{deployment}</Link>
            ))}
            {row.scope_complete !== true && <p>Deployment evidence incomplete</p>}
            {row.status === 'open' && row.scope_complete === true && deployments.length > 1 && (
              <div className="flex gap-4">
                <button type="button" disabled={busy} onClick={() => void decide(id, 'confirm')}>Same agent</button>
                <button type="button" disabled={busy} onClick={() => void decide(id, 'reject')}>Distinct agents</button>
              </div>
            )}
          </div>
        );
      })}
      {failed && <p role="alert">Could not verify this decision. <button onClick={refresh}>Reload reviews</button></p>}
    </section>
  );
}

const STATE_VARIANT = { available: 'success', partial: 'warning', unavailable: 'default' } as const;

/** Agent360 behavior: what the agent usually does, the evidence, and what Aether cannot see. */
export function AgentBehaviorPanel({ agentRef }: { agentRef: string }) {
  const query = useAgentBehavior(agentRef);
  const choices = useChoice360Enabled();
  const model = query.data;
  const sections = model?.sections ?? null;
  const behavior = asRecord(sections?.behavior?.data);
  const usual = asRecord(behavior.what_it_usually_does);
  const features = asRecord(behavior.features);
  const decisions = asList(sections?.decisions?.data);
  const observability = asRecord(sections?.observability?.data);
  const blind = Array.isArray(observability.what_aether_cannot_see) ? observability.what_aether_cannot_see as string[] : [];
  const state = sections?.behavior?.state ?? 'unavailable';

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Behavior</CardTitle>
          {model && <Badge variant={STATE_VARIANT[state]}>{state}</Badge>}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-xs text-text-secondary">
          Rebuilt from the agent&apos;s reported activity. Agent references are reported by their deployments;
          rates are shown only with enough evidence, and preferences only where alternatives were observed.
        </p>
        {query.isLoading && !model && <LoadingState lines={4} />}
        {query.error && <ErrorState title="Behavior unavailable" message={query.error} onRetry={query.refetch} />}
        {model && !sections && model.source_status === 'ambiguous_runtime_binding' && (
          <EmptyState title="Several runtimes report as this agent" description="Their behavior is not merged or guessed. Open one runtime reference to see its behavior." />
        )}
        {model && !sections && model.source_status !== 'ambiguous_runtime_binding' && (
          <EmptyState title="Behavior could not be read" description="The behavior source was unavailable for this request." />
        )}
        {sections && model && <ContinuityReview key={model.agent_ref} agent={model.agent_ref}
          identity={asRecord(sections.identity?.data)} refresh={query.refetch} />}
        {sections && state === 'unavailable' && (
          <EmptyState title="No behavior observed yet" description={sections.behavior?.reason ?? 'No facts for this agent.'} />
        )}
        {sections && state !== 'unavailable' && (
          <>
            {model?.source_truncated && (
              <p role="alert" className="text-xs text-warning">Only the most recent 1,000 facts were read; older behavior is not included.</p>
            )}
            <dl className="grid gap-2 text-xs sm:grid-cols-2">
              <div><dt className="text-text-secondary">Usual outcome</dt><dd className="text-text-primary">{String(usual.usual_disposition ?? 'Not determined')}</dd></div>
              <div><dt className="text-text-secondary">Tool success</dt><dd className="text-text-primary">{rate(features.tool_success_rate)}</dd></div>
              <div><dt className="text-text-secondary">Authority denials</dt><dd className="text-text-primary">{rate(features.authority_denial_rate)}</dd></div>
              <div><dt className="text-text-secondary">Failures resolved</dt><dd className="text-text-primary">{rate(features.failure_resolution_rate)}</dd></div>
            </dl>
            <div>
              <h4 className="text-xs font-medium text-text-primary">Most-used tools</h4>
              <ul className="text-xs text-text-secondary">
                {asList(usual.top_tools).map(tool => (
                  <li key={String(tool.tool)}>{String(tool.tool)} — {String(tool.invocations)} calls</li>
                ))}
              </ul>
            </div>
            <div>
              <h4 className="text-xs font-medium text-text-primary">Recent decisions</h4>
              {decisions.length ? (
                <ul className="divide-y divide-border-default text-xs">
                  {decisions.slice(0, 10).map(decision => (
                    // Runs can reuse a local decision id; its first event is unique.
                    <li className="grid gap-1 py-1 sm:grid-cols-3" key={Array.isArray(decision.evidence) ? String(decision.evidence[0]) : String(decision.decision_id)}>
                      <span className="font-mono">
                        {choices
                          ? <Link className="underline hover:no-underline" to={pageOf({ decisionRef: String(decision.decision_id), agent: agentRef, run: runOf(decision) })}>{String(decision.decision_id)}</Link>
                          : <span>{String(decision.decision_id)}</span>}
                        {decisions.some(other => other !== decision && other.decision_id === decision.decision_id) && (
                          <span className="block text-text-secondary">{String(asRecord(decision.scope).run_id ?? 'run not reported')}</span>
                        )}
                      </span>
                      <span>{String(decision.disposition)}</span>
                      <span className="text-text-secondary">{String(decision.status)}</span>
                      {asList(decision.overrides).map(override => (
                        <p className="sm:col-span-3" key={String(override.event_id)}>{overrideSentence(override)}</p>
                      ))}
                    </li>
                  ))}
                </ul>
              ) : <p className="text-xs text-text-secondary">{sections.decisions?.reason ?? 'No decisions reconstructed.'}</p>}
              {choices && decisions.length > 0 && <Link className="text-xs underline hover:no-underline" to={patternsOf('selection', { agent: agentRef })}>How this agent chooses</Link>}
            </div>
          </>
        )}
        {sections && (
          <div>
            <h4 className="text-xs font-medium text-text-primary">What Aether cannot see</h4>
            <p className="text-xs text-text-secondary">{blind.length ? blind.join(', ') : 'Nothing listed.'}</p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
