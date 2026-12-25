import { afterEach, describe, expect, it, vi } from 'vitest';

import { renderHook, act, waitFor } from '@testing-library/react';
import { appendSteps, fetchJourneyPage, useUnifiedJourney, type JourneyStep } from '@aether-app/features/journey/use-unified-journey';
import { api } from '@aether-app/lib/api/endpoints';

const unifiedJourney = vi.spyOn(api.profile, 'unifiedJourney');

describe('fetchJourneyPage', () => {
  afterEach(() => {
    unifiedJourney.mockReset();
  });

  it('loads through the auth-aware profile API client', async () => {
    unifiedJourney.mockResolvedValue({
      steps: [{ step_id: 'step-1', activity_family: 'campaign' }],
      meta: {
        journey_id: 'journey-1',
        journey_version_id: 'version-1',
        step_count: 1,
        compiler_version: '2.0',
        quality_status: 'complete',
      },
      pagination: { has_more: false, next_cursor: null },
    });

    const result = await fetchJourneyPage('profile/with-slash', {
      family: 'campaign',
      limit: 25,
    });

    expect(unifiedJourney).toHaveBeenCalledWith('profile/with-slash', {
      limit: 25,
      family: 'campaign',
    });
    expect(result.steps).toHaveLength(1);
    expect(result.meta?.journey_id).toBe('journey-1');
  });
});

const step = (id: string, position: number) => ({ step_id: id, step_position: position, activity_family: 'web2' }) as unknown as JourneyStep;

describe('journey paging', () => {
  afterEach(() => {
    unifiedJourney.mockReset();
  });

  it('keeps one copy of each step when pages overlap', () => {
    const merged = appendSteps([step('a', 0), step('b', 1)], [step('b', 1), step('c', 2)]);
    expect(merged.map(s => s.step_id)).toEqual(['a', 'b', 'c']);
  });

  it('asks for the next page with the cursor and sends the zone with date filters', async () => {
    unifiedJourney
      .mockResolvedValueOnce({ steps: [step('a', 0)], meta: null, pagination: { has_more: true, next_cursor: 'cur-1' } })
      .mockResolvedValueOnce({ steps: [step('b', 1)], meta: null, pagination: { has_more: false, next_cursor: null } });
    const { result } = renderHook(() => useUnifiedJourney({
      profileId: 'p1', after: '2026-06-01', before: '2026-06-30', timeZone: 'Europe/Paris', limit: 1,
    }));
    await waitFor(() => expect(result.current.steps).toHaveLength(1));
    expect(unifiedJourney).toHaveBeenLastCalledWith('p1', { limit: 1, after: '2026-06-01', before: '2026-06-30', tz: 'Europe/Paris' });
    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.steps.map(s => s.step_id)).toEqual(['a', 'b']));
    expect(unifiedJourney).toHaveBeenLastCalledWith('p1', expect.objectContaining({ cursor: 'cur-1' }));
  });

  it('starts again from the first page when the journey was rebuilt between pages', async () => {
    const conflict = Object.assign(new Error('rebuilt'), { status: 409 });
    unifiedJourney
      .mockResolvedValueOnce({ steps: [step('a', 0)], meta: null, pagination: { has_more: true, next_cursor: 'cur-1' } })
      .mockRejectedValueOnce(conflict)
      .mockResolvedValueOnce({ steps: [step('x', 0)], meta: null, pagination: { has_more: false, next_cursor: null } });
    const { result } = renderHook(() => useUnifiedJourney({ profileId: 'p1', limit: 1 }));
    await waitFor(() => expect(result.current.steps).toHaveLength(1));
    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.steps.map(s => s.step_id)).toEqual(['x']));
  });
});
