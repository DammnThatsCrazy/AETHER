import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';
import { Web3PolicyCard } from '@aether-app/pages/campaigns/web3-policy';

const s = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn(), remove: vi.fn(), admin: true }));
vi.mock('@aether-app/lib/api/endpoints', () => ({
  api: { campaigns: { web3Policy: s.read, saveWeb3Policy: s.save, deleteWeb3Policy: s.remove } },
}));
vi.mock('@aether-app/features/account', () => ({ useMeProfile: () => ({ data: { is_admin: s.admin } }) }));

const CONTRACT = `0x${'aB'.repeat(20)}`;
const rule = { kind: 'swap', chain: '8453', contract: CONTRACT.toLowerCase(), asset: { asset_id: 'ethereum', decimals: 18 }, goal: true };
const stored = { policy: { routes: [], actions: [rule] }, enabled: true, window_hours: 24, interval_minutes: 60 };

describe('On-chain action settings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    queryCache.invalidatePrefix('campaigns:');
    s.admin = true;
    s.save.mockResolvedValue({});
    s.remove.mockResolvedValue({});
  });

  it('adds the first action with a lowercase EVM address and the network coin', async () => {
    s.read.mockResolvedValue({ stored: null, schedule_enabled: true });
    render(<Web3PolicyCard />);
    await userEvent.selectOptions(await screen.findByLabelText('Action'), 'swap');
    await userEvent.type(screen.getByLabelText('Router or program address'), CONTRACT);
    await userEvent.type(screen.getByLabelText(/Asset price ID/), 'ethereum');
    await userEvent.click(screen.getByRole('button', { name: 'Add action' }));
    expect(s.save).toHaveBeenCalledWith({
      policy: { routes: [], actions: [{ ...rule, chain: '1', goal: false }] },
      enabled: true, window_hours: 24, interval_minutes: 60,
    });
  });

  it('keeps what was typed when the server refuses it', async () => {
    s.read.mockResolvedValue({ stored, schedule_enabled: true });
    s.save.mockRejectedValue(new Error('two entries would count the same action'));
    render(<Web3PolicyCard />);
    await userEvent.type(await screen.findByLabelText('Recipient address'), CONTRACT);
    await userEvent.type(screen.getByLabelText(/Asset price ID/), 'usd-coin');
    await userEvent.click(screen.getByRole('button', { name: 'Add action' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('two entries would count the same action');
    expect(screen.getByLabelText('Recipient address')).toHaveValue(CONTRACT);
  });

  it('deletes the policy with its last action, and pausing keeps the rest', async () => {
    s.read.mockResolvedValue({ stored, schedule_enabled: false });
    render(<Web3PolicyCard />);
    expect(await screen.findByText('Automatic checks off on this server')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Pause checks' }));
    expect(s.save).toHaveBeenCalledWith({ ...stored, enabled: false });
    await userEvent.click(await screen.findByRole('button', { name: 'Remove action 1' }));
    expect(s.remove).toHaveBeenCalledOnce();
  });

  it('shows the actions to other members without any controls', async () => {
    s.admin = false;
    s.read.mockResolvedValue({ stored, schedule_enabled: true });
    render(<Web3PolicyCard />);
    expect(await screen.findByText(/Swap · Base · ethereum · conversion/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
