import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@aether-app/features/experience-frame/use-experience-frame', () => ({
  useExperienceFrame: (request: { surfaceId: string; subject: { kind: string; id: string } }) => {
    if (request.surfaceId === 'risk360') {
      return { data: undefined, isLoading: false, error: 'risk provider timed out' };
    }
    return {
      data: {
        surfaceId: request.surfaceId,
        subject: request.subject,
        state: 'partial',
        generatedAt: '2026-11-22T10:00:00Z',
        warnings: [],
        slots: [{ id: 'summary', requirement: 'required', state: 'available', evidenceRefs: [], limitations: [], reasonCodes: [] }],
      },
      isLoading: false,
      error: null,
    };
  },
}));

import { ExperienceFrameGroup } from '@aether-app/features/experience-frame';

describe('ExperienceFrameGroup', () => {
  it('lets a long reason code wrap, so that it cannot push the page sideways', () => {
    render(<ExperienceFrameGroup frames={[]} subjectId="agent-1" title="Frames" />);
    expect(screen.getByRole('region', { name: 'Frames' })).toHaveClass('[overflow-wrap:anywhere]');
  });

  it('shows one governed frame per surface for the same subject', () => {
    render(<ExperienceFrameGroup frames={[{ surfaceId: 'agent360', kind: 'agent' }, { surfaceId: 'execution360', kind: 'agent' }]} subjectId="agent-1" />);
    expect(screen.getByRole('list', { name: 'agent360 slots' })).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'execution360 slots' })).toBeInTheDocument();
  });

  it('keeps other surfaces visible when one surface fails', () => {
    render(<ExperienceFrameGroup frames={[{ surfaceId: 'profile360', kind: 'entity' }, { surfaceId: 'risk360', kind: 'entity' }]} subjectId="p-1" />);
    expect(screen.getByRole('list', { name: 'profile360 slots' })).toBeInTheDocument();
    expect(screen.getByText('risk360 unavailable')).toBeInTheDocument();
  });

  it('renders nothing without a subject id', () => {
    const { container } = render(<ExperienceFrameGroup frames={[{ surfaceId: 'profile360', kind: 'entity' }]} subjectId="" />);
    expect(container).toBeEmptyDOMElement();
  });
});
