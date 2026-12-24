import { EXPERIENCE360_SURFACES } from '../src/experience360-catalog.mjs';

// Deterministic server-shaped 360 frame for adapter tests. The adapter must
// return exactly this object: partial, unknown, degraded, and stale slot states
// and every evidence/limitation field are the server's, not the adapter's.
// Like the server, it answers with exactly the requested slots (or the whole
// catalog when none are named): the four slots below carry their own states,
// any other slot reads unknown.
export function frameFor(body) {
  const crafted = Object.fromEntries(craftedSlots().map((slot) => [slot.id, slot]));
  const ids = body.requestedSlotIds ?? EXPERIENCE360_SURFACES[body.surfaceId]?.slots ?? Object.keys(crafted);
  return {
    surfaceId: body.surfaceId,
    tenantId: 'tenant-from-auth',
    subject: body.subject,
    surfaceCatalogVersion: '0.2.0',
    contractVersion: '1.0.0',
    generatedAt: '2026-10-29T12:00:00Z',
    ...(body.asOf !== undefined ? { asOf: body.asOf } : {}),
    state: 'partial',
    slots: ids.map((id) => crafted[id] ?? {
      id,
      requirement: 'optional',
      state: 'unknown',
      policyDisposition: { state: 'allowed' },
      limitations: [],
      reasonCodes: ['no_projection_data'],
    }),
    degradation: { degraded: true, reasonCodes: ['freshness_exceeded'] },
    warnings: ['partial_frame'],
    ownsCanonicalTruth: false,
  };
}

function craftedSlots() {
  return [
      {
        id: 'identity_spine',
        requirement: 'required',
        state: 'available',
        content: { display: 'Example agent' },
        provenance: [{ projectionId: 'profile360', tenantId: 'tenant-from-auth', evidenceRefs: ['ev-1'] }],
        evidenceRefs: ['ev-1'],
        policyDisposition: { state: 'allowed' },
        limitations: [],
        reasonCodes: [],
      },
      {
        id: 'agent_delegations',
        requirement: 'optional',
        state: 'unknown',
        policyDisposition: { state: 'allowed' },
        limitations: ['no_observation_source_bound'],
        reasonCodes: ['projection_unbound'],
      },
      {
        id: 'risk_summary',
        requirement: 'optional',
        state: 'degraded',
        content: { level: 'indeterminate' },
        evidenceRefs: ['ev-2'],
        provenance: [{ projectionId: 'risk360', tenantId: 'tenant-from-auth', evidenceRefs: ['ev-2'] }],
        policyDisposition: { state: 'allowed' },
        limitations: ['source_stale'],
        reasonCodes: ['freshness_exceeded'],
      },
      {
        id: 'entity_identity',
        requirement: 'optional',
        state: 'suppressed',
        policyDisposition: { state: 'denied', reasonCodes: ['scope_missing'] },
        limitations: [],
        reasonCodes: ['policy_denied'],
      },
  ];
}
