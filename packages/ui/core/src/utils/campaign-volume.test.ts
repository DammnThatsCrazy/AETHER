import { expect, it } from 'vitest';
import { formatCampaignUSD } from './campaign-volume';

it('keeps every cent of an exact amount and refuses what is no amount', () => {
  expect(formatCampaignUSD('90071992547409931.25')).toBe('$90,071,992,547,409,931.25');
  expect(formatCampaignUSD(1234.5)).toBe('$1,234.50');
  expect(formatCampaignUSD(-3)).toBe('-$3.00');
  expect(formatCampaignUSD(Number.NaN)).toBe('—');
  expect(formatCampaignUSD('12')).toBe('—');
});
