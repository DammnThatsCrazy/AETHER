import { z } from 'zod';

/**
 * `GET /v1/intelligence/recommendations/{id}/lineage` (contract B, `lineage/v1`).
 * Every stage keeps the claim the backend gave it: the view never upgrades an
 * inference to a fact.
 */
export const LINEAGE_LAYERS = [
  'observed_fact',
  'resolved_context',
  'geographic_context',
  'economic_outcome',
  'behavioral_inference',
  'recommendation',
  'authorized_action',
  'measured_outcome',
] as const;

export type LineageLayer = (typeof LINEAGE_LAYERS)[number];

export const lineageStageSchema = z.object({
  stage_id: z.string(),
  layer: z.enum(LINEAGE_LAYERS),
  claim: z.string(),
  record_type: z.string(),
  record_id: z.union([z.string(), z.number()]).nullable().optional(),
  at: z.string().nullable().optional(),
  derived_from: z.array(z.string()).default([]),
  summary: z.string().nullable().optional(),
}).passthrough();

export const lineageIssueSchema = z.object({
  code: z.string(),
  stage_id: z.string(),
  severity: z.enum(['violation', 'warning']),
}).passthrough();

export const recommendationLineageSchema = z.object({
  version: z.string(),
  recommendation_id: z.string().nullable().optional(),
  layers: z.array(z.string()),
  stages: z.array(lineageStageSchema),
  integrity: z.array(lineageIssueSchema),
  summary: z.object({
    by_claim: z.record(z.string(), z.number()),
    by_layer: z.record(z.string(), z.number()),
    measured: z.boolean(),
    consistent: z.boolean(),
  }),
  completeness: z.object({
    complete: z.boolean(),
    truncated: z.record(z.string(), z.boolean()).default({}),
  }),
});

export type LineageStage = z.infer<typeof lineageStageSchema>;
export type LineageIssue = z.infer<typeof lineageIssueSchema>;
export type RecommendationLineage = z.infer<typeof recommendationLineageSchema>;
