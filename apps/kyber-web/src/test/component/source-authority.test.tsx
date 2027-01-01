import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ThemeProvider } from '@aether/ui';
import { api } from '@kyber/lib/api';
import { SourceAuthority } from '@kyber/pages/system-sources/source-authority';

vi.mock('@kyber/lib/api', () => ({
  api: { admin: { kyber: { sourceAuthority: { rules: vi.fn(), keys: vi.fn(), addRule: vi.fn(), addKey: vi.fn(), closeRule: vi.fn(), closeKey: vi.fn() } } } },
}));

const authority = api.admin.kyber.sourceAuthority;
const times = { valid_from: '2026-12-01T00:00:00Z', valid_to: null };
const fill = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

describe('SourceAuthority', () => {
  beforeEach(() => {
    vi.mocked(authority.rules).mockReset().mockResolvedValue({ items: [
      { ...times, rule_id: 'r1', domain: 'money', tenant_id: null, source_precedence: ['bank', 'exchange'], conflict_strategy: 'precedence' },
      { ...times, rule_id: 'r0', domain: 'old', tenant_id: 't1', valid_to: '2026-12-02T00:00:00Z', source_precedence: [], conflict_strategy: 'hold' },
    ] });
    vi.mocked(authority.keys).mockReset().mockResolvedValue({ items: [] });
    for (const call of [authority.addRule, authority.addKey, authority.closeRule, authority.closeKey]) vi.mocked(call).mockReset().mockResolvedValue({});
    render(<ThemeProvider><SourceAuthority /></ThemeProvider>);
  });

  it('adds a rule for the tenant that is shown', async () => {
    fill(/Rules for tenant/, 't1');
    click('Show rules');
    expect(await screen.findByText('bank › exchange')).toBeTruthy();
    expect(screen.getByText('ended')).toBeTruthy();
    fill(/Rules for tenant/, 'typed-but-not-shown');
    fill(/Rule domain/, 'money');
    fill(/Source order/, 'exchange, bank ,');
    click('Add rule for t1');
    await waitFor(() => expect(authority.addRule).toHaveBeenCalledWith({
      domain: 'money', source_precedence: ['exchange', 'bank'], conflict_strategy: 'precedence', tenant_id: 't1' }));
    await waitFor(() => expect(authority.rules).toHaveBeenLastCalledWith('t1'));
  });

  it('asks before it ends a rule and names everyone it ends for', async () => {
    fill(/Rules for tenant/, 't1');
    click('Show rules');
    fireEvent.click(await screen.findByRole('button', { name: 'End money' }));
    expect(authority.closeRule).not.toHaveBeenCalled();
    click('End for every tenant');
    await waitFor(() => expect(authority.closeRule).toHaveBeenCalledWith('r1', undefined));
  });

  it('keeps what was typed when the server refuses', async () => {
    vi.mocked(authority.addKey).mockRejectedValue(new Error('bad window'));
    click('Show rules');
    await screen.findByText(/No keys/);
    fill(/Key domain/, 'money');
    fill(/Within/, '5 minutes');
    click('Add key for every tenant');
    expect((await screen.findByRole('alert')).textContent).toContain('bad window');
    expect((screen.getByLabelText(/Within/) as HTMLInputElement).value).toBe('5 minutes');
    expect(authority.addKey).toHaveBeenCalledWith({
      domain: 'money', key_components: ['object_id', 'action'], semantic_dedupe_policy: 'collapse', equivalence_window: '5 minutes' });
  });
});
