import { useEffect, useState } from 'react';
import { useQuery } from '@aether/ui';
import { fetchRun, type Run } from './api';

const RECHECK_MS = 5 * 60_000;

/**
 * One read, repeated every five minutes and when the person returns to the
 * page, so something that was deleted or expired does not stay on screen. While
 * a check runs, or if it fails, the last answer stays. `last` is the newest
 * answer for any key.
 */
export function useRechecked<T>(key: string, fetcher: () => Promise<T>) {
  const { data, error, refetch } = useQuery<T>({ key, fetcher, staleTime: 0, pollInterval: RECHECK_MS });
  const [last, setLast] = useState<{ readonly key: string; readonly answer: T } | null>(null);
  useEffect(() => {
    if (data) setLast({ key, answer: data });
  }, [key, data]);
  useEffect(() => {
    window.addEventListener('focus', refetch);
    return () => window.removeEventListener('focus', refetch);
  }, [refetch]);
  const answer = data ?? (last?.key === key ? last.answer : null);
  return { answer, last: answer ?? last?.answer ?? null, error, refetch };
}

export function useRun(sessionRef: string, asOf: string | null) {
  const { answer, last, error, refetch } = useRechecked<Run | 'gone'>(
    `flight-recorder:${sessionRef}:${asOf ?? 'now'}`, () => fetchRun(sessionRef, asOf));
  // The moments to choose from stay while another moment loads.
  const arrivals = last && last !== 'gone' ? last.knowledge.arrivals : [];
  return { run: answer === 'gone' ? null : answer, arrivals, gone: answer === 'gone', error, refetch };
}
