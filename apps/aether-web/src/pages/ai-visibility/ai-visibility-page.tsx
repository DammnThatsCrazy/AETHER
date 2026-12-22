import { useCallback, useEffect, useState } from 'react';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState,
} from '@aether/ui';
import {
  MANUAL_TRANSITIONS, TERMINAL_RUN_STATES, useAiVisibilityEnabled, useAiVisibilityProbesEnabled, useDraftFix,
  useRunEstimate, useRunProgress, useStartRun, useTransitionFix, useVisibility360,
  type FixRow, type GapRow, type QuestionSetRow, type RunEstimate, type Visibility360,
} from '@aether-app/features/ai-visibility';

function pct(v: unknown): string {
  return typeof v === 'number' ? `${Math.round(v * 100)}%` : '—';
}

function usd(v: unknown): string {
  return typeof v === 'number' ? `$${v.toFixed(2)}` : '—';
}

function NoData({ what }: { what: string }) {
  return <p className="text-xs text-text-secondary">No {what} yet.</p>;
}

function Section({ title, testId, children }: { title: string; testId: string; children: React.ReactNode }) {
  return (
    <Card data-testid={testId}>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="space-y-2 text-sm">{children}</CardContent>
    </Card>
  );
}

/** Follows one started run and refreshes the page once it finishes. */
function RunProgress({ runId, onFinished }: { runId: string; onFinished: () => void }) {
  const { data } = useRunProgress(runId);
  const state = data?.state;
  const done = state !== undefined && TERMINAL_RUN_STATES.includes(state);
  useEffect(() => {
    if (done) onFinished();
  }, [done, onFinished]);
  if (done) return null;
  return <span data-testid="ai-visibility-run-progress"><Badge size="sm">run {state ?? 'queued'}…</Badge></span>;
}

function Scores({ set, probesEnabled, onStarted }: { set: QuestionSetRow; probesEnabled: boolean; onStarted: () => void }) {
  const estimate = useRunEstimate();
  const start = useStartRun();
  const [est, setEst] = useState<RunEstimate | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const finished = useCallback(() => {
    setRunId(null);
    onStarted();
  }, [onStarted]);
  const overall = set.scores?.overall;
  const sov = set.scores?.share_of_voice ?? [];
  const gained = set.changes?.gained ?? [];
  const lost = set.changes?.lost ?? [];
  return (
    <div className="space-y-2" data-testid={`ai-visibility-set-${set.set_id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{set.name ?? set.set_id}</span>
        <Badge size="sm">{set.questions} questions</Badge>
        <Badge size="sm">{set.engines.join(', ')}</Badge>
        {set.latest_run && <Badge size="sm">last run {set.latest_run.state}</Badge>}
      </div>
      {overall ? (
        <p className="text-xs" data-testid="ai-visibility-overall">
          Discovery score {pct(overall.discovery_score)} · mentioned {pct(overall.mention_rate)} · recommended{' '}
          {pct(overall.recommendation_rate)} · cited {pct(overall.citation_rate)} · average rank {overall.average_rank ?? '—'}
          {' '}· {overall.answers} unbranded answers
        </p>
      ) : <NoData what="completed run" />}
      {sov.length > 0 && (
        <ul className="text-xs" aria-label="Share of voice">
          {sov.slice(0, 6).map(s => (
            <li key={s.brand}>{s.brand}{s.own ? ' (you)' : ''}: {pct(s.recommendation_share)} of recommendations</li>
          ))}
        </ul>
      )}
      {(gained.length > 0 || lost.length > 0) && (
        <p className="text-xs text-text-secondary">Since the last run: {gained.length} gained, {lost.length} lost.</p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={estimate.busy}
          onClick={async () => setEst(await estimate.call(set.set_id))}>Estimate a run</Button>
        {est && (
          <span className="text-xs" data-testid="ai-visibility-estimate">
            {est.estimate.answers} answers · {usd(est.estimate.cost_usd)} · {est.budget_at_start.answers_left} answers and{' '}
            {usd(est.budget_at_start.spend_left_usd)} left this month
            {est.estimate.unconfigured_engines.length > 0 ? ` · not configured: ${est.estimate.unconfigured_engines.join(', ')}` : ''}
          </span>
        )}
        {probesEnabled && est && (
          <Button size="sm" disabled={start.busy || runId !== null} onClick={async () => {
            const run = await start.call(set.set_id);
            if (run) {
              setRunId(run.run_id);
              onStarted();
            }
          }}>
            Start run
          </Button>
        )}
        {runId && <RunProgress runId={runId} onFinished={finished} />}
      </div>
      {(estimate.error || start.error) && <p className="text-xs text-status-danger">{estimate.error ?? start.error}</p>}
    </div>
  );
}

function FixCard({ fix, onChanged }: { fix: FixRow; onChanged: () => void }) {
  const transition = useTransitionFix();
  const next = MANUAL_TRANSITIONS[fix.state] ?? [];
  return (
    <li className="space-y-1 border-b border-border-subtle pb-2" data-testid={`ai-visibility-fix-${fix.fix_id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{fix.title}</span>
        <Badge size="sm">{fix.fix_kind.replace(/_/g, ' ')}</Badge>
        <Badge size="sm">{fix.state}</Badge>
      </div>
      <details>
        <summary className="text-xs cursor-pointer">Draft</summary>
        <pre className="whitespace-pre-wrap text-xs">{fix.body}</pre>
      </details>
      <div className="flex flex-wrap gap-2">
        {next.map(state => (
          <Button key={state} size="sm" variant="ghost" disabled={transition.busy}
            onClick={async () => { if (await transition.call(fix.fix_id, state)) onChanged(); }}>
            Mark {state}
          </Button>
        ))}
      </div>
      {transition.error && <p className="text-xs text-status-danger">{transition.error}</p>}
    </li>
  );
}

function Gaps({ gaps, setId, onChanged }: { gaps: GapRow[]; setId: string | undefined; onChanged: () => void }) {
  const draft = useDraftFix();
  return (
    <>
      <ol className="space-y-1 text-xs">
        {gaps.slice(0, 20).map(g => (
          <li key={g.gap_id} className="flex flex-wrap items-center gap-2">
            <span>{g.title}</span>
            <Badge size="sm">impact {g.impact.toFixed(2)}</Badge>
            {g.fix ? <Badge size="sm">fix {g.fix.state}</Badge> : setId && (
              <Button size="sm" variant="ghost" disabled={draft.busy}
                onClick={async () => { if (await draft.call(setId, g.gap_id)) onChanged(); }}>Draft fix</Button>
            )}
          </li>
        ))}
      </ol>
      {draft.error && <p className="text-xs text-status-danger">{draft.error}</p>}
    </>
  );
}

function Body({ data, refetch, probesEnabled }: { data: Visibility360; refetch: () => void; probesEnabled: boolean }) {
  const sets = data.question_sets.data ?? [];
  const sources = data.sources_cited.data;
  const wrong = (data.claims.data ?? []).flatMap(c => c.wrong_facts);
  const findings = data.site.data?.findings ?? [];
  const refs = data.referrals.data;
  const agents = data.agents.data ?? [];
  const fixes = data.fixes.data ?? [];
  const budget = data.readiness.budget;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title="Answer engine visibility" testId="ai-visibility-scores">
        {sets.length === 0 ? <NoData what="question sets" /> : sets.map(s => (
          <Scores key={s.set_id} set={s} probesEnabled={probesEnabled} onStarted={refetch} />
        ))}
      </Section>
      <Section title="Sources engines cite" testId="ai-visibility-sources">
        {!sources || sources.domains.length === 0 ? <NoData what="citations" /> : (
          <ul className="text-xs">
            {sources.domains.slice(0, 10).map(d => (
              <li key={d.domain}>{d.domain} <Badge size="sm">{d.kind}</Badge> · {d.citations} citations</li>
            ))}
          </ul>
        )}
        {sources && sources.listicles.length > 0 && (
          <p className="text-xs text-text-secondary">{sources.listicles.length} roundup pages recommend others but not you.</p>
        )}
      </Section>
      <Section title="What engines get wrong" testId="ai-visibility-claims">
        {wrong.length === 0 ? <NoData what="wrong claims" /> : (
          <ul className="text-xs">
            {wrong.map(w => (
              <li key={w.fact_id}>
                {w.kind} · {w.answers} answers on {w.engines.join(', ')}
                {w.traced_to.length > 0 ? ` · traced to ${w.traced_to.join(', ')}` : ''}
                {w.examples[0] ? <span className="block text-text-secondary">“{w.examples[0]}”</span> : null}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Site and crawler access" testId="ai-visibility-site">
        {data.site.state === 'no_data' ? <NoData what="site check" /> : findings.length === 0 ? (
          <p className="text-xs">No findings on the last check.</p>
        ) : (
          <ul className="text-xs">
            {findings.slice(0, 12).map((f, i) => (
              <li key={`${f.kind}-${i}`}><Badge size="sm">{f.severity}</Badge> {f.detail}</li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="AI referrals" testId="ai-visibility-referrals">
        {data.referrals.state === 'no_data' || !refs ? <NoData what="AI-referred visitors" /> : (
          <p className="text-xs">
            {refs.first_party?.totals?.visitors ?? 0} visitors · {refs.first_party?.totals?.conversions ?? 0} conversions ·{' '}
            {usd(refs.first_party?.totals?.revenue_usd)} revenue · converts at {pct(refs.conversion_rate)}
          </p>
        )}
      </Section>
      <Section title="Coding agents" testId="ai-visibility-agents">
        {agents.length === 0 ? <NoData what="harness runs" /> : (
          <ul className="text-xs">
            {agents.slice(0, 10).map((a, i) => (
              <li key={`${a.agent}-${i}`}>
                {a.agent}: {a.certified ? 'installs and runs from the docs'
                  : a.docs_ready && a.failures.length === 0 ? 'docs check passed; no end-to-end agent run yet'
                  : `stops at ${a.furthest_step ?? 'unknown'}`}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Gaps, most costly first" testId="ai-visibility-gaps">
        {data.gaps.state === 'no_data' ? <NoData what="gaps" /> : (
          <Gaps gaps={data.gaps.data ?? []} setId={sets.length === 1 ? sets[0]?.set_id : undefined} onChanged={refetch} />
        )}
      </Section>
      <Section title="Fixes for review" testId="ai-visibility-fixes">
        <p className="text-xs text-text-secondary">Drafts only. Aether never publishes or sends them; the next run verifies a shipped fix.</p>
        {fixes.length === 0 ? <NoData what="drafted fixes" /> : (
          <ul className="space-y-2">{fixes.map(f => <FixCard key={f.fix_id} fix={f} onChanged={refetch} />)}</ul>
        )}
      </Section>
      <Section title="Readiness" testId="ai-visibility-readiness">
        <p className="text-xs">
          Entitled: {data.readiness.entitled == null ? 'unknown' : data.readiness.entitled ? 'yes' : 'no'}
          {budget ? ` · ${budget.answers_used}/${budget.answer_cap} answers and ${usd(budget.spend_used_usd)}/${usd(budget.spend_cap_usd)} used in ${budget.month}` : ''}
          {probesEnabled ? '' : ' · live runs are off in this environment'}
        </p>
      </Section>
    </div>
  );
}

export function AiVisibilityPage() {
  const enabled = useAiVisibilityEnabled();
  const probesEnabled = useAiVisibilityProbesEnabled();
  const overview = useVisibility360();
  // A refetch clears the cached overview; keep the last one on screen so the
  // body (and any run a Scores card is polling) stays mounted meanwhile.
  const [shown, setShown] = useState<Visibility360 | null>(null);
  useEffect(() => { if (overview.data) setShown(overview.data); }, [overview.data]);
  const data = overview.data ?? shown;
  if (!enabled) {
    return <EmptyState title="AI visibility is not enabled" description="Ask your administrator to enable AI visibility for this workspace." />;
  }
  return (
    <div className="space-y-4" data-testid="ai-visibility-page">
      <div>
        <h1 className="text-lg font-semibold">Visibility 360</h1>
        <p className="text-xs text-text-secondary">
          How answer engines see you{data?.own_brand ? ` (${data.own_brand.name})` : ''}: who they recommend,
          what they cite, what they get wrong, and the fixes that would move it.
        </p>
      </div>
      {overview.isLoading && !data && <LoadingState lines={6} />}
      {overview.error && <ErrorState title="Visibility 360 is unavailable" message={overview.error} onRetry={overview.refetch} />}
      {data && <Body data={data} refetch={overview.refetch} probesEnabled={probesEnabled} />}
    </div>
  );
}
