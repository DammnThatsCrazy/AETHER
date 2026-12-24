import { useEffect, useState } from 'react';
import { api } from '@kyber/lib/api';

type AnyRecord = Record<string, any>;

interface CampaignIntelligenceData {
  spend: AnyRecord[];
  /** Only for a chosen campaign; the server compares one at a time. */
  reconciliation: AnyRecord | null;
}

const EMPTY: CampaignIntelligenceData = { spend: [], reconciliation: null };

export function useCampaignIntelligence(params: { campaign_id?: string; period_start?: string; period_end?: string } = {}) {
  const [data, setData] = useState<CampaignIntelligenceData>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const now = new Date();
  const start = params.period_start ?? new Date(now.getTime() - 30 * 86400000).toISOString().split('T')[0] ?? '';
  const end = params.period_end ?? now.toISOString().split('T')[0] ?? '';

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    const campaign = params.campaign_id;
    Promise.all([
      api.spend.list(campaign ? { campaign_id: campaign } : {}),
      campaign ? api.spend.reconciliation({ campaign_id: campaign, period_start: start, period_end: end }) : null,
    ])
      .then(([spendResult, recon]: [any, any]) => {
        if (!active) return;
        const items = Array.isArray(spendResult?.items) ? spendResult.items : Array.isArray(spendResult?.data) ? spendResult.data : [];
        setData({ spend: items, reconciliation: (recon as AnyRecord | null) ?? null });
      })
      .catch((e) => active && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [params.campaign_id, start, end]);

  return { data, loading, error };
}
