import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const usePaths = vi.fn();
vi.mock('@kyber/features/fraud/use-fraud', () => ({ useFlowTracePaths: () => usePaths() }));

import { FlowTracePaths } from '@kyber/components/fraud/flow-trace-paths';

// The rows GET /v1/flow-trace/{id}/paths returns, after the client unwraps `data`.
const path = {
  id: 'p1',
  path_nodes: ['wallet-a', 'wallet-b', 'wallet-c'],
  path_edges: ['t1', 't3'],
  hop_count: 2,
  pattern_tags: ['round_trip'],
  risk_score: 40,
};

describe('fund trace paths', () => {
  beforeEach(() => usePaths.mockReset());

  it('lists each transfer with its own amount and asset, and no combined total across assets', () => {
    usePaths.mockReturnValue({ isLoading: false, data: [{
      ...path,
      total_amount_usd: null,
      amounts: [
        { transfer_id: 't1', asset_id: 'USD', amount: '10' },
        { transfer_id: 't3', asset_id: 'EUR', amount: 'unknown' },
      ],
    }] });
    render(<FlowTracePaths tenantId="t1" traceId="x" />);
    expect(screen.getByText(/2 hops/)).toBeInTheDocument();
    expect(screen.getByText('wallet-c')).toBeInTheDocument();
    expect(screen.getByText('10 USD')).toBeInTheDocument();
    expect(screen.getByText('Unknown amount, EUR')).toBeInTheDocument();
    expect(screen.getByText('No USD total')).toBeInTheDocument();
    expect(screen.queryByText(/\$0/)).not.toBeInTheDocument();
  });

  it('shows the USD total when every step is USD', () => {
    usePaths.mockReturnValue({ isLoading: false, data: [{ ...path, total_amount_usd: 18, amounts: [] }] });
    render(<FlowTracePaths tenantId="t1" traceId="x" />);
    expect(screen.getByText('$18')).toBeInTheDocument();
  });

  it('says when no path was found', () => {
    usePaths.mockReturnValue({ isLoading: false, data: [] });
    render(<FlowTracePaths tenantId="t1" traceId="x" />);
    expect(screen.getByText('No paths')).toBeInTheDocument();
  });
});
