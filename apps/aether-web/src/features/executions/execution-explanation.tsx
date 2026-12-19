import { Badge, Card, CardContent, CardHeader, CardTitle } from '@aether/ui';
import type { ReactNode } from 'react';
import type { ExecutionExplanation, ExplainAttempt } from './use-execution-explain';

function Section({ title, testId, children }: { title: string; testId?: string; children: ReactNode }) {
  return (
    <Card data-testid={testId}>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="space-y-2 text-sm">{children}</CardContent>
    </Card>
  );
}

function Graded({ label, value, grade }: { label: string; value: ReactNode; grade: string | undefined }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-muted-foreground">{label}</span>
      <span>{value ?? '—'}</span>
      <Badge size="sm">{grade ?? 'unavailable'}</Badge>
    </div>
  );
}

function Attempt({ attempt, index }: { attempt: ExplainAttempt; index: number }) {
  const g = attempt.grades;
  const cost = attempt.cost !== null ? `${attempt.cost} ${attempt.currency ?? ''}`.trim() : null;
  return (
    <li data-testid="explain-attempt" className="rounded border p-3 space-y-1">
      <div className="font-medium">
        Attempt {index + 1}: <span>{attempt.invocation_id}</span>
        {attempt.client_report !== 'none' ? <Badge size="sm">client report {attempt.client_report}</Badge> : null}
      </div>
      <Graded label="Requested model" value={attempt.requested_model} grade={g.requested_model} />
      <Graded label="Served model" value={[attempt.provider, attempt.model].filter(Boolean).join(' / ') || null} grade={g.model} />
      <Graded label="Version" value={attempt.model_version} grade={g.model_version} />
      <Graded label="Ran on" value={attempt.compute_site} grade={g.compute_site} />
      <Graded label="Status" value={attempt.status} grade={g.status} />
      {attempt.routing_reason ? <Graded label="Routing" value={attempt.routing_reason} grade={g.routing_reason} /> : null}
      <Graded label="Cost" value={cost} grade={g.cost} />
    </li>
  );
}

function total(data: ExecutionExplanation): string {
  if (data.cost_total) return `${data.cost_total.amount} ${data.cost_total.currency}`;
  const known = Object.entries(data.known_cost_by_currency).map(([c, v]) => `${v} ${c}`).join(', ');
  const label = data.total_state === 'partial' ? 'Partial: not every attempt has a recorded cost'
    : data.total_state === 'mixed_currency' ? 'Not totalled: attempts are in more than one currency'
      : data.total_state === 'unavailable' ? 'Unavailable: model-call records could not be read'
        : 'No model calls recorded';
  return known ? `${label}. ${known} known.` : `${label}.`;
}

export function ExecutionExplanationView({ data }: { data: ExecutionExplanation }) {
  const { agent } = data;
  return (
    <div className="space-y-4">
      <Section title="Action">
        <Graded label="Action" value={data.action.action_id} grade={data.action.grade} />
        <Graded label="Run" value={data.action.workflow_run_id ?? null} grade={data.action.grade} />
        <Graded label="Status" value={data.action.status ?? null} grade={data.action.grade} />
      </Section>
      <Section title="Agent">
        <Graded label="Agent" value={agent.agent_id} grade={agent.agent_id ? 'observed' : 'unavailable'} />
        {agent.instances.length ? <div>Instances: {agent.instances.join(', ')}</div> : null}
        <Graded label="Creator" value={agent.creator.id} grade={agent.creator.grade} />
        <Graded label="Owner" value={agent.owner.id} grade={agent.owner.grade} />
        <Graded label="Operator" value={agent.operator.id} grade={agent.operator.grade} />
        <Graded label="Parent" value={agent.parent.id} grade={agent.parent.grade} />
        <Graded label="Grant" value={data.grant.delegation_id ? `${data.grant.delegation_id} (${data.grant.state})` : null} grade={data.grant.grade} />
      </Section>
      <Section title="Attempts">
        {data.attempts.length ? (
          <ol className="space-y-2">{data.attempts.map((a, i) => <Attempt key={a.invocation_id} attempt={a} index={i} />)}</ol>
        ) : <p>No model calls are recorded for this action.</p>}
        <p data-testid="explain-total"><strong>Total:</strong> {total(data)}</p>
      </Section>
      <Section title="Gaps" testId="explain-gaps">
        {data.gaps.length ? (
          <ul className="list-disc pl-5">
            {data.gaps.map((gap, i) => (
              <li key={i}>
                {gap.code}
                {Object.entries(gap).filter(([k]) => k !== 'code').map(([k, v]) => ` · ${k}: ${Array.isArray(v) ? v.join(', ') : String(v)}`).join('')}
              </li>
            ))}
          </ul>
        ) : <p>None.</p>}
        <p className="text-muted-foreground">Read at {data.snapshot.read_at}</p>
      </Section>
    </div>
  );
}
