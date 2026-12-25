/**
 * The guarantees the server makes about every governed 360 frame, checked on
 * receipt so the page never shows a frame that breaks them. Nothing is
 * recomputed: a slot state the server chose is never questioned, only
 * contradictions between the frame and its request, its catalog, its own
 * timestamps and its own states.
 *
 * The Access Kit enforces the same rules (packages/access-kit/src/
 * experience360.mjs); both are tested against the cases in
 * tests/fixtures/experience360/frame-contract-cases.json, which include real
 * frames from every surface and subject.
 */

import { isRfc3339Instant } from '@aether/ui';
import { PRODUCT_360_SURFACE_DEFINITIONS } from '@olympuslabs/aether-shared/intelligence-projections_generated';

export type FrameContractViolationCode =
  | 'frame_not_object'
  | 'surface_mismatch'
  | 'subject_mismatch'
  | 'generated_at_invalid'
  | 'as_of_invalid'
  | 'as_of_mismatch'
  | 'slots_not_array'
  | 'slot_malformed'
  | 'slot_id_duplicate'
  | 'slot_not_in_surface'
  | 'slot_not_requested'
  | 'requested_slot_missing'
  | 'withheld_slot_carries_content'
  | 'policy_withheld_slot_not_suppressed'
  | 'slot_fresh_with_future_source'
  | 'ready_with_unusable_required_slot';

export interface FrameContractViolation {
  readonly code: FrameContractViolationCode;
  readonly slot?: string;
}

/** The request as sent on the wire. */
export interface FrameContractRequest {
  readonly surfaceId: string;
  readonly subject: { readonly kind: string; readonly id: string };
  readonly requestedSlotIds?: readonly string[];
  readonly asOf?: string;
}

type Loose = Record<string, unknown>;

const FUTURE_SOURCE_TOLERANCE_MS = 60_000;
const WITHHELD_POLICY_STATES = new Set(['denied', 'redacted', 'unknown']);
const WITHHELD_SLOT_STATES = new Set(['suppressed', 'not_applicable']);

function isObject(value: unknown): value is Loose {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function stateOf(value: unknown): unknown {
  return isObject(value) ? value.state : undefined;
}

function instant(value: unknown): number | undefined {
  return isRfc3339Instant(value) ? Date.parse(value) : undefined;
}

/** The catalog's slot ids for a surface, or undefined for a surface it does not know. */
export function surfaceSlotIds(surfaceId: string): readonly string[] | undefined {
  const surface = (PRODUCT_360_SURFACE_DEFINITIONS as Record<string, { domainSlots: readonly { id: string }[] } | undefined>)[surfaceId];
  return surface?.domainSlots.map(slot => slot.id);
}

function usableForReady(slot: Loose): boolean {
  if (slot.state === 'empty') return true;
  if (slot.state !== 'available') return false;
  const freshness = stateOf(slot.freshness);
  const quality = stateOf(slot.quality);
  return (freshness === undefined || freshness === 'fresh' || freshness === 'not_applicable')
    && (quality === undefined || quality === 'adequate' || quality === 'not_applicable')
    && !WITHHELD_POLICY_STATES.has(String(stateOf(slot.policyDisposition)));
}

/** Every way ``frame`` breaks the contract for ``request``; empty when it keeps it. */
export function frameContractViolations(
  frame: unknown,
  request: FrameContractRequest,
  surfaceSlots: readonly string[] | undefined = surfaceSlotIds(request.surfaceId),
): FrameContractViolation[] {
  if (!isObject(frame)) return [{ code: 'frame_not_object' }];
  const out: FrameContractViolation[] = [];
  const add = (code: FrameContractViolationCode, slot?: string) => out.push(slot === undefined ? { code } : { code, slot });
  if (frame.surfaceId !== request.surfaceId) add('surface_mismatch');
  const subject = frame.subject;
  if (!isObject(subject) || subject.kind !== request.subject.kind || subject.id !== request.subject.id) add('subject_mismatch');
  const generatedAt = instant(frame.generatedAt);
  if (generatedAt === undefined) add('generated_at_invalid');
  if (frame.asOf !== undefined && frame.asOf !== null) {
    const asOf = instant(frame.asOf);
    if (asOf === undefined) add('as_of_invalid');
    else if (request.asOf !== undefined && asOf !== Date.parse(request.asOf)) add('as_of_mismatch');
  } else if (request.asOf !== undefined) {
    add('as_of_mismatch'); // a requested asOf is always echoed
  }
  if (!Array.isArray(frame.slots)) {
    add('slots_not_array');
    return out;
  }
  const requested = request.requestedSlotIds;
  const seen = new Set<string>();
  const slots: Loose[] = [];
  for (const slot of frame.slots as unknown[]) {
    if (!isObject(slot) || typeof slot.id !== 'string') {
      add('slot_malformed');
      continue;
    }
    const id = slot.id;
    slots.push(slot);
    if (seen.has(id)) add('slot_id_duplicate', id);
    seen.add(id);
    if (surfaceSlots && !surfaceSlots.includes(id)) add('slot_not_in_surface', id);
    else if (requested && !requested.includes(id)) add('slot_not_requested', id);
    if (WITHHELD_SLOT_STATES.has(String(slot.state)) && slot.content !== undefined && slot.content !== null) {
      add('withheld_slot_carries_content', id);
    }
    if (WITHHELD_POLICY_STATES.has(String(stateOf(slot.policyDisposition))) && slot.state !== 'suppressed') {
      add('policy_withheld_slot_not_suppressed', id);
    }
    const freshness = slot.freshness;
    if (isObject(freshness) && freshness.state === 'fresh') {
      const source = instant(freshness.sourceAsOf);
      const reference = instant(freshness.evaluatedAt) ?? generatedAt;
      if (source !== undefined && reference !== undefined && source - reference > FUTURE_SOURCE_TOLERANCE_MS) {
        add('slot_fresh_with_future_source', id);
      }
    }
  }
  for (const id of requested ?? surfaceSlots ?? []) {
    if (!seen.has(id)) add('requested_slot_missing', id);
  }
  if (frame.state === 'ready') {
    const applicable = slots.filter(slot => slot.state !== 'not_applicable');
    const required = applicable.filter(slot => slot.requirement === 'required');
    const evaluated = required.length > 0 ? required : applicable;
    if (evaluated.length === 0) add('ready_with_unusable_required_slot');
    for (const slot of evaluated) {
      if (!usableForReady(slot)) add('ready_with_unusable_required_slot', String(slot.id));
    }
  }
  return out;
}

/** The distinct violation codes, sorted. */
export function frameContractViolationCodes(
  frame: unknown,
  request: FrameContractRequest,
  surfaceSlots?: readonly string[],
): FrameContractViolationCode[] {
  return [...new Set(frameContractViolations(frame, request, surfaceSlots ?? surfaceSlotIds(request.surfaceId)).map(v => v.code))].sort();
}
