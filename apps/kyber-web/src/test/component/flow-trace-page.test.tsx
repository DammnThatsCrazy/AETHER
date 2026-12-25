import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const useDetail = vi.fn();
vi.mock('@kyber/features/fraud/use-fraud', () => ({
  useFlowTraces: () => ({ isLoading: false, data: [], refetch: vi.fn() }),
  useFlowTraceDetail: () => useDetail(),
  useFlowTracePaths: () => ({ isLoading: false, data: [] }),
  useFlowTraceEvidence: () => ({ isLoading: false, data: undefined, error: null }),
  useCreateFlowTrace: () => ({ isLoading: false, mutate: vi.fn() }),
}));
vi.mock('@aether/ui', async (original) => ({
  ...(await original<typeof import('@aether/ui')>()),
  useToast: () => ({ toast: { error: vi.fn(), success: vi.fn() } }),
}));
vi.mock('@kyber/features/auth', async (original) => ({
  ...(await original<typeof import('@kyber/features/auth')>()),
  useKyberScope: () => ({ tenantId: 't1' }),
}));
vi.mock('@kyber/features/permissions', () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

import { setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';
import { FlowTracePage } from '@kyber/pages/fraud/flow-trace-page';

const OLD_NOTICE = /made before transfers were counted by asset/i;
const show = (partial: boolean | null, partial_reasons: string[] = []) => {
  useDetail.mockReturnValue({
    isLoading: false, data: { id: 'x', anchor_entity_id: 'a', direction: 'downstream', partial, partial_reasons },
  });
  render(
    <MemoryRouter initialEntries={['/t/x']}>
      <Routes><Route path="/t/:traceId" element={<FlowTracePage />} /></Routes>
    </MemoryRouter>,
  );
};

describe('what a fund trace says about itself', () => {
  beforeEach(() => {
    useDetail.mockReset();
    setSelectedTenant('t1');
  });
  afterEach(() => setSelectedTenant(null));

  it('warns that an older trace may mix assets', () => {
    show(null);
    expect(screen.getByRole('status')).toHaveTextContent(OLD_NOTICE);
  });

  it('says why a trace is partial', () => {
    show(true, ['hop_limit']);
    expect(screen.getByRole('status')).toHaveTextContent(/stopped at its hop limit/);
    expect(screen.queryByText(OLD_NOTICE)).not.toBeInTheDocument();
  });

  it('says nothing for a complete trace', () => {
    show(false);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('does not warn when the trace did not load', () => {
    useDetail.mockReturnValue({ isLoading: false, data: undefined });
    render(
      <MemoryRouter initialEntries={['/t/x']}>
        <Routes><Route path="/t/:traceId" element={<FlowTracePage />} /></Routes>
      </MemoryRouter>,
    );
    expect(screen.queryByText(OLD_NOTICE)).not.toBeInTheDocument();
  });
});
