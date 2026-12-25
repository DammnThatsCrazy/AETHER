import { LoadingState } from '@aether/ui';
import { useParams, useSearchParams } from 'react-router-dom';
import { RunDecisions } from '@aether-app/features/agent360';
import { AgentRunsSection } from '@aether-app/features/agent-work';
import { ExecutionExplanationView, useExecutionExplain } from '@aether-app/features/executions';

/** Workstream E: one action's runtime story (/executions/:actionId?run=). */
export function ExecutionExplainPage() {
  const { actionId } = useParams<{ actionId: string }>();
  const [params] = useSearchParams();
  const run = params.get('run') ?? undefined;
  const { data, isLoading, error } = useExecutionExplain(actionId, run);

  let body;
  if (!run) {
    body = <p role="alert">Name the workflow run: add ?run=RUN_ID to this address.</p>;
  } else if (error) {
    body = <p role="alert">This action could not be read. It may not exist in this workspace or run, or its records are unavailable right now.</p>;
  } else if (isLoading || !data) {
    body = <LoadingState />;
  } else {
    body = (
      <>
        <ExecutionExplanationView data={data} />
        {data.agent.agent_id ? <RunDecisions agentRef={data.agent.agent_id} run={run} /> : null}
      </>
    );
  }
  return (
    <div className="space-y-4 p-6">
      <h1 className="text-xl font-semibold">Execution {actionId}</h1>
      {body}
      {run ? <AgentRunsSection title="The whole run" by="run" from={run} /> : null}
    </div>
  );
}
