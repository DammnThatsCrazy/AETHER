import { FinancialTimeline } from '@aether-app/features/graph/financial-timeline';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { InvestigationPanel } from '@aether-app/features/graph/investigation-panel';
import { analysisMap, evidenceMap, intelligence, marker, type Evidence } from '@aether-app/features/graph/financial-evidence';
import { SourceLibrary } from '@aether-app/features/graph/source-library';

const investigate = vi.hoisted(() => vi.fn());
vi.mock('@aether-app/lib/api/endpoints', () => ({ api: { graphIntelligence: { investigate } } }));
const subject = { id: 'b', kind: 'agent', label: 'Bot', metadata: {} };
const person = { id: 'p', kind: 'user', label: 'Person', metadata: {} };
const row: Evidence = {
  id: 'abc', provider: 'privy', series_id: 'feed', category: 'wallet', activity: 'transfer',
  channel: 'mcp', source: { server: 's', tool: 't', integration: 'i' }, observed_at: '2026-01-01T00:00:00Z',
  received_at: '2026-01-01T00:02:00Z', public_sample: false, approximate: false, freshness: 'unknown',
  stage: 'confirmed', basis: 'source_reported', participants: [{ id:'b',kind:'agent',role:'payer' }],
  metrics: { amount: '0.0000123' }, metric_units: { amount:'ETH' }, dimensions: {},
};

it('runs a bounded comparison with explicit kinds and drops prior results on a scope change', async () => {
  const onMap = vi.fn();
  const onImport = vi.fn();
  investigate.mockResolvedValueOnce(intelligence.parse({
    reports: [row], truncated: true, state: 'partial', execution_by_aether: false, gaps: ['result_limit'],
  }));
  render(<InvestigationPanel nodes={[subject,person]} selected={subject} receipts={[]} onMap={onMap} onClose={vi.fn()} onImport={onImport}/>);
  fireEvent.change(screen.getByLabelText('Investigation'),{target:{value:'compare'}});
  expect(screen.getByText('Run investigation')).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Compare with'),{target:{value:'p'}});
  fireEvent.click(screen.getByText('Run investigation'));
  await screen.findByText('result limit');
  expect(investigate).toHaveBeenCalledWith(expect.objectContaining({
    recipe: 'compare', subject: {id:'b',kind:'agent'}, compare_to:{id:'p',kind:'human'}, limit:100,
  }));
  fireEvent.change(screen.getByLabelText('Graph perspective'),{target:{value:'flow'}});
  await waitFor(()=>expect(onMap.mock.calls[onMap.mock.calls.length - 1]?.[0]?.get('feed')?.label).toContain('0.0000123 ETH'));
  fireEvent.click(screen.getByText('Enrich from MCP'));
  expect(onImport).toHaveBeenCalledWith('b');
  fireEvent.change(screen.getByLabelText('Provider'),{target:{value:'kraken'}});
  expect(screen.queryByText('result limit')).toBeNull();
  expect(onMap).toHaveBeenLastCalledWith(undefined);
});

it('preserves conflicting evidence and limits monetary labels to matching fields', () => {
  expect(marker(row,'risk')).toBeUndefined();
  expect(marker(row,'cost')).toBeUndefined();
  expect(marker(row,'liquidity')).toBeUndefined();
  expect(marker(row,'delegation')).toBeUndefined();
  expect(evidenceMap([{...row,conflicting:true}],'quality').get('feed')?.label).toBe('Conflicting');
  expect(marker({...row,metrics:{fee:'0.25'},metric_units:{fee:'EUR'}},'cost')?.label).toBe('fee 0.25 EUR');
});

it('finds source templates by name and generates a network-specific command', async () => {
  render(<SourceLibrary/>);
  expect(screen.queryByText(/--template wallet privy/)).toBeNull();
  fireEvent.click(screen.getByText(/Browse .* source templates/));
  await screen.findByText(/--template wallet privy/);
  fireEvent.change(screen.getByLabelText('Find provider or metric'),{target:{value:'privy'}});
  fireEvent.change(screen.getByLabelText('Template network'),{target:{value:'base'}});
  expect(screen.getByText(/--template wallet privy --network base/)).toBeInTheDocument();
  expect(screen.queryByText(/--template venue kraken/)).toBeNull();
});

it('preserves metric units and microsecond order when labeling a series', () => {
  const context = { ...row, dimensions: { currency: 'USD' }, metric_units: {}, approximate: true };
  expect(marker({...context, metrics:{volume_eth:'5'}}, 'liquidity')?.label).toBe('volume_eth ≈ 5');
  expect(marker({...context, metrics:{bid:'100'}}, 'liquidity')?.label).toBe('bid ≈ 100 USD');
  const first = {...row, observed_at:'2026-01-01T00:00:00.000001Z'};
  const last = {...row, observed_at:'2026-01-01T00:00:00.000002Z',metrics:{amount:'0.12'}};
  for (const reports of [[first,last],[last,first]]) {
    expect(evidenceMap(reports,'flow').get('feed')?.label).toContain('0.12 ETH');
  }
});

it('uses the latest visible stage before looking for a perspective metric', () => {
  const settled = {
    ...row, stage: 'settled', metrics: { amount: '100', gas_cost: '2' },
    metric_units: { amount: 'USD', gas_cost: 'USD' },
  };
  const reversed = {
    ...row, id: 'later', stage: 'reversed', metrics: {}, metric_units: {},
    participants: [{ id: 'p', kind: 'human', role: 'requester' }],
    observed_at: '2026-01-02T00:00:00Z',
  };
  const other = { ...settled, series_id: 'separate', participants: [] };
  for (const events of [[settled, reversed, other], [reversed, other, settled]]) {
    const flow = evidenceMap(events, 'flow');
    expect(flow.get('feed')?.label).toBe('reversed');
    expect(flow.get('separate')?.label).toContain('settled · amount 100 USD');
    expect(flow.has('b')).toBe(false);
    expect(flow.get('p')?.label).toBe('requester');
    expect(evidenceMap(events, 'cost').has('feed')).toBe(false);
  }
  // Replaying the earlier frame or isolating the original receipt still shows its own amount.
  expect(evidenceMap([settled], 'flow').get('feed')?.label).toContain('settled · amount 100 USD');
});

it('identifies excluded cost fields by receipt instead of implying zero expense', async () => {
  investigate.mockResolvedValueOnce(intelligence.parse({
    reports: [row], truncated: false, state: 'available', execution_by_aether: false,
    groups: [{ subject, count: 1, providers: ['kraken'], instruments: [], dependencies: [],
      costs: { components: [], omitted: ['abc'], exclusions: [
        { receipt: 'abc', metric: 'fee', reasons: ['missing_unit', 'unconfirmed_stage'] },
      ] } }],
  }));
  render(<InvestigationPanel nodes={[subject]} selected={subject} receipts={[]}
    onMap={vi.fn()} onClose={vi.fn()} onImport={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('Investigation'), { target: { value: 'cost' } });
  fireEvent.click(screen.getByText('Run investigation'));
  fireEvent.click(await screen.findByText('Why amounts were excluded'));
  expect(screen.getByText('fee · missing unit, unconfirmed stage · abc')).toBeVisible();
});

it('generates a reviewed private history plan and resets symbols on a venue change', () => {
  render(<SourceLibrary/>);
  fireEvent.click(screen.getByText('Connect private account history'));
  fireEvent.change(screen.getByLabelText('Account instrument'), { target: { value: 'BTC-USD' } });
  expect(screen.getByText(/--account-plan coinbase BTC-USD/)).toBeVisible();
  fireEvent.change(screen.getByLabelText('Account history reader'), { target: { value: 'kraken' } });
  expect(screen.getByText(/--account-plan kraken XETHZUSD/)).toBeVisible();
  expect(screen.getByText(/--plan kraken.plan.json/)).toBeVisible();
});

it('continues beyond an empty scan and rechecks the previous page without caching evidence', async () => {
  const empty = intelligence.parse({ reports: [], truncated: true, state: 'partial', execution_by_aether: false,
    page_cursor: 'first', next_cursor: 'second' });
  investigate.mockResolvedValueOnce(empty).mockResolvedValueOnce({
    ...empty, reports: [row], page_cursor: 'second', next_cursor: undefined,
  }).mockResolvedValueOnce({ state: 'withheld', execution_by_aether: false, reports: [], truncated: false });
  render(<InvestigationPanel nodes={[subject]} selected={subject} receipts={[]}
    onMap={vi.fn()} onClose={vi.fn()} onImport={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('Provider'), { target: { value: 'privy' } });
  fireEvent.click(screen.getByText('Run investigation'));
  fireEvent.click(await screen.findByText('Next page'));
  await screen.findByText('Page 2');
  expect(investigate).toHaveBeenLastCalledWith(expect.objectContaining({ provider: 'privy', cursor: 'second' }));
  expect(screen.getByText(/Do not sum pages/)).toBeVisible();
  fireEvent.click(screen.getByText('Previous page'));
  await screen.findByText(/withheld/);
  expect(investigate).toHaveBeenLastCalledWith(expect.objectContaining({ provider: 'privy', cursor: 'first' }));
  expect(screen.queryByText('Next page')).toBeNull();
  expect(screen.queryByText(/0.0000123/)).toBeNull();
});

it('orders receipts, follows visible links and shows report share separately from balances', () => {
  const select = vi.fn();
  const second = {...row,id:'xyz',provider:'bybit',observed_at:'2026-01-02T00:00:00Z'};
  render(<FinancialTimeline rows={[second,row]} links={[
    {first:'abc',second:'xyz',kind:'shared_reference',basis:'shared_actor',across_sources:true,reversal:false},
    {first:'hidden',second:'xyz',kind:'prior_receipt',basis:'shared_actor',across_sources:true,reversal:true},
  ]} select={select}/>);
  fireEvent.click(screen.getByText('Explore activity across sources'));
  const points = screen.getAllByRole('button',{name:/transfer/});
  fireEvent.keyDown(points[0]!,{key:'Enter'});
  expect(select).toHaveBeenCalledWith('abc');
  fireEvent.click(screen.getByText('Flow links'));
  expect(screen.queryByText(/prior receipt/)).toBeNull();
  fireEvent.click(screen.getByText(/bybit · confirmed/));
  expect(select).toHaveBeenLastCalledWith('xyz');
  fireEvent.click(screen.getByText('Exposure'));
  expect(screen.getByLabelText('bybit report share')).toHaveAttribute('max','2');
});

it('generates history commands for a chain and an account', () => {
  render(<SourceLibrary/>);
  fireEvent.change(screen.getByLabelText('History network'),{target:{value:'solana'}});
  fireEvent.change(screen.getByLabelText('Account history reader'),{target:{value:'hyperliquid'}});
  expect(screen.getByText(/--chain-plan solana WATCH/)).toBeInTheDocument();
  expect(screen.getByText(/--account-plan hyperliquid ETH/)).toBeInTheDocument();
});

const analysed = (kind: string, sections: object, extra: object = {}) => intelligence.parse({
  reports: [row], truncated: false, state: 'available', execution_by_aether: false, gaps: [],
  analysis: { kind, method: 'How it was computed.', reports_considered: 1, sections, excluded: [], ...extra },
});

it('models a bounded price shock and labels only the actors the scenario reached', async () => {
  const onMap = vi.fn();
  investigate.mockResolvedValueOnce(analysed('propagation', {
    direct_exposure: [{ actor: 'agent:b', value_change: '-40', unit: 'USD', receipts: ['abc'] }],
    paths: [{ hop: 1, from: 'agent:b', to: 'human:p', through: 'paid_by', dependence_percent: '75', receipts: ['abc'] }],
  }, { excluded: [{ receipt: 'xyz', reasons: ['missing_unit'] }] }));
  render(<InvestigationPanel nodes={[subject,person]} selected={subject} receipts={[]} onMap={onMap} onClose={vi.fn()} onImport={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('Investigation'), { target: { value: 'propagation' } });
  expect(screen.getByText('Run investigation')).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Instrument'), { target: { value: 'ETH' } });
  fireEvent.change(screen.getByLabelText('Price change percent'), { target: { value: '-101' } });
  expect(screen.getByText('Run investigation')).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Price change percent'), { target: { value: '-20' } });
  fireEvent.click(screen.getByText('Run investigation'));
  expect(await screen.findByRole('columnheader', { name: 'dependence percent' })).toBeVisible();
  expect(investigate).toHaveBeenLastCalledWith(expect.objectContaining({ recipe: 'propagation', instrument: 'ETH', shock: '-20' }));
  const map = onMap.mock.calls[onMap.mock.calls.length - 1]?.[0];
  expect(map.get('b').label).toBe('-40 USD');
  expect(map.get('p').label).toBe('Step 1 · 75%');
  expect(screen.getByText('1 exclusions')).toBeInTheDocument();
});

it('models a provider failure and shows who has no alternative', async () => {
  const onMap = vi.fn();
  investigate.mockResolvedValueOnce(analysed('propagation', {
    affected: [
      { actor: 'agent:b', reliance: 'holding', detail: '2 ETH', share_percent: null, alternatives: [], receipts: ['abc'] },
      { actor: 'human:p', reliance: 'payments paid', detail: '75', share_percent: '75', alternatives: ['bank'], receipts: ['abc'] },
    ],
  }));
  render(<InvestigationPanel nodes={[subject,person]} selected={subject} receipts={[]} onMap={onMap} onClose={vi.fn()} onImport={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('Investigation'), { target: { value: 'propagation' } });
  fireEvent.change(screen.getByLabelText('Provider'), { target: { value: 'kraken' } });
  expect(screen.queryByLabelText('Price change percent')).toBeNull();
  fireEvent.click(screen.getByText('Run investigation'));
  expect(await screen.findByRole('columnheader', { name: 'reliance' })).toBeVisible();
  const sent = investigate.mock.calls[investigate.mock.calls.length - 1]?.[0];
  expect(sent).toMatchObject({ recipe: 'propagation', outage: 'kraken' });
  expect(sent.provider).toBeUndefined();
  expect(sent).not.toHaveProperty('shock');
  const map = onMap.mock.calls[onMap.mock.calls.length - 1]?.[0];
  expect(map.get('b')).toEqual({ label: 'Relies on this provider', color: '#fb7185' });
  expect(map.get('p')).toEqual({ label: 'Relies on this provider 75%', color: '#fbbf24' });
});

it('replays graph frames and keeps later series unlabelled', async () => {
  const onMap = vi.fn();
  investigate.mockResolvedValueOnce(analysed('replay', { changes: [] }, { frames: [
    { at: '2026-01-01T00:00:00Z', active: ['feed'], new: ['feed'], visible: ['feed'] },
    { at: '2026-01-02T00:00:00Z', active: ['late'], new: ['late'], visible: ['feed', 'late'] },
  ] }));
  render(<InvestigationPanel nodes={[subject]} selected={subject} receipts={[]} onMap={onMap} onClose={vi.fn()} onImport={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('Investigation'), { target: { value: 'replay' } });
  fireEvent.click(screen.getByText('Run investigation'));
  const slider = await screen.findByLabelText(/Replay the graph/);
  const latest = () => onMap.mock.calls[onMap.mock.calls.length - 1]?.[0];
  expect([latest().get('feed').label, latest().get('late').label]).toEqual(['Earlier activity', 'New']);
  fireEvent.change(slider, { target: { value: '1' } });
  await waitFor(() => expect(latest().has('late')).toBe(false));
  expect(latest().get('feed').label).toBe('New');
});

it('checks public sources without a subject and marks incomplete ones in the graph', async () => {
  const result = analysed('completeness', { sources: [{ provider: 'privy', integration: 'i', tool: 't', activity: 'transfer',
    issues: ['without_units', 'stale'], receipts: ['abc'] }] });
  expect(analysisMap(result, 0).get('feed')?.label).toBe('without units, stale');
  investigate.mockResolvedValueOnce(result);
  render(<InvestigationPanel nodes={[]} selected={undefined} receipts={[]} onMap={vi.fn()} onClose={vi.fn()} onImport={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('Investigation'), { target: { value: 'completeness' } });
  fireEvent.click(screen.getByText('Run investigation'));
  await screen.findByRole('region', { name: 'sources table' });
  expect(investigate).toHaveBeenLastCalledWith(expect.objectContaining({ recipe: 'completeness', subject: undefined }));
});

it('draws a bridge arrow only for a reported direction', () => {
  const crossing = (fields: object) => analysed('capital', { crossings: [
    { networks: ['base', 'solana'], state: 'complete', receipts: ['abc'], ...fields }] });
  expect(analysisMap(crossing({ from_network: 'solana', to_network: 'base' }), 0).get('feed')?.label).toBe('solana → base complete');
  const unknown = analysisMap(crossing({ from_network: null, to_network: null }), 0).get('feed')?.label;
  expect(unknown).toBe('base and solana · direction not reported · complete');
});

it('offers a command for each connector type', () => {
  render(<SourceLibrary/>);
  fireEvent.change(screen.getByLabelText('Connector type'), { target: { value: 'positions' } });
  expect(screen.getByText(/--position-plan hyperliquid positions/)).toBeInTheDocument();
  expect(screen.getByText(/--plan positions.plan.json/)).toBeInTheDocument();
});
