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
  attribution_eligible?: boolean;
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
  journey_id: string;
  journey_version_id: string;
  step_count: number;
  compiler_version: string | null;
  quality_status: 'complete' | 'partial' | 'empty' | 'not_provisioned';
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
  return [...prev, ...next.filter(s => !seen.has(s.step_id))];
}

export async function fetchJourneyPage(
  profileId: string,
  params: { family?: string; after?: string; before?: string; tz?: string; limit?: number; cursor?: string },
): Promise<{ steps: JourneyStep[]; meta: JourneyMeta | null; next_cursor: string | null; has_more: boolean }> {
  const data = await api.profile.unifiedJourney(profileId, params);
  const record = data && typeof data === 'object' && !Array.isArray(data)
    ? data as Record<string, any>
    : {};
  return {
    steps: Array.isArray(record.steps) ? record.steps : [],
    meta: record.meta ?? null,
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

  const load = useCallback(
    async (cursor: string | null, append: boolean) => {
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
        setSteps(prev => append ? appendSteps(prev, page.steps) : page.steps);
        setMeta(page.meta);
        setHasMore(page.has_more);
        setNextCursor(page.next_cursor);
        cursorRef.current = page.next_cursor;
      } catch (e) {
        if (append && (e as { status?: number } | null)?.status === 409) {
          // The journey was rebuilt between pages: start again from the first
          // page of the new version instead of mixing two versions.
          cursorRef.current = null;
          setError('This journey was rebuilt while you were reading it. Showing the latest version.');
          void load(null, false);
          return;
        }
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setLoading(false);
      }
    },
    [profileId, family, after, before, timeZone, limit],
  );

  useEffect(() => {
    cursorRef.current = null;
    setSteps([]);
    setNextCursor(null);
    setHasMore(false);
    load(null, false);
  }, [load]);

  const loadMore = useCallback(() => {
    if (!hasMore || loading) return;
    load(cursorRef.current, true);
  }, [hasMore, loading, load]);

  return { steps, meta, hasMore, nextCursor, loading, error, loadMore };
}
