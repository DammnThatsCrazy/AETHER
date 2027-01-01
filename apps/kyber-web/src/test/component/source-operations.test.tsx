import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ThemeProvider } from '@aether/ui';
import { api, type SourceInventoryView, type SourceOperationsView } from '@kyber/lib/api';
import { SourceOperations } from '@kyber/pages/system-sources/source-operations';

vi.mock('@kyber/lib/api', () => ({
  api: { admin: { kyber: { sources: { inventory: vi.fn(), operations: vi.fn(), snapshots: vi.fn(), reconciliation: vi.fn() } } } },
}));

const sources = api.admin.kyber.sources;

const INVENTORY: SourceInventoryView = {
  scope: 't1', count: 1, complete: true, systems: { provider_connection: { status: 'read', count: 1 }, native_connector: { status: 'unavailable' } },
  items: [{ source_id: 'provider_connection:c1', provider: 'shopify', capability: 'orders.read', hosting: 'aether', state: 'connected',
    last_activity_at: null, rights: [{ rights_source: 'provider-account:c1:a', grant: 'recorded' }],
    accounts: [{ account_id: 'shop-1', last_run: { status: 'failed', completed_at: null, records_received: 5, records_rejected: 2, safe_error_code: 'rate_limited', reconciliation_status: 'drift' } }],
    streams: [{ stream: 'local-feed', health: { status: 'silent', reported_at: '2026-12-30T00:00:00Z', through: null, target: null, failures: 0, late: 1, new_source_fields: 0, schema_breaks: 0 } }] }],
};

const OPERATIONS: SourceOperationsView = {
  scope: 't1', read_at: '2027-01-01T00:00:00Z',
  recovery: {
    jobs: { status: 'read', types: { 'ingestion.replay': { by_state: { running: 1 } } }, complete: true },
    event_outbox: { status: 'unavailable' },
    provider_syncs: { status: 'read', by_state: { completed: 4 }, drift: 1, complete: true },
    agent_graph: { status: 'read', by_state: {}, complete: true },
  },
  corrections: { financial_reports: { status: 'read', reports_read: 9, corrections: 2, replaced: 2, graph_shows_replaced: 0, complete: false } },
  withdrawals: { clean_up: { status: 'read', by_state: { blocked: 1 }, open_by_component: { graph: 1 }, oldest_open_at: null, complete: true } },
  impact: { status: 'read', sources: [{ source_id: 'provider_connection:c1', events: 12, semantic_facts: 11, events_in_graph: 3, graph_records: 7 }],
    events_read: 12, events_in_cold_storage: 0, complete: true },
};

const show = () => fireEvent.click(screen.getByRole('button', { name: 'Show' }));

describe('SourceOperations', () => {
  beforeEach(() => {
    vi.mocked(sources.inventory).mockReset().mockResolvedValue(INVENTORY);
    vi.mocked(sources.operations).mockReset().mockResolvedValue(OPERATIONS);
    vi.mocked(sources.snapshots).mockReset().mockResolvedValue({ items: ['2026-12-31T00:10:00Z', '2026-12-30T00:10:00Z'], count: 2, schedule_enabled: false });
    vi.mocked(sources.reconciliation).mockReset().mockResolvedValue({ since: '', until: '', bronze_rows: 30, facts_missing: 3, without_meaning: 1, externalized: 0, refused: 4, more: 1 });
    render(<ThemeProvider><SourceOperations /></ThemeProvider>);
  });

  it('reads nothing until asked, then shows one tenant', async () => {
    expect(sources.inventory).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/Tenant ID/), { target: { value: ' t1 ' } });
    show();
    expect(await screen.findByText('shopify · orders.read')).toBeTruthy();
    expect(sources.inventory).toHaveBeenCalledWith('t1', undefined);
    expect(sources.operations).toHaveBeenCalledWith('t1');
    expect(screen.getByText('running 1')).toBeTruthy();
    expect(screen.getByText('drift 1')).toBeTruthy();
    expect(screen.getByText('graph shows 0 replaced')).toBeTruthy();
    expect(screen.getByText('blocked 1')).toBeTruthy();
    expect(screen.getByText('11')).toBeTruthy();
    expect(sources.reconciliation).toHaveBeenCalledWith('t1');
    expect(screen.getByText('missing 3')).toBeTruthy();
    expect(screen.getByText('first rows only')).toBeTruthy();
    expect(screen.getByText(/Days kept: 2.*switched off/)).toBeTruthy();
    expect(screen.getByText('Accounts 1, streams 1')).toBeTruthy();
    expect(screen.getByText('last run failed')).toBeTruthy();
    expect(screen.getByText('silent')).toBeTruthy();
    expect(screen.getByText('late 1')).toBeTruthy();
  });

  it('says what could not be read instead of showing zeros', async () => {
    show();
    expect(await screen.findByText('could not be read')).toBeTruthy();
    expect(screen.getByText('Could not be read: native_connector.')).toBeTruthy();
    expect(screen.getByText('newest rows only')).toBeTruthy();
  });

  it('keeps the rest when facts and history cannot be read', async () => {
    vi.mocked(sources.reconciliation).mockRejectedValue(new Error('503'));
    vi.mocked(sources.snapshots).mockRejectedValue(new Error('503'));
    show();
    expect(await screen.findByText('Daily history could not be read.')).toBeTruthy();
    expect(screen.getAllByText('could not be read')).toHaveLength(2);
    expect(screen.queryByText(/^missing/)).toBeNull();
    expect(screen.getByText('shopify · orders.read')).toBeTruthy();
  });

  it('shows an earlier day from its snapshot, without the present operations', async () => {
    vi.mocked(sources.inventory).mockResolvedValue({ ...INVENTORY, taken_at: '2026-12-30T00:10:00Z' });
    fireEvent.change(screen.getByLabelText(/End of day/), { target: { value: '2026-12-30' } });
    show();
    expect(await screen.findByText(/· kept/)).toBeTruthy();
    expect(sources.inventory).toHaveBeenCalledWith(undefined, '2026-12-30T23:59:59Z');
    expect(sources.operations).not.toHaveBeenCalled();
    expect(screen.queryByText('Recovery')).toBeNull();
  });

  it('reports a failed read and keeps nothing of the last scope', async () => {
    show();
    await screen.findByText('shopify · orders.read');
    vi.mocked(sources.inventory).mockRejectedValue(new Error('offline'));
    show();
    expect(await screen.findByText('Unable to load this scope')).toBeTruthy();
    await waitFor(() => expect(screen.queryByText('shopify · orders.read')).toBeNull());
  });
});
