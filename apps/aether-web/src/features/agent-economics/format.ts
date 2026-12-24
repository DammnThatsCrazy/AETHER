import type { Tone } from '@aether-app/components/ae-ui';

/** Smallest units as a person reads them, worked out on digits so no amount is rounded. */
export function money(units: string, decimals: number, asset: string): string {
  const negative = units.startsWith('-');
  const digits = units.replace('-', '').padStart(decimals + 1, '0');
  const whole = digits.slice(0, digits.length - decimals).replace(/\B(?=(\d{3})+$)/g, ',');
  let part = decimals ? digits.slice(-decimals) : '';
  if (decimals > 2) part = part.replace(/0+$/, '').padEnd(2, '0');
  const amount = part ? `${whole}.${part}` : whole;
  return `${negative ? '−' : ''}${asset === 'USD' ? `$${amount}` : `${amount} ${asset}`}`;
}

export function add(...units: readonly string[]): string {
  return units.reduce((sum, u) => sum + BigInt(u), 0n).toString();
}

export function day(iso: string): string {
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
}

/** `end` is the first instant after the period, so the last day is the one before it. */
export function span(start: string, end: string): string {
  return `${day(start)} – ${day(new Date(Date.parse(end) - 1).toISOString())}`;
}

export const many = (n: number, one: string): string => `${n} ${one}${n === 1 ? '' : 's'}`;

export const words = (code: string): string => code.replace(/_/g, ' ');

export const COVERAGE: Record<string, { readonly label: string; readonly tone: Tone; readonly mark: string }> = {
  covered: { label: 'Covered', tone: 'sage', mark: '✓' },
  covered_every_period: { label: 'Covered every period', tone: 'sage', mark: '✓' },
  shortfall: { label: 'Not covered', tone: 'ember', mark: '✕' },
  unknown: { label: 'Not known yet', tone: 'amber', mark: '?' },
};

const SCOPES: Record<string, string> = { group: 'Group', org: 'Organization', actor: 'Actor', mandate: 'Job' };

/** `mandate/desk` reads "Job: desk". */
export function scopeName(scope: string): string {
  const [kind = '', ...rest] = scope.split('/');
  return `${SCOPES[kind] ?? kind}: ${rest.join('/')}`;
}
