import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Campaign360Overview } from '@kyber/features/measurement/campaign360/campaign-360-overview';

const overview = vi.hoisted(() => vi.fn());
vi.mock('@kyber/features/measurement/use-campaign-360', () => ({ useCampaign360Overview: overview }));

function renderWallets(web3: Record<string, unknown>) {
  overview.mockReturnValue({ data: { web3 }, loading: false, error: null });
  render(<Campaign360Overview params={{ campaignId: 'c1' }} />);
  return within(screen.getByRole('region', { name: 'Web3 campaign reporting' }));
}

describe('Campaign 360 wallet report', () => {
  it('shows partial coverage and reconciled volume with exclusions', () => {
    const report = renderWallets({
      state: 'partial', active_wallets: 3, actions: 4, cross_chain_actions: 2,
      volume_usd: '1234.56', price_coverage: 0.75, unpriced_count: 1,
      unattributed_wallets: 2, excluded: { awaiting_receipt: 3 },
    });
    expect(report.getByText('$1,234.56')).toBeInTheDocument();
    expect(report.getByText('75.0%')).toBeInTheDocument();
    expect(report.getByText(/3 awaiting receipt/)).toBeInTheDocument();
    expect(report.getByText(/1 unpriced/)).toBeInTheDocument();
  });

  it('keeps pinned runs separate from the current wallet report', () => {
    const report = renderWallets({ state: 'unsupported_scope' });
    expect(report.getByText(/unsupported scope/)).toBeInTheDocument();
    expect(report.queryByText('Priced volume')).not.toBeInTheDocument();
  });
});
