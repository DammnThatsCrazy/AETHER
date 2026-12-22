import { useCallback, useEffect, useState } from 'react';
import { api } from '@kyber/lib/api';

type AnyRecord = Record<string, any>;

export interface GraphHistoryFleet {
  tenants: AnyRecord[];
  totals: { tenants?: number; promoted?: number; failing?: number; failed_after_promotion?: number };
}

const EMPTY_FLEET: GraphHistoryFleet = { tenants: [], totals: {} };

/** Fleet view: every tenant with a parity run or a gateway promotion. */
export function useGraphHistoryFleet() {
  const [data, setData] = useState<GraphHistoryFleet>(EMPTY_FLEET);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api.graphHistory.fleet()
      .then((fleet) => {
        if (!active) return;
        const value = (fleet as AnyRecord) ?? {};
        setData({ tenants: (value.tenants as AnyRecord[]) ?? [], totals: (value.totals as GraphHistoryFleet['totals']) ?? {} });
        setError(null);
      })
      .catch((e) => active && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, loading, error, reload };
}

/** One tenant: gateway mode, last parity run, promotion, checkpoints, readiness. */
export function useGraphHistoryTenant(tenantId: string | null) {
  const [data, setData] = useState<AnyRecord | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [queued, setQueued] = useState<string | null>(null);

  useEffect(() => {
    if (!tenantId) { setData(null); return; }
    let active = true;
    setLoading(true);
    setQueued(null);
    api.graphHistory.tenant(tenantId)
      .then((health) => { if (active) { setData((health as AnyRecord) ?? null); setError(null); } })
      .catch((e) => active && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [tenantId]);

  const runParity = useCallback(async () => {
    if (!tenantId) return;
    try {
      const job = (await api.graphHistory.runParity(tenantId)) as AnyRecord;
      setQueued(String(job?.job_id ?? job?.id ?? 'queued'));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [tenantId]);

  return { data, loading, error, queued, runParity };
}
