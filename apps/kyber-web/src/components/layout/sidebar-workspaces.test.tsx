import { describe, expect, it } from 'vitest';
import { KYBER_NAV_ITEMS, KYBER_WORKSPACES, groupNavItems } from './sidebar';
import { getSelectedTenant, setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';

describe('Kyber workspaces', () => {
  it('places every page in Fleet, Tenant, Platform or Business, in that order', () => {
    const groups = groupNavItems(KYBER_NAV_ITEMS);
    expect(groups.map(g => g.id)).toEqual(KYBER_WORKSPACES.map(w => w.id));
    const count = groups.reduce((n, g) => n + g.sections.reduce((m, s) => m + s.items.length, 0), 0);
    expect(count).toBe(KYBER_NAV_ITEMS.length);
  });

  it('names pages by what an operator is doing', () => {
    const label = (path: string) => KYBER_NAV_ITEMS.find(i => i.path === path)?.label;
    expect(label('/mission')).toBe('Fleet health');
    expect(label('/kyber-graph')).toBe('Combined graph');
    expect(label('/review')).toBe('Waiting on you');
    expect(label('/kyber-exceptions')).toBe('Stuck data');
    expect(label('/kyber-commands')).toBe('Fix it');
    expect(label('/tenant-mirror')).toBe('See it as they do');
  });

  it('keeps go-to-market tools out of the operations flow', () => {
    const business = groupNavItems(KYBER_NAV_ITEMS).find(g => g.id === 'business');
    expect(business?.sections.map(s => s.name)).toEqual(['Go to market']);
    expect(KYBER_NAV_ITEMS.filter(i => i.workspace === 'business').map(i => i.path)).toEqual([
      '/revops', '/sales-readiness', '/pricing-architecture', '/gtm-materials', '/buyer-personas', '/roi-calculators',
    ]);
  });
});

describe('selected tenant', () => {
  it('is shared and remembered, and clears', () => {
    setSelectedTenant(' tenant_a ');
    expect(getSelectedTenant()).toBe('tenant_a');
    setSelectedTenant(null);
    expect(getSelectedTenant()).toBeNull();
  });
});
