import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '@aether-app/lib/api/endpoints';

export type ActivityFamily = 'web2' | 'web3' | 'campaign' | 'commerce' | 'agent' | 'x402' | 'outcome';
export type ActivityStatus =
  | 'observed' | 'pending' | 'confirmed' | 'finalized'
  | 'failed' | 'reverted' | 'reorged' | 'adjusted'
  | 'deleted' | 'tombstoned' | 'consent_restricted';

export interface JourneyStep {
  step_id: string;
  step_position: number;
  activity_family: ActivityFamily;
  activity_type: string;
  activity_status: ActivityStatus;
  actor_type: string | null;
  source_class: string | null;
  ai_provider: string | null;
  ai_product: string | null;
  referral_mediation_type: string | null;
  journey_role: string | null;
  verification_level: string | null;
  evidence_confidence: number | null;
  source_classifier_version?: string | null;
  attribution_eligible?: boolean | null;
  touchpoint_id?: string | null;
  proof_level?: string | null;
  entry_method?: string | null;
  attributed_net_revenue: number | null;
  transition_type: string | null;
  channel: string | null;
  source: string | null;
  domain: string | null;
  dapp_id: string | null;
  chain_id: string | null;
  wallet_id: string | null;
  agent_id: string | null;
  campaign_id: string | null;
  session_id: string | null;
  identity_confidence: number | null;
  identity_method: string | null;
  occurred_at: string;
  displayLabel: string;
  risk_score: number | null;
  risk_tier: string | null;
  fraud_status: string | null;
  fraud_disposition: string | null;
}

export interface JourneyBounds {
  /** Journey-wide first and last steps, independent of the loaded pages. */
  basis: 'journey_wide';
  first_step_id: string | null;
  first_occurred_at: string | null;
  last_step_id: string | null;
  last_occurred_at: string | null;
  available: boolean;
}

export interface JourneyMeta {
  journey_id: string | null;
  journey_version_id: string | null;
  step_count: number;
  compiler_version: string | null;
  quality_status: 'complete' | 'partial' | 'empty' | 'not_provisioned'
    | 'dependency_unavailable' | 'version_unavailable' | 'steps_unavailable';
  degraded_dimensions?: string[];
  data_quality?: { status: string; message?: string | null };
  journey_bounds?: JourneyBounds;
}

export interface UnifiedJourneyResult {
  steps: JourneyStep[];
  meta: JourneyMeta | null;
  hasMore: boolean;
  nextCursor: string | null;
  loading: boolean;
  error: string | null;
  loadMore: () => void;
}

interface Params {
  profileId: string;
  family?: ActivityFamily;
  /** Calendar dates (YYYY-MM-DD) read in ``timeZone``, or instants with an offset. */
  after?: string;
  before?: string;
  /** IANA zone the date filters are read in; required for date-only bounds. */
  timeZone?: string;
  limit?: number;
}

/** Append a page, keeping one copy of each step. */
export function appendSteps(prev: readonly JourneyStep[], next: readonly JourneyStep[]): JourneyStep[] {
  const seen = new Set(prev.map(s => s.step_id));
  const result = [...prev];
  for (const step of next) {
    if (seen.has(step.step_id)) continue;
    seen.add(step.step_id);
    result.push(step);
  }
  return result;
}

/** Only the compiler's Silver reference identifies a touch, across activity families. */
export function attributionTouches(steps: JourneyStep[], hasMore: boolean) {
  const seen = new Set<string>();
  const touches = steps.filter(step => {
    const id = step.touchpoint_id;
    if (!id || seen.has(id) || step.attribution_eligible !== true ||
        !['observed', 'confirmed', 'finalized', 'adjusted'].includes(step.activity_status)) return false;
    seen.add(id);
    return true;
  });
  return touches.map((step, index) => {
    const first = index === 0;
    const latest = index === touches.length - 1 ? (hasMore ? undefined : true) : false;
    return { ...step, first, latest, attributionRole: first && latest ? 'Sole touch'
      : first ? 'First touch' : latest ? 'Latest touch' : latest === false ? 'Middle touch' : 'Pending' };
  });
}

export async function fetchJourneyPage(
  profileId: string,
  params: { family?: string; after?: string; before?: string; tz?: string; limit?: number; cursor?: string },
): Promise<{ steps: JourneyStep[]; meta: JourneyMeta | null; next_cursor: string | null; has_more: boolean }> {
  const data = await api.profile.unifiedJourney(profileId, params);
  const record = data && typeof data === 'object' && !Array.isArray(data)
    ? data as Record<string, any>
    : {};
  if (!Array.isArray(record.steps)) throw new Error('Journey steps unavailable');
  const meta = record.meta ?? record.summary;
  const quality = meta?.data_quality ?? record.summary?.data_quality;
  return {
    steps: record.steps,
    meta: meta ? {
      ...meta,
      data_quality: quality,
      quality_status: quality?.status ?? meta.quality_status,
      degraded_dimensions: record.degraded_dimensions ?? meta.degraded_dimensions ?? [],
    } : null,
    next_cursor: record.pagination?.next_cursor ?? record.next_cursor ?? null,
    has_more: Boolean(record.pagination?.has_more ?? record.has_more),
  };
}

export function useUnifiedJourney(params: Params): UnifiedJourneyResult {
  const { profileId, family, after, before, timeZone, limit = 50 } = params;
  const [steps, setSteps] = useState<JourneyStep[]>([]);
  const [meta, setMeta] = useState<JourneyMeta | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const cursorRef = useRef<string | null>(null);

  const request = useRef(0);
  const version = useRef<string | null>(null);
  const load = useCallback(
    async (cursor: string | null, append: boolean) => {
      const id = ++request.current;
      setLoading(true);
      setError(null);
      try {
        const pageParams: Parameters<typeof fetchJourneyPage>[1] = { limit };
        if (family) pageParams.family = family;
        if (after) pageParams.after = after;
        if (before) pageParams.before = before;
        if ((after || before) && timeZone) pageParams.tz = timeZone;
        if (cursor != null) pageParams.cursor = cursor;
        const page = await fetchJourneyPage(profileId, pageParams);
        if (id !== request.current) return;
        if (append && page.meta?.quality_status?.endsWith('_unavailable')) {
          throw new Error(page.meta.quality_status);
        }
        if (append && version.current && version.current !== page.meta?.journey_version_id) {
          throw Object.assign(new Error('Journey rebuilt'), { status: 409 });
        }
        if (page.has_more && (!page.next_cursor || page.next_cursor === cursor)) {
          throw new Error('Incomplete journey pagination');
        }
        version.current = page.meta?.journey_version_id ?? null;
        setSteps(prev => appendSteps(append ? prev : [], page.steps));
        setMeta(prev => append && page.meta ? {
          ...page.meta,
          degraded_dimensions: [...new Set([...(prev?.degraded_dimensions ?? []), ...(page.meta.degraded_dimensions ?? [])])],
        } : page.meta);
        setHasMore(page.has_more);
        setNextCursor(page.next_cursor);
        cursorRef.current = page.next_cursor;
      } catch (e) {
        if (id !== request.current) return;
        if (append && (e as { status?: number } | null)?.status === 409) {
          // The journey was rebuilt between pages: start again from the first
          // page of the new version instead of mixing two versions.
          cursorRef.current = null;
          setSteps([]);
          setHasMore(false);
          setMeta(null);
          setNextCursor(null);
          void load(null, false);
          return;
        }
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (id === request.current) setLoading(false);
      }
    },
    [profileId, family, after, before, timeZone, limit],
  );

  useEffect(() => {
    cursorRef.current = null;
    setSteps([]);
    setMeta(null);
    setNextCursor(null);
    setHasMore(false);
    void load(null, false);
    return () => { request.current++; };
  }, [load]);

  const loadMore = useCallback(() => {
    if (!hasMore || loading) return;
    load(cursorRef.current, true);
  }, [hasMore, loading, load]);

  return { steps, meta, hasMore, nextCursor, loading, error, loadMore };
}
