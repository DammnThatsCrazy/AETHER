import { useCallback, useEffect, useState } from 'react';
import { useCapabilities } from '@kyber/features/permissions';
import {
  approveSuggestion,
  fetchReviewQueue,
  fetchSuggestions,
  fetchSuggestionsSummary,
  rejectSuggestion,
  suppressSuggestion,
} from './api';

type AnyRecord = Record<string, any>;

export function useSuggestions(params?: AnyRecord) {
  const [data, setData] = useState<AnyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetchSuggestions(params)
      .then((res) => {
        if (!active) return;
        setData(res as AnyRecord[]);
      })
      .catch((e) => active && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [params]);

  useEffect(() => refresh(), [refresh]);

  return { data, loading, error, refresh };
}

export function useSuggestionsSummary() {
  const [data, setData] = useState<AnyRecord>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetchSuggestionsSummary()
      .then((res) => {
        if (!active) return;
        setData((res as AnyRecord) ?? {});
      })
      .catch((e) => active && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);

  useEffect(() => load(), [load]);

  return { data, loading, error, refresh: load };
}

export function useReviewQueue(limit?: number) {
  const [data, setData] = useState<AnyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetchReviewQueue(limit)
      .then((res) => {
        if (!active) return;
        setData(res as AnyRecord[]);
      })
      .catch((e) => active && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [limit]);

  useEffect(() => refresh(), [refresh]);

  return { data, loading, error, refresh };
}

/** What this role may decide about a suggestion. `onDone` runs after the server accepts. */
export function useSuggestionActions(onDone: () => void) {
  const { has } = useCapabilities();
  const [error, setError] = useState<string | null>(null);

  const decide = async (change: Promise<unknown>) => {
    setError(null);
    try {
      await change;
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const mayDecline = has('kyber.incident.manage');

  return {
    error,
    onApprove: has('kyber.command.rebuild') ? (id: string) => void decide(approveSuggestion(id)) : undefined,
    onReject: mayDecline ? (id: string, reason: string) => void decide(rejectSuggestion(id, reason)) : undefined,
    onSuppress: mayDecline ? (id: string, reason: string) => void decide(suppressSuggestion(id, reason)) : undefined,
  };
}
