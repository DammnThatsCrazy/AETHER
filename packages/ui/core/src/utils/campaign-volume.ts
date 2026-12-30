/** Preserve decimal cents for amounts beyond Number.MAX_SAFE_INTEGER. */
export function formatCampaignUSD(value: unknown): string {
  if (typeof value === 'string' && /^\d+\.\d{2}$/.test(value)) {
    return '$' + value.replace(/\B(?=(\d{3})+\.)/g, ',');
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return value.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
}
