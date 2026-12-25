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
      <span className="min-w-0 break-all">{value ?? '—'}</span>
      <Badge size="sm">{grade ?? 'unavailable'}</Badge>
    </div>
  );
}

type Installation = ExecutionExplanation['request_origin']['installation'];

function InstallationLine({ label, value }: { label: string; value: Installation | undefined }) {
  const about = [value?.platform, value?.state].filter(Boolean).join(', ');
  return <Graded label={label} value={value ? `${value.installation_id} (${about})` : null} grade={value?.grade} />;
}

const CLIENT_FIELDS = [
  ['requested_model', 'requested model'], ['provider', 'provider'], ['model', 'model'], ['model_version', 'version'],
  ['compute_site', 'ran on'], ['installation_id', 'device'], ['status', 'status'],
  ['retry_of_invocation_id', 'retry of'], ['estimated_cost', 'estimated cost'], ['currency', 'currency'],
] as const;

function clientSaid(report: NonNullable<ExplainAttempt['client_reported']>): string | null {
  return CLIENT_FIELDS.flatMap(([field, name]) => (report[field] == null ? [] : [`${name}: ${report[field]}`])).join(' · ') || null;
}

/** Only what a listing said; it never states which revision was served. */
function listingSaid(record: ExplainAttempt['model_record']): string | null {
  if (record?.state === 'listed') return `The provider lists it as ${record.listed_model}. The revision it served is not known.`;
  if (record?.state === 'matched') {
    return `Listed that day at revision ${record.revision ?? 'unknown'}, licence ${record.license ?? 'unknown'}.`;
  }
  if (record?.state === 'ambiguous') return 'Several models are listed under this name.';
  if (record?.state === 'removed') return 'No longer listed by its source that day.';
  return null;
}

function fileSaid(file: ExplainAttempt['model_file']): string | null {
  if (file?.state === 'matched') return `${file.external_id} at revision ${file.revision ?? 'unknown'} lists this exact file (${file.file}).`;
  if (file?.state === 'ambiguous') return 'Several listed models hold this exact file.';
  if (file?.state === 'not_listed') return 'No listed model holds this file.';
  if (file?.state === 'unavailable') return 'The listings could not be read.';
  return null;
}

function Attempt({ attempt, index }: { attempt: ExplainAttempt; index: number }) {
  const g = attempt.grades;
  const listing = listingSaid(attempt.model_record);
  const file = fileSaid(attempt.model_file);
  const cost = attempt.cost !== null ? `${attempt.cost} ${attempt.currency ?? ''}`.trim() : null;
  return (
    <li data-testid="explain-attempt" className="rounded border p-3 space-y-1">
      <div className="font-medium">
        Attempt {index + 1}: <span>{attempt.invocation_id}</span>
        {attempt.client_report !== 'none' ? <Badge size="sm">client report {attempt.client_report}</Badge> : null}
      </div>
      <Graded label="Requested model" value={attempt.requested_model} grade={g.requested_model} />
      <Graded label="Served model" value={attempt.model ? [attempt.provider, attempt.model].filter(Boolean).join(' / ') : null} grade={g.model} />
      <Graded label="Version" value={attempt.model_version} grade={g.model_version} />
      {listing ? <p><strong>Model listing:</strong> {listing}</p> : null}
      {attempt.artifact_digest ? (
        <>
          <Graded label="Loaded file" value={attempt.artifact_digest} grade={g.artifact_digest} />
          {attempt.artifact_format || attempt.quantization
            ? <p><strong>File type:</strong> {[attempt.artifact_format, attempt.quantization].filter(Boolean).join(', ')}</p> : null}
          {attempt.adapter_digests?.length ? <p className="break-all"><strong>Adapters:</strong> {attempt.adapter_digests.join(', ')}</p> : null}
          {file ? <p><strong>File listing:</strong> {file}</p> : null}
        </>
      ) : null}
      {attempt.provider_response_id ? <Graded label="Provider's response ID" value={attempt.provider_response_id} grade={g.provider_response_id} /> : null}
      {attempt.wire_protocol ? <Graded label="Interface" value={[attempt.wire_protocol, attempt.endpoint].filter(Boolean).join(' at ')} grade={g.wire_protocol} /> : null}
      {attempt.finish_reason ? <Graded label="Ended because" value={attempt.finish_reason} grade={g.finish_reason} /> : null}
      <Graded label="Ran on" value={attempt.compute_site} grade={g.compute_site} />
      {attempt.executing_installation ? <InstallationLine label="Ran on device" value={attempt.executing_installation} /> : null}
      {attempt.retry_of_invocation_id ? <Graded label="Retry of" value={attempt.retry_of_invocation_id} grade={g.retry_of_invocation_id} /> : null}
      <Graded label="Status" value={attempt.status} grade={g.status} />
      {attempt.routing_reason ? <Graded label="Routing" value={attempt.routing_reason} grade={g.routing_reason} /> : null}
      <Graded label="Cost" value={cost} grade={g.cost} />
      {attempt.client_reported
        ? <Graded label="Client reported" value={clientSaid(attempt.client_reported)} grade={attempt.client_reported.grade} /> : null}
    </li>
  );
}

function total(data: ExecutionExplanation): string {
  if (data.cost_total) return `${data.cost_total.amount} ${data.cost_total.currency}`;
  const known = Object.entries(data.known_cost_by_currency).map(([c, v]) => `${v} ${c}`).join(', ');
  const label = data.total_state === 'partial' ? 'Partial: an attempt or its cost may be missing'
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
      <Section title="Request" testId="explain-origin">
        <Graded label="Requested by" value={data.request_origin.principal_id} grade={data.request_origin.grade} />
        <InstallationLine label="Requested from" value={data.request_origin.installation} />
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
