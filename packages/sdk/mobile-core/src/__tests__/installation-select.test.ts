import { describe, expect, it } from 'vitest';

import type { MobileInstallation } from '@olympuslabs/aether-shared';

import {
  INSTALLATION_RECEIPT_KEY,
  parseInstallationReceipt,
  selectOwnInstallation,
} from '../installation-select';

function inst(overrides: Partial<MobileInstallation>): MobileInstallation {
  return {
    id: 'inst_a',
    principal_id: 'user_1',
    tenant_id: 'tenant_1',
    app_kind: 'aether',
    platform: 'ios',
    bundle_id: 'com.olympuslabs.aether',
    environment: 'production',
    trust_state: 'trusted',
    created_at: '2026-01-01T00:00:00Z',
    revoked_at: null,
    ...overrides,
  };
}

const receipt = {
  id: 'inst_b',
  principalId: 'user_1',
  tenantId: 'tenant_1',
  platform: 'ios' as const,
};

describe('selectOwnInstallation', () => {
  it('exports the secure-store receipt key', () => {
    expect(INSTALLATION_RECEIPT_KEY).toBe('aether.installation_receipt');
  });

  it('picks the receipt id even when it is listed second', () => {
    const list = [inst({ id: 'inst_a' }), inst({ id: 'inst_b' })];
    expect(
      selectOwnInstallation(list, { appKind: 'aether', environment: 'production', receipt })?.id,
    ).toBe('inst_b');
  });

  it('returns null when the receipt principal does not match', () => {
    const list = [inst({ id: 'inst_b', principal_id: 'user_2' })];
    expect(
      selectOwnInstallation(list, { appKind: 'aether', environment: 'production', receipt }),
    ).toBeNull();
  });

  it('returns null when the receipt tenant or platform does not match', () => {
    expect(
      selectOwnInstallation([inst({ id: 'inst_b', tenant_id: 'tenant_2' })], {
        appKind: 'aether',
        environment: 'production',
        receipt,
      }),
    ).toBeNull();
    expect(
      selectOwnInstallation([inst({ id: 'inst_b', platform: 'android' })], {
        appKind: 'aether',
        environment: 'production',
        receipt,
      }),
    ).toBeNull();
  });

  it('never falls back to another installation when the receipt id is missing', () => {
    const list = [inst({ id: 'inst_a' })];
    expect(
      selectOwnInstallation(list, { appKind: 'aether', environment: 'production', receipt }),
    ).toBeNull();
  });

  it('returns null without a receipt when two active installations of the kind exist', () => {
    const list = [inst({ id: 'inst_a' }), inst({ id: 'inst_b' })];
    expect(selectOwnInstallation(list, { appKind: 'aether', environment: 'production' })).toBeNull();
  });

  it('returns the sole active installation without a receipt', () => {
    const list = [inst({ id: 'inst_a' }), inst({ id: 'inst_k', app_kind: 'kyber' })];
    expect(
      selectOwnInstallation(list, { appKind: 'aether', environment: 'production', receipt: null })?.id,
    ).toBe('inst_a');
  });

  it('rejects revoked sole installation', () => {
    expect(
      selectOwnInstallation([inst({ revoked_at: '2026-02-01T00:00:00Z' })], {
        appKind: 'aether',
        environment: 'production',
      }),
    ).toBeNull();
    expect(
      selectOwnInstallation([inst({ trust_state: 'revoked' })], {
        appKind: 'aether',
        environment: 'production',
      }),
    ).toBeNull();
    expect(
      selectOwnInstallation([inst({ id: 'inst_b', revoked_at: '2026-02-01T00:00:00Z' })], {
        appKind: 'aether',
        environment: 'production',
        receipt,
      }),
    ).toBeNull();
  });

  it('never chooses another app kind', () => {
    const list = [inst({ id: 'inst_k', app_kind: 'kyber' })];
    expect(selectOwnInstallation(list, { appKind: 'aether', environment: 'production' })).toBeNull();
    expect(
      selectOwnInstallation([inst({ id: 'inst_b', app_kind: 'kyber' })], {
        appKind: 'aether',
        environment: 'production',
        receipt,
      }),
    ).toBeNull();
  });

  it('filters by environment and, when given, bundle id', () => {
    expect(
      selectOwnInstallation([inst({ environment: 'staging' })], {
        appKind: 'aether',
        environment: 'production',
      }),
    ).toBeNull();
    expect(
      selectOwnInstallation([inst({})], {
        appKind: 'aether',
        environment: 'production',
        bundleId: 'com.other.app',
      }),
    ).toBeNull();
  });
});

describe('parseInstallationReceipt', () => {
  it('parses a stored receipt', () => {
    expect(parseInstallationReceipt(JSON.stringify(receipt))).toEqual(receipt);
  });

  it('returns null for absent or malformed values', () => {
    expect(parseInstallationReceipt(null)).toBeNull();
    expect(parseInstallationReceipt('not json')).toBeNull();
    expect(parseInstallationReceipt(JSON.stringify({ id: 'x' }))).toBeNull();
    expect(
      parseInstallationReceipt(JSON.stringify({ ...receipt, platform: 'windows' })),
    ).toBeNull();
  });
});
