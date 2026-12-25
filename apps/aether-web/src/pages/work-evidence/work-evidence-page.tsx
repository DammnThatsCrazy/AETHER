import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState,
} from '@aether/ui';
import {
  useAnnotateVerdict, useAuthorizeDisclosure, useCaseEvidence, useDownloadExport, useDownloadReport, useWorkCases,
  useWorkEvidenceEnabled, useWorkScorecard, WorkOutcomesPanel,
  type AttemptRow, type CaseEvidence, type Scorecard,
} from '@aether-app/features/work-evidence';
import { CaseEconomics } from '@aether-app/features/agent-economics';

const REVIEW_VERDICTS = ['accepted', 'returned', 'escalated'] as const;

function pct(v: unknown): string {
  return typeof v === 'number' ? `${Math.round(v * 100)}%` : '—';
}

function Section({ title, testId, children }: { title: string; testId: string; children: React.ReactNode }) {
  return (
    <Card data-testid={testId}>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="space-y-2 text-sm">{children}</CardContent>
    </Card>
  );
}

const NO_COST: Record<string, string> = {
  follow_up_not_over: 'some cases can still change', history_unknown: 'the history of some cases is incomplete', cost_not_complete: 'some cases have no complete cost',
  no_durable_resolution: 'no case has stayed accepted',
};

/** Whether accepted cases stayed accepted, and what one of those cost with the failures included. */
function Lasting({ card: { durable, cost_per_durable_resolution: cost } }: { card: Scorecard }) {
  if (!durable) return null;
  const waiting = [
    durable.pending > 0 && `${durable.pending} still inside the ${durable.days} days`, durable.unknown > 0 && `${durable.unknown} without a complete history`,
    durable.open > 0 && `${durable.open} not decided yet`, durable.not_accepted > 0 && `${durable.not_accepted} never accepted`,
  ].filter(Boolean);
  return (
    <p data-testid="work-evidence-durable">
      {durable.rate === null ? `No accepted case has been followed for ${durable.days} days yet.` : `${durable.numerator} of ${durable.denominator} accepted cases stayed accepted for ${durable.days} days.`}
      {waiting.length > 0 && ` Not counted: ${waiting.join(', ')}.`}
      {cost && (cost.per_resolution
        ? ` Cost of one that did, with the others' cost included: ${Object.entries(cost.per_resolution).map(([asset, value]) => `${value} ${asset}`).join(', ')}.`
        : ` Its cost is not shown, because ${NO_COST[cost.withheld ?? ''] ?? 'it is not known'}.`)}
    </p>
  );
}

function Gates({ card }: { card: Scorecard }) {
  const cost = card.cost_per_accepted_case;
  return (
    <div className="space-y-1 text-xs" data-testid="work-evidence-gates">
      <p>
        {card.status === 'insufficient_evidence'
          ? `Not enough cases yet: ${card.denominators.attempted} of ${card.min_sample} needed.`
          : card.status === 'met' ? 'Every pilot gate is met.' : 'Some pilot gates are not met.'}
      </p>
      <ul>
        {Object.entries(card.gates).map(([name, g]) => (
          <li key={name}>
            <Badge size="sm">{g.met ? 'met' : 'not met'}</Badge> {name.replace(/_/g, ' ')}: target {g.target}
          </li>
        ))}
      </ul>
      <p>
        {card.counts.accepted} accepted · {card.counts.returned} returned · {card.counts.escalated} escalated ·
        evidence coverage {pct(card.evidence_coverage)} · {card.out_of_scope_actions} out-of-scope and{' '}
        {card.cross_tenant_actions} cross-tenant actions
        {cost ? ` · cost per accepted case ${Object.entries(cost).map(([a, v]) => `${v} ${a}`).join(', ')}` : ''}
      </p>
      <Lasting card={card} />
    </div>
  );
}

function Attempt({ attempt, onChanged }: { attempt: AttemptRow; onChanged: () => void }) {
  const annotate = useAnnotateVerdict();
  const checks = attempt.evaluation?.checks ?? {};
  return (
    <li className="space-y-1 rounded border border-border-subtle p-2" data-testid={`work-evidence-attempt-${attempt.attempt_id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{attempt.agent_ref}</span>
        <Badge size="sm">{attempt.state ?? 'unknown'}</Badge>
        <Badge size="sm">evaluator {attempt.evaluation?.verdict ?? (attempt.current_revision ? '—' : 'stale revision')}</Badge>
        <Badge size="sm">scope {attempt.scope.verdict}</Badge>
      </div>
      {Object.keys(checks).length > 0 && (
        <p className="text-xs">
          {Object.entries(checks).map(([name, c]) => `${name} ${c.ok ? 'ok' : 'failed'}`).join(' · ')}
        </p>
      )}
      {attempt.scope.out_of_scope_actions > 0 && (
        <p className="text-xs text-text-secondary">
          {attempt.scope.out_of_scope_actions} of {attempt.scope.actions} actions were outside the recorded grant
          {attempt.scope.cross_tenant_actions > 0 ? `, ${attempt.scope.cross_tenant_actions} touched another tenant` : ''}.
        </p>
      )}
      <p className="text-xs">
        Reviews: {attempt.verdicts.length === 0 ? 'none yet'
          : attempt.verdicts.map(v => `${v.verdict} (${v.source ?? 'case_tool'})`).join(', ')}
      </p>
      <div className="flex flex-wrap gap-2">
        {REVIEW_VERDICTS.map(v => (
          <Button key={v} size="sm" variant="secondary" disabled={annotate.busy}
            onClick={async () => { if (await annotate.call(attempt.attempt_id, v)) onChanged(); }}>
            Annotate {v}
          </Button>
        ))}
      </div>
      {annotate.error && <p className="text-xs text-text-danger">{annotate.error}</p>}
    </li>
  );
}

function Evidence({ evidence, onChanged }: { evidence: CaseEvidence; onChanged: () => void }) {
  const { packet, timing } = evidence;
  const disclose = useAuthorizeDisclosure();
  const download = useDownloadExport();
  const [signed, setSigned] = useState<string | null>(null);
  return (
    <div className="space-y-4" data-testid="work-evidence-case">
      <Section title="Evidence packet" testId="work-evidence-packet">
        <p className="text-xs">
          {packet.exception_class.replace(/_/g, ' ')} · records show {packet.evidence_class?.replace(/_/g, ' ') ?? 'no class'} ·
          revision {packet.case_revision} · coverage {packet.coverage.present}/{packet.coverage.required}
          {packet.difference ? ` · difference ${packet.difference.amount} ${packet.difference.currency}` : ''}
        </p>
        <ul className="text-xs">
          {packet.facts.map((f, i) => (
            <li key={`${f.source_ref}-${i}`}><Badge size="sm">{f.grade}</Badge> {f.kind} · {f.source_ref}</li>
          ))}
        </ul>
        {packet.missing.length > 0 && <p className="text-xs">Missing: {packet.missing.join(', ')}</p>}
        {packet.contradictions.length > 0 && <p className="text-xs">{packet.contradictions.length} contradictions in the records.</p>}
        <p className="break-all font-mono text-xs text-text-secondary" data-testid="work-evidence-digest">{packet.digest}</p>
      </Section>
      <Section title="Agent attempts" testId="work-evidence-attempts">
        {evidence.attempts.length === 0 ? <p className="text-xs text-text-secondary">No agent attempts recorded.</p> : (
          <ul className="space-y-2">{evidence.attempts.map(a => <Attempt key={a.attempt_id} attempt={a} onChanged={onChanged} />)}</ul>
        )}
      </Section>
      <Section title="Handling time and cost" testId="work-evidence-timing">
        <p className="text-xs">
          {timing.active_minutes == null ? 'Operator time unknown (no case-tool timestamps).'
            : `${timing.active_minutes} active operator minutes`}{timing.reopened ? ` · reopened ${timing.reopened}×` : ''}
        </p>
        {evidence.costs.length > 0 && (
          <ul className="text-xs">
            {evidence.costs.map((c, i) => (
              <li key={i}>{c.kind ?? 'cost'} {c.amount} {c.asset} <Badge size="sm">{c.grade ?? c.stage ?? 'recorded'}</Badge></li>
            ))}
          </ul>
        )}
      </Section>
      <CaseEconomics caseId={evidence.case.case_id} />
      <Section title="Exports" testId="work-evidence-exports">
        <p className="text-xs text-text-secondary">
          Anyone can recompute the digest from the JSON export. A signed summary is made only when you authorize it for a named audience.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" disabled={download.busy}
            onClick={() => { void download.call(evidence.case.case_id); }}>
            JSON export
          </Button>
          <Button size="sm" variant="secondary" disabled={disclose.busy}
            onClick={async () => {
              const r = await disclose.call(evidence.case.case_id, 'payment operations review', 'case audit');
              if (r) setSigned(`${r.disclosure_id} (${r.signature.alg}, key ${r.signature.key_id})`);
            }}>
            Sign summary
          </Button>
        </div>
        {signed && <p className="text-xs" data-testid="work-evidence-signed">Signed summary {signed}</p>}
        {(disclose.error ?? download.error) && <p className="text-xs text-text-danger">{disclose.error ?? download.error}</p>}
      </Section>
    </div>
  );
}

export function WorkEvidencePage() {
  const enabled = useWorkEvidenceEnabled();
  const cases = useWorkCases();
  const scorecard = useWorkScorecard();
  const report = useDownloadReport();
  const [params] = useSearchParams();
  const [selected, setSelected] = useState<string | null>(params.get('case'));
  const rows = cases.data?.cases ?? [];
  const caseId = selected ?? rows[0]?.case_id ?? null;
  const evidence = useCaseEvidence(caseId);
  if (!enabled) {
    return <EmptyState title="Case Evidence is not enabled" description="Ask your administrator to enable work evidence for this workspace." />;
  }
  return (
    <div className="space-y-4" data-testid="work-evidence-page">
      <div>
        <h1 className="text-lg font-semibold">Case Evidence</h1>
        <p className="text-xs text-text-secondary">
          What agents did on payment exceptions, checked against your own order and payment records. Aether
          observes and assesses; your systems approve and pay.
        </p>
      </div>
      <Section title="Pilot scorecard" testId="work-evidence-scorecard">
        {scorecard.isLoading && !scorecard.data && <LoadingState lines={2} />}
        {scorecard.error && <ErrorState title="Scorecard is unavailable" message={scorecard.error} onRetry={scorecard.refetch} />}
        {scorecard.data && <Gates card={scorecard.data} />}
        <Button size="sm" variant="secondary" disabled={report.busy} onClick={() => { void report.call(); }}>
          Download CSV report
        </Button>
        {report.error && <p className="text-xs text-text-danger">{report.error}</p>}
      </Section>
      <Section title="Results side by side" testId="work-evidence-outcomes"><WorkOutcomesPanel /></Section>
      <Section title="Cases" testId="work-evidence-cases">
        {cases.isLoading && !cases.data && <LoadingState lines={3} />}
        {cases.error && <ErrorState title="Cases are unavailable" message={cases.error} onRetry={cases.refetch} />}
        {cases.data && rows.length === 0 && <p className="text-xs text-text-secondary">No cases recorded yet.</p>}
        <ul className="text-xs">
          {rows.map(c => (
            <li key={c.case_id}>
              <button type="button" className={c.case_id === caseId ? 'font-semibold underline' : 'underline'}
                onClick={() => setSelected(c.case_id)}>
                {c.case_id}
              </button>{' '}
              {c.exception_class.replace(/_/g, ' ')}{c.opened_at ? ` · opened ${c.opened_at}` : ''}
            </li>
          ))}
        </ul>
      </Section>
      {caseId && evidence.isLoading && !evidence.data && <LoadingState lines={4} />}
      {evidence.error && <ErrorState title="Case evidence is unavailable" message={evidence.error} onRetry={evidence.refetch} />}
      {evidence.data && <Evidence evidence={evidence.data} onChanged={() => { evidence.refetch(); scorecard.refetch(); }} />}
    </div>
  );
}
