import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  auth: vi.fn(),
  observed: vi.fn(),
  explorationClient: {},
}));

vi.mock('@kyber/features/auth', () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => children,
  useAuth: mocks.auth,
}));
vi.mock('@kyber/features/notifications', () => ({ NotificationProvider: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('@kyber/features/journey', () => ({ JourneyProvider: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('@kyber/lib/api/capabilities', () => ({ fetchOperatorCapabilities: vi.fn() }));
vi.mock('@kyber/lib/api/exploration', () => ({ explorationClient: mocks.explorationClient }));
vi.mock('@kyber/lib/build-info', () => ({ BUILD_INFO: {} }));
vi.mock('@aether/ui', () => ({
  CapabilityProvider: ({ children }: { children: React.ReactNode }) => children,
  ThemeProvider: ({ children }: { children: React.ReactNode }) => children,
  TimeProvider: ({ children }: { children: React.ReactNode }) => children,
  ToastProvider: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock('@aether/ui/exploration', () => ({
  GraphContextProvider: (props: {
    scope: { tenant_id: string; workspace_id: string; environment_id: string };
    surface: string;
    query?: string;
    client?: unknown;
    children: React.ReactNode;
  }) => {
    mocks.observed(props);
    return props.children;
  },
}));

import { ExplorationGate } from './providers';

const principal = {
  operator_id: 'operator-1',
  environment: 'staging',
  session_id: 'session-1',
  active_scope: null,
};

describe('Kyber ExplorationGate', () => {
  beforeEach(() => mocks.observed.mockClear());

  it('isolates fleet exploration to the backend operator session', () => {
    mocks.auth.mockReturnValue({ isAuthenticated: true, principal });
    render(
      <MemoryRouter initialEntries={['/mission?surface=mission&tmode=window']}>
        <ExplorationGate><span>fleet</span></ExplorationGate>
      </MemoryRouter>,
    );
    expect(screen.getByText('fleet')).toBeInTheDocument();
    expect(mocks.observed).toHaveBeenCalledWith(expect.objectContaining({
      scope: {
        tenant_id: 'operator:operator-1:session-1',
        workspace_id: 'operator:operator-1',
        environment_id: principal.environment,
      },
      surface: '/mission',
      query: '?surface=mission&tmode=window',
      client: mocks.explorationClient,
    }));
  });

  it('uses only an active backend tenant scope as tenant authority', () => {
    mocks.auth.mockReturnValue({
      isAuthenticated: true,
      principal: {
        ...principal,
        active_scope: { scope_id: 'scope-9', tenant_id: 'tenant-9', status: 'active' },
      },
    });
    render(<MemoryRouter initialEntries={['/tenant-mirror']}><ExplorationGate><span>tenant</span></ExplorationGate></MemoryRouter>);
    expect(mocks.observed).toHaveBeenCalledWith(expect.objectContaining({
      scope: expect.objectContaining({ tenant_id: 'tenant-9', workspace_id: 'tenant-9' }),
    }));
  });

  it('does not create exploration state before workforce authentication', () => {
    mocks.auth.mockReturnValue({ isAuthenticated: false, principal: null });
    render(<MemoryRouter><ExplorationGate><span>login</span></ExplorationGate></MemoryRouter>);
    expect(screen.getByText('login')).toBeInTheDocument();
    expect(mocks.observed).not.toHaveBeenCalled();
  });
});
