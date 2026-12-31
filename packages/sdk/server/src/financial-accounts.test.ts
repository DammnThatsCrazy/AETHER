import { describe, expect, it, vi } from 'vitest';
import {
  changeFinancialAccount, connectFinancialAccount, disconnectFinancialAccount, listFinancialAccounts, syncFinancialAccount,
} from './financial-accounts';

const id = 'a'.repeat(32);
const root = '/v1/observability/financial-accounts';

describe('connected financial accounts', () => {
  it('uses one fixed path per action and defaults to an unconfirmed key', async () => {
    const request = vi.fn().mockResolvedValue({id});
    await connectFinancialAccount(request, {provider: 'bridge', label: 'Payouts', subject: {kind: 'agent', id: 'bot'}, values: {BRIDGE_API_KEY: 'k'}});
    await syncFinancialAccount(request, id);
    await changeFinancialAccount(request, id, {status: 'paused'});
    await disconnectFinancialAccount(request, id);
    await listFinancialAccounts(request);
    expect(request.mock.calls).toEqual([
      ['POST', root, {provider: 'bridge', label: 'Payouts', subject: {kind: 'agent', id: 'bot'}, values: {BRIDGE_API_KEY: 'k'},
        history_days: 7, read_only_confirmed: false}],
      ['POST', `${root}/${id}/sync`], ['PATCH', `${root}/${id}`, {status: 'paused'}], ['DELETE', `${root}/${id}`], ['GET', root],
    ]);
  });

  it('refuses an ID that could change the path', async () => {
    const request = vi.fn();
    await expect(syncFinancialAccount(request, '../keys')).rejects.toThrow('connection ID');
    expect(request).not.toHaveBeenCalled();
  });
});
