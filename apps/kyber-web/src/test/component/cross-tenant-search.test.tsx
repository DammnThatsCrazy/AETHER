import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CrossTenantSearchCard } from '@kyber/pages/kyber-graph/cross-tenant-search';

const state = vi.hoisted(() => ({ calls: [] as string[], value: null as unknown }));
vi.mock('@kyber/features/kyber-graph', () => ({
  useCrossTenantEntitySearch: (q: string) => {
    state.calls.push(q);
    return state.value;
  },
}));

describe('CrossTenantSearchCard', () => {
  it('searches every tenant on submit and says so, with the History notice', async () => {
    state.value = {
      isLoading: false, error: null, refetch: vi.fn(),
      data: {
        query: 'ada', result_count: 2, tenant_count: 2, scanned: 10, truncated: false,
        results: [
          { tenant_id: 'tenant-a', vertex_id: 'p1', vertex_type: 'Person', display: 'Ada' },
          { tenant_id: 'tenant-b', vertex_id: 'p2', vertex_type: 'Person', display: 'ada.b@example.com' },
        ],
      },
    };
    render(<CrossTenantSearchCard />);
    expect(screen.getByText(/recorded in History/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Search entities across tenants'), 'ada');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(state.calls.at(-1)).toBe('ada');
    expect(screen.getByTestId('kyber-cross-tenant-summary')).toHaveTextContent('2 matches in 2 tenants');
    expect(screen.getByText('tenant-b')).toBeInTheDocument();
  });

  it('reports a cut scan rather than "no match"', async () => {
    state.value = { isLoading: false, error: null, refetch: vi.fn(),
      data: { query: 'zz', result_count: 0, tenant_count: 0, scanned: 5000, truncated: true, results: [] } };
    render(<CrossTenantSearchCard />);
    await userEvent.type(screen.getByLabelText('Search entities across tenants'), 'zz');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(screen.getByText(/first 5,000 graph entities were searched/)).toBeInTheDocument();
  });
});
