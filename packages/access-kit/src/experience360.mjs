import * as z from 'zod/v4';

import { EXPERIENCE360_SURFACES } from './experience360-catalog.mjs';

// Wire contract for the existing governed 360 frame route
// (services/api/shared/intelligence_projections/routes.py):
//   POST /v1/experience360/frames  (a read; POST only because the body is structured)
// The adapter sends only the five fields below. It never sends tenant, actor,
// policy, lens, paging, time-range, purpose, or authorization-context fields:
// the server derives tenant and actor from the credential and evaluates policy
// before any projection read.

export const EXPERIENCE360_FRAME_PATH = '/v1/experience360/frames';
export const MAX_EXPERIENCE360_SLOTS = 32;
export const MAX_EXPERIENCE360_SUBJECT_ID_LENGTH = 256;
export const MAX_EXPERIENCE360_FRAME_SLOTS = 64;
export const MAX_EXPERIENCE360_FRAME_BYTES = 4 * 1024 * 1024;

// Surfaces the Access Kit exposes. Only Profile360 has been audited slot by
// slot for design-partner use; the other catalogued surfaces stay readable in
// the product but are not offered through this adapter until audited.
export const ACCESS_KIT_FRAME_SURFACES = Object.freeze(['profile360']);
const surfaceIds = ACCESS_KIT_FRAME_SURFACES.filter((id) => id in EXPERIENCE360_SURFACES);
const RFC3339_PATTERN = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,9})?(Z|[+-]\d{2}:\d{2})$/;
const SLOT_ID_PATTERN = /^[a-z][a-z0-9_]{0,63}$/;
// eslint-disable-next-line no-control-regex
export const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u;

export function isRealRfc3339(value) {
  const match = RFC3339_PATTERN.exec(value);
  if (!match) return false;
  const [, year, month, day, hour, minute, second, offset] = match;
  const y = Number(year);
  const mo = Number(month);
  const d = Number(day);
  if (Number(hour) > 23 || Number(minute) > 59 || Number(second) > 59) return false;
  if (offset !== 'Z') {
    const [offsetHour, offsetMinute] = offset.slice(1).split(':').map(Number);
    if (offsetHour > 23 || offsetMinute > 59) return false;
  }
  // Date.parse is lenient about out-of-range days; require an exact calendar date.
  const calendar = new Date(Date.UTC(y, mo - 1, d));
  return calendar.getUTCFullYear() === y
    && calendar.getUTCMonth() === mo - 1
    && calendar.getUTCDate() === d;
}

export const experience360FrameInput = z.object({
  surface: z.enum(surfaceIds),
  subject: z.object({
    kind: z.string().min(1).max(64),
    id: z.string().min(1).max(MAX_EXPERIENCE360_SUBJECT_ID_LENGTH)
      .refine((value) => value === value.trim() && !CONTROL_CHARACTERS.test(value), {
        message: 'Subject IDs must not have surrounding whitespace or control characters.',
      }),
  }).strict(),
  requested_slots: z.array(z.string().regex(SLOT_ID_PATTERN))
    .min(1)
    .max(MAX_EXPERIENCE360_SLOTS)
    .optional(),
  as_of: z.string().max(64).refine(isRealRfc3339, {
    message: 'as_of must be an RFC 3339 timestamp with a timezone.',
  }).optional(),
  include_evidence: z.boolean().optional(),
}).strict().superRefine((input, context) => {
  const surface = EXPERIENCE360_SURFACES[input.surface];
  if (!surface) return;
  if (!surface.subjectKinds.includes(input.subject.kind)) {
    context.addIssue({
      code: 'custom', path: ['subject', 'kind'],
      message: 'Subject kind is not supported by this 360 surface.',
    });
  }
  if (input.requested_slots) {
    if (new Set(input.requested_slots).size !== input.requested_slots.length) {
      context.addIssue({ code: 'custom', path: ['requested_slots'], message: 'Slots must be unique.' });
    }
    if (input.requested_slots.some((slot) => !surface.slots.includes(slot))) {
      context.addIssue({
        code: 'custom', path: ['requested_slots'],
        message: 'A requested slot is not part of this 360 surface.',
      });
    }
  }
});

/** Validate input and build the exact request body; throws before any network use. */
export function buildExperience360FrameBody(input) {
  const parsed = experience360FrameInput.safeParse(input);
  if (!parsed.success) {
    throw new Error('Invalid input for Access Kit operation experience360.frame.get.');
  }
  const { surface, subject, requested_slots: slots, as_of: asOf, include_evidence: evidence } = parsed.data;
  return {
    surfaceId: surface,
    subject: { kind: subject.kind, id: subject.id },
    ...(slots ? { requestedSlotIds: [...slots] } : {}),
    ...(asOf !== undefined ? { asOf } : {}),
    ...(evidence !== undefined ? { includeEvidence: evidence } : {}),
  };
}

// ── Frame contract ──────────────────────────────────────────────────────
// The guarantees the server makes about every frame, checked on receipt so an
// agent never acts on a frame that breaks them. Nothing is recomputed: a slot
// state the server chose is never questioned, only contradictions between the
// frame and its request, its catalog, its own timestamps, and its own states.
// The web app enforces the same rules (apps/aether-web/src/features/
// experience-frame/frame-contract.ts); both are tested against the cases in
// tests/fixtures/experience360/frame-contract-cases.json, which include real
// frames from every surface and subject.

const FUTURE_SOURCE_TOLERANCE_MS = 60_000;
const WITHHELD_POLICY_STATES = new Set(['denied', 'redacted', 'unknown']);
const WITHHELD_SLOT_STATES = new Set(['suppressed', 'not_applicable']);

function instant(value) {
  return typeof value === 'string' && isRealRfc3339(value) ? Date.parse(value) : undefined;
}

function usableForReady(slot) {
  if (slot.state === 'empty') return true;
  if (slot.state !== 'available') return false;
  const freshness = slot.freshness?.state;
  const quality = slot.quality?.state;
  return (freshness === undefined || freshness === 'fresh' || freshness === 'not_applicable')
    && (quality === undefined || quality === 'adequate' || quality === 'not_applicable')
    && !WITHHELD_POLICY_STATES.has(slot.policyDisposition?.state);
}

/**
 * Every way ``frame`` breaks the contract for the request ``body``, as
 * ``{ code, slot? }``; empty when it keeps it. ``surfaceSlots``: the catalog's
 * slot ids for the surface (default: the pinned catalog).
 *
 * Codes: ``frame_not_object``, ``surface_mismatch``, ``subject_mismatch``,
 * ``generated_at_invalid``, ``as_of_invalid``, ``as_of_mismatch``,
 * ``slots_not_array``, ``slot_malformed``, ``slot_id_duplicate``,
 * ``slot_not_in_surface``, ``slot_not_requested``, ``requested_slot_missing``,
 * ``withheld_slot_carries_content``, ``policy_withheld_slot_not_suppressed``,
 * ``slot_fresh_with_future_source``, ``ready_with_unusable_required_slot``.
 */
export function frameContractViolations(frame, body, surfaceSlots = EXPERIENCE360_SURFACES[body.surfaceId]?.slots) {
  if (!frame || typeof frame !== 'object' || Array.isArray(frame)) return [{ code: 'frame_not_object' }];
  const out = [];
  const add = (code, slot) => out.push(slot === undefined ? { code } : { code, slot });
  if (frame.surfaceId !== body.surfaceId) add('surface_mismatch');
  const subject = frame.subject;
  if (!subject || typeof subject !== 'object'
      || subject.kind !== body.subject.kind || subject.id !== body.subject.id) add('subject_mismatch');
  const generatedAt = instant(frame.generatedAt);
  if (generatedAt === undefined) add('generated_at_invalid');
  if (frame.asOf !== undefined && frame.asOf !== null) {
    const asOf = instant(frame.asOf);
    if (asOf === undefined) add('as_of_invalid');
    else if (body.asOf !== undefined && asOf !== Date.parse(body.asOf)) add('as_of_mismatch');
  } else if (body.asOf !== undefined) {
    add('as_of_mismatch'); // a requested asOf is always echoed
  }
  if (!Array.isArray(frame.slots)) {
    add('slots_not_array');
    return out;
  }
  const requested = Array.isArray(body.requestedSlotIds) ? body.requestedSlotIds : undefined;
  const seen = new Set();
  const slots = [];
  for (const slot of frame.slots) {
    if (!slot || typeof slot !== 'object' || typeof slot.id !== 'string') {
      add('slot_malformed');
      continue;
    }
    slots.push(slot);
    if (seen.has(slot.id)) add('slot_id_duplicate', slot.id);
    seen.add(slot.id);
    if (surfaceSlots && !surfaceSlots.includes(slot.id)) add('slot_not_in_surface', slot.id);
    else if (requested && !requested.includes(slot.id)) add('slot_not_requested', slot.id);
    if (WITHHELD_SLOT_STATES.has(slot.state) && slot.content !== undefined && slot.content !== null) {
      add('withheld_slot_carries_content', slot.id);
    }
    if (WITHHELD_POLICY_STATES.has(slot.policyDisposition?.state) && slot.state !== 'suppressed') {
      add('policy_withheld_slot_not_suppressed', slot.id);
    }
    if (slot.freshness?.state === 'fresh') {
      const source = instant(slot.freshness.sourceAsOf);
      const reference = instant(slot.freshness.evaluatedAt) ?? generatedAt;
      if (source !== undefined && reference !== undefined && source - reference > FUTURE_SOURCE_TOLERANCE_MS) {
        add('slot_fresh_with_future_source', slot.id);
      }
    }
  }
  for (const id of requested ?? surfaceSlots ?? []) {
    if (!seen.has(id)) add('requested_slot_missing', id);
  }
  if (frame.state === 'ready') {
    const applicable = slots.filter((slot) => slot.state !== 'not_applicable');
    const required = applicable.filter((slot) => slot.requirement === 'required');
    const evaluated = required.length > 0 ? required : applicable;
    if (evaluated.length === 0) add('ready_with_unusable_required_slot');
    for (const slot of evaluated) {
      if (!usableForReady(slot)) add('ready_with_unusable_required_slot', slot.id);
    }
  }
  return out;
}

/** The distinct violation codes, sorted (what the error and the shared cases name). */
export function frameContractViolationCodes(frame, body, surfaceSlots) {
  return [...new Set(frameContractViolations(frame, body, surfaceSlots).map((v) => v.code))].sort();
}

/**
 * Size limits plus the frame contract. The frame is returned to the caller
 * verbatim: slot states, evidence, limitations, policy dispositions, and
 * degradation are the server's and are never rewritten, promoted, or
 * synthesized here.
 */
export function isFrameForRequest(frame, body) {
  return Boolean(frame)
    && typeof frame === 'object' && !Array.isArray(frame)
    && Array.isArray(frame.slots)
    && frame.slots.length <= MAX_EXPERIENCE360_FRAME_SLOTS
    && Buffer.byteLength(JSON.stringify(frame), 'utf8') <= MAX_EXPERIENCE360_FRAME_BYTES
    && frameContractViolations(frame, body).length === 0;
}
