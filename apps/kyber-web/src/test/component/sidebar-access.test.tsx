/** The menu offers only pages the server lets this person open, and folds away on a phone. */
import { fireEvent, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@aether/ui', async (original) => ({
  ...(await original<typeof import('@aether/ui')>()),
  useCapabilities: () => ({ capabilities: null, buildInfo: null, loading: false, error: null, refresh: vi.fn() }),
  useBuildInfo: () => null,
}));
vi.mock('@kyber/features/demo-seed/use-demo-seed-status', () => ({ useDemoSeedStatus: () => ({ data: undefined }) }));
vi.mock('@kyber/components/layout/top-bar', () => ({ TopBar: ({ menu }: { menu?: React.ReactNode }) => <header>{menu}</header> }));

import { AppShell, Sidebar } from '@kyber/components/layout';
import { makePrincipal, renderWithAuth } from '@kyber/test/kyber-auth-doubles';

afterEach(() => { vi.unstubAllGlobals(); });

const ADMIN_PAGES = ['Implementation', 'Packages', 'Deployment Review', 'Journey Health', 'Dune Feeder', 'RevOps', 'Pricing'];
const sidebar = (principal: ReturnType<typeof makePrincipal>) =>
  renderWithAuth(<MemoryRouter initialEntries={['/revops']}><Sidebar /></MemoryRouter>, { principal });

describe('Kyber menu', () => {
  it('leaves out pages the server refuses this role', async () => {
    sidebar(makePrincipal({ role_template_ids: ['operations_command'] }));
    expect(await screen.findByRole('link', { name: 'Fleet health' })).toBeInTheDocument();
    for (const name of [...ADMIN_PAGES, 'Platform agent']) expect(screen.queryByRole('link', { name })).toBeNull();
  });

  it('shows an owner every one of them', async () => {
    sidebar(makePrincipal({ role_template_ids: ['founder_operator'], capabilities: ['kyber.agent.manage'] }));
    for (const name of [...ADMIN_PAGES, 'Platform agent']) expect(await screen.findByRole('link', { name })).toBeInTheDocument();
  });

  it('opens from a button on a phone and closes once a page is chosen', async () => {
    renderWithAuth(<MemoryRouter><AppShell>page</AppShell></MemoryRouter>, { principal: makePrincipal() });
    const button = await screen.findByRole('button', { name: 'Open menu' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(screen.getByRole('link', { name: 'Fleet health' }));
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
  });
});
