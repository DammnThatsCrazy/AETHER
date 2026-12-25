import { fireEvent, render, screen } from '@testing-library/react';
import { queryCache } from '@aether/ui';
import { beforeEach, expect, it, vi } from 'vitest';
import { ClusterMembersTab } from './members-tab';

const members = vi.hoisted(() => vi.fn());
vi.mock('@aether-app/lib/api/endpoints', () => ({ api: { clusters: { members } } }));

const member = (id: string, extra = {}) => ({ entity_id: id, entity_type: 'Entity', label: id, membership_confidence: null, joined_at: null, links: [], ...extra });
const answer = (list: unknown[], meta = {}) => ({ members: list, meta: { total: 2, limit: 200, cursor: null, as_of: '2026-11-05T10:00:00Z', partial: false, ...meta } });

beforeEach(() => { queryCache.clear(); members.mockReset(); });

it('reaches the last member and never invents a confidence', async () => {
  members.mockResolvedValueOnce(answer([member('a', { membership_confidence: 0.4, links: [{ predicate: 'MEMBER_OF', model_version: 'm-3', source_event_id: 'e-9' }] })], { cursor: 'next' }));
  members.mockResolvedValueOnce(answer([member('z')]));
  render(<ClusterMembersTab clusterId="c" tenantId="t" />);
  expect(await screen.findByText('model m-3, event e-9')).toBeTruthy();
  expect(screen.getByText('40%')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Show more (1 left)' }));
  expect(await screen.findByText('z')).toBeTruthy();
  expect(members).toHaveBeenLastCalledWith('c', { tenant_id: 't', limit: 200, cursor: 'next' });
  expect(screen.getAllByText('Not recorded').length).toBeGreaterThan(2);
});

it('asks for an earlier day and drops the pages of today', async () => {
  members.mockResolvedValueOnce(answer([member('today')], { partial: true }));
  members.mockResolvedValueOnce(answer([], { total: 0 }));
  render(<ClusterMembersTab clusterId="c" tenantId="t" />);
  expect(await screen.findByText('today')).toBeTruthy();
  expect(screen.getByRole('status').textContent).toContain('not counted');
  fireEvent.change(screen.getByLabelText('Members at the end of'), { target: { value: '2026-11-05' } });
  expect(await screen.findByText('This cluster had no members then.')).toBeTruthy();
  expect(screen.queryByText('today')).toBeNull();
  expect(members.mock.calls[1]![1].as_of).toBe(new Date('2026-11-05T23:59:59.999').toISOString());
});
