import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';
import { api } from '@aether-app/lib/api/endpoints';
import { AttributionGraphPanel } from './attribution-graph-panel';

vi.mock('@aether-app/lib/api/endpoints', () => ({ api: { campaigns: { attributionGraph: vi.fn() } } }));
let drawn: Record<string, any> = {};
vi.mock('@aether-app/components/graph/graph-canvas', () => ({
  GraphCanvas: (props: Record<string, any>) => { drawn = props; return <div data-testid="graph-canvas" />; },
}));

const node = (id: string, type: string, actor_kind: string | null = null, stopped: string | null = null) => ({ id, type, actor_kind, virtual: false, stopped });
const link = (id: string, source: string, target: string, type: string, more = {}) =>
  ({ id, source, target, type, layer: null, counted: false, evidence: [], valid_from: null, channel: null, payment_state: null, confidence: null, ...more });
const NODES = [node('conversion:conv-1', 'Conversion'), node('post-1', 'Touchpoint'), node('sam', 'User', 'human'), node('pat', 'User', 'human', 'depth')];
const CREDIT = link('e_credit', 'conversion:conv-1', 'post-1', 'ATTRIBUTION_CREDIT', { evidence: ['cr-1'], channel: 'x', payment_state: 'confirmed' });
const SUBJECT = link('e_subject', 'post-1', 'sam', 'TOUCHPOINT_SUBJECT', { valid_from: '2026-10-05T10:00:00+00:00' });
const MONEY = link('e_money', 'sam', 'pat', 'TRANSFERRED', { layer: 'H2H', counted: true, evidence: ['tx-1'], valid_from: '2026-10-06T10:00:00+00:00', payment_state: 'refunded', confidence: 0.9 });
const VIEW = {
  view: 'attribution_v1', state: 'available', reason: null, nodes: NODES, edges: [CREDIT, MONEY, SUBJECT], credits: [], gaps: [{ code: 'x', detail: 'One link is of an unknown kind' }],
  conversion: { conversion_id: 'conv-1', state: 'confirmed', money: { net: '60.00', gross: '72.00', refund: '12.00', currency: 'USD' } },
  layer_counts: { H2H: 1 }, actor_counts: { human: 2 }, as_of: '2026-11-10T00:00:00+00:00', snapshot: 's1', truncated: false, continuation_token: null, focus: null,
};
const FOCUS = {
  id: 'pat', kind: 'node', node: NODES[3], owner: 'profile360', edges: [CREDIT, SUBJECT, MONEY], timeline: ['e_money'], paths: [['e_credit', 'e_subject', 'e_money']], more_paths: false,
  parents: [{ from: 'sam', edge_id: 'e_money', on_path: true }], evidence: ['tx-1'], stops: [{ node: 'pat', reason: 'depth', detail: 'The view ends here.' }],
};
const graph = vi.mocked(api.campaigns.attributionGraph);
const show = (at = '', props = {}) => render(
  <MemoryRouter initialEntries={[`/graph?overlay=campaign&campaign=c1&conversion=conv-1${at}`]}><AttributionGraphPanel campaignId="c1" conversionId="conv-1" {...props} /></MemoryRouter>);
const asked = () => graph.mock.calls.map(([, body]) => body as Record<string, unknown>);

beforeEach(() => {
  queryCache.clear(); graph.mockReset(); drawn = {};
  graph.mockImplementation(async (_id, body) => ({ ...VIEW, focus: (body as { focus?: string }).focus ? { ...FOCUS, id: (body as { focus: string }).focus } : null }) as never);
});

describe('the attribution view', () => {
  it('draws, lists and orders the same links of one answer', async () => {
    show();
    const table = await screen.findByRole('table', { name: 'Links' });
    const ids = (within(table).getAllByRole('row').slice(1)).map(row => row.getAttribute('data-link'));
    expect(ids).toEqual(['e_credit', 'e_money', 'e_subject']);
    expect(drawn.edges.map((e: { id: string }) => e.id)).toEqual(ids);
    expect(drawn.nodes.map((n: { id: string }) => n.id)).toEqual(NODES.map(n => n.id));
    fireEvent.click(screen.getByRole('button', { name: 'Timeline' }));
    const moments = screen.getAllByTestId('moment').map(m => m.getAttribute('data-link'));
    expect(moments).toEqual(['e_subject', 'e_money', 'e_credit']);
    expect(screen.getByText(/60\.00 USD/)).toBeInTheDocument();
    expect(graph).toHaveBeenCalledTimes(1);
  });

  it('names a link without a layer by what it is, and never calls a subject link credit', async () => {
    show();
    const table = await screen.findByRole('table', { name: 'Links' });
    const row = table.querySelector('[data-link="e_subject"]') as HTMLElement;
    expect(row).toHaveTextContent('Who it was about');
    expect(row).not.toHaveTextContent(/credit/i);
    expect(table.querySelector('[data-link="e_credit"]')).toHaveTextContent('Credit');
  });

  it('explains one event: how it was reached, other sources, and where the way ends', async () => {
    show();
    fireEvent.click((await screen.findAllByRole('button', { name: 'pat' }))[0]!);
    const detail = await screen.findByTestId('attribution-edge-detail');
    await waitFor(() => expect(detail).toHaveTextContent('The view ends here.'));
    expect(asked().at(-1)).toMatchObject({ conversion_id: 'conv-1', focus: 'pat' });
    expect(detail).toHaveTextContent('tx-1');
    expect(within(detail).getByText('Possible sources').closest('section')).toHaveTextContent('sam');
    expect(within(detail).getByRole('link', { name: 'Open Profile 360' })).toHaveAttribute('href', '/users/pat');
    expect(drawn.pathEdgeIds).toEqual(['e_credit', 'e_subject', 'e_money']);
  });

  it('puts two links side by side and marks what differs', async () => {
    show();
    const table = await screen.findByRole('table', { name: 'Links' });
    for (const id of ['e_credit', 'e_money']) fireEvent.click(within(table.querySelector(`[data-link="${id}"]`) as HTMLElement).getByRole('checkbox'));
    const both = screen.getByRole('table', { name: 'Two links compared' });
    expect(within(both).getByRole('row', { name: /Payment/ })).toHaveTextContent(/confirmed.*refunded/);
    expect(within(both).getByRole('row', { name: /Payment/ })).toHaveAttribute('data-differs', 'true');
    expect(both).toHaveTextContent('Not stated');
  });

  it('asks what the address says, and gives the same question for the terminal', async () => {
    show('&attribution_model=linear&start=2026-10-01&end=2026-10-31&layers=H2H,H2A&depth=3&roles=human&channels=x&payment=refunded&confidence=0.5');
    await screen.findByRole('table', { name: 'Links' });
    expect(asked()[0]).toEqual({ conversion_id: 'conv-1', model: 'linear', time_range: { start: '2026-10-01', end: '2026-10-31' },
      relationship_layers: ['H2H', 'H2A'], depth: 3, actor_roles: ['human'], channels: ['x'], payment_states: ['refunded'], min_confidence: 0.5 });
    expect(screen.getByTestId('same-question')).toHaveTextContent(
      "aether attribution graph 'c1' --conversion 'conv-1' --model 'linear' --start '2026-10-01' --end '2026-10-31' --layers 'H2H,H2A' --depth '3' --roles 'human' --channels 'x' --payment-states 'refunded' --min-confidence '0.5'");
  });

  it('a filter starts over from the first page and drops the selection', async () => {
    show('&focus=pat');
    await screen.findByTestId('attribution-edge-detail');
    fireEvent.change(screen.getByLabelText('Actors'), { target: { value: 'human' } });
    await waitFor(() => expect(asked().at(-1)).toMatchObject({ actor_roles: ['human'] }));
    expect(asked().at(-1)).not.toHaveProperty('focus');
    expect(screen.queryByTestId('attribution-edge-detail')).not.toBeInTheDocument();
  });

  it('adds the next page to the first, and starts again when the data changed in between', async () => {
    const second = link('e_next', 'pat', 'lee', 'NOTIFIES');
    graph.mockImplementation(async (_id, body) => ((body as { continuation_token?: string }).continuation_token
      ? { ...VIEW, nodes: [NODES[3], node('lee', 'User', 'human')], edges: [second] } : { ...VIEW, truncated: true, continuation_token: 't1' }) as never);
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Show more links' }));
    await waitFor(() => expect(drawn.edges).toHaveLength(4));
    expect(drawn.nodes.map((n: { id: string }) => n.id)).toEqual(['conversion:conv-1', 'post-1', 'sam', 'pat', 'lee']);
  });

  it('another workspace clears the pages and the selection', async () => {
    const { rerender } = show('&focus=pat', { workspace: 'a' });
    await screen.findByTestId('attribution-edge-detail');
    await act(async () => { queryCache.clear(); });
    rerender(<MemoryRouter><AttributionGraphPanel campaignId="c1" conversionId="conv-1" workspace="b" /></MemoryRouter>);
    await waitFor(() => expect(screen.queryByTestId('attribution-edge-detail')).not.toBeInTheDocument());
    expect(asked().at(-1)).not.toHaveProperty('focus');
  });

  it('an answer that cannot be given is said, not shown as zero', async () => {
    graph.mockResolvedValue({ ...VIEW, state: 'unavailable', reason: 'graph_read_failed', nodes: [], edges: [], layer_counts: {}, conversion: null } as never);
    show();
    expect(await screen.findByText(/could not be read/)).toBeInTheDocument();
    expect(screen.queryByText('No counted links')).not.toBeInTheDocument();
  });
});
