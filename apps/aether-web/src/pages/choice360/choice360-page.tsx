import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Afterwards, Choice360 } from '@aether-app/features/choice-360';
import { worldsOf } from '@aether-app/features/parallel-worlds';
import { weatherOf } from '@aether-app/features/agent-weather';
import { patternsOf } from '@aether-app/features/agent-patterns';
import { leaderboardOf } from '@aether-app/features/agent-leaderboard';
import { ghostsOf } from '@aether-app/features/ghost-market';

const SESSION_DECISION = /^([0-9a-f]{32})-\d+$/;

/**
 * Choice 360 on its own page (`/choice360/:decisionRef`). With `agent` it is a
 * tracked agent's decision, and `run` settles an ID that several runs used.
 * Without `agent` it is from a session that this person imported.
 */
export function Choice360Page() {
  const { decisionRef = '' } = useParams();
  const [params] = useSearchParams();
  const agent = params.get('agent');
  const run = params.get('run');
  const session = agent ? undefined : SESSION_DECISION.exec(decisionRef)?.[1];
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[900px] flex-col gap-4 sm:p-4">
      <header>
        <h1 className="text-lg font-semibold text-text-primary">Choice 360</h1>
        <p className="text-sm text-text-secondary">One agent decision: what was possible, what was tried, and what is not known.</p>
        {session && (
          <Link to={`/explore?view=flight&session=${session}`} className="text-sm text-text-primary underline hover:no-underline">See the whole session</Link>
        )}
        {agent && (
          <p className="flex flex-wrap gap-x-4 text-sm text-text-primary">
            <Link to={ghostsOf()} className="underline hover:no-underline">See what agents did not use</Link>
            <Link to={weatherOf()} className="underline hover:no-underline">See what agents depend on</Link>
            <Link to={worldsOf()} className="underline hover:no-underline">Replay decisions with one rule changed</Link>
            <Link to={patternsOf()} className="underline hover:no-underline">See how options were selected</Link>
            <Link to={leaderboardOf()} className="underline hover:no-underline">See whose work held</Link>
          </p>
        )}
      </header>
      <Choice360 key={`${decisionRef}:${agent}:${run}`} decisionRef={decisionRef} agent={agent} run={run} />
      {agent && <Afterwards key={`after:${decisionRef}:${agent}:${run}`} decisionRef={decisionRef} agent={agent} run={run} />}
    </div>
  );
}
