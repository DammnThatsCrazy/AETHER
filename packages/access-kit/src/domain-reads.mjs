import * as z from 'zod/v4';

import { AccessApiError, requestAether } from './api.mjs';
import {
  CONTROL_CHARACTERS,
  EXPERIENCE360_FRAME_PATH,
  frameContractViolationCodes,
  isFrameForRequest,
  isRealRfc3339,
  MAX_EXPERIENCE360_SUBJECT_ID_LENGTH,
} from './experience360.mjs';
import { normalizeInteractionOutcome } from './interaction.mjs';

// Workstream C domain reads: ad sources, campaigns and AI visibility. Each
// calls an existing tenant route and projects its response here, so the kit
// returns only what an agent needs. None of them triggers a sync or probe.

const MASK = '••••';

export function maskAccount(value) {
  if (value === null || value === undefined) return null;
  const text = String(value);
  if (text.length === 0) return null;
  return text.length <= 4 ? MASK : `${MASK}${text.slice(-4)}`;
}

const nullableString = (value) => (typeof value === 'string' ? value : null);
const nonNegative = (value) => (Number.isInteger(value) && value >= 0 ? value : 0);

// ── Ad sources ───────────────────────────────────────────────────────────

export const adSourcesInput = z.object({}).strict();

function projectAdSource(row) {
  return {
    family: String(row.platform ?? row.connector_type ?? ''),
    account: maskAccount(row.account_id),
    account_masked: true,
    state: nullableString(row.status),
    enabled: row.enabled === true,
    health_status: nullableString(row.health_status),
    last_sync_at: nullableString(row.last_sync_at),
    last_success_at: nullableString(row.last_success_at),
    next_sync_at: nullableString(row.next_sync_at),
    error_count: nonNegative(row.error_count),
  };
}

export function projectAdSources(data = {}) {
  const rows = Array.isArray(data.items) ? data.items : [];
  const items = rows.filter((row) => row && row.is_ad_platform === true).map(projectAdSource);
  const active = items.filter((item) => item.enabled).length;
  const families = [...new Set(items.map((item) => item.family))].sort();
  const sourceStatus = nullableString(data.source_status);
  return {
    items,
    counts: { total: items.length, active, disabled: items.length - active, ad_families: families.length },
    ad_families: families,
    source_status: sourceStatus,
    degraded: sourceStatus === 'missing',
  };
}

export async function getAdSources(_input, env = process.env) {
  const result = await requestAether('/v1/campaign-sources/overview', undefined, env);
  return { ...result, data: projectAdSources(result.data) };
}

// ── Campaigns ────────────────────────────────────────────────────────────

export const campaignsListInput = z.object({
  limit: z.number().int().min(1).max(200).optional(),
  cursor: z.string().min(1).max(512).optional(),
  status: z.string().trim().min(1).max(64).optional(),
  channel: z.string().trim().min(1).max(64).optional(),
}).strict();

const CAMPAIGN_FIELDS = [
  'campaign_id', 'name', 'channel', 'status', 'origin', 'start_date', 'end_date', 'budget_usd', 'utm_params',
  'created_at', 'updated_at',
];

// A fixed field list: the registry view also carries tenant_id and free-form
// properties (spread onto the row), neither of which an agent needs.
function projectCampaign(row) {
  return Object.fromEntries(CAMPAIGN_FIELDS.map((key) => {
    const value = row?.[key];
    if (key === 'utm_params') {
      const params = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
      return [key, Object.fromEntries(Object.entries(params).filter(([, v]) => typeof v === 'string'))];
    }
    if (key === 'budget_usd') return [key, typeof value === 'number' && Number.isFinite(value) ? value : null];
    return [key, typeof value === 'string' ? value : null];
  }));
}

export async function listCampaigns(input, env = process.env) {
  const result = await requestAether('/v1/campaigns', input, env, { bareResponse: true });
  const rows = Array.isArray(result.data?.data) ? result.data.data : [];
  const pagination = result.data?.pagination ?? {};
  const nextCursor = typeof pagination.next_cursor === 'string' ? pagination.next_cursor : null;
  return {
    ...result,
    data: { campaigns: rows.map(projectCampaign), next_cursor: nextCursor, has_more: nextCursor !== null },
  };
}

// Campaign 360 slots audited for agent use. The frame route binds each of
// them to whole projection sections, and the shared `state` section carries
// every Campaign 360 slot's domain context (conversions, journeys,
// attribution); the kit trims those, the tenant scope and touchpoints out.
export const CAMPAIGN360_OFFERED_SLOTS = Object.freeze(['campaign_identity', 'source_classification', 'signal_sources']);

export const campaignsShowInput = z.object({
  campaign_id: z.string().min(1).max(MAX_EXPERIENCE360_SUBJECT_ID_LENGTH)
    .refine((value) => value === value.trim() && !CONTROL_CHARACTERS.test(value), {
      message: 'Campaign IDs must not have surrounding whitespace or control characters.',
    }),
  slots: z.array(z.enum(CAMPAIGN360_OFFERED_SLOTS)).min(1).max(CAMPAIGN360_OFFERED_SLOTS.length)
    .refine((slots) => new Set(slots).size === slots.length, { message: 'Slots must be unique.' })
    .optional(),
  as_of: z.string().max(64).refine(isRealRfc3339, {
    message: 'as_of must be an RFC 3339 timestamp with a timezone.',
  }).optional(),
}).strict();

const offeredSlot = (id) => CAMPAIGN360_OFFERED_SLOTS.includes(id);
const isRecord = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

function withoutTenant(value) {
  if (!isRecord(value)) return value;
  const { tenantId: _tenantId, tenantScope: _tenantScope, ...rest } = value;
  return rest;
}

function trimSection(section) {
  if (!isRecord(section) || !isRecord(section.content)) return section;
  const { content } = section;
  if (section.sectionId === 'state') {
    return {
      ...section,
      content: {
        ...(content.temporalScope ? { temporalScope: content.temporalScope } : {}),
        slots: (Array.isArray(content.slots) ? content.slots : []).filter((slot) => offeredSlot(slot?.id)),
        domainContexts: Object.fromEntries(Object.entries(isRecord(content.domainContexts) ? content.domainContexts : {})
          .filter(([key]) => offeredSlot(key))),
      },
    };
  }
  if (section.sectionId === 'summary') return { ...section, content: withoutTenant(content) };
  if (section.sectionId === 'evidence') {
    const { touchpoints: _touchpoints, ...rest } = content;
    return { ...section, content: withoutTenant(rest) };
  }
  return null;
}

function trimClaims(claims) {
  return (Array.isArray(claims) ? claims : []).filter((claim) => !Array.isArray(claim?.domainSlotIds)
    || claim.domainSlotIds.some(offeredSlot));
}

function trimSlot(slot) {
  const content = isRecord(slot.content)
    ? {
      ...slot.content,
      sections: (Array.isArray(slot.content.sections) ? slot.content.sections : []).map(trimSection).filter(Boolean),
      claims: trimClaims(slot.content.claims),
    }
    : slot.content;
  return {
    ...slot,
    ...(slot.content !== undefined ? { content } : {}),
    ...(Array.isArray(slot.provenance) ? { provenance: slot.provenance.map(withoutTenant) } : {}),
  };
}

export function trimCampaignFrame(frame) {
  const { tenantId: _tenantId, ...rest } = frame;
  return { ...rest, slots: frame.slots.filter((slot) => offeredSlot(slot?.id)).map(trimSlot) };
}

export async function showCampaign({ campaign_id: campaignId, slots, as_of: asOf }, env = process.env) {
  const body = {
    surfaceId: 'campaign360',
    subject: { kind: 'campaign', id: campaignId },
    requestedSlotIds: [...(slots ?? CAMPAIGN360_OFFERED_SLOTS)],
    ...(asOf !== undefined ? { asOf } : {}),
  };
  const result = await requestAether(EXPERIENCE360_FRAME_PATH, undefined, env, {
    method: 'POST', operation: 'query', body, bareResponse: true,
  });
  if (!isFrameForRequest(result.data, body)) {
    const codes = frameContractViolationCodes(result.data, body);
    throw new AccessApiError(`Aether API returned an unexpected 360 frame response${codes.length ? ` (${codes.join(', ')})` : ''}.`, {
      requestId: result.requestId,
      interaction: normalizeInteractionOutcome({
        operation: 'query', httpStatus: result.interaction.http_status,
        requestId: result.requestId, responseOk: true, contractError: true,
      }),
    });
  }
  return { ...result, data: trimCampaignFrame(result.data) };
}

// ── AI visibility ────────────────────────────────────────────────────────
// Stored results only: these reads never start a probe run. The routes are
// mounted only when AI visibility is enabled, so a 404 usually means it is off.

const setId = z.string().trim().min(1).max(128);

export const visibilityOverviewInput = z.object({
  set_id: setId.optional(),
  days: z.number().int().min(1).max(365).optional(),
}).strict();

export const visibilityGapsInput = z.object({ set_id: setId }).strict();

const VISIBILITY_BASIS = Object.freeze({
  synthetic_probes: 'Synthetic probes: Aether asked AI engines a question set; answers are model output, not real users.',
  first_party_referrals: 'First-party: visits your own analytics attributed to AI assistants.',
  site_checks: 'Site checks: Aether crawled your own pages and listings.',
  gaps: 'Derived: gaps found by combining the probes, site checks and listings above.',
});

const section = (value) => (isRecord(value) ? value : { state: 'no_data', data: null });

export function projectVisibilityOverview(data = {}) {
  return {
    synthetic_probes: {
      question_sets: section(data.question_sets),
      claims: section(data.claims),
      sources_cited: section(data.sources_cited),
      agents: section(data.agents),
    },
    first_party_referrals: section(data.referrals),
    site_checks: section(data.site),
    gaps: section(data.gaps),
    basis: { ...VISIBILITY_BASIS },
  };
}

async function visibilityRead(path, query, env, notFoundHint) {
  try {
    return await requestAether(path, query, env, { bareResponse: true });
  } catch (error) {
    if (!(error instanceof AccessApiError) || error.status !== 404) throw error;
    throw new AccessApiError(`${error.message} ${notFoundHint}`, {
      status: error.status,
      code: 'AI_VISIBILITY_UNAVAILABLE',
      problemCode: error.problemCode,
      requestId: error.requestId,
      apiRequestId: error.apiRequestId,
      interaction: error.interaction,
    });
  }
}

export async function getVisibilityOverview(input, env = process.env) {
  const result = await visibilityRead('/v1/ai-visibility/overview', input, env,
    'AI visibility is not enabled for this workspace.');
  return { ...result, data: projectVisibilityOverview(result.data) };
}

export async function getVisibilityGaps(input, env = process.env) {
  const result = await visibilityRead('/v1/ai-visibility/gaps', input, env,
    'AI visibility is not enabled for this workspace, or the question set does not exist.');
  return {
    ...result,
    data: {
      run_id: typeof result.data.run_id === 'string' ? result.data.run_id : null,
      gaps: Array.isArray(result.data.gaps) ? result.data.gaps : [],
    },
  };
}
