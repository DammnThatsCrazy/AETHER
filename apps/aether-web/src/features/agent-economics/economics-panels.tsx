/** Agent economics on other pages. Exact ids only: a job, a task or a case that no record names shows nothing. */
import { Link } from 'react-router-dom';
import { Card, CardContent, CardHeader, CardTitle } from '@aether/ui';
import { useAgentEconomicsEnabled, useAgentJobs, useCaseLines, useTaskLines } from './api';
import { add, day, money, scopeName, words } from './format';
import { CoveragePill, Loaded, Table } from './parts';

const pageFor = (scope: string) => `/agent-economics?scope=${encodeURIComponent(scope)}`;

export function AgentEconomicsPanel({ agentRef }: { agentRef: string }) {
  const enabled = useAgentEconomicsEnabled();
  const query = useAgentJobs(agentRef);
  if (!enabled) return null;
  return (
    <Card data-testid="agent-economics-panel">
      <CardHeader><CardTitle>Does this agent pay its way?</CardTitle></CardHeader>
      <CardContent>
        <Loaded query={query} what="Agent economics">{({ result }) => (
          <Table label="This agent's jobs" rows={result.jobs} rowKey={j => j.scope} empty="No job is recorded for this agent." columns={[
            { head: 'Job', cell: j => <Link className="underline" to={pageFor(j.scope)}>{scopeName(j.scope)}</Link> },
            { head: 'Organization', cell: j => j.organization },
            { head: 'Answer', cell: j => <CoveragePill state={j.independent_coverage} /> },
            { head: 'Customers paid', num: true, cell: j => money(add(...j.periods.map(p => p.independent)), result.decimals, result.unit) },
            { head: 'Costs', num: true, cell: j => money(add(...j.periods.map(p => p.spend)), result.decimals, result.unit) },
          ]} />
        )}</Loaded>
      </CardContent>
    </Card>
  );
}

function Lines({ query, title }: { query: ReturnType<typeof useTaskLines>; title: string }) {
  return (
    <section aria-label={title} className="space-y-2" data-testid="agent-economics-lines">
      <h3 className="text-sm font-medium text-text-primary">{title}</h3>
      <Loaded query={query} what="Agent economics">{({ result }) => (
        <Table label={title} rows={result.lines} rowKey={l => l.operation} empty="No payment or cost names this work." columns={[
          { head: 'Record', cell: l => <Link className="underline" to={`/agent-economics?operation=${encodeURIComponent(l.operation)}`}>{l.operation}</Link> },
          { head: 'What', cell: l => `${words(l.kind)}, ${words(l.stage)}` }, { head: 'Date', cell: l => day(l.at) },
          { head: 'Proof', cell: l => words(l.verification) },
          { head: 'Amount', num: true, cell: l => money(l.amount, l.decimals, l.asset) },
        ]} />
      )}</Loaded>
    </section>
  );
}

export function TaskEconomics({ taskRef }: { taskRef: string | null | undefined }) {
  const enabled = useAgentEconomicsEnabled();
  const query = useTaskLines(taskRef ?? null);
  return enabled && taskRef ? <Lines query={query} title="Money for this task" /> : null;
}

export function CaseEconomics({ caseId }: { caseId: string }) {
  const enabled = useAgentEconomicsEnabled();
  const query = useCaseLines(caseId);
  return enabled ? <Lines query={query} title="Money for this case" /> : null;
}
