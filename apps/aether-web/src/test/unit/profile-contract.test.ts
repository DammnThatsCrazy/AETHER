import { describe, expect, it } from 'vitest';

import envelopes from '@aether-app/test/fixtures/profile360-envelopes.json';
import {
  profileActivity, profileFinancials, profileJourneyChains, profilePlatforms, profileRewards, walletAddress,
} from '@aether-app/pages/user-profile/profile-contract';

// The fixtures are the backend aggregator's own envelopes (regenerated and
// checked by tests/profile360/test_profile_contract_fixtures.py).
describe('profile page adapters read the real Profile360 envelopes', () => {
  it('platforms come from items, with event counts', () => {
    const platforms = profilePlatforms(envelopes.platforms);
    expect(platforms.map(p => p.name)).toEqual(['ios', 'web']);
    expect(platforms[0]?.eventCount).toBe(2);
  });

  it('rewards come from the lifecycle summary, per unit', () => {
    const rewards = profileRewards(envelopes.rewards);
    expect(rewards.rewardCount).toBe(1);
    expect(rewards.granted).toEqual([['USD', '5.0']]);
    expect(rewards.balance).toEqual([['USD', '5.0']]);
    expect(rewards.complete).toBe(true);
  });

  it('a truncated reward history shows no available balance', () => {
    const truncated = {
      ...envelopes.rewards,
      summary: { ...envelopes.rewards.summary, complete: false, available_balance: { points: '-100' } },
    };
    const rewards = profileRewards(truncated);
    expect(rewards.complete).toBe(false);
    expect(rewards.balance).toBeNull();
  });

  it('financial totals come from the USD summary', () => {
    const f = profileFinancials(envelopes.financials);
    expect(f.inflowUsd).toBe(Number(envelopes.financials.summary.inflow_usd));
    expect(f.outflowUsd).toBe(Number(envelopes.financials.summary.outflow_usd));
  });

  it('journey chains report no completion, never 0%', () => {
    const chains = profileJourneyChains(envelopes.journeys);
    expect(chains).toHaveLength(1);
    expect(chains[0]?.journeyCount).toBe(5);
    expect(chains[0]?.completionRate).toBeNull();
  });

  it('wallet addresses come from address', () => {
    expect(envelopes.wallets.items.map(walletAddress)).toEqual(['0xabc', 'sol123']);
  });

  it('activity counts are unknown, not zero, when session rollups are unavailable', () => {
    const a = profileActivity(envelopes.summary);
    expect(a.available).toBe(false);
    expect(a.sessions7d).toBeNull();
    expect(a.activeDays30d).toBeNull();
  });

  it('activity counts are read from the summary snapshot when available', () => {
    const a = profileActivity({ snapshot: { activity: { available: true, complete: false, sessions_7d: 3, sessions_30d: 9, active_days_30d: 6, events_30d: 120 } } });
    expect([a.sessions7d, a.sessions30d, a.activeDays30d, a.events30d, a.complete]).toEqual([3, 9, 6, 120, false]);
  });
});
