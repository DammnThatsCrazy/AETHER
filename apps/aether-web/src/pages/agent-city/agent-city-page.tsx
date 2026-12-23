import { AgentCity } from '@aether-app/features/agent-city';

/** The agent city (`/agent-city`): made-up companies whose agents can be explored over two weeks. */
export function AgentCityPage() {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1100px] flex-col gap-4 sm:p-4">
      <header>
        <h1 className="text-lg font-semibold text-text-primary">Agent city</h1>
        <p className="text-sm text-text-secondary">Everything here is made-up data: synthetic companies, agents and work.</p>
      </header>
      <AgentCity />
    </div>
  );
}
