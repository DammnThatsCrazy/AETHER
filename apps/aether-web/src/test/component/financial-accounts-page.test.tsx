import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';
import { FinancialAccountsPage } from '@aether-app/pages/settings/integrations/financial-accounts';

const s = vi.hoisted(() => ({
  financialAccounts: vi.fn(), connectFinancialAccount: vi.fn(), syncFinancialAccount: vi.fn(),
  changeFinancialAccount: vi.fn(), disconnectFinancialAccount: vi.fn(), admin: true,
}));
vi.mock('@aether-app/lib/api/endpoints', () => ({ api: { graphIntelligence: s } }));
vi.mock('@aether-app/features/account', () => ({ useMeProfile: () => ({ data: { is_admin: s.admin } }) }));

const secret = { name: 'BRIDGE_API_KEY', label: 'API key', secret: true, choices: [] };
const providers = [
  { id: 'bridge', label: 'Bridge', key_help: 'Choose only read scopes.', key_checked: true, needs_key: true, values: [secret] },
  { id: 'circle', label: 'Circle Wallets', key_help: '', key_checked: false, needs_key: true,
    values: [{ ...secret, name: 'CIRCLE_API_KEY' }, { name: 'REGION', label: 'Region', secret: false, choices: ['us', 'eu'] }] },
];
const account = {
  id: 'a1', provider: 'bridge', label: 'Payouts', subject: { kind: 'agent', id: 'bot' }, access: 'read_only', status: 'active',
  state: 'gaps', history_days: 7, checked_at: '2026-12-31T10:00:00Z',
  sources: { transfers: { state: 'gaps', through: '2026-12-31T10:00:00Z', reports: 4, gaps: [{ from: '2026-12-31T08:00:00Z', until: '2026-12-31T08:01:00Z' }] } },
};

describe('Financial accounts', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    queryCache.invalidatePrefix('settings:');
    s.admin = true;
    for (const call of [s.connectFinancialAccount, s.syncFinancialAccount, s.changeFinancialAccount, s.disconnectFinancialAccount]) call.mockResolvedValue({});
    s.financialAccounts.mockResolvedValue({ connections: [account], providers, schedule_enabled: false });
  });

  it('connects with a hidden key field and clears it afterwards', async () => {
    render(<FinancialAccountsPage />);
    await userEvent.selectOptions(await screen.findByLabelText('Provider'), 'bridge');
    const key = screen.getByLabelText('API key');
    expect(key).toHaveAttribute('type', 'password');
    await userEvent.type(key, 'k-1');
    await userEvent.type(screen.getByLabelText('Name for this account'), 'Treasury');
    await userEvent.type(screen.getByLabelText('Their Aether ID'), ' person-1 ');
    await userEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(s.connectFinancialAccount).toHaveBeenCalledWith({
      provider: 'bridge', label: 'Treasury', subject: { kind: 'human', id: 'person-1' }, values: { BRIDGE_API_KEY: 'k-1' },
      history_days: 7, read_only_confirmed: false,
    });
    expect(await screen.findByLabelText('Provider')).toHaveValue('');
    expect(screen.queryByDisplayValue('k-1')).toBeNull();
  });

  it('asks for a confirmation where the provider cannot be asked', async () => {
    render(<FinancialAccountsPage />);
    await userEvent.selectOptions(await screen.findByLabelText('Provider'), 'circle');
    expect(screen.getByLabelText('I checked that this key can only read')).toBeRequired();
    await userEvent.type(screen.getByLabelText('API key'), 'k');
    await userEvent.type(screen.getByLabelText('Name for this account'), 'n');
    await userEvent.type(screen.getByLabelText('Their Aether ID'), 'p');
    await userEvent.click(screen.getByLabelText('I checked that this key can only read'));
    await userEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(s.connectFinancialAccount.mock.calls[0]?.[0]).toMatchObject({ values: { CIRCLE_API_KEY: 'k', REGION: 'us' }, read_only_confirmed: true });
  });

  it('names what could not be read and disconnects only after a second click', async () => {
    render(<FinancialAccountsPage />);
    const card = within(await screen.findByTestId('financial-account'));
    expect(card.getAllByText('Some times could not be read').length).toBeGreaterThan(0);
    expect(card.getByLabelText('Times that could not be read')).toHaveTextContent('transfers');
    expect(screen.getByText(/Automatic checks are off/)).toBeInTheDocument();
    await userEvent.click(card.getByRole('button', { name: 'Disconnect…' }));
    expect(s.disconnectFinancialAccount).not.toHaveBeenCalled();
    await userEvent.click(card.getByRole('button', { name: 'Disconnect' }));
    expect(s.disconnectFinancialAccount).toHaveBeenCalledWith('a1');
  });

  it('shows why a key was refused and keeps what was typed', async () => {
    s.connectFinancialAccount.mockRejectedValue(new Error('This key can trade or move money.'));
    render(<FinancialAccountsPage />);
    await userEvent.selectOptions(await screen.findByLabelText('Provider'), 'bridge');
    await userEvent.type(screen.getByLabelText('API key'), 'k');
    await userEvent.type(screen.getByLabelText('Name for this account'), 'Treasury');
    await userEvent.type(screen.getByLabelText('Their Aether ID'), 'p');
    await userEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('can trade or move money');
    expect(screen.getByLabelText('Name for this account')).toHaveValue('Treasury');
  });

  it('lets a member look and change nothing', async () => {
    s.admin = false;
    render(<FinancialAccountsPage />);
    expect(await screen.findByText('Payouts')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });
});
