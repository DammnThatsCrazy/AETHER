import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { VisitingAgentsSection } from '@aether-app/pages/agent-access/visiting-agents-section';

const state = vi.hoisted(() => ({ value: null as unknown }));
vi.mock('@aether-app/features/agent-access', () => ({ useVisitingAgents: () => state.value }));

const settled = (data: unknown) => ({ data, isLoading: false, error: null, refetch: vi.fn() });
const ROW = { visitors: 1, first_seen: null, last_seen: null, sources: [] };

describe('VisitingAgentsSection', () => {
  it('leads with agents, labels a user-agent claim as claimed, and never calls other traffic human', () => {
    state.value = settled({
      since: 'x', truncated: false, totals: { agent: 1, machine: 1, other: 2 },
      agents: [
        { ...ROW, actor_type: 'agent', provider: 'openai', product: 'chatgpt', touchpoints: 1, proof_level: 'declared' },
        { ...ROW, actor_type: 'machine', provider: 'openai', product: 'gptbot', touchpoints: 1, proof_level: 'platform_verified' },
      ],
    });
    render(<VisitingAgentsSection />);
    expect(screen.getByTestId('visiting-agents-totals')).toHaveTextContent('25% agents');
    expect(screen.getByTestId('visiting-agents-totals')).toHaveTextContent('50% other traffic');
    expect(screen.getByTestId('visiting-agent-agent:openai:chatgpt')).toHaveTextContent('claimed');
    expect(screen.getByTestId('visiting-agent-machine:openai:gptbot')).toHaveTextContent('verified');
    expect(screen.queryByText(/human/i)).not.toBeInTheDocument();
  });

  it('distinguishes no traffic from no agents in traffic', () => {
    state.value = settled({ since: 'x', truncated: false, totals: { agent: 0, machine: 0, other: 0 }, agents: [] });
    const { rerender } = render(<VisitingAgentsSection />);
    expect(screen.getByText('No traffic observed yet')).toBeInTheDocument();
    state.value = settled({ since: 'x', truncated: false, totals: { agent: 0, machine: 0, other: 5 }, agents: [] });
    rerender(<VisitingAgentsSection />);
    expect(screen.getByText('No agents detected in your traffic')).toBeInTheDocument();
  });
});
