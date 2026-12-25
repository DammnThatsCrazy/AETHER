import type { FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Button } from '@aether/ui';
import { AgentRuns, STARTS, isStart, workOf } from '@aether-app/features/agent-work';

const FIELD = 'h-9 min-w-0 rounded-md border border-border-default bg-surface-default px-2 text-sm text-text-primary';

/** From a payment, an order, a task or a person to the agent runs behind it (`/agent-work?by=&ref=`). */
export function AgentWorkPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const asked = params.get('by');
  const by = isStart(asked) ? asked : 'payment';
  const from = params.get('ref')?.trim() ?? '';
  const version = params.get('version');

  const search = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const said = new FormData(event.currentTarget);
    const start = String(said.get('by'));
    const id = String(said.get('ref')).trim();
    if (isStart(start) && id) void navigate(workOf({ by: start, from: id }));
  };
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[900px] flex-col gap-4 sm:p-4">
      <header>
        <h1 className="text-lg font-semibold text-text-primary">Agent work</h1>
        <p className="text-sm text-text-secondary">Start from a payment, an order, a task or a person, and see which agent runs are behind it.</p>
      </header>
      <form key={params.toString()} onSubmit={search} className="grid gap-2 sm:grid-cols-[auto_1fr_auto]">
        <select name="by" aria-label="Start from" defaultValue={by} className={FIELD}>
          {Object.entries(STARTS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select>
        <input name="ref" aria-label="Exact ID" placeholder="Exact ID" required maxLength={256} defaultValue={from} className={FIELD} />
        <Button type="submit">Find runs</Button>
      </form>
      {asked !== null && !isStart(asked)
        ? <p role="alert" className="text-sm text-text-secondary">This address does not say what to start from. Choose one above.</p>
        : from && <AgentRuns by={by} from={from} version={by === 'model' ? version : null} />}
    </div>
  );
}
