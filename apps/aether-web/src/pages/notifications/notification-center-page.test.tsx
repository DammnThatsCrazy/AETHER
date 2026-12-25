import { ToastProvider } from '@aether/ui';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { NotificationCenterPage } from './notification-center-page';

const row = {
  tenant_id: 't-1', severity: 'info', correlation_id: null, dedupe_key: null, read: false, read_at: null,
  archived: false, archived_at: null, count: 1, created_at: '2026-12-22T12:00:00Z',
};

vi.mock('@aether-app/features/continuation', () => ({ RecentActivity: () => null }));
vi.mock('@aether-app/features/notifications/use-inbox', () => {
  const action = () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isLoading: false, error: null });
  return {
    useInbox: () => ({
      data: [
        { ...row, id: 'a', category: 'agent-choice', title: 'Your agent keeps making the same switch',
          body: 'It switched from Bash: pytest to Bash: ls 3 times. Not known: why.', link: '/choice360/abc-7' },
        { ...row, id: 'c', category: 'agent-economics', title: 'A spending rule became looser', body: 'Next: ask who approved it.', link: '/agent-economics?tab=signals' },
        { ...row, id: 'b', category: 'jobs', title: 'Export ready', body: 'A long body', link: null },
      ],
      isLoading: false, error: null, refetch: vi.fn(),
    }),
    useInboxUnreadCount: () => ({ data: { unread: 2 }, isLoading: false, error: null, refetch: vi.fn() }),
    useMarkAllInboxRead: action, useMarkInboxRead: action, useArchiveInbox: action,
  };
});

describe('NotificationCenterPage', () => {
  it('shows all of an agent choice alert, because it ends with what is not known', () => {
    render(<MemoryRouter><ToastProvider><NotificationCenterPage /></ToastProvider></MemoryRouter>);
    expect(screen.getByText('Agent choice')).toBeInTheDocument();
    expect(screen.getByText(/Not known: why\./)).not.toHaveClass('line-clamp-2');
    expect(screen.getByText('A long body')).toHaveClass('line-clamp-2');
    expect(screen.getByText('Next: ask who approved it.')).not.toHaveClass('line-clamp-2');
    expect(screen.getByRole('link', { name: 'Open the evidence' })).toHaveAttribute('href', '/agent-economics?tab=signals');
    expect(screen.getByRole('link', { name: 'Open the decision' })).toHaveAttribute('href', '/choice360/abc-7');
  });

  it('opens the decision in this window, where the person is signed in', () => {
    render(<MemoryRouter><ToastProvider><NotificationCenterPage /></ToastProvider></MemoryRouter>);
    expect(screen.getByRole('link', { name: 'Open the decision' })).not.toHaveAttribute('target');
    expect(screen.getByText(/Not known: why\./)).toHaveClass('text-text-secondary');
  });

  it('names every control and the page itself', () => {
    render(<MemoryRouter><ToastProvider><NotificationCenterPage /></ToastProvider></MemoryRouter>);
    expect(screen.getByRole('heading', { level: 1, name: 'Notification Center' })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Unread only' })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Show archived' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Severity' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Archive: Export ready' })).toBeInTheDocument();
    expect(screen.queryByLabelText('degraded')).not.toBeInTheDocument();
  });
});
