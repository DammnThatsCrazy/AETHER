import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { TradingActivity, type TradingActivityItem } from './trading-activity';

const item: TradingActivityItem = {
  observation_id: 'obs-1',
  kind: 'order_submitted',
  observed_at: '2026-12-01T10:00:00Z',
  provider: 'phantom',
  market_family: 'web3',
  mode: 'paper',
  roles: ['actor'],
  actor: { kind: 'agent', id: 'agent-1' },
  principal: { kind: 'human', id: 'user-7' },
  instrument: 'SOL/USDC',
  route: [
    { role: 'wallet_app', status: 'known', platform: { platform_id: 'phantom', display_name: 'Phantom' } },
    { role: 'aggregator', status: 'known', platform: { platform_id: 'jupiter', display_name: 'Jupiter' } },
    { role: 'pool', status: 'unknown', key: 'raydium-x' },
  ],
  consistency: { status: 'inconsistent' },
};

describe('TradingActivity', () => {
  it('renders reported rows with their route, mode and a failing-gate marker', () => {
    const html = renderToStaticMarkup(<TradingActivity state="available" items={[item]} suppressed={2} truncated />);
    expect(html).toContain('order submitted');
    expect(html).toContain('Phantom');
    expect(html).toContain('Jupiter');
    expect(html).toContain('raydium-x (unknown)');
    expect(html).toContain('Approved with failing gate');
    expect(html).toContain('agent-1 for user-7');
    expect(html).toContain('2 hidden by consent');
    expect(html).toContain('Aether never executes trades');
  });

  it('never presents an unavailable read as no trading', () => {
    const html = renderToStaticMarkup(<TradingActivity state="unavailable" items={[]} reason="store_unavailable" />);
    expect(html).toContain('Trading activity unavailable');
    expect(html).toContain('does not mean there was no trading');
    expect(html).not.toContain('No reported trading');
  });

  it('distinguishes consent suppression from an empty history', () => {
    expect(renderToStaticMarkup(<TradingActivity state="suppressed" items={[]} />)).toContain('consent');
    expect(renderToStaticMarkup(<TradingActivity state="empty" items={[]} />)).toContain('No reported trading');
  });
});
